"""将本项目的数据库模型映射为 Jellyfin API DTO。"""

import os
import hashlib

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.models.media import MediaItem, MediaFile, MediaStream
from app.models.library import MediaLibrary
from app.jellyfin.dto import (
    UserDto,
    BaseItemDto,
    MediaSourceInfo,
    MediaStream as JfMediaStream,

)
from app.services.image_cache_service import local_image_abs


def _resolve_poster(item_id: int, poster_path: str | None) -> str:
    if not poster_path:
        return ""
    normalized = poster_path.replace("\\", "/")
    if normalized.startswith("posters/"):
        return f"/posters/{normalized.replace('posters/', '', 1)}"
    return f"/posters/{item_id}_poster.jpg"


def _resolve_backdrop(item_id: int, backdrop_path: str | None) -> str:
    if not backdrop_path:
        return ""
    normalized = backdrop_path.replace("\\", "/")
    if normalized.startswith("posters/"):
        return f"/posters/{normalized.replace('posters/', '', 1)}"
    return f"/posters/{item_id}_backdrop.jpg"


def _str_id(val: int) -> str:
    return str(val)


def _image_tag(item_id: int, image_type: str, path: str | None) -> str:
    """基于海报文件修改时间生成 tag——文件更新后 tag 自动变化，浏览器缓存失效。
    image_type: 'Primary' | 'Backdrop'
    """
    if not path:
        return ""
    fpath = local_image_abs(path)
    try:
        if not fpath:
            return ""
        mtime = os.path.getmtime(fpath)
    except OSError:
        return ""
    raw = f"{item_id}_{image_type}_{path}_{mtime}"
    return hashlib.md5(raw.encode()).hexdigest()[:16]


def _ticks(seconds: float | None) -> int:
    if not seconds:
        return 0
    return int(float(seconds) * 10_000_000)


def _language_label(language: str | None) -> str:
    value = (language or "").lower()
    labels = {
        "chi": "Chinese",
        "zho": "Chinese",
        "zh": "Chinese",
        "chs": "Chinese Simplified",
        "cht": "Chinese Traditional",
        "eng": "English",
        "en": "English",
        "jpn": "Japanese",
        "jap": "Japanese",
        "ja": "Japanese",
        "kor": "Korean",
        "ko": "Korean",
    }
    return labels.get(value, value.upper() if value else "Unknown")


def _stream_display_title(ms: MediaStream) -> str:
    if ms.stream_type != "subtitle":
        return ms.display_title or ms.codec or ""

    codec = (ms.codec or "sub").upper()
    title = (ms.display_title or "").strip()
    if ms.is_external and ms.file_path:
        filename = os.path.basename(ms.file_path)
        if filename:
            return filename
    parts = []
    if title:
        parts.append(title)
    language = _language_label(ms.language)
    if language and language != "Unknown" and language.lower() not in {p.lower() for p in parts}:
        parts.append(language)
    if codec and codec.lower() not in {p.lower() for p in parts}:
        parts.append(codec)
    if ms.is_default:
        parts.append("Default")
    if ms.is_forced:
        parts.append("Forced")
    return " - ".join(parts) if parts else f"Subtitle {ms.stream_index}"


def map_stream(ms: MediaStream) -> JfMediaStream:
    st_map = {"video": "Video", "audio": "Audio", "subtitle": "Subtitle"}
    return JfMediaStream(
        Codec=ms.codec or "",
        DisplayTitle=_stream_display_title(ms),
        Type=st_map.get(ms.stream_type, "Video"),
        Index=ms.stream_index,
        IsDefault=ms.is_default,
        IsForced=ms.is_forced,
        IsExternal=bool(ms.is_external),
        Width=ms.width or 0,
        Height=ms.height or 0,
        BitRate=ms.bitrate or 0,
        BitDepth=ms.bit_depth or 8,
        Channels=ms.channels or 0,
        SampleRate=ms.sample_rate or 0,
        Language=ms.language or "",
        Profile=ms.profile or "",
        Path=ms.file_path if ms.is_external else "",
    )


async def map_media_source(db: AsyncSession, file_record: MediaFile, media_id: int,
                            direct_url: str, transcode_url: str,
                            needs_transcode: bool, force_video: bool,
                            streams: list[MediaStream] | None = None) -> MediaSourceInfo:
    """从 MediaStream 表读取完整流信息构建 MediaSourceInfo。"""
    if streams is None:
        r = await db.execute(
            select(MediaStream).where(MediaStream.media_file_id == file_record.id)
            .order_by(MediaStream.stream_index)
        )
        streams = list(r.scalars().all())

    jf_streams = [map_stream(s) for s in streams]
    v_streams = [s for s in jf_streams if s.Type == "Video"]
    a_streams = [s for s in jf_streams if s.Type == "Audio"]
    v = v_streams[0] if v_streams else JfMediaStream()

    ext = os.path.splitext(file_record.file_path)[1].lower()
    container_map = {".mp4": "mp4", ".mkv": "mkv", ".avi": "avi",
                     ".mov": "mov", ".webm": "webm", ".ts": "ts", ".flv": "flv"}

    return MediaSourceInfo(
        Id=_str_id(file_record.id),
        Name=file_record.file_name or os.path.basename(file_record.file_path),
        Path=direct_url,
        Protocol="Http",
        Container=container_map.get(ext, "mkv"),
        Size=file_record.file_size or 0,
        RunTimeTicks=_ticks(file_record.duration),
        # DirectStream: 视频 copy 是可用的（客户端支持 HEVC 就用 copy，不支持就回退到 TranscodingUrl）
        SupportsDirectPlay=not needs_transcode,
        SupportsDirectStream=True,
        # TranscodingUrl 里 force_video=1 是兜底方案
        SupportsTranscoding=True,
        VideoStream=v,
        AudioStreams=a_streams,
        DefaultAudioStreamIndex=a_streams[0].Index if a_streams else 0,
        MediaStreams=jf_streams,
    )


def map_library(lib: MediaLibrary) -> BaseItemDto:
    type_map = {"movie": "movies", "tv": "tvshows"}
    return BaseItemDto(
        Name=lib.name,
        Id=_str_id(lib.id),
        Type="CollectionFolder",
        CollectionType=type_map.get(lib.type, "movies"),
        IsFolder=True,
    )


def map_media_item(item: MediaItem) -> BaseItemDto:
    type_map = {"movie": "Movie", "tv": "Series", "episode": "Episode"}
    jf_type = type_map.get(item.type, "Movie")

    image_tags = {}
    if item.poster_path:
        tag = _image_tag(item.id, "Primary", item.poster_path)
        if tag:
            image_tags["Primary"] = tag
    if item.backdrop_path:
        tag = _image_tag(item.id, "Backdrop", item.backdrop_path)
        if tag:
            image_tags["Backdrop"] = tag

    is_video_folder = item.type == "tv"
    return BaseItemDto(
        Name=item.title or "",
        Id=_str_id(item.id),
        Type=jf_type,
        MediaType="Video",
        Overview=item.overview or "",
        PremiereDate=item.release_date.isoformat() if item.release_date else "",
        ProductionYear=item.release_date.year if item.release_date else 0,
        CommunityRating=float(item.vote_average) if item.vote_average else 0.0,
        # TMDB runtime 是分钟，转成秒再转 ticks
        RunTimeTicks=_ticks(item.runtime * 60) if item.runtime else 0,
        ImageTags=image_tags,
        ImageBlurHashes={},
        ParentId=_str_id(item.library_id),
        IsFolder=is_video_folder,
    )


def map_user(user: User, server_id: str) -> UserDto:
    return UserDto(
        Name=user.username,
        ServerId=server_id,
        Id=_str_id(user.id),
        HasPassword=True,
        LastActivityDate=user.created_at.isoformat() if user.created_at else "",
    )
