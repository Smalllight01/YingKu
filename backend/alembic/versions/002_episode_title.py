"""Add episode titles to media files

Revision ID: 002
Revises: 001
Create Date: 2026-05-25
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("media_files", sa.Column("episode_title", sa.String(500), nullable=True))


def downgrade() -> None:
    op.drop_column("media_files", "episode_title")
