"""Request logging middleware."""
import time
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from fastapi import Request

logger = logging.getLogger("yingku.request")
logger.setLevel(logging.INFO)
logger.propagate = False

if not logger.handlers:
    _fmt = logging.Formatter(
        "%(asctime)s %(levelname)-5s %(name)-16s %(message)s",
        datefmt="%H:%M:%S",
    )
    _stream = logging.StreamHandler()
    _stream.setFormatter(_fmt)
    logger.addHandler(_stream)

    _log_dir = Path(__file__).resolve().parent.parent.parent / "logs"
    _log_dir.mkdir(exist_ok=True)
    _file = RotatingFileHandler(
        _log_dir / "server.log",
        maxBytes=10 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    _file.setFormatter(_fmt)
    logger.addHandler(_file)


_initialized = False


async def request_logging_middleware(request: Request, call_next):
    global _initialized
    if not _initialized:
        _initialized = True
        if logger.disabled:
            logger.disabled = False

    start = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = (time.perf_counter() - start) * 1000
    logger.info(
        "%s %s -> %s (%.1fms)",
        request.method,
        request.url.path,
        response.status_code,
        elapsed_ms,
    )
    return response
