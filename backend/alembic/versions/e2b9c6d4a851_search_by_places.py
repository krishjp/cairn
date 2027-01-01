"""Searches find trails by the peaks, viewpoints, waterfalls and passes along them.

The database copies their names to trail_search whenever trail_points changes.

Revision ID: e2b9c6d4a851
Revises: d8a3f5b27c14
"""

import sqlalchemy as sa
from alembic import op

revision = "e2b9c6d4a851"
down_revision = "d8a3f5b27c14"
branch_labels = None
depends_on = None

# Junctions and guideposts mostly have other trails' names, and trailheads the trail's
# own. services.trail_search has the same, and a test compares them
KINDS = "('peak', 'viewpoint', 'waterfall', 'pass')"
# In the order of the trail, with a place it passes twice only once
POINTS = f"""
    coalesce((
        SELECT plain_text(string_agg(name, E'\\n' ORDER BY at, name)) FROM (
            SELECT name, min(distance_m) AS at FROM trail_points
            WHERE route_id = {{id}} AND kind IN {KINDS} GROUP BY name
        ) passed
    ), '')
"""
COLUMNS = "route_id, names, places, area, region, parent_id, start_at, popularity"
# As in b4e8c1f6a359
INDEXED = """
    SELECT r.id, plain_text(concat_ws(E'\\n', r.name, r.aliases)) AS names,
        plain_text(concat_ws(E'\\n', r.area, r.town)) AS places,
        r.area, r.region, r.parent_id, ST_StartPoint(r.geometry) AS start_at,
        coalesce(r.article_views, 0)
            + CASE WHEN r.description IS NOT NULL THEN 20 ELSE 0 END
            + CASE WHEN r.images::text LIKE '[{%' THEN 10 ELSE 0 END AS popularity
"""


def _index_trail(columns: str, indexed: str, words: str) -> str:
    return f"""
        CREATE OR REPLACE FUNCTION index_trail() RETURNS trigger
        LANGUAGE plpgsql AS $f$
        BEGIN
            DELETE FROM trail_search WHERE route_id = NEW.id;
            IF NEW.is_inactive IS TRUE OR NEW.geometry IS NULL THEN
                RETURN NULL;
            END IF;
            INSERT INTO trail_search ({columns})
            {indexed} FROM (SELECT NEW.*) r;
            {words}
            RETURN NULL;
        END $f$
    """


def _add_words(text: str, route_id: str) -> str:
    return f"""
        INSERT INTO trail_words (word)
        SELECT DISTINCT typed.word FROM trail_search s,
            regexp_split_to_table({text}, '\\s+') typed(word)
        WHERE s.route_id = {route_id} AND length(typed.word) > 1
            AND NOT EXISTS (
                SELECT 1 FROM trail_words known WHERE known.word = typed.word
            );
    """


def upgrade() -> None:
    op.add_column(
        "trail_search",
        sa.Column("points", sa.Text(), server_default="", nullable=False),
    )
    op.execute(
        _index_trail(
            f"{COLUMNS}, points",
            f"{INDEXED}, {POINTS.format(id='r.id')}",
            _add_words("s.names || s.places || s.points", "NEW.id"),
        )
    )
    # Two imports of one trail wait for each other here, and the second then reads the
    # points of both. After many rows of one statement, only the first has work to do.
    op.execute(f"""
        CREATE FUNCTION index_trail_points() RETURNS trigger LANGUAGE plpgsql AS $f$
        DECLARE
            changed integer;
            passed text;
        BEGIN
            FOR changed IN
                SELECT DISTINCT id FROM unnest(ARRAY[
                    CASE WHEN TG_OP <> 'INSERT' THEN OLD.route_id END,
                    CASE WHEN TG_OP <> 'DELETE' THEN NEW.route_id END
                ]) id WHERE id IS NOT NULL ORDER BY id
            LOOP
                PERFORM 1 FROM trail_search WHERE route_id = changed FOR UPDATE;
                passed := {POINTS.format(id="changed")};
                UPDATE trail_search SET points = passed
                WHERE route_id = changed AND points <> passed;
                IF FOUND THEN
                    {_add_words("s.points", "changed")}
                END IF;
            END LOOP;
            RETURN NULL;
        END $f$
    """)
    # Not when only a distance changes, as when a trail gets another start
    for event, when in (
        ("INSERT", f"NEW.kind IN {KINDS}"),
        ("DELETE", f"OLD.kind IN {KINDS}"),
        (
            "UPDATE OF route_id, name, kind",
            f"OLD.kind IN {KINDS} OR NEW.kind IN {KINDS}",
        ),
    ):
        op.execute(f"""
            CREATE TRIGGER index_trail_points_{event.split()[0].lower()}
            AFTER {event} ON trail_points FOR EACH ROW WHEN ({when})
            EXECUTE FUNCTION index_trail_points()
        """)
    op.execute(f"""
        UPDATE trail_search s SET points = {POINTS.format(id="s.route_id")}
        WHERE EXISTS (
            SELECT 1 FROM trail_points p
            WHERE p.route_id = s.route_id AND p.kind IN {KINDS}
        )
    """)
    op.execute("""
        INSERT INTO trail_words (word)
        SELECT DISTINCT typed.word FROM trail_search,
            regexp_split_to_table(points, '\\s+') typed(word)
        WHERE length(typed.word) > 1 AND NOT EXISTS (
            SELECT 1 FROM trail_words known WHERE known.word = typed.word
        )
    """)
    op.create_index(
        "ix_trail_search_points",
        "trail_search",
        ["points"],
        postgresql_using="gin",
        postgresql_ops={"points": "gin_trgm_ops"},
    )
    op.execute("ANALYZE trail_search, trail_words")


def downgrade() -> None:
    for event in ("insert", "delete", "update"):
        op.execute(f"DROP TRIGGER index_trail_points_{event} ON trail_points")
    op.execute("DROP FUNCTION index_trail_points")
    op.execute(
        _index_trail(COLUMNS, INDEXED, _add_words("s.names || s.places", "NEW.id"))
    )
    op.drop_column("trail_search", "points")
    # Without the words that only places along trails have
    op.execute("DELETE FROM trail_words")
    op.execute("""
        INSERT INTO trail_words (word)
        SELECT DISTINCT word FROM trail_search,
            regexp_split_to_table(names || places, '\\s+') word
        WHERE length(word) > 1
    """)
