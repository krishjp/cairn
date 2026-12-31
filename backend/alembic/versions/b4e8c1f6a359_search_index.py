"""An index to search trails with, which the database keeps up to date itself.

Each trail that is shown has a row with its names and places as searches compare them,
where it starts, and how known it is. Words are kept apart, to find mistyped ones among.

Revision ID: b4e8c1f6a359
Revises: a7d2f4c8b613
"""

import unicodedata

import geoalchemy2
import sqlalchemy as sa
from alembic import op

revision = "b4e8c1f6a359"
down_revision = "a7d2f4c8b613"
branch_labels = None
depends_on = None

# As they were when this was written: services.trail_search has the same for what is
# typed, and a test compares them
SHORT_FOR = {
    "mt": "mount",
    "mtn": "mountain",
    "pk": "peak",
    "lk": "lake",
    "cyn": "canyon",
    "crk": "creek",
    "tr": "trail",
    "trl": "trail",
}
NOT_WRITTEN = "'’‘ʻ`"


def _accents() -> tuple[str, str]:
    """Letters with accents, and each without."""
    pairs = []
    for code in range(0xC0, 0x250):
        plain = unicodedata.normalize("NFKD", chr(code).lower())[0]
        if plain.isascii() and plain.isalpha():
            pairs.append((chr(code), plain))
    return "".join(a for a, _ in pairs), "".join(b for _, b in pairs)


def _plain_text() -> str:
    accented, plain = _accents()
    text = f"lower(translate($1, '{accented}', '{plain}'))"
    # Accents written on their own, and apostrophes, leave no gap
    dropped = NOT_WRITTEN.replace("'", "''")
    text = f"regexp_replace({text}, '[{dropped}\u0300-\u036f]', '', 'g')"
    # A line for each name, with a space around every word
    text = rf"replace({text}, E'\n', E' \n ')"
    text = rf"regexp_replace(E'\n ' || {text} || E' \n', '[^[:alnum:]\n]+', ' ', 'g')"
    for short, full in SHORT_FOR.items():
        text = f"replace({text}, ' {short} ', ' {full} ')"
    return text


INDEXED = """
    SELECT r.id, plain_text(concat_ws(E'\\n', r.name, r.aliases)) AS names,
        plain_text(concat_ws(E'\\n', r.area, r.town)) AS places,
        r.area, r.region, r.parent_id, ST_StartPoint(r.geometry) AS start_at,
        coalesce(r.article_views, 0)
            + CASE WHEN r.description IS NOT NULL THEN 20 ELSE 0 END
            + CASE WHEN r.images::text LIKE '[{%' THEN 10 ELSE 0 END AS popularity
"""
COLUMNS = "route_id, names, places, area, region, parent_id, start_at, popularity"


def upgrade() -> None:
    op.create_table(
        "trail_search",
        sa.Column("route_id", sa.Integer(), nullable=False),
        sa.Column("names", sa.Text(), nullable=False),
        sa.Column("places", sa.Text(), nullable=False),
        sa.Column("area", sa.Text(), nullable=True),
        sa.Column("region", sa.Text(), nullable=True),
        sa.Column("parent_id", sa.Integer(), nullable=True),
        sa.Column(
            "start_at",
            geoalchemy2.Geometry("POINT", srid=4326, spatial_index=False),
            nullable=False,
        ),
        sa.Column("popularity", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["route_id"], ["canonical_routes.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("route_id"),
    )
    op.create_table(
        "trail_words",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("word", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.execute(f"""
        CREATE FUNCTION plain_text(text) RETURNS text
        LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $f$ SELECT {_plain_text()} $f$
    """)
    # No word is unique: two imports that add the same one would wait for each other
    op.execute(f"""
        CREATE FUNCTION index_trail() RETURNS trigger LANGUAGE plpgsql AS $f$
        BEGIN
            DELETE FROM trail_search WHERE route_id = NEW.id;
            IF NEW.is_inactive IS TRUE OR NEW.geometry IS NULL THEN
                RETURN NULL;
            END IF;
            INSERT INTO trail_search ({COLUMNS})
            {INDEXED} FROM (SELECT NEW.*) r;
            INSERT INTO trail_words (word)
            SELECT DISTINCT typed.word FROM trail_search s,
                regexp_split_to_table(s.names || s.places, '\\s+') typed(word)
            WHERE s.route_id = NEW.id AND length(typed.word) > 1
                AND NOT EXISTS (
                    SELECT 1 FROM trail_words known WHERE known.word = typed.word
                );
            RETURN NULL;
        END $f$
    """)
    op.execute("""
        CREATE TRIGGER index_trail
        AFTER INSERT OR UPDATE OF name, aliases, area, town, region, parent_id,
            geometry, is_inactive, article_views, description, images
        ON canonical_routes FOR EACH ROW EXECUTE FUNCTION index_trail()
    """)
    op.execute(f"""
        INSERT INTO trail_search ({COLUMNS})
        {INDEXED} FROM canonical_routes r
        WHERE r.is_inactive IS NOT TRUE AND r.geometry IS NOT NULL
    """)
    op.execute("""
        INSERT INTO trail_words (word)
        SELECT DISTINCT word FROM trail_search,
            regexp_split_to_table(names || places, '\\s+') word
        WHERE length(word) > 1
    """)
    for column in ("names", "places"):
        op.create_index(
            f"ix_trail_search_{column}",
            "trail_search",
            [column],
            postgresql_using="gin",
            postgresql_ops={column: "gin_trgm_ops"},
        )
    for column in ("area", "region"):
        op.create_index(f"ix_trail_search_{column}", "trail_search", [column])
    op.create_index(
        "ix_trail_search_start_at",
        "trail_search",
        ["start_at"],
        postgresql_using="gist",
    )
    op.create_index("ix_trail_words_word", "trail_words", ["word"])
    op.execute("ANALYZE trail_search, trail_words")


def downgrade() -> None:
    op.execute("DROP TRIGGER index_trail ON canonical_routes")
    op.execute("DROP FUNCTION index_trail")
    op.drop_table("trail_words")
    op.drop_table("trail_search")
    op.execute("DROP FUNCTION plain_text")
