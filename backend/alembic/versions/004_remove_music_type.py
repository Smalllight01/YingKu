"""Remove music media type

Revision ID: 004
Revises: 003
Create Date: 2026-05-25
"""
from typing import Sequence, Union

from alembic import op


revision: str = "004"
down_revision: Union[str, None] = "003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()

    conn.exec_driver_sql(
        """
        CREATE TABLE IF NOT EXISTS music_media_libraries_backup AS
        SELECT * FROM media_libraries WHERE type = 'music'
        """
    )
    conn.exec_driver_sql(
        """
        CREATE TABLE IF NOT EXISTS music_media_items_backup AS
        SELECT * FROM media_items WHERE type = 'music'
        """
    )
    conn.exec_driver_sql(
        """
        CREATE TABLE IF NOT EXISTS music_media_files_backup AS
        SELECT mf.* FROM media_files mf
        JOIN media_items mi ON mi.id = mf.media_item_id
        WHERE mi.type = 'music'
        """
    )

    conn.exec_driver_sql(
        """
        DELETE FROM media_streams
        WHERE media_file_id IN (
            SELECT mf.id FROM media_files mf
            JOIN media_items mi ON mi.id = mf.media_item_id
            WHERE mi.type = 'music'
        )
        """
    )
    conn.exec_driver_sql(
        """
        DELETE FROM subtitles
        WHERE media_item_id IN (SELECT id FROM media_items WHERE type = 'music')
        """
    )
    conn.exec_driver_sql(
        """
        DELETE FROM watch_progress
        WHERE media_item_id IN (SELECT id FROM media_items WHERE type = 'music')
        """
    )
    conn.exec_driver_sql(
        """
        DELETE FROM user_favorites
        WHERE media_item_id IN (SELECT id FROM media_items WHERE type = 'music')
        """
    )
    conn.exec_driver_sql(
        """
        DELETE FROM media_files
        WHERE media_item_id IN (SELECT id FROM media_items WHERE type = 'music')
        """
    )
    conn.exec_driver_sql("DELETE FROM media_items WHERE type = 'music'")
    conn.exec_driver_sql("DELETE FROM media_libraries WHERE type = 'music'")


def downgrade() -> None:
    conn = op.get_bind()
    conn.exec_driver_sql(
        """
        INSERT INTO media_libraries
        SELECT * FROM music_media_libraries_backup
        WHERE NOT EXISTS (
            SELECT 1 FROM media_libraries
            WHERE media_libraries.id = music_media_libraries_backup.id
        )
        """
    )
    conn.exec_driver_sql(
        """
        INSERT INTO media_items
        SELECT * FROM music_media_items_backup
        WHERE NOT EXISTS (
            SELECT 1 FROM media_items
            WHERE media_items.id = music_media_items_backup.id
        )
        """
    )
    conn.exec_driver_sql(
        """
        INSERT INTO media_files
        SELECT * FROM music_media_files_backup
        WHERE NOT EXISTS (
            SELECT 1 FROM media_files
            WHERE media_files.id = music_media_files_backup.id
        )
        """
    )
