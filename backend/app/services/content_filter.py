"""
Refuses slurs and threats in what other hikers read. It is only a first check: swearing
is left alone, and reporting is for everything this can't judge.
"""

import re

# Whole words, so that place names containing one aren't refused
_REFUSED = re.compile(
    r"\b("
    r"n[i1]gg(er|a)s?|f[a4]gg?[o0]ts?|k[i1]kes?|sp[i1]cs?|ch[i1]nks?|wetbacks?"
    r"|tr[a4]nn(y|ies)|retards?|kill (yourself|urself)|kys"
    r")\b",
    re.IGNORECASE,
)

REFUSAL = "That has words Ometto doesn't allow. Please change them and try again."


def is_refused(text: str | None) -> bool:
    return bool(text and _REFUSED.search(text))
