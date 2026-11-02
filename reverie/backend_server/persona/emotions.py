"""
Emotions, mood, drives and relationships, powered by limbic
(https://github.com/fistu4088/limbic) and run on simulated time.

The persona says how events touched them in the "feelings" list of its step
reply, so no extra LLM call is needed. limbic turns those appraisals into
emotions that fade, a mood that drifts, loneliness and boredom that build up,
and per-person affection, trust and resentment.
"""

import json
import os

from limbic import Limbic, Store

DB_PATH = ":memory:"  # ReverieServer points this at <sim_folder>/limbic.db

TR_MOOD = {
    "anguished": "çok acı içinde", "depressed": "çökkün", "sad": "üzgün",
    "glum": "keyifsiz", "neutral": "sakin", "content": "huzurlu",
    "cheerful": "neşeli", "happy": "mutlu", "elated": "coşkulu",
}
MOOD_EMOJI = {
    "anguished": "😣", "depressed": "😞", "sad": "😢", "glum": "😕", "neutral": "😐",
    "content": "🙂", "cheerful": "😊", "happy": "😄", "elated": "🤩",
}

_store = None
_minds = {}


def _now(persona):
    return persona.scratch.curr_time.timestamp()


def mind(persona):
    global _store
    name = persona.scratch.name
    if name not in _minds:
        if _store is None:
            _store = Store(DB_PATH)
        s = persona.scratch
        _minds[name] = Limbic(
            name,
            store=_store,
            temperament={
                "name": name,
                "description": f"{s.innate}. {s.learned}",
                **(getattr(s, "temperament", None) or {}),
            },
            clock=lambda: _now(persona),
        )
        # limbic.db is written every step, scratch only on save: a resumed run
        # can start behind the stored state, and limbic never advances backwards
        st = _minds[name].state
        st.t = min(st.t, _now(persona))
    return _minds[name]


def describe(persona, interlocutor=None):
    """Current inner state as prompt text, without limbic's assistant-style rules."""
    text = mind(persona).prompt(now=_now(persona), interlocutor=interlocutor)
    keep = [
        line for line in text.splitlines()
        if not line.startswith(("## ", "Hard rules", "<!--", "You may say"))
    ]
    return "\n".join(keep).strip()


def feel(persona, feelings, present=(), visitors=()):
    """Feed the persona's own appraisals into limbic; malformed items are skipped.

    present: townspeople with the persona right now; visitors: out-of-town
    people talking to them. Only a feeling about one of them is contact; a
    feeling about anyone or anything else is just a thought.
    """
    m = mind(persona)
    now = _now(persona)
    here = set(present) | set(visitors)
    for item in feelings or []:
        if not isinstance(item, dict):
            continue
        target = item.get("target")
        target = str(target).strip() if isinstance(target, str) else ""
        absent = target not in here
        rel = m.state.relationships.get(target)
        kept = (rel["last_seen"], rel.get("interactions", 0)) if absent and rel else None
        if absent:
            item = {**item, "interaction": False}
        try:
            m.feel(item, now=now, speaker=None if absent else target)
        except (TypeError, ValueError):
            continue
        _log_feeling(persona, item)
        if kept:
            # limbic stamps last_seen for any target; missing someone must not
            rel["last_seen"], rel["interactions"] = kept
        if target in present:
            # People you have met in town are people you can go and find
            m.note_channel(target, "in person", now)
            if not m.state.relationships[target].get("reachable"):
                m.set_relationship(target, reachable=True)


def _log_feeling(persona, item):
    """One line per accepted feeling in feelings.log next to limbic.db."""
    if not DB_PATH.endswith("limbic.db"):
        return  # in-memory store (tests): no run folder to write into
    path = os.path.join(os.path.dirname(DB_PATH), "feelings.log")
    stamp = persona.scratch.curr_time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(path, "a", encoding="utf-8") as log:
            log.write(f"[{stamp}] {persona.scratch.name}: "
                      f"{json.dumps(item, ensure_ascii=False)}\n")
    except OSError:
        pass


def hear(persona, lines):
    """Lines townspeople said to the persona: real contact for limbic.

    Talking is contact whether or not the persona names a feeling about it:
    it eases loneliness and slowly builds the relationship (limbic appraises
    the line itself; a plain chat is a mild, mundane event).
    """
    m = mind(persona)
    now = _now(persona)
    for speaker, text in lines:
        if not speaker or speaker == persona.scratch.name or not text:
            continue
        m.observe(str(text), speaker=speaker, now=now, channel="in person")
        if not m.state.relationships[speaker].get("reachable"):
            m.set_relationship(speaker, reachable=True)


def new_urges(persona):
    """Let limbic create intents (missing someone...); True if a new one appeared."""
    return bool(mind(persona).evaluate_intents(_now(persona)))


def urge_lines(persona):
    """Open intents as felt urges for the step prompt."""
    lines = []
    for it in mind(persona).intents():
        if it["status"] != "pending":
            continue
        if it["kind"] == "reach_out":
            lines.append(
                f"You miss {it['target']}; you have not seen them for about "
                f"{it.get('absent_h', '?')} hours. You feel like going to find them."
            )
        elif it["kind"] == "check_in":
            lines.append(
                f"Your good talk with {it['target']} about "
                f"{it.get('topic') or 'something'} stopped and you wonder why."
            )
    return lines


def acted_on(persona, target):
    """Close urges toward someone (or a group) once the persona talks to them."""
    m = mind(persona)
    targets = target if isinstance(target, list) else [target]
    for it in m.intents():
        if it["target"] in targets and it["status"] == "pending":
            m.claim(it["id"], _now(persona))


def mood(persona):
    """Short Turkish mood label for the UI, e.g. '😊 neşeli'."""
    label = mind(persona).tick(_now(persona))["label"]
    return f"{MOOD_EMOJI.get(label, '')} {TR_MOOD.get(label, label)}".strip()
