"""Forgetting a small promise (W8c). A leaf module: pure, no I/O, no model call.

A promise about something trivial ("sana çay getiririm") is forgotten by a seeded draw, the
same one in every process and after a save/load (sha256 like almanac.py). How likely depends on
the person: a scatterbrained or very old or very young one forgets more, a meticulous one less,
and a promise to someone close slips less often (rate_for). A forgotten promise
stays silent past its usual reminder and comes back LATE_RECALL after it was made, as a
remembering with room for an excuse. A promise with a time, money, a medicine or an "mutlaka"
is never forgotten; appointments are not touched here at all.
"""

import datetime
import hashlib
import re

from persona.turkce import fold

FORGET_RATE = 0.22  # the share of trivial promises that slip the mind of an average resident
RATE_MIN, RATE_MAX = 0.05, 0.6
# Read off the town file's `innate` (and age), no new field: a resident may carry an explicit
# temperament["forgetful"] multiplier instead.
_TIDY = tuple(fold(w) for w in ("titiz", "dikkatli", "disiplinli", "düzenli", "kararlı"))
_SCATTY = tuple(fold(w) for w in ("dalgın", "dağınık", "unutkan", "huzursuz", "hızlı", "aceleci",
                                  "heyecanlı"))
TIDY, SCATTY = 0.5, 1.8
OLD_AT, VERY_OLD_AT, YOUNG_BELOW = 60, 70, 22
OLD, VERY_OLD, YOUNG = 1.2, 1.5, 1.15
CLOSE_AT, CLOSE = 0.2, 0.6  # affection for the one promised to, and the factor it brings
LATE_RECALL = datetime.timedelta(hours=3)
# What makes a promise matter: a clock time, "saat", money, debt, medicine, a sure word.
# Matched on the folded text, at the start of a word ("parayı", "borcum").
_IMPORTANT = re.compile(r"\d{1,2}[:.]\d{2}|'?\b\d{1,2}'(?:te|de|ta|da)\b|\bsaat|\bborc|\bpara"
                        r"|\btl\b|\bilac|\bdoktor|\brandevu|\bmutlaka|\bkesin|\byarin|\bunutma"
                        r"|\bhaber ver|\bsonuc|\bcevap")


def is_trivial(what):
    return not _IMPORTANT.search(fold(what or ""))


def rate_for(scratch=None, affection=0.0):
    """The chance this resident forgets a trivial promise: FORGET_RATE times their temper (the
    town file's innate words, age) and times CLOSE when the one promised to is close (affection)."""
    p = FORGET_RATE
    innate = fold(getattr(scratch, "innate", "") or "")
    p *= TIDY if any(w in innate for w in _TIDY) else 1.0
    p *= SCATTY if any(w in innate for w in _SCATTY) else 1.0
    age = getattr(scratch, "age", None)
    if isinstance(age, (int, float)):
        p *= VERY_OLD if age >= VERY_OLD_AT else OLD if age >= OLD_AT else YOUNG if age < YOUNG_BELOW else 1.0
    extra = (getattr(scratch, "temperament", None) or {}).get("forgetful")
    p *= extra if isinstance(extra, (int, float)) and extra > 0 else 1.0
    p *= CLOSE if affection >= CLOSE_AT else 1.0
    return min(RATE_MAX, max(RATE_MIN, p))


def forgets(name, promise, scratch=None, affection=0.0):
    """Whether `name` forgets this promise: a trivial one, rate_for(scratch, affection) of the
    time (FORGET_RATE without a scratch)."""
    if not is_trivial(promise.get("what")):
        return False
    key = f"{name}|{promise['at']:%Y-%m-%d %H:%M:%S}|{promise.get('what', '')}"
    draw = int.from_bytes(hashlib.sha256(key.encode("utf-8")).digest()[:8], "big") / 2.0 ** 64
    return draw < rate_for(scratch, affection)
