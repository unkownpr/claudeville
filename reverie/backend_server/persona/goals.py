"""Long-term goals (wave 7a): a resident's weeks-long aim and how far it has come.

The town file gives a resident `goals` (scratch.goals, a list tried one after the other: the
first is active, the next takes over when it is reached or given up). Each goal is
{"text": Turkish sentence, "kind": "money" | "talk" | "stay", "target": number, and "who" (talk)
or "place" (stay)}. CODE measures the progress from state, never from words:
  money: the money in the purse against the target in TL
  talk:  conversations begun with `who` against the target count
  stay:  hours spent on site at the sector `place` against the target hours, outside the
         resident's own shifts there (the workday is no progress of its own)
The state (scratch.goals_state, saved with the other dynamic fields by persist.STATE_KEYS)
holds the counters, the days without gain and the cooldowns. Leaf module: no model call, no
file I/O (reaching or dropping a goal is filed as a feeling by heart.seed_goal, and a day the
resident was ill and kept at home does not count towards "no gain"); persona.py calls observe() once per step, the prompt builders ask for their one short
line. A goal line goes into a prompt only when it matters (step_lines): someone it concerns is
here, the resident is at the place, or money just moved; once per cooldown. The day plan and
the night always get theirs. A goal with no gain for QUESTION_DAYS days is put to the resident
at night; with none for GIVE_UP_DAYS days it is given up and the next goal takes over.
"""

import datetime

from persona import almanac, health, places

KINDS = ("money", "talk", "stay")
MAX_TEXT = 120
QUESTION_DAYS = 7        # days without gain after which the night asks "still want it?"
GIVE_UP_DAYS = 14        # ... after which the goal is given up (rare by design)
MIN_GAIN = 0.01          # a day counts as a gain when progress grew by this share of the target
COOLDOWN = datetime.timedelta(hours=12)       # one step line per trigger and cooldown
MONEY_EVENT = 50                              # TL of change that is a money event
MONEY_WINDOW = datetime.timedelta(hours=2)    # a money event stays relevant this long
MAX_ELAPSED = 60         # minutes one observation may add to a stay goal
EVENT_KEEP = datetime.timedelta(hours=24)     # the night hears of a finished or dropped goal
FAR_AFTER_DAYS = 14      # days a goal must have run before its pace says anything
FAR_DAYS = 365           # a goal further than this at its own pace is no gain, whatever the day brings
THOUGHT_POIGNANCY = 7
THOUGHT_DAYS = 30


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0


def valid(goals):
    """The goals of a town file that pass the schema, in order: a short text, a known kind, a
    positive target and the name the kind needs. Anything else is dropped."""
    out = []
    for g in goals if isinstance(goals, list) else []:
        if not isinstance(g, dict) or g.get("kind") not in KINDS or not _num(g.get("target")):
            continue
        text = g.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
            continue
        need = {"talk": "who", "stay": "place"}.get(g["kind"])
        if need and not (isinstance(g.get(need), str) and g[need]):
            continue
        out.append(g)
    return out


def _fresh():
    return {"cur": 0, "n": 0, "best": 0.0, "day": None, "day_v": 0.0, "stalled": 0,
            "chat": None, "seen": None, "money": None, "flag": None, "shown": {}, "events": [],
            "sick_day": None, "began": None}


def _state(scratch):
    st = getattr(scratch, "goals_state", None)
    if not isinstance(st, dict):
        st = scratch.goals_state = _fresh()
    return st


def _active(scratch, st):
    goals = valid(getattr(scratch, "goals", None))
    cur = st.get("cur", 0)
    return goals[cur] if isinstance(cur, int) and 0 <= cur < len(goals) else None


def value(scratch, goal, st):
    """Progress in the goal's own unit: TL, conversations or minutes."""
    if goal["kind"] == "money":
        return max(0.0, float(getattr(scratch, "money", 0) or 0))
    return float(st.get("n", 0))


def _goal_target(goal):
    return goal["target"] * 60 if goal["kind"] == "stay" else goal["target"]


def percent(scratch, goal, st):
    return min(100, int(100 * value(scratch, goal, st) / _goal_target(goal)))


def progress_text(scratch, goal, st):
    v = value(scratch, goal, st)
    if goal["kind"] == "money":
        return f"{round(v)} / {round(goal['target'])} TL"
    if goal["kind"] == "talk":
        return f"{goal['who']} ile görüşme: {int(v)}/{round(goal['target'])}"
    return f"{goal['place']}: {int(v // 60)}/{round(goal['target'])} saat"


def _sector(address):
    parts = str(address or "").split(":")
    return parts[1] if len(parts) > 1 else ""


def _record(persona, st, now, kind, goal):
    """The goal leaves the active place (reached or given up): the night hears of it and the
    resident remembers it; the next goal starts from zero."""
    st["events"] = [e for e in st["events"] if now - e[0] <= EVENT_KEEP] + [[now, kind, goal["text"]]]
    a_mem = getattr(persona, "a_mem", None)
    if a_mem is not None:
        said = "Hedefine ulaştın" if kind == "done" else "Bir hedefi bıraktın"
        text = f"{said}: {goal['text']}"
        try:
            a_mem.add_thought(
                created=now, expiration=now + datetime.timedelta(days=THOUGHT_DAYS),
                s=persona.scratch.name, p="ulaştı" if kind == "done" else "bıraktı", o="hedef",
                description=text, keywords={"hedef"}, poignancy=THOUGHT_POIGNANCY,
                embedding_key=text, filling=[])
        except Exception:  # a memory that cannot take the line must not stop the step
            pass
    try:
        from persona import heart  # heart imports emotions (limbic): only when a goal ends
        heart.seed_goal(persona, kind == "done")
    except Exception:  # a feeling that cannot be filed must not stop the step
        pass
    st.update(cur=st["cur"] + 1, n=0, best=0.0, stalled=0, flag=None, shown={}, began=None)
    nxt = _active(persona.scratch, st)
    st["best"] = value(persona.scratch, nxt, st) if nxt else 0.0
    st["day_v"] = st["best"]


def _far(st, goal, v):
    """The goal is beyond FAR_DAYS at the pace it has kept since it began (and has run for
    FAR_AFTER_DAYS): a small gain now and then must not keep it "moving" for ever, the night
    asks whether the resident still wants it and, unanswered by progress, it is given up."""
    began = st.get("began")
    try:
        days = (datetime.date.fromisoformat(st["day"]) - datetime.date.fromisoformat(began[0])).days + 1
    except (TypeError, ValueError, IndexError, KeyError):
        return False
    if days < FAR_AFTER_DAYS:
        return False
    pace = (v - began[1]) / days
    return pace <= 0 or (_goal_target(goal) - v) / pace > FAR_DAYS


def _close_day(persona, st, goal, now):
    s = persona.scratch
    v = value(s, goal, st)
    gain = v >= st["best"] + MIN_GAIN * _goal_target(goal)
    if gain:
        st["best"] = v
    if gain and not _far(st, goal, v):
        st["stalled"] = 0
    elif st.get("sick_day") != st["day"]:  # a sick day at home is no day without trying
        st["stalled"] += 1
    st["day_v"] = v
    if st["stalled"] >= GIVE_UP_DAYS:
        _record(persona, st, now, "gave_up", goal)


def observe(persona):
    """One step of bookkeeping from state: counts, the day rollover, reached or given-up goals.
    Nothing without goals (an old town starts and stays without)."""
    s = persona.scratch
    now = getattr(s, "curr_time", None)
    if not now or not valid(getattr(s, "goals", None)):
        return
    st = _state(s)
    goal = _active(s, st)
    if goal is None:
        return
    if st["seen"] is None:
        st["best"] = st["day_v"] = value(s, goal, st)
    if st.get("began") is None:
        st["began"] = [now.date().isoformat(), value(s, goal, st)]
    minutes, since = 0.0, st["seen"]
    if since is not None:
        minutes = min(max((now - since).total_seconds() / 60, 0.0), MAX_ELAPSED)
    st["seen"] = now
    today = now.date().isoformat()
    if st["day"] != today:
        if st["day"] is not None:
            _close_day(persona, st, goal, now)
            goal = _active(s, st)
            if goal is None:
                st["day"] = today
                return
        st["day"] = today
        st["day_v"] = value(s, goal, st)
    if health.stays_home(s):
        st["sick_day"] = today
    partner = getattr(s, "chatting_with", None)
    if goal["kind"] == "talk" and partner == goal["who"] and st["chat"] != partner:
        st["n"] += 1
    st["chat"] = partner
    if goal["kind"] == "stay" and getattr(s, "on_site", False) \
            and _sector(getattr(s, "act_address", "")) == goal["place"]:
        st["n"] += _off_shift(s, goal["place"], now - datetime.timedelta(minutes=minutes), now)
    if goal["kind"] == "money":
        now_money = float(getattr(s, "money", 0) or 0)
        if st["money"] is not None and abs(now_money - st["money"]) >= MONEY_EVENT:
            st["flag"] = now
        st["money"] = now_money
    if value(s, goal, st) >= _goal_target(goal):
        _record(persona, st, now, "done", goal)


def _off_shift(scratch, place, start, end):
    """Minutes of [start, end] outside the resident's own shifts at `place`: being at work is not
    a goal of its own (a teacher at school all day filled a 60-hour goal in nine working days)."""
    from persona import money  # money is not a leaf: only when a stay goal counts
    total = (end - start).total_seconds() / 60
    if total <= 0:
        return 0.0
    job = getattr(scratch, "job", None) or {}
    worked = sum((min(end, w_to) - max(start, w_from)).total_seconds() / 60
                 for w_from, w_to, _ in money._shift_windows(job, place, start, end)
                 if min(end, w_to) > max(start, w_from))
    return max(total - worked, 0.0)


def _line(scratch, goal, st):
    return f"Uzun vadeli derdin: {goal['text']} ({progress_text(scratch, goal, st)})."


def step_lines(persona, names):
    """The goal line for a step prompt, but only when it matters now (at most one per trigger
    and COOLDOWN): the person the goal is about is here (names), the resident is at the goal's
    place, or money moved a moment ago. [] otherwise."""
    s = persona.scratch
    now = getattr(s, "curr_time", None)
    if not now or not valid(getattr(s, "goals", None)):
        return []
    st = _state(s)
    goal = _active(s, st)
    if goal is None:
        return []
    if goal["kind"] == "talk" and goal["who"] in (names or ()):
        key = "who"
    elif goal["kind"] == "stay" and getattr(s, "on_site", False) \
            and _sector(getattr(s, "act_address", "")) == goal["place"]:
        key = "place"
    elif goal["kind"] == "money" and st.get("flag") and now - st["flag"] <= MONEY_WINDOW:
        key = "money"
    else:
        return []
    last = st["shown"].get(key)
    if last and now - last < COOLDOWN:
        return []
    st["shown"][key] = now
    return [_line(s, goal, st)]


def _shut_today(scratch, goal):
    """Why the place of a "stay" goal is shut for the whole day ('' when it is not or no word)."""
    now = getattr(scratch, "curr_time", None)
    place = goal.get("place") if goal["kind"] == "stay" else None
    if not (now and place):
        return ""
    reg = places.active()
    if (now.month, now.day) in almanac.HOLIDAYS and reg.is_private(place) is False \
            and not reg.holiday_open(place):
        return "resmî tatil"
    from persona import money  # money is not a leaf: only when a stay goal asks
    return "sahibi hasta" if money.shop_closed_note(place, now) == "sahibi hasta" else ""


def plan_line(persona):
    """The day plan's goal line ('' without an active goal). A day the body keeps the resident
    at home, or the goal's place is shut all day, the line says so instead of asking for a place
    in the plan."""
    s = persona.scratch
    goal = _active(s, _state(s)) if valid(getattr(s, "goals", None)) else None
    if goal is None:
        return ""
    st = _state(s)
    more = " Uzun zamandır ilerlemiyor." if st["stalled"] >= QUESTION_DAYS else ""
    shut = _shut_today(s, goal)
    if health.stays_home(s):
        tail = " Bugün hasta olduğun için bu beklesin."
    elif shut:
        tail = f" Orası bugün kapalı ({shut}); bu başka güne kalsın."
    else:
        tail = " Günün planına küçük bir yer verebilirsin."
    return f"{_line(s, goal, st)}{more}{tail}"


def night_line(persona):
    """The night's goal line: a goal reached or dropped today, the active one with its progress
    and, by what the code measured, a gain today or a long standstill ('' when nothing)."""
    s = persona.scratch
    now = getattr(s, "curr_time", None)
    if not now or not valid(getattr(s, "goals", None)):
        return ""
    st = _state(s)
    parts = []
    for when, kind, text in st["events"]:
        if now - when <= EVENT_KEEP:
            parts.append(("Bugün hedefine ulaştın: " if kind == "done"
                          else "Bir hedefi bıraktın: ") + text + ".")
    goal = _active(s, st)
    if goal is not None:
        parts.append(_line(s, goal, st))
        gained = value(s, goal, st) > st["day_v"]
        if gained:
            parts.append("Bugün ona biraz yaklaştın.")
        if st["stalled"] >= QUESTION_DAYS and (
                not gained or _far(st, goal, value(s, goal, st))):  # a gain this far off is none
            parts.append(f"{st['stalled']} gündür " + ("çok yavaş ilerliyor" if gained
                                                    else "hiç ilerlemedi") + "; hâlâ istiyor musun?")
    if not parts:
        return ""
    return " ".join(parts) + " Gününle ilgisi varsa günlüğüne yansıt."


def card(persona):
    """{'line', 'percent'} of the active goal for the resident's card, None without one."""
    s = persona.scratch
    if not valid(getattr(s, "goals", None)):
        return None
    st = _state(s)
    goal = _active(s, st)
    if goal is None:
        return None
    return {"line": f"{goal['text']} ({progress_text(s, goal, st)})",
            "percent": percent(s, goal, st)}
