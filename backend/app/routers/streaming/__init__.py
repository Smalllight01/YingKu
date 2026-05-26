"""Streaming routes package — modular split of the original streaming.py.

Sub-modules:
- _helpers: shared utilities (MIME guess, token validation, playlist helpers)
- direct:   direct file streaming, master playlist, PROPFIND
- hls:      HLS transcode, segment serving, subtitle extraction
"""
from fastapi import APIRouter
from app.routers.streaming.direct import router as direct_router
from app.routers.streaming.hls import router as hls_router

router = APIRouter(prefix="/stream", tags=["流媒体"])
router.include_router(direct_router)
router.include_router(hls_router)
