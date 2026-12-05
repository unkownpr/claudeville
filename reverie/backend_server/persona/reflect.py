"""Night reflection (WP24): what a resident's diary answer carries besides the entry.

The one diary call may end with marked lines: `NOT: <what today taught> (emin)` (at most 2) and
`TARTI <n>: doğru | yanlış | bilemiyorum — <why>` for the n-th numbered doubt of the prompt, and
one `YARIN: <what stays with you> (iyi|kötü)` (W8b): split() drops it from the entry, carry() reads it.
split() parses them tolerantly; reweigh() is the belief rule. Leaf module: no model call, no
I/O, no memory access (persona.py turns the result into nodes).
"""

import re

from persona import belief, recall
from persona.turkce import fold

MAX_NOTES = 2
SURE = 1.0          # certainty of a note the resident is sure of
UNSURE = 0.6        # ... and of one marked (emin değil) or not marked
NOTE_POIGNANCY = 8
CONFIRM_WITH = 0.5  # what a "doğru" verdict counts as, through belief.confirm

_DASH = "-‐‑‒–—−"
_SEPARATORS = _DASH + ":."  # what may stand between the parts of a line (stripped from its front)
# One \s* per gap, none next to another: a long run of blanks stays linear
_NOT = re.compile(rf"^\W{{0,3}}not\s*(?:\d+\s*)?[{_DASH}:]\s*(\S.*)$", re.IGNORECASE)
_TARTI = re.compile(rf"^\W{{0,3}}tart[ıi]\s*(?:(\d+)\s*)?[{_DASH}:]\s*(\w+)(.*)$", re.IGNORECASE)
_TOMORROW = re.compile(rf"^\W{{0,3}}yar[ıi]n\s*[{_DASH}:]\s*(\S.*)$", re.IGNORECASE)
_MOOD = re.compile(r"\(\s*(iyi|güzel|olumlu|kötü|olumsuz|kotu)\s*\)[.!]?$", re.IGNORECASE)
CARRY_CHARS = 140
_SURE = re.compile(r"\([\s.]*emin(\s+de[gğ]il)?[\s.]*\)[.!]?$", re.IGNORECASE)
_VERDICTS = {"dogru": "dogru", "yanlis": "yanlis", "bilemiyorum": "bilemiyorum"}


def _note(body):
    """(text, sure) of a NOT line's body: the (emin) / (emin değil) mark is cut off; a note
    without a mark counts as unsure."""
    body = body.rstrip()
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
                reason = t.group(3).lstrip(" \t" + _SEPARATORS).strip().rstrip(".").strip()
                verdicts[int(t.group(1))] = (verdict, reason)
            continue
        if _TOMORROW.match(row):  # a feeling for tomorrow: carry() reads it, the diary never shows it
            marked = True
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


def carry(raw):
    """(text, valence) of the answer's `YARIN: <one sentence> (iyi)` / `(kötü)` line: the feeling
    the night hands on to the morning (valence +1 / -1), or None when there is no such line or no
    mark (a feeling without a sign is not guessed from its words)."""
    if not isinstance(raw, str):
        return None
    for line in raw.splitlines():
        found = _TOMORROW.match(line.strip())
        mood = _MOOD.search(found.group(1).rstrip()) if found else None
        if mood:
            text = " ".join(_MOOD.sub("", found.group(1).rstrip()).split()).rstrip(".").strip()
            if text:
                good = fold(mood.group(1)) in ("iyi", "guzel", "olumlu")
                return text[:CARRY_CHARS], 1 if good else -1
    return None


def reweigh(certainty, verdict):
    """The belief after a verdict: doğru raises it (never past 1), yanlış halves it,
    bilemiyorum leaves it."""
    c = min(max(float(certainty), 0.0), 1.0)
    if verdict == "dogru":
        return belief.confirm(c, CONFIRM_WITH)
    if verdict == "yanlis":
        return c / 2
    return c


def rests_on_hearsay(text, me, doubted):
    """True when a note may carry a claim the night put in doubt: it is the same thing as a
    doubted node, it names that node's subject, or a doubt about the resident themselves is on
    the list (then no note is first hand beyond doubt: 'Sen yapay zekasın' becomes 'NOT: ben bir
    programım'). Such a note is no surer than UNSURE; the shape of the words is not compared."""
    doubted = [n for n in doubted or [] if getattr(n, "subject", None)]
    if any(fold(str(n.subject)) == fold(str(me)) for n in doubted):
        return True
    key = recall.content_key(type("Probe", (), {"description": text, "filling": []})())
    return any(recall.content_key(n) == key for n in doubted) \
        or bool(belief.mentions(text, [str(n.subject) for n in doubted]))
