"""
Emotions, mood, drives and relationships, powered by limbic
(https://github.com/fistu4088/limbic) and run on simulated time.

The persona says how events touched them in the "feelings" list of its step
reply, so no extra LLM call is needed. limbic turns those appraisals into
emotions that fade, a mood that drifts, loneliness and boredom that build up,
and per-person affection, trust and resentment.
"""

import datetime
import json
import os
import re

from limbic import Limbic, Store

from persona import needs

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
        if not isinstance(item, dict) or _felt_lately(persona, item):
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


REPEAT_WINDOW = datetime.timedelta(minutes=60)


def _felt_lately(persona, item):
    """The same feeling (same words) within the hour is not a new event.

    After a compaction Klaus filed "Maria kahvemi getirdi..." again eleven
    minutes later, and limbic counted the kindness twice.
    """
    summary = " ".join(str(item.get("summary") or "").lower().split())
    when = persona.scratch.curr_time
    if not summary or not when:
        return False
    key = (str(item.get("target") or ""), summary)
    recent = {k: t for k, t in getattr(persona, "_felt_recent", {}).items()
              if when - t < REPEAT_WINDOW}
    persona._felt_recent = recent
    if key in recent:
        return True
    recent[key] = when
    return False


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


# Drives limbic only voices once they are strong (social > 0.6 is a day and a
# half alone); half a day without anyone is already felt as wanting company.
# 0.2 was reached after a night's sleep, so everyone was "lonely" by mid-morning.
LONELY_AT = 0.3
DRIFT_AFTER_MIN = 120  # one activity this long and the mind starts to wander
GOALS_REVIEW_HOURS = (10, 15)  # mid-morning and afternoon the day's goals come back
# A drive urge is felt when it arises, then fades from the prompt: repeated in
# every step it became the persona's whole day.
URGE_SHOWN_MIN = 15
FAREWELL_RE = re.compile(
    r"görüşürüz|görüşmek üzere|hoşça kal|hoşçakal|güle güle|sonra konuşuruz|kendine iyi bak"
    r"|iyi (günler|akşamlar|geceler|çalışmalar)|\bbye\b|see you", re.I)
# A focus that is about other people: telling, inviting or asking them.
SPREAD_RE = re.compile(
    r"\b(tell(s|ing)?|ask(s|ing)?) (everyone|everybody|people|others)\b|\binvit"
    r"|\bwith others\b|herkese|davet", re.I)


def _spreading_goal(currently):
    """The sentence of `currently` about telling or asking people, or ''."""
    for sentence in re.split(r"(?<=[.!?])\s+", currently or ""):
        if SPREAD_RE.search(sentence):
            return sentence.strip()
    return ""


def _drive_urges(persona, present=()):
    """(key, line) for what the body and day are asking for right now.

    present: people with the persona now.
    """
    s = persona.scratch
    doing = getattr(s, "act_description", None) or ""
    started = getattr(s, "act_start_time", None)
    if not s.curr_time or needs.is_asleep(s, doing):
        return []  # asleep: nothing is felt
    out = []
    goal = _spreading_goal(getattr(s, "currently", None))
    if goal and present:
        # Isabella was "telling everyone to join the party" and invited nobody
        # all day, with Klaus at a table for half an hour. Once a day per person.
        known = mind(persona).state.relationships
        for name in sorted(n for n in present if n in known):
            out.append((f"tell@{s.curr_time.date()}@{name}",
                        f"{name} is here. You have not brought this up with them yet: "
                        f"{goal}"))
    if mind(persona).state.drives.get("social", 0.0) >= LONELY_AT:
        out.append(("lonely", "You have hardly talked to anyone for hours; you would "
                              "like some company."))
    if started and doing:
        minutes = (s.curr_time - started).total_seconds() / 60
        if minutes >= DRIFT_AFTER_MIN:
            out.append((f"drift@{started}",
                        f"You have been at this ({doing}) for over "
                        f"{int(minutes // 60)} hours; your attention keeps drifting."))
    goals = getattr(s, "daily_req", None) or []
    slot = max((h for h in GOALS_REVIEW_HOURS if s.curr_time.hour >= h), default=None)
    if goals and slot is not None:
        when = "It is mid-morning" if slot < 12 else "It is afternoon"
        out.append((f"goals@{s.curr_time.date()}@{slot}",
                    f"{when}. Your goals for today were: " + "; ".join(goals[:6])
                    + ". Which of them have you not got to yet?"))
    return out


def _close(m, kind, targets, now):
    for it in m.intents("pending"):
        if it["kind"] == kind and it["target"] in targets:
            m.dismiss(it["id"], now)


def new_urges(persona, present=()):
    """True if limbic created an intent (missing someone...) or a drive just
    crossed into an urge. Each drive urge wakes the persona once.

    present: people with the persona now; wondering why a talk with them
    stopped makes no sense once you meet again.
    """
    m = mind(persona)
    now = _now(persona)
    _keep_closed_talks_closed(persona, m)
    created = m.evaluate_intents(now)
    if present:
        _close(m, "check_in", set(present), now)
    keys = {key for key, _ in _drive_urges(persona, present)}
    seen = getattr(persona, "_urges_seen", set())
    fired = getattr(persona, "_urges_fired", {})
    for key in keys - seen:
        fired[key] = persona.scratch.curr_time
    persona._urges_fired = fired
    persona._urges_seen = keys | {k for k in seen if "@" in k}  # "lonely" may come back
    return any(it["status"] == "pending" for it in created) or bool(keys - seen)


def conversation_closed(persona, partner, lines, walked_off=False):
    """A talk ended with a goodbye, or the persona walked off: nothing to wonder about.

    limbic opens a check_in ("stopped and you wonder why") for any engaging
    talk that went quiet; after "Görüşürüz" Maria wondered three times.
    """
    names = set(partner if isinstance(partner, list) else [partner])
    names |= {str(line[0]) for line in lines or [] if line}
    names.discard(persona.scratch.name)
    said_bye = any(len(line) > 1 and FAREWELL_RE.search(str(line[1]))
                   for line in (lines or [])[-2:])
    if not (walked_off or said_bye):
        return
    m = mind(persona)
    closed = getattr(persona, "_talks_closed", set())
    persona._talks_closed = closed | names
    _keep_closed_talks_closed(persona, m)
    _close(m, "check_in", names, _now(persona))
    m.save()


def _keep_closed_talks_closed(persona, m):
    """No check_in for a talk that ended with a goodbye, until a new talk starts.

    Marking the thread once was not enough: any later line or feeling about
    the partner (Isabella's warmth for Maria right after "Yarın da gel")
    re-opens limbic's thread, and 20 minutes later she wondered whether
    something had happened to Maria.
    """
    closed = getattr(persona, "_talks_closed", None)
    if not closed:
        return
    s = persona.scratch
    if s.chatting_with:
        closed -= set(s.get_conversation_participants())  # talking again
    th = m.state.thread
    if th and th.get("partner") in closed:
        th["checked_in"] = True


def unanswered(persona, target, line):
    """The persona's last words to someone got no reply: it stays on their mind."""
    m = mind(persona)
    try:  # limbic has no public API for a host-made intent
        from limbic.intents import _new_intent

        _new_intent(m.state, "unanswered", target, _now(persona), m.engine.t.intent_ttl_h,
                    urgency=0.5, line=str(line)[:160])
    except (ImportError, AttributeError, TypeError, KeyError):
        return  # a limbic change must not crash a step
    m.save()


def urge_lines(persona, present=()):
    """Open intents and drive urges as felt urges for the step prompt."""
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
        elif it["kind"] == "unanswered":
            lines.append(
                f"You said to {it['target']}: \"{it.get('line', '')}\" and never got an "
                f"answer. It is still on your mind."
            )
    fired = getattr(persona, "_urges_fired", {})
    now = persona.scratch.curr_time
    shown = datetime.timedelta(minutes=URGE_SHOWN_MIN)
    return lines + [line for key, line in _drive_urges(persona, present)
                    if key in fired and now - fired[key] <= shown]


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
