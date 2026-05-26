from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.middleware.auth import get_current_user
from app.models.user import User
from app.schemas.media import WatchProgressUpdate
from app.services.progress_service import (
    get_latest_watch_progress,
    media_exists,
    media_file_belongs_to_media,
    progress_payload,
    upsert_watch_progress,
)

router = APIRouter(prefix="/progress", tags=["播放进度"])


@router.get("/{media_id}")
async def get_progress(
    media_id: int,
    file_id: int | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    progress = await get_latest_watch_progress(db, current_user.id, media_id, file_id=file_id)
    return progress_payload(progress, file_id=file_id)


@router.api_route("/{media_id}", methods=["POST", "PUT"])
async def update_progress(
    media_id: int,
    body: WatchProgressUpdate,
    file_id: int | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not await media_exists(db, media_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="影片不存在")

    progress_file_id = file_id or body.file_id
    if progress_file_id is not None:
        if not await media_file_belongs_to_media(db, media_id, progress_file_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="视频文件不存在")

    await upsert_watch_progress(
        db,
        user_id=current_user.id,
        media_id=media_id,
        file_id=progress_file_id,
        position_seconds=body.position_seconds,
        duration_seconds=body.duration_seconds,
        is_finished=body.is_finished,
    )
    return {"message": "进度已保存"}
