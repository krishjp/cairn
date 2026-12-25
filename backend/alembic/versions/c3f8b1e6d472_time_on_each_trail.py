"""time on each trail of a hike

Revision ID: c3f8b1e6d472
Revises: a7c2e9d41f60
Create Date: 2026-12-25 00:30:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c3f8b1e6d472"
down_revision: Union[str, None] = "a7c2e9d41f60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("activities", sa.Column("track_times", sa.JSON(), nullable=True))
    op.add_column("activities", sa.Column("on_trail_m", sa.Float(), nullable=True))
    op.add_column("activities", sa.Column("on_trail_s", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("activities", "on_trail_s")
    op.drop_column("activities", "on_trail_m")
    op.drop_column("activities", "track_times")
