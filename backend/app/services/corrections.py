"""
Corrects trails that were saved before imports knew better: two entries of one trail,
single paths too short to be a trail, and shapes told by an older rule.

An entry that goes is hidden, not deleted, so that links to it still work. What people
did on it moves to the trail that stays.
"""

import re
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from typing import Optional

import shapely
from geoalchemy2.shape import to_shape
from shapely.geometry import LineString
from sqlalchemy import update
from sqlmodel import Session, delete, func, or_, select

from app.models.models import (
    Activity,
    Bookmark,
    CanonicalRoute,
    ClosureSuggestion,
    Comparison,
    OfficialTrail,
    SectionSuggestion,
    TrailApproach,
    TrailCover,
    TrailEnd,
    TrailNotice,
    UserRouteRating,
)
from app.services.approaches import MIN_WAY_M
from app.services.hiding import is_liked
from app.services.official import shares
from app.services.osm_lines import MIN_TRAIL_M
from app.services.reviews import average, reviews_of
from app.services.sections import UNKNOWN_PARTS
from app.services.trail_line import METERS_PER_DEGREE, TrailLine
from app.services.trail_names import (
    have_same_name,
    name_key,
    trail_number,
    without_via,
)

# An entry is part of another one if this much of it is this close to that
PART_SHARE = 0.95
REACH_M = 30.0
# Whoever hiked an entry with at least this much of the other hiked that trail. It is
# what imports take for one trail.
SAME_HIKE_SHARE = 0.75
# Full hikes differ in where they start, so they have to be closer to be one
SAME_FULL_HIKE_SHARE = 0.93
# OpenStreetMap's ids of ways are far past those of its routes, of which it has 21
# million. A lower one can be either.
WAYS_FROM = 30_000_000
# What imports call a route without a name
UNNAMED = re.compile(r"Unnamed Trail \d+$")


# Trails whose lines are read at a time. All of them at once take too much memory.
BATCH = 2000


@dataclass(frozen=True)
class Entry:
    """A trail without its line."""

    id: int
    osm_id: Optional[int]
    name: str
    # What imports know it by
    map_name: str
    length_m: float
    place: str


@dataclass
class Duplicate:
    """Trail `drop` is the same as `keep`, or a part of it."""

    keep: Entry
    drop: Entry
    # How much of each is along the other
    drop_share: float
    keep_share: float
    why: str
    # Why a person should look first. Empty if it is certain
    doubt: str = ""


def _is_way(route: Entry) -> bool:
    return route.osm_id is not None and route.osm_id >= WAYS_FROM


def _is_route(route: Entry) -> bool:
    return route.osm_id is not None and 0 < route.osm_id < WAYS_FROM


def _is_full_hike(route: Entry) -> bool:
    """One that add_full_hikes or an admin made, which the map has no entry for."""
    return route.osm_id is None and without_via(route.map_name) != route.map_name


IS_SHOWN = (
    CanonicalRoute.parent_id.is_(None),
    CanonicalRoute.is_inactive.is_not(True),
)


def _shown(session: Session) -> list[Entry]:
    rows = session.exec(
        select(
            CanonicalRoute.id,
            CanonicalRoute.osm_id,
            CanonicalRoute.name,
            CanonicalRoute.map_name,
            CanonicalRoute.length_m,
            CanonicalRoute.area,
            CanonicalRoute.region,
        )
        .where(*IS_SHOWN)
        .order_by(CanonicalRoute.id)
    ).all()
    return [
        Entry(id, osm_id, name, map_name or name, length or 0.0, area or region or "")
        for id, osm_id, name, map_name, length, area, region in rows
    ]


def _lines(ids: Iterable[int], session: Session) -> dict[int, LineString]:
    rows = session.exec(
        select(CanonicalRoute.id, CanonicalRoute.geometry).where(
            CanonicalRoute.id.in_(list(ids))
        )
    )
    return {id: to_shape(geometry) for id, geometry in rows}


def _in_batches(groups: Iterable[list[Entry]], session: Session):
    """Each group of trails with the lines of its batch."""
    batch, count = [], 0
    for group in groups:
        batch.append(group)
        count += len(group)
        if count >= BATCH:
            lines = _lines({route.id for g in batch for route in g}, session)
            yield from ((g, lines) for g in batch)
            batch, count = [], 0
    lines = _lines({route.id for g in batch for route in g}, session)
    yield from ((g, lines) for g in batch)


def _pairs(routes: list[Entry], session: Session):
    """Trails of one name with the shorter one along the other, and their shares."""
    by_name = defaultdict(list)
    for route in routes:
        by_name[name_key(route.map_name)].append(route)
    several = [found for found in by_name.values() if len(found) > 1]
    for found, lines in _in_batches(several, session):
        found.sort(key=lambda route: (route.length_m, -route.id))
        ours = [lines[route.id] for route in found]
        tree = shapely.STRtree(ours)
        for i, line in enumerate(ours):
            near = tree.query(line, "dwithin", REACH_M / METERS_PER_DEGREE)
            for j in sorted(near[near > i].tolist()):
                if have_same_name(found[i].map_name, found[j].map_name):
                    short, long = shares(line, ours[j], REACH_M)
                    if short >= PART_SHARE:
                        yield found[i], found[j], short, long


def _choose(
    short: Entry, long: Entry, short_share: float, long_share: float
) -> Duplicate:
    """
    Which of two to keep: the one that imports go on with. That is the hiking route
    somebody mapped, before paths with its name, and those before a single path.
    """
    if _is_route(short) and not _is_route(long):
        why = "the hiking route covers less than the paths of its name"
        if long_share >= SAME_HIKE_SHARE:
            why = "the hiking route is a little shorter than the paths of its name"
        return Duplicate(short, long, long_share, short_share, "same paths", why)
    found = Duplicate(long, short, short_share, long_share, "a part of it")
    if long_share >= SAME_HIKE_SHARE:
        found.why = "the same trail"
    if _is_way(short):
        found.why = "a single path of it"
    elif _is_route(short) and _is_route(long):
        found.doubt = "both are mapped as hiking routes"
    elif not _is_route(long):
        found.doubt = "both are put together from paths"
    return found


def find_duplicates(session: Session, also: Collection[int] = ()) -> list[Duplicate]:
    """
    One for each entry to drop, with the longest trail that it is part of. Somebody has
    looked at those in `also`, so there is no doubt about them.
    """
    shown = _shown(session)
    mapped = [route for route in shown if route.osm_id is not None]
    best: dict[int, Duplicate] = {}
    for pair in _pairs(mapped, session):
        found = _choose(*pair)
        if found.drop.id in also:
            found.doubt = ""
        known = best.get(found.drop.id)
        rank = (not found.doubt, found.keep.length_m)
        if not known or rank > (not known.doubt, known.keep.length_m):
            best[found.drop.id] = found
    # Never into one that goes itself
    for found in best.values():
        seen = {found.drop.id}
        while found.keep.id in best and found.keep.id not in seen:
            after = best[found.keep.id]
            seen.add(found.keep.id)
            if after.doubt or not _keep_instead(found, after.keep, session):
                break
    hikes = [route for route in shown if _is_full_hike(route)]
    repeats = _hikes_of_the_same_trail(mapped, hikes, session)
    for found in repeats.values():
        after = best.get(found.keep.id)
        if after and not after.doubt:
            _keep_instead(found, after.keep, session)
    hikes = [route for route in hikes if route.id not in repeats]
    best |= repeats | _same_full_hikes(hikes, session)
    _doubt_two_numbers(best.values(), also, session)
    return sorted(best.values(), key=lambda found: (bool(found.doubt), found.drop.id))


def numbered_aliases(ids: Iterable[int], session: Session) -> dict[int, list[str]]:
    """The same names of trails with a number, such as of one that went into it."""
    rows = session.exec(
        select(
            CanonicalRoute.id,
            func.coalesce(CanonicalRoute.map_name, CanonicalRoute.name),
            CanonicalRoute.aliases,
        ).where(CanonicalRoute.id.in_(list(ids)))
    )
    return {
        id: [
            alias
            for alias in (aliases or "").split("\n")
            if trail_number(alias) and name_key(alias) == name_key(name)
        ]
        for id, name, aliases in rows
    }


def _doubt_two_numbers(
    found: Iterable[Duplicate], also: Collection[int], session: Session
) -> None:
    """#1 and #2 are two trails, even if both are like one without a number."""
    into = defaultdict(list)
    for each in found:
        if not each.doubt:
            into[each.keep.id].append(each)
    aliases = numbered_aliases(into, session)
    for keep_id, group in into.items():
        names = [each.drop.map_name for each in group]
        names += aliases[keep_id]
        for each in group:
            is_one = all(have_same_name(each.drop.map_name, name) for name in names)
            if not is_one and each.drop.id not in also:
                each.doubt = "another trail with its own number would go there too"


def _keep_instead(
    found: Duplicate, keep: Entry, session: Session, both: float = 0.0
) -> bool:
    """
    Into another trail, since the one it was to go into goes itself. Left for a person if
    it isn't that trail, such as #1 and #2 that are both like one without a number.
    `both` is how much of each has to be along the other.
    """
    lines = _lines((found.drop.id, keep.id), session)
    drop_share, keep_share = shares(lines[found.drop.id], lines[keep.id], REACH_M)
    found.keep, found.drop_share, found.keep_share = keep, drop_share, keep_share
    is_same = have_same_name(found.drop.map_name, keep.map_name)
    if not is_same or drop_share < PART_SHARE or min(drop_share, keep_share) < both:
        found.doubt = "it is like a third trail that goes into this one"
    return not found.doubt


def _hikes_of_the_same_trail(
    mapped: list[Entry], hikes: list[Entry], session: Session
) -> dict[int, Duplicate]:
    """Full hikes whose trail has the way there already, so they add nothing to it."""
    found: dict[int, Duplicate] = {}
    for short, long, short_share, long_share in _pairs(mapped + hikes, session):
        if _is_full_hike(short) == _is_full_hike(long):
            continue
        is_near = min(short_share, long_share) >= SAME_FULL_HIKE_SHARE
        if is_near and long.length_m - short.length_m < MIN_WAY_M:
            keep, drop, shares_ = long, short, (short_share, long_share)
            if _is_full_hike(long):
                keep, drop, shares_ = short, long, (long_share, short_share)
            found[drop.id] = Duplicate(keep, drop, *shares_, "the trail itself")
    return found


def _same_full_hikes(hikes: list[Entry], session: Session) -> dict[int, Duplicate]:
    """Two full hikes of one trail that are nearly the same walk, as two entries made."""
    found: dict[int, Duplicate] = {}
    for short, long, short_share, long_share in _pairs(hikes, session):
        is_near = min(short_share, long_share) >= SAME_FULL_HIKE_SHARE
        if is_near and long.id not in found:
            why = "the same full hike"
            found[short.id] = Duplicate(long, short, short_share, long_share, why)
    # Into the last one, not into one that goes itself
    for each in found.values():
        while each.keep.id in found and not found[each.keep.id].doubt:
            after = found[each.keep.id].keep
            if not _keep_instead(each, after, session, SAME_FULL_HIKE_SHARE):
                break
    return found


def find_stubs(session: Session, duplicates: list[Duplicate]) -> list[Entry]:
    """
    Single paths too short to be a trail, as imports leave out now, and the full hikes
    to them. Not those that somebody hiked, rated or saved, or that are known elsewhere.
    """
    shown = _shown(session)
    dropped = {found.drop.id for found in duplicates if not found.doubt}
    stubs = [
        r
        for r in shown
        if r.length_m < MIN_TRAIL_M
        and (_is_way(r) or (r.osm_id and UNNAMED.match(r.map_name)))
    ]
    hikes = defaultdict(list)
    for route in shown:
        if _is_full_hike(route):
            hikes[name_key(route.map_name)].append(route)
    found = {r.id: r for r in stubs if r.id not in dropped}
    # A hike to a path that goes into a longer trail may be one of that trail
    groups = ([stub, *hikes[name_key(stub.map_name)]] for stub in found.values())
    with_hikes = dict(found)
    for (stub, *longer), lines in _in_batches(groups, session):
        for hike in longer:
            if (
                hike.id not in dropped
                and have_same_name(stub.map_name, hike.map_name)
                and _ends_with(lines[hike.id], lines[stub.id])
            ):
                with_hikes[hike.id] = hike
    return [
        route
        for route in with_hikes.values()
        if not is_liked(session.get(CanonicalRoute, route.id), session)
    ]


def _ends_with(hike: LineString, trail: LineString) -> bool:
    """Whether a full hike was made of this trail: it goes there and along it, no more."""
    ends = {tuple(trail.coords[i][:2]) for i in (0, -1)}
    return (
        len(ends & {tuple(hike.coords[i][:2]) for i in (0, -1)}) > 0
        and shares(trail, hike, REACH_M)[0] >= PART_SHARE
    )


def find_new_shapes(session: Session) -> list[tuple[Entry, str, str]]:
    """Trails whose stored shape isn't what their line says now, each with both."""
    shown, found = _shown(session), []
    for at in range(0, len(shown), BATCH):
        batch = shown[at : at + BATCH]
        ids = [route.id for route in batch]
        rows = session.exec(
            select(
                CanonicalRoute.id, CanonicalRoute.shape, CanonicalRoute.geometry
            ).where(CanonicalRoute.id.in_(ids))
        )
        stored = {id: (shape, geometry) for id, shape, geometry in rows}
        for route in batch:
            old, geometry = stored[route.id]
            new = TrailLine.of(geometry, name=route.name).shape
            if new != old:
                found.append((route, old, new))
    return found


def why_not_merged(
    found: Duplicate, session: Session, is_approved: bool = False
) -> Optional[str]:
    """
    What only a person can decide about an entry before it goes. Once that `is_approved`,
    only what merging can't move is left.
    """
    drop = found.drop
    has = {
        "it has sections": select(CanonicalRoute.id).where(
            CanonicalRoute.parent_id == drop.id
        ),
        "an admin chose its line": select(OfficialTrail.id).where(
            OfficialTrail.route_id == drop.id, OfficialTrail.status == "used"
        ),
        "an admin chose its end": select(TrailEnd.route_id).where(
            TrailEnd.route_id == drop.id, TrailEnd.status == "ended"
        ),
    }
    if is_approved:
        has = {"it has sections": has["it has sections"]}
    elif drop.osm_id is not None:  # Each full hike has one, from when it was made
        has["an admin chose its start"] = select(TrailApproach.route_id).where(
            TrailApproach.route_id == drop.id, TrailApproach.status == "joined"
        )
    if found.keep_share < SAME_HIKE_SHARE and not is_approved:
        # They were on a part of the trail, which isn't a hike of it
        why = "people hiked, rated or saved this part, or it has a notice"
        for column in (
            Activity.canonical_route_id,
            UserRouteRating.canonical_route_id,
            Bookmark.canonical_route_id,
            TrailNotice.route_id,
        ):
            if session.exec(select(column).where(column == drop.id).limit(1)).first():
                return why
    for why, query in has.items():
        if session.exec(query.limit(1)).first() is not None:
            return why
    return None


def merge(found: Duplicate, session: Session) -> None:
    """
    Moves everything people and admins have on an entry to the trail that stays, and
    hides it. The caller commits.
    """
    # In one order, so that two of these can't wait for each other
    locked = session.exec(
        select(CanonicalRoute)
        .where(CanonicalRoute.id.in_([found.keep.id, found.drop.id]))
        .order_by(CanonicalRoute.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    keep, drop = sorted(locked, key=lambda route: route.id != found.keep.id)
    _move_hikes(keep.id, drop.id, session)
    _move_bookmarks(keep.id, drop.id, session)

    cover = session.get(TrailCover, drop.id)
    if cover and not session.get(TrailCover, keep.id):
        session.add(TrailCover(canonical_route_id=keep.id, photo_id=cover.photo_id))
    if cover:
        session.delete(cover)
    session.exec(
        update(TrailNotice)
        .where(TrailNotice.route_id == drop.id)
        .values(route_id=keep.id)
    )
    # Questions about its line, and what is worked out from it again
    for model in (TrailApproach, TrailEnd, OfficialTrail):
        session.exec(
            delete(model).where(model.route_id == drop.id, model.status == "pending")
        )
    _move_closures(keep.id, drop.id, session)
    session.exec(delete(SectionSuggestion).where(SectionSuggestion.route_id == drop.id))

    names = [*(keep.aliases or "").split("\n"), drop.map_name or drop.name]
    names += (drop.aliases or "").split("\n")
    names = [name for name in dict.fromkeys(names) if name and name != keep.name]
    keep.aliases = "\n".join(names) or None
    if not keep.description and drop.description:
        keep.description = drop.description
        keep.description_source = drop.description_source
    keep.images = keep.images or drop.images
    keep.article_views = keep.article_views or drop.article_views
    drop.is_inactive = True
    session.add_all([keep, drop])
    session.flush()


def _move_closures(keep_id: int, drop_id: int, session: Session) -> None:
    """
    What a park said of a closure that has a notice, so that a check knows the notice
    again. Its parts were measured on the other line, and the next check finds them.
    """
    rows = session.exec(
        select(ClosureSuggestion).where(
            ClosureSuggestion.route_id.in_([keep_id, drop_id])
        )
    ).all()
    ours = {row.source: row for row in rows if row.route_id == keep_id}
    for row in rows:
        if row.route_id == keep_id:
            continue
        known = ours.get(row.source)
        if row.notice_id and not known:
            row.route_id, row.parts = keep_id, UNKNOWN_PARTS
            row.version += 1
            session.add(row)
            continue
        if row.notice_id and not known.notice_id:
            known.notice_id = row.notice_id
            session.add(known)
        session.delete(row)
    session.flush()


def _move_hikes(keep_id: int, drop_id: int, session: Session) -> None:
    """Hikes with their reviews and photos, ratings, and the choices between trails."""
    session.exec(
        update(Activity)
        .where(Activity.canonical_route_id == drop_id)
        .values(canonical_route_id=keep_id)
    )
    for column in (Comparison.winner_route_id, Comparison.loser_route_id):
        session.exec(
            update(Comparison).where(column == drop_id).values({column.key: keep_id})
        )
    # Somebody who ranked both may have chosen between them
    session.exec(
        delete(Comparison).where(
            Comparison.winner_route_id == Comparison.loser_route_id
        )
    )
    session.flush()
    session.expire_all()
    for rating in session.exec(
        select(UserRouteRating).where(UserRouteRating.canonical_route_id == drop_id)
    ).all():
        known = session.get(UserRouteRating, (rating.user_id, keep_id))
        if not known:
            fields = rating.model_dump(exclude={"canonical_route_id"})
            session.delete(rating)
            session.flush()
            session.add(UserRouteRating(canonical_route_id=keep_id, **fields))
            continue
        # As with any two hikes of a trail: the score is what their reviews average.
        # Nobody gets to see what was private.
        known.is_private = known.is_private or rating.is_private
        reviews = reviews_of(rating.user_id, keep_id, session)
        if reviews:
            known.rating_score = known.rating_mu = average(reviews)
            known.public_comment = reviews[0][0].public_comment
        else:
            known.public_comment = known.public_comment or rating.public_comment
        known.last_ranked_at = max(known.last_ranked_at, rating.last_ranked_at)
        session.add(known)
        session.delete(rating)
    session.flush()


def _move_bookmarks(keep_id: int, drop_id: int, session: Session) -> None:
    has = select(Bookmark.user_id).where(Bookmark.canonical_route_id == keep_id)
    session.exec(
        delete(Bookmark).where(
            Bookmark.canonical_route_id == drop_id, Bookmark.user_id.in_(has)
        )
    )
    session.exec(
        update(Bookmark)
        .where(Bookmark.canonical_route_id == drop_id)
        .values(canonical_route_id=keep_id)
    )


def has_references(route_id: int, session: Session) -> bool:
    """Whether anything people made still points at a trail."""
    return any(
        session.exec(query.limit(1)).first() is not None
        for query in (
            select(Activity.id).where(Activity.canonical_route_id == route_id),
            select(Bookmark.user_id).where(Bookmark.canonical_route_id == route_id),
            select(UserRouteRating.user_id).where(
                UserRouteRating.canonical_route_id == route_id
            ),
            select(Comparison.id).where(
                or_(
                    Comparison.winner_route_id == route_id,
                    Comparison.loser_route_id == route_id,
                )
            ),
        )
    )
