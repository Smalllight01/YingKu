"""HLS transcode, playlist building, segment and subtitle serving."""
import os
import re
import subprocess
import uuid
import shutil
import asyncio
import logging
import time
import glob as _glob
from jose import jwt
from fastapi import APIRouter, Depends, HTTPException, status, Request
from fastapi.responses import Response, FileResponse
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.database import get_db
from app.middleware.auth import create_stream_token, get_current_user_for_streaming
from app.models.user import User
from app.models.media import MediaItem, MediaFile, MediaStream
from app.models.library import MediaLibrary
from app.models.settings import WebDAVConfig
from app.services.transcode_service import (
    _find_ffmpeg,
    _hls_sessions,
    _hls_key_index,
    kill_mp4_session,
    start_hls_transcode,
    probe_subtitle_streams,
)
from app.services.webdav_service import get_alist_raw_url
from app.routers.streaming.direct import _get_file_source
from app.routers.streaming._helpers import (
    vtt_file_has_cues,
    append_query,
    playlist_response,
    inject_hls_segment_token,
    validate_hls_token_scope,
)

logger = logging.getLogger(__name__)

router = APIRouter()

_transcode_locks: dict[str, asyncio.Lock] = {}


def _hls_time() -> int:
    return max(2, int(settings.HLS_SEGMENT_TIME or 6))


def _active_transcode_count() -> int:
    return sum(
        1
        for session in _hls_sessions.values()
        if session.get("proc") is not None and session["proc"].poll() is None
    )


async def _resolve_transcode_input(
    media_id: int, file_id: int | None, db: AsyncSession
) -> tuple[MediaFile, str]:
    """解析转码输入源，返回 (file_record, input_url)"""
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

    return file_record, await _resolve_transcode_input_for_record(media_id, file_record, db)


async def _resolve_transcode_input_for_record(
    media_id: int, file_record: MediaFile, db: AsyncSession
) -> str:
    """从已解析的 file_record 获取转码输入 URL"""
    item_result = await db.execute(select(MediaItem).where(MediaItem.id == media_id))
    item = item_result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="媒体条目不存在")

    lib_result = await db.execute(select(MediaLibrary).where(MediaLibrary.id == item.library_id))
    lib = lib_result.scalar_one_or_none()
    if not lib:
        raise HTTPException(status_code=404, detail="媒体库不存在")

    input_url = None
    if lib.source == "webdav" and lib.webdav_config_id:
        config_result = await db.execute(select(WebDAVConfig).where(WebDAVConfig.id == lib.webdav_config_id))
        config = config_result.scalar_one_or_none()
        if config:
            input_url = await get_alist_raw_url(config, file_record.file_path)
            if input_url:
                logger.info(f"[hls] media={media_id} using alist raw_url")
            else:
                logger.warning(f"[hls] media={media_id} alist raw_url failed, falling back")
    if not input_url:
        source = await _get_file_source(db, file_record)
        if source["type"] == "webdav":
            username = source.get("username", "")
            password = source.get("password", "")
            if username and password:
                from urllib.parse import quote, urlparse
                parsed = urlparse(source["url"])
                auth_host = f"{quote(username, safe='')}:{quote(password, safe='')}@{parsed.hostname}"
                if parsed.port:
                    auth_host += f":{parsed.port}"
                input_url = f"{parsed.scheme}://{auth_host}{parsed.path}"
                if parsed.query:
                    input_url += f"?{parsed.query}"
            else:
                input_url = source["url"]
        else:
            input_url = source["path"]
        logger.info(f"[hls] media={media_id} using fallback: {input_url[:100]}...")

    return input_url


def _has_subtitle_tracks(output_dir: str) -> bool:
    return bool(_glob.glob(os.path.join(output_dir, "playlist0.vtt")))


async def _wait_for_initial_hls_segment(
    output_dir: str,
    start_number: int,
    proc: subprocess.Popen | None,
    timeout: float = 30.0,
) -> bool:
    """Wait until ffmpeg has written the first segment for a new HLS session."""
    segment_path = os.path.join(output_dir, f"segment_{start_number:05d}.ts")
    deadline = time.time() + timeout

    while time.time() < deadline:
        try:
            if os.path.isfile(segment_path) and os.path.getsize(segment_path) > 0:
                return True
        except OSError:
            pass

        if proc is not None and proc.poll() is not None:
            logger.error(f"[hls] ffmpeg exited before first segment: code={proc.returncode}")
            break

        await asyncio.sleep(0.1)

    try:
        ready = os.path.isfile(segment_path) and os.path.getsize(segment_path) > 0
    except OSError:
        ready = False
    if not ready:
        logger.warning(f"[hls] first segment not ready after {timeout:.1f}s: {segment_path}")
    return ready


def _build_event_playlist_from_segments(
    session_id: str,
    output_dir: str,
    start_number: int = 0,
    hls_time: int | None = None,
    ended: bool = False,
) -> str | None:
    hls_time = hls_time or _hls_time()
    segment_numbers: list[int] = []
    for path in _glob.glob(os.path.join(output_dir, "segment_*.ts")):
        try:
            if os.path.getsize(path) <= 0:
                continue
        except OSError:
            continue
        match = re.search(r"segment_(\d+)\.ts$", os.path.basename(path))
        if match:
            number = int(match.group(1))
            if number >= start_number:
                segment_numbers.append(number)

    if not segment_numbers:
        return None

    segment_numbers = sorted(set(segment_numbers))
    contiguous = [segment_numbers[0]]
    for number in segment_numbers[1:]:
        if number != contiguous[-1] + 1:
            break
        contiguous.append(number)

    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:3",
        "#EXT-X-PLAYLIST-TYPE:EVENT",
        f"#EXT-X-TARGETDURATION:{hls_time}",
        f"#EXT-X-MEDIA-SEQUENCE:{contiguous[0]}",
        "#EXT-X-INDEPENDENT-SEGMENTS",
    ]
    for number in contiguous:
        lines.append(f"#EXTINF:{float(hls_time):.6f},")
        lines.append(f"/api/stream/hls/{session_id}/segment_{number:05d}.ts")
    if ended:
        lines.append("#EXT-X-ENDLIST")
    return "\n".join(lines) + "\n"


def _read_ready_hls_playlist(
    session_id: str,
    output_dir: str,
    stream_token: str,
    start_number: int = 0,
    proc: subprocess.Popen | None = None,
) -> str | None:
    playlist_path = os.path.join(output_dir, "playlist.m3u8")
    try:
        if os.path.isfile(playlist_path):
            with open(playlist_path, "r", encoding="utf-8") as fh:
                raw = fh.read()
            if raw.strip().startswith("#EXTM3U") and "#EXTINF:" in raw:
                return inject_hls_segment_token(raw, session_id, stream_token)
    except OSError:
        pass

    ended = proc is not None and proc.poll() is not None
    raw = _build_event_playlist_from_segments(session_id, output_dir, start_number, hls_time=_hls_time(), ended=ended)
    if raw:
        return inject_hls_segment_token(raw, session_id, stream_token)
    return None


async def _wait_for_ready_hls_playlist(
    session_id: str,
    output_dir: str,
    stream_token: str,
    start_number: int = 0,
    proc: subprocess.Popen | None = None,
    timeout: float = 15.0,
) -> str | None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        content = _read_ready_hls_playlist(session_id, output_dir, stream_token, start_number, proc)
        if content:
            return content
        if proc is not None and proc.poll() is not None:
            break
        await asyncio.sleep(0.1)
    return _read_ready_hls_playlist(session_id, output_dir, stream_token, start_number, proc)


def _build_media_playlist(total_sec: float, base_url: str, hls_time: int | None = None,
                         token: str | None = None, start_number: int = 0) -> str:
    """生成纯视频/音频的 media playlist（无字幕信息）。"""
    import math
    hls_time = hls_time or _hls_time()
    seg_count = max(1, math.ceil(total_sec / hls_time))

    lines = [
        "#EXTM3U",
        "#EXT-X-PLAYLIST-TYPE:VOD",
        "#EXT-X-VERSION:3",
        f"#EXT-X-TARGETDURATION:{hls_time}",
        f"#EXT-X-MEDIA-SEQUENCE:{start_number}",
        "#EXT-X-INDEPENDENT-SEGMENTS",
    ]

    for i in range(seg_count):
        segment_start = hls_time * i
        dur = max(0.001, min(float(hls_time), total_sec - segment_start))
        lines.append(f"#EXTINF:{dur:.6f},")
        ticks = int(segment_start * 10_000_000)
        lines.append(append_query(f"{base_url}segment_{i + start_number:05d}.ts", {"t": ticks, "token": token}))

    lines.append("#EXT-X-ENDLIST")
    return "\n".join(lines) + "\n"


def _build_master_playlist(
    total_sec: float,
    media_base_url: str,
    subtitle_tracks: list[dict] | None = None,
    token: str | None = None,
    start_number: int = 0,
    hls_time: int | None = None,
) -> str:
    # The React player loads subtitles through /api/subtitles so users can switch
    # tracks without hls.js auto-fetching every HLS subtitle rendition.
    subtitle_tracks = []
    if not subtitle_tracks:
        return _build_media_playlist(total_sec, media_base_url, hls_time=hls_time or _hls_time(), token=token, start_number=start_number)

    subtitle_group = "subs"
    lines = ["#EXTM3U", "#EXT-X-VERSION:3"]

    for track in subtitle_tracks:
        name = track.get("title", f"字幕轨 {track['index']}")
        language = track.get("language", "und")
        is_default = track.get("is_default", False)
        is_forced = track.get("is_forced", False)
        uri = append_query(f"{media_base_url}subs/{track['index']}/subtitles.m3u8", {"token": token})
        lines.append(
            f"#EXT-X-MEDIA:TYPE=SUBTITLES,"
            f"GROUP-ID=\"{subtitle_group}\","
            f"NAME=\"{name}\","
            f"DEFAULT={'YES' if is_default else 'NO'},"
            f"FORCED={'YES' if is_forced else 'NO'},"
            f"AUTOSELECT=YES,"
            f"LANGUAGE=\"{language}\","
            f"URI=\"{uri}\""
        )

    media_url = append_query(f"{media_base_url}playlist.m3u8", {"token": token})
    lines.append(f"#EXT-X-STREAM-INF:BANDWIDTH=2000000,SUBTITLES=\"{subtitle_group}\"")
    lines.append(media_url)
    return "\n".join(lines) + "\n"


def _build_vod_playlist(total_sec: float, base_url: str, hls_time: int | None = None,
                        subtitle_group: str | None = None, subtitle_name: str = "English",
                        subtitle_lang: str = "eng", subtitle_default: bool = True,
                        token: str | None = None, start_number: int = 0) -> str:
    return _build_media_playlist(total_sec, base_url, hls_time or _hls_time(), token=token, start_number=start_number)


@router.get("/{media_id}/transcode")
async def stream_transcode(
    media_id: int,
    request: Request,
    file_id: int | None = None,
    t: float = 0,
    force_video: int = 0,
    max_width: int = 0,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_for_streaming)
):
    ffmpeg_path = _find_ffmpeg()
    if not shutil.which(ffmpeg_path) and not os.path.isfile(ffmpeg_path):
        raise HTTPException(status_code=500, detail="ffmpeg 不可用，请安装 ffmpeg")

    # Resolve file_id early so we can check for existing sessions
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

    segment_time = _hls_time()
    requested_start_number = int(t / segment_time) if t > 0 and file_record.duration else 0

    # Check for existing session BEFORE resolving input (avoids alist API calls on retry)
    session_key = f"{media_id}_{file_record.id}_fv{1 if force_video else 0}_mw{max_width}_seg{segment_time}"
    existing_sid = _hls_key_index.get(session_key)
    if existing_sid:
        session = _hls_sessions.get(existing_sid)
        if session and int(session.get("start_number", 0) or 0) != requested_start_number:
            logger.info(
                f"[hls] discarding session {existing_sid}: "
                f"start_number={session.get('start_number')} requested={requested_start_number}"
            )
            kill_mp4_session(existing_sid)
            session = None
        if session and session.get("proc"):
            session["last_access"] = time.time()
            proc = session.get("proc")
            stream_token = create_stream_token(current_user.id, media_id=media_id, file_id=file_record.id)
            if proc.poll() is None:
                logger.info(f"[hls] reusing session {existing_sid}")
                await _wait_for_initial_hls_segment(
                    session.get("output_dir", ""),
                    int(session.get("start_number", 0) or 0),
                    proc,
                    timeout=30.0,
                )
                if session.get("total_sec"):
                    return playlist_response(_build_master_playlist(
                        float(session["total_sec"]),
                        f"/api/stream/hls/{existing_sid}/",
                        session.get("subtitle_tracks", []),
                        token=stream_token,
                        start_number=int(session.get("start_number", 0) or 0),
                        hls_time=segment_time,
                    ))
                content = await _wait_for_ready_hls_playlist(
                    existing_sid,
                    session.get("output_dir", ""),
                    stream_token,
                    int(session.get("start_number", 0) or 0),
                    proc,
                    timeout=15.0,
                )
                if content:
                    return playlist_response(content)
                raise HTTPException(status_code=503, detail="播放列表尚未生成，请稍后重试")
            if proc.returncode == 0 and os.path.isdir(session.get("output_dir", "")):
                session.setdefault("completed_at", time.time())
                logger.info(f"[hls] reusing completed session {existing_sid}")
                if session.get("total_sec"):
                    return playlist_response(_build_master_playlist(
                        float(session["total_sec"]),
                        f"/api/stream/hls/{existing_sid}/",
                        session.get("subtitle_tracks", []),
                        token=stream_token,
                        start_number=int(session.get("start_number", 0) or 0),
                        hls_time=segment_time,
                    ))
                content = _read_ready_hls_playlist(
                    existing_sid,
                    session.get("output_dir", ""),
                    stream_token,
                    int(session.get("start_number", 0) or 0),
                    proc,
                )
                if content:
                    return playlist_response(content)
            kill_mp4_session(existing_sid)

    # Use a lock to prevent concurrent requests from starting duplicate ffmpeg processes
    lock = _transcode_locks.setdefault(session_key, asyncio.Lock())
    async with lock:
        # Double-check after acquiring lock
        existing_sid = _hls_key_index.get(session_key)
        if existing_sid:
            session = _hls_sessions.get(existing_sid)
            if session and int(session.get("start_number", 0) or 0) != requested_start_number:
                logger.info(
                    f"[hls] discarding session {existing_sid} after lock: "
                    f"start_number={session.get('start_number')} requested={requested_start_number}"
                )
                kill_mp4_session(existing_sid)
                session = None
            if session and session.get("proc") and session["proc"].poll() is None:
                session["last_access"] = time.time()
                logger.info(f"[hls] reusing session {existing_sid} (after lock)")
                proc = session.get("proc")
                await _wait_for_initial_hls_segment(
                    session.get("output_dir", ""),
                    int(session.get("start_number", 0) or 0),
                    proc,
                    timeout=30.0,
                )
                stream_token = create_stream_token(current_user.id, media_id=media_id, file_id=file_record.id)
                if session.get("total_sec"):
                    return playlist_response(_build_master_playlist(
                        float(session["total_sec"]),
                        f"/api/stream/hls/{existing_sid}/",
                        session.get("subtitle_tracks", []),
                        token=stream_token,
                        start_number=int(session.get("start_number", 0) or 0),
                        hls_time=segment_time,
                    ))
                content = await _wait_for_ready_hls_playlist(
                    existing_sid,
                    session.get("output_dir", ""),
                    stream_token,
                    int(session.get("start_number", 0) or 0),
                    proc,
                    timeout=15.0,
                )
                if content:
                    return playlist_response(content)
                raise HTTPException(status_code=503, detail="播放列表尚未生成，请稍后重试")

            if session and session.get("proc"):
                proc = session.get("proc")
                stream_token = create_stream_token(current_user.id, media_id=media_id, file_id=file_record.id)
                if proc.returncode == 0 and os.path.isdir(session.get("output_dir", "")):
                    session["last_access"] = time.time()
                    session.setdefault("completed_at", time.time())
                    logger.info(f"[hls] reusing completed session {existing_sid} (after lock)")
                    if session.get("total_sec"):
                        return playlist_response(_build_master_playlist(
                            float(session["total_sec"]),
                            f"/api/stream/hls/{existing_sid}/",
                            session.get("subtitle_tracks", []),
                            token=stream_token,
                            start_number=int(session.get("start_number", 0) or 0),
                            hls_time=segment_time,
                        ))
                    content = _read_ready_hls_playlist(
                        existing_sid,
                        session.get("output_dir", ""),
                        stream_token,
                        int(session.get("start_number", 0) or 0),
                        proc,
                    )
                    if content:
                        return playlist_response(content)
                kill_mp4_session(existing_sid)

        input_url = None
        try:
            input_url = await _resolve_transcode_input_for_record(media_id, file_record, db)
        except Exception as e:
            logger.error(f"[hls] failed to resolve input: {e}")

        if not input_url:
            raise HTTPException(status_code=500, detail="无法解析媒体输入源")

        if _active_transcode_count() >= max(1, settings.MAX_TRANSCODE_SESSIONS):
            raise HTTPException(status_code=429, detail="当前转码任务较多，请稍后再试")

        # Start transcode
        session_id = f"{media_id}_{file_record.id}_{uuid.uuid4().hex[:8]}"
        output_dir = os.path.join(settings.HLS_CACHE_DIR, session_id)
        os.makedirs(output_dir, exist_ok=True)
        hls_base = f"/api/stream/hls/{session_id}/"

        total_sec = None
        video_codec = None
        if file_record.duration:
            total_sec = float(file_record.duration)
        vs = await db.execute(
            select(MediaStream).where(
                MediaStream.media_file_id == file_record.id,
                MediaStream.stream_type == "video"
            ).limit(1)
        )
        vstream = vs.scalar_one_or_none()
        if vstream and vstream.codec:
            if any(tag in (vstream.codec or "").lower() for tag in ("hevc", "h265", "hvc1", "hev1")):
                video_codec = "hevc"

        if not total_sec or not video_codec:
            try:
                from app.services.transcode_service import probe_media_sync
                info = probe_media_sync(input_url, timeout=30)
                if info:
                    if not total_sec and info.get("duration"):
                        total_sec = float(info["duration"])
                    if not video_codec and info.get("video_codec"):
                        vc = info["video_codec"].lower()
                        if vc in ("hevc", "h265", "hvc1", "hev1"):
                            video_codec = "hevc"
                        else:
                            video_codec = vc
            except Exception:
                pass

        start_number = int(t / segment_time) if t > 0 and total_sec else 0

        logger.info(f"[hls] starting transcode session={session_id} seek={t} total={total_sec} vcodec={video_codec} force_video={force_video} max_width={max_width}")
        proc = start_hls_transcode(input_url, output_dir, base_url=hls_base,
                                   seek_time=t, start_number=start_number,
                                   video_codec=video_codec,
                                   force_video=bool(force_video),
                                   max_width=max_width)

        _hls_sessions[session_id] = {
            "proc": proc,
            "output_dir": output_dir,
            "input_url": input_url,
            "total_sec": total_sec,
            "started": time.time(),
            "last_access": time.time(),
            "media_id": media_id,
            "file_id": file_record.id,
            "session_key": session_key,
            "start_number": start_number,
            "last_seek_restart": 0.0,
            "video_codec": video_codec,
            "force_video": bool(force_video),
            "max_width": max_width,
        }
        _hls_key_index[session_key] = session_id

        stream_token = create_stream_token(current_user.id, media_id=media_id, file_id=file_record.id)

        # 探测字幕流（只探测，不启动 ffmpeg —— 字幕按需提取）
        subtitle_tracks: list[dict] = []
        try:
            subs = await asyncio.get_running_loop().run_in_executor(
                None, lambda: probe_subtitle_streams(input_url, timeout=30)
            )
            text_subs = [s for s in subs if s["is_text"]]
            for i, sub in enumerate(text_subs):
                subtitle_tracks.append({
                    "index": sub["index"],
                    "title": sub["title"],
                    "language": sub["language"] or "und",
                    "is_default": i == 0,
                    "is_forced": False,
                })
            if text_subs:
                logger.info(f"[hls:sub] session={session_id} found {len(text_subs)} text subtitle tracks")
        except Exception as e:
            logger.warning(f"[hls:sub] session={session_id} subtitle probe failed: {e}")
        _hls_sessions[session_id]["subtitle_tracks"] = subtitle_tracks

        # Clean up lock
        _transcode_locks.pop(session_key, None)

        # Wait for the first completed segment before handing the playlist to the client.
        await _wait_for_initial_hls_segment(output_dir, start_number, proc, timeout=30.0)

        if total_sec:
            return playlist_response(_build_master_playlist(
                total_sec, hls_base, subtitle_tracks,
                token=stream_token, start_number=start_number, hls_time=segment_time,
            ))

        content = await _wait_for_ready_hls_playlist(
            session_id,
            output_dir,
            stream_token,
            start_number,
            proc,
            timeout=15.0,
        )
        if not content:
            kill_mp4_session(session_id)
            raise HTTPException(status_code=500, detail="ffmpeg 播放列表生成失败")

        return playlist_response(content)


@router.get("/hls/{session_id}/{filename:path}")
async def serve_hls_file(
    session_id: str,
    filename: str,
    request: Request,
    current_user: User = Depends(get_current_user_for_streaming),
):
    base_dir = os.path.realpath(settings.HLS_CACHE_DIR)
    file_path = os.path.realpath(os.path.join(base_dir, session_id, filename))
    hls_session = _hls_sessions.get(session_id)
    validate_hls_token_scope(request, hls_session)

    if not file_path.startswith(base_dir):
        raise HTTPException(status_code=403, detail="非法路径")

    # -- 字幕 subtitles.m3u8（动态生成单段 VOD 播放列表，指向单个 VTT 文件）--
    sub_m3u8_match = re.match(r"subs/(\d+)/subtitles\.m3u8$", filename)
    if sub_m3u8_match:
        session = _hls_sessions.get(session_id)
        if not session or not session.get("total_sec"):
            raise HTTPException(status_code=404, detail="Session 不存在")
        stream_index = int(sub_m3u8_match.group(1))
        token = create_stream_token(current_user.id,
            media_id=session.get("media_id"), file_id=session.get("file_id"))
        total = float(session["total_sec"])
        url = append_query(f"/api/stream/hls/{session_id}/subs/{stream_index}/subtitles.vtt", {"token": token})
        playlist = (
            f"#EXTM3U\n"
            f"#EXT-X-TARGETDURATION:{int(total)}\n"
            f"#EXT-X-VERSION:3\n"
            f"#EXT-X-MEDIA-SEQUENCE:0\n"
            f"#EXT-X-PLAYLIST-TYPE:VOD\n"
            f"#EXTINF:{total:.6f},\n"
            f"{url}\n"
            f"#EXT-X-ENDLIST\n"
        )
        session["last_access"] = time.time()
        return playlist_response(playlist)

    # -- 字幕 subtitles.vtt（ffmpeg 提取全部字幕，带缓存 + 文件锁）--
    sub_vtt_match = re.match(r"subs/(\d+)/subtitles\.vtt$", filename)
    if sub_vtt_match:
        session = _hls_sessions.get(session_id)
        if not session or not session.get("input_url"):
            raise HTTPException(status_code=404, detail="Session 不存在")
        stream_index = int(sub_vtt_match.group(1))
        media_id = session.get("media_id", 0)
        cache_dir = os.path.join(os.path.dirname(base_dir), "subtitle_cache")
        os.makedirs(cache_dir, exist_ok=True)
        cache_path = os.path.join(cache_dir, f"{media_id}_{stream_index}.vtt")

        if os.path.isfile(cache_path) and os.path.getsize(cache_path) > 0 and vtt_file_has_cues(cache_path):
            with open(cache_path, "rb") as f:
                return Response(content=f.read(), media_type="text/vtt",
                                headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "public, max-age=86400"})
        if os.path.isfile(cache_path):
            try:
                os.remove(cache_path)
            except OSError:
                pass

        tmp_path = cache_path + ".tmp." + uuid.uuid4().hex[:8]
        cmd = [_find_ffmpeg(), "-y", "-user_agent", "Mozilla/5.0",
               "-analyzeduration", "5000000", "-probesize", "50000000",
               "-i", session["input_url"],
               "-map", f"0:{stream_index}",
               "-c:s", "webvtt", "-vn", "-an",
               "-f", "webvtt", tmp_path]
        logger.info(f"[hls:sub] extract media={media_id} idx={stream_index} tmp={tmp_path}")
        try:
            proc = await asyncio.get_running_loop().run_in_executor(
                None, lambda: subprocess.run(cmd, capture_output=True, timeout=300))
            if proc.returncode != 0:
                stderr = proc.stderr.decode(errors="replace")[:300]
                logger.error(f"[hls:sub] ffmpeg failed exit={proc.returncode} {stderr}")
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
                raise HTTPException(status_code=500, detail=f"字幕提取失败: {stderr}")
            if not os.path.isfile(tmp_path) or os.path.getsize(tmp_path) == 0:
                logger.error(f"[hls:sub] ffmpeg produced empty file exit={proc.returncode}")
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
                raise HTTPException(status_code=500, detail="字幕提取结果为空")
            # 原子 rename：如果目标已存在（并发请求先写完），rename 失败，读已存在的即可
            if not vtt_file_has_cues(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
                logger.error(f"[hls:sub] ffmpeg produced cue-less file exit={proc.returncode}")
                raise HTTPException(status_code=500, detail="Subtitle extraction produced no cues")
            try:
                os.replace(tmp_path, cache_path)
                logger.info(f"[hls:sub] cached {cache_path} ({os.path.getsize(cache_path)} bytes)")
            except OSError:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
        except HTTPException:
            raise
        except subprocess.TimeoutExpired:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            raise HTTPException(status_code=500, detail="字幕提取超时")
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"字幕提取异常: {str(e)[:200]}")

        if os.path.isfile(cache_path):
            with open(cache_path, "rb") as f:
                return Response(content=f.read(), media_type="text/vtt",
                                headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "public, max-age=86400"})
        raise HTTPException(status_code=500, detail="字幕缓存写入失败")

    # -- 普通 m3u8 播放列表 --
    if filename.endswith(".m3u8"):
        session = _hls_sessions.get(session_id)
        if session:
            session["last_access"] = time.time()
        stream_token = create_stream_token(
            current_user.id,
            media_id=session.get("media_id") if session else None,
            file_id=session.get("file_id") if session else None,
        )
        if session and session.get("total_sec"):
            return playlist_response(_build_media_playlist(
                float(session["total_sec"]),
                f"/api/stream/hls/{session_id}/",
                hls_time=_hls_time(),
                token=stream_token,
                start_number=int(session.get("start_number", 0) or 0),
            ))
        output_dir = session.get("output_dir") if session else os.path.join(base_dir, session_id)
        content = _read_ready_hls_playlist(
            session_id, output_dir, stream_token,
            int(session.get("start_number", 0) or 0) if session else 0,
            session.get("proc") if session else None,
        )
        if not content:
            raise HTTPException(status_code=404, detail="播放列表尚未生成")
        return playlist_response(content)

    # -- .ts / .vtt 片段 --
    if session_id in _hls_sessions:
        _hls_sessions[session_id]["last_access"] = time.time()
        if not filename.endswith(".m3u8"):
            _hls_sessions[session_id]["last_segment_time"] = time.time()

    if not os.path.isfile(file_path):
        session = _hls_sessions.get(session_id)
        if session and session.get("proc") and session["proc"].poll() is None:
            match = re.search(r'segment_(\d+)\.ts', filename)
            t_param = request.query_params.get("t")
            if match and t_param:
                seg_id = int(match.group(1))
                seek_ticks = int(t_param)
                seek_sec = seek_ticks / 10_000_000.0

                existing = _glob.glob(os.path.join(session["output_dir"], "segment_*.ts"))
                max_existing = max([int(re.search(r'segment_(\d+)', f).group(1)) for f in existing]) if existing else -1

                gap = seg_id - max_existing
                now = time.time()
                cooldown = 3.0  # 两次 seek-restart 至少间隔 3 秒
                last_restart = session.get("last_seek_restart", 0.0)

                if (gap > 4 or seg_id < max_existing) and (now - last_restart > cooldown):
                    logger.info(f"[hls] seek-restart: seg {seg_id} gap={gap}, restart from {seek_sec:.1f}s")

                    old_proc = session["proc"]
                    old_proc.terminate()
                    try:
                        old_proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        old_proc.kill()

                    from app.services.transcode_service import start_hls_transcode as _start_hls
                    new_proc = _start_hls(
                        session["input_url"], session["output_dir"],
                        base_url=f"/api/stream/hls/{session_id}/",
                        seek_time=seek_sec, start_number=seg_id,
                        video_codec=session.get("video_codec"),
                        force_video=bool(session.get("force_video")),
                        max_width=int(session.get("max_width", 0) or 0),
                    )
                    session["proc"] = new_proc
                    session["start_number"] = seg_id
                    session["last_seek_restart"] = now

            for _ in range(150):
                if os.path.isfile(file_path):
                    break
                if session["proc"].poll() is not None:
                    logger.error(f"[hls] ffmpeg exited with code {session['proc'].returncode}")
                    break
                await asyncio.sleep(0.1)

        if not os.path.isfile(file_path):
            raise HTTPException(status_code=404, detail="分片文件不存在或已过期")

    ext = os.path.splitext(filename)[1].lower()
    if ext == ".vtt":
        with open(file_path, "rb") as f:
            content = f.read()
        return Response(
            content=content,
            media_type="text/vtt",
            headers={
                "Cache-Control": "public, max-age=3600",
                "Access-Control-Allow-Origin": "*",
            },
        )
    return FileResponse(
        file_path,
        media_type="video/mp2t",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )
