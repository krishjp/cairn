"""
Finding trails from what someone types, which needn't be the exact name: "mt baldy"
finds every Baldy trail, and "half dom" finds Half Dome.
"""

import re
import unicodedata

from sqlalchemy import Text, cast
from sqlmodel import and_, case, func, or_

from app.models.models import CanonicalRoute

# Words that don't tell one place from another. A trail needn't have them, so that
# "mt baldy trail" finds the Baldy Bowl and Mount Baldy Road.
COMMON = {"mount", "mountain", "trail", "hike", "path", "the", "of", "to", "at", "in"}
COMMON |= {"trails", "hikes", "hiking", "popular", "best", "top", "near", "around"}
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
# Patterns for a mistake grow with the square of a word. No trail has a longer one
MAX_FUZZY_LENGTH = 25
MAX_QUERY_LENGTH = 100
# What someone's rating here is worth next to readers of an article a month, and what
# having a description or a photo is: only famous places get those
RATING_WORTH = 200
DESCRIPTION_WORTH = 20
PHOTO_WORTH = 10
# The same hike from farther away, as "Half Dome via Mist Trail": below the hike itself
VIA_SHARE = 0.001


def plain_words(query: str) -> list[str]:
    """Without capitals, accents and apostrophes, and with short forms written out."""
    plain = unicodedata.normalize("NFKD", query[:MAX_QUERY_LENGTH].casefold())
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    plain = plain.replace("'", "").replace("’", "")
    return [SHORT_FOR.get(w, w) for w in re.findall(r"[^\W_]+", plain)]


def key_words(query: str) -> list[str]:
    """The words a trail has to have, or one like each."""
    words = plain_words(query)
    return ([w for w in words if w not in COMMON] or words)[:MAX_WORDS]


def _plain(text):
    """As `key_words` reads it: without apostrophes, so "devils" finds "Devil's"."""
    return func.lower(func.replace(func.replace(text, "'", ""), "’", ""))


def _pattern(forms: list[str]) -> str:
    """Matches any of these as a whole word."""
    return rf"\m({'|'.join(dict.fromkeys(forms))})\M"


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
    return _pattern(wrong), _pattern(missed)


def has_words(text, words: list[str]):
    """Every word is in the text, or one close to it."""
    plain = _plain(text)
    return and_(
        *(
            or_(
                plain.contains(word, autoescape=True),
                *(plain.regexp_match(pattern) for pattern in _one_off(word)),
                func.word_similarity(word, plain) >= ALIKE,
            )
            if MIN_FUZZY_LENGTH <= len(word) <= MAX_FUZZY_LENGTH
            else plain.contains(word, autoescape=True)
            for word in words
        )
    )


def likeness(text, words: list[str]):
    """Higher the closer the text's words are to the typed ones."""
    plain = _plain(text)
    total = 0
    for word in words:
        alike = func.word_similarity(word, plain)
        if MIN_FUZZY_LENGTH <= len(word) <= MAX_FUZZY_LENGTH:
            wrong, missed = _one_off(word)
            one_off = case(
                (plain.regexp_match(wrong), LETTER_WRONG),
                (plain.regexp_match(missed), LETTER_MISSED),
                else_=0.0,
            )
            alike = func.greatest(alike, one_off)
        total += alike
    return total


def popularity(ratings_count):
    """Higher for trails that more people know. `ratings_count` is how many rated it."""
    known = (
        func.coalesce(CanonicalRoute.article_views, 0)
        + RATING_WORTH * func.coalesce(ratings_count, 0)
        + case((CanonicalRoute.description.is_not(None), DESCRIPTION_WORTH), else_=0)
        + case((cast(CanonicalRoute.images, Text).like("[{%"), PHOTO_WORTH), else_=0)
    )
    name = CanonicalRoute.name
    is_via = name.icontains(" via ") & ~name.icontains(" via ferrata")
    return known * case((is_via, VIA_SHARE), else_=1.0)
