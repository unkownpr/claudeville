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

from persona.turkce import fold, is_idle

HALF_LIFE_DAYS = 7.0
BASE_RELEVANCE = 0.2
MAX_MATCHES = 3
MIN_TOKEN = 3
# A thought that nearly repeats the resident's own thought of the last NEAR_WINDOW refreshes
# that node (near_copy: same words by NEAR_JACCARD); a repeat never lifts the importance past
# REPEAT_POIGNANCY_CAP, so a thought said twenty times does not crowd out the memory list.
NEAR_WINDOW = datetime.timedelta(hours=2)
NEAR_JACCARD = 0.6
NEAR_SCAN = 40  # newest own thoughts looked at
REPEAT_POIGNANCY_CAP = 3
_NEGATIONS = {"degil", "yok", "hayir", "asla", "hic", "olmadi", "olmaz",
              "not", "no", "never", "nothing", "isn", "aren", "wasn", "don", "doesn", "didn", "won", "cannot",
              "t", "couldn", "wouldn", "shouldn", "haven", "hasn", "weren", "ca"}  # "t": the tail of can't, won't
LONG_CUE_WORDS = 3  # a cue longer than this (a goal sentence) must share two longer words
_WORD = re.compile(r"[^\W_]+")


def all_nodes(persona):
    mem = getattr(persona, "a_mem", None)
    out = []
    for attr in ("seq_event", "seq_thought", "seq_chat"):
        seq = getattr(mem, attr, None)
        out += list(seq) if isinstance(seq, list) else []
    return out


def _words(folded):
    """The words of a text that is already folded."""
    return set(_WORD.findall(folded))


def _blob(node):
    keys = getattr(node, "keywords", None)
    keys = sorted(str(k) for k in keys) if isinstance(keys, (set, list, tuple)) else ()
    return " ".join(str(x) for x in (getattr(node, "subject", ""), getattr(node, "object", ""),
                                     getattr(node, "description", "")) + tuple(keys) if x)


def _first_line(node):
    filling = getattr(node, "filling", None)
    first = filling[0] if isinstance(filling, list) and filling else None
    return str(first[1]) if isinstance(first, (list, tuple)) and len(first) >= 2 else ""


def _content_key(node):
    text = " ".join(fold(getattr(node, "description", "") or "").split())
    return text + "|" + " ".join(fold(_first_line(node)).split())


def _stamp(node):
    keys = getattr(node, "keywords", None)
    return (getattr(node, "description", None), getattr(node, "subject", None),
            getattr(node, "object", None), _first_line(node),
            len(keys) if isinstance(keys, (set, list, tuple)) else 0)


def _prep(node):
    """What a node is compared by, folded and split once and kept on the node as a plain
    attribute (never saved): {"blob", "words", and lazily "key", "subject"}. The stamp is the raw
    text it was made from, so a node whose text changed is prepared again."""
    stamp = _stamp(node)
    kept = getattr(node, "_recall_prep", None)
    if kept is not None and kept["stamp"] == stamp:
        return kept
    blob = fold(_blob(node) + " " + _first_line(node))
    kept = {"stamp": stamp, "blob": blob, "words": _words(blob)}
    try:
        node._recall_prep = kept
    except AttributeError:  # a node type that takes no new attribute: prepared on every call
        pass
    return kept


def content_key(node):
    """What makes two nodes 'the same memory': the folded description, plus the first spoken
    line for a talk (two talks with one person read alike in the description)."""
    kept = _prep(node)
    if "key" not in kept:
        kept["key"] = _content_key(node)
    return kept["key"]


def subject_key(node):
    """The node's subject, folded (kept on the node like content_key)."""
    kept = _prep(node)
    if "subject" not in kept:
        kept["subject"] = fold(getattr(node, "subject", "") or "")
    return kept["subject"]


def _cues(cues):
    """[(folded cue, its words)] of the cues that can match anything; folded once per call."""
    out = []
    for cue in cues:
        if not cue:
            continue
        c = " ".join(fold(str(cue)).split())
        if len(c) >= MIN_TOKEN:
            out.append((c, _words(c)))
    return out


def _cue_hit(c, toks, folded_blob, words):
    if len(toks) <= LONG_CUE_WORDS:
        return c in folded_blob or any(len(t) >= MIN_TOKEN and t in words for t in toks)
    return len([t for t in toks if len(t) >= 5 and t in words]) >= 2


def _count(node, prepared):
    kept = _prep(node)
    blob, words = kept["blob"], kept["words"]
    return sum(1 for c, toks in prepared if _cue_hit(c, toks, blob, words))


def matches(node, cues):
    """How many of the cues this node is about (0 when it has no text)."""
    return _count(node, _cues(cues))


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


def _score(now, node, found, has_cues):
    rel = BASE_RELEVANCE + min(found, MAX_MATCHES) if has_cues else 1.0
    return _closeness(getattr(node, "created", None), now) * _poignancy(node) * rel


def score(persona, node, cues):
    now = getattr(getattr(persona, "scratch", None), "curr_time", None)
    return _score(now, node, matches(node, cues) if cues else 0, bool(cues))


def pick(persona, cues, k, relevant_only=False, skip=(), skip_date=None):
    """The (at most) k best memories for the cues, best first; the same content never twice.

    relevant_only keeps only nodes that match a cue; skip is a collection of nodes to leave out;
    skip_date leaves out every node created on that date (today's, already in the session).
    One pass over the memory, every node matched once. Idle events and nodes without text are
    never recalled."""
    cues = [c for c in cues or [] if isinstance(c, str) and c.strip()]
    prepared = _cues(cues)
    skipped = {id(n) for n in skip}
    now = getattr(getattr(persona, "scratch", None), "curr_time", None)
    ranked = []
    for n in all_nodes(persona):
        text = getattr(n, "description", None)
        created = getattr(n, "created", None)
        if id(n) in skipped or not text or is_idle(text):
            continue
        if skip_date is not None and isinstance(created, datetime.datetime) \
                and created.date() == skip_date:
            continue
        found = _count(n, prepared) if prepared else 0
        if relevant_only and not found:
            continue
        ranked.append((_score(now, n, found, bool(cues)),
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


def near_copy(a, b):
    """Whether two thoughts say the same: their words overlap by NEAR_JACCARD and they agree
    on being negated ("Baba odada" and "Baba odada değil" are opposites, not copies)."""
    wa, wb = _words(" ".join(fold(a or "").split())), _words(" ".join(fold(b or "").split()))
    if not wa or not wb or wa & _NEGATIONS != wb & _NEGATIONS:
        return False
    return len(wa & wb) / len(wa | wb) >= NEAR_JACCARD


def refresh_near_copy(persona, text, poignancy):
    """Refresh the resident's own recent thought that `text` repeats and say so: the node is
    as new as now and lives as long as before, its importance rises no further than the cap.
    False when there is none (the caller opens a node)."""
    now = getattr(getattr(persona, "scratch", None), "curr_time", None)
    seq = getattr(getattr(persona, "a_mem", None), "seq_thought", None)
    if not isinstance(now, datetime.datetime) or not isinstance(seq, list):
        return False
    for node in seq[:NEAR_SCAN]:
        created = getattr(node, "created", None)
        if (getattr(node, "source", None) is not None or getattr(node, "predicate", "") != "thought"
                or not isinstance(created, datetime.datetime) or not datetime.timedelta(0) <= now - created <= NEAR_WINDOW
                or not near_copy(text, getattr(node, "description", ""))):
            continue
        expiration = getattr(node, "expiration", None)
        if isinstance(expiration, datetime.datetime):
            node.expiration = now + (expiration - created)
        node.created = node.last_accessed = now
        try:
            node.poignancy = max(node.poignancy, min(poignancy, REPEAT_POIGNANCY_CAP))
        except TypeError:
            pass
        return True
    return False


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
