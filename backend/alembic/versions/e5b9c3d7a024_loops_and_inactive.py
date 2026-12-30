"""The way back of loops with a gap on the map, and trails that are out of use.

Revision ID: e5b9c3d7a024
Revises: d4a8b2c6f013
"""

import sqlalchemy as sa
from alembic import op

revision = "e5b9c3d7a024"
down_revision = "d4a8b2c6f013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("canonical_routes", sa.Column("way_back", sa.JSON(), nullable=True))
    op.add_column(
        "canonical_routes", sa.Column("is_inactive", sa.Boolean(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("canonical_routes", "is_inactive")
    op.drop_column("canonical_routes", "way_back")
