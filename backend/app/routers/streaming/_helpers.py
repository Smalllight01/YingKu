"""Shared helpers used across streaming sub-modules."""
import os
import mimetypes
import logging
from fastapi import HTTPException, Request
from fastapi.responses import Response
from jose import JWTError, jwt
from app.config import settings

logger = logging.getLogger(__name__)

_VIDEO_MIME_MAP = {
    '.mp4': 'video/mp4',
    '.mkv': 'video/x-matroska',
    '.webm': 'video/webm',
    '.avi': 'video/x-msvideo',
    '.mov': 'video/quicktime',
    '.flv': 'video/x-flv',
    '.wmv': 'video/x-ms-wmv',
    '.ts': 'video/mp2t',
    '.m3u8': 'application/vnd.apple.mpegurl',
    '.m4v': 'video/mp4',
    '.ogv': 'video/ogg',
    '.divx': 'video/x-msvideo',
}


def guess_video_mime(file_path: str) -> str:
    _, ext = os.path.splitext(file_path)
    return _VIDEO_MIME_MAP.get(ext.lower(), mimetypes.guess_type(file_path)[0] or 'video/mp4')


def vtt_file_has_cues(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            return b"-->" in f.read(1024 * 1024)
    except OSError:
        return False


def append_query(url: str, params: dict[str, str | int | None]) -> str:
    from urllib.parse import urlencode
    clean = {k: v for k, v in params.items() if v is not None and v != ""}
    if not clean:
        return url
    separator = "&" if "?" in url else "?"
    return f"{url}{separator}{urlencode(clean)}"


def playlist_response(content: str) -> Response:
    return Response(
        content=content.encode("utf-8"),
        media_type="application/vnd.apple.mpegurl",
        headers={"Cache-Control": "no-cache"},
    )


def inject_hls_segment_token(raw: str, session_id: str, token: str) -> str:
    prefix = f"/api/stream/hls/{session_id}/segment_"
    lines = raw.splitlines()
    trailing_newline = raw.endswith("\n")
    out: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(prefix) and ".ts" in stripped:
            out.append(append_query(stripped, {"token": token}))
        else:
            out.append(line)
    return "\n".join(out) + ("\n" if trailing_newline else "")


def validate_hls_token_scope(request: Request, session: dict | None):
    token = request.query_params.get("token")
    if not token:
        raise HTTPException(status_code=401, detail="Missing stream token")
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid stream token")
    if payload.get("token_use") != "stream":
        raise HTTPException(status_code=401, detail="Invalid stream token")
    if not session:
        return
    for claim, key in (("media_id", "media_id"), ("file_id", "file_id")):
        expected = session.get(key)
        actual = payload.get(claim)
        if expected is not None and actual is not None and int(actual) != int(expected):
            raise HTTPException(status_code=403, detail="Stream token scope mismatch")
