"""a hidden score for each review

Revision ID: a9f3d7c1e5b2
Revises: f6a2c9d4b137
Create Date: 2026-12-27 12:00:00

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a9f3d7c1e5b2"
down_revision: Union[str, Sequence[str], None] = "f6a2c9d4b137"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("hike_reviews", sa.Column("placed_score", sa.Float(), nullable=True))
    op.add_column(
        "user_route_ratings", sa.Column("placing_activity_id", sa.Uuid(), nullable=True)
    )
    op.create_foreign_key(
        "fk_user_route_ratings_placing_activity",
        "user_route_ratings",
        "activities",
        ["placing_activity_id"],
        ["id"],
        ondelete="SET NULL",
    )
    # Each review starts where it has been shown until now: its level, moved as far as
    # choices moved the trail. So every trail keeps the score it has
    op.execute(
        """
        WITH means AS (
            SELECT a.user_id, a.canonical_route_id AS route_id, avg(h.score) AS mean
            FROM hike_reviews h JOIN activities a ON a.id = h.activity_id
            WHERE NOT a.is_ignored
            GROUP BY 1, 2
        )
        UPDATE hike_reviews h
        SET placed_score = greatest(0, least(10, h.score + r.rating_score - m.mean))
        FROM activities a, means m, user_route_ratings r
        WHERE a.id = h.activity_id
          AND m.user_id = a.user_id AND m.route_id = a.canonical_route_id
          AND r.user_id = a.user_id AND r.canonical_route_id = a.canonical_route_id
        """
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_user_route_ratings_placing_activity",
        "user_route_ratings",
        type_="foreignkey",
    )
    op.drop_column("user_route_ratings", "placing_activity_id")
    op.drop_column("hike_reviews", "placed_score")
