"""Add user favorites

Revision ID: 003
Revises: 002
Create Date: 2026-05-25
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "user_favorites",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("media_item_id", sa.Integer(), sa.ForeignKey("media_items.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "media_item_id", name="uq_user_favorite_media"),
    )
    op.create_index("ix_user_favorites_user_created", "user_favorites", ["user_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_user_favorites_user_created", table_name="user_favorites")
    op.drop_table("user_favorites")
