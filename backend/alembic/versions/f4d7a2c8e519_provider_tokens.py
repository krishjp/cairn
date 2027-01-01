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
    op.create_table(
        "apple_tokens",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("subject", sa.Text(), nullable=True),
        sa.Column("client_id", sa.Text(), nullable=False),
        sa.Column("refresh_token", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint(
            "user_id", "subject", "client_id", name="uq_apple_tokens_client"
        ),
    )


def downgrade() -> None:
    op.drop_table("apple_tokens")
