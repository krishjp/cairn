"""who can see each ranking

Revision ID: d8a2f5c70b19
Revises: c3f8b1e6d472
Create Date: 2026-12-25 03:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d8a2f5c70b19"
down_revision: Union[str, None] = "c3f8b1e6d472"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "user_route_ratings",
        sa.Column(
            "is_private", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    # Until now the account decided
    op.execute(
        "UPDATE user_route_ratings SET is_private = true FROM users "
        "WHERE users.id = user_route_ratings.user_id AND users.is_private"
    )


def downgrade() -> None:
    op.drop_column("user_route_ratings", "is_private")
