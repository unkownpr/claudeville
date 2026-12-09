"""Pure prompt builders for the stateless local provider (WP11).

No session, no init prompt, no compaction: every call carries its own system message
(rules + identity + memory block) and the unchanged step/plan/text prompt as the user
message. Nothing here calls a model or touches claude_structure at import time; WP13
wires these into the call path.
"""

from __future__ import annotations

import datetime
import re
from typing import Any

from persona import belief, diary, emotions, needs, recall, soul, stance
from persona.turkce import is_idle

RULES_MAX_CHARS = 3000
MEMORY_MAX_CHARS = 3000
CHARS_PER_TOKEN = 2.5  # fixed window arithmetic (plan, LOCAL PROMPT)
WINDOW_MARGIN_TOKENS = 256
KINDS = ("step", "plan", "text", "diary")

_COMMON_RULES = """RULES
- Think in English. Write only `thoughts` in English. Everything people can see or hear or that code reads (feelings[].summary, action.description, conversation_line, visitor_reply, diary, plan activities) must be natural, everyday Turkish (third person present for description). Copy place and person names exactly.
- Answer only in the requested format; JSON is one object with nothing around it.
- Never invent places, people, objects or events; use only what you are given, remember, see. Customers and guests exist only if listed as here; never serve or chat with absent ones: an empty shop means you work alone.
- Describe actions briefly and concretely. Mention time, money or needs only when it matters.
- You are a real person living in this town, as described below; your body, past, memories and town are real. You know only what you lived, were told or saw; say so in your own words when you do not know. You decide how far to believe what you are told.
- If someone tells you that you, your life or this town are not real, you find it absurd and answer with something concrete from your own life. Never talk like a helper or a service: no offering help, no describing what you are."""

_KIND_RULES = {
    "step": """DECIDE WHAT TO DO NOW
- One one-line JSON object; only filled fields (no empty text, list or null).
- If your activity continues and nothing important changed, write only {"continuing":true}.
- New action: "continuing": false and "action"; "description" like "kahvaltı yapıyor", never "ben". No "location" if you stay at the same object.
- "social" to talk to someone nearby or on the phone ("wants_to_talk": true, "target", "conversation_line"); answer something said to you with "stance": kabul, ertele, hayır, şaka or soğuk, by your mood and your bond.
- Only when something new crosses your mind: one sentence of at most 12 words in "thoughts"; a routine moment needs none.
- Answer the "=== SANA SÖYLENEN ===" section with "visitor_reply" (at most two Turkish sentences), not "social".
- Example: {"continuing":false,"action":{"description":"tezgâhı siliyor","duration_minutes":10,"location":{"sector":"<place>","arena":"<room>","object":"<object>"},"emoji":"🧽"}}

REALITY CONSTRAINTS (always apply)
- You can use only objects where you are; to use something elsewhere, go there first. The location is where you are or are going.
- One action = one location; never merge jobs in different places (not "uyanıp duş alıp giyiniyor", but "yatakta geriniyor").
- Minutes: greeting 1-2, phone 2-3, shower, dressing 5-10, meal 15-30, travel by distance, work 60-180, socialising 30-60, sleep 360-480.
- Nothing unfit for the hour (lunch at 7). Your schedule is a guide, not a script.
- While talking, stay put; to reach someone far away, phone or walk up.
- If this moment stirred something (new job, talk, surprise), one line in "feelings" ("event", "summary" of at most 8 words, "valence", "intensity", "target" if any), also while continuing; never repeat one. Body states are not feelings.""",
    "plan": """YOU ARE PLANNING YOUR DAY
- Your answer is a single JSON object: wake-up hour, the day's goals and a schedule with durations.
- Write daily_goals and schedule activities in Turkish.
- The schedule is made of concrete things you would really do in your own life; no generic labels like "çalışmak".
- The schedule's durations must add up to 1440 minutes (24 hours) and start with sleep.""",
    "text": """YOU ARE WRITING A SHORT TEXT
- Write plain Turkish text; no JSON, bullet points or headings.
- Do not write more than asked; a few short sentences are enough.""",
    "diary": """YOU ARE WRITING A DIARY
- The diary is plain Turkish text; no JSON, bullet points or headings.
- Write only what you really lived, in first person, sincere and simple.
- If asked, after the diary write the NOT, TARTI and YARIN lines in the requested format, each on its own line.""",
}


def system_message(kind: str) -> str:
    """Name-free rules: the same text for every resident of one call kind."""
    if kind not in _KIND_RULES:
        raise ValueError(f"unknown call kind: {kind!r}")
    text = _COMMON_RULES + "\n\n" + _KIND_RULES[kind]
    assert len(text) <= RULES_MAX_CHARS
    return text


def _s(value: Any) -> str:
    return " ".join(str(value).split()) if value else ""


def voice_line(sc) -> str:
    """The "how you talk" line from scratch.voice (a list of example sentences); "" without one."""
    voice = getattr(sc, "voice", None)
    if not isinstance(voice, (list, tuple)):
        return ""
    text = " ".join(_s(x) for x in voice if _s(x))
    if not text:
        return ""
    return f"Your way of speaking (Turkish examples; do not repeat verbatim): {text}"


def identity_block(persona) -> str:
    """Who the resident is, from scratch: name, age, work, temperament, soul, home."""
    sc = persona.scratch
    job = getattr(sc, "job", None) or {}
    temp = getattr(sc, "temperament", None) or {}
    lines = ["WHO YOU ARE", f"Name: {_s(getattr(sc, 'name', None)) or 'unknown'}"]
    if _s(getattr(sc, "age", None)):
        lines.append(f"Age: {_s(sc.age)}")
    if _s(job.get("title")):
        lines.append(f"Job: {_s(job['title'])}")
    if job.get("owns"):
        lines.append(f"Places you own: {', '.join(str(x) for x in job['owns'])}")
    for attr, label in (("innate", "Temperament"), ("learned", "Background"),
                        ("lifestyle", "Lifestyle"), ("living_area", "Home")):
        if _s(getattr(sc, attr, None)):
            lines.append(f"{label}: {_s(getattr(sc, attr))}")
    for key, label in (("likes", "Likes"), ("dislikes", "Dislikes"), ("humor", "Humor")):
        if temp.get(key):
            lines.append(f"{label}: {', '.join(str(x) for x in temp[key])}")
    if _s(getattr(sc, "soul", None)):
        lines.append(f"Inner life (private, never say aloud): {_s(sc.soul)}")
    voice = voice_line(sc)
    if voice:
        lines.append(voice)
    temper = soul.core_line(sc)
    if temper:
        lines.append(temper)
    return "\n".join(lines)


def _clock(t) -> str:
    return f"{t:%H:%M}" if isinstance(t, datetime.datetime) else ""


def _now_section(persona) -> str:
    sc = persona.scratch
    lines = ["ŞU AN"]
    clock = _clock(getattr(sc, "curr_time", None))
    if clock:
        lines.append(f"Saat: {clock}")
    parts = (getattr(sc, "act_address", None) or "").split(":")
    if len(parts) > 1 and parts[1]:
        lines.append(f"Yer: {parts[1]}")
    if _s(getattr(sc, "act_description", None)):
        lines.append(f"Yaptığın: {_s(sc.act_description)}")
    body = getattr(sc, "needs", None)
    if body:
        lines.append(f"Bedenin: {needs.describe(body)}")
    money = getattr(sc, "money", None)
    if isinstance(money, (int, float)):
        lines.append(f"Paran: {round(money)} TL (rakamı söyleme)")
    return "\n".join(lines)


def _nodes(persona, attr: str) -> list:
    nodes = getattr(getattr(persona, "a_mem", None), attr, None)
    return list(nodes) if isinstance(nodes, list) else []


def _moment_nodes(persona) -> list:
    """Events and thoughts that are not idle noise, newest first."""
    nodes = [n for n in _nodes(persona, "seq_event") + _nodes(persona, "seq_thought")
             if getattr(n, "description", None) and not is_idle(n.description)]
    nodes.sort(key=lambda n: getattr(n, "created", None) or datetime.datetime.min,
               reverse=True)
    return nodes


def _talks_section(persona, count: int = 3, lines: int = 4) -> str:
    out = []
    for node in reversed(_nodes(persona, "seq_chat")[:count]):  # newest-first -> oldest-first
        filling = getattr(node, "filling", None)
        if not isinstance(filling, list) or not filling:
            continue
        who = getattr(node, "object", None) or "biri"
        clock = _clock(getattr(node, "created", None))
        out.append(f"[{clock}] {who} ile konuşma:" if clock else f"{who} ile konuşma:")
        out += [f'  {e[0]}: "{e[1]}"' for e in filling[-lines:] if len(e) >= 2]
    return "\n".join(["SON KONUŞMALAR"] + out) if out else ""


VISITOR_CUE = "Ziyaretçi"
OLD_MEMORIES = 5
TALK_QUOTE_CHARS = 80
# Named once, when at least one recalled line is hearsay (WP23): a state, not a prohibition
HEARSAY_NOTE = ("Duyduğun bir şey kendi gördüğünle uyuşmuyorsa bunu fark edersin; ona inanmak "
                "zorunda değilsin, sorabilir ya da kendin bakabilirsin. Emin olmadığın şeyi "
                "kesin bilgi gibi aktarmazsın.")


def recall_cues(persona) -> list[str]:
    """Who and what is around now: people in sight or in the room, the open talk's partner,
    the visitor when one is talking, the sector, and today's goals."""
    sc = persona.scratch
    cues: list[str] = []
    for name in (list(getattr(persona, "_in_room", None) or [])
                 + list(getattr(persona, "_in_sight", None) or [])
                 + [getattr(sc, "chatting_with", None)]):
        if isinstance(name, str) and name and name not in cues:
            cues.append(name)
    if any(getattr(sc, a, None) for a in ("player_heard", "player_inbox", "player_talk")):
        cues.append(VISITOR_CUE)
    parts = (getattr(sc, "act_address", None) or "").split(":")
    if len(parts) > 1 and parts[1]:
        cues.append(parts[1])
    goals = getattr(sc, "daily_req", None)
    cues += [g for g in goals if isinstance(g, str) and g.strip()][:5] \
        if isinstance(goals, list) else []
    return cues


def _heard(node) -> str:
    """'Kemal'den duydun, pek emin değilsin: ' for hearsay, '' for what the resident saw."""
    heard = belief.label(getattr(node, "source", None), getattr(node, "certainty", 1.0))
    return f"{heard}: " if heard else ""


def _old_line(persona, node) -> str:
    """'- 3 gün önce: …' for a node older than today; a talk reads as Turkish prose."""
    now = getattr(persona.scratch, "curr_time", None)
    when = recall.when_phrase(getattr(node, "created", None), now)
    filling = getattr(node, "filling", None)
    if getattr(node, "type", None) == "chat":
        who = _s(getattr(node, "object", None)) or "biri"
        last = filling[-1] if isinstance(filling, list) and filling else None
        said = f': "{_s(last[1])[:TALK_QUOTE_CHARS]}"' if last and len(last) >= 2 else ""
        text = f"{who} ile konuşmuştun{said}"
    else:
        text = _s(node.description)
    heard = belief.label(getattr(node, "source", None), getattr(node, "certainty", 1.0))
    head = f"{when}, {heard}" if when and heard else when or heard
    return f"- {head}: {text}" if head else f"- {text}"


def memory_block(persona, budget_chars: int = MEMORY_MAX_CHARS, diary_line: str = "",
                 now_section: bool = True) -> str:
    """Priority-ordered memory from saved state; cut from the end when over budget.

    Order: ŞU AN, DÜNKÜ GÜNLÜĞÜN (diary_line, WP21), SON ANLAR, SON KONUŞMALAR, Önceki
    günler (WP22, <= 300 chars), ESKİ ANILAR (recall.pick by the cues of recall_cues). Whatever does not fit is lost from the tail, so the oldest goes first.
    now_section=False leaves ŞU AN out (the step prompt carries time, place, activity, body and
    money itself; hiz).
    """
    if budget_chars <= 0:
        return ""
    sections = [_now_section(persona)] if now_section else []
    if _s(diary_line):
        sections.append("DÜNKÜ GÜNLÜĞÜN\n" + _s(diary_line))
    sc = persona.scratch
    today = getattr(getattr(sc, "curr_time", None), "date", lambda: None)()
    nodes = _moment_nodes(persona)
    recent = [n for n in nodes if today and getattr(n, "created", None)
              and n.created.date() == today][:8]
    if recent:
        own = f"{_s(getattr(sc, 'name', None))} is "  # "[08:30] Zehra Erdem is ..." -> "[08:30] ..."
        sections.append("SON ANLAR\n" + "\n".join(
            f"[{_clock(n.created)}] {_heard(n)}{_s(n.description).removeprefix(own)}"
            for n in reversed(recent)))
    talks = _talks_section(persona)
    if talks:
        sections.append(talks)
    trace = diary.recent_days(getattr(persona, "diary_entries", None) or [],
                              getattr(sc, "curr_time", None))
    if trace:
        sections.append("Önceki günler\n" + trace)
    # Today is above (SON ANLAR, SON KONUŞMALAR); what is older comes by the cues
    older = recall.pick(persona, recall_cues(persona), OLD_MEMORIES, skip_date=today)
    if older:
        lines = [_old_line(persona, n) for n in older]
        if any(getattr(n, "source", None) for n in older):
            lines.append("Not: " + HEARSAY_NOTE)
        sections.append("ESKİ ANILAR\n" + "\n".join(lines))
    text = "\n\n".join(sections)
    if len(text) <= budget_chars:
        return text
    return _fit(sections, budget_chars)


def _fit(sections: list[str], budget: int) -> str:
    """Whole lines from the front until the budget is full; what does not fit is lost from the
    tail, so the oldest goes first and no line is cut in the middle. A section keeps its
    header only with at least one line under it (the first, ŞU AN, may stand alone)."""
    out: list[str] = []
    used = 0
    for index, section in enumerate(sections):
        kept: list[str] = []
        lines = section.split("\n")
        for line in lines:
            cost = len(line) + (1 if kept else (2 if out else 0))
            if used + cost > budget:
                break
            kept.append(line)
            used += cost
        if len(kept) < len(lines):  # cut here: nothing older follows
            if len(kept) > 1 or (index == 0 and kept):
                out.append("\n".join(kept))
            break
        out.append("\n".join(kept))
    text = "\n\n".join(out)
    return text if text else sections[0][:budget - 1].rstrip() + "…"


def build_messages(persona, kind: str, user_prompt: str, ctx_tokens: int, max_tokens: int,
                   diary_line: str = "") -> list[dict] | None:
    """[system = rules + identity + memory, user = prompt], or None when it cannot fit.

    Window = (ctx - max_tokens - 256) x 2.5 chars. The memory block shrinks first;
    None means rules + identity + user prompt alone overflow (caller: last_error='context').
    """
    window = int((ctx_tokens - max_tokens - WINDOW_MARGIN_TOKENS) * CHARS_PER_TOKEN)
    rules, identity = system_message(kind), identity_block(persona)
    sep = "\n\n"
    fixed = len(rules) + len(sep) + len(identity) + len(user_prompt)
    if window <= 0 or fixed > window:
        return None
    room = window - fixed - len(sep)
    memory = memory_block(persona, min(MEMORY_MAX_CHARS, room), diary_line,
                          now_section=kind != "step") if room > 0 else ""
    stable, at, now = user_prompt.partition("\n\nTIME: ")
    if at and memory:
        # The server's prefix cache: what stays the same from call to call first (yesterday,
        # earlier days, the step's places and schedule), what changes (the moment's memories,
        # the clock) last. Same text, other order.
        keep, moment = _by_change(memory)
        system = sep.join(p for p in (rules, identity, keep) if p)
        user_prompt = sep.join(p for p in (stable, moment) if p) + at + now
    else:
        system = sep.join(p for p in (rules, identity, memory) if p)
    return [{"role": "system", "content": system}, {"role": "user", "content": user_prompt}]


# Memory sections that change from one call to the next (newest moments, talks, recalled ones)
_MOMENT_HEADS = ("SON ANLAR\n", "SON KONUŞMALAR\n", "ESKİ ANILAR\n")


def _by_change(memory: str) -> tuple[str, str]:
    """memory_block's text split into (sections that hold for the day, the moment's sections)."""
    sections = re.split(r"\n\n(?=(?:ŞU AN|DÜNKÜ GÜNLÜĞÜN|SON ANLAR|SON KONUŞMALAR|Önceki günler"
                        r"|ESKİ ANILAR)\n)", memory)
    keep = [x for x in sections if not x.startswith(_MOMENT_HEADS)]
    moment = [x for x in sections if x.startswith(_MOMENT_HEADS)]
    return "\n\n".join(keep), "\n\n".join(moment)


def _enum(base: dict, values) -> dict:
    values = [v for v in dict.fromkeys(values) if v]
    return {**base, "enum": values} if values else dict(base)


# Caps on the free text of a local step answer (hiz): a measured run wrote 300-500 tokens per step
# and 320 cut most of them, so the call was paid twice. The talk line stays roomy: the voice card
# cuts it at a sentence (character.shorten), a grammar cut would end it mid-word.
# kisa: a 16-resident run wrote thoughts of 10 words (p90 14, 95 chars) and feeling summaries of
# 6 words (p90 11, 81 chars); the step rules ask for at most 12 and 8 words, the caps only catch
# the tail so a cut word stays rare.
STEP_TEXT_CAPS = {"description": 80, "place": 40, "emoji": 8, "line": 200, "thought": 100,
                  "summary": 80, "name": 40}
# hiz 2: a measured answer was ~300 tokens, about a third of it indentation, two thoughts, empty
# feelings/visitor_reply and seven fields per feeling. One line, filled fields only, one thought,
# no relevance/agency (limbic reads valence and intensity; agency comes from EVENT_HINTS). The
# server's grammar rejects whitespace and gives up on the schema at the first indented token.
STEP_MAX_THOUGHTS = 1
STEP_MAX_FEELINGS = 1


def step_schema(valid_sectors, nearby_names, visitor: bool = True) -> dict:
    """JSON schema of a local step answer (field names as parse_step_response reads them).
    visitor=False leaves visitor_reply out: with no visitor talking it only drew stray lines."""
    caps = STEP_TEXT_CAPS
    names = [n for n in dict.fromkeys(nearby_names or []) if n]
    target: dict = {"type": ["string", "null"], "maxLength": caps["name"]}
    if names:
        target["enum"] = names + [None]
    schema = {
        "type": "object",
        "properties": {
            "continuing": {"type": "boolean"},
            "action": {
                "type": "object",
                "properties": {
                    "description": {"type": "string", "maxLength": caps["description"]},
                    "duration_minutes": {"type": "integer", "minimum": 1},
                    "location": {
                        "type": "object",
                        "properties": {
                            "sector": _enum({"type": "string", "maxLength": caps["place"]},
                                            valid_sectors or []),
                            "arena": {"type": "string", "maxLength": caps["place"]},
                            "object": {"type": "string", "maxLength": caps["place"]},
                        },
                        "required": ["sector", "arena", "object"],
                    },
                    "emoji": {"type": "string", "maxLength": caps["emoji"]},
                },
                "required": ["description", "duration_minutes", "emoji"],  # no location: stay (kisa)
            },
            "social": {
                "type": "object",
                "properties": {
                    "wants_to_talk": {"type": "boolean"},
                    "target": target,
                    "conversation_line": {"type": ["string", "null"], "maxLength": caps["line"]},
                    "stance": {"type": ["string", "null"], "enum": [*stance.STANCES, None]},
                },
                "required": ["wants_to_talk"],
            },
            "thoughts": {
                "type": "array",
                "maxItems": STEP_MAX_THOUGHTS,
                "items": {
                    "type": "object",
                    "properties": {"content": {"type": "string", "maxLength": caps["thought"]},
                                   "importance": {"type": "integer", "minimum": 1,
                                                  "maximum": 10}},
                    "required": ["content"],
                },
            },
            "feelings": {
                "type": "array",
                "maxItems": STEP_MAX_FEELINGS,
                "items": {
                    "type": "object",
                    "properties": {
                        # limbic's own words: a free label had no mapping ("no limbic mapping")
                        "event": {"type": "string", "enum": sorted(emotions.KNOWN_EVENTS)},
                        "summary": {"type": "string", "maxLength": caps["summary"]},
                        "valence": {"type": "number", "minimum": -1, "maximum": 1},
                        "intensity": {"type": "number", "minimum": 0, "maximum": 1},
                        "target": {"type": ["string", "null"], "maxLength": caps["name"]},
                    },
                    "required": ["event", "summary"],
                },
            },
            "visitor_reply": {"type": "string", "maxLength": 200},
        },
        "required": ["continuing"],  # the rest only when filled (hiz 2)
    }
    if not visitor:
        del schema["properties"]["visitor_reply"]
    return schema


def plan_schema() -> dict:
    """JSON schema of a local day plan (fields as parse_day_planning_response reads them)."""
    return {
        "type": "object",
        "properties": {
            "wake_up_hour": {"type": "integer", "minimum": 0, "maximum": 23},
            "daily_goals": {"type": "array", "items": {"type": "string"}},
            "schedule": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"activity": {"type": "string"},
                                   "duration_minutes": {"type": "integer", "minimum": 1}},
                    "required": ["activity", "duration_minutes"],
                },
            },
        },
        "required": ["wake_up_hour", "daily_goals", "schedule"],
    }
