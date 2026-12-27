"""photos on reviews, and profile pictures

Revision ID: b8d4f0a26c53
Revises: a7c3e9d15b42
Create Date: 2026-12-26

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b8d4f0a26c53"
down_revision: Union[str, Sequence[str], None] = "a7c3e9d15b42"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "review_photos",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "activity_id",
            sa.Uuid(),
            sa.ForeignKey("hike_reviews.activity_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        # Where on the trail it was taken, if the phone said and it was on the trail
        sa.Column("lon", sa.Float(), nullable=True),
        sa.Column("lat", sa.Float(), nullable=True),
    )
    op.create_index("ix_review_photos_activity_id", "review_photos", ["activity_id"])
    op.create_table(
        "user_avatars",
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("user_avatars")
    op.drop_table("review_photos")
