import asyncio
import logging
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import async_session, get_db
from app.middleware.auth import require_admin
from app.models.library import MediaLibrary
from app.models.settings import ScrapeTask
from app.models.user import User
from app.schemas.scraping import ScrapeTaskResponse, ScrapeTriggerRequest
from app.services.task_manager import cancel_task, mark_task_cancelled, register_task

router = APIRouter(prefix="/scraping", tags=["scraping"])
logger = logging.getLogger(__name__)

TASK_STALE_AFTER = timedelta(minutes=15)
RUNNING_STATUSES = ("running", "cancelling")


async def _mark_stale_tasks(db: AsyncSession) -> None:
    stale_before = datetime.utcnow() - TASK_STALE_AFTER
    result = await db.execute(select(ScrapeTask).where(ScrapeTask.status == "running"))
    changed = False
    for task in result.scalars().all():
        heartbeat = task.updated_at or task.created_at
        if heartbeat and heartbeat < stale_before:
            task.status = "failed"
            task.error_message = "任务长时间没有进度更新，可能已中断"
            task.updated_at = datetime.utcnow()
            task.finished_at = datetime.utcnow()
            changed = True
    if changed:
        await db.commit()


async def _ensure_no_running_task(db: AsyncSession, task_type: str, target_id: int) -> None:
    target_types = ["scan", "library"] if task_type in ("scan", "library") else ["media"]
    existing = await db.execute(
        select(ScrapeTask).where(
            ScrapeTask.type.in_(target_types),
            ScrapeTask.target_id == target_id,
            ScrapeTask.status.in_(RUNNING_STATUSES),
        )
    )
    task = existing.scalar_one_or_none()
    if task:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="该目标已有任务正在运行",
        )


async def create_background_task(db: AsyncSession, task_type: str, target_id: int) -> ScrapeTask:
    if task_type not in ("scan", "library", "media"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="type must be scan, library or media")
    await _ensure_no_running_task(db, task_type, target_id)

    task = ScrapeTask(
        type=task_type,
        target_id=target_id,
        status="running",
        progress=0,
        updated_at=datetime.utcnow(),
    )
    db.add(task)
    await db.commit()
    await db.refresh(task)

    if task_type == "scan":
        background = asyncio.create_task(_run_scan_only(task.id, target_id))
    elif task_type == "library":
        background = asyncio.create_task(_run_library_scrape_only(task.id, target_id))
    else:
        background = asyncio.create_task(_run_media_scrape_only(task.id, target_id))
    register_task(task.id, background)
    return task


@router.get("/tasks", response_model=list[ScrapeTaskResponse])
async def list_tasks(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    await _mark_stale_tasks(db)
    result = await db.execute(select(ScrapeTask).order_by(ScrapeTask.created_at.desc()).limit(50))
    return [ScrapeTaskResponse.model_validate(task) for task in result.scalars().all()]


@router.post("/trigger", response_model=ScrapeTaskResponse, status_code=status.HTTP_201_CREATED)
async def trigger(
    body: ScrapeTriggerRequest,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    if not body.target_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="target_id is required")
    task = await create_background_task(db, body.type, body.target_id)
    return ScrapeTaskResponse.model_validate(task)


async def _get_task(db: AsyncSession, task_id: int) -> ScrapeTask | None:
    result = await db.execute(select(ScrapeTask).where(ScrapeTask.id == task_id))
    return result.scalar_one_or_none()


async def _task_is_cancelling(db: AsyncSession, task_id: int) -> bool:
    task = await _get_task(db, task_id)
    return bool(task and task.status == "cancelling")


async def _set_task_failed(db: AsyncSession, task_id: int, message: str) -> None:
    task = await _get_task(db, task_id)
    if not task:
        return
    task.status = "failed"
    task.error_message = message
    task.updated_at = datetime.utcnow()
    task.finished_at = datetime.utcnow()
    await db.commit()


async def _run_scan_only(task_id: int, library_id: int) -> None:
    from app.services.scanner_service import scan_library_with_progress

    async with async_session() as db:
        try:
            task = await _get_task(db, task_id)
            if not task:
                return

            library_result = await db.execute(select(MediaLibrary).where(MediaLibrary.id == library_id))
            if not library_result.scalar_one_or_none():
                await _set_task_failed(db, task_id, "媒体库不存在")
                return

            async def update_progress(completed: int, total: int) -> None:
                current = await _get_task(db, task_id)
                if not current:
                    return
                if current.status == "cancelling":
                    raise asyncio.CancelledError()
                current.total_items = total
                current.completed_items = min(completed, total)
                current.progress = int(completed / total * 100) if total > 0 else 100
                current.updated_at = datetime.utcnow()
                await db.commit()

            count = await scan_library_with_progress(db, library_id, update_progress)
            if await _task_is_cancelling(db, task_id):
                await mark_task_cancelled(db, task_id)
                return

            task = await _get_task(db, task_id)
            if task:
                task.status = "completed"
                task.progress = 100
                task.total_items = max(task.total_items or 0, 100)
                task.completed_items = task.total_items
                task.error_message = f"扫描完成，新增或更新 {count} 个文件"
                task.updated_at = datetime.utcnow()
                task.finished_at = datetime.utcnow()
                await db.commit()
        except asyncio.CancelledError:
            await db.rollback()
            await mark_task_cancelled(db, task_id)
        except Exception as exc:
            logger.exception("Scan task failed task_id=%s library_id=%s", task_id, library_id)
            await db.rollback()
            await _set_task_failed(db, task_id, str(exc))


async def _run_library_scrape_only(task_id: int, library_id: int) -> None:
    from app.services.scraper_service import scrape_library_with_progress

    async with async_session() as db:
        try:
            task = await _get_task(db, task_id)
            if not task:
                return

            library_result = await db.execute(select(MediaLibrary).where(MediaLibrary.id == library_id))
            if not library_result.scalar_one_or_none():
                await _set_task_failed(db, task_id, "媒体库不存在")
                return

            async def update_progress(completed: int, total: int) -> None:
                current = await _get_task(db, task_id)
                if not current:
                    return
                if current.status == "cancelling":
                    raise asyncio.CancelledError()
                current.total_items = total
                current.completed_items = completed
                current.progress = int(completed / total * 100) if total > 0 else 100
                current.updated_at = datetime.utcnow()
                await db.commit()

            scrape_count, total_count = await scrape_library_with_progress(db, library_id, update_progress)
            if await _task_is_cancelling(db, task_id):
                await mark_task_cancelled(db, task_id)
                return

            task = await _get_task(db, task_id)
            if task:
                task.status = "completed"
                task.progress = 100
                task.total_items = total_count
                task.completed_items = total_count
                task.updated_at = datetime.utcnow()
                task.finished_at = datetime.utcnow()
                failed_count = max(0, total_count - scrape_count)
                task.error_message = f"完成 {scrape_count}/{total_count}"
                if failed_count:
                    task.error_message += f"，失败 {failed_count}，可在媒体条目状态中查看具体原因"
                await db.commit()
        except asyncio.CancelledError:
            await db.rollback()
            await mark_task_cancelled(db, task_id)
        except Exception as exc:
            logger.exception("Scrape library task failed task_id=%s library_id=%s", task_id, library_id)
            await db.rollback()
            await _set_task_failed(db, task_id, str(exc))


async def _run_media_scrape_only(task_id: int, media_id: int) -> None:
    from app.models.media import MediaItem
    from app.services.scraper_service import scrape_media_item

    async with async_session() as db:
        try:
            task = await _get_task(db, task_id)
            if not task:
                return
            task.total_items = 1
            task.completed_items = 0
            task.updated_at = datetime.utcnow()
            await db.commit()

            if await _task_is_cancelling(db, task_id):
                raise asyncio.CancelledError()
            ok = await scrape_media_item(db, media_id, force_refresh=True)

            task = await _get_task(db, task_id)
            if task:
                task.status = "completed" if ok else "failed"
                task.progress = 100
                task.total_items = 1
                task.completed_items = 1
                task.updated_at = datetime.utcnow()
                task.finished_at = datetime.utcnow()
                if ok:
                    task.error_message = "完成 1/1"
                else:
                    item_result = await db.execute(select(MediaItem).where(MediaItem.id == media_id))
                    item = item_result.scalar_one_or_none()
                    task.error_message = item.overview if item and item.overview else "刮削失败"
                await db.commit()
        except asyncio.CancelledError:
            await db.rollback()
            await mark_task_cancelled(db, task_id)
        except Exception as exc:
            logger.exception("Scrape media task failed task_id=%s media_id=%s", task_id, media_id)
            await db.rollback()
            await _set_task_failed(db, task_id, str(exc))


@router.get("/tasks/{task_id}", response_model=ScrapeTaskResponse)
async def get_task(
    task_id: int,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    task = await _get_task(db, task_id)
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    return ScrapeTaskResponse.model_validate(task)


@router.post("/tasks/{task_id}/cancel", response_model=ScrapeTaskResponse)
async def cancel_scrape_task(
    task_id: int,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    task = await _get_task(db, task_id)
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    if task.status not in RUNNING_STATUSES:
        return ScrapeTaskResponse.model_validate(task)

    task.status = "cancelling"
    task.error_message = "正在取消任务"
    task.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(task)

    if not cancel_task(task_id):
        await mark_task_cancelled(db, task_id)
        task = await _get_task(db, task_id)
    return ScrapeTaskResponse.model_validate(task)


@router.delete("/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(
    task_id: int,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    task = await _get_task(db, task_id)
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    if task.status in RUNNING_STATUSES:
        cancel_task(task_id)
    await db.delete(task)
    await db.commit()
