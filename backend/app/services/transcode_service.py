import os
import json
import struct
import subprocess
import asyncio
import shutil
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from app.config import settings

logger = logging.getLogger(__name__)

_FFMPEG_PATH: str | None = None
_TRANSCODE_EXECUTOR = ThreadPoolExecutor(max_workers=max(1, settings.TRANSCODE_WORKERS))

_hls_sessions: dict[str, dict] = {}
_hls_key_index: dict[str, str] = {}

_hw_cache: dict | None = None


def _hls_segment_time() -> int:
    return max(2, int(settings.HLS_SEGMENT_TIME or 6))


def _ffmpeg_threads() -> list[str]:
    threads = int(settings.FFMPEG_THREADS or 0)
    return ["-threads", str(threads)] if threads > 0 else []


def detect_hardware() -> dict:
    """Detect available hardware accelerators, cache result."""
    global _hw_cache
    if _hw_cache is not None:
        return _hw_cache

    result = {
        "nvenc": False,
        "qsv": False,
        "amf": False,
        "vaapi": False,
        "videotoolbox": False,
    }

    try:
        codecs = subprocess.run(
            [_find_ffmpeg(), "-encoders"],
            capture_output=True, timeout=10
        )
        out = codecs.stdout.decode("utf-8", errors="replace")
        result["nvenc"] = "h264_nvenc" in out
        result["qsv"] = "h264_qsv" in out
        result["amf"] = "h264_amf" in out
        vaapi_device = settings.HW_ACCEL_DEVICE or "/dev/dri/renderD128"
        result["vaapi"] = "h264_vaapi" in out and os.path.exists(vaapi_device)
        result["videotoolbox"] = "h264_videotoolbox" in out
    except Exception:
        pass

    _hw_cache = result
    logger.info(f"[hw] detected accelerators: {result}")
    return result


def _find_ffmpeg() -> str:
    global _FFMPEG_PATH
    if _FFMPEG_PATH:
        return _FFMPEG_PATH
    candidates = [
        "ffmpeg",
        os.path.expandvars("%LOCALAPPDATA%\\Microsoft\\WinGet\\Links\\ffmpeg.exe"),
    ]
    winget_packages = os.path.expandvars("%LOCALAPPDATA%\\Microsoft\\WinGet\\Packages")
    if os.path.isdir(winget_packages):
        for root, _, files in os.walk(winget_packages):
            if "ffmpeg.exe" in files and os.path.basename(root).lower() == "bin":
                candidates.append(os.path.join(root, "ffmpeg.exe"))
    for c in candidates:
        if os.path.isfile(c) or shutil.which(c):
            _FFMPEG_PATH = c
            return c
    return "ffmpeg"


def _find_ffprobe() -> str:
    ffmpeg = _find_ffmpeg()
    base = os.path.dirname(ffmpeg) if os.path.dirname(ffmpeg) else ""
    candidates = []
    if base and os.path.isdir(base):
        probe = os.path.join(base, "ffprobe.exe")
        if os.path.isfile(probe):
            candidates.append(probe)
    candidates.extend(["ffprobe", "ffprobe.exe"])
    for c in candidates:
        if os.path.isfile(c) or shutil.which(c):
            return c
    return "ffprobe"


def get_hls_dir(media_id: int) -> str:
    return os.path.join(settings.HLS_CACHE_DIR, str(media_id))


def find_active_mp4_session(media_id: int, file_id: int) -> str | None:
    key = f"{media_id}_{file_id}"
    session_id = _hls_key_index.get(key)
    if not session_id:
        return None
    session = _hls_sessions.get(session_id)
    if not session:
        _hls_key_index.pop(key, None)
        return None
    return session_id


def register_mp4_session(session_id: str, media_id: int, file_id: int):
    key = f"{media_id}_{file_id}"
    old_session_id = _hls_key_index.get(key)
    if old_session_id and old_session_id != session_id:
        kill_mp4_session(old_session_id)
    _hls_key_index[key] = session_id


def kill_mp4_session(session_id: str):
    session = _hls_sessions.pop(session_id, None)
    if not session:
        return
    proc = session.get("proc")
    if proc and proc.poll() is None:
        logger.info(f"[hls] killing session {session_id} pid={proc.pid}")
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    output_dir = session.get("output_dir")
    if output_dir and os.path.isdir(output_dir):
        shutil.rmtree(output_dir, ignore_errors=True)
        logger.info(f"[hls] removed dir {output_dir}")
    output_path = session.get("output_path")
    if output_path and os.path.isfile(output_path):
        try:
            os.remove(output_path)
        except Exception:
            pass
        logger.info(f"[hls] removed {output_path}")
    session_key = session.get("session_key")
    if session_key:
        _hls_key_index.pop(session_key, None)


def cleanup_old_sessions(max_age_seconds: int | None = None):
    now = time.time()
    idle_timeout = max_age_seconds or settings.HLS_IDLE_TIMEOUT_SECONDS
    startup_idle_timeout = settings.HLS_STARTUP_IDLE_TIMEOUT_SECONDS
    stale = []
    for sid, s in list(_hls_sessions.items()):
        proc = s.get("proc")
        if proc and proc.poll() is not None:
            return_code = proc.returncode
            if return_code == 0:
                s.setdefault("completed_at", now)
            else:
                stale.append(sid)
                logger.info(f"[hls] killing failed session {sid} exit={return_code}")
                continue

        last_segment_time = s.get("last_segment_time")
        if not last_segment_time:
            startup_age = now - s.get("started", 0)
            if startup_age > startup_idle_timeout:
                stale.append(sid)
                logger.info(f"[hls] killing session {sid} (no segment requested for {startup_age:.0f}s after start)")
            continue

        segment_idle = now - last_segment_time
        access_idle = now - s.get("last_access", s.get("started", 0))
        if segment_idle > idle_timeout:
            stale.append(sid)
            logger.info(f"[hls] killing idle session {sid} (no segment for {segment_idle:.0f}s)")
        elif access_idle > idle_timeout:
            stale.append(sid)
            logger.info(f"[hls] killing idle session {sid} (no access for {access_idle:.0f}s)")
    for sid in stale:
        kill_mp4_session(sid)


def cleanup_hls_cache(cache_dir: str | None = None, max_age_seconds: int | None = None, max_size_mb: int | None = None):
    root = cache_dir or settings.HLS_CACHE_DIR
    if not root or not os.path.isdir(root):
        return

    now = time.time()
    max_age = max_age_seconds if max_age_seconds is not None else settings.HLS_CACHE_TTL_SECONDS
    max_bytes = max(0, max_size_mb if max_size_mb is not None else settings.HLS_CACHE_MAX_MB) * 1024 * 1024
    active_dirs = {
        os.path.abspath(session.get("output_dir"))
        for session in _hls_sessions.values()
        if session.get("output_dir")
    }
    entries: list[tuple[str, float, int]] = []

    for name in os.listdir(root):
        path = os.path.abspath(os.path.join(root, name))
        if path in active_dirs or not os.path.isdir(path):
            continue
        try:
            files = [
                os.path.join(base, filename)
                for base, _, filenames in os.walk(path)
                for filename in filenames
            ]
            if not files:
                shutil.rmtree(path, ignore_errors=True)
                continue
            newest_mtime = max(os.path.getmtime(file_path) for file_path in files)
            size = sum(os.path.getsize(file_path) for file_path in files)
        except OSError:
            continue

        if max_age > 0 and now - newest_mtime > max_age:
            shutil.rmtree(path, ignore_errors=True)
            logger.info(f"[hls] removed stale cache dir {path}")
            continue

        entries.append((path, newest_mtime, size))

    if max_bytes <= 0:
        return

    total_size = sum(size for _, _, size in entries)
    for path, _, size in sorted(entries, key=lambda row: row[1]):
        if total_size <= max_bytes:
            break
        shutil.rmtree(path, ignore_errors=True)
        total_size -= size
        logger.info(f"[hls] removed cache dir {path} to keep cache below {settings.HLS_CACHE_MAX_MB}MB")


def start_mp4_transcode(input_url: str, output_path: str) -> subprocess.Popen:
    cmd = [
        _find_ffmpeg(), "-y",
        "-user_agent", "Mozilla/5.0",
        "-analyzeduration", "5000000",
        "-probesize", "25000000",
        *_ffmpeg_threads(),
        "-i", input_url,
        "-c:v", "copy",
        "-c:a", "aac",
        "-ac", "2",
        "-ar", "48000",
        "-b:a", settings.TRANSCODE_AUDIO_BITRATE,
        "-movflags", "frag_keyframe+default_base_moof",
        "-f", "mp4",
        output_path
    ]
    logger.info(f"[mp4] ffmpeg: {' '.join(cmd)}")

    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

    def _log_stderr():
        try:
            for line in proc.stderr:
                content = line.decode("utf-8", errors="replace").strip()
                if content:
                    logger.info(f"[mp4:ffmpeg] {content}")
        except Exception:
            pass
    _TRANSCODE_EXECUTOR.submit(_log_stderr)

    logger.info(f"[mp4] pid={proc.pid} -> {output_path}")
    return proc


def create_vod_playlist(output_dir: str, base_url: str, total_sec: float, hls_time: int | None = None):
    """Jellyfin-style: pre-compute complete VOD playlist with timing params in each segment URL."""
    import math
    hls_time = hls_time or _hls_segment_time()
    total_ticks = int(total_sec * 10_000_000)
    seg_count = math.ceil(total_sec / hls_time)
    seg_duration_ticks = total_ticks // seg_count if seg_count > 0 else hls_time * 10_000_000

    lines = [
        "#EXTM3U",
        "#EXT-X-PLAYLIST-TYPE:VOD",
        "#EXT-X-VERSION:3",
        f"#EXT-X-TARGETDURATION:{hls_time}",
        "#EXT-X-MEDIA-SEQUENCE:0",
    ]

    runtime_ticks = 0
    for i in range(seg_count):
        dur_sec = seg_duration_ticks / 10_000_000.0
        remaining = total_sec - (runtime_ticks / 10_000_000.0)
        actual_dur = min(dur_sec, remaining)
        actual_ticks = int(actual_dur * 10_000_000)
        lines.append(f"#EXTINF:{actual_dur:.6f},")
        lines.append(f"{base_url}segment_{i:05d}.ts?t={runtime_ticks}")
        runtime_ticks += actual_ticks

    lines.append("#EXT-X-ENDLIST")
    playlist_path = os.path.join(output_dir, "playlist.m3u8")
    with open(playlist_path, "w") as f:
        f.write("\n".join(lines) + "\n")
    logger.info(f"[hls] created VOD playlist: {seg_count} segments, total={total_sec:.0f}s")


def start_hls_transcode(input_url: str, output_dir: str, base_url: str = "",
                         seek_time: float = 0, start_number: int = 0,
                         total_sec: float | None = None,
                         video_codec: str | None = None,
                         force_video: bool = False,
                         max_width: int = 0) -> subprocess.Popen:
    playlist_path = os.path.join(output_dir, "playlist.m3u8")
    segment_pattern = os.path.join(output_dir, "segment_%05d.ts")
    segment_time = _hls_segment_time()
    input_options: list[str] = []
    cmd = [
        _find_ffmpeg(), "-y",
        "-user_agent", "Mozilla/5.0",
        "-analyzeduration", "5000000",
        "-probesize", "25000000",
    ]
    cmd.extend(_ffmpeg_threads())
    if seek_time > 0:
        cmd.extend(["-ss", str(seek_time)])

    # Always probe the source to detect HEVC accurately (DB may be stale/missing)
    if not video_codec:
        try:
            info = probe_media_sync(input_url, timeout=10)
            if info and info.get("video_codec"):
                video_codec = info["video_codec"]
                logger.info(f"[hls] probed video_codec={video_codec}")
        except Exception:
            pass

    # Direct Stream vs Full Transcode:
    # - force_video: re-encode video to H.264
    # - otherwise keep the original video bitstream and only transcode audio when needed
    hevc = (video_codec or "").lower() in ("hevc", "h265", "hvc1", "hev1")
    filters: list[str] = []
    uses_vaapi = False

    if force_video:
        preset = settings.TRANSCODE_PRESET
        crf = settings.TRANSCODE_CRF
        accel = settings.HW_ACCEL.lower()
        w = max_width if max_width > 0 else 1920

        hw_ok = False
        if accel == "nvenc":
            hw_ok = bool(detect_hardware().get("nvenc"))
            vcodec = ["-c:v", "h264_nvenc", "-preset", "p1"] if hw_ok else []
        elif accel == "qsv":
            hw_ok = bool(detect_hardware().get("qsv"))
            vcodec = ["-c:v", "h264_qsv", "-preset", preset] if hw_ok else []
        elif accel == "vaapi":
            hw_ok = bool(detect_hardware().get("vaapi"))
            dev = settings.HW_ACCEL_DEVICE or "/dev/dri/renderD128"
            if hw_ok and dev:
                input_options.extend(["-vaapi_device", dev])
                filters.append(f"format=nv12,hwupload,scale_vaapi=w={w}:h=-2")
                vcodec = ["-c:v", "h264_vaapi", "-qp", str(settings.VAAPI_QP)]
                uses_vaapi = True
            elif hw_ok:
                filters.append(f"format=nv12,hwupload,scale_vaapi=w={w}:h=-2")
                vcodec = ["-c:v", "h264_vaapi", "-qp", str(settings.VAAPI_QP)]
                uses_vaapi = True
            else:
                vcodec = []
        elif accel == "amf":
            hw_ok = bool(detect_hardware().get("amf"))
            vcodec = ["-c:v", "h264_amf", "-quality", "speed"] if hw_ok else []
        elif accel == "videotoolbox":
            hw_ok = bool(detect_hardware().get("videotoolbox"))
            vcodec = ["-c:v", "h264_videotoolbox"] if hw_ok else []
        else:
            vcodec = []

        if not vcodec:
            filters.append(f"scale=w={w}:h=-2:force_original_aspect_ratio=decrease")
            vcodec = ["-c:v", "libx264", "-preset", preset, "-crf", str(crf)]
            logger.info(f"[hls] video re-encode -> H.264 (libx264, {preset})")
        else:
            logger.info(f"[hls] video re-encode -> H.264 ({accel})")
    else:
        vcodec = ["-c:v", "copy"]
        if hevc:
            logger.info("[hls] video copy (HEVC direct stream)")
        else:
            logger.info("[hls] video copy (direct stream)")

    cmd.extend(input_options)
    cmd.extend([
        "-i", input_url,
        "-map", "0:v:0",
        "-map", "0:a:0?",
        "-sn",
        "-dn",
    ])
    if filters:
        cmd.extend(["-vf", ",".join(filters)])
    cmd.extend(vcodec)
    if vcodec != ["-c:v", "copy"]:
        cmd.extend(["-start_at_zero"])
        if not uses_vaapi:
            cmd.extend([
                "-pix_fmt", "yuv420p",
                "-profile:v", "high",
                "-level:v", "4.1",
            ])
        cmd.extend([
            "-maxrate", settings.TRANSCODE_MAXRATE,
            "-bufsize", settings.TRANSCODE_BUFSIZE,
            "-force_key_frames", f"expr:gte(t,n_forced*{segment_time})",
        ])
    else:
        # stream copy: add h264 bitstream filter for MPEG-TS compatibility
        if (video_codec or "").lower() in ("h264", "avc1"):
            cmd.extend(["-bsf:v", "h264_mp4toannexb"])
    cmd.extend([
        "-c:a", "aac",
        "-ac", "2",
        "-ar", "48000",
        "-b:a", settings.TRANSCODE_AUDIO_BITRATE,
        "-copyts", "-avoid_negative_ts", "disabled",
    ])
    cmd.extend([
        "-f", "hls",
        "-hls_playlist_type", "event",
        "-hls_segment_type", "mpegts",
        "-hls_time", str(segment_time),
        "-hls_list_size", "0",
        "-max_delay", "5000000",
        "-start_number", str(start_number),
        "-hls_segment_filename", segment_pattern,
        "-hls_flags", "independent_segments+temp_file",
    ])
    if base_url:
        cmd.extend(["-hls_base_url", base_url])
    cmd.append(playlist_path)

    logger.info(f"[hls] ffmpeg: {' '.join(cmd)}")

    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

    def _log_stderr():
        try:
            for line in proc.stderr:
                content = line.decode("utf-8", errors="replace").strip()
                if content:
                    logger.info(f"[hls:ffmpeg] {content}")
        except Exception:
            pass
    _TRANSCODE_EXECUTOR.submit(_log_stderr)

    logger.info(f"[hls] pid={proc.pid} -> {output_dir}")
    return proc


def probe_subtitle_streams(input_url: str, timeout: int = 30) -> list[dict]:
    """Probe subtitle streams from a media source.

    Returns a list of dicts: {index, codec, language, title, is_text, is_embedded}
    """
    info = probe_media_sync(input_url, timeout=timeout)
    if not info:
        return []
    text_codecs = {"subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text", "dvbsub"}
    subs = []
    for s in info.get("streams", []):
        if s.get("codec_type") != "subtitle":
            continue
        codec = (s.get("codec_name") or "").lower()
        subs.append({
            "index": int(s.get("index", -1)),
            "codec": codec,
            "language": (s.get("tags", {}).get("language") or ""),
            "title": (s.get("tags", {}).get("title") or "") or (s.get("tags", {}).get("language") or f"字幕轨 {len(subs) + 1}"),
            "is_text": codec in text_codecs,
            "is_embedded": True,
        })
    return subs


def probe_media_sync(input_url: str, timeout: int = 30) -> dict | None:
    """Use ffprobe to detect media codec info (audio_codec, video_codec, resolution, duration)"""
    cmd = [
        _find_ffprobe(), "-v", "quiet",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        "-user_agent", "Mozilla/5.0",
    ]
    if input_url.startswith("http://") or input_url.startswith("https://"):
        cmd.extend(["-analyzeduration", "5000000", "-probesize", "25000000"])
    cmd.append(input_url)

    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout)
        if proc.returncode != 0:
            return None
        info = json.loads(proc.stdout)

        streams = info.get("streams", [])
        fmt = info.get("format", {})

        audio_codec = None
        video_codec = None
        resolution = None

        for s in streams:
            ct = s.get("codec_type")
            if ct == "video" and not video_codec:
                video_codec = s.get("codec_name")
                w = s.get("width")
                h = s.get("height")
                if w and h:
                    resolution = f"{w}x{h}"
            elif ct == "audio" and not audio_codec:
                audio_codec = s.get("codec_name")

        all_audio = [s.get("codec_name") for s in streams if s.get("codec_type") == "audio"]
        if len(all_audio) > 1:
            audio_codec = "/".join(all_audio)

        duration = None
        dur_str = fmt.get("duration") or (streams[0].get("duration") if streams else None)
        if dur_str:
            try:
                duration = float(dur_str)
            except (ValueError, TypeError):
                pass

        return {
            "audio_codec": audio_codec,
            "video_codec": video_codec,
            "resolution": resolution,
            "duration": duration,
            "streams": streams,
            "format": fmt,
        }
    except Exception:
        return None


def get_video_duration_sync(input_url: str, timeout: int = 30) -> float | None:
    cmd = [
        _find_ffprobe(), "-v", "quiet",
        "-print_format", "json",
        "-show_format",
        "-user_agent", "Mozilla/5.0",
        "-analyzeduration", "5000000",
        "-probesize", "25000000",
        input_url
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout)
        if proc.returncode != 0:
            return None
        info = json.loads(proc.stdout)
        dur = info.get("format", {}).get("duration")
        if dur:
            return float(dur)
    except Exception:
        pass
    return None


def _patch_mp4_duration(data: bytes, duration_seconds: float) -> bytes:
    """Patch mvhd and mehd box in fragmented MP4 with correct duration."""
    mvhd_offset = data.find(b"mvhd")
    if mvhd_offset < 0:
        return data

    version = data[mvhd_offset + 4]
    if version == 1:
        ts_pos = mvhd_offset + 4 + 1 + 3 + 8 + 8
        timescale = struct.unpack_from(">I", data, ts_pos)[0]
        dur_pos = ts_pos + 4
        new_dur = int(duration_seconds * timescale)
        data = data[:dur_pos] + struct.pack(">Q", new_dur) + data[dur_pos + 8:]
    else:
        ts_pos = mvhd_offset + 4 + 1 + 3 + 4 + 4
        timescale = struct.unpack_from(">I", data, ts_pos)[0]
        dur_pos = ts_pos + 4
        new_dur = int(duration_seconds * timescale)
        data = data[:dur_pos] + struct.pack(">I", new_dur) + data[dur_pos + 4:]

    mehd_offset = data.find(b"mehd")
    if mehd_offset >= 0:
        v = data[mehd_offset + 4]
        if v == 1:
            fdur_pos = mehd_offset + 4 + 1 + 3
            data = data[:fdur_pos] + struct.pack(">Q", new_dur) + data[fdur_pos + 8:]
        else:
            fdur_pos = mehd_offset + 4 + 1 + 3
            data = data[:fdur_pos] + struct.pack(">I", new_dur) + data[fdur_pos + 4:]

    return data


async def transcode_audio_stream(input_url: str, duration_seconds: float | None = None):
    loop = asyncio.get_running_loop()

    cmd = [
        _find_ffmpeg(), "-y",
        "-user_agent", "Mozilla/5.0",
        "-analyzeduration", "5000000",
        "-probesize", "25000000",
        *_ffmpeg_threads(),
        "-i", input_url,
        "-c:v", "copy",
        "-c:a", "aac",
        "-ac", "2",
        "-ar", "48000",
        "-b:a", settings.TRANSCODE_AUDIO_BITRATE,
        "-movflags", "frag_keyframe+default_base_moof",
        "-f", "mp4",
        "-max_muxing_queue_size", "1024",
        "pipe:1"
    ]
    logger.info(f"[mp4:stream] ffmpeg: {' '.join(cmd)}")

    proc = await loop.run_in_executor(
        _TRANSCODE_EXECUTOR,
        lambda: subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    )

    def _log_stderr():
        try:
            for line in proc.stderr:
                content = line.decode("utf-8", errors="replace").strip()
                if content:
                    logger.info(f"[mp4:ffmpeg] {content}")
        except Exception:
            pass
    loop.run_in_executor(_TRANSCODE_EXECUTOR, _log_stderr)

    logger.info(f"[mp4:stream] pid={proc.pid} streaming...")

    try:
        header_done = duration_seconds is None or duration_seconds <= 0
        buffer = b""
        while True:
            chunk = await loop.run_in_executor(_TRANSCODE_EXECUTOR, proc.stdout.read, 64 * 1024)
            if not chunk:
                break
            if not header_done:
                buffer += chunk
                if b"mvhd" in buffer:
                    buffer = _patch_mp4_duration(buffer, duration_seconds)
                    logger.info(f"[mp4:stream] patched MOOV duration={duration_seconds}s")
                    header_done = True
                    yield buffer
                    buffer = b""
                elif len(buffer) > 256 * 1024:
                    logger.warning("[mp4:stream] mvhd not found in first 256KB, giving up")
                    header_done = True
                    yield buffer
                    buffer = b""
            else:
                yield chunk
    finally:
        if proc.poll() is None:
            logger.info("[mp4:stream] client disconnected, terminating ffmpeg")
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
            logger.info("[mp4:stream] ffmpeg cleaned up")
