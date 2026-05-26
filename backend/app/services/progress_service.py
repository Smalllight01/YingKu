from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.media import MediaFile, MediaItem, WatchProgress


def progress_payload(progress: WatchProgress | None, file_id: int | None = None) -> dict:
    if not progress:
        return {
            "file_id": file_id,
            "position_seconds": 0,
            "duration_seconds": 0,
            "is_finished": False,
        }
    return {
        "file_id": progress.media_file_id,
        "position_seconds": progress.position_seconds or 0,
        "duration_seconds": progress.duration_seconds or 0,
        "is_finished": progress.is_finished or False,
    }


async def media_exists(db: AsyncSession, media_id: int) -> bool:
    result = await db.execute(select(MediaItem.id).where(MediaItem.id == media_id))
    return result.scalar_one_or_none() is not None


async def media_file_belongs_to_media(db: AsyncSession, media_id: int, file_id: int) -> bool:
    result = await db.execute(
        select(MediaFile.id).where(
            MediaFile.id == file_id,
            MediaFile.media_item_id == media_id,
        )
    )
    return result.scalar_one_or_none() is not None


async def get_latest_watch_progress(
    db: AsyncSession,
    user_id: int,
    media_id: int,
    file_id: int | None = None,
) -> WatchProgress | None:
    query = select(WatchProgress).where(
        WatchProgress.user_id == user_id,
        WatchProgress.media_item_id == media_id,
    )
    if file_id is not None:
        query = query.where(WatchProgress.media_file_id == file_id)
    else:
        query = query.order_by(desc(WatchProgress.updated_at), desc(WatchProgress.id))
    result = await db.execute(query.limit(1))
    return result.scalar_one_or_none()


async def get_watch_progress_for_file(
    db: AsyncSession,
    user_id: int,
    media_id: int,
    file_id: int | None = None,
) -> WatchProgress | None:
    file_clause = (
        WatchProgress.media_file_id == file_id
        if file_id is not None
        else WatchProgress.media_file_id.is_(None)
    )
    query = select(WatchProgress).where(
        WatchProgress.user_id == user_id,
        WatchProgress.media_item_id == media_id,
        file_clause,
    )
    result = await db.execute(query.limit(1))
    return result.scalar_one_or_none()


async def upsert_watch_progress(
    db: AsyncSession,
    user_id: int,
    media_id: int,
    position_seconds: float,
    duration_seconds: float,
    is_finished: bool = False,
    file_id: int | None = None,
    update_zero_duration: bool = True,
    use_latest_when_file_missing: bool = False,
) -> WatchProgress:
    if file_id is None and use_latest_when_file_missing:
        progress = await get_latest_watch_progress(db, user_id, media_id)
    else:
        progress = await get_watch_progress_for_file(db, user_id, media_id, file_id)
    if progress:
        progress.position_seconds = position_seconds
        if update_zero_duration or duration_seconds:
            progress.duration_seconds = duration_seconds
        progress.is_finished = is_finished
    else:
        progress = WatchProgress(
            user_id=user_id,
            media_item_id=media_id,
            media_file_id=file_id,
            position_seconds=position_seconds,
            duration_seconds=duration_seconds,
            is_finished=is_finished,
        )
        db.add(progress)
    await db.commit()
    return progress
