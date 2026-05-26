"""Add trigram indexes for media search

Revision ID: 006
Revises: 005
Create Date: 2026-05-25
"""
from typing import Sequence, Union

from alembic import op


revision: str = "006"
down_revision: Union[str, None] = "005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


TRIGRAM_INDEXES = (
    ("ix_media_items_title_trgm", "title"),
    ("ix_media_items_original_title_trgm", "original_title"),
    ("ix_media_items_normalized_title_trgm", "normalized_title"),
    ("ix_media_items_genres_trgm", "genres"),
    ("ix_media_items_cast_data_trgm", "cast_data"),
)


def upgrade() -> None:
    conn = op.get_bind()
    conn.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    for index_name, column_name in TRIGRAM_INDEXES:
        conn.exec_driver_sql(
            f"CREATE INDEX IF NOT EXISTS {index_name} "
            f"ON media_items USING gin ({column_name} gin_trgm_ops)"
        )


def downgrade() -> None:
    conn = op.get_bind()
    for index_name, _ in reversed(TRIGRAM_INDEXES):
        conn.exec_driver_sql(f"DROP INDEX IF EXISTS {index_name}")
