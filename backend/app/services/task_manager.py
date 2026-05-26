import asyncio
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.settings import ScrapeTask

_running_tasks: dict[int, asyncio.Task] = {}


def register_task(task_id: int, task: asyncio.Task) -> None:
    _running_tasks[task_id] = task
    task.add_done_callback(lambda _task: _running_tasks.pop(task_id, None))


def get_task(task_id: int) -> asyncio.Task | None:
    task = _running_tasks.get(task_id)
    if task and task.done():
        _running_tasks.pop(task_id, None)
        return None
    return task


def cancel_task(task_id: int) -> bool:
    task = get_task(task_id)
    if not task:
        return False
    task.cancel()
    return True


async def mark_task_cancelled(db: AsyncSession, task_id: int) -> None:
    result = await db.execute(select(ScrapeTask).where(ScrapeTask.id == task_id))
    task = result.scalar_one_or_none()
    if not task:
        return
    task.status = "cancelled"
    task.error_message = "任务已取消"
    task.updated_at = datetime.utcnow()
    task.finished_at = datetime.utcnow()
    await db.commit()


async def cancel_running_tasks() -> None:
    for task in list(_running_tasks.values()):
        task.cancel()
    if _running_tasks:
        await asyncio.gather(*list(_running_tasks.values()), return_exceptions=True)
    _running_tasks.clear()
