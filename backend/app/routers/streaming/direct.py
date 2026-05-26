"""Direct file streaming and master playlist endpoints."""
import os
import mimetypes
import logging
from fastapi import APIRouter, Depends, HTTPException, status, Request
from fastapi.responses import StreamingResponse, FileResponse, Response, RedirectResponse
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.middleware.auth import get_current_user_for_streaming
from app.models.user import User
from app.models.media import MediaItem, MediaFile
from app.models.library import MediaLibrary
from app.models.settings import WebDAVConfig
from app.services.webdav_service import _make_webdav_client, _resolve_url, decrypt_password
from app.routers.streaming._helpers import guess_video_mime

logger = logging.getLogger(__name__)

router = APIRouter()


async def _get_file_source(db: AsyncSession, file_record: MediaFile):
    item_result = await db.execute(
        select(MediaItem).where(MediaItem.id == file_record.media_item_id)
    )
    item = item_result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="媒体条目不存在")

    lib_result = await db.execute(
        select(MediaLibrary).where(MediaLibrary.id == item.library_id)
    )
    lib = lib_result.scalar_one_or_none()
    if not lib:
        raise HTTPException(status_code=404, detail="媒体库不存在")

    if lib.source == "webdav" and lib.webdav_config_id:
        config_result = await db.execute(
            select(WebDAVConfig).where(WebDAVConfig.id == lib.webdav_config_id)
        )
        config = config_result.scalar_one_or_none()
        if not config:
            raise HTTPException(status_code=404, detail="WebDAV 配置不存在")
        password = decrypt_password(config.password_encrypted) if config.password_encrypted else None
        full_url = _resolve_url(config.url, file_record.file_path)
        return {
            "type": "webdav",
            "url": full_url,
            "username": config.username,
            "password": password,
        }
    return {"type": "local", "path": file_record.file_path}


@router.api_route("/{media_id}/", methods=["PROPFIND"])
async def stream_propfind(media_id: int):
    return Response(status_code=405)


@router.get("/{media_id}/master.m3u8")
async def stream_master(
    media_id: int,
    file_id: int | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_for_streaming)
):
    if file_id:
        file_record = await db.get(MediaFile, file_id)
        if not file_record or file_record.media_item_id != media_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="文件不属于该媒体")
    else:
        result = await db.execute(
            select(MediaFile)
            .where(MediaFile.media_item_id == media_id)
            .order_by(func.coalesce(MediaFile.season_number, 0), func.coalesce(MediaFile.episode_number, 0), MediaFile.id)
        )
        file_record = result.scalars().first()
    if not file_record:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="未找到视频文件")

    source = await _get_file_source(db, file_record)

    is_strm = file_record.file_path.lower().endswith(".strm")

    if is_strm:
        strm_url = None
        if source["type"] == "webdav":
            async with _make_webdav_client(source["username"], source["password"]) as client:
                resp = await client.get(source["url"])
                if resp.status_code < 400:
                    strm_url = resp.text.strip()
        else:
            strm_path = source["path"]
            if os.path.isfile(strm_path):
                with open(strm_path, "r", encoding="utf-8") as f:
                    strm_url = f.read().strip()

        if not strm_url:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="STRM 文件内容为空或无法读取")

        return RedirectResponse(url=strm_url, status_code=302)

    if source["type"] == "webdav":
        async with _make_webdav_client(source["username"], source["password"]) as client:
            resp = await client.get(source["url"])
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail="WebDAV 文件获取失败")
            return Response(content=resp.content, media_type="application/vnd.apple.mpegurl")

    real_path = source["path"]
    if not os.path.isfile(real_path):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="文件不存在")

    with open(real_path, "rb") as f:
        content = f.read()
    return Response(content=content, media_type="application/vnd.apple.mpegurl")


@router.get("/{media_id}/file")
async def stream_file(
    media_id: int,
    request: Request,
    file_id: int | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_for_streaming)
):
    if file_id:
        file_record = await db.get(MediaFile, file_id)
        if not file_record or file_record.media_item_id != media_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="文件不属于该媒体")
    else:
        result = await db.execute(
            select(MediaFile)
            .where(MediaFile.media_item_id == media_id)
            .order_by(func.coalesce(MediaFile.season_number, 0), func.coalesce(MediaFile.episode_number, 0), MediaFile.id)
        )
        file_record = result.scalars().first()
    if not file_record:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="未找到视频文件")

    source = await _get_file_source(db, file_record)

    if source["type"] == "webdav":
        range_header = request.headers.get("range")
        req_headers = {}
        if range_header:
            req_headers["Range"] = range_header

        client = _make_webdav_client(source["username"], source["password"])
        req = client.build_request("GET", source["url"], headers=req_headers)
        resp = await client.send(req, stream=True)

        if resp.status_code >= 400:
            await resp.aclose()
            await client.aclose()
            raise HTTPException(status_code=resp.status_code, detail="WebDAV 文件获取失败")

        content_type = guess_video_mime(file_record.file_path)
        resp_headers = {"Accept-Ranges": "bytes"}
        if "Content-Range" in resp.headers:
            resp_headers["Content-Range"] = resp.headers["Content-Range"]
        if "Content-Length" in resp.headers:
            resp_headers["Content-Length"] = resp.headers["Content-Length"]

        async def stream_webdav():
            try:
                async for chunk in resp.aiter_bytes(64 * 1024):
                    yield chunk
            finally:
                await resp.aclose()
                await client.aclose()

        return StreamingResponse(
            stream_webdav(),
            status_code=resp.status_code,
            media_type=content_type,
            headers=resp_headers,
        )

    real_path = source["path"]
    if not os.path.isfile(real_path):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="文件不存在")

    file_size = os.path.getsize(real_path)
    content_type, _ = mimetypes.guess_type(real_path)
    if not content_type:
        content_type = "video/mp4"

    range_header = request.headers.get("range")
    if range_header:
        start_str = range_header.replace("bytes=", "").split("-")[0]
        try:
            start = int(start_str)
        except ValueError:
            start = 0

        chunk_size = 1024 * 1024
        end = min(start + chunk_size, file_size - 1)

        async def ranged_stream():
            with open(real_path, "rb") as f:
                f.seek(start)
                remaining = end - start + 1
                while remaining > 0:
                    chunk = f.read(min(remaining, 64 * 1024))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    yield chunk

        return StreamingResponse(
            ranged_stream(),
            status_code=206,
            media_type=content_type,
            headers={
                "Content-Range": f"bytes {start}-{end}/{file_size}",
                "Accept-Ranges": "bytes",
                "Content-Length": str(end - start + 1),
            }
        )

    return FileResponse(real_path, media_type=content_type)
