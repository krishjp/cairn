"""names admins give trails

Revision ID: b8d3f1a6c924
Revises: a9e2c4f7b183
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b8d3f1a6c924"
down_revision: Union[str, None] = "a9e2c4f7b183"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("canonical_routes", sa.Column("map_name", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("canonical_routes", "map_name")
