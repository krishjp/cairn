"""indexes for finding hikes and ratings by trail, and followers by hiker

Revision ID: c5d1f8a36e79
Revises: b2c7e5d90a34
Create Date: 2026-12-25 19:00:00.000000

"""

from typing import Sequence, Union

from alembic import op


revision: str = "c5d1f8a36e79"
down_revision: Union[str, None] = "b2c7e5d90a34"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# The primary keys of the last two start with the hiker and the follower, so they are
# no help from the other side
INDEXES = (
    ("activities", "canonical_route_id"),
    ("user_route_ratings", "canonical_route_id"),
    ("follows", "followed_id"),
)


def upgrade() -> None:
    for table, column in INDEXES:
        op.create_index(op.f(f"ix_{table}_{column}"), table, [column])


def downgrade() -> None:
    for table, column in reversed(INDEXES):
        op.drop_index(op.f(f"ix_{table}_{column}"), table_name=table)
