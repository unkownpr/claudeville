"""Stance (W8d): how a resident takes what was said to them, kept true to the bond and the temper.

A leaf module, pure: no model call. The step answer carries an optional social.stance, one of
STANCES. The model names it; the code checks it against the state it can read:

- a warm stance (kabul, şaka) toward someone the resident holds a grudge against is rare: it
  stays with a small seeded chance (smaller for a touchy resident), else it becomes soğuk;
- a cold or refusing stance toward someone dear (affection high, no grudge) is rare too:
  soğuk then becomes ertele (put off) more often than not.

The settled stance is what is recorded with the line (conversations.jsonl, robotik_olc) and a
hayır or soğuk ends the talk with that line. The words of the line are never rewritten.
"""

from persona.turkce import fold

STANCES = ("kabul", "ertele", "hayır", "şaka", "soğuk")
WARM = ("kabul", "şaka")
CLOSES = ("hayır", "soğuk")  # the talk ends with such a line
RESENT_AT = 0.2    # as heart.RESENT_AT: "ona kırgınsın"
DEAR_AT = 0.5      # affection that makes a cold answer unusual
KEEP_COLD = 0.3    # chance a cold answer to someone dear stays cold
_FOLDED = {fold(s): s for s in STANCES}


def parse(value):
    """The canonical stance for what the model wrote, or None (not a string, not one of them)."""
    return _FOLDED.get(fold(value.strip())) if isinstance(value, str) else None


def settle(stance, resentment, affection, touchy, u):
    """The stance made consistent with the bond. touchy: temperament negative_sensitivity
    (1.0 = average); u: a seeded draw in [0, 1)."""
    if stance in WARM and resentment >= RESENT_AT:
        keep = max(0.05, 0.35 - resentment) / max(0.5, touchy)
        return stance if u < keep else "soğuk"
    if stance == "soğuk" and resentment < RESENT_AT and affection >= DEAR_AT:
        return stance if u < KEEP_COLD else "ertele"
    return stance
