"""trail area

Revision ID: d4b9f2c86e13
Revises: b8e3a5d17c42
Create Date: 2026-12-25 16:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d4b9f2c86e13"
down_revision: Union[str, None] = "b8e3a5d17c42"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("canonical_routes", sa.Column("area", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("canonical_routes", "area")
