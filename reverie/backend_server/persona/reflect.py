"""Night reflection (WP24): what a resident's diary answer carries besides the entry.

The one diary call may end with marked lines: `NOT: <what today taught> (emin)` (at most 2) and
`TARTI <n>: doğru | yanlış | bilemiyorum — <why>` for the n-th numbered doubt of the prompt.
split() parses them tolerantly; reweigh() is the belief rule. Leaf module: no model call, no
I/O, no memory access (persona.py turns the result into nodes).
"""

import re

from persona import belief
from persona.turkce import fold

MAX_NOTES = 2
SURE = 1.0          # certainty of a note the resident is sure of
UNSURE = 0.6        # ... and of one marked (emin değil) or not marked
NOTE_POIGNANCY = 8
CONFIRM_WITH = 0.5  # what a "doğru" verdict counts as, through belief.confirm

_DASH = "-‐‑‒–—−"
_NOT = re.compile(rf"^\W{{0,3}}not(?:\s*\d+)?\s*[{_DASH}:]\s*(\S.*)$", re.IGNORECASE)
_TARTI = re.compile(rf"^\W{{0,3}}tart[ıi](?:\s*(\d+))?\s*[{_DASH}:]\s*(\w+)[.!]?\s*(?:[{_DASH}:]\s*(.*))?$",
                    re.IGNORECASE)
_SURE = re.compile(r"\(\s*emin(\s+de[gğ]il)?\s*\.?\s*\)\s*[.!]?\s*$", re.IGNORECASE)
_VERDICTS = {"dogru": "dogru", "yanlis": "yanlis", "bilemiyorum": "bilemiyorum"}


def _note(body):
    """(text, sure) of a NOT line's body: the (emin) / (emin değil) mark is cut off; a note
    without a mark counts as unsure."""
    mark = _SURE.search(body)
    sure = bool(mark) and not mark.group(1)
    text = _SURE.sub("", body).strip().rstrip(".").strip()
    return text, sure


def split(raw):
    """(diary_text, notes, verdicts) of a model answer.

    notes: [(text, sure)], at most MAX_NOTES. verdicts: {n: (verdict, reason)} with verdict
    'dogru' | 'yanlis' | 'bilemiyorum'; a TARTI line without a number is recognised but ignored.
    A line that is neither stays in the diary text; an answer with no marked line comes back
    as it is, with no notes and no verdicts."""
    if not isinstance(raw, str):
        return raw, [], {}
    kept, notes, verdicts, marked = [], [], {}, False
    for line in raw.splitlines():
        row = line.strip()
        t = _TARTI.match(row)
        verdict = _VERDICTS.get(fold(t.group(2))) if t else None
        if t and verdict:
            marked = True
            if t.group(1) and int(t.group(1)) not in verdicts:
                reason = (t.group(3) or "").strip().rstrip(".").strip()
                verdicts[int(t.group(1))] = (verdict, reason)
            continue
        n = _NOT.match(row)
        if n:
            marked = True
            text, sure = _note(n.group(1))
            if text and len(notes) < MAX_NOTES:
                notes.append((text, sure))
            continue
        kept.append(line)
    if not marked:
        return raw, [], {}
    return "\n".join(kept).strip(), notes, verdicts


def reweigh(certainty, verdict):
    """The belief after a verdict: doğru raises it (never past 1), yanlış halves it,
    bilemiyorum leaves it."""
    c = min(max(float(certainty), 0.0), 1.0)
    if verdict == "dogru":
        return belief.confirm(c, CONFIRM_WITH)
    if verdict == "yanlis":
        return c / 2
    return c
