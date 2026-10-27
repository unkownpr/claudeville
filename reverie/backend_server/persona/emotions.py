"""
Emotions, mood, drives and relationships, powered by limbic
(https://github.com/fistu4088/limbic) and run on simulated time.

The persona says how events touched them in the "feelings" list of its step
reply, so no extra LLM call is needed. limbic turns those appraisals into
emotions that fade, a mood that drifts, loneliness and boredom that build up,
and per-person affection, trust and resentment.
"""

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
            temperament={"name": name, "description": f"{s.innate}. {s.learned}"},
            clock=lambda: _now(persona),
        )
    return _minds[name]


def describe(persona, interlocutor=None):
    """Current inner state as prompt text, without limbic's assistant-style rules."""
    text = mind(persona).prompt(now=_now(persona), interlocutor=interlocutor)
    keep = [
        line for line in text.splitlines()
        if not line.startswith(("## ", "Hard rules", "<!--", "You may say"))
    ]
    return "\n".join(keep).strip()


def feel(persona, feelings):
    """Feed the persona's own appraisals into limbic; malformed items are skipped."""
    m = mind(persona)
    for item in feelings or []:
        if not isinstance(item, dict):
            continue
        try:
            m.feel(item, now=_now(persona), speaker=item.get("target"))
        except (TypeError, ValueError):
            continue


def mood(persona):
    """Short Turkish mood label for the UI, e.g. '😊 neşeli'."""
    label = mind(persona).tick(_now(persona))["label"]
    return f"{MOOD_EMOJI.get(label, '')} {TR_MOOD.get(label, label)}".strip()
