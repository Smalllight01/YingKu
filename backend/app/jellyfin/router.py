"""Jellyfin 兼容 API 路由。"""

import asyncio
import logging
import os
import subprocess
import uuid
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, Query, Path as PathParam
from fastapi.responses import RedirectResponse, FileResponse, JSONResponse, Response
from sqlalchemy import select, func, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db, async_session
from app.models.user import User
from app.models.media import MediaItem, MediaFile, MediaStream
from app.models.library import MediaLibrary
from app.models.settings import WebDAVConfig
from app.services.auth_service import authenticate_user

from app.services.image_cache_service import resolve_item_image_path
from app.services.progress_service import get_latest_watch_progress, upsert_watch_progress
from app.services.transcode_service import _find_ffmpeg as _find_ffmpeg_jf
from app.services.webdav_service import get_alist_raw_url as _get_alist_raw_url_jf

from app.jellyfin.dto import (
    AuthenticationResult, UserDto, SessionInfoDto,
    PublicSystemInfo, BaseItemDto, QueryResult, PlaybackInfoResponse,
    MediaStream as JfMediaStream,
)
from app.services.subtitle_service import EXTERNAL_STREAM_INDEX_OFFSET
from app.jellyfin.mapper import (
    _str_id, map_user, map_library, map_media_item,
    map_media_source, _resolve_poster, _resolve_backdrop,
    _ticks, _image_tag,
)
from app.jellyfin.auth import (
    get_jellyfin_user, get_jellyfin_client_info,
)

logger = logging.getLogger(__name__)

router = APIRouter()

_JF_SUBTITLE_CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(settings.HLS_CACHE_DIR)), "jf_subtitle_cache")
os.makedirs(_JF_SUBTITLE_CACHE_DIR, exist_ok=True)

# 固定的 Server ID（生成一次）
_SERVER_ID: str = str(uuid.uuid5(uuid.NAMESPACE_DNS, settings.SECRET_KEY))[:12]


def _episode_virtual_id(file_record: MediaFile) -> str:
    season = file_record.season_number or 1
    episode = file_record.episode_number
    if episode:
        return f"episode_{file_record.media_item_id}_{season}_{episode}"
    return f"episodefile_{file_record.id}"


def _season_virtual_id(series_id: int, season_number: int) -> str:
    return f"season_{series_id}_{season_number}"


def _parse_episode_virtual_id(item_id: str | None) -> tuple[int, int, int] | None:
    if not item_id or not item_id.startswith("episode_"):
        return None
    parts = item_id.split("_")
    if len(parts) == 4 and all(part.isdigit() for part in parts[1:]):
        return int(parts[1]), int(parts[2]), int(parts[3])
    return None


def _parse_episode_file_virtual_id(item_id: str | None) -> int | None:
    if not item_id:
        return None
    if item_id.startswith("episodefile_"):
        raw = item_id.removeprefix("episodefile_")
        return int(raw) if raw.isdigit() else None
    parts = item_id.split("_")
    if len(parts) == 2 and parts[0] == "episode" and parts[1].isdigit():
        return int(parts[1])
    return None


def _parse_season_virtual_id(item_id: str | None) -> tuple[int, int] | None:
    if not item_id or not item_id.startswith("season_"):
        return None
    parts = item_id.split("_")
    if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
        return None
    return int(parts[1]), int(parts[2])


def _episode_number_label(file_record: MediaFile) -> str:
    season = file_record.season_number or 1
    episode = file_record.episode_number
    episode_end = file_record.episode_number_end
    if episode and episode_end and episode_end != episode:
        return f"S{season:02d}E{episode:02d}-E{episode_end:02d}"
    if episode:
        return f"S{season:02d}E{episode:02d}"
    return f"S{season:02d}"


def _episode_display_name(file_record: MediaFile) -> str:
    if file_record.episode_title:
        return file_record.episode_title
    name = file_record.file_name or os.path.basename(file_record.file_path or "")
    stem = os.path.splitext(name)[0] if name else "Episode"
    if file_record.episode_number:
        return stem
    return f"{_episode_number_label(file_record)} - {stem}"


def _item_image_tags(item: MediaItem) -> dict:
    image_tags = {}
    if item.poster_path:
        tag = _image_tag(item.id, "Primary", item.poster_path)
        if tag:
            image_tags["Primary"] = tag
    if item.backdrop_path:
        tag = _image_tag(item.id, "Backdrop", item.backdrop_path)
        if tag:
            image_tags["Backdrop"] = tag
    return image_tags


def _episode_sort_key(file_record: MediaFile) -> tuple[int, int, int]:
    return (file_record.season_number or 1, file_record.episode_number or 0, file_record.id)


async def _get_series_file_context(db: AsyncSession, file_id: int) -> tuple[MediaItem, MediaFile] | None:
    result = await db.execute(
        select(MediaItem, MediaFile)
        .join(MediaFile, MediaFile.media_item_id == MediaItem.id)
        .where(MediaFile.id == file_id, MediaItem.type == "tv")
    )
    row = result.first()
    if not row:
        return None
    return row[0], row[1]


async def _get_episode_context(db: AsyncSession, item_id: str | None) -> tuple[MediaItem, list[MediaFile]] | None:
    episode_group = _parse_episode_virtual_id(item_id)
    if episode_group:
        series_id, season_number, episode_number = episode_group
        series_result = await db.execute(select(MediaItem).where(MediaItem.id == series_id, MediaItem.type == "tv"))
        series = series_result.scalar_one_or_none()
        if not series:
            return None
        files_result = await db.execute(
            select(MediaFile)
            .where(
                MediaFile.media_item_id == series.id,
                func.coalesce(MediaFile.season_number, 1) == season_number,
                MediaFile.episode_number == episode_number,
            )
            .order_by(MediaFile.id)
        )
        files = list(files_result.scalars().all())
        return (series, files) if files else None

    episode_file_id = _parse_episode_file_virtual_id(item_id)
    if episode_file_id:
        context = await _get_series_file_context(db, episode_file_id)
        if not context:
            return None
        series, file_record = context
        return series, [file_record]
    return None


async def _get_series_files(db: AsyncSession, series_id: int, season_number: int | None = None) -> list[MediaFile]:
    q = select(MediaFile).where(MediaFile.media_item_id == series_id)
    if season_number is not None:
        q = q.where(func.coalesce(MediaFile.season_number, 1) == season_number)
    q = q.order_by(func.coalesce(MediaFile.season_number, 1), func.coalesce(MediaFile.episode_number, 0), MediaFile.id)
    result = await db.execute(q)
    return list(result.scalars().all())


async def _progress_media_id_for_item(db: AsyncSession, item_id: str | None) -> int | None:
    episode_context = await _get_episode_context(db, item_id)
    if episode_context:
        return episode_context[0].id
    season_context = _parse_season_virtual_id(item_id)
    if season_context:
        return season_context[0]
    if item_id and item_id.isdigit():
        return int(item_id)
    return None


def _map_virtual_season(series: MediaItem, season_number: int, files: list[MediaFile]) -> dict:
    first = files[0] if files else None
    episode_count = len(_episode_groups(files))
    dto = BaseItemDto(
        Name=(first.season_title if first and first.season_title else f"Season {season_number}"),
        Id=_season_virtual_id(series.id, season_number),
        Type="Season",
        MediaType="Video",
        Overview=series.overview or "",
        PremiereDate=series.release_date.isoformat() if series.release_date else "",
        ProductionYear=series.release_date.year if series.release_date else 0,
        CommunityRating=float(series.vote_average) if series.vote_average else 0.0,
        ImageTags=_item_image_tags(series),
        ImageBlurHashes={},
        IndexNumber=season_number,
        SeriesName=series.title or "",
        ParentId=_str_id(series.id),
        SeriesId=_str_id(series.id),
        IsFolder=True,
        ChildCount=episode_count,
    )
    d = dto.__dict__
    d["UserData"] = {"Played": False, "UnplayedItemCount": episode_count}
    return d


def _episode_groups(files: list[MediaFile]) -> list[list[MediaFile]]:
    grouped: dict[tuple[str, int, int], list[MediaFile]] = {}
    ordered_keys: list[tuple[str, int, int]] = []
    for file_record in sorted(files, key=_episode_sort_key):
        if file_record.episode_number:
            key = ("episode", file_record.season_number or 1, file_record.episode_number)
        else:
            key = ("file", file_record.id, 0)
        if key not in grouped:
            grouped[key] = []
            ordered_keys.append(key)
        grouped[key].append(file_record)
    return [grouped[key] for key in ordered_keys]


def _map_virtual_episodes(series: MediaItem, files: list[MediaFile]) -> list[dict]:
    return [_map_virtual_episode(series, group[0], len(group)) for group in _episode_groups(files)]


def _map_virtual_episode(series: MediaItem, file_record: MediaFile, version_count: int = 1) -> dict:
    season = file_record.season_number or 1
    episode = file_record.episode_number or 0
    dto = BaseItemDto(
        Name=_episode_display_name(file_record),
        Id=_episode_virtual_id(file_record),
        Type="Episode",
        MediaType="Video",
        Overview=series.overview or "",
        PremiereDate=series.release_date.isoformat() if series.release_date else "",
        ProductionYear=series.release_date.year if series.release_date else 0,
        CommunityRating=float(series.vote_average) if series.vote_average else 0.0,
        RunTimeTicks=_ticks(file_record.duration),
        ImageTags=_item_image_tags(series),
        ImageBlurHashes={},
        IndexNumber=episode or None,
        ParentIndexNumber=season,
        SeasonName=f"Season {season}",
        SeriesName=series.title or "",
        ParentId=_season_virtual_id(series.id, season),
        SeriesId=_str_id(series.id),
        IsFolder=False,
    )
    d = dto.__dict__
    d["UserData"] = {"Played": False, "PlaybackPositionTicks": 0, "PlayCount": 0}
    d["MediaSources"] = []
    d["MediaSourceCount"] = version_count
    d["PrimaryImageTag"] = d.get("ImageTags", {}).get("Primary", "")
    d["SeriesPrimaryImageTag"] = d.get("ImageTags", {}).get("Primary", "")
    d["ParentBackdropItemId"] = _str_id(series.id)
    d["ParentBackdropImageTags"] = [d.get("ImageTags", {}).get("Backdrop", "")] if d.get("ImageTags", {}).get("Backdrop") else []
    return d


def _paginate(items: list[dict], start_index: int, limit: int) -> tuple[list[dict], int]:
    total = len(items)
    if limit is None or limit <= 0:
        return items[start_index:], total
    return items[start_index:start_index + limit], total

# ─── 无需认证的端点 ──────────────────────────────────────────

@router.get("/System/Info/Public")
async def public_system_info():
    """服务器身份标识——客户端用此端点检测是否 Jellyfin 服务器。"""
    return {
        "LocalAddress": "",
        "ServerName": "影库媒体中心",
        "Version": "10.10.5",
        "ProductName": "Jellyfin Server",
        "OperatingSystem": "Linux",
        "Id": _SERVER_ID,
        "StartupWizardCompleted": True,
    }


@router.get("/Users/Public")
async def public_users(db: AsyncSession = Depends(get_db)):
    """返回可登录用户列表。"""
    result = await db.execute(select(User).where(User.is_active == True))
    users = result.scalars().all()
    return [map_user(u, _SERVER_ID).__dict__ for u in users]


@router.post("/Users/AuthenticateByName")
async def authenticate_by_name(request: Request, db: AsyncSession = Depends(get_db)):
    """Jellyfin 密码登录。"""
    # 解析 Jellyfin Authorization header 获取客户端信息
    client_info = get_jellyfin_client_info(request)
    client = client_info.get("client", "Unknown")
    device = client_info.get("device", "Unknown")
    device_id = client_info.get("deviceid", str(uuid.uuid4()))

    body = await request.json()
    username = body.get("Username", "")
    password = body.get("Pw", "")

    if not username or not password:
        raise HTTPException(status_code=400, detail="Username and Pw required")

    user = await authenticate_user(db, username, password)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid username or password")

    # 生成 JWT token
    from app.middleware.auth import create_access_token
    token = create_access_token(data={"sub": str(user.id)})

    session_id = str(uuid.uuid4())[:12]
    user_dto = map_user(user, _SERVER_ID)

    return {
        "User": user_dto,
        "SessionInfo": {
            "Id": session_id,
            "UserId": str(user.id),
            "UserName": user.username,
            "Client": client,
            "DeviceName": device,
            "DeviceId": device_id,
            "ApplicationVersion": client_info.get("version", ""),
            "LastActivityDate": "",
            "SupportsRemoteControl": False,
            "SupportsTranscoding": True,
        },
        "AccessToken": token,
        "ServerId": _SERVER_ID,
    }


@router.get("/System/Ping")
async def system_ping():
    return JSONResponse(content="影库媒体中心")


@router.get("/System/Info")
async def system_info(user: User = Depends(get_jellyfin_user)):
    """完整系统信息（需要认证）。"""
    return {
        "LocalAddress": "",
        "ServerName": "影库媒体中心",
        "Version": "10.10.5",
        "ProductName": "Jellyfin Server",
        "OperatingSystem": "Linux",
        "Id": _SERVER_ID,
        "StartupWizardCompleted": True,
        "HasPendingRestart": False,
        "SupportsLibraryMonitor": False,
        "WebSocketPortNumber": 0,
        "CompletedInstallations": [],
        "CanSelfRestart": False,
        "CanLaunchWebBrowser": False,
        "ProgramDataPath": "",
        "ItemsByNamePath": "",
        "LogPath": "",
        "InternalMetadataPath": "",
        "TranscodingTempPath": "",
        "HttpServerPortNumber": 0,
        "SupportsHttps": False,
        "SupportsRemoteAccess": True,
    }


# ─── 需要认证的端点 ──────────────────────────────────────────

@router.get("/UserViews")
@router.get("/userviews")
@router.get("/Users/{user_id}/Views")
@router.get("/users/{user_id}/views")
async def user_views(user_id: str | None = None,
                     user: User = Depends(get_jellyfin_user),
                     db: AsyncSession = Depends(get_db)):
    """返回顶层媒体库列表。"""
    result = await db.execute(select(MediaLibrary))
    libs = result.scalars().all()
    items = []
    for lib in libs:
        dto = map_library(lib)
        d = dto.__dict__
        items.append(d)
    return {"Items": items, "TotalRecordCount": len(items), "StartIndex": 0}


@router.get("/Items")
@router.get("/Users/{user_id}/Items")
async def query_items(
    parentId: str | None = Query(None, alias="ParentId"),
    includeItemTypes: str | None = Query(None, alias="IncludeItemTypes"),
    ExcludeItemTypes: str | None = Query(None, alias="ExcludeItemTypes"),
    Filters: str | None = Query(None, alias="Filters"),
    recursive: bool = Query(True, alias="Recursive"),
    startIndex: int = Query(0, alias="StartIndex"),
    limit: int = Query(50, alias="Limit"),
    sortBy: str = Query("SortName", alias="SortBy"),
    sortOrder: str = Query("Ascending", alias="SortOrder"),
    searchTerm: str | None = Query(None, alias="SearchTerm"),
    fields: str | None = Query(None, alias="Fields"),
    user: User = Depends(get_jellyfin_user),
    db: AsyncSession = Depends(get_db),
):
    """浏览媒体库内容——Jellyfin 最核心的查询端点。"""
    requested_types = {t.strip() for t in includeItemTypes.split(",") if t.strip()} if includeItemTypes else set()
    requested_types_lower = {t.lower() for t in requested_types}

    season_parent = _parse_season_virtual_id(parentId)
    if season_parent and (not requested_types or "episode" in requested_types_lower):
        series_id, season_number = season_parent
        series_result = await db.execute(select(MediaItem).where(MediaItem.id == series_id, MediaItem.type == "tv"))
        series = series_result.scalar_one_or_none()
        if not series:
            return {"Items": [], "TotalRecordCount": 0, "StartIndex": startIndex}
        files = await _get_series_files(db, series.id, season_number)
        mapped = _map_virtual_episodes(series, files)
        page, total = _paginate(mapped, startIndex, limit)
        return {"Items": page, "TotalRecordCount": total, "StartIndex": startIndex}

    if parentId and parentId.isdigit() and ({"season", "episode"} & requested_types_lower):
        series_result = await db.execute(select(MediaItem).where(MediaItem.id == int(parentId), MediaItem.type == "tv"))
        series = series_result.scalar_one_or_none()
        if series:
            files = await _get_series_files(db, series.id)
            if "season" in requested_types_lower and "episode" not in requested_types_lower:
                grouped: dict[int, list[MediaFile]] = {}
                for f in files:
                    grouped.setdefault(f.season_number or 1, []).append(f)
                mapped = [_map_virtual_season(series, season, grouped[season]) for season in sorted(grouped)]
            else:
                mapped = _map_virtual_episodes(series, files)
            page, total = _paginate(mapped, startIndex, limit)
            return {"Items": page, "TotalRecordCount": total, "StartIndex": startIndex}

    if "episode" in requested_types_lower:
        series_q = select(MediaItem).where(MediaItem.type == "tv")
        if parentId and parentId.isdigit():
            series_q = series_q.where(MediaItem.library_id == int(parentId))
        series_result = await db.execute(series_q.order_by(MediaItem.title))
        series_items = list(series_result.scalars().all())
        mapped = []
        for series in series_items:
            files = await _get_series_files(db, series.id)
            mapped.extend(_map_virtual_episodes(series, files))
        page, total = _paginate(mapped, startIndex, limit)
        return {"Items": page, "TotalRecordCount": total, "StartIndex": startIndex}

    filters = []

    # 按库过滤
    if parentId and parentId.isdigit():
        filters.append(MediaItem.library_id == int(parentId))

    # 按类型过滤（Jellyfin: Movie, Series, Episode...）
    type_map = {"Movie": "movie", "Series": "tv", "Episode": "episode", "Season": "season"}
    if includeItemTypes:
        types = [type_map.get(t.strip(), t.strip().lower()) for t in includeItemTypes.split(",")]
        real_types = [t for t in types if t != "season"]
        if not real_types:
            return {"Items": [], "TotalRecordCount": 0, "StartIndex": startIndex}
        filters.append(or_(*[MediaItem.type == t for t in real_types]))

    if ExcludeItemTypes:
        exclude_types = [type_map.get(t.strip(), t.strip().lower()) for t in ExcludeItemTypes.split(",")]
        for et in exclude_types:
            filters.append(MediaItem.type != et)

    # 搜索
    if searchTerm:
        filters.append(MediaItem.title.ilike(f"%{searchTerm}%"))

    # 排序
    sort_col = MediaItem.title
    if sortBy == "PremiereDate":
        sort_col = MediaItem.release_date
    elif sortBy == "Runtime":
        sort_col = MediaItem.runtime
    elif sortBy == "CommunityRating":
        sort_col = MediaItem.vote_average
    if sortOrder.lower() == "descending":
        sort_col = sort_col.desc()

    # 总数 — 用独立的 count 查询，避免 subquery + ORDER BY 导致计数不准
    count_q = select(func.count(MediaItem.id)).where(*filters)
    # 复制相同的 WHERE 条件
    total = (await db.execute(count_q)).scalar() or 0

    # 分页 + 排序
    q = select(MediaItem).where(*filters).order_by(sort_col).offset(startIndex).limit(limit)
    result = await db.execute(q)
    items = result.scalars().all()

    mapped = []
    for item in items:
        dto = map_media_item(item)
        d = dto.__dict__
        d["UserData"] = {"Played": False, "UnplayedItemCount": 0}
        mapped.append(d)

    return {"Items": mapped, "TotalRecordCount": total, "StartIndex": startIndex}


@router.get("/Items/Latest")
@router.get("/items/latest")
@router.get("/Users/{user_id}/Items/Latest")
async def items_latest(
    user_id: str | None = None,
    parentId: str | None = None,
    limit: int = 12,
    includeItemTypes: str | None = None,
    user: User = Depends(get_jellyfin_user),
    db: AsyncSession = Depends(get_db),
):
    """最新添加的媒体。"""
    requested_types = {t.strip().lower() for t in includeItemTypes.split(",") if t.strip()} if includeItemTypes else set()
    if "episode" in requested_types and "series" not in requested_types:
        q = (
            select(MediaItem, MediaFile)
            .join(MediaFile, MediaFile.media_item_id == MediaItem.id)
            .where(MediaItem.type == "tv")
            .order_by(MediaFile.created_at.desc())
        )
        if parentId and parentId.isdigit():
            q = q.where(MediaItem.library_id == int(parentId))
        q = q.limit(limit)
        result = await db.execute(q)
        latest_by_episode: dict[str, tuple[MediaItem, MediaFile]] = {}
        for series, file_record in result.all():
            latest_by_episode.setdefault(_episode_virtual_id(file_record), (series, file_record))
        mapped = [_map_virtual_episode(series, file_record) for series, file_record in latest_by_episode.values()]
        return {"Items": mapped, "TotalRecordCount": len(mapped), "StartIndex": 0}

    q = select(MediaItem).order_by(MediaItem.created_at.desc())
    if parentId and parentId.isdigit():
        q = q.where(MediaItem.library_id == int(parentId))
    if includeItemTypes:
        type_map = {"Movie": "movie", "Series": "tv", "Episode": "episode"}
        from sqlalchemy import or_
        types = [type_map.get(t.strip(), t.strip().lower()) for t in includeItemTypes.split(",")]
        q = q.where(or_(*[MediaItem.type == t for t in types]))
    q = q.limit(limit)
    result = await db.execute(q)
    items = result.scalars().all()
    mapped = []
    for item in items:
        dto = map_media_item(item)
        d = dto.__dict__
        d["UserData"] = {"Played": False, "UnplayedItemCount": 0}
        mapped.append(d)
    return {"Items": mapped, "TotalRecordCount": len(mapped), "StartIndex": 0}


@router.get("/Items/{item_id}")
@router.get("/items/{item_id}")
async def get_item(item_id: str, request: Request,
                   user: User = Depends(get_jellyfin_user),
                   db: AsyncSession = Depends(get_db)):
    """获取单个媒体项详情。"""
    episode_context = await _get_episode_context(db, item_id)
    if episode_context:
        series, files = episode_context
        return _map_virtual_episode(series, files[0], len(files))

    episode_file_id = _parse_episode_file_virtual_id(item_id)
    if episode_file_id:
        context = await _get_series_file_context(db, episode_file_id)
        if not context:
            raise HTTPException(status_code=404, detail="Item not found")
        series, file_record = context
        return _map_virtual_episode(series, file_record)

    season_context = _parse_season_virtual_id(item_id)
    if season_context:
        series_id, season_number = season_context
        series_result = await db.execute(select(MediaItem).where(MediaItem.id == series_id, MediaItem.type == "tv"))
        series = series_result.scalar_one_or_none()
        if not series:
            raise HTTPException(status_code=404, detail="Item not found")
        files = await _get_series_files(db, series.id, season_number)
        return _map_virtual_season(series, season_number, files)

    if not item_id.isdigit():
        raise HTTPException(status_code=404, detail="Item not found")
    result = await db.execute(
        select(MediaItem).where(MediaItem.id == int(item_id))
    )
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    dto = map_media_item(item)
    d = dto.__dict__
    d["UserData"] = {"Played": False, "UnplayedItemCount": 0}
    return d


# ─── User Items ────────────────────────────────────────────────

@router.get("/UserItems/Resume")
@router.get("/useritems/resume")
@router.get("/Users/{user_id}/Items/Resume")
@router.get("/users/{user_id}/items/resume")
async def user_items_resume(
    user_id: str | None = None,
    limit: int = 12,
    includeItemTypes: str | None = None,
    user: User = Depends(get_jellyfin_user),
    db: AsyncSession = Depends(get_db),
):
    """继续观看列表。"""
    from app.models.media import WatchProgress
    q = (
        select(MediaItem, WatchProgress)
        .join(WatchProgress, WatchProgress.media_item_id == MediaItem.id)
        .where(
            WatchProgress.user_id == user.id,
            WatchProgress.is_finished == False,
        )
        .order_by(WatchProgress.updated_at.desc())
    )
    if includeItemTypes:
        type_map = {"Movie": "movie", "Series": "tv", "Episode": "episode"}
        req_types = [type_map.get(t.strip(), t.strip().lower()) for t in includeItemTypes.split(",")]
        q = q.where(MediaItem.type.in_(req_types))
    q = q.limit(limit)
    result = await db.execute(q)

    items = []
    for item, prog in result.all():
        dto = map_media_item(item)
        d = dto.__dict__
        d["UserData"] = {
            "PlaybackPositionTicks": int(prog.position_seconds * 10_000_000),
            "PlayCount": 0,
            "IsFavorite": False,
            "LastPlayedDate": "",
            "Played": False,
            "UnplayedItemCount": 0,
        }
        items.append(d)

    return {"Items": items, "TotalRecordCount": len(items), "StartIndex": 0}


@router.get("/Shows/NextUp")
@router.get("/shows/nextup")
async def shows_next_up(
    userId: str | None = None,
    limit: int = 12,
    user: User = Depends(get_jellyfin_user),
):
    """下一个（Next Up）。"""
    return {"Items": [], "TotalRecordCount": 0, "StartIndex": 0}


# ─── 图片 ──────────────────────────────────────────────────────
@router.get("/shows/NextUp")
async def shows_next_up(
    userId: str | None = None,
    limit: int = 12,
    user: User = Depends(get_jellyfin_user),
):
    """下一个（Next Up）—— 初版返回空列表。"""
    return {"Items": [], "TotalRecordCount": 0, "StartIndex": 0}


@router.get("/Shows/{series_id}/Seasons")
@router.get("/shows/{series_id}/seasons")
async def shows_seasons(
    series_id: str,
    userId: str | None = None,
    startIndex: int = Query(0, alias="StartIndex"),
    limit: int = Query(100, alias="Limit"),
    user: User = Depends(get_jellyfin_user),
    db: AsyncSession = Depends(get_db),
):
    if not series_id.isdigit():
        return {"Items": [], "TotalRecordCount": 0, "StartIndex": startIndex}
    series_result = await db.execute(select(MediaItem).where(MediaItem.id == int(series_id), MediaItem.type == "tv"))
    series = series_result.scalar_one_or_none()
    if not series:
        return {"Items": [], "TotalRecordCount": 0, "StartIndex": startIndex}
    files = await _get_series_files(db, series.id)
    grouped: dict[int, list[MediaFile]] = {}
    for f in files:
        grouped.setdefault(f.season_number or 1, []).append(f)
    mapped = [_map_virtual_season(series, season, grouped[season]) for season in sorted(grouped)]
    page, total = _paginate(mapped, startIndex, limit)
    return {"Items": page, "TotalRecordCount": total, "StartIndex": startIndex}


@router.get("/Shows/{series_id}/Episodes")
@router.get("/shows/{series_id}/episodes")
async def shows_episodes(
    series_id: str,
    seasonId: str | None = Query(None, alias="SeasonId"),
    season: int | None = Query(None, alias="Season"),
    userId: str | None = None,
    startIndex: int = Query(0, alias="StartIndex"),
    limit: int = Query(1000, alias="Limit"),
    user: User = Depends(get_jellyfin_user),
    db: AsyncSession = Depends(get_db),
):
    if not series_id.isdigit():
        return {"Items": [], "TotalRecordCount": 0, "StartIndex": startIndex}
    series_result = await db.execute(select(MediaItem).where(MediaItem.id == int(series_id), MediaItem.type == "tv"))
    series = series_result.scalar_one_or_none()
    if not series:
        return {"Items": [], "TotalRecordCount": 0, "StartIndex": startIndex}
    season_number = season
    parsed_season = _parse_season_virtual_id(seasonId)
    if parsed_season and parsed_season[0] == series.id:
        season_number = parsed_season[1]
    files = await _get_series_files(db, series.id, season_number)
    mapped = _map_virtual_episodes(series, files)
    page, total = _paginate(mapped, startIndex, limit)
    return {"Items": page, "TotalRecordCount": total, "StartIndex": startIndex}


@router.get("/UserItems/{item_id}/UserData")
@router.get("/useritems/{item_id}/UserData")
async def user_item_data(item_id: str,
                         user: User = Depends(get_jellyfin_user),
                         db: AsyncSession = Depends(get_db)):
    """用户对单个媒体的播放数据。"""
    progress_media_id = await _progress_media_id_for_item(db, item_id)
    if not progress_media_id:
        return {}
    prog = await get_latest_watch_progress(db, user.id, progress_media_id)
    if not prog:
        return {"Played": False, "PlaybackPositionTicks": 0, "PlayCount": 0}
    return {
        "PlaybackPositionTicks": int(prog.position_seconds * 10_000_000),
        "PlayCount": 0,
        "IsFavorite": False,
        "Played": prog.is_finished,
        "UnplayedItemCount": 0 if prog.is_finished else 1,
    }


@router.delete("/PlayingItems/{item_id}")
@router.delete("/playingitems/{item_id}")
async def delete_playing_item(item_id: str):
    return Response(status_code=204)


# 泛型 Items/{item_id} 的 /Users 变体（必须在 Resume/Latest 之后注册）
@router.get("/Users/{user_id}/Items/{item_id}")
@router.get("/users/{user_id}/items/{item_id}")
async def get_user_item(user_id: str, item_id: str,
                        request: Request,
                        user: User = Depends(get_jellyfin_user),
                        db: AsyncSession = Depends(get_db)):
    return await get_item(item_id, request, user, db)


# ─── 图片 ──────────────────────────────────────────────────────

@router.get("/Items/{item_id}/Similar")
async def similar_items(item_id: str):
    return {"Items": [], "TotalRecordCount": 0, "StartIndex": 0}


@router.get("/Items/{item_id}/Images")
@router.get("/items/{item_id}/Images")
async def get_item_images(item_id: str,
                           db: AsyncSession = Depends(get_db)):
    """返回媒体项所有可用图片类型列表。"""
    image_item_id = item_id
    episode_context = await _get_episode_context(db, item_id)
    if episode_context:
        image_item_id = str(episode_context[0].id)
    season_context = _parse_season_virtual_id(item_id)
    if season_context:
        image_item_id = str(season_context[0])
    if not image_item_id.isdigit():
        raise HTTPException(status_code=404)
    result = await db.execute(select(MediaItem).where(MediaItem.id == int(image_item_id)))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404)
    images = []
    if resolve_item_image_path(item, "primary"):
        images.append({"ImageType": "Primary", "ImageTag": _image_tag(item.id, "Primary", item.poster_path)})
    if resolve_item_image_path(item, "backdrop"):
        images.append({"ImageType": "Backdrop", "ImageTag": _image_tag(item.id, "Backdrop", item.backdrop_path)})
    return images


@router.get("/Items/{item_id}/Images/{image_type}")
@router.get("/items/{item_id}/Images/{image_type}")
async def get_item_image(item_id: str, image_type: str,
                         width: int = 0, height: int = 0,
                         maxWidth: int = 0, maxHeight: int = 0,
                         quality: int = 90,
                         db: AsyncSession = Depends(get_db)):
    """获取媒体项图片（Poster / Backdrop）。"""
    image_item_id = item_id
    episode_context = await _get_episode_context(db, item_id)
    if episode_context:
        image_item_id = str(episode_context[0].id)
    season_context = _parse_season_virtual_id(item_id)
    if season_context:
        image_item_id = str(season_context[0])
    if not image_item_id.isdigit():
        raise HTTPException(status_code=404)
    result = await db.execute(select(MediaItem).where(MediaItem.id == int(image_item_id)))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404)

    image_type_lower = image_type.lower()
    # Thumb 和 Primary 指向同一个海报
    if image_type_lower == "thumb":
        image_type_lower = "primary"

    file_path = resolve_item_image_path(item, image_type_lower)
    if not file_path:
        raise HTTPException(status_code=404)

    return FileResponse(
        file_path,
        media_type="image/jpeg",
        headers={
            "Cache-Control": "no-store",  # 第三方客户端强制不缓存海报
        },
    )


# ─── 杂项兼容端点 ─────────────────────────────────────────────

@router.get("/emby/System/Ext/ServerDomains")
@router.get("/System/Ext/ServerDomains")
async def server_domains():
    return {"Items": []}


@router.get("/emby/Items/Counts")
@router.get("/Items/Counts")
async def items_counts(userId: str | None = None,
                       user: User = Depends(get_jellyfin_user),
                       db: AsyncSession = Depends(get_db)):
    from sqlalchemy import func as sqlfunc
    movie_count = (await db.execute(select(sqlfunc.count(MediaItem.id)).where(MediaItem.type == "movie"))).scalar() or 0
    tv_count = (await db.execute(select(sqlfunc.count(MediaItem.id)).where(MediaItem.type == "tv"))).scalar() or 0
    files_result = await db.execute(
        select(MediaFile)
        .join(MediaItem, MediaFile.media_item_id == MediaItem.id)
        .where(MediaItem.type == "tv")
    )
    episode_keys = {
        (f.media_item_id, f.season_number or 1, f.episode_number or f.id)
        for f in files_result.scalars().all()
    }
    episode_count = len(episode_keys)
    return {
        "MovieCount": movie_count,
        "SeriesCount": tv_count,
        "EpisodeCount": episode_count,
        "SongCount": 0,
        "AlbumCount": 0,
        "MusicVideoCount": 0,
        "BoxSetCount": 0,
        "BookCount": 0,
    }


@router.get("/emby/Videos/{item_id}/AdditionalParts")
@router.get("/Videos/{item_id}/AdditionalParts")
async def additional_parts(item_id: str):
    return {"Items": [], "TotalRecordCount": 0}


# ─── Genres ───────────────────────────────────────────────────

@router.get("/Genres")
async def genres(
    parentId: str | None = None,
    user: User = Depends(get_jellyfin_user),
    db: AsyncSession = Depends(get_db),
):
    """返回媒体库中所有类型。"""
    q = select(MediaItem.genres).where(MediaItem.genres.isnot(None)).where(MediaItem.genres != "")
    if parentId and parentId.isdigit():
        q = q.where(MediaItem.library_id == int(parentId))
    result = await db.execute(q)
    seen: set[str] = set()
    items = []
    for (genres_str,) in result.all():
        for g in genres_str.split(","):
            g = g.strip()
            if g and g not in seen:
                seen.add(g)
                items.append({"Name": g, "Id": g, "Type": "Genre"})
    return {"Items": items, "TotalRecordCount": len(items), "StartIndex": 0}


@router.get("/MusicGenres")
async def music_genres(user: User = Depends(get_jellyfin_user)):
    return {"Items": [], "TotalRecordCount": 0, "StartIndex": 0}


# ─── 播放信息 ──────────────────────────────────────────────────

# alist raw_url 短缓存——避免客户端 seek/重连时反复请求 alist API
_raw_url_cache: dict[int, tuple[str, float]] = {}  # file_id → (url, expire_ts)

async def _resolve_direct_url(
    media_id: int,
    file_record: MediaFile,
    db: AsyncSession,
    library: MediaLibrary | None = None,
    webdav_config: WebDAVConfig | None = None,
) -> str | None:
    """尝试获取 alist raw_url 作为直连地址，带 60s 缓存。"""
    import time as _time

    # 检查缓存
    cached = _raw_url_cache.get(file_record.id)
    if cached:
        url, expire = cached
        if _time.time() < expire:
            return url
        del _raw_url_cache[file_record.id]

    lib = library
    if lib is None:
        item_result = await db.execute(select(MediaItem).where(MediaItem.id == media_id))
        item = item_result.scalar_one_or_none()
        if not item:
            return None

        lib_result = await db.execute(select(MediaLibrary).where(MediaLibrary.id == item.library_id))
        lib = lib_result.scalar_one_or_none()
        if not lib:
            return None

    if lib.source == "webdav" and lib.webdav_config_id:
        config = webdav_config
        if config is None:
            config_result = await db.execute(
                select(WebDAVConfig).where(WebDAVConfig.id == lib.webdav_config_id)
            )
            config = config_result.scalar_one_or_none()
        if config:
            from app.services.webdav_service import get_alist_raw_url
            raw_url = await get_alist_raw_url(config, file_record.file_path)
            if raw_url:
                logger.info(f"[playback] media={media_id} direct alist url")
                # 缓存 60 秒
                _raw_url_cache[file_record.id] = (raw_url, _time.time() + 60)
                return raw_url
    return None


@router.get("/Items/{item_id}/PlaybackInfo")
@router.post("/Items/{item_id}/PlaybackInfo")
async def playback_info(
    item_id: str,
    request: Request,
    userId: str | None = None,
    user: User = Depends(get_jellyfin_user),
    db: AsyncSession = Depends(get_db),
):
    """返回媒体源信息（MediaSources）——根据客户端能力返回直连或转码 URL。"""
    episode_context = await _get_episode_context(db, item_id)
    selected_file_ids: list[int] | None = None
    if episode_context:
        item, episode_files = episode_context
        if not episode_files:
            raise HTTPException(status_code=404)
        media_id = item.id
        selected_file_ids = [f.id for f in episode_files]
    else:
        if not item_id.isdigit():
            raise HTTPException(status_code=404)
        media_id = int(item_id)

        item_result = await db.execute(select(MediaItem).where(MediaItem.id == media_id))
        item = item_result.scalar_one_or_none()
        if not item:
            raise HTTPException(status_code=404)

    lib_result = await db.execute(select(MediaLibrary).where(MediaLibrary.id == item.library_id))
    library = lib_result.scalar_one_or_none()

    webdav_config = None
    if library and library.source == "webdav" and library.webdav_config_id:
        config_result = await db.execute(
            select(WebDAVConfig).where(WebDAVConfig.id == library.webdav_config_id)
        )
        webdav_config = config_result.scalar_one_or_none()

    files_query = select(MediaFile).where(MediaFile.media_item_id == media_id)
    if selected_file_ids:
        files_query = files_query.where(MediaFile.id.in_(selected_file_ids))
    files_result = await db.execute(
        files_query.order_by(func.coalesce(MediaFile.season_number, 0), func.coalesce(MediaFile.episode_number, 0), MediaFile.id)
    )
    files = files_result.scalars().all()
    if not files:
        raise HTTPException(status_code=404, detail="No media files")

    from app.middleware.auth import create_stream_token
    from app.services.media_helpers import get_streams_by_file_ids, summarize_streams

    # 检测客户端 HEVC 支持：优先看 POST body 中的 DeviceProfile
    client_hevc = True  # 默认认为现代客户端支持 HEVC
    if request.method == "POST":
        try:
            body = await request.json()
            dp = body.get("DeviceProfile", {})
            # DirectPlayProfiles: [{"Container": "mkv", "VideoCodec": "hevc,h264", ...}]
            dpp = dp.get("DirectPlayProfiles", [])
            codec_profiles = dp.get("CodecProfiles", [])

            # Check DirectPlayProfiles for hevc/h265
            for profile in dpp:
                vc = (profile.get("VideoCodec") or "").lower()
                if any(t in vc for t in ("hevc", "h265", "hvc1", "hev1")):
                    client_hevc = True
                    break
            else:
                # Check CodecProfiles for supported video codecs
                for cp in codec_profiles:
                    if cp.get("Type") == "Video" and cp.get("Codec", "").lower() in ("hevc", "h265", "hvc1", "hev1"):
                        conditions = cp.get("Conditions", [])
                        # If there are restrictive conditions, check them
                        if not conditions:
                            client_hevc = True
                            break
                        # Simple check: if any condition restricts, be conservative
                        for cond in conditions:
                            if cond.get("Condition") == "NotEquals":
                                client_hevc = True
                else:
                    # No HEVC found in profiles → may not support HEVC
                    if dpp or codec_profiles:
                        client_hevc = False
        except Exception:
            pass
    elif request.method == "GET":
        # Check query params from GET request
        client_hevc = request.query_params.get("hevc", "1") == "1"

    logger.info(f"[playback] media={media_id} client_hevc={client_hevc}")

    _AUDIO_ALWAYS_UNSUPPORTED = ("dts", "truehd", "flac", "pcm", "wma", "wmapro", "mlp", "vorbis")
    file_ids = [f.id for f in files]
    streams_by_file_id = await get_streams_by_file_ids(db, file_ids)
    codec_summaries = {
        file_id: summarize_streams(streams)
        for file_id, streams in streams_by_file_id.items()
    }

    # 获取该用户对该媒体的播放进度（续播用）
    watch_prog = await get_latest_watch_progress(db, user.id, media_id)
    playback_position_ticks = int((watch_prog.position_seconds or 0) * 10_000_000) if watch_prog else 0

    sources = []
    for f in files:
        token = create_stream_token(user.id, media_id=media_id, file_id=f.id)
        token_params = urlencode({"file_id": f.id, "token": token})
        proxy_url = f"/api/stream/{media_id}/file?{token_params}"
        transcode_base = f"/api/stream/{media_id}/transcode?{token_params}"

        info = codec_summaries.get(f.id, {})
        codec_lower = info["codec_lower"]
        is_hevc = info["is_hevc"]
        audio_codecs = info.get("audio_codecs", "").lower()

        # Direct Play：视频 + 音频都支持 → 直连
        video_ok = not is_hevc or client_hevc
        audio_ok = True
        for kw in _AUDIO_ALWAYS_UNSUPPORTED:
            if kw in audio_codecs:
                audio_ok = False
                break
        # AC3/EAC3: most modern clients support these
        if not audio_ok:
            pass  # will need Direct Stream or Transcode

        can_direct_play = video_ok and audio_ok
        can_direct_stream = video_ok and not audio_ok  # video ok, audio needs transcode
        needs_transcode = not video_ok  # only force full transcode when video codec unsupported

        # 直连 URL：优先 alist raw_url
        direct_url = await _resolve_direct_url(media_id, f, db, library, webdav_config) or proxy_url

        # Transcoding URL
        transcode_url = transcode_base
        if is_hevc and not client_hevc:
            transcode_url += "&force_video=1"

        source = await map_media_source(db, f, media_id, direct_url, transcode_url,
                                         needs_transcode, is_hevc, streams_by_file_id.get(f.id, []))
        s = source.__dict__
        s["SupportsDirectPlay"] = can_direct_play
        s["SupportsDirectStream"] = can_direct_stream or (video_ok and not audio_ok)
        s["SupportsTranscoding"] = True
        s["TranscodingSubProtocol"] = "hls"
        s["TranscodingContainer"] = "ts"
        s["TranscodingUrl"] = transcode_url
        # Path = 直连 URL（客户端如果支持直连就直接用这个）
        s["Path"] = direct_url
        # 字幕流加 DeliveryUrl
        existing_external_paths = {
            getattr(ms, "Path", "")
            for ms in s.get("MediaStreams", [])
            if getattr(ms, "Type", "") == "Subtitle" and getattr(ms, "IsExternal", False)
        }
        from app.models.subtitle import Subtitle as SubtitleModel
        ext_result = await db.execute(select(SubtitleModel).where(SubtitleModel.media_item_id == media_id))
        for sub in ext_result.scalars().all():
            if sub.file_path in existing_external_paths:
                continue
            ext = os.path.splitext(sub.file_path or "")[1].lstrip(".")
            stream_index = EXTERNAL_STREAM_INDEX_OFFSET + sub.id
            title = sub.label or os.path.basename(sub.file_path or "") or f"Subtitle {stream_index}"
            s["MediaStreams"].append(JfMediaStream(
                Codec=ext,
                DisplayTitle=title,
                Type="Subtitle",
                Index=stream_index,
                IsExternal=True,
                Language=sub.language or "",
                Path=sub.file_path or "",
            ))

        for ms in s.get("MediaStreams", []):
            if ms.Type == "Subtitle":
                ms.DeliveryUrl = f"/Videos/{media_id}/{f.id}/Subtitles/{ms.Index}/Stream"
        sources.append(s)

    return {
        "MediaSources": sources,
        "PlaySessionId": str(uuid.uuid4()),
        "PlaybackPositionTicks": playback_position_ticks,
    }


# ─── 视频流 ────────────────────────────────────────────────────

@router.get("/Videos/{item_id}/stream")
@router.get("/Videos/{item_id}/stream.{container}")
async def video_stream(item_id: str, container: str = "",
                       static: bool = False,
                       MediaSourceId: str | None = None,
                       user: User = Depends(get_jellyfin_user),
                       db: AsyncSession = Depends(get_db)):
    """视频流端点——优先返回 alist 直链，否则代理到 /api/stream。"""
    episode_context = await _get_episode_context(db, item_id)
    if episode_context:
        series, episode_files = episode_context
        if not episode_files:
            raise HTTPException(status_code=404)
        media_id = series.id
        file_id = MediaSourceId if MediaSourceId and MediaSourceId.isdigit() else str(episode_files[0].id)
    else:
        if not item_id.isdigit():
            raise HTTPException(status_code=404)
        media_id = int(item_id)
        file_id = MediaSourceId

    if file_id and file_id.isdigit():
        file_result = await db.execute(
            select(MediaFile).where(MediaFile.id == int(file_id),
                                    MediaFile.media_item_id == media_id)
        )
        file_record = file_result.scalar_one_or_none()
    else:
        result = await db.execute(
            select(MediaFile)
            .where(MediaFile.media_item_id == media_id)
            .order_by(func.coalesce(MediaFile.season_number, 0), func.coalesce(MediaFile.episode_number, 0), MediaFile.id)
        )
        file_record = result.scalars().first()

    if not file_record:
        raise HTTPException(status_code=404, detail="No file")

    # 优先尝试 alist 直链（客户端直接下载，不经过服务器代理）
    direct_url = await _resolve_direct_url(media_id, file_record, db)
    if direct_url:
        return RedirectResponse(url=direct_url, status_code=302)

    from app.middleware.auth import create_stream_token
    token = create_stream_token(user.id, media_id=media_id, file_id=file_record.id)
    url = f"/api/stream/{media_id}/file?{urlencode({'file_id': file_record.id, 'token': token})}"
    return RedirectResponse(url=url, status_code=302)


# ─── 转码视频流 (HLS) ──────────────────────────────────────────

@router.get("/Videos/{item_id}/master.m3u8")
async def video_master_m3u8(
    item_id: str,
    MediaSourceId: str | None = None,
    user: User = Depends(get_jellyfin_user),
    db: AsyncSession = Depends(get_db),
):
    """主 m3u8 播放列表。"""
    episode_context = await _get_episode_context(db, item_id)
    if episode_context:
        series, episode_files = episode_context
        if not episode_files:
            raise HTTPException(status_code=404)
        media_id = series.id
        file_id = int(MediaSourceId) if MediaSourceId and MediaSourceId.isdigit() else episode_files[0].id
    else:
        if not item_id.isdigit():
            raise HTTPException(status_code=404)
        media_id = int(item_id)

        file_id = None
        if MediaSourceId and MediaSourceId.isdigit():
            file_id = int(MediaSourceId)

    if not file_id:
        result = await db.execute(
            select(MediaFile)
            .where(MediaFile.media_item_id == media_id)
            .order_by(func.coalesce(MediaFile.season_number, 0), func.coalesce(MediaFile.episode_number, 0), MediaFile.id)
        )
        file_record = result.scalars().first()
        if file_record:
            file_id = file_record.id

    if not file_id:
        raise HTTPException(status_code=404)

    from app.middleware.auth import create_stream_token
    token = create_stream_token(user.id, media_id=media_id, file_id=file_id)
    url = f"/api/stream/{media_id}/transcode?{urlencode({'file_id': file_id, 'token': token})}"
    return RedirectResponse(url=url, status_code=302)


# ─── 字幕 ──────────────────────────────────────────────────────

@router.get("/Videos/{item_id}/{media_source_id}/Subtitles/{index}/stream.{format}")
@router.get("/Videos/{item_id}/{media_source_id}/Subtitles/{index}/Stream")
@router.get("/Videos/{item_id}/{media_source_id}/Subtitles/{index}/stream")
async def subtitle_stream(
    item_id: str,
    media_source_id: str,
    index: int,
    format: str = "srt",
    user: User = Depends(get_jellyfin_user),
    db: AsyncSession = Depends(get_db),
):
    """返回字幕文件内容（Jellyfin 兼容）。"""
    if not media_source_id.isdigit():
        raise HTTPException(status_code=404)
    media_item_id_result = await db.execute(
        select(MediaFile.media_item_id).where(MediaFile.id == int(media_source_id))
    )
    media_item_id = media_item_id_result.scalar_one_or_none()
    if media_item_id is None:
        episode_context = await _get_episode_context(db, item_id)
        if episode_context:
            media_item_id = episode_context[0].id

    # 查找 MediaStream
    result = await db.execute(
        select(MediaStream).where(
            MediaStream.media_file_id == int(media_source_id),
            MediaStream.stream_index == index,
            MediaStream.stream_type == "subtitle",
        )
    )
    stream = result.scalar_one_or_none()
    if not stream and index >= EXTERNAL_STREAM_INDEX_OFFSET:
        from app.models.subtitle import Subtitle as SubtitleModel
        sub_result = await db.execute(
            select(SubtitleModel).where(
                SubtitleModel.id == index - EXTERNAL_STREAM_INDEX_OFFSET,
                SubtitleModel.media_item_id == media_item_id,
            )
        )
        sub = sub_result.scalar_one_or_none()
        if sub:
            class _ExternalSubtitleStream:
                is_external = True
                file_path = sub.file_path
                codec = os.path.splitext(sub.file_path or "")[1].lstrip(".")

            stream = _ExternalSubtitleStream()

    if not stream:
        raise HTTPException(status_code=404, detail="字幕流不存在")

    # 外挂字幕：直接返回文件内容
    if stream.is_external:
        import os as _os
        from app.services.subtitle_service import SUBTITLE_EXTENSIONS
        from app.routers.subtitles import _decode_subtitle_bytes, _subtitle_text_to_vtt
        from app.services.subtitle_service import TEXT_SUBTITLE_EXTENSIONS

        subtitle_path = stream.file_path
        if not subtitle_path:
            raise HTTPException(status_code=404, detail="External subtitle path is missing")

        ext = _os.path.splitext(subtitle_path)[1].lower()
        if ext not in TEXT_SUBTITLE_EXTENSIONS:
            raise HTTPException(status_code=415, detail="Unsupported external subtitle format")

        media_type_map = {
            ".vtt": "text/vtt; charset=utf-8",
            ".srt": "text/plain; charset=utf-8",
            ".ass": "text/plain; charset=utf-8",
            ".ssa": "text/plain; charset=utf-8",
        }
        wants_vtt = format.lower() in ("vtt", "webvtt")

        if _os.path.isfile(subtitle_path):
            if wants_vtt:
                with open(subtitle_path, "rb") as f:
                    text = _decode_subtitle_bytes(f.read())
                return Response(
                    content=_subtitle_text_to_vtt(text, ext),
                    media_type="text/vtt; charset=utf-8",
                    headers={"Access-Control-Allow-Origin": "*"},
                )
            return FileResponse(
                subtitle_path,
                media_type=media_type_map.get(ext, "text/plain; charset=utf-8"),
                headers={"Access-Control-Allow-Origin": "*"},
            )

        item_model_result = await db.execute(select(MediaItem).where(MediaItem.id == media_item_id))
        item_model = item_model_result.scalar_one_or_none()
        config = None
        if item_model:
            lib_result = await db.execute(select(MediaLibrary).where(MediaLibrary.id == item_model.library_id))
            lib = lib_result.scalar_one_or_none()
            if lib and lib.webdav_config_id:
                config_result = await db.execute(select(WebDAVConfig).where(WebDAVConfig.id == lib.webdav_config_id))
                config = config_result.scalar_one_or_none()

        if config:
            raw_url = await _get_alist_raw_url_jf(config, subtitle_path)
            if raw_url and not wants_vtt:
                return RedirectResponse(url=raw_url, status_code=302)

            from app.services.webdav_service import _make_webdav_client, _resolve_url, decrypt_password
            full_url = _resolve_url(config.url, subtitle_path)
            password = decrypt_password(config.password_encrypted) if config.password_encrypted else None
            async with _make_webdav_client(config.username, password) as client:
                resp = await client.get(full_url)
                content = resp.content
                status_code = resp.status_code
                await resp.aclose()
            if status_code < 400:
                if wants_vtt:
                    text = _decode_subtitle_bytes(content)
                    return Response(
                        content=_subtitle_text_to_vtt(text, ext),
                        media_type="text/vtt; charset=utf-8",
                        headers={"Access-Control-Allow-Origin": "*"},
                    )
                return Response(
                    content=content,
                    media_type=media_type_map.get(ext, "text/plain; charset=utf-8"),
                    headers={"Access-Control-Allow-Origin": "*"},
                )

        raise HTTPException(status_code=404, detail="External subtitle file not found")
        # stream.display_title 存的是字幕文件名，stream 在 scanner 里设置的 path 需要从文件系统找
        # 通过 stream 的 display_title 或与之关联的 MediaFile 确定路径
        mf_result = await db.execute(
            select(MediaFile).where(MediaFile.id == int(media_source_id))
        )
        mf = mf_result.scalar_one_or_none()
        if mf:
            # 在视频同目录查找字幕文件
            local_path = mf.file_path
            if local_path and _os.path.isfile(local_path):
                # 本地文件：在同目录找匹配的字幕
                directory = _os.path.dirname(local_path)
                video_basename = _os.path.splitext(_os.path.basename(local_path))[0].lower()
                for fname in sorted(_os.listdir(directory)):
                    _, ext = _os.path.splitext(fname)
                    if ext.lower() not in SUBTITLE_EXTENSIONS:
                        continue
                    sub_basename = _os.path.splitext(fname)[0].lower()
                    if video_basename in sub_basename or sub_basename in video_basename:
                        sub_path = _os.path.join(directory, fname)
                        ext_map = {".srt": "text/plain; charset=utf-8", ".vtt": "text/vtt; charset=utf-8",
                                   ".ass": "text/plain; charset=utf-8", ".ssa": "text/plain; charset=utf-8",
                                   ".sub": "text/plain; charset=utf-8"}
                        media_type = ext_map.get(ext.lower(), "text/plain; charset=utf-8")
                        return FileResponse(sub_path, media_type=media_type,
                                           headers={"Access-Control-Allow-Origin": "*"})
            elif mf.file_path:
                # WebDAV: TODO - 从 WebDAV 下载字幕
                raise HTTPException(status_code=404, detail="WebDAV 字幕暂不支持")

    # 内嵌字幕：用 ffmpeg 提取
    if not stream.is_external:
        # 获取输入 URL
        mf_result = await db.execute(
            select(MediaFile).where(MediaFile.id == int(media_source_id))
        )
        mf = mf_result.scalar_one_or_none()
        if not mf:
            raise HTTPException(status_code=404, detail="媒体文件不存在")

        input_url = mf.file_path
        item_model_result = await db.execute(
            select(MediaItem).where(MediaItem.id == mf.media_item_id)
        )
        item_model = item_model_result.scalar_one_or_none()
        if item_model:
            lib_result = await db.execute(
                select(MediaLibrary).where(MediaLibrary.id == item_model.library_id)
            )
            lib = lib_result.scalar_one_or_none()
            if lib and lib.webdav_config_id:
                config_result = await db.execute(
                    select(WebDAVConfig).where(WebDAVConfig.id == lib.webdav_config_id)
                )
                config = config_result.scalar_one_or_none()
                if config:
                    raw_url = await _get_alist_raw_url_jf(config, mf.file_path)
                    if raw_url:
                        input_url = raw_url

        # 缓存（ffmpeg 统一输出 webvtt）
        cache_path = os.path.join(
            _JF_SUBTITLE_CACHE_DIR,
            f"{media_source_id}_{index}.vtt"
        )
        if os.path.isfile(cache_path) and os.path.getsize(cache_path) > 0:
            return FileResponse(
                cache_path,
                media_type="text/vtt; charset=utf-8",
                headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "public, max-age=86400"},
            )

        codec = (stream.codec or "").lower()
        codec_map = {"webvtt": "webvtt", "subrip": "webvtt", "srt": "webvtt",
                     "ass": "webvtt", "ssa": "webvtt", "mov_text": "webvtt"}
        out_codec = codec_map.get(codec, "webvtt")

        cmd = [
            _find_ffmpeg_jf(), "-y",
            "-user_agent", "Mozilla/5.0",
            "-analyzeduration", "5000000", "-probesize", "50000000",
            "-i", input_url,
            "-map", f"0:{index}",
            "-c:s", out_codec,
            "-f", out_codec,
            cache_path,
        ]
        logger.info(f"[jf:sub] item={item_id} idx={index} codec={codec} input={input_url[:80]}")

        try:
            proc = await asyncio.get_running_loop().run_in_executor(
                None,
                lambda: subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
            )
            if proc.returncode != 0 or not os.path.isfile(cache_path) or os.path.getsize(cache_path) == 0:
                raise HTTPException(status_code=500, detail=f"字幕提取失败 (exit={proc.returncode})")
            return FileResponse(
                cache_path,
                media_type="text/vtt; charset=utf-8",
                headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "public, max-age=86400"},
            )
        except subprocess.TimeoutExpired:
            raise HTTPException(status_code=500, detail="字幕提取超时")
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"字幕提取异常: {str(e)[:200]}")

    raise HTTPException(status_code=404, detail="字幕不存在")


# ─── 播放状态上报 ──────────────────────────────────────────────

@router.post("/UserPlayedItems/{item_id}")
@router.post("/userplayeditems/{item_id}")
async def mark_played(item_id: str, user: User = Depends(get_jellyfin_user),
                      db: AsyncSession = Depends(get_db)):
    """标记为已播放。"""
    media_id = await _progress_media_id_for_item(db, item_id)
    if media_id:
        await _update_progress(db, user.id, media_id, 0, 0, finished=True)
    return {}

@router.post("/UserFavoriteItems/{item_id}")
@router.post("/userfavoriteitems/{item_id}")
async def mark_favorite(item_id: str, user: User = Depends(get_jellyfin_user)):
    return {}

@router.post("/Sessions/Playing")
async def sessions_playing(request: Request, user: User = Depends(get_jellyfin_user)):
    """播放开始上报。"""
    return Response(status_code=204)


@router.post("/Sessions/Playing/Progress")
async def sessions_progress(request: Request, user: User = Depends(get_jellyfin_user),
                            db: AsyncSession = Depends(get_db)):
    """播放进度上报。"""
    body = await request.json()
    item_id = body.get("ItemId", "")
    ticks = body.get("PlaybackPositionTicks", 0)
    duration_ticks = body.get("RunTimeTicks", 0)

    media_id = await _progress_media_id_for_item(db, item_id)
    if media_id:
        position = int(int(ticks) / 10_000_000) if ticks else 0
        duration = int(int(duration_ticks) / 10_000_000) if duration_ticks else 0
        async with async_session() as s:
            await _update_progress(s, user.id, media_id, position, duration)

    return Response(status_code=204)


@router.post("/Sessions/Playing/Stopped")
async def sessions_stopped(request: Request, user: User = Depends(get_jellyfin_user),
                           db: AsyncSession = Depends(get_db)):
    """播放停止上报。"""
    body = await request.json()
    item_id = body.get("ItemId", "")
    ticks = body.get("PlaybackPositionTicks", 0)

    media_id = await _progress_media_id_for_item(db, item_id)
    if media_id:
        position = int(int(ticks) / 10_000_000) if ticks else 0
        async with async_session() as s:
            await _update_progress(s, user.id, media_id, position, 0)

    return Response(status_code=204)


# ─── 帮助函数 ──────────────────────────────────────────────────

async def _update_progress(db: AsyncSession, user_id: int, media_id: int,
                           position: int, duration: int, finished: bool = False):
    """为 Jellyfin 进度上报保存播放进度。"""
    await upsert_watch_progress(
        db,
        user_id=user_id,
        media_id=media_id,
        position_seconds=position,
        duration_seconds=duration,
        is_finished=finished,
        update_zero_duration=False,
        use_latest_when_file_missing=True,
    )
