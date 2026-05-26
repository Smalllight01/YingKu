from sqlalchemy import Column, Integer, String, Float, Date, Boolean, ForeignKey, DateTime, Text, BigInteger, UniqueConstraint, func
from app.database import Base


class MediaItem(Base):
    __tablename__ = "media_items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    library_id = Column(Integer, ForeignKey("media_libraries.id"), nullable=False)
    tmdb_id = Column(String(20), nullable=True)
    type = Column(String(10), nullable=False)
    title = Column(String(500), nullable=False)
    normalized_title = Column(String(500), nullable=True)
    series_root_path = Column(String, nullable=True)
    release_year = Column(Integer, nullable=True)
    original_title = Column(String(500), nullable=True)
    runtime = Column(Integer, nullable=True)
    overview = Column(Text, nullable=True)
    poster_path = Column(String(500), nullable=True)
    backdrop_path = Column(String(500), nullable=True)
    vote_average = Column(Float, default=0)
    vote_count = Column(Integer, default=0)
    release_date = Column(Date, nullable=True)
    genres = Column(String(500), nullable=True)
    cast_data = Column(Text, nullable=True)
    crew_data = Column(Text, nullable=True)
    status = Column(String(20), default="pending")
    scraped_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class TmdbMetadataCache(Base):
    __tablename__ = "tmdb_metadata_cache"

    id = Column(Integer, primary_key=True, autoincrement=True)
    media_type = Column(String(10), nullable=False)
    tmdb_id = Column(String(20), nullable=False)
    title = Column(String(500), nullable=False)
    normalized_title = Column(String(500), nullable=True)
    original_title = Column(String(500), nullable=True)
    release_year = Column(Integer, nullable=True)
    release_date = Column(Date, nullable=True)
    runtime = Column(Integer, nullable=True)
    overview = Column(Text, nullable=True)
    vote_average = Column(Float, default=0)
    vote_count = Column(Integer, default=0)
    genres = Column(String(500), nullable=True)
    cast_data = Column(Text, nullable=True)
    crew_data = Column(Text, nullable=True)
    tmdb_poster_path = Column(String(500), nullable=True)
    tmdb_backdrop_path = Column(String(500), nullable=True)
    poster_path = Column(String(500), nullable=True)
    backdrop_path = Column(String(500), nullable=True)
    raw_data = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class MediaFile(Base):
    __tablename__ = "media_files"

    id = Column(Integer, primary_key=True, autoincrement=True)
    media_item_id = Column(Integer, ForeignKey("media_items.id"), nullable=False)
    file_path = Column(String, nullable=False)
    file_name = Column(String(500), nullable=True)
    file_size = Column(BigInteger, nullable=True)
    season_number = Column(Integer, nullable=True)
    episode_number = Column(Integer, nullable=True)
    episode_number_end = Column(Integer, nullable=True)
    episode_title = Column(String(500), nullable=True)
    season_title = Column(String(500), nullable=True)
    duration = Column(Float, nullable=True)  # format.duration (秒)
    created_at = Column(DateTime, server_default=func.now())


class MediaStream(Base):
    """对标 Jellyfin MediaStreamInfo：每条音视频流一行。"""
    __tablename__ = "media_streams"

    id = Column(Integer, primary_key=True, autoincrement=True)
    media_file_id = Column(Integer, ForeignKey("media_files.id"), nullable=False)
    stream_index = Column(Integer, nullable=False)
    stream_type = Column(String(20), nullable=False)  # Video / Audio / Subtitle
    codec = Column(String(50), nullable=True)
    profile = Column(String(50), nullable=True)
    language = Column(String(50), nullable=True)
    display_title = Column(String(500), nullable=True)
    file_path = Column(String, nullable=True)
    delivery_method = Column(String(30), nullable=True)
    bitrate = Column(Integer, nullable=True)
    channels = Column(Integer, nullable=True)
    sample_rate = Column(Integer, nullable=True)
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)
    bit_depth = Column(Integer, nullable=True)
    frame_rate = Column(Float, nullable=True)
    is_default = Column(Boolean, default=False)
    is_forced = Column(Boolean, default=False)
    is_external = Column(Boolean, default=False)


class WatchProgress(Base):
    __tablename__ = "watch_progress"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    media_item_id = Column(Integer, ForeignKey("media_items.id"), nullable=False)
    media_file_id = Column(Integer, ForeignKey("media_files.id"), nullable=True)
    position_seconds = Column(Float, default=0)
    duration_seconds = Column(Float, default=0)
    is_finished = Column(Boolean, default=False)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    @property
    def file_id(self):
        return self.media_file_id


class UserFavorite(Base):
    __tablename__ = "user_favorites"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    media_item_id = Column(Integer, ForeignKey("media_items.id"), nullable=False)
    created_at = Column(DateTime, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("user_id", "media_item_id", name="uq_user_favorite_media"),
    )
