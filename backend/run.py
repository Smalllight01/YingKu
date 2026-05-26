"""Unified launcher with logging configuration.

Usage:
    python run.py           # production
    python run.py --reload  # development with hot-reload
"""

import sys
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parent / "logs"
LOG_DIR.mkdir(exist_ok=True)

FMT = logging.Formatter(
    "%(asctime)s %(levelname)-5s %(name)-16s %(message)s",
    datefmt="%H:%M:%S",
)

_file_handler = RotatingFileHandler(
    LOG_DIR / "server.log",
    maxBytes=10 * 1024 * 1024,
    backupCount=5,
    encoding="utf-8",
)
_file_handler.setFormatter(FMT)

_stream_handler = logging.StreamHandler()
_stream_handler.setFormatter(FMT)

for name in ("uvicorn", "uvicorn.access", "uvicorn.error", "uvicorn.asgi"):
    lg = logging.getLogger(name)
    lg.setLevel(logging.INFO)
    lg.propagate = False
    lg.handlers.clear()
    lg.addHandler(_stream_handler)
    lg.addHandler(_file_handler)


if __name__ == "__main__":
    import uvicorn

    reload = "--reload" in sys.argv
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        reload=reload,
        log_config=None,
    )
