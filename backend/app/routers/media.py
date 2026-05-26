import asyncio
import json
from datetime import datetime
from urllib.parse import urlencode
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select, func, desc, asc, and_, delete, or_
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.middleware.auth import create_stream_token, get_current_user, require_admin
from app.models.user import User
from app.models.media import MediaItem, MediaFile, MediaStream, WatchProgress, UserFavorite
from app.schemas.media import MediaItemResponse, MediaDetailResponse, MediaListResponse, MediaFileResponse, WatchProgressResponse
from app.models.library import MediaLibrary
from app.models.settings import WebDAVConfig
from app.services.webdav_service import get_alist_raw_url, decrypt_password
from app.services.subtitle_service import get_subtitles_for_media

MEDIA_SORT_COLUMNS = {
    "created_at": MediaItem.created_at,
    "updated_at": MediaItem.updated_at,
    "title": MediaItem.title,
    "vote_average": MediaItem.vote_average,
    "release_date": MediaItem.release_date,
    "runtime": MediaItem.runtime,
}

router = APIRouter(prefix="/media", tags=["媒体库"])


async def _favorite_ids_for_user(db: AsyncSession, user_id: int, media_ids: list[int]) -> set[int]:
    if not media_ids:
        return set()
    result = await db.execute(
        select(UserFavorite.media_item_id).where(
            UserFavorite.user_id == user_id,
            UserFavorite.media_item_id.in_(media_ids),
        )
    )
    return {row[0] for row in result.all()}


@router.get("", response_model=MediaListResponse)
async def list_media(
    page: int = Query(1, ge=1),
    page_size: int = Query(24, ge=1, le=100),
    type: str = Query(None),
    library_id: int = Query(None),
    genre: str = Query(None),
    q: str = Query("", min_length=0),
    year: int = Query(None),
    sort_by: str = Query("created_at"),
    order: str = Query("desc"),
    sort_order: str = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if type and type not in {"movie", "tv"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="不支持的媒体类型")
    where_clauses = [MediaItem.status.in_(["scraped", "failed", "pending"])]
    if type:
        where_clauses.append(MediaItem.type == type)
    if library_id:
        where_clauses.append(MediaItem.library_id == library_id)
    if year:
        where_clauses.append(MediaItem.release_date >= f"{year}-01-01")
        where_clauses.append(MediaItem.release_date <= f"{year}-12-31")
    if genre:
        where_clauses.append(MediaItem.genres.ilike(f"%{genre}%"))
    search_text = q.strip()
    if search_text:
        like = f"%{search_text}%"
        normalized_like = f"%{search_text.lower()}%"
        where_clauses.append(
            or_(
                MediaItem.title.ilike(like),
                MediaItem.original_title.ilike(like),
                MediaItem.normalized_title.ilike(normalized_like),
                MediaItem.genres.ilike(like),
                MediaItem.cast_data.ilike(like),
            )
        )

    sort_col = MEDIA_SORT_COLUMNS.get(sort_by, MediaItem.created_at)
    effective_order = (sort_order or order or "desc").lower()
    order_col = desc(sort_col) if effective_order == "desc" else asc(sort_col)

    count_query = select(func.count(MediaItem.id)).where(and_(*where_clauses))
    total = (await db.execute(count_query)).scalar()

    query = select(MediaItem).where(and_(*where_clauses)).order_by(order_col)
    query = query.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(query)
    items = result.scalars().all()

    progress_by_media_id = {}
    first_file_by_media_id = {}
    favorite_ids = await _favorite_ids_for_user(db, current_user.id, [item.id for item in items])
    if items:
        progress_result = await db.execute(
            select(WatchProgress).where(
                WatchProgress.user_id == current_user.id,
                WatchProgress.media_item_id.in_([item.id for item in items])
            ).order_by(desc(WatchProgress.updated_at), desc(WatchProgress.id))
        )
        for progress in progress_result.scalars().all():
            progress_by_media_id.setdefault(progress.media_item_id, progress)
        files_result = await db.execute(
            select(MediaFile)
            .where(MediaFile.media_item_id.in_([item.id for item in items]))
            .order_by(
                MediaFile.media_item_id,
                func.coalesce(MediaFile.season_number, 0),
                func.coalesce(MediaFile.episode_number, 0),
                MediaFile.id,
            )
        )
        for media_file in files_result.scalars().all():
            first_file_by_media_id.setdefault(media_file.media_item_id, media_file)

    item_responses = []
    for item in items:
        resp = MediaItemResponse.model_validate(item)
        first_file = first_file_by_media_id.get(item.id)
        if first_file:
            resp.first_file_name = first_file.file_name
        if item.status != "scraped":
            resp.display_title = first_file.file_name if first_file and first_file.file_name else item.title
        else:
            resp.display_title = item.title
        resp.is_favorite = item.id in favorite_ids
        progress = progress_by_media_id.get(item.id)
        if progress:
            resp.progress = WatchProgressResponse.model_validate(progress)
        item_responses.append(resp)

    return MediaListResponse(items=item_responses, total=total, page=page, page_size=page_size)


@router.get("/continue", response_model=list[MediaItemResponse])
async def continue_watching(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    query = (
        select(MediaItem, WatchProgress)
        .join(WatchProgress, WatchProgress.media_item_id == MediaItem.id)
        .where(
            WatchProgress.user_id == current_user.id,
            WatchProgress.is_finished == False,
            MediaItem.status == "scraped"
        )
        .order_by(desc(WatchProgress.updated_at))
        .limit(100)
    )
    result = await db.execute(query)
    rows = result.all()
    items = []
    seen_media_ids = set()
    favorite_ids = await _favorite_ids_for_user(db, current_user.id, [item.id for item, _ in rows])
    for item, progress in rows:
        if item.id in seen_media_ids:
            continue
        seen_media_ids.add(item.id)
        resp = MediaItemResponse.model_validate(item)
        resp.progress = WatchProgressResponse.model_validate(progress)
        resp.is_favorite = item.id in favorite_ids
        items.append(resp)
        if len(items) >= 20:
            break
    return items


@router.get("/recent", response_model=list[MediaItemResponse])
async def recent(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    query = select(MediaItem).where(MediaItem.status == "scraped").order_by(desc(MediaItem.created_at)).limit(30)
    result = await db.execute(query)
    items = result.scalars().all()
    progress_by_media_id = {}
    favorite_ids = await _favorite_ids_for_user(db, current_user.id, [item.id for item in items])
    if items:
        progress_result = await db.execute(
            select(WatchProgress).where(
                WatchProgress.user_id == current_user.id,
                WatchProgress.media_item_id.in_([item.id for item in items])
            ).order_by(desc(WatchProgress.updated_at), desc(WatchProgress.id))
        )
        for progress in progress_result.scalars().all():
            progress_by_media_id.setdefault(progress.media_item_id, progress)

    responses = []
    for item in items:
        resp = MediaItemResponse.model_validate(item)
        resp.is_favorite = item.id in favorite_ids
        progress = progress_by_media_id.get(item.id)
        if progress:
            resp.progress = WatchProgressResponse.model_validate(progress)
        responses.append(resp)
    return responses


@router.get("/favorites", response_model=list[MediaItemResponse])
async def list_favorites(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(MediaItem, UserFavorite)
        .join(UserFavorite, UserFavorite.media_item_id == MediaItem.id)
        .where(UserFavorite.user_id == current_user.id, MediaItem.status == "scraped")
        .order_by(desc(UserFavorite.created_at), desc(UserFavorite.id))
    )
    rows = result.all()
    items = [item for item, _ in rows]

    progress_by_media_id = {}
    if items:
        progress_result = await db.execute(
            select(WatchProgress).where(
                WatchProgress.user_id == current_user.id,
                WatchProgress.media_item_id.in_([item.id for item in items])
            ).order_by(desc(WatchProgress.updated_at), desc(WatchProgress.id))
        )
        for progress in progress_result.scalars().all():
            progress_by_media_id.setdefault(progress.media_item_id, progress)

    responses = []
    for item in items:
        resp = MediaItemResponse.model_validate(item)
        resp.is_favorite = True
        progress = progress_by_media_id.get(item.id)
        if progress:
            resp.progress = WatchProgressResponse.model_validate(progress)
        responses.append(resp)
    return responses


@router.get("/{media_id}/favorite")
async def get_favorite_status(
    media_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    favorite_ids = await _favorite_ids_for_user(db, current_user.id, [media_id])
    return {"is_favorite": media_id in favorite_ids}


@router.post("/{media_id}/favorite")
async def add_favorite(
    media_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = await db.get(MediaItem, media_id)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="影片不存在")

    existing = await db.execute(
        select(UserFavorite).where(
            UserFavorite.user_id == current_user.id,
            UserFavorite.media_item_id == media_id,
        )
    )
    if not existing.scalar_one_or_none():
        db.add(UserFavorite(user_id=current_user.id, media_item_id=media_id))
        await db.commit()
    return {"is_favorite": True}


@router.delete("/{media_id}/favorite")
async def remove_favorite(
    media_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await db.execute(
        delete(UserFavorite).where(
            UserFavorite.user_id == current_user.id,
            UserFavorite.media_item_id == media_id,
        )
    )
    await db.commit()
    return {"is_favorite": False}


@router.get("/{media_id}", response_model=MediaDetailResponse)
async def detail(
    media_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    result = await db.execute(select(MediaItem).where(MediaItem.id == media_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="影片不存在")

    detail_resp = MediaDetailResponse.model_validate(item)
    favorite_ids = await _favorite_ids_for_user(db, current_user.id, [media_id])
    detail_resp.is_favorite = media_id in favorite_ids

    if item.cast_data:
        try:
            detail_resp.cast_data = json.loads(item.cast_data)
        except Exception:
            detail_resp.cast_data = []
    else:
        detail_resp.cast_data = []

    if item.crew_data:
        try:
            detail_resp.crew_data = json.loads(item.crew_data)
        except Exception:
            detail_resp.crew_data = []
    else:
        detail_resp.crew_data = []

    files_result = await db.execute(
        select(MediaFile)
        .where(MediaFile.media_item_id == media_id)
        .order_by(func.coalesce(MediaFile.season_number, 0), func.coalesce(MediaFile.episode_number, 0), MediaFile.id)
    )
    files = files_result.scalars().all()
    detail_resp.files = [MediaFileResponse.model_validate(f) for f in files]

    from app.models.subtitle import Subtitle
    sub_result = await db.execute(select(Subtitle).where(Subtitle.media_item_id == media_id))
    subs = sub_result.scalars().all()
    from app.schemas.subtitle import SubtitleResponse
    detail_resp.subtitles = [SubtitleResponse.model_validate(s) for s in subs]

    progress_result = await db.execute(
        select(WatchProgress).where(
            WatchProgress.user_id == current_user.id,
            WatchProgress.media_item_id == media_id
        ).order_by(desc(WatchProgress.updated_at), desc(WatchProgress.id)).limit(1)
    )
    progress = progress_result.scalar_one_or_none()
    if progress:
        detail_resp.progress = WatchProgressResponse.model_validate(progress)

    return detail_resp


def _stream_response(stream: MediaStream) -> dict:
    return {
        "id": stream.id,
        "file_id": stream.media_file_id,
        "stream_index": stream.stream_index,
        "stream_type": stream.stream_type,
        "codec": stream.codec,
        "profile": stream.profile,
        "language": stream.language or "und",
        "display_title": stream.display_title,
        "bitrate": stream.bitrate,
        "channels": stream.channels,
        "sample_rate": stream.sample_rate,
        "width": stream.width,
        "height": stream.height,
        "bit_depth": stream.bit_depth,
        "frame_rate": stream.frame_rate,
        "is_default": bool(stream.is_default),
        "is_forced": bool(stream.is_forced),
        "is_external": bool(stream.is_external),
        "file_path": stream.file_path,
        "delivery_method": stream.delivery_method,
    }


@router.get("/{media_id}/playback-info")
async def get_playback_info(
    media_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(MediaItem).where(MediaItem.id == media_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media item not found")

    files_result = await db.execute(
        select(MediaFile)
        .where(MediaFile.media_item_id == media_id)
        .order_by(func.coalesce(MediaFile.season_number, 0), func.coalesce(MediaFile.episode_number, 0), MediaFile.id)
    )
    files = list(files_result.scalars().all())
    file_ids = [f.id for f in files]

    streams_by_file: dict[int, list[MediaStream]] = {file_id: [] for file_id in file_ids}
    if file_ids:
        streams_result = await db.execute(
            select(MediaStream)
            .where(MediaStream.media_file_id.in_(file_ids))
            .order_by(MediaStream.media_file_id, MediaStream.stream_index)
        )
        for stream in streams_result.scalars().all():
            streams_by_file.setdefault(stream.media_file_id, []).append(stream)

    subtitle_streams = await get_subtitles_for_media(db, media_id)
    for sub in subtitle_streams:
        file_id = sub.get("file_id")
        stream_index = sub.get("stream_index")
        if sub.get("playable") and file_id is not None and stream_index is not None:
            token = create_stream_token(current_user.id, media_id=media_id, file_id=file_id)
            sub["content_url"] = (
                f"/api/subtitles/{media_id}/{file_id}/{stream_index}/stream.vtt"
                f"?{urlencode({'token': token})}"
            )
        else:
            sub["content_url"] = None

    default_file_id = files[0].id if files else None
    default_audio_stream_index = None
    if default_file_id is not None:
        audio_streams = [s for s in streams_by_file.get(default_file_id, []) if s.stream_type == "audio"]
        default_audio = next((s for s in audio_streams if s.is_default), None) or (audio_streams[0] if audio_streams else None)
        default_audio_stream_index = default_audio.stream_index if default_audio else None

    default_subtitle = next(
        (s for s in subtitle_streams if s.get("file_id") == default_file_id and s.get("is_default") and s.get("playable")),
        None,
    )

    return {
        "media_id": media_id,
        "default_file_id": default_file_id,
        "default_audio_stream_index": default_audio_stream_index,
        "default_subtitle_stream_index": default_subtitle.get("stream_index") if default_subtitle else None,
        "files": [
            {
                "id": f.id,
                "file_id": f.id,
                "media_item_id": f.media_item_id,
                "file_path": f.file_path,
                "file_name": f.file_name,
                "file_size": f.file_size,
                "duration": f.duration,
                "season_number": f.season_number,
                "episode_number": f.episode_number,
                "episode_number_end": f.episode_number_end,
                "episode_title": f.episode_title,
                "season_title": f.season_title,
                "video_streams": [_stream_response(s) for s in streams_by_file.get(f.id, []) if s.stream_type == "video"],
                "audio_streams": [_stream_response(s) for s in streams_by_file.get(f.id, []) if s.stream_type == "audio"],
                "subtitle_streams": [
                    s for s in subtitle_streams
                    if s.get("file_id") in (None, f.id) or (f.id == default_file_id and s.get("is_external"))
                ],
            }
            for f in files
        ],
        "subtitle_streams": subtitle_streams,
    }


@router.get("/{media_id}/play-urls")
async def get_play_urls(
    media_id: int,
    file_id: int | None = None,
    hevc: int = 0,
    ac3: int = 0,
    eac3: int = 0,
    aac: int = 1,
    mp3: int = 1,
    opus: int = 1,
    h264: int = 1,
    av1: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    result = await db.execute(select(MediaItem).where(MediaItem.id == media_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="影片不存在")

    lib_result = await db.execute(select(MediaLibrary).where(MediaLibrary.id == item.library_id))
    lib = lib_result.scalar_one_or_none()
    if not lib:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="媒体库不存在")

    files_query = select(MediaFile).where(MediaFile.media_item_id == media_id)
    if file_id:
        files_query = files_query.where(MediaFile.id == file_id)
    files_result = await db.execute(
        files_query.order_by(func.coalesce(MediaFile.season_number, 0), func.coalesce(MediaFile.episode_number, 0), MediaFile.id)
    )
    files = files_result.scalars().all()
    if file_id and not files:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="视频文件不存在")

    from app.middleware.auth import create_stream_token
    from app.services.media_helpers import get_codec_summaries

    config = None
    if lib.source == "webdav" and lib.webdav_config_id:
        config_result = await db.execute(select(WebDAVConfig).where(WebDAVConfig.id == lib.webdav_config_id))
        config = config_result.scalar_one_or_none()

    codec_summaries = await get_codec_summaries(db, [f.id for f in files])
    file_urls = []
    for f in files:
        direct_url = None
        if config:
            direct_url = await get_alist_raw_url(config, f.file_path)

        if not direct_url:
            token = create_stream_token(current_user.id, media_id=media_id, file_id=f.id)
            direct_url = f"/api/stream/{media_id}/file?{urlencode({'file_id': f.id, 'token': token})}"

        transcode_token = create_stream_token(current_user.id, media_id=media_id, file_id=f.id)
        transcode_url = f"/api/stream/{media_id}/transcode?{urlencode({'file_id': f.id, 'token': transcode_token})}"

        info = codec_summaries.get(f.id, {})
        codec_lower = info["codec_lower"]
        video_codec = info["video_codec"]
        audio_codecs = info["audio_codecs"]

        is_hevc = info["is_hevc"]
        video_ok = not is_hevc or bool(hevc)

        _BROWSER_UNSUPPORTED_AUDIO = {
            "dts": 0, "truehd": 0, "dolbydigital": 0, "dolby digital": 0,
            "flac": 0, "pcm": 0, "wma": 0, "wmapro": 0, "mlp": 0, "vorbis": 0,
        }
        _AUDIO_CAP_MAP = {"ac3": ac3, "eac3": eac3, "aac": aac, "mp3": mp3, "opus": opus}

        audio_ok = True
        if not audio_codecs:
            audio_ok = False
        else:
            for kw, cap_flag in _AUDIO_CAP_MAP.items():
                if kw in audio_codecs and not cap_flag:
                    audio_ok = False
                    break
            for kw in _BROWSER_UNSUPPORTED_AUDIO:
                if kw in audio_codecs:
                    audio_ok = False
                    break

        needs_transcode = not video_ok or not audio_ok
        force_video = is_hevc and not bool(hevc)
        if not needs_transcode:
            transcode_mode = "direct"
        elif video_ok:
            transcode_mode = "audio"
        else:
            transcode_mode = "video"

        # 时长：从 video stream 的 bitrate 不太对，找另一个方案
        # duration 需要从 ffprobe format.duration 获取 → 存在 MediaFile 上
        file_urls.append({
            "file_id": f.id,
            "url": direct_url,
            "transcode_url": transcode_url,
            "file_name": f.file_name,
            "season_number": f.season_number,
            "episode_number": f.episode_number,
            "episode_number_end": f.episode_number_end,
            "episode_title": f.episode_title,
            "season_title": f.season_title,
            "resolution": info["resolution"],
            "codec": f"{video_codec.upper()} / {audio_codecs.upper()}" if video_codec else audio_codecs.upper(),
            "needs_transcode": needs_transcode,
            "force_video": force_video,
            "transcode_mode": transcode_mode,
            "duration": int(f.duration) if f.duration else None,
        })

    # 已有 duration（扫描时探测过）则跳过
    missing_duration = any(e["duration"] is None for e in file_urls)
    if missing_duration and any(e["needs_transcode"] for e in file_urls):
        from app.services.transcode_service import get_video_duration_sync, probe_media_sync as _probe_fallback
        first_file = files[0]
        input_url_for_duration = None
        if config:
            input_url_for_duration = await get_alist_raw_url(config, first_file.file_path)
        if not input_url_for_duration and lib.source != "webdav":
            input_url_for_duration = first_file.file_path
        if input_url_for_duration:
            try:
                loop = asyncio.get_running_loop()
                duration = await loop.run_in_executor(None, get_video_duration_sync, input_url_for_duration)
                if duration:
                    for entry in file_urls:
                        if entry["duration"] is None:
                            entry["duration"] = int(duration)
            except Exception:
                pass

    return {"files": file_urls}


@router.post("/scan")
async def trigger_scan(
    body: dict,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db)
):
    library_id = body.get("library_id")
    if not library_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="??????? ID")
    from app.routers.scraping import create_background_task

    task = await create_background_task(db, "scan", int(library_id))
    return {"message": "???????", "task_id": task.id}


@router.post("/{media_id}/search-tmdb")
async def search_tmdb_for_item(
    media_id: int,
    body: dict,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """搜索 TMDB 获取候选结果，用于手动修正刮削错误的影片。"""
    query = body.get("query", "")
    media_type = body.get("media_type", "movie")
    if not query:
        raise HTTPException(status_code=400, detail="需要搜索关键词")
    from app.services.scraper_service import search_tmdb
    results = await search_tmdb(db, query, media_type)
    return {"results": results}


@router.post("/{media_id}/rescrape")
async def rescrape_media_item(
    media_id: int,
    body: dict,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """用指定的 TMDB ID 重新刮削影片元数据。"""
    tmdb_id = body.get("tmdb_id")
    media_type = body.get("media_type", "movie")
    if not tmdb_id:
        raise HTTPException(status_code=400, detail="需要 tmdb_id")

    result = await db.execute(select(MediaItem).where(MediaItem.id == media_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="影片不存在")

    from app.services.scraper_service import scrape_media_item_with_tmdb_id
    ok = await scrape_media_item_with_tmdb_id(db, item, str(tmdb_id), media_type)
    if ok:
        return {"message": "刮削成功"}
    raise HTTPException(status_code=500, detail="刮削失败")
