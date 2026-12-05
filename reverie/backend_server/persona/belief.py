"""Belief (WP23): what a resident saw themselves, who told them the rest, and how much they
believe it. Leaf module: depends only on recall and turkce, no model call, no I/O.

A heard thing is a thought node whose `source` is the teller and whose `certainty` (0..1) is the
resident's belief: trust in the teller, lowered when the teller only passed it on, raised when a
second independent source says the same. Whether a heard thing is true is the model's business
(it sees the label and the note); nothing here compares meanings.
"""

import datetime
import re

from persona import recall
from persona.turkce import fold, low

VISITOR = "Ziyaretçi"
RELAY_FACTOR = 0.8
TRUST_SLOPE = 0.85  # limbic trust -1..1 -> 0..1: trust 0.3 reads as "inanıyorsun", -0.1 as unsure
BELIEVE_AT = 0.75
MAYBE_AT = 0.45
HEARD_MAX_CHARS = 160
HEARD_KEEP_DAYS = 30
HEARD_POIGNANCY = 4
MAX_HEARD_PER_TALK = 2
REPEAT_STEP = 0.05  # the visitor says the same thing again: belief rises a little ...
REPEAT_CAP = 0.9    # ... but never past this on the visitor's word alone

# What may follow a first name: Turkish case/possessive endings, folded (ı->i, ü->u).
_SUFFIXES = {"", "in", "un", "nin", "nun", "e", "a", "ye", "ya", "i", "u", "yi", "yu", "de", "da",
             "te", "ta", "den", "dan", "ten", "tan", "le", "la", "yle", "yla", "ler", "lar"}
# Loanword names whose final "l" is palatal, so they take front-vowel endings (Kemal'den)
_FRONT_NAMES = {"kemal", "cemal", "nihal", "kamal", "helal"}
_WORD = re.compile(r"[^\W_]+")


def _clamp01(x):
    return min(max(float(x), 0.0), 1.0)


def certainty_from_trust(trust):
    """Belief in a teller from limbic trust (-1..1); 0.5 when there is no relationship."""
    try:
        return _clamp01(0.5 + TRUST_SLOPE * float(trust))
    except (TypeError, ValueError):
        return 0.5


def relay(certainty_of_teller, trust_in_teller):
    """Belief in news the teller only passed on: the smaller of the two, times 0.8."""
    return _clamp01(min(float(certainty_of_teller), float(trust_in_teller)) * RELAY_FACTOR)


def confirm(old, new):
    """A second, independent source for the same thing: belief rises, never past 1."""
    return _clamp01(1 - (1 - float(old)) * (1 - float(new)))


def _ablative(name):
    """'Kemal' -> "Kemal'den", 'Hasan' -> "Hasan'dan", 'Halit' -> "Halit'ten"."""
    first = (name or "").split()[0] if (name or "").split() else ""
    if not first:
        return ""
    word = low(first)
    vowel = next((c for c in reversed(word) if c in "aeıioöuü"), "e")
    hard = word[-1] in "çfhkpsşt"
    back = vowel in "aıou" and word not in _FRONT_NAMES
    return f"{first}'{'t' if hard else 'd'}{'a' if back else 'e'}n"


def label(source, certainty):
    """'Kemal'den duydun, pek emin değilsin'; '' for what the resident saw themselves."""
    if not source:
        return ""
    try:
        c = float(certainty)
    except (TypeError, ValueError):
        c = 0.5
    how = "inanıyorsun" if c >= BELIEVE_AT else "doğru olabilir" if c >= MAYBE_AT \
        else "pek emin değilsin"
    return f"{_ablative(str(source))} duydun, {how}"


def relation_phrase(affection, trust, resentment):
    """The bond in words, no numbers ('yakınsın, sözüne güvenirsin'); '' when it is neutral.

    Thresholds follow limbic's real range: affection 0..1 (a few warm talks give ~0.2), trust
    -1..1 (a few give ~0.15), resentment 0..1 (one insult ~0.3)."""
    try:
        aff, tr, res = float(affection or 0), float(trust or 0), float(resentment or 0)
    except (TypeError, ValueError):
        return ""
    parts = []
    if aff >= 0.5:
        parts.append("çok yakınsın")
    elif aff >= 0.2:
        parts.append("yakınsın")
    elif aff < 0.1 and (tr <= -0.1 or res >= 0.2):
        parts.append("aranız soğuk")
    if tr >= 0.3:
        parts.append("sözüne güvenirsin")
    elif tr <= -0.1:
        parts.append("sözüne pek güvenmezsin")
    if res >= 0.2:
        parts.append("ona kırgınsın")
    return ", ".join(parts)


def mentions(text, names):
    """The names (full registry names) the text talks about, in order of appearance: the first
    name, alone or with a case ending ("Cemal", "Cemal'in", "cemale"), compared with turkce.fold."""
    words = _WORD.findall(fold(text or ""))
    found = {}
    for name in names:
        first = fold(str(name).split()[0]) if str(name).split() else ""
        if not first:
            continue
        for i, w in enumerate(words):
            if w.startswith(first) and w[len(first):] in _SUFFIXES:
                found.setdefault(name, i)
                break
    return sorted(found, key=found.get)


def _cut(text):
    text = " ".join(str(text).split())
    return text if len(text) <= HEARD_MAX_CHARS else text[:HEARD_MAX_CHARS - 3].rstrip() + "..."


MIN_CLAIM_WORDS = 3  # "Sen yapay zekasın" is a claim; "Merhaba Recep" is not
_SEP = "\x1f"  # between the text and the names of those who confirmed it, in embedding_key


def _is_claim(text):
    """A question or a very short line tells the listener nothing to believe."""
    return not text.rstrip().endswith("?") and len(text.split()) >= MIN_CLAIM_WORDS


def confirmers(node):
    """Who confirmed this heard node besides its source. They live in the node's embedding_key
    (text, then the names after a separator): the one saved, loaded and otherwise unused string
    of a node. keywords feed the matching, `filling` of a thought must hold node ids, and a new
    ConceptNode field would break the WP22 contract of two fields."""
    key = getattr(node, "embedding_key", None)
    return key.split(_SEP)[1:] if isinstance(key, str) else []


def _add_confirmer(node, name):
    key = getattr(node, "embedding_key", None)
    key = key if isinstance(key, str) else str(getattr(node, "description", ""))
    node.embedding_key = key + _SEP + name


def _teller_nodes(persona, about, key):
    """What `persona` heard about `about` and that is the same thing as `key` (recall.content_key)."""
    return [n for n in recall.all_nodes(persona)
            if getattr(n, "source", None) and recall.subject_key(n) == fold(about)
            and recall.content_key(n) == key]


def hear(persona, teller, text, about, trust, personas):
    """Take in one line a teller said about someone who was not there. A new sourced thought,
    or None: the same thing from the same teller, from oneself, or told back is nothing new;
    from another source it only raises the belief in the node already there (confirm), once for
    each source. A question or a short line is no claim at all.

    trust: belief in the teller (certainty_from_trust). personas: name -> persona, to see
    whether the teller had this very thing second hand (then relay): what the teller heard about
    the same person but another thing is the teller's own news."""
    if not _is_claim(str(text)):  # asked before the cut: a long question ends in "?" too
        return None
    text = _cut(text)
    me = getattr(getattr(persona, "scratch", None), "name", None) or getattr(persona, "name", "")
    probe = type("Probe", (), {"description": text, "filling": []})()
    key = recall.content_key(probe)
    told = _teller_nodes(personas.get(teller), about, key) if personas.get(teller) else []
    if told and told[0].source == me:
        return None  # my own tale coming back
    new = relay(told[0].certainty, trust) if told else trust
    same = [n for n in recall.all_nodes(persona)
            if recall.subject_key(n) == fold(about) and recall.content_key(n) == key]
    if same:
        again = [n for n in same if n.source == teller] if teller == VISITOR else []
        if again:  # the visitor insisting: no new node, a small step (never lowers belief)
            c = float(again[0].certainty)
            again[0].certainty = max(c, min(c + REPEAT_STEP, REPEAT_CAP))
            return None
        node = same[0]
        counted = teller not in {n.source for n in same} and teller not in confirmers(node)
        if all(n.source for n in same) and counted:
            _add_confirmer(node, teller)
            old = float(node.certainty)
            node.certainty = confirm(old, new)
            if teller == VISITOR:  # the visitor alone never carries a belief past the cap
                node.certainty = max(old, min(node.certainty, REPEAT_CAP))
        return None  # known first hand, or already told by this source
    now = persona.scratch.curr_time
    first = str(about).split()[0] if str(about).split() else str(about)
    return persona.a_mem.add_thought(
        created=now, expiration=now + datetime.timedelta(days=HEARD_KEEP_DAYS),
        s=about, p="hakkında duyuldu", o="söylenti", description=text,
        keywords={str(about).lower(), first.lower()}, poignancy=HEARD_POIGNANCY,
        embedding_key=text, filling=[], source=teller, certainty=new)


def gossip(persona, lines, participants, personas, trust_of, cap=MAX_HEARD_PER_TALK):
    """The new sourced nodes (at most `cap`) from what the others said in a talk about a
    resident, or the visitor, who was not in it.

    lines: [speaker, line, ...]; participants: everyone in the talk (and the persona);
    personas: name -> persona (the roster); trust_of(name): belief in that teller."""
    me = getattr(getattr(persona, "scratch", None), "name", None) or getattr(persona, "name", "")
    absent = [n for n in list(personas) + [VISITOR] if n not in participants and n != me]
    made, seen = [], set()
    for entry in lines or []:
        if not entry or len(entry) < 2 or entry[0] == me or not isinstance(entry[1], str):
            continue
        for about in mentions(entry[1], absent):
            if len(made) >= cap:
                return made
            if (about, fold(_cut(entry[1]))) in seen:
                continue
            seen.add((about, fold(_cut(entry[1]))))
            node = hear(persona, str(entry[0]), entry[1], about, trust_of(str(entry[0])), personas)
            if node is not None:
                made.append(node)
    return made


def visitor_word(persona, text, personas, trust):
    """Everything the visitor says to a resident is something the resident was told: the new
    sourced nodes (at most MAX_HEARD_PER_TALK). A line naming other residents is hearsay about
    them (gossip); a line naming nobody is about the listener, who hears what the visitor says
    of them. trust(): belief in the visitor (certainty_from_trust), asked lazily;
    a persona without a memory hears nothing."""
    if getattr(persona, "a_mem", None) is None:
        return []
    me = getattr(getattr(persona, "scratch", None), "name", None) or getattr(persona, "name", "")
    made = gossip(persona, [[VISITOR, text]], {me, VISITOR}, personas, lambda _: trust())
    if made or mentions(text, [n for n in personas if n != me]):
        return made  # about others (a repeat of it raised the belief inside hear)
    if not _is_claim(text):
        return []  # a question or a greeting tells the listener nothing to believe
    node = hear(persona, VISITOR, text, me, trust(), personas)
    return [node] if node is not None else []
