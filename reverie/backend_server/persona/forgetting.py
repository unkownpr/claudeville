"""Forgetting a small promise (W8c). A leaf module: pure, no I/O, no model call.

A promise about something trivial ("sana çay getiririm") is forgotten by a seeded draw, the
same one in every process and after a save/load (sha256 like almanac.py). A forgotten promise
stays silent past its usual reminder and comes back LATE_RECALL after it was made, as a
remembering with room for an excuse. A promise with a time, money, a medicine or an "mutlaka"
is never forgotten; appointments are not touched here at all.
"""

import datetime
import hashlib
import re

from persona.turkce import fold

FORGET_RATE = 0.35  # the share of trivial promises that slip the mind
LATE_RECALL = datetime.timedelta(hours=3)
# What makes a promise matter: a clock time, "saat", money, debt, medicine, a sure word.
# Matched on the folded text, at the start of a word ("parayı", "borcum").
_IMPORTANT = re.compile(r"\d{1,2}[:.]\d{2}|'?\b\d{1,2}'(?:te|de|ta|da)\b|\bsaat|\bborc|\bpara"
                        r"|\btl\b|\bilac|\bdoktor|\brandevu|\bmutlaka|\bkesin|\byarin|\bunutma")


def is_trivial(what):
    return not _IMPORTANT.search(fold(what or ""))


def forgets(name, promise):
    """Whether `name` forgets this promise: a trivial one, FORGET_RATE of the time."""
    if not is_trivial(promise.get("what")):
        return False
    key = f"{name}|{promise['at']:%Y-%m-%d %H:%M:%S}|{promise.get('what', '')}"
    draw = int.from_bytes(hashlib.sha256(key.encode("utf-8")).digest()[:8], "big") / 2.0 ** 64
    return draw < FORGET_RATE
