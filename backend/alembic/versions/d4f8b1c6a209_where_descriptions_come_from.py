"""where each trail's description comes from

Revision ID: d4f8b1c6a209
Revises: c9a5e2d7f418

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d4f8b1c6a209"
down_revision: Union[str, None] = "c9a5e2d7f418"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("canonical_routes", sa.Column("description_source", sa.Text()))


def downgrade() -> None:
    op.drop_column("canonical_routes", "description_source")
