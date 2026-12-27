"""what a hiker corrected on a hike, so a later upload doesn't undo it

Revision ID: d2a7c9b4e618
Revises: c1f5a8e2d947
Create Date: 2026-12-27

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d2a7c9b4e618"
down_revision: Union[str, Sequence[str], None] = "c1f5a8e2d947"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("activities", sa.Column("recorded_start", sa.DateTime()))
    for column in ("date_edited", "time_edited"):
        op.add_column(
            "activities",
            sa.Column(column, sa.Boolean(), nullable=False, server_default="false"),
        )


def downgrade() -> None:
    for column in ("time_edited", "date_edited", "recorded_start"):
        op.drop_column("activities", column)
