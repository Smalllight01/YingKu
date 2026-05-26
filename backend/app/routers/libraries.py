import os

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete as sqldelete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.middleware.auth import require_admin
from app.models.library import MediaLibrary
from app.models.media import MediaFile, MediaItem, MediaStream, UserFavorite, WatchProgress
from app.models.user import User
from app.schemas.library import LibraryCreate, LibraryResponse, LibraryUpdate

router = APIRouter(prefix="/libraries", tags=["媒体库管理"])


@router.get("", response_model=list[LibraryResponse])
async def list_libraries(_: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(MediaLibrary).order_by(MediaLibrary.created_at.desc()))
    libs = result.scalars().all()
    return [LibraryResponse.model_validate(lib) for lib in libs]


@router.post("", response_model=LibraryResponse)
async def create(body: LibraryCreate, _: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    lib = MediaLibrary(
        name=body.name,
        type=body.type,
        path=body.path,
        source=body.source,
        webdav_config_id=body.webdav_config_id,
    )
    db.add(lib)
    await db.commit()
    await db.refresh(lib)
    return LibraryResponse.model_validate(lib)


@router.put("/{library_id}", response_model=LibraryResponse)
async def update(library_id: int, body: LibraryUpdate, _: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(MediaLibrary).where(MediaLibrary.id == library_id))
    lib = result.scalar_one_or_none()
    if not lib:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="媒体库不存在")
    for key, val in body.model_dump(exclude_unset=True).items():
        setattr(lib, key, val)
    await db.commit()
    await db.refresh(lib)
    return LibraryResponse.model_validate(lib)


@router.delete("/{library_id}")
async def delete(library_id: int, _: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(MediaLibrary).where(MediaLibrary.id == library_id))
    lib = result.scalar_one_or_none()
    if not lib:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="媒体库不存在")

    item_ids_result = await db.execute(select(MediaItem.id).where(MediaItem.library_id == library_id))
    item_ids = [row[0] for row in item_ids_result.all()]

    poster_dir = os.path.abspath(settings.POSTER_CACHE_DIR)
    for media_id in item_ids:
        for suffix in ("_poster.jpg", "_backdrop.jpg"):
            file_path = os.path.join(poster_dir, f"{media_id}{suffix}")
            try:
                if os.path.isfile(file_path):
                    os.remove(file_path)
            except OSError:
                pass

    if item_ids:
        file_ids_result = await db.execute(select(MediaFile.id).where(MediaFile.media_item_id.in_(item_ids)))
        file_ids = [row[0] for row in file_ids_result.all()]

        if file_ids:
            await db.execute(sqldelete(MediaStream).where(MediaStream.media_file_id.in_(file_ids)))
        await db.execute(sqldelete(UserFavorite).where(UserFavorite.media_item_id.in_(item_ids)))
        await db.execute(sqldelete(WatchProgress).where(WatchProgress.media_item_id.in_(item_ids)))
        await db.execute(sqldelete(MediaFile).where(MediaFile.media_item_id.in_(item_ids)))
        await db.execute(sqldelete(MediaItem).where(MediaItem.library_id == library_id))

    await db.delete(lib)
    await db.commit()
    return {"message": f"媒体库已删除，同时清理了 {len(item_ids)} 个媒体项目"}
