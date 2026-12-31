"""Trigram matching, for searching trails by names that aren't exact.

Revision ID: c3f7a1d5e902
Revises: b2e6f8a4c135
"""

from alembic import op

revision = "c3f7a1d5e902"
down_revision = "b2e6f8a4c135"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")


def downgrade() -> None:
    op.execute("DROP EXTENSION IF EXISTS pg_trgm")
