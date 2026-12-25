"""hikes trimmed off their trail

Revision ID: c4d7a1e90b52
Revises: f3b7d1c49e60
Create Date: 2026-12-25 20:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c4d7a1e90b52"
down_revision: Union[str, None] = "f3b7d1c49e60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "activities",
        sa.Column("is_off_trail", sa.Boolean(), server_default="false", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("activities", "is_off_trail")
