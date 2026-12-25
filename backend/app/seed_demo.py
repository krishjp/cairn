"""
Fills a development database with trails from 13 parks and made-up hikers who have
logged, ranked and reviewed them, so that feeds and scores have something in them.

    docker compose exec backend python -m app.seed_demo

Running it again starts the made-up hikers over and leaves everyone else alone. Only
hikers with an @example.com address, which nobody can own, count as made up.
"""

import json
import logging
import random
from collections import defaultdict
from datetime import datetime, time, timedelta

from geoalchemy2.shape import from_shape
from sqlmodel import Session, delete, func, select

from app.api.v1.endpoints.ranking import initialize_with_bucket, post_vote
from app.core.config import settings
from app.models.models import (
    SOURCE_GPX,
    SOURCE_MANUAL,
    Activity,
    AuthIdentity,
    Bookmark,
    CanonicalRoute,
    Comparison,
    Follow,
    TrailPoint,
    User,
    UserRouteRating,
)
from app.services.osm import SAMPLE_FILE, import_sample, import_trails
from app.services.trail_lock import TrailsBusy, changing_trails
from app.services.trail_line import TrailLine

PARKS_FILE = SAMPLE_FILE.with_name("park_trails.json")
# Found with services/photos.py's method, then checked by eye
PHOTOS_FILE = SAMPLE_FILE.with_name("trail_photos.json")
YOSEMITE = "Yosemite National Park, California"
ZION = "Zion National Park, Utah"
WALKING_M_PER_S = 0.9

# username, name, private, hikes to rank. The first four are the ones to sign in as.
HIKERS = [
    ("alex", "Alex Rivera", False, 14),
    ("priya", "Priya Nair", True, 11),
    ("jordan", "Jordan Lee", False, 3),
    ("casey", "Casey Morgan", False, 0),
    ("marcus", "Marcus Webb", False, 16),
    ("sofia", "Sofia Marino", False, 13),
    ("tomas", "Tomás Herrera", False, 12),
    ("hannah", "Hannah Schultz", False, 15),
    ("kenji", "Kenji Watanabe", False, 12),
    ("leila", "Leila Haddad", True, 10),
    ("owen", "Owen Gallagher", False, 9),
    ("nadia", "Nadia Petrova", False, 14),
    ("dev", "Dev Kapoor", False, 8),
    ("ruth", "Ruth Abernathy", False, 11),
    ("miles", "Miles Okafor", False, 13),
    ("ingrid", "Ingrid Solberg", False, 16),
    ("theo", "Theo Papadakis", True, 9),
    ("camille", "Camille Laurent", False, 10),
    ("dana", "Dana Whitehorse", False, 12),
    ("felix", "Felix Brandt", False, 7),
    ("grace", "Grace Kim", False, 14),
    ("ravi", "Ravi Menon", False, 6),
    ("elena", "Elena Vasquez-Montgomery", False, 11),
    ("walt", "Walt Jennings", False, 10),
]
ALEX_FOLLOWS = [
    "marcus",
    "sofia",
    "tomas",
    "hannah",
    "kenji",
    "leila",
    "nadia",
    "grace",
]
FOLLOW_ALEX = ["marcus", "sofia", "hannah", "grace", "owen", "ruth", "priya"]
WAITING_FOR_PRIYA = ["alex", "owen", "camille"]

# How much people tend to like the best-known trails, out of 10. The rest are random.
APPEAL = {
    "Angels Landing Trail": 9.2,
    "Mist Trail": 9.0,
    "Half Dome Trail": 9.3,
    "Skyline Trail": 9.1,
    "Franconia Ridge Trail": 8.9,
    "South Kaibab Trail": 8.7,
    "Bright Angel Trail": 8.0,
    "Emerald Lake Trail": 8.3,
    "Beehive Trail": 8.4,
    "Misery Ridge Trail": 7.9,
    "Gorge Trail": 8.2,
    "Alum Cave Trail": 7.8,
    "Riverside Walk": 5.6,
    "Rim Trail": 5.2,
    "Redwood Loop Trail": 5.8,
    "CCC Trail": 3.6,
    "Indian Trail": 3.2,
    "Rampart Ridge Trail": 3.9,
}

# By bucket. {place} is a named place on the trail.
COMMENTS = {
    3: [
        "Best day I've had outside all year.",
        "Would drive back tomorrow to do it again.",
        "Every mile of this earns its reputation.",
        "Start early. You get it almost to yourself for the first hour.",
        "Legs are done, no regrets.",
        "Took far too many photos and none of them do it justice.",
        "Brought my dad, who never hikes. He's already asking about the next one.",
        "The climb is steady rather than brutal, and the payoff is huge.",
        "{place} alone is worth the trip.",
        "Had lunch at {place} and didn't want to leave.",
        "Didn't expect {place} to look that good in person.",
    ],
    2: [
        "Good solid hike. Glad I did it, not rushing back.",
        "Nice views, but busy by mid-morning.",
        "A few great stretches with some plain walking in between.",
        "Pleasant and well signed. Good with kids who can handle some climbing.",
        "Parking was harder than the hike.",
        "Better than I expected for something this close to the road.",
        "Fine as a warm-up for the bigger hikes nearby.",
        "{place} is the best part. The rest is just okay.",
        "Turned it into a half day with a long stop at {place}.",
    ],
    1: [
        "Crowded, and not much to see for the effort.",
        "Skip it if you only have one day here.",
        "Loose rock most of the way. I didn't enjoy the descent.",
        "Too much road noise for my taste.",
        "It's fine for stretching your legs, not more than that.",
        "Expected more after all the hype.",
        "Kept waiting for it to get good.",
        "Even {place} didn't save it for me.",
    ],
}


def seed_parks(session: Session) -> dict[str, list[CanonicalRoute]]:
    """Adds the trails, and returns those of each park with their sections."""
    parks = json.loads(PARKS_FILE.read_text())["parks"]
    for park in parks:
        import_trails(park["elements"], park["context"], session)
    import_sample(session)
    sample = json.loads(SAMPLE_FILE.read_text())
    parks.append({"name": YOSEMITE, "elements": sample["elements"]})

    photos = json.loads(PHOTOS_FILE.read_text())
    trails = {}
    for park in parks:
        ids = [element["id"] for element in park["elements"]]
        trails[park["name"]] = found = session.exec(
            select(CanonicalRoute)
            .where(CanonicalRoute.osm_id.in_(ids))
            .order_by(CanonicalRoute.osm_id)
        ).all()
        for trail in found:
            trail.description = trail.description or f"In {park['name']}."
            trail.images = trail.images or photos.get(str(trail.osm_id))
            session.add(trail)
    session.commit()

    # Only the sample's own sections, not ones people have made since
    by_osm_id = {trail.osm_id: trail for trail in trails[YOSEMITE]}
    for section in sample["sections"]:
        trails[YOSEMITE] += session.exec(
            select(CanonicalRoute).where(
                CanonicalRoute.parent_id == by_osm_id[section["osm_id"]].id,
                func.abs(CanonicalRoute.start_m - section["start_m"]) < 50,
                func.abs(CanonicalRoute.end_m - section["end_m"]) < 50,
            )
        ).all()
    return trails


def reset_hikers(session: Session) -> dict[str, User]:
    """Creates the made-up hikers, or clears what they did if they exist."""
    hikers = {}
    for username, name, is_private, _ in HIKERS:
        email = f"{username}@example.com"
        user = session.exec(
            select(User)
            .join(AuthIdentity, AuthIdentity.user_id == User.id)
            .where(AuthIdentity.provider == "email", AuthIdentity.subject == email)
        ).first()
        if not user:
            taken = session.exec(select(User).where(User.username == username)).first()
            user = User(username=f"{username}_demo" if taken else username)
            session.add(user)
            session.flush()
            session.add(AuthIdentity(user_id=user.id, provider="email", subject=email))
        user.display_name, user.is_private = name, is_private
        session.add(user)
        hikers[username] = user
    session.flush()

    ids = [user.id for user in hikers.values()]
    for table in (Comparison, UserRouteRating, Activity, Bookmark):
        session.exec(delete(table).where(table.user_id.in_(ids)))
    # Follows to and from real people stay
    session.exec(
        delete(Follow).where(Follow.follower_id.in_(ids), Follow.followed_id.in_(ids))
    )
    session.commit()
    return hikers


def add_follows(hikers: dict[str, User], rng: random.Random, session: Session) -> None:
    accepted = {("alex", name) for name in ALEX_FOLLOWS}
    accepted |= {(name, "alex") for name in FOLLOW_ALEX}
    pending = {(name, "priya") for name in WAITING_FOR_PRIYA}
    # Alex's circle is fixed, Jordan has one friend and Casey has none
    others = [h[0] for h in HIKERS if h[0] not in ("alex", "jordan", "casey")]
    accepted.add(("jordan", "marcus"))
    for name in others:
        for followed in rng.sample(others, rng.randint(4, 8)):
            if followed != name and (name, followed) not in pending:
                accepted.add((name, followed))
    for status, pairs in (("accepted", accepted), ("pending", pending)):
        for follower, followed in sorted(pairs):
            session.add(
                Follow(
                    follower_id=hikers[follower].id,
                    followed_id=hikers[followed].id,
                    status=status,
                )
            )
    session.commit()


def add_hike(
    user: User,
    trail: CanonicalRoute,
    started: datetime,
    recorded: bool,
    session: Session,
    **fields,
) -> Activity:
    if recorded:
        length = TrailLine.of(trail.geometry).length
        fields = {
            "source": SOURCE_GPX,
            "raw_polyline": trail.geometry,
            "distance": length,
            "moving_time": int(length / WALKING_M_PER_S),
            "match_confidence": 1.0,
        } | fields
    else:
        fields["source"] = SOURCE_MANUAL
        started = datetime.combine(started.date(), time.min)
    hike = Activity(
        user_id=user.id,
        **{"name": trail.name, "canonical_route_id": trail.id} | fields,
        sport_type="Hike",
        start_date=started,
    )
    session.add(hike)
    session.commit()
    return hike


def rank_hikes(
    user: User,
    trails: list[CanonicalRoute],
    appeal: dict[int, float],
    comments: dict[int, dict[int, list[str]]],
    rng: random.Random,
    session: Session,
) -> None:
    """Logs and ranks trails the way the app does: a bucket, then comparisons."""
    now = datetime.utcnow()
    mood = rng.gauss(0, 0.7)  # Some people are easier to please
    liking = {t.id: appeal[t.id] + mood + rng.gauss(0, 1.3) for t in trails}
    # Mostly recent, so the feed is too
    days = sorted((int(200 * rng.random() ** 1.3) + 1 for _ in trails), reverse=True)

    ranked, said = [], set()  # Nobody writes the same thing twice
    for trail, day in zip(trails, days):
        started = (now - timedelta(days=day)).replace(
            hour=rng.randint(13, 17), minute=rng.randint(0, 59), second=0, microsecond=0
        )
        add_hike(user, trail, started, rng.random() < 0.6, session)

        like = liking[trail.id]
        bucket = 3 if like >= 7 else 2 if like >= 4 else 1
        unused = [c for c in comments[trail.id][bucket] if c not in said]
        comment = unused[0] if unused and rng.random() < 0.7 else None
        if comment:
            comments[trail.id][bucket].remove(comment)
            said.add(comment)
        initialize_with_bucket(
            route_id=trail.id,
            bucket=bucket,
            public_comment=comment,
            update=False,
            session=session,
            current_user=user,
        )
        for other in sorted(ranked, key=lambda t: abs(liking[t.id] - like))[:2]:
            winner, loser = sorted((trail, other), key=lambda t: -liking[t.id])
            post_vote(
                winner_id=winner.id,
                loser_id=loser.id,
                session=session,
                current_user=user,
            )
        # As if they had ranked it that evening
        rating = session.get(UserRouteRating, (user.id, trail.id))
        rating.last_ranked_at = started + timedelta(hours=rng.randint(6, 9))
        session.add(rating)
        session.commit()
        ranked.append(trail)


def add_unfinished(
    alex: User, parks: dict[str, list[CanonicalRoute]], ranked: list, session: Session
) -> None:
    """Hikes and bookmarks that need something from Alex, to try those screens."""
    now = datetime.utcnow()
    done = {trail.id for trail in ranked}
    unranked = [t for trails in parks.values() for t in trails if t.id not in done]
    add_hike(alex, unranked[0], now - timedelta(days=1), False, session)
    add_hike(
        alex, unranked[1], now - timedelta(days=30), False, session, is_ignored=True
    )
    # A recording of part of a trail, which the app asks about
    partly = next(t for t in parks[YOSEMITE] if t.name == "Pohono Trail")
    line = TrailLine.of(partly.geometry)
    part = line.slice(0.2 * line.length, 0.5 * line.length)
    length = 0.3 * line.length
    add_hike(
        alex,
        partly,
        now - timedelta(days=2),
        True,
        session,
        name="Morning hike",
        canonical_route_id=None,
        match_confidence=None,
        raw_polyline=from_shape(part, srid=4326),
        distance=length,
        moving_time=int(length / WALKING_M_PER_S),
    )
    for trail in unranked[2:6]:
        session.add(Bookmark(user_id=alex.id, canonical_route_id=trail.id))
    session.commit()


def seed_demo() -> None:
    rng = random.Random(2026)  # The same hikers do the same hikes every time
    with (
        changing_trails() as connection,
        Session(connection, expire_on_commit=False) as session,
    ):
        parks = seed_parks(session)
        hikers = reset_hikers(session)
        add_follows(hikers, rng, session)

        trails = [trail for found in parks.values() for trail in found]
        appeal = {t.id: APPEAL.get(t.name, rng.uniform(3.5, 8)) for t in trails}
        places = defaultdict(list)
        for point in session.exec(select(TrailPoint).order_by(TrailPoint.id)).all():
            if point.kind not in ("junction", "guidepost", "trailhead"):
                places[point.route_id].append(point.name)
        # Shuffled for each trail, so that no two of its reviews are the same
        comments = {}
        for trail in trails:
            place = rng.choice(places[trail.id]) if places[trail.id] else None
            comments[trail.id] = {
                bucket: [
                    text.format(place=place)
                    for text in rng.sample(texts, len(texts))
                    if place or "{place}" not in text
                ]
                for bucket, texts in COMMENTS.items()
            }

        for username, _, _, count in HIKERS:
            if not count:
                continue
            # People hike in a few parks, and everyone in Alex's circle knows Yosemite
            visited = rng.sample(sorted(parks), 4)
            if username == "alex" or username in ALEX_FOLLOWS:
                visited = [
                    YOSEMITE,
                    ZION,
                    *(p for p in visited if p not in (YOSEMITE, ZION)),
                ]
            pool = [trail for park in visited for trail in parks[park]]
            # Better trails get more visitors
            pool.sort(
                key=lambda t: rng.random() ** (1 / appeal[t.id] ** 2), reverse=True
            )
            chosen = pool[:count]
            rng.shuffle(chosen)
            rank_hikes(hikers[username], chosen, appeal, comments, rng, session)
            if username == "alex":
                add_unfinished(hikers["alex"], parks, chosen, session)

    print(
        f"\n{len(trails)} trails and sections in {len(parks)} parks, "
        f"{len(HIKERS)} hikers, {sum(h[3] for h in HIKERS)} ranked hikes.\n"
        "Trail data © OpenStreetMap contributors.\n\n"
        "Sign in with an email below. The code is in the backend log.\n"
        "  alex@example.com    follows 8 hikers; has hikes to finish and bookmarks\n"
        "  priya@example.com   private, with 3 follow requests\n"
        "  jordan@example.com  ranked 3 hikes, so scores are still hidden\n"
        "  casey@example.com   new: no hikes, follows nobody"
    )


def main() -> None:
    logging.basicConfig(level=logging.WARNING)
    if not settings.is_development:
        raise SystemExit("This adds made-up hikers, so it only runs in development.")
    try:
        seed_demo()
    except TrailsBusy as e:
        raise SystemExit(str(e))


if __name__ == "__main__":
    main()
