"""
Bodily needs: hunger, fatigue and bladder rise with simulated time and
drop while the persona does a matching action. The LLM never sees numbers,
only how the body feels.
"""

import re

# Points per simulated minute (0-100 scale). A real body: "a little peckish"
# about 2.8 h after a full meal, the bathroom about every 3-4 h (a run with
# 100/300 and 100/360 sent three people to the toilet 8 times and Maria to
# eat 4 times in one morning).
RISE = {"hunger": 100 / 420, "fatigue": 100 / 960, "bladder": 100 / 480}
RELIEF = {"hunger": 100 / 30, "fatigue": 100 / 420, "bladder": 100 / 5}
RELIEF_WORDS = {
    # Turkish stems are kept long: "öğle" alone is also "öğleden sonra" (afternoon),
    # "uyu" is also "uyuyamıyor" (cannot sleep) and "uyum" (harmony).
    "hunger": ("eat", "breakfast", "lunch", "dinner", "snack", "meal", "yemek", "kahvalt",
               "öğle yemeğ", "öğlen yemeğ", "akşam yemeğ", "atıştır"),
    "fatigue": ("sleep", "nap", "go to bed", "uyuyor", "uyumak", "uyumaya", "uyuyakal",
                "uyuklu", r"uyku\b", "uykuya", "uykuda", "yatağa"),
    "bladder": ("bathroom", "toilet", "restroom", "tuvalet", "lavabo"),
}
FEELINGS = {
    # Tier 1 is background: worded so it does not read as a task
    "hunger": ("a little peckish, nothing that can't wait", "hungry", "starving"),
    "fatigue": ("a bit tired", "tired", "exhausted"),
    "bladder": (
        "you will want the bathroom at some point, no hurry",
        "you really need the bathroom",
        "you desperately need the bathroom",
    ),
}
LEVELS = (40, 65, 85)
CRITICAL = LEVELS[-1]
DEFAULT = {"hunger": 20.0, "fatigue": 10.0, "bladder": 10.0}

# An action that is itself a walk ("Hobbs Cafe'ye yürüyor").
TRAVEL_RE = re.compile(
    r"\b(walk(s|ing)?|going to|goes to|heading|head(s)? (to|toward|home|back)"
    r"|on (his|her|their|my|the) way)|yürü|gidiyor|yola çık|yolda",
    re.I,
)
NIGHT_SLEEP_MIN = 180  # minutes; shorter lying down in the day is a nap
DEFAULT_SLEEP_HOURS = (22, 7)


def matches(words, text):
    """Word-start match, so "eat" hits "eating" but not "theater"."""
    return any(re.search(rf"\b{w}", text) for w in words)


def _relieving(need, action):
    return matches(RELIEF_WORDS[need], action)


def update(scratch):
    """Advance needs from scratch.needs_time to scratch.curr_time."""
    if not scratch.curr_time:
        return
    if scratch.needs_time:
        minutes = (scratch.curr_time - scratch.needs_time).total_seconds() / 60
        action = (scratch.act_description or "").lower()
        asleep = _relieving("fatigue", action)
        for need, level in scratch.needs.items():
            if _relieving(need, action):
                level -= RELIEF[need] * minutes
            else:
                # The body slows down during sleep, so nobody wakes up starving.
                level += RISE[need] * minutes / (3 if asleep else 1)
            scratch.needs[need] = min(100.0, max(0.0, level))
    scratch.needs_time = scratch.curr_time


def describe(needs, busy=False):
    """Plain-language body state for the prompt.

    busy: the persona is in the middle of an activity. A mild need is then
    left out; it was read as a task and sent people home mid-shift.
    """
    feelings = []
    for need, level in needs.items():
        tier = sum(level >= t for t in LEVELS)
        if tier > (1 if busy else 0):
            feelings.append(FEELINGS[need][tier - 1])
    return ", ".join(feelings) if feelings else "fine"


def is_night_sleep(scratch, description, minutes):
    """Going to bed for the night, not a nap: long, or in the usual sleep hours."""
    if not _relieving("fatigue", (description or "").lower()):
        return False
    if (minutes or 0) >= NIGHT_SLEEP_MIN:
        return True
    hours = (getattr(scratch, "temperament", None) or {}).get("sleep_hours")
    start, end = hours if hours and len(hours) == 2 else DEFAULT_SLEEP_HOURS
    hour = scratch.curr_time.hour if scratch.curr_time else 0
    return (hour >= start or hour < end) if start > end else (start <= hour < end)


def urgent(scratch):
    """True once when a need turns critical and the persona is not handling it."""
    action = (scratch.act_description or "").lower()
    hit = False
    for need, level in scratch.needs.items():
        if level < CRITICAL:
            scratch.needs_alerted.discard(need)
        elif need not in scratch.needs_alerted and not _relieving(need, action):
            scratch.needs_alerted.add(need)
            hit = True
    return hit


if __name__ == "__main__":
    import datetime
    from types import SimpleNamespace

    t0 = datetime.datetime(2023, 2, 13, 8, 0)
    s = SimpleNamespace(
        curr_time=t0, needs_time=None, act_description="painting",
        needs=dict(DEFAULT), needs_alerted=set(),
    )
    update(s)
    s.curr_time = t0 + datetime.timedelta(hours=8)
    update(s)
    assert s.needs["bladder"] == 100 and "desperately" in describe(s.needs)
    assert urgent(s) and not urgent(s)  # fires once per crossing
    s.act_description = "using the bathroom"
    s.curr_time += datetime.timedelta(minutes=5)
    update(s)
    assert s.needs["bladder"] == 0
    s.act_description = "eating lunch"
    s.curr_time += datetime.timedelta(minutes=30)
    update(s)
    assert s.needs["hunger"] == 0
    s.act_description = "yatakta uyuyor"
    s.curr_time += datetime.timedelta(hours=8)
    update(s)
    assert s.needs["fatigue"] == 0 and s.needs["hunger"] < CRITICAL
    assert not _relieving("hunger", "öğleden sonra kütüphanede ders çalışıyor")
    assert not _relieving("fatigue", "uyuyamıyor, dönüp duruyor")
    assert not _relieving("fatigue", "uyum sağlamaya çalışıyor")
    print("needs ok")
