"""downloads of one's data, made in the background and kept for a day

Revision ID: f6a2c9d4b137
Revises: e3b8d1f5a729
Create Date: 2026-12-27

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f6a2c9d4b137"
down_revision: Union[str, Sequence[str], None] = "e3b8d1f5a729"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "data_exports",
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("requested_at", sa.DateTime(), nullable=False),
        sa.Column("ready_at", sa.DateTime()),
        sa.Column("failed", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("data", sa.LargeBinary()),
    )


def downgrade() -> None:
    op.drop_table("data_exports")
