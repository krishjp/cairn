"""a review for each hike

Revision ID: c9a5e2d7f418
Revises: b8d3f1a6c924

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c9a5e2d7f418"
down_revision: Union[str, None] = "b8d3f1a6c924"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "hike_reviews",
        sa.Column("activity_id", sa.Uuid(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("public_comment", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["activity_id"], ["activities.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("activity_id"),
    )
    # Each ranking so far becomes the review of the latest hike on its trail, at the
    # starting score of the level it is in
    op.execute(
        """
        INSERT INTO hike_reviews (activity_id, score, public_comment, reviewed_at)
        SELECT DISTINCT ON (r.user_id, r.canonical_route_id)
            a.id,
            CASE
                WHEN round(r.rating_score::numeric, 2) >= 7 THEN 8.5
                WHEN round(r.rating_score::numeric, 2) >= 4 THEN 5.5
                ELSE 2.0
            END,
            r.public_comment,
            r.last_ranked_at
        FROM user_route_ratings r
        JOIN activities a
            ON a.user_id = r.user_id
            AND a.canonical_route_id = r.canonical_route_id
            AND NOT a.is_ignored
        ORDER BY r.user_id, r.canonical_route_id, a.start_date DESC NULLS LAST, a.id
        """
    )


def downgrade() -> None:
    op.drop_table("hike_reviews")
