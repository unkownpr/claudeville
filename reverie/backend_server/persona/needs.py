"""
Bodily needs: hunger, fatigue and bladder rise with simulated time and
drop while the persona does a matching action. The LLM never sees numbers,
only how the body feels.
"""

import re

# Points per simulated minute (0-100 scale).
RISE = {"hunger": 100 / 360, "fatigue": 100 / 960, "bladder": 100 / 300}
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
    "hunger": ("a little peckish", "hungry", "starving"),
    "fatigue": ("a bit tired", "tired", "exhausted"),
    "bladder": (
        "you need the bathroom soon",
        "you really need the bathroom",
        "you desperately need the bathroom",
    ),
}
LEVELS = (40, 65, 85)
CRITICAL = LEVELS[-1]
DEFAULT = {"hunger": 20.0, "fatigue": 10.0, "bladder": 10.0}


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


def describe(needs):
    """Plain-language body state for the prompt."""
    feelings = []
    for need, level in needs.items():
        tier = sum(level >= t for t in LEVELS)
        if tier:
            feelings.append(FEELINGS[need][tier - 1])
    return ", ".join(feelings) if feelings else "fine"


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
    s.curr_time = t0 + datetime.timedelta(hours=5)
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
