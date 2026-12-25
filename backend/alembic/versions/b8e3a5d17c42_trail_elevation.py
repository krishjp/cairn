"""trail elevation

Revision ID: b8e3a5d17c42
Revises: c5d1f8a36e79
Create Date: 2026-12-25 14:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b8e3a5d17c42"
down_revision: Union[str, None] = "c5d1f8a36e79"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "trail_elevations",
        sa.Column("route_id", sa.Integer(), nullable=False),
        sa.Column("up_m", sa.Float(), nullable=False),
        sa.Column("down_m", sa.Float(), nullable=False),
        sa.Column("low_m", sa.Float(), nullable=False),
        sa.Column("high_m", sa.Float(), nullable=False),
        sa.Column("profile", sa.JSON(), nullable=False),
        sa.Column("line_key", sa.Text(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["route_id"], ["canonical_routes.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("route_id"),
    )


def downgrade() -> None:
    op.drop_table("trail_elevations")
