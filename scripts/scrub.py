"""
Takes real people's data out of a copy of the production database, in place, so that
it can be tested against. See TESTING.md. Never point it at production.

    python scripts/scrub.py          (DATABASE_URL names the copy)

Refuses a database whose name doesn't end in "_scrub", and one with a table or a
column it has no rule for, so that a later migration can't leak by default.
"""

import colorsys
import hashlib
import io
import os
import random
from datetime import timedelta

from PIL import Image, ImageDraw
from sqlalchemy import create_engine, text

# Public trail data, admins' notices, and what means nothing without names
KEPT = {
    "alembic_version",
    "bookmarks",
    "closure_suggestions",
    "comparisons",
    "imported_areas",
    "official_trails",
    "spatial_ref_sys",
    "trail_approaches",
    "trail_covers",
    "trail_elevations",
    "trail_ends",
    "trail_notices",
    "trail_points",
    "trail_search",
    "trail_words",
    "section_suggestions",
}
EMPTIED = ["email_logins", "strava_accounts", "data_exports", "blocks", "reports", "apple_tokens"]
# Every column of the tables that hold something personal, whether it changes or not
COLUMNS = {
    "activities": "id user_id strava_activity_id raw_polyline name sport_type distance "
    "moving_time start_date is_ignored notes reactions_count comments_count "
    "canonical_route_id match_confidence source track_breaks part_of_id track_times "
    "on_trail_m on_trail_s recording_id is_off_trail elapsed_time recorded_start "
    "date_edited time_edited",
    "apple_tokens": "id user_id client_id refresh_token created_at",
    "auth_identities": "id user_id provider subject created_at",
    "canonical_routes": "id osm_id name geometry difficulty_rating rating_score "
    "rating_mu rating_sigma description images aliases length_m parent_id start_m "
    "end_m area map_name description_source town region shape way_back is_inactive "
    "article_views",
    "blocks": "blocker_id blocked_id created_at",
    "data_exports": "user_id requested_at ready_at failed data",
    "email_logins": "id email token_hash code_hash code_attempts created_at "
    "expires_at used_at ip_hash",
    "follows": "follower_id followed_id status created_at accepted_at",
    "hike_reviews": "activity_id score placed_score public_comment reviewed_at",
    "reports": "id reporter_id reported_id activity_id reason created_at",
    "review_photos": "id activity_id data created_at lon lat quality",
    "route_proposals": "activity_id name status note created_at fill",
    "strava_accounts": "strava_id user_id access_token refresh_token expires_at",
    "user_avatars": "user_id data updated_at",
    "user_route_ratings": "user_id canonical_route_id rating_score rating_mu "
    "rating_sigma last_ranked_at public_comment is_private placing_activity_id",
    "users": "id display_name is_private is_admin username token_version",
}
WORDS = (
    "trail ridge morning steep shade water view climb loop rocks quiet windy "
    "creek summit switchbacks muddy clear early crowded worth again slow great"
).split()


def sentence(original: str, seed: str) -> str:
    """Made-up words of about the same length, so that layouts still behave."""
    chooser = random.Random(seed)
    words: list[str] = []
    while len(" ".join(words)) < len(original):
        words.append(chooser.choice(WORDS))
    return (" ".join(words)[: len(original)].strip() or "ok").capitalize()


def picture(original: bytes, seed: str) -> bytes:
    """A flat colour and a number, the shape of the picture it replaces."""
    size = Image.open(io.BytesIO(original)).size
    chooser = random.Random(seed)
    colour = colorsys.hsv_to_rgb(chooser.random(), 0.5, 0.6)
    image = Image.new("RGB", size, tuple(int(part * 255) for part in colour))
    draw = ImageDraw.Draw(image)
    draw.text(
        (size[0] / 2, size[1] / 2),
        str(chooser.randrange(100, 1000)),
        fill="white",
        anchor="mm",
        font_size=min(size) // 3,
    )
    kept = io.BytesIO()
    image.save(kept, "JPEG", quality=80)
    return kept.getvalue()


def check_covered(db) -> None:
    found: dict[str, set] = {}
    rows = db.execute(
        text(
            "SELECT c.table_name, c.column_name FROM information_schema.columns c "
            "JOIN information_schema.tables t USING (table_schema, table_name) "
            "WHERE c.table_schema = 'public' AND t.table_type = 'BASE TABLE'"
        )
    )
    for table, column in rows:
        found.setdefault(table, set()).add(column)
    for table, columns in found.items():
        if table in KEPT:
            continue
        unknown = columns - set(COLUMNS.get(table, "").split())
        if unknown:
            raise SystemExit(f"No rule for {table}: {', '.join(sorted(unknown))}")


def scrub(db) -> None:
    def run(statement: str, **values):
        return db.execute(text(statement), values)

    run(f"TRUNCATE {', '.join(EMPTIED)}")

    users = run("SELECT id FROM users ORDER BY id").scalars().all()
    for number, user in enumerate(users, 1):
        run(
            "UPDATE users SET display_name = :name, username = :username WHERE id = :id",
            name=f"Hiker {number}",
            username=f"hiker{number}",
            id=user,
        )
        run(
            "UPDATE auth_identities SET subject = CASE provider WHEN 'email' "
            "THEN :email ELSE :other END WHERE user_id = :id",
            email=f"hiker{number}@example.test",
            other=f"scrubbed-{number}",
            id=user,
        )
        # Each person's dates move together, so their own order stays
        shift = timedelta(days=random.Random(str(user)).randint(-60, -1))
        for table, columns, owner in (
            ("activities", ("start_date", "recorded_start"), "user_id = :id"),
            ("user_route_ratings", ("last_ranked_at",), "user_id = :id"),
            (
                "hike_reviews",
                ("reviewed_at",),
                "activity_id IN (SELECT id FROM activities WHERE user_id = :id)",
            ),
            (
                "review_photos",
                ("created_at",),
                "activity_id IN (SELECT id FROM activities WHERE user_id = :id)",
            ),
            (
                "route_proposals",
                ("created_at",),
                "activity_id IN (SELECT id FROM activities WHERE user_id = :id)",
            ),
            ("follows", ("created_at", "accepted_at"), "follower_id = :id"),
            ("comparisons", ("timestamp",), "user_id = :id"),
            ("bookmarks", ("created_at",), "user_id = :id"),
            ("auth_identities", ("created_at",), "user_id = :id"),
            ("user_avatars", ("updated_at",), "user_id = :id"),
        ):
            sets = ", ".join(f'"{c}" = "{c}" + :shift' for c in columns)
            run(f"UPDATE {table} SET {sets} WHERE {owner}", shift=shift, id=user)

    # A trail no map or import gave was named by a hiker, and drawn from their track
    run(
        "UPDATE canonical_routes SET name = 'Made-up Trail ' || id, aliases = NULL, "
        "geometry = ST_Translate(geometry::geometry, 0.01, 0.01), description = NULL, "
        "images = NULL, way_back = NULL WHERE osm_id IS NULL AND id NOT IN "
        "(SELECT route_id FROM official_trails WHERE route_id IS NOT NULL)"
    )

    # A hike on a trail follows the trail's line. Any other gets a made-up one, far
    # from anyone. Real tracks can show where someone lives
    run(
        "UPDATE activities a SET name = 'Hike ' || left(a.id::text, 4), notes = NULL, "
        "recording_id = NULL, strava_activity_id = NULL, track_times = NULL, "
        "track_breaks = NULL, raw_polyline = CASE "
        "WHEN a.raw_polyline IS NULL THEN NULL "
        "WHEN r.id IS NOT NULL THEN ST_GeometryN(r.geometry::geometry, 1) "
        "ELSE ST_GeomFromText('LINESTRING(-30 0, -30.01 0.01)', 4326) END "
        "FROM activities b LEFT JOIN canonical_routes r ON r.id = b.canonical_route_id "
        "WHERE a.id = b.id"
    )
    for activity, note in run(
        "SELECT activity_id, note FROM route_proposals"
    ).all():
        run(
            "UPDATE route_proposals SET name = :name, note = :note, fill = NULL "
            "WHERE activity_id = :id",
            name=f"Proposed trail {str(activity)[:4]}",
            note=note and sentence(note, str(activity)),
            id=activity,
        )

    for table, keys in (
        ("hike_reviews", ("activity_id",)),
        ("user_route_ratings", ("user_id", "canonical_route_id")),
    ):
        where = " AND ".join(f"{key} = :{key}" for key in keys)
        for row in run(
            f"SELECT {', '.join(keys)}, public_comment FROM {table} "
            "WHERE public_comment IS NOT NULL"
        ).mappings().all():
            run(
                f"UPDATE {table} SET public_comment = :made_up WHERE {where}",
                made_up=sentence(row["public_comment"], row["public_comment"]),
                **{key: row[key] for key in keys},
            )

    # The database keeps trail_search in step with the trails, but only adds words
    run("DELETE FROM trail_words")
    run(
        "INSERT INTO trail_words (word) SELECT DISTINCT word FROM trail_search, "
        "regexp_split_to_table(names || places, '\\s+') word WHERE length(word) > 1"
    )

    # Every photo is replaced, not filtered: finding the people in them would miss some
    for table, key in (("review_photos", "id"), ("user_avatars", "user_id")):
        for id in run(f"SELECT {key} FROM {table}").scalars().all():
            original = run(f"SELECT data FROM {table} WHERE {key} = :id", id=id).scalar()
            run(
                f"UPDATE {table} SET data = :data WHERE {key} = :id",
                data=picture(bytes(original), str(id)),
                id=id,
            )
    run(
        "UPDATE review_photos p SET lon = ST_X(point), lat = ST_Y(point) FROM ("
        "SELECT a.id, ST_StartPoint(ST_GeometryN(r.geometry::geometry, 1)) AS point "
        "FROM activities a JOIN canonical_routes r ON r.id = a.canonical_route_id"
        ") s WHERE p.activity_id = s.id AND p.lon IS NOT NULL"
    )
    run(
        "UPDATE review_photos SET lon = NULL, lat = NULL WHERE activity_id IN "
        "(SELECT id FROM activities WHERE canonical_route_id IS NULL)"
    )


def personal(db) -> set:
    """Everything a person typed or made, as hashes, to compare before and after."""
    found = set()
    for statement in (
        "SELECT data FROM review_photos",
        "SELECT data FROM user_avatars",
        "SELECT display_name FROM users",
        "SELECT username FROM users",
        "SELECT subject FROM auth_identities",
        "SELECT public_comment FROM hike_reviews",
        "SELECT public_comment FROM user_route_ratings",
        "SELECT notes FROM activities",
    ):
        for value in db.execute(text(statement)).scalars():
            data = value.encode() if isinstance(value, str) else value
            # Two letters can be made up by chance
            if data and len(data) > 8:
                found.add(hashlib.sha256(data).digest())
    return found


def main() -> None:
    engine = create_engine(os.environ["DATABASE_URL"])
    if not (engine.url.database or "").endswith("_scrub"):
        raise SystemExit("Only a database whose name ends in _scrub is changed.")
    with engine.begin() as db:  # All of it or none
        check_covered(db)
        before = personal(db)
        scrub(db)
        left = before & personal(db)
        if left:
            raise SystemExit(f"{len(left)} personal values survived. Nothing changed.")
        for table in EMPTIED:
            if db.execute(text(f"SELECT count(*) FROM {table}")).scalar():
                raise SystemExit(f"{table} isn't empty. Nothing changed.")
    print("Scrubbed.")


if __name__ == "__main__":
    main()
