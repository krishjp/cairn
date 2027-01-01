"""What it takes to end Apple's access when an account is deleted.

Revision ID: f4d7a2c8e519
Revises: e2b9c6d4a851
"""

import sqlalchemy as sa
from alembic import op

revision = "f4d7a2c8e519"
down_revision = "e2b9c6d4a851"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "auth_identities", sa.Column("refresh_token", sa.String(), nullable=True)
    )
    op.add_column("auth_identities", sa.Column("client_id", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("auth_identities", "client_id")
    op.drop_column("auth_identities", "refresh_token")
