"""when a follow request was approved, so following back can be offered

Revision ID: e3b8d1f5a729
Revises: d2a7c9b4e618
Create Date: 2026-12-27

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e3b8d1f5a729"
down_revision: Union[str, Sequence[str], None] = "d2a7c9b4e618"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("follows", sa.Column("accepted_at", sa.DateTime()))


def downgrade() -> None:
    op.drop_column("follows", "accepted_at")
