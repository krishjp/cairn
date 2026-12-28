"""an estimated way across a gap in a named route

Revision ID: b2e6f8a4c135
Revises: a1d5f7c3b924
Create Date: 2026-12-27

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b2e6f8a4c135"
down_revision: Union[str, Sequence[str], None] = "a1d5f7c3b924"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("route_proposals", sa.Column("fill", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("route_proposals", "fill")
