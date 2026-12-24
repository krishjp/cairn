"""route proposals

Revision ID: a7c2e9d41f60
Revises: e1a4c7b93d20
Create Date: 2026-12-24 22:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a7c2e9d41f60"
down_revision: Union[str, None] = "e1a4c7b93d20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "route_proposals",
        sa.Column("activity_id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["activity_id"], ["activities.id"], ondelete="CASCADE"),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'declined')",
            name="ck_route_proposals_status",
        ),
    )
    op.create_index("ix_route_proposals_status", "route_proposals", ["status"])


def downgrade() -> None:
    op.drop_table("route_proposals")
