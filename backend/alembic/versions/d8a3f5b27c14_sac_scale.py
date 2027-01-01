"""How hard the map says a trail's paths are, by the scale of the Swiss Alpine Club.

Revision ID: d8a3f5b27c14
Revises: c6f1a9d3e847
"""

import sqlalchemy as sa
from alembic import op

revision = "d8a3f5b27c14"
down_revision = "c6f1a9d3e847"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("canonical_routes", sa.Column("sac_scale", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("canonical_routes", "sac_scale")
