"""trails that go on past the place they are named after

Revision ID: f3b7d1c49e60
Revises: e6c1a9d35b78
Create Date: 2026-12-25 20:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f3b7d1c49e60"
down_revision: Union[str, None] = "e6c1a9d35b78"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "trail_ends",
        sa.Column("route_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("place", sa.Text(), nullable=False),
        sa.Column("at", sa.JSON(), nullable=False),
        sa.Column("starts", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'ended', 'kept')", name="ck_trail_ends_status"
        ),
        sa.ForeignKeyConstraint(
            ["route_id"], ["canonical_routes.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("route_id"),
    )
    op.create_index("ix_trail_ends_status", "trail_ends", ["status"])


def downgrade() -> None:
    op.drop_table("trail_ends")
