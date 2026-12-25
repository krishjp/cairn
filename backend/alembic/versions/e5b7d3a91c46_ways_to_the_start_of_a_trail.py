"""ways to the start of a trail

Revision ID: e5b7d3a91c46
Revises: d8a2f5c70b19
Create Date: 2026-12-25 07:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e5b7d3a91c46"
down_revision: Union[str, None] = "d8a2f5c70b19"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "trail_approaches",
        sa.Column("route_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("ways", sa.JSON(), nullable=False),
        sa.Column("missing_share", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'joined', 'kept')",
            name="ck_trail_approaches_status",
        ),
        sa.ForeignKeyConstraint(
            ["route_id"], ["canonical_routes.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("route_id"),
    )
    op.create_index("ix_trail_approaches_status", "trail_approaches", ["status"])


def downgrade() -> None:
    op.drop_table("trail_approaches")
