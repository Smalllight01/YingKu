import os
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from app.config import settings
from app.database import init_db
from app.services.auth_service import init_admin
from app.middleware.logging import request_logging_middleware

from app.routers import auth, users, media, libraries, webdav, subtitles, streaming, progress, scraping
from app.routers import settings as settings_router
from app.routers import search
from app.jellyfin.router import router as jellyfin_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    import asyncio
    await init_db()
    from app.database import async_session
    async with async_session() as db:
        await init_admin(db)
        await _recover_stuck_scrape_tasks(db)
    os.makedirs(settings.POSTER_CACHE_DIR, exist_ok=True)
    os.makedirs(settings.HLS_CACHE_DIR, exist_ok=True)
    try:
        from app.services.transcode_service import detect_hardware
        detect_hardware()
    except Exception:
        logging.getLogger(__name__).exception("Hardware detection failed during startup")
    cleanup_task = asyncio.create_task(_periodic_cleanup())
    yield
    cleanup_task.cancel()
    try:
        await cleanup_task
    except asyncio.CancelledError:
        pass
    try:
        from app.services.task_manager import cancel_running_tasks
        await cancel_running_tasks()
    except Exception:
        logging.getLogger(__name__).exception("Failed to cancel background tasks")
    try:
        from app.services.scraper_service import close_tmdb_client
        await close_tmdb_client()
    except Exception:
        logging.getLogger(__name__).exception("Failed to close TMDB client")


async def _recover_stuck_scrape_tasks(db):
    """Mark scrape tasks that were interrupted by a server restart as failed."""
    from datetime import datetime, timezone
    from sqlalchemy import select
    from app.models.settings import ScrapeTask

    result = await db.execute(
        select(ScrapeTask).where(ScrapeTask.status == "running")
    )
    stuck = result.scalars().all()
    if stuck:
        now = datetime.now(timezone.utc)
        for task in stuck:
            task.status = "failed"
            task.error_message = "服务器重启导致任务中断，请重新触发"
            task.updated_at = now
            task.finished_at = now
        await db.commit()


async def _periodic_cleanup():
    import asyncio as _asyncio
    import time as _time
    from app.services.transcode_service import cleanup_hls_cache, cleanup_old_sessions
    last_cache_cleanup = 0.0
    while True:
        await _asyncio.sleep(15)
        try:
            cleanup_old_sessions()
            now = _time.time()
            if now - last_cache_cleanup >= 300:
                cleanup_hls_cache()
                last_cache_cleanup = now
        except Exception:
            pass


app = FastAPI(
    title="小雅媒体服务器 API",
    description="类Emby的个人媒体服务器后端API",
    version="1.0.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=settings.cors_origin_list != ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.middleware("http")(request_logging_middleware)

app.include_router(auth.router, prefix="/api")
app.include_router(users.router, prefix="/api")
app.include_router(media.router, prefix="/api")
app.include_router(libraries.router, prefix="/api")
app.include_router(webdav.router, prefix="/api")
app.include_router(subtitles.router, prefix="/api")
app.include_router(streaming.router, prefix="/api")
app.include_router(progress.router, prefix="/api")
app.include_router(scraping.router, prefix="/api")
app.include_router(settings_router.router, prefix="/api")
app.include_router(search.router, prefix="/api")

poster_dir = os.path.abspath(settings.POSTER_CACHE_DIR)
os.makedirs(poster_dir, exist_ok=True)
app.mount("/posters", StaticFiles(directory=poster_dir), name="posters")

# Jellyfin 兼容路由（同时注册 / 和 /emby 前缀以兼容 Emby 客户端）
app.include_router(jellyfin_router)
app.include_router(jellyfin_router, prefix="/emby")

# 前端静态文件 (生产部署时 dist/ 复制到 backend/static/)
_STATIC_DIR = os.path.join(os.path.dirname(__file__), "..", "static")
if os.path.isdir(_STATIC_DIR):
    app.mount("/assets", StaticFiles(directory=os.path.join(_STATIC_DIR, "assets")), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        """SPA catch-all: API 以外所有路径返回 index.html"""
        file_path = os.path.join(_STATIC_DIR, full_path)
        if os.path.isfile(file_path):
            return FileResponse(file_path)
        return FileResponse(os.path.join(_STATIC_DIR, "index.html"))


@app.get("/api/health")
async def health():
    return {"status": "ok", "version": "1.0.0"}
