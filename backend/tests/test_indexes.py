"""The app's own queries use the indexes made for them."""

import re

from sqlalchemy import event, text
from sqlmodel import select

from app.models.models import CanonicalRoute, User

API = "/api/v1"

# Enough rows that reading a whole table is the slower way
FILL = """
INSERT INTO users (id, username, is_private, is_admin)
SELECT md5('index' || i)::uuid, 'index_' || i, false, false
FROM generate_series(1, 3000) i;
INSERT INTO canonical_routes (name, geometry, rating_score, rating_mu, rating_sigma)
SELECT 'Index ' || i, 'SRID=4326;LINESTRING(5 5, 5 5.02)', 5, 5, 1.5
FROM generate_series(0, 299) i;
CREATE TEMP TABLE hiked ON COMMIT DROP AS
SELECT u.id AS user_id, r.id AS route_id
FROM generate_series(1, 3000) i
JOIN users u ON u.username = 'index_' || i
JOIN canonical_routes r ON r.name = 'Index ' || i % 300;
INSERT INTO activities
    (id, user_id, source, canonical_route_id, is_ignored, reactions_count, comments_count)
SELECT gen_random_uuid(), user_id, 'manual', route_id, false, 0, 0 FROM hiked;
INSERT INTO user_route_ratings
    (user_id, canonical_route_id, rating_score, rating_mu, rating_sigma, last_ranked_at)
SELECT user_id, route_id, 5, 5, 1.5, now() FROM hiked;
INSERT INTO follows (follower_id, followed_id, status, created_at)
SELECT md5('index' || i)::uuid, md5('index' || i % 3000 + 1)::uuid, 'pending', now()
FROM generate_series(1, 3000) i;
ANALYZE users, canonical_routes, activities, user_route_ratings, follows;
"""


def test_indexes_are_used(client, session):
    connection = session.connection()
    connection.execute(text(FILL))
    me = session.exec(select(User).where(User.username == "index_7")).one()
    session.info["added_users"].append(me)  # Signs them in: see conftest
    route = session.exec(
        select(CanonicalRoute).where(CanonicalRoute.name == "Index 7")
    ).one()

    def plans(path) -> str:
        """How the database runs each query of a page."""
        queries = []

        def note(_, cursor, statement, parameters, *__):
            if re.match(r"\s*SELECT", statement):
                queries.append(cursor.mogrify(statement, parameters).decode())

        event.listen(connection, "before_cursor_execute", note)
        assert client.get(f"{API}{path}").status_code == 200
        event.remove(connection, "before_cursor_execute", note)
        explained = [
            connection.exec_driver_sql("EXPLAIN " + query.replace("%", "%%"))
            for query in queries
        ]
        return "\n".join(line for plan in explained for (line,) in plan)

    page = plans(f"/ranking/route/{route.id}")
    assert "ix_user_route_ratings_canonical_route_id" in page
    assert "ix_activities_canonical_route_id" in page
    assert "ix_follows_followed_id" in plans("/users/requests")
