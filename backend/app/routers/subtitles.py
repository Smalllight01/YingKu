import os
import asyncio
import uuid
import re
import html
import time
import io
import zipfile
from urllib.parse import urlencode
import httpx
from fastapi import APIRouter, Depends, HTTPException, status, Request
from fastapi.responses import FileResponse, Response
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.database import async_session, get_db
from app.middleware.auth import get_current_user, get_current_user_for_streaming
from app.middleware.auth import create_stream_token
from app.models.user import User
from app.schemas.subtitle import SubtitleDownloadRequest, SubtitleDownloadResponse, SubtitleResponse, SubtitleSearchRequest, SubtitleSearchResult
from app.services.subtitle_service import EXTERNAL_STREAM_INDEX_OFFSET, get_subtitles_for_media

router = APIRouter(prefix="/subtitles", tags=["字幕"])

TEXT_TRACK_EXTENSIONS = {".vtt", ".srt", ".ass", ".ssa"}
EMBEDDED_TEXT_CODECS = {"subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text"}
EMBEDDED_SUBTITLE_CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(settings.HLS_CACHE_DIR)), "subtitle_cache")
_subtitle_cache_locks: dict[str, asyncio.Lock] = {}
_subtitle_extract_jobs: dict[str, dict] = {}


def _normalize_newlines(content: str) -> str:
    return content.replace("\r\n", "\n").replace("\r", "\n")


def _decode_subtitle_bytes(content: bytes) -> str:
    """Decode common subtitle encodings without corrupting UTF-16 files."""
    if content.startswith(b"\xef\xbb\xbf"):
        return content.decode("utf-8-sig", errors="replace")
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        return content.decode("utf-16", errors="replace")

    sample = content[:256]
    if sample.count(b"\x00") > max(4, len(sample) // 10):
        for encoding in ("utf-16-le", "utf-16-be"):
            try:
                return content.decode(encoding)
            except UnicodeDecodeError:
                pass

    for encoding in ("utf-8", "gb18030", "big5"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            pass
    return content.decode("utf-8", errors="replace")


def _ensure_vtt(content: str) -> str:
    content = _normalize_newlines(content).lstrip("\ufeff")
    if content.lstrip().startswith("WEBVTT"):
        return content if content.endswith("\n") else content + "\n"
    return "WEBVTT\n\n" + content.lstrip("\n").rstrip() + "\n"


def _srt_to_vtt(content: str) -> str:
    """Convert SRT subtitle content to WebVTT format."""
    content = _normalize_newlines(content).lstrip("\ufeff")
    if content.lstrip().startswith("WEBVTT"):
        return _ensure_vtt(content)

    def replace_timestamp(match: re.Match[str]) -> str:
        hour, minute, second, millisecond = match.groups()
        return f"{int(hour):02d}:{minute}:{second}.{millisecond}"

    # SRT: 1\n00:00:01,000 --> 00:00:04,000\nText\n\n
    # VTT: WEBVTT\n\n1\n00:00:01.000 --> 00:00:04.000\nText\n\n
    content = re.sub(r"(\d{1,2}):(\d{2}):(\d{2}),(\d{3})", replace_timestamp, content)
    return _ensure_vtt(content)


def _ass_time_to_vtt(value: str) -> str | None:
    match = re.match(r"\s*(\d+):(\d{1,2}):(\d{1,2})(?:[.](\d{1,3}))?\s*$", value)
    if not match:
        return None
    hour, minute, second, fraction = match.groups()
    if not fraction:
        millisecond = 0
    elif len(fraction) == 1:
        millisecond = int(fraction) * 100
    elif len(fraction) == 2:
        # ASS/SSA timestamps use centiseconds.
        millisecond = int(fraction) * 10
    else:
        millisecond = int(fraction[:3])
    return f"{int(hour):02d}:{int(minute):02d}:{int(second):02d}.{millisecond:03d}"


def _clean_ass_text(text: str) -> str:
    text = text.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ")
    text = re.sub(r"\{[^}]*\}", "", text)
    text = re.sub(r"\\[A-Za-z]+\d*", "", text)
    lines = [html.escape(line.strip(), quote=False) for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _ass_to_vtt(content: str) -> str:
    """Convert text-based ASS/SSA dialogue events to WebVTT."""
    content = _normalize_newlines(content).lstrip("\ufeff")
    cues: list[tuple[str, str, str]] = []
    in_events = False
    fields: list[str] = []

    for raw_line in content.split("\n"):
        line = raw_line.strip()
        lower = line.lower()
        if not line or line.startswith(";"):
            continue

        if line.startswith("[") and line.endswith("]"):
            in_events = lower == "[events]"
            continue
        if not in_events:
            continue

        if lower.startswith("format:"):
            fields = [part.strip().lower() for part in line.split(":", 1)[1].split(",")]
            continue
        if not lower.startswith("dialogue:"):
            continue

        data = line.split(":", 1)[1].lstrip()
        if fields:
            values = data.split(",", len(fields) - 1)
            if len(values) < len(fields):
                continue
            event = {name: values[index].strip() for index, name in enumerate(fields)}
            start_raw = event.get("start")
            end_raw = event.get("end")
            text_raw = event.get("text", "")
        else:
            # Common ASS fallback: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
            values = data.split(",", 9)
            if len(values) < 10:
                continue
            start_raw, end_raw, text_raw = values[1].strip(), values[2].strip(), values[9]

        start = _ass_time_to_vtt(start_raw or "")
        end = _ass_time_to_vtt(end_raw or "")
        text = _clean_ass_text(text_raw)
        if start and end and text:
            cues.append((start, end, text))

    lines = ["WEBVTT", ""]
    for index, (start, end, text) in enumerate(cues, start=1):
        lines.append(str(index))
        lines.append(f"{start} --> {end}")
        lines.extend(text.split("\n"))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _subtitle_text_to_vtt(content: str, ext: str) -> str:
    if ext == ".vtt":
        return _ensure_vtt(content)
    if ext == ".srt":
        return _srt_to_vtt(content)
    if ext in (".ass", ".ssa"):
        return _ass_to_vtt(content)
    raise HTTPException(status_code=415, detail="该字幕格式暂不支持转换为 WebVTT")


def _vtt_response(content: str) -> Response:
    return Response(
        content=content,
        media_type="text/vtt; charset=utf-8",
        headers={"Access-Control-Allow-Origin": "*"},
    )


def _configured_subtitle_provider(provider: str | None = None) -> str:
    value = (provider or "default").strip().lower()
    if value in ("", "default", "auto"):
        value = (settings.SUBTITLE_API_PROVIDER or "assrt").strip().lower()
    return value


async def _assrt_request(client: httpx.AsyncClient, path: str, params: dict) -> dict:
    if not settings.ASSRT_API_TOKEN:
        raise HTTPException(status_code=400, detail="ASSRT API token is not configured")
    request_params = {"token": settings.ASSRT_API_TOKEN, **params}
    try:
        res = await client.get(f"{settings.ASSRT_API_BASE_URL.rstrip('/')}{path}", params=request_params)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"ASSRT request failed: {str(exc)[:160]}")
    if res.status_code >= 400:
        raise HTTPException(status_code=res.status_code, detail=f"ASSRT request failed: {res.text[:200]}")
    data = res.json()
    if int(data.get("status", 0) or 0) != 0:
        raise HTTPException(status_code=502, detail=data.get("errmsg") or "ASSRT API returned an error")
    return data


def _assrt_text_files(item: dict) -> list[dict]:
    files = item.get("filelist") or []
    return [
        file_info for file_info in files
        if os.path.splitext(file_info.get("f", ""))[1].lower() in TEXT_TRACK_EXTENSIONS
        and file_info.get("url")
    ]


async def _search_assrt_subtitles(body: SubtitleSearchRequest) -> list[SubtitleSearchResult]:
    keyword = body.title
    if body.year and body.year not in keyword:
        keyword = f"{keyword} {body.year}"
    async with httpx.AsyncClient(timeout=20.0) as client:
        data = await _assrt_request(client, "/sub/search", {"q": keyword, "is_file": 0})
        results: list[SubtitleSearchResult] = []
        for item in (data.get("sub", {}).get("subs") or [])[:20]:
            subtitle_id = item.get("id")
            if subtitle_id is None:
                continue
            text_files = _assrt_text_files(item)
            if not text_files:
                try:
                    detail_data = await _assrt_request(client, "/sub/detail", {"id": subtitle_id})
                except HTTPException:
                    continue
                detail = detail_data.get("sub", {}).get("subs", [])
                if detail:
                    text_files = _assrt_text_files(detail[0])
            if not text_files:
                continue
            title = text_files[0].get("f") or item.get("native_name") or item.get("videoname") or item.get("filename") or body.title
            results.append(SubtitleSearchResult(
                provider="assrt",
                file_id=int(subtitle_id),
                title=title,
                language=item.get("lang", {}).get("desc") or body.language,
                release_name=item.get("videoname") or item.get("revision"),
            ))
            if len(results) >= 12:
                break
    return results


async def _download_assrt_url(client: httpx.AsyncClient, url: str) -> bytes:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
        "Accept": "*/*",
        "Referer": "https://secure.assrt.net/",
    }
    last_status = None
    try:
        res = await client.get(url, headers=headers)
    except httpx.HTTPError:
        raise HTTPException(status_code=502, detail="ASSRT subtitle file download failed (network error)")
    last_status = res.status_code
    if res.status_code < 400:
        return res.content
    raise HTTPException(status_code=502, detail=f"ASSRT subtitle file download failed ({last_status or 'network error'})")


async def _download_assrt_subtitle(body: SubtitleDownloadRequest) -> SubtitleDownloadResponse:
    if not body.file_id:
        raise HTTPException(status_code=400, detail="ASSRT subtitle id is required")
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        data = await _assrt_request(client, "/sub/detail", {"id": body.file_id})
        detail = data.get("sub", {}).get("subs", [])
        if not detail:
            raise HTTPException(status_code=404, detail="ASSRT subtitle detail not found")
        sub = detail[0]
        text_files = _assrt_text_files(sub)
        if not text_files:
            raise HTTPException(status_code=415, detail="ASSRT result has no supported text subtitle")
        content_bytes = b""
        file_name = body.file_name or f"assrt-{body.file_id}.srt"
        last_error = "ASSRT download url not found"
        for selected in text_files:
            download_url = selected.get("url")
            if not download_url:
                continue
            file_name = selected.get("f") or sub.get("native_name") or file_name
            try:
                content_bytes = await _download_assrt_url(client, download_url)
                break
            except HTTPException as exc:
                last_error = str(exc.detail)
                content_bytes = b""
        if not content_bytes:
            raise HTTPException(status_code=502, detail=last_error)

    if zipfile.is_zipfile(io.BytesIO(content_bytes)):
        with zipfile.ZipFile(io.BytesIO(content_bytes)) as archive:
            candidates = [
                name for name in archive.namelist()
                if os.path.splitext(name)[1].lower() in TEXT_TRACK_EXTENSIONS
            ]
            if not candidates:
                raise HTTPException(status_code=415, detail="Downloaded archive has no supported subtitle file")
            file_name = os.path.basename(candidates[0]) or file_name
            content_bytes = archive.read(candidates[0])

    ext = os.path.splitext(file_name or "")[1].lower() or ".srt"
    if ext not in TEXT_TRACK_EXTENSIONS:
        raise HTTPException(status_code=415, detail=f"ASSRT result is not a supported text subtitle: {ext}")
    text = _decode_subtitle_bytes(content_bytes)
    return SubtitleDownloadResponse(
        label=file_name,
        language=body.language or "chi",
        content=_subtitle_text_to_vtt(text, ext),
    )


def _can_serve_as_text_track(subtitle: dict) -> bool:
    source = subtitle.get("source")
    if source == "embedded":
        codec = (subtitle.get("codec") or "").lower()
        return not codec or codec in EMBEDDED_TEXT_CODECS
    ext = os.path.splitext(subtitle.get("file_path", ""))[1].lower()
    return ext in TEXT_TRACK_EXTENSIONS


def _embedded_cache_path(media_id: int, stream_idx: int) -> str:
    os.makedirs(EMBEDDED_SUBTITLE_CACHE_DIR, exist_ok=True)
    return os.path.join(EMBEDDED_SUBTITLE_CACHE_DIR, f"{media_id}_{stream_idx}.vtt")


def _subtitle_cache_path(media_id: int, file_id: int, stream_idx: int, ext: str = ".vtt") -> str:
    cache_dir = os.path.join(EMBEDDED_SUBTITLE_CACHE_DIR, str(media_id), str(file_id))
    os.makedirs(cache_dir, exist_ok=True)
    return os.path.join(cache_dir, f"{stream_idx}{ext}")


def _subtitle_window_cache_path(media_id: int, file_id: int, stream_idx: int, start: int, duration: int) -> str:
    cache_dir = os.path.join(EMBEDDED_SUBTITLE_CACHE_DIR, str(media_id), str(file_id), "windows")
    os.makedirs(cache_dir, exist_ok=True)
    return os.path.join(cache_dir, f"{stream_idx}_{start}_{duration}.vtt")


def _subtitle_job_key(media_id: int, file_id: int, stream_idx: int) -> str:
    return f"{media_id}:{file_id}:{stream_idx}"


def _cache_lock(path: str) -> asyncio.Lock:
    lock = _subtitle_cache_locks.get(path)
    if lock is None:
        lock = asyncio.Lock()
        _subtitle_cache_locks[path] = lock
    return lock


def _vtt_file_has_cues(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            return b"-->" in f.read(1024 * 1024)
    except OSError:
        return False


def _subtitle_complete_path(cache_path: str) -> str:
    return cache_path + ".complete"


def _subtitle_cache_is_ready(cache_path: str) -> bool:
    return (
        os.path.isfile(cache_path)
        and os.path.getsize(cache_path) > 0
        and os.path.isfile(_subtitle_complete_path(cache_path))
        and _vtt_file_has_cues(cache_path)
    )


def _parse_vtt_timestamp(value: str) -> float | None:
    match = re.match(r"(?:(\d+):)?(\d{2}):(\d{2})\.(\d{3})", value.strip())
    if not match:
        return None
    hour = int(match.group(1) or 0)
    minute = int(match.group(2))
    second = int(match.group(3))
    millisecond = int(match.group(4))
    return hour * 3600 + minute * 60 + second + millisecond / 1000


def _format_vtt_timestamp(seconds: float) -> str:
    seconds = max(0, seconds)
    total_ms = int(round(seconds * 1000))
    ms = total_ms % 1000
    total_sec = total_ms // 1000
    sec = total_sec % 60
    total_min = total_sec // 60
    minute = total_min % 60
    hour = total_min // 60
    return f"{hour:02d}:{minute:02d}:{sec:02d}.{ms:03d}"


def _shift_vtt_timestamps(text: str, offset_seconds: float) -> str:
    shifted: list[str] = []
    for line in _normalize_newlines(text).split("\n"):
        if "-->" not in line:
            shifted.append(line)
            continue
        start_raw, end_raw = line.split("-->", 1)
        end_parts = end_raw.strip().split(maxsplit=1)
        start = _parse_vtt_timestamp(start_raw)
        end = _parse_vtt_timestamp(end_parts[0] if end_parts else "")
        if start is None or end is None:
            shifted.append(line)
            continue
        settings = f" {end_parts[1]}" if len(end_parts) > 1 else ""
        shifted.append(
            f"{_format_vtt_timestamp(start + offset_seconds)} --> "
            f"{_format_vtt_timestamp(end + offset_seconds)}{settings}"
        )
    return "\n".join(shifted)


def _subtitle_tmp_paths(cache_path: str) -> list[str]:
    cache_dir = os.path.dirname(cache_path)
    prefix = os.path.basename(cache_path) + ".tmp."
    try:
        names = os.listdir(cache_dir)
    except OSError:
        return []
    paths = [os.path.join(cache_dir, name) for name in names if name.startswith(prefix)]
    def mtime(path: str) -> float:
        try:
            return os.path.getmtime(path)
        except OSError:
            return 0

    return sorted(paths, key=mtime, reverse=True)


def _cleanup_subtitle_tmp_files(cache_path: str, max_age_seconds: int = 300) -> None:
    now = time.time()
    for tmp_path in _subtitle_tmp_paths(cache_path):
        try:
            if now - os.path.getmtime(tmp_path) >= max_age_seconds:
                os.remove(tmp_path)
        except OSError:
            pass


def _subtitle_status(media_id: int, file_id: int, stream_idx: int) -> dict:
    cache_path = _subtitle_cache_path(media_id, file_id, stream_idx)
    if _subtitle_cache_is_ready(cache_path):
        return {
            "status": "ready",
            "ready": True,
            "detail": None,
            "media_id": media_id,
            "file_id": file_id,
            "stream_index": stream_idx,
            "updated_at": time.time(),
        }

    key = _subtitle_job_key(media_id, file_id, stream_idx)
    job = _subtitle_extract_jobs.get(key)
    if not job:
        return {
            "status": "idle",
            "ready": False,
            "detail": None,
            "media_id": media_id,
            "file_id": file_id,
            "stream_index": stream_idx,
            "updated_at": time.time(),
        }

    return {
        "status": job.get("status", "idle"),
        "ready": False,
        "detail": job.get("detail"),
        "media_id": media_id,
        "file_id": file_id,
        "stream_index": stream_idx,
        "updated_at": job.get("updated_at", time.time()),
    }


async def _run_subtitle_extract_job(media_id: int, file_id: int, stream_idx: int) -> None:
    key = _subtitle_job_key(media_id, file_id, stream_idx)
    _subtitle_extract_jobs[key] = {
        "status": "running",
        "detail": None,
        "updated_at": time.time(),
    }
    try:
        async with async_session() as db:
            await _extract_embedded_subtitle_vtt(db, media_id, file_id, stream_idx)
        _subtitle_extract_jobs[key] = {
            "status": "ready",
            "detail": None,
            "updated_at": time.time(),
        }
    except HTTPException as exc:
        _subtitle_extract_jobs[key] = {
            "status": "error",
            "detail": exc.detail,
            "updated_at": time.time(),
        }
    except Exception as exc:
        _subtitle_extract_jobs[key] = {
            "status": "error",
            "detail": str(exc)[:500],
            "updated_at": time.time(),
        }


def _ensure_subtitle_extract_job(media_id: int, file_id: int, stream_idx: int) -> dict:
    status = _subtitle_status(media_id, file_id, stream_idx)
    if status["status"] == "ready":
        return status
    if status["status"] in ("queued", "running"):
        return status

    key = _subtitle_job_key(media_id, file_id, stream_idx)
    job = _subtitle_extract_jobs.get(key)
    task = job.get("task") if job else None
    if task and not task.done():
        return status

    task = asyncio.create_task(_run_subtitle_extract_job(media_id, file_id, stream_idx))
    _subtitle_extract_jobs[key] = {
        "status": "queued",
        "detail": None,
        "task": task,
        "updated_at": time.time(),
    }
    return _subtitle_status(media_id, file_id, stream_idx)


def _subtitles_relative_index(target: dict, all_subs: list[dict]) -> int:
    embedded = [s for s in all_subs if s.get("source") == "embedded"]
    for idx, s in enumerate(embedded):
        if s["id"] == target["id"]:
            return idx
    return 0


async def _media_file_input_url(db: AsyncSession, media_id: int, file_id: int) -> tuple[str, object]:
    from app.models.media import MediaFile, MediaItem as MediaItemModel
    from app.models.library import MediaLibrary
    from app.models.settings import WebDAVConfig
    from app.services.webdav_service import get_alist_raw_url

    file_result = await db.execute(
        select(MediaFile).where(
            MediaFile.id == file_id,
            MediaFile.media_item_id == media_id,
        )
    )
    mf = file_result.scalar_one_or_none()
    if not mf:
        raise HTTPException(status_code=404, detail="Media file not found")

    input_url = mf.file_path
    item_result = await db.execute(select(MediaItemModel).where(MediaItemModel.id == media_id))
    item = item_result.scalar_one_or_none()
    if item:
        lib_result = await db.execute(select(MediaLibrary).where(MediaLibrary.id == item.library_id))
        lib = lib_result.scalar_one_or_none()
        if lib and lib.webdav_config_id:
            config_result = await db.execute(select(WebDAVConfig).where(WebDAVConfig.id == lib.webdav_config_id))
            config = config_result.scalar_one_or_none()
            if config:
                raw = await get_alist_raw_url(config, mf.file_path)
                if raw:
                    input_url = raw
    return input_url, mf


async def _read_external_subtitle(db: AsyncSession, media_id: int, subtitle_id: int) -> tuple[bytes, str]:
    from app.models.media import MediaItem
    from app.models.library import MediaLibrary
    from app.models.settings import WebDAVConfig
    from app.models.subtitle import Subtitle
    from app.services.webdav_service import _make_webdav_client, _resolve_url, decrypt_password

    result = await db.execute(
        select(Subtitle).where(
            Subtitle.id == subtitle_id,
            Subtitle.media_item_id == media_id,
        )
    )
    subtitle = result.scalar_one_or_none()
    if not subtitle or not subtitle.file_path:
        raise HTTPException(status_code=404, detail="Subtitle not found")

    ext = os.path.splitext(subtitle.file_path)[1].lower()
    if subtitle.source in ("local", "external", "opensubtitles") and os.path.isfile(subtitle.file_path):
        with open(subtitle.file_path, "rb") as f:
            return f.read(), ext

    if subtitle.source == "webdav":
        item_result = await db.execute(select(MediaItem).where(MediaItem.id == media_id))
        item = item_result.scalar_one_or_none()
        if item:
            lib_result = await db.execute(select(MediaLibrary).where(MediaLibrary.id == item.library_id))
            lib = lib_result.scalar_one_or_none()
            if lib and lib.webdav_config_id:
                config_result = await db.execute(select(WebDAVConfig).where(WebDAVConfig.id == lib.webdav_config_id))
                config = config_result.scalar_one_or_none()
                if config:
                    full_url = _resolve_url(config.url, subtitle.file_path)
                    password = decrypt_password(config.password_encrypted) if config.password_encrypted else None
                    async with _make_webdav_client(config.username, password) as client:
                        resp = await client.get(full_url)
                        content = resp.content
                        status_code = resp.status_code
                        await resp.aclose()
                    if status_code < 400:
                        return content, ext

    raise HTTPException(status_code=404, detail="Subtitle file not found")


async def _extract_embedded_subtitle_vtt(db: AsyncSession, media_id: int, file_id: int, stream_idx: int) -> str:
    from app.models.media import MediaStream
    from app.services.transcode_service import _find_ffmpeg
    import logging
    import subprocess

    stream_result = await db.execute(
        select(MediaStream).where(
            MediaStream.media_file_id == file_id,
            MediaStream.stream_type == "subtitle",
            MediaStream.stream_index == stream_idx,
            MediaStream.is_external == False,
        )
    )
    stream = stream_result.scalar_one_or_none()
    if not stream:
        raise HTTPException(status_code=404, detail="Subtitle stream not found")

    codec = (stream.codec or "").lower()
    if codec and codec not in EMBEDDED_TEXT_CODECS:
        raise HTTPException(status_code=415, detail="Embedded subtitle requires burn-in transcoding")

    cache_path = _subtitle_cache_path(media_id, file_id, stream_idx)
    if _subtitle_cache_is_ready(cache_path):
        return cache_path
    if os.path.isfile(cache_path):
        try:
            os.remove(cache_path)
        except OSError:
            pass
    complete_path = _subtitle_complete_path(cache_path)
    if os.path.isfile(complete_path):
        try:
            os.remove(complete_path)
        except OSError:
            pass

    async with _cache_lock(cache_path):
        if _subtitle_cache_is_ready(cache_path):
            return cache_path
        _cleanup_subtitle_tmp_files(cache_path)
        if os.path.isfile(cache_path):
            try:
                os.remove(cache_path)
            except OSError:
                pass
        if os.path.isfile(complete_path):
            try:
                os.remove(complete_path)
            except OSError:
                pass

        input_url, _ = await _media_file_input_url(db, media_id, file_id)
        tmp_path = cache_path + ".tmp." + uuid.uuid4().hex[:8]
        cmd = [
            _find_ffmpeg(), "-nostdin", "-y",
            "-loglevel", "error",
            "-user_agent", "Mozilla/5.0",
            "-analyzeduration", "5000000", "-probesize", "50000000",
            "-i", input_url,
            "-map", f"0:{stream_idx}",
            "-vn", "-an",
            "-c:s", "webvtt",
            "-f", "webvtt",
            tmp_path,
        ]
        log = logging.getLogger("subtitles")
        log.info(f"[subtitle:vtt] media={media_id} file={file_id} stream={stream_idx} codec={codec}")
        try:
            proc = await asyncio.get_running_loop().run_in_executor(
                None,
                lambda: subprocess.run(cmd, capture_output=True, timeout=1200),
            )
            stderr = proc.stderr.decode(errors="replace")[:1000] if proc.stderr else ""
            if proc.returncode != 0 or not os.path.isfile(tmp_path) or os.path.getsize(tmp_path) == 0:
                log.error(f"[subtitle:vtt] ffmpeg failed exit={proc.returncode}: {stderr}")
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
                raise HTTPException(status_code=500, detail=f"Subtitle extraction failed: {stderr}")
            if not _vtt_file_has_cues(tmp_path):
                log.error(f"[subtitle:vtt] ffmpeg produced cue-less file: {stderr}")
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
                raise HTTPException(status_code=500, detail="Subtitle extraction produced no cues")
            os.replace(tmp_path, cache_path)
            with open(complete_path, "w", encoding="utf-8") as f:
                f.write("complete\n")
            log.info(f"[subtitle:vtt] cached media={media_id} file={file_id} stream={stream_idx}")
            return cache_path
        except subprocess.TimeoutExpired:
            log.error(f"[subtitle:vtt] timed out media={media_id} file={file_id} stream={stream_idx}")
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            raise HTTPException(status_code=500, detail="Embedded subtitle extraction timed out")


async def _extract_embedded_subtitle_window_vtt(
    db: AsyncSession,
    media_id: int,
    file_id: int,
    stream_idx: int,
    start_seconds: int,
    duration_seconds: int,
) -> str:
    from app.models.media import MediaStream
    from app.services.transcode_service import _find_ffmpeg
    import logging
    import subprocess

    start_seconds = max(0, int(start_seconds))
    duration_seconds = max(60, min(1800, int(duration_seconds)))
    cache_path = _subtitle_window_cache_path(media_id, file_id, stream_idx, start_seconds, duration_seconds)
    if _subtitle_cache_is_ready(cache_path):
        return cache_path

    stream_result = await db.execute(
        select(MediaStream).where(
            MediaStream.media_file_id == file_id,
            MediaStream.stream_type == "subtitle",
            MediaStream.stream_index == stream_idx,
            MediaStream.is_external == False,
        )
    )
    stream = stream_result.scalar_one_or_none()
    if not stream:
        raise HTTPException(status_code=404, detail="Subtitle stream not found")

    codec = (stream.codec or "").lower()
    if codec and codec not in EMBEDDED_TEXT_CODECS:
        raise HTTPException(status_code=415, detail="Embedded subtitle requires burn-in transcoding")

    async with _cache_lock(cache_path):
        if _subtitle_cache_is_ready(cache_path):
            return cache_path

        complete_path = _subtitle_complete_path(cache_path)
        for path in (cache_path, complete_path):
            if os.path.isfile(path):
                try:
                    os.remove(path)
                except OSError:
                    pass
        _cleanup_subtitle_tmp_files(cache_path)

        input_url, _ = await _media_file_input_url(db, media_id, file_id)
        tmp_path = cache_path + ".tmp." + uuid.uuid4().hex[:8]
        raw_tmp_path = tmp_path + ".raw"
        cmd = [
            _find_ffmpeg(), "-nostdin", "-y",
            "-loglevel", "error",
            "-ss", str(start_seconds),
            "-user_agent", "Mozilla/5.0",
            "-analyzeduration", "5000000", "-probesize", "50000000",
            "-i", input_url,
            "-t", str(duration_seconds),
            "-map", f"0:{stream_idx}",
            "-vn", "-an",
            "-c:s", "webvtt",
            "-f", "webvtt",
            raw_tmp_path,
        ]
        log = logging.getLogger("subtitles")
        log.info(
            f"[subtitle:window] media={media_id} file={file_id} stream={stream_idx} "
            f"start={start_seconds} duration={duration_seconds}"
        )
        try:
            proc = await asyncio.get_running_loop().run_in_executor(
                None,
                lambda: subprocess.run(cmd, capture_output=True, timeout=8),
            )
            stderr = proc.stderr.decode(errors="replace")[:1000] if proc.stderr else ""
            if proc.returncode != 0 or not os.path.isfile(raw_tmp_path):
                log.error(f"[subtitle:window] ffmpeg failed exit={proc.returncode}: {stderr}")
                raise HTTPException(status_code=500, detail=f"Subtitle window extraction failed: {stderr}")

            with open(raw_tmp_path, "rb") as f:
                raw_text = _decode_subtitle_bytes(f.read())
            shifted = _shift_vtt_timestamps(raw_text, start_seconds)
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(shifted)
            if not _vtt_file_has_cues(tmp_path):
                raise HTTPException(status_code=404, detail="No subtitles in this time window")
            os.replace(tmp_path, cache_path)
            with open(complete_path, "w", encoding="utf-8") as f:
                f.write("complete\n")
            return cache_path
        except subprocess.TimeoutExpired:
            log.error(
                f"[subtitle:window] timed out media={media_id} file={file_id} "
                f"stream={stream_idx} start={start_seconds}"
            )
            raise HTTPException(status_code=504, detail="内嵌字幕当前时间段提取超时，请稍后重试或使用外挂字幕")
        finally:
            for path in (tmp_path, raw_tmp_path):
                if os.path.isfile(path):
                    try:
                        os.remove(path)
                    except OSError:
                        pass


@router.get("/{media_id}", response_model=list[SubtitleResponse])
async def list_subtitles(
    media_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    subs = await get_subtitles_for_media(db, media_id)
    responses = []
    for sub in subs:
        resp = SubtitleResponse.model_validate(sub)
        file_id = sub.get("file_id")
        stream_index = sub.get("stream_index")
        token = create_stream_token(current_user.id, media_id=media_id, file_id=file_id)
        if sub.get("playable") and file_id is not None and stream_index is not None:
            resp.content_url = (
                f"/api/subtitles/{media_id}/{file_id}/{stream_index}/stream.vtt"
                f"?{urlencode({'token': token})}"
            )
        else:
            resp.content_url = None
        responses.append(resp)
    return responses


@router.post("/{media_id}/{file_id}/{stream_index}/prepare")
async def prepare_embedded_subtitle(
    media_id: int,
    file_id: int,
    stream_index: int,
    current_user: User = Depends(get_current_user),
):
    if stream_index >= EXTERNAL_STREAM_INDEX_OFFSET:
        return {
            "status": "ready",
            "ready": True,
            "detail": None,
            "media_id": media_id,
            "file_id": file_id,
            "stream_index": stream_index,
        }

    status_payload = _ensure_subtitle_extract_job(media_id, file_id, stream_index)
    token = create_stream_token(current_user.id, media_id=media_id, file_id=file_id)
    status_payload["content_url"] = (
        f"/api/subtitles/{media_id}/{file_id}/{stream_index}/stream.vtt"
        f"?{urlencode({'token': token})}"
    )
    return status_payload


@router.get("/{media_id}/{file_id}/{stream_index}/status")
async def embedded_subtitle_status(
    media_id: int,
    file_id: int,
    stream_index: int,
    current_user: User = Depends(get_current_user),
):
    if stream_index >= EXTERNAL_STREAM_INDEX_OFFSET:
        return {
            "status": "ready",
            "ready": True,
            "detail": None,
            "media_id": media_id,
            "file_id": file_id,
            "stream_index": stream_index,
        }

    status_payload = _subtitle_status(media_id, file_id, stream_index)
    token = create_stream_token(current_user.id, media_id=media_id, file_id=file_id)
    status_payload["content_url"] = (
        f"/api/subtitles/{media_id}/{file_id}/{stream_index}/stream.vtt"
        f"?{urlencode({'token': token})}"
    )
    return status_payload


@router.get("/{media_id}/{file_id}/{stream_index}/stream.vtt")
async def subtitle_stream_vtt(
    media_id: int,
    file_id: int,
    stream_index: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_for_streaming),
):
    if stream_index >= EXTERNAL_STREAM_INDEX_OFFSET:
        subtitle_id = stream_index - EXTERNAL_STREAM_INDEX_OFFSET
        content_bytes, ext = await _read_external_subtitle(db, media_id, subtitle_id)
        if ext not in TEXT_TRACK_EXTENSIONS:
            raise HTTPException(status_code=415, detail="Unsupported subtitle format")
        text = _decode_subtitle_bytes(content_bytes)
        return _vtt_response(_subtitle_text_to_vtt(text, ext))

    cache_path = _subtitle_cache_path(media_id, file_id, stream_index)
    if not _subtitle_cache_is_ready(cache_path):
        status_payload = _ensure_subtitle_extract_job(media_id, file_id, stream_index)
        return Response(
            content='{"detail":"Subtitle extraction is not ready","status":"%s"}' % status_payload["status"],
            media_type="application/json",
            status_code=202,
        )
    return FileResponse(
        cache_path,
        media_type="text/vtt; charset=utf-8",
        headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "public, max-age=86400"},
    )


@router.get("/{media_id}/{file_id}/{stream_index}/window.vtt")
async def subtitle_window_vtt(
    media_id: int,
    file_id: int,
    stream_index: int,
    start: int = 0,
    duration: int = 900,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_for_streaming),
):
    if stream_index >= EXTERNAL_STREAM_INDEX_OFFSET:
        subtitle_id = stream_index - EXTERNAL_STREAM_INDEX_OFFSET
        content_bytes, ext = await _read_external_subtitle(db, media_id, subtitle_id)
        if ext not in TEXT_TRACK_EXTENSIONS:
            raise HTTPException(status_code=415, detail="Unsupported subtitle format")
        text = _decode_subtitle_bytes(content_bytes)
        return _vtt_response(_subtitle_text_to_vtt(text, ext))

    cache_path = await _extract_embedded_subtitle_window_vtt(
        db,
        media_id,
        file_id,
        stream_index,
        start,
        duration,
    )
    return FileResponse(
        cache_path,
        media_type="text/vtt; charset=utf-8",
        headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "public, max-age=86400"},
    )


@router.get("/{media_id}/{subtitle_id}/content")
async def subtitle_content(
    media_id: int,
    subtitle_id: int,
    request: Request,
    format: str = "",
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_for_streaming)
):
    subs = await get_subtitles_for_media(db, media_id)
    subtitle = next((s for s in subs if s["id"] == subtitle_id), None)
    if not subtitle:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="字幕不存在")

    fp = subtitle.get("file_path", "")
    source = subtitle.get("source", "")
    ext = os.path.splitext(fp)[1].lower() if fp else ""

    wants_vtt = format == "vtt" or ext == ".vtt"

    # External local subtitles
    if source in ("local", "external", "opensubtitles") and fp and os.path.isfile(fp):
        if wants_vtt:
            if ext not in TEXT_TRACK_EXTENSIONS:
                raise HTTPException(status_code=415, detail="该字幕格式暂不支持转换为 WebVTT")
            with open(fp, "rb") as f:
                content = _decode_subtitle_bytes(f.read())
            return _vtt_response(_subtitle_text_to_vtt(content, ext))
        return FileResponse(
            fp,
            media_type="text/vtt; charset=utf-8" if ext == ".vtt" else "text/plain; charset=utf-8",
            headers={"Access-Control-Allow-Origin": "*"},
        )

    # WebDAV subtitles
    if source == "webdav" and fp:
        from app.models.media import MediaItem
        from app.models.library import MediaLibrary
        from app.models.settings import WebDAVConfig
        from app.services.webdav_service import _make_webdav_client, _resolve_url, decrypt_password

        item_result = await db.execute(select(MediaItem).where(MediaItem.id == media_id))
        item = item_result.scalar_one_or_none()
        if item:
            lib_result = await db.execute(select(MediaLibrary).where(MediaLibrary.id == item.library_id))
            lib = lib_result.scalar_one_or_none()
            if lib and lib.webdav_config_id:
                config_result = await db.execute(
                    select(WebDAVConfig).where(WebDAVConfig.id == lib.webdav_config_id))
                config = config_result.scalar_one_or_none()
                if config:
                    full_url = _resolve_url(config.url, fp)
                    password = decrypt_password(config.password_encrypted) if config.password_encrypted else None
                    async with _make_webdav_client(config.username, password) as client:
                        resp = await client.get(full_url)
                        if resp.status_code < 400:
                            content_bytes = resp.content
                            await resp.aclose()
                            if wants_vtt:
                                if ext not in TEXT_TRACK_EXTENSIONS:
                                    raise HTTPException(status_code=415, detail="该字幕格式暂不支持转换为 WebVTT")
                                text = _decode_subtitle_bytes(content_bytes)
                                return _vtt_response(_subtitle_text_to_vtt(text, ext))
                            content_type = "text/vtt; charset=utf-8" if ext == ".vtt" else "text/plain; charset=utf-8"
                            return Response(content=content_bytes, media_type=content_type,
                                           headers={"Access-Control-Allow-Origin": "*"})
                        await resp.aclose()
        raise HTTPException(status_code=404, detail="无法获取 WebDAV 字幕")

    # Embedded subtitles: extract with ffmpeg, convert to VTT
    if subtitle.get("source") == "embedded":
        codec = (subtitle.get("codec") or "").lower()
        if codec and codec not in EMBEDDED_TEXT_CODECS:
            raise HTTPException(status_code=415, detail="该内嵌字幕格式不是浏览器可解析的文本字幕")

        from app.models.media import MediaFile, MediaItem as MediaItemModel
        from app.models.library import MediaLibrary
        from app.models.settings import WebDAVConfig
        from app.services.transcode_service import _find_ffmpeg
        from app.services.webdav_service import get_alist_raw_url
        import subprocess

        file_result = await db.execute(
            select(MediaFile)
            .where(MediaFile.media_item_id == media_id)
            .order_by(func.coalesce(MediaFile.season_number, 0), func.coalesce(MediaFile.episode_number, 0), MediaFile.id)
        )
        mf = file_result.scalars().first()
        if not mf:
            raise HTTPException(status_code=404, detail="媒体文件不存在")

        input_url = mf.file_path
        item_model_result = await db.execute(select(MediaItemModel).where(MediaItemModel.id == media_id))
        item_model = item_model_result.scalar_one_or_none()
        if item_model:
            lib_result = await db.execute(select(MediaLibrary).where(MediaLibrary.id == item_model.library_id))
            lib = lib_result.scalar_one_or_none()
            if lib and lib.webdav_config_id:
                config_result = await db.execute(
                    select(WebDAVConfig).where(WebDAVConfig.id == lib.webdav_config_id))
                config = config_result.scalar_one_or_none()
                if config:
                    raw = await get_alist_raw_url(config, mf.file_path)
                    if raw:
                        input_url = raw

        stream_idx = subtitle.get("stream_index", 0)
        codec = (subtitle.get("codec") or "").lower()
        out_path = _embedded_cache_path(media_id, stream_idx)
        if os.path.isfile(out_path) and os.path.getsize(out_path) > 0 and _vtt_file_has_cues(out_path):
            return FileResponse(
                out_path,
                media_type="text/vtt; charset=utf-8",
                headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "public, max-age=86400"},
            )
        if os.path.isfile(out_path):
            try:
                os.remove(out_path)
            except OSError:
                pass

        tmp_path = out_path + ".tmp." + uuid.uuid4().hex[:8]
        cmd = [_find_ffmpeg(), "-y",
               "-user_agent", "Mozilla/5.0",
               "-analyzeduration", "5000000", "-probesize", "50000000",
               "-i", input_url,
               "-map", f"0:{stream_idx}",
               "-vn", "-an",
               "-c:s", "webvtt",
               "-f", "webvtt",
               tmp_path]
        import logging
        _log = logging.getLogger("subtitles")
        _log.info(f"[embedded] media={media_id} stream_idx={stream_idx} codec={codec} cmd={' '.join(cmd)}")
        try:
            proc = await asyncio.get_running_loop().run_in_executor(
                None, lambda: subprocess.run(cmd, capture_output=True, timeout=300))
            if proc.returncode != 0 or not os.path.isfile(tmp_path) or os.path.getsize(tmp_path) == 0:
                stderr = proc.stderr.decode(errors="replace")[:500]
                _log.error(f"[embedded] ffmpeg failed media={media_id} idx={stream_idx} exit={proc.returncode}: {stderr}")
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
                raise HTTPException(status_code=500,
                    detail=f"字幕提取失败 (exit={proc.returncode})")
            if not _vtt_file_has_cues(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
                raise HTTPException(status_code=500, detail="Subtitle extraction produced no cues")
            try:
                os.replace(tmp_path, out_path)
            except OSError:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            if not os.path.isfile(out_path):
                raise HTTPException(status_code=500, detail="字幕缓存写入失败")
            return FileResponse(
                out_path,
                media_type="text/vtt; charset=utf-8",
                headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "public, max-age=86400"},
            )
        except subprocess.TimeoutExpired:
            raise HTTPException(status_code=500, detail="字幕提取超时（源文件较大，请稍后重试）")
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"字幕提取异常: {str(e)[:200]}")

    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="字幕文件不存在")


@router.post("/search")
async def search_subtitles(body: dict, current_user: User = Depends(get_current_user)):
    return {"results": []}


@router.post("/download")
async def download_subtitle(body: dict, current_user: User = Depends(get_current_user)):
    return {"message": "字幕下载功能需要配置 OpenSubtitles API"}
@router.post("/search-online")
async def search_online_subtitles(body: SubtitleSearchRequest, current_user: User = Depends(get_current_user)) -> list[SubtitleSearchResult]:
    provider = _configured_subtitle_provider(body.provider)
    if provider == "assrt":
        return await _search_assrt_subtitles(body)
    if provider != "opensubtitles":
        raise HTTPException(status_code=400, detail="Unsupported subtitle provider")
    if not settings.OPENSUBTITLES_API_KEY:
        raise HTTPException(status_code=400, detail="OpenSubtitles API key is not configured")

    language_map = {
        "chi": "zh-cn",
        "chs": "zh-cn",
        "zh": "zh-cn",
        "zh-cn": "zh-cn",
        "cht": "zh-tw",
        "zh-tw": "zh-tw",
        "zho": "zh-cn",
        "eng": "en",
        "en": "en",
    }
    language = language_map.get((body.language or "chi").lower(), body.language or "zh-cn")
    params = {
        "query": body.title,
        "languages": language,
        "order_by": "downloads",
        "order_direction": "desc",
    }
    if body.year:
        params["year"] = body.year

    headers = {
        "Api-Key": settings.OPENSUBTITLES_API_KEY,
        "User-Agent": settings.OPENSUBTITLES_USER_AGENT,
        "Accept": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            res = await client.get("https://api.opensubtitles.com/api/v1/subtitles", params=params, headers=headers)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"OpenSubtitles request failed: {str(exc)[:160]}")

    if res.status_code >= 400:
        raise HTTPException(status_code=res.status_code, detail=f"OpenSubtitles search failed: {res.text[:200]}")

    data = res.json()
    results: list[SubtitleSearchResult] = []
    for item in data.get("data", [])[:30]:
        attrs = item.get("attributes") or {}
        files = attrs.get("files") or []
        if not files:
            continue
        file_info = files[0] or {}
        file_id = file_info.get("file_id")
        if not file_id:
            continue
        title = (
            file_info.get("file_name")
            or attrs.get("release")
            or attrs.get("feature_details", {}).get("title")
            or body.title
        )
        results.append(SubtitleSearchResult(
            provider="opensubtitles",
            file_id=int(file_id),
            title=title,
            language=attrs.get("language") or language,
            downloads=attrs.get("download_count"),
            hearing_impaired=bool(attrs.get("hearing_impaired")),
            release_name=attrs.get("release"),
        ))
    return results


@router.post("/download-online")
async def download_online_subtitle(body: SubtitleDownloadRequest, current_user: User = Depends(get_current_user)) -> SubtitleDownloadResponse:
    provider = _configured_subtitle_provider(body.provider)
    if provider == "assrt":
        return await _download_assrt_subtitle(body)
    if provider != "opensubtitles":
        raise HTTPException(status_code=400, detail="Unsupported subtitle provider")
    if not settings.OPENSUBTITLES_API_KEY:
        raise HTTPException(status_code=400, detail="OpenSubtitles API key is not configured")
    if not body.file_id:
        raise HTTPException(status_code=400, detail="OpenSubtitles file_id is required")

    headers = {
        "Api-Key": settings.OPENSUBTITLES_API_KEY,
        "User-Agent": settings.OPENSUBTITLES_USER_AGENT,
        "Accept": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            res = await client.post(
                "https://api.opensubtitles.com/api/v1/download",
                json={"file_id": body.file_id},
                headers=headers,
            )
            if res.status_code >= 400:
                raise HTTPException(status_code=res.status_code, detail=f"OpenSubtitles download failed: {res.text[:200]}")
            payload = res.json()
            link = payload.get("link")
            if not link:
                raise HTTPException(status_code=502, detail="OpenSubtitles did not return a download link")
            file_name = payload.get("file_name") or body.file_name or f"opensubtitles-{body.file_id}.srt"
            file_res = await client.get(link)
            if file_res.status_code >= 400:
                raise HTTPException(status_code=file_res.status_code, detail="Subtitle file download failed")
            content_bytes = file_res.content
    except HTTPException:
        raise
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"OpenSubtitles request failed: {str(exc)[:160]}")

    if zipfile.is_zipfile(io.BytesIO(content_bytes)):
        with zipfile.ZipFile(io.BytesIO(content_bytes)) as archive:
            candidates = [
                name for name in archive.namelist()
                if os.path.splitext(name)[1].lower() in TEXT_TRACK_EXTENSIONS
            ]
            if not candidates:
                raise HTTPException(status_code=415, detail="Downloaded archive has no supported subtitle file")
            file_name = os.path.basename(candidates[0]) or file_name
            content_bytes = archive.read(candidates[0])

    ext = os.path.splitext(file_name or "")[1].lower() or ".srt"
    if ext not in TEXT_TRACK_EXTENSIONS:
        ext = ".srt"
    text = _decode_subtitle_bytes(content_bytes)
    return SubtitleDownloadResponse(
        label=file_name or f"opensubtitles-{body.file_id}.srt",
        language=body.language or "chi",
        content=_subtitle_text_to_vtt(text, ext),
    )
