from pydantic_settings import BaseSettings
from pydantic import Field, model_validator
import secrets
import logging

logger = logging.getLogger("yingku.config")

class Settings(BaseSettings):
    DATABASE_URL: str = "postgresql+asyncpg://zhaoyun:zhaoyun56@192.168.1.100:5433/yingku"
    # SECRET_KEY must be set via .env or environment variable in production.
    # A random key is auto-generated in development mode, but will not persist
    # across restarts (logins will be invalidated). Set it explicitly in .env.
    SECRET_KEY: str = ""
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_HOURS: int = 24
    STREAM_TOKEN_EXPIRE_MINUTES: int = 10
    ENVIRONMENT: str = "development"
    CORS_ORIGINS: str = "*"

    TMDB_API_KEY: str = Field(default="", alias="TMDB_API_KEY")
    TMDB_BASE_URL: str = "https://api.themoviedb.org/3"
    TMDB_IMAGE_BASE: str = "https://image.tmdb.org/t/p"
    OPENSUBTITLES_API_KEY: str = Field(default="", alias="OPENSUBTITLES_API_KEY")
    OPENSUBTITLES_USER_AGENT: str = "TraeMediaServer/1.0"
    SUBTITLE_API_PROVIDER: str = "assrt"  # assrt | opensubtitles
    ASSRT_API_TOKEN: str = Field(default="", alias="ASSRT_API_TOKEN")
    ASSRT_API_BASE_URL: str = "https://api.assrt.net/v1"

    HTTP_PROXY: str = ""
    HTTPS_PROXY: str = ""
    WEBDAV_VERIFY_SSL: bool = True
    WEBDAV_LIST_TIMEOUT_SECONDS: float = 30.0
    WEBDAV_LIST_RETRIES: int = 2
    WEBDAV_SCAN_CONCURRENCY: int = 6

    POSTER_CACHE_DIR: str = "data/posters"
    HLS_SEGMENT_TIME: int = 10
    HLS_CACHE_DIR: str = "data/hls_cache"
    HLS_CACHE_TTL_SECONDS: int = 3600
    HLS_CACHE_MAX_MB: int = 2048
    HLS_IDLE_TIMEOUT_SECONDS: int = 45
    HLS_STARTUP_IDLE_TIMEOUT_SECONDS: int = 30

    SCRAPE_CONCURRENCY: int = 0
    TMDB_HTTP_CONCURRENCY: int = 6
    FFPROBE_CONCURRENCY: int = 4
    MAX_TRANSCODE_SESSIONS: int = 2
    TRANSCODE_WORKERS: int = 4
    FFMPEG_THREADS: int = 0
    HW_ACCEL: str = "none"       # none | vaapi | qsv | nvenc | amf | videotoolbox
    HW_ACCEL_DEVICE: str = ""    # /dev/dri/renderD128 (for VAAPI/QSV)
    TRANSCODE_PRESET: str = "veryfast"
    TRANSCODE_CRF: int = 23
    TRANSCODE_MAXRATE: str = "6M"
    TRANSCODE_BUFSIZE: str = "12M"
    TRANSCODE_AUDIO_BITRATE: str = "192k"
    VAAPI_QP: int = 23

    # Default admin credentials created on first run.
    # Change these in .env / environment variables before starting in production!
    DEFAULT_ADMIN_USERNAME: str = "admin"
    DEFAULT_ADMIN_PASSWORD: str = ""

    @model_validator(mode="after")
    def validate_production_secrets(self):
        if self.ENVIRONMENT.lower() in {"prod", "production"}:
            if not self.SECRET_KEY:
                raise ValueError(
                    "SECRET_KEY must be set to a secure random string in production. "
                    "Generate one with: python -c 'import secrets; print(secrets.token_urlsafe(32))'"
                )
            if not self.DEFAULT_ADMIN_PASSWORD:
                raise ValueError(
                    "DEFAULT_ADMIN_PASSWORD must be set in production. "
                    "Do not leave it empty."
                )
        else:
            # Development mode: auto-generate a key if not set
            if not self.SECRET_KEY:
                self.SECRET_KEY = secrets.token_urlsafe(32)
                logger.warning(
                    "SECRET_KEY not set — auto-generated a random key for development. "
                    "All tokens will be invalidated on next restart. "
                    "Set SECRET_KEY in .env for persistence."
                )
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        if self.CORS_ORIGINS.strip() == "*":
            return ["*"]
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8"
    }

settings = Settings()
