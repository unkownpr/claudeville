"""Recall: which old memories come to mind (WP22). Leaf module, pure, no I/O, no model call.

score = closeness in time x poignancy x relevance to the cues. Closeness halves every
HALF_LIFE_DAYS days, so yesterday counts almost like today and a week ago still counts for
about half. Relevance is 0.2 + the number of cues the node matches (capped), so with cues the
matching memories lead and important unrelated ones can still fill the list; without cues
it is flat and the order is poignancy x closeness.

ponytail: a linear scan over events + thoughts + chats. When a resident's node count passes
the tens of thousands, move the keyword match to a SQLite FTS5 table instead of scanning.
"""

import datetime
import re

from persona.turkce import fold

HALF_LIFE_DAYS = 7.0
BASE_RELEVANCE = 0.2
MAX_MATCHES = 3
MIN_TOKEN = 3
LONG_CUE_WORDS = 3  # a cue longer than this (a goal sentence) must share two longer words
_WORD = re.compile(r"[^\W_]+")


def all_nodes(persona):
    mem = getattr(persona, "a_mem", None)
    out = []
    for attr in ("seq_event", "seq_thought", "seq_chat"):
        seq = getattr(mem, attr, None)
        out += list(seq) if isinstance(seq, list) else []
    return out


def _words(text):
    return set(_WORD.findall(fold(text)))


def _blob(node):
    keys = getattr(node, "keywords", None)
    keys = keys if isinstance(keys, (set, list, tuple)) else ()
    return " ".join(str(x) for x in (getattr(node, "subject", ""), getattr(node, "object", ""),
                                     getattr(node, "description", "")) + tuple(keys) if x)


def _first_line(node):
    filling = getattr(node, "filling", None)
    first = filling[0] if isinstance(filling, list) and filling else None
    return str(first[1]) if isinstance(first, (list, tuple)) and len(first) >= 2 else ""


def content_key(node):
    """What makes two nodes 'the same memory': the folded description, plus the first spoken
    line for a talk (two talks with one person read alike in the description)."""
    text = " ".join(fold(getattr(node, "description", "") or "").split())
    return text + "|" + " ".join(fold(_first_line(node)).split())


def _cue_hit(cue, folded_blob, words):
    c = " ".join(fold(cue).split())
    if len(c) < MIN_TOKEN:
        return False
    toks = _words(c)
    if len(toks) <= LONG_CUE_WORDS:
        return c in folded_blob or any(len(t) >= MIN_TOKEN and t in words for t in toks)
    return len([t for t in toks if len(t) >= 5 and t in words]) >= 2


def matches(node, cues):
    """How many of the cues this node is about (0 when it has no text)."""
    blob = fold(_blob(node) + " " + _first_line(node))
    words = _words(blob)
    return sum(1 for c in cues if c and _cue_hit(str(c), blob, words))


def _closeness(created, now):
    if not isinstance(created, datetime.datetime) or not isinstance(now, datetime.datetime):
        return 1.0
    days = max((now - created).total_seconds() / 86400, 0.0)
    return 0.5 ** (days / HALF_LIFE_DAYS)


def _poignancy(node):
    try:
        return min(max(float(getattr(node, "poignancy", 5) or 5), 1.0), 10.0) / 10
    except (TypeError, ValueError):
        return 0.5


def score(persona, node, cues):
    now = getattr(getattr(persona, "scratch", None), "curr_time", None)
    rel = BASE_RELEVANCE + min(matches(node, cues), MAX_MATCHES) if cues else 1.0
    return _closeness(getattr(node, "created", None), now) * _poignancy(node) * rel


def pick(persona, cues, k, relevant_only=False, skip=()):
    """The (at most) k best memories for the cues, best first; the same content never twice.

    relevant_only keeps only nodes that match a cue; skip is a collection of nodes to leave out.
    Idle events and nodes without text are never recalled."""
    cues = [c for c in cues or [] if isinstance(c, str) and c.strip()]
    skipped = {id(n) for n in skip}
    ranked = []
    for n in all_nodes(persona):
        text = getattr(n, "description", None)
        if id(n) in skipped or not text or "is idle" in text:
            continue
        if relevant_only and not matches(n, cues):
            continue
        created = getattr(n, "created", None)
        ranked.append((score(persona, n, cues),
                       created if isinstance(created, datetime.datetime) else datetime.datetime.min,
                       n))
    ranked.sort(key=lambda r: (r[0], r[1]), reverse=True)
    seen, out = set(), []
    for _, _, n in ranked:
        key = content_key(n)
        if key in seen:
            continue
        seen.add(key)
        out.append(n)
        if len(out) >= max(k, 0):
            break
    return out


def when_phrase(created, now):
    """'bugün', 'dün', '3 gün önce', 'geçen hafta', '3 hafta önce', 'geçen ay', '2 ay önce'."""
    if not isinstance(created, datetime.datetime) or not isinstance(now, datetime.datetime):
        return ""
    days = (now.date() - created.date()).days
    if days <= 0:
        return "bugün"
    if days == 1:
        return "dün"
    if days < 7:
        return f"{days} gün önce"
    if days < 14:
        return "geçen hafta"
    if days < 30:
        return f"{days // 7} hafta önce"
    if days < 60:
        return "geçen ay"
    return f"{days // 30} ay önce"
