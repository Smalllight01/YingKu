"""Add Postgres indexes for scan, scrape, and playback paths

Revision ID: 005
Revises: 004
Create Date: 2026-05-25
"""
from typing import Sequence, Union

from alembic import op


revision: str = "005"
down_revision: Union[str, None] = "004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


INDEXES = (
    (
        "ix_media_files_item_path",
        "media_files",
        "media_item_id, file_path",
    ),
    (
        "ix_media_streams_file_external_path",
        "media_streams",
        "media_file_id, is_external, file_path",
    ),
    (
        "ix_subtitles_item_path",
        "subtitles",
        "media_item_id, file_path",
    ),
    (
        "ix_scrape_tasks_status_updated",
        "scrape_tasks",
        "status, updated_at",
    ),
    (
        "ix_scrape_tasks_type_target_status",
        "scrape_tasks",
        "type, target_id, status",
    ),
    (
        "ix_media_items_library_normalized_year",
        "media_items",
        "library_id, normalized_title, release_year",
    ),
)


def upgrade() -> None:
    conn = op.get_bind()
    for index_name, table_name, columns in INDEXES:
        conn.exec_driver_sql(
            f"CREATE INDEX IF NOT EXISTS {index_name} ON {table_name} ({columns})"
        )


def downgrade() -> None:
    conn = op.get_bind()
    for index_name, _, _ in reversed(INDEXES):
        conn.exec_driver_sql(f"DROP INDEX IF EXISTS {index_name}")
