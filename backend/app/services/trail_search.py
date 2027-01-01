"""
Finding trails from what someone types, which needn't be the exact name: "mt baldy"
finds every Baldy trail, and "half dom" finds Half Dome. It looks through the
`trail_search` table, which the database keeps up to date.
"""

import re
import unicodedata
from dataclasses import dataclass, field

from sqlalchemy import bindparam, exists, false, not_
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import aliased
from sqlmodel import Session, Text, and_, case, func, or_, select

from app.models.models import TrailPoint, TrailSearch, TrailWord

# Words that don't tell one place from another. A trail needn't have them, so that
# "mt baldy trail" finds the Baldy Bowl and Mount Baldy Road.
COMMON = {"mount", "mountain", "trail", "hike", "path", "the", "of", "to", "at", "in"}
COMMON |= {"trails", "hikes", "hiking", "popular", "best", "top", "near", "around"}
# Though this one tells Echo Mountain from Echo Lake, for which comes first
TELLING = "mountain"
# These two are also in the database's plain_text, which changes with a migration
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
# What people know a place along a trail by. Junctions and guideposts mostly have other
# trails' names, and trailheads the trail's own. Also in the database's triggers
POINT_KINDS = ("peak", "viewpoint", "waterfall", "pass")
# "Top of the World trail" is the Top of the World
JUST_A_TRAIL = {"trail", "trails", "hike", "hikes", "path"}
NOT_WRITTEN = "'’‘ʻ`"
# Shorter words are too alike to forgive a mistake in
MIN_FUZZY_LENGTH = 4
# How alike, by trigrams, a typed word and a trail's must be: 0 to 1. Lower lets
# "Balanced" answer "baldy"
ALIKE = 0.55
# How alike a word with one letter wrong is taken to be: less than the word itself.
# A wrong or swapped letter is likelier than one missed or added, so that "balby"
# finds Baldy before Baby
LETTER_WRONG = 0.75
LETTER_MISSED = 0.65
MAX_WORDS = 6
# The least of a name that a word written together may be made of, as in "halfdome"
MIN_PART_LENGTH = 3
# Patterns for a mistake grow with the square of a word. No trail has a longer one
MAX_FUZZY_LENGTH = 25
MAX_QUERY_LENGTH = 100
# Of the words that one mistyped word could be, the likeliest
MAX_MEANT = 30
# What someone's rating here is worth next to readers of an article a month. The
# database adds a little for a description and a photo: only known places get those
RATING_WORTH = 200
# The same hike from farther away, as "Half Dome via Mist Trail": below the hike itself
VIA_SHARE = 0.001
# In its name, which is on the first line, and not in an alias
IS_VIA = r"^\n[^\n]* via (?!ferrata )"


def written_words(query: str) -> list[str]:
    """Without capitals, accents and apostrophes, as plain_text in the database."""
    plain = unicodedata.normalize("NFKD", query[:MAX_QUERY_LENGTH].casefold())
    plain = "".join(
        c for c in plain if not unicodedata.combining(c) and c not in NOT_WRITTEN
    )
    return re.findall(r"[^\W_]+", plain)


def plain_words(query: str) -> list[str]:
    """And with short forms written out."""
    return [SHORT_FOR.get(word, word) for word in written_words(query)]


def key_words(query: str) -> list[str]:
    """The words a trail has to have, or one like each."""
    words = plain_words(query)
    return ([w for w in words if w not in COMMON] or words)[:MAX_WORDS]


def telling_phrases(query: str) -> list[str]:
    """ "echo mountain" in what was typed, as names have it."""
    words = plain_words(query)
    return [
        f" {before} {word} "
        for before, word in zip(words, words[1:])
        if word == TELLING and before not in COMMON
    ]


def point_name(query: str) -> str:
    """What was typed, as the whole name of a place along a trail."""
    words = plain_words(query)
    return " ".join([w for w in words if w not in JUST_A_TRAIL] or words)


def is_missing_top(query: str):
    """
    Whether "top of the world" was typed, and not as in "top hikes", and the trail isn't
    named so: only "world" had to match.
    """
    if " top of " not in f" {' '.join(plain_words(query))} ":
        return false()
    return not_(TrailSearch.names.contains(" top "))


def is_shown():
    """A trail out of use isn't in the index, but its sections are."""
    parent = aliased(TrailSearch)
    return or_(
        TrailSearch.parent_id.is_(None),
        exists().where(parent.route_id == TrailSearch.parent_id),
    )


def _is_in_a_name(word: str, session: Session) -> bool:
    """A trail or its park or town has the word, and not only a place along a trail."""
    has_word = or_(
        TrailSearch.names.contains(f" {word} "),
        TrailSearch.places.contains(f" {word} "),
    )
    found = select(TrailSearch.route_id).where(has_word).limit(1)
    return session.exec(found).first() is not None


def written_apart(query: str, session: Session) -> str:
    """
    The query with "halfdome" as "half dome", where a trail has those two words. Also
    if "Bridalveil Falls" is along one trail, and another is the Bridal Veil Falls Trail.
    """
    words = plain_words(query)
    splits = {
        word: [
            (SHORT_FOR.get(word[:i], word[:i]), word[i:]) for i in range(2, len(word))
        ]
        for word in words[:MAX_WORDS]
        if len(word) <= MAX_FUZZY_LENGTH
    }
    parts = {part for pairs in splits.values() for pair in pairs for part in pair}
    known = set(
        session.exec(
            select(TrailWord.word).where(TrailWord.word.in_([*parts, *splits]))
        )
    )
    for word, pairs in splits.items():
        pairs = [
            pair
            for pair in pairs
            if min(map(len, pair)) >= MIN_PART_LENGTH and known.issuperset(pair)
        ]
        if not pairs or (word in known and _is_in_a_name(word, session)):
            continue
        for pair in pairs:
            apart = " ".join(pair)
            has_both = or_(
                TrailSearch.names.contains(f" {apart} "),
                TrailSearch.points.contains(f" {apart} "),
            )
            if session.exec(
                select(TrailSearch.route_id).where(is_shown(), has_both).limit(1)
            ).first():
                return " ".join(apart if each == word else each for each in words)
    return query


def _one_off(word: str) -> tuple[str, str]:
    """
    Two patterns: the word with a letter wrong or swapped with the next, and with one
    missed or added. Trigrams alone miss these in short words. `word` is letters and
    digits only.
    """
    wrong, missed = [], []
    for i in range(len(word)):
        before, after = word[:i], word[i + 1 :]
        wrong.append(f"{before}.{after}")
        if after:
            wrong.append(before + after[0] + word[i] + after[1:])
        missed += [before + after, f"{before}.{word[i:]}"]
    return tuple(f"^({'|'.join(dict.fromkeys(forms))})$" for forms in (wrong, missed))


@dataclass
class Typed:
    """A word someone typed, and those of trails that they may have meant."""

    word: str
    wrong: list[str] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)
    alike: list[str] = field(default_factory=list)

    @property
    def meant(self) -> list[str]:
        return self.wrong + self.missed + self.alike


def _is_written(typed: list[Typed], session: Session) -> bool:
    """
    A trail has every word as typed, in its name, its place or what it passes. A section
    only in its name, since a place finds whole trails.
    """
    named, placed, passed = (
        [text.contains(f" {each.word} ") for each in typed]
        for text in (TrailSearch.names, TrailSearch.places, TrailSearch.points)
    )
    in_any = and_(*(or_(*each) for each in zip(named, placed, passed)))
    has_all = or_(and_(*named), and_(TrailSearch.parent_id.is_(None), in_any))
    found = select(TrailSearch.route_id).where(is_shown(), has_all).limit(1)
    return session.exec(found).first() is not None


def typed_words(query: str, session: Session) -> list[Typed]:
    """
    The key words of what was typed. Mistakes are looked for among the few thousand
    words there are, since an index can then find the trails that have them. Not when a
    trail has the words as typed, or "half dome" would find "Haldimand à home pool" too.
    """
    typed = [Typed(word) for word in key_words(query)]
    if not typed or _is_written(typed, session):
        return typed
    known = TrailWord.word
    for each in typed:
        if not MIN_FUZZY_LENGTH <= len(each.word) <= MAX_FUZZY_LENGTH:
            continue
        wrong, missed = _one_off(each.word)
        likeness = func.word_similarity(each.word, known)
        how = case(
            (known.regexp_match(wrong), LETTER_WRONG),
            (known.regexp_match(missed), LETTER_MISSED),
            (likeness >= ALIKE, 0.0),
        )
        rows = session.exec(
            select(known, how)
            .where(how.is_not(None), known != each.word)
            .group_by(known)
            .order_by(func.greatest(how, likeness).desc(), known)
            .limit(MAX_MEANT)
        ).all()
        kinds = {LETTER_WRONG: each.wrong, LETTER_MISSED: each.missed}
        for word, kind in rows:
            kinds.get(kind, each.alike).append(word)
    return typed


def _any_word(text, words: list[str]):
    """One of these is in the text, as a whole word."""
    patterns = bindparam(None, [f"% {word} %" for word in words], type_=ARRAY(Text))
    return text.like(func.any(patterns))


def has_words(texts: list, typed: list[Typed]):
    """Every word is in one of the texts, or one that may have been meant."""
    return and_(
        *(
            or_(
                *(text.contains(each.word) for text in texts),
                *(_any_word(text, each.meant) for text in texts if each.meant),
            )
            for each in typed
        )
    )


def likeness(text, typed: list[Typed]):
    """Higher the closer the text's words are to the typed ones."""
    total = 0
    for each in typed:
        alike = func.word_similarity(each.word, text)
        one_off = [
            (_any_word(text, words), worth)
            for words, worth in (
                (each.wrong, LETTER_WRONG),
                (each.missed, LETTER_MISSED),
            )
            if words
        ]
        if one_off:
            alike = func.greatest(alike, case(*one_off, else_=0.0))
        total += alike
    return total


def popularity(ratings_count):
    """Higher for trails that more people know. `ratings_count` is how many rated it."""
    known = TrailSearch.popularity + RATING_WORTH * func.coalesce(ratings_count, 0)
    is_via = TrailSearch.names.regexp_match(IS_VIA)
    # Also below a hike that nobody knows
    return case((is_via, known * VIA_SHARE - 1), else_=known)


def matched_points(
    ids: list[int], query: str, typed: list[Typed], session: Session
) -> dict[int, str]:
    """
    The place along each trail that it was found by, where its own name, park and town
    don't say why it was.
    """
    texts = session.exec(
        select(
            TrailSearch.route_id,
            TrailSearch.names,
            TrailSearch.names + TrailSearch.places,
        ).where(TrailSearch.route_id.in_(ids), TrailSearch.points != "")
    ).all()
    name = point_name(query)

    def words_in(text: str) -> set[str]:
        """Of those typed. As has_words has it, a part of a word will do."""
        return {
            each.word
            for each in typed
            if each.word in text or any(f" {word} " in text for word in each.meant)
        }

    missing = {}
    for id, names, all_names in texts:
        left = {each.word for each in typed} - words_in(all_names)
        if left or f" {name} " not in names:
            missing[id] = left
    if not missing:
        return {}
    points = session.exec(
        select(TrailPoint.route_id, TrailPoint.name)
        .where(TrailPoint.route_id.in_(missing), TrailPoint.kind.in_(POINT_KINDS))
        .order_by(TrailPoint.route_id, TrailPoint.distance_m, TrailPoint.id)
    ).all()
    found: dict[int, tuple[tuple, str]] = {}
    for id, point in points:
        plain = plain_words(point)
        is_it = plain == name.split()
        text = f" {' '.join(plain)} "
        fit = (is_it, len(words_in(text) & missing[id]), len(words_in(text)))
        # The first along the trail of those that fit as well
        if (is_it or fit[1]) and (id not in found or fit > found[id][0]):
            found[id] = fit, point
    return {id: point for id, (_, point) in found.items()}
