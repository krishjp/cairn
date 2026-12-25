"""closure suggestions

Revision ID: e6c1a9d35b78
Revises: d4b9f2c86e13
Create Date: 2026-12-25 18:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e6c1a9d35b78"
down_revision: Union[str, None] = "d4b9f2c86e13"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "closure_suggestions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("route_id", sa.Integer(), nullable=False),
        sa.Column("names", sa.Text(), nullable=False),
        sa.Column("words", sa.Text(), nullable=False),
        sa.Column("parts", sa.JSON(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("start_on", sa.Date(), nullable=True),
        sa.Column("end_on", sa.Date(), nullable=True),
        sa.Column("seen_on", sa.Date(), nullable=False),
        sa.Column("is_gone", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("notice_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(
            "kind IN ('closure', 'caution')", name="ck_closure_suggestions_kind"
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'published', 'dismissed')",
            name="ck_closure_suggestions_status",
        ),
        sa.ForeignKeyConstraint(
            ["route_id"], ["canonical_routes.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["notice_id"], ["trail_notices.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("route_id", "source", name="uq_closure_suggestions_trail"),
    )


def downgrade() -> None:
    op.drop_table("closure_suggestions")
