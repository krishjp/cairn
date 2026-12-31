"""How often people read about a trail, to tell the popular ones.

Revision ID: a7d2f4c8b613
Revises: e5b9c3d7a024
"""

import sqlalchemy as sa
from alembic import op

revision = "a7d2f4c8b613"
down_revision = "e5b9c3d7a024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "canonical_routes", sa.Column("article_views", sa.Integer(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("canonical_routes", "article_views")
