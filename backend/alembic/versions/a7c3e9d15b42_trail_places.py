"""where each trail starts: its town and state

Revision ID: a7c3e9d15b42
Revises: d4f8b1c6a209
Create Date: 2026-12-26

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a7c3e9d15b42"
down_revision: Union[str, Sequence[str], None] = "d4f8b1c6a209"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("canonical_routes", sa.Column("town", sa.Text(), nullable=True))
    op.add_column("canonical_routes", sa.Column("region", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("canonical_routes", "region")
    op.drop_column("canonical_routes", "town")
