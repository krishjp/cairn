"""one row per Strava hike, sign out everywhere, indexes by user

Revision ID: d9f3b6a21c57
Revises: c4e8a1d37b90
Create Date: 2026-12-24 12:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d9f3b6a21c57"
down_revision: Union[str, None] = "c4e8a1d37b90"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Ranks the copies of one Strava hike. The first keeps the Strava id: a visible one,
# then one on a trail, then one on a trail the hiker has rated.
RANKED_COPIES = """
CREATE TEMPORARY TABLE strava_copies ON COMMIT DROP AS
SELECT id, user_id, strava_activity_id, canonical_route_id, notes,
       row_number() OVER (
           PARTITION BY user_id, strava_activity_id ORDER BY rank
       ) AS pos,
       row_number() OVER (
           PARTITION BY user_id, strava_activity_id, canonical_route_id ORDER BY rank
       ) AS pos_on_trail,
       first_value(canonical_route_id) OVER (
           PARTITION BY user_id, strava_activity_id ORDER BY rank
       ) AS kept_route_id
FROM (
    SELECT a.*,
           ARRAY[
               a.is_ignored::int,
               (a.canonical_route_id IS NULL)::int,
               (NOT EXISTS (
                   SELECT 1 FROM user_route_ratings r
                   WHERE r.user_id = a.user_id
                     AND r.canonical_route_id = a.canonical_route_id
               ))::int
           ]::text || a.id::text AS rank
    FROM activities a
    WHERE a.strava_activity_id IS NOT NULL
) copies
"""

# A copy on a trail of its own may be what keeps a rating showing, so it stays, as a
# hike that is no longer tied to Strava.
ON_ANOTHER_TRAIL = """
    c.canonical_route_id IS NOT NULL
    AND c.canonical_route_id IS DISTINCT FROM c.kept_route_id
    AND c.pos_on_trail = 1
"""


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("token_version", sa.Integer(), server_default="0", nullable=False),
    )

    op.add_column("activities", sa.Column("track_breaks", sa.JSON(), nullable=True))

    op.execute(RANKED_COPIES)
    op.execute(
        """
        UPDATE activities a SET notes = spare.notes
        FROM strava_copies kept, (
            SELECT user_id, strava_activity_id, max(notes) AS notes
            FROM strava_copies GROUP BY user_id, strava_activity_id
        ) spare
        WHERE kept.pos = 1 AND a.id = kept.id AND a.notes IS NULL
          AND spare.user_id = kept.user_id
          AND spare.strava_activity_id = kept.strava_activity_id
        """
    )
    op.execute(
        f"""
        UPDATE activities a SET strava_activity_id = NULL
        FROM strava_copies c
        WHERE a.id = c.id AND c.pos > 1 AND {ON_ANOTHER_TRAIL}
        """
    )
    op.execute(
        f"""
        DELETE FROM activities a USING strava_copies c
        WHERE a.id = c.id AND c.pos > 1 AND NOT ({ON_ANOTHER_TRAIL})
        """
    )

    op.create_unique_constraint(
        "uq_activities_user_strava", "activities", ["user_id", "strava_activity_id"]
    )
    op.create_index(op.f("ix_activities_user_id"), "activities", ["user_id"])
    op.create_index(op.f("ix_comparisons_user_id"), "comparisons", ["user_id"])


def downgrade() -> None:
    # Removed duplicates don't come back
    op.drop_index(op.f("ix_comparisons_user_id"), table_name="comparisons")
    op.drop_index(op.f("ix_activities_user_id"), table_name="activities")
    op.drop_constraint("uq_activities_user_strava", "activities", type_="unique")
    op.drop_column("activities", "track_breaks")
    op.drop_column("users", "token_version")
