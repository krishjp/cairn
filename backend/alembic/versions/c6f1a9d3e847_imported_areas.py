"""The areas whose trails were imported, to see what is still missing.

Revision ID: c6f1a9d3e847
Revises: b4e8c1f6a359
"""

import sqlalchemy as sa
from alembic import op

revision = "c6f1a9d3e847"
down_revision = "b4e8c1f6a359"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "imported_areas",
        *(
            sa.Column(side, sa.Float(), primary_key=True)
            for side in ("south", "west", "north", "east")
        ),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("imported_areas")
