"""trail notices

Revision ID: a6d4f0b82e15
Revises: f1c9e4a7b350
Create Date: 2026-12-25 12:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a6d4f0b82e15"
down_revision: Union[str, None] = "f1c9e4a7b350"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "trail_notices",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("route_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("start_on", sa.Date(), nullable=True),
        sa.Column("end_on", sa.Date(), nullable=True),
        sa.Column("checked_on", sa.Date(), nullable=False),
        sa.Column("ended_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(
            "kind IN ('permit', 'closure', 'caution')", name="ck_trail_notices_kind"
        ),
        sa.CheckConstraint("end_on >= start_on", name="ck_trail_notices_dates"),
        sa.ForeignKeyConstraint(
            ["route_id"], ["canonical_routes.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_trail_notices_route_id", "trail_notices", ["route_id"])


def downgrade() -> None:
    op.drop_table("trail_notices")
