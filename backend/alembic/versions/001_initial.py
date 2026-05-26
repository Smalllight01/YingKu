"""Initial database schema

Revision ID: 001
Revises: None
Create Date: 2025-01-01
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ── users ──
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("username", sa.String(50), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(10), default="user"),
        sa.Column("is_active", sa.Boolean(), default=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("username"),
    )

    # ── webdav_configs ──
    op.create_table(
        "webdav_configs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("url", sa.String(), nullable=False),
        sa.Column("username", sa.String(100), nullable=True),
        sa.Column("password_encrypted", sa.Text(), nullable=True),
        sa.Column("path_prefix", sa.String(), nullable=True),
        sa.Column("is_connected", sa.Boolean(), default=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
    )

    # ── system_settings ──
    op.create_table(
        "system_settings",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("key", sa.String(100), nullable=False),
        sa.Column("value", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key"),
    )

    # ── media_libraries ──
    op.create_table(
        "media_libraries",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("type", sa.String(10), nullable=False),
        sa.Column("path", sa.String(), nullable=False),
        sa.Column("source", sa.String(10), default="local"),
        sa.Column("webdav_config_id", sa.Integer(), sa.ForeignKey("webdav_configs.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
    )

    # ── media_items ──
    op.create_table(
        "media_items",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("library_id", sa.Integer(), sa.ForeignKey("media_libraries.id"), nullable=False),
        sa.Column("tmdb_id", sa.String(20), nullable=True),
        sa.Column("type", sa.String(10), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("normalized_title", sa.String(500), nullable=True),
        sa.Column("series_root_path", sa.String(), nullable=True),
        sa.Column("release_year", sa.Integer(), nullable=True),
        sa.Column("original_title", sa.String(500), nullable=True),
        sa.Column("runtime", sa.Integer(), nullable=True),
        sa.Column("overview", sa.Text(), nullable=True),
        sa.Column("poster_path", sa.String(500), nullable=True),
        sa.Column("backdrop_path", sa.String(500), nullable=True),
        sa.Column("vote_average", sa.Float(), default=0),
        sa.Column("vote_count", sa.Integer(), default=0),
        sa.Column("release_date", sa.Date(), nullable=True),
        sa.Column("genres", sa.String(500), nullable=True),
        sa.Column("cast_data", sa.Text(), nullable=True),
        sa.Column("crew_data", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), default="pending"),
        sa.Column("scraped_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
    )

    # ── tmdb_metadata_cache ──
    op.create_table(
        "tmdb_metadata_cache",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("media_type", sa.String(10), nullable=False),
        sa.Column("tmdb_id", sa.String(20), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("normalized_title", sa.String(500), nullable=True),
        sa.Column("original_title", sa.String(500), nullable=True),
        sa.Column("release_year", sa.Integer(), nullable=True),
        sa.Column("release_date", sa.Date(), nullable=True),
        sa.Column("runtime", sa.Integer(), nullable=True),
        sa.Column("overview", sa.Text(), nullable=True),
        sa.Column("vote_average", sa.Float(), default=0),
        sa.Column("vote_count", sa.Integer(), default=0),
        sa.Column("genres", sa.String(500), nullable=True),
        sa.Column("cast_data", sa.Text(), nullable=True),
        sa.Column("crew_data", sa.Text(), nullable=True),
        sa.Column("tmdb_poster_path", sa.String(500), nullable=True),
        sa.Column("tmdb_backdrop_path", sa.String(500), nullable=True),
        sa.Column("poster_path", sa.String(500), nullable=True),
        sa.Column("backdrop_path", sa.String(500), nullable=True),
        sa.Column("raw_data", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("media_type", "tmdb_id"),
    )

    # ── media_files ──
    op.create_table(
        "media_files",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("media_item_id", sa.Integer(), sa.ForeignKey("media_items.id"), nullable=False),
        sa.Column("file_path", sa.String(), nullable=False),
        sa.Column("file_name", sa.String(500), nullable=True),
        sa.Column("file_size", sa.BigInteger(), nullable=True),
        sa.Column("season_number", sa.Integer(), nullable=True),
        sa.Column("episode_number", sa.Integer(), nullable=True),
        sa.Column("episode_number_end", sa.Integer(), nullable=True),
        sa.Column("season_title", sa.String(500), nullable=True),
        sa.Column("duration", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
    )

    # ── media_streams ──
    op.create_table(
        "media_streams",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("media_file_id", sa.Integer(), sa.ForeignKey("media_files.id"), nullable=False),
        sa.Column("stream_index", sa.Integer(), nullable=False),
        sa.Column("stream_type", sa.String(20), nullable=False),
        sa.Column("codec", sa.String(50), nullable=True),
        sa.Column("profile", sa.String(50), nullable=True),
        sa.Column("language", sa.String(50), nullable=True),
        sa.Column("display_title", sa.String(500), nullable=True),
        sa.Column("file_path", sa.String(), nullable=True),
        sa.Column("delivery_method", sa.String(30), nullable=True),
        sa.Column("bitrate", sa.Integer(), nullable=True),
        sa.Column("channels", sa.Integer(), nullable=True),
        sa.Column("sample_rate", sa.Integer(), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("bit_depth", sa.Integer(), nullable=True),
        sa.Column("frame_rate", sa.Float(), nullable=True),
        sa.Column("is_default", sa.Boolean(), default=False),
        sa.Column("is_forced", sa.Boolean(), default=False),
        sa.Column("is_external", sa.Boolean(), default=False),
        sa.PrimaryKeyConstraint("id"),
    )

    # ── watch_progress ──
    op.create_table(
        "watch_progress",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("media_item_id", sa.Integer(), sa.ForeignKey("media_items.id"), nullable=False),
        sa.Column("media_file_id", sa.Integer(), sa.ForeignKey("media_files.id"), nullable=True),
        sa.Column("position_seconds", sa.Float(), default=0),
        sa.Column("duration_seconds", sa.Float(), default=0),
        sa.Column("is_finished", sa.Boolean(), default=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "media_item_id", "media_file_id"),
    )

    # ── scrape_tasks ──
    op.create_table(
        "scrape_tasks",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("type", sa.String(20), nullable=False),
        sa.Column("target_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(20), default="pending"),
        sa.Column("progress", sa.Integer(), default=0),
        sa.Column("total_items", sa.Integer(), default=0),
        sa.Column("completed_items", sa.Integer(), default=0),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )

    # ── subtitles ──
    op.create_table(
        "subtitles",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("media_item_id", sa.Integer(), sa.ForeignKey("media_items.id"), nullable=False),
        sa.Column("language", sa.String(10), nullable=True),
        sa.Column("label", sa.String(50), nullable=True),
        sa.Column("file_path", sa.String(), nullable=True),
        sa.Column("source", sa.String(20), default="external"),
        sa.PrimaryKeyConstraint("id"),
    )

    # ── Indexes ──
    op.create_index("ix_media_items_status_created", "media_items", ["status", "created_at"])
    op.create_index("ix_media_items_type_status_created", "media_items", ["type", "status", "created_at"])
    op.create_index("ix_media_items_library_status_created", "media_items", ["library_id", "status", "created_at"])
    op.create_index("ix_media_items_title", "media_items", ["title"])
    op.create_index("ix_media_items_type_tmdb", "media_items", ["type", "tmdb_id"])
    op.create_index("ix_media_items_type_normalized_year", "media_items", ["type", "normalized_title", "release_year"])
    op.create_index("ix_media_items_library_series_root", "media_items", ["library_id", "series_root_path"])
    op.create_index("ix_media_files_media_item_id", "media_files", ["media_item_id"])
    op.create_index("ix_media_files_item_episode", "media_files", ["media_item_id", "season_number", "episode_number"])
    op.create_index("ix_media_files_path", "media_files", ["file_path"])
    op.create_index("ix_media_streams_file_type_index", "media_streams", ["media_file_id", "stream_type", "stream_index"])
    op.create_index("ix_watch_progress_user_updated", "watch_progress", ["user_id", "is_finished", "updated_at"])
    op.create_index("ix_watch_progress_user_media_updated", "watch_progress", ["user_id", "media_item_id", "updated_at"])
    op.create_index("ix_tmdb_metadata_cache_title_year", "tmdb_metadata_cache", ["media_type", "normalized_title", "release_year"])


def downgrade() -> None:
    op.drop_table("subtitles")
    op.drop_table("scrape_tasks")
    op.drop_table("watch_progress")
    op.drop_table("media_streams")
    op.drop_table("media_files")
    op.drop_table("tmdb_metadata_cache")
    op.drop_table("media_items")
    op.drop_table("media_libraries")
    op.drop_table("system_settings")
    op.drop_table("webdav_configs")
    op.drop_table("users")
