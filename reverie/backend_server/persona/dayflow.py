"""Day flow (W8d): small seeded departures from the fixed day, and a Sunday of its own.

A leaf module (almanac and places only). No model call. Every draw is sha256(resident, date,
key) (almanac._draw), so the same resident on the same date gets the same day in every process
and in a test. The fallback day (persona.town_schedule) and the day-plan prompt both read it,
so what the prompt suggests and what the code paints agree.

What varies: the evening (tea house or home, a lean per resident that a day can overrule), the
lunch place, a 20-40 minute gap with nothing planned, and on a Sunday (no shift) a later start,
a long breakfast and a morning outside when the weather allows. Shifts, shop hours, an illness
that keeps one home and the errand are the callers' business: this module only says what a free
resident may do.
"""

from persona import almanac, places
from persona.turkce import fold

GAP_FROM = 14 * 60 + 30     # the plan-free gap starts between 14:30 ...
GAP_TO = 16 * 60 + 30       # ... and 16:30, on the quarter hour
GAP_LENGTHS = (20, 30, 40)
TEA_LEAN = (0.7, 0.3)       # chance of the tea house this evening: even / odd sum of the name
LUNCH_OUT = (0.75, 0.3)     # chance of eating out: work away from home / no work away
SUNDAY_LATE_MIN = 60
BAD_WEATHER = almanac.ROUGH
STAY_IN = {"yağmurlu": 0.6, "karlı": 0.6, "fırtınalı": 1.0}  # chance an outing outdoors is given up
NIGHT_DEEP = 0.8            # the night layer's alpha from midnight until an hour before sunrise
NIGHT_DARK = 0.3            # from this alpha on it is night (is_night): dark unease, outings given up
DARK_STAY = 0.5             # chance an outing at night to an open-air place with no light is given up
_lit = None                 # folded open-air sectors with a light burning; None: no owner's desk


def set_lit(sectors):
    """outside.Desk, every step: the open-air places a lamp or a lantern lights (None: off)."""
    global _lit
    _lit = None if sectors is None else set(sectors)


def night_curve(day):
    """[[hour, alpha], ...] of the page's night layer for this date, by the sun (almanac): one
    definition for the darkness drawn and the darkness felt (is_night). Run 3 (2026-12-07) the
    page's fixed curve showed 05:12 in December nearly as light as day."""
    rise, down = almanac.sun_hours(day)
    return [[0, NIGHT_DEEP], [round(rise - 1, 2), NIGHT_DEEP], [round(rise, 2), 0.35],
            [round(rise + 0.75, 2), 0], [round(down - 0.5, 2), 0], [round(down + 0.5, 2), 0.4],
            [round(down + 2.5, 2), 0.65], [24, NIGHT_DEEP]]


def darkness(now) -> float:
    """The night layer's alpha at this moment (0: day)."""
    h = now.hour + now.minute / 60 + now.second / 3600
    curve = night_curve(now.date())
    for (h0, a0), (h1, a1) in zip(curve, curve[1:]):
        if h <= h1:
            return a0 + (a1 - a0) * (h - h0) / (h1 - h0) if h1 > h0 else a1
    return curve[-1][1]


def is_night(now) -> bool:
    return bool(now) and darkness(now) >= NIGHT_DARK


def _u(name, day, key):
    return almanac._draw("flow", key, name, day.isoformat())


def is_sunday(day) -> bool:
    return day.weekday() == 6


def tea_tonight(name, day) -> bool:
    """The evening at the tea house (else at home): the name leans one way, the date decides."""
    return _u(name, day, "tea") < TEA_LEAN[sum(map(ord, name or "")) % 2]


def lunch_out(name, day, away) -> bool:
    """Lunch at the diner (else at home) when the town has one open."""
    return _u(name, day, "lunch") < LUNCH_OUT[0 if away else 1]


def gap(name, day):
    """(start minute, length) of the afternoon gap with nothing planned."""
    slots = range(GAP_FROM, GAP_TO + 1, 15)
    start = slots[int(_u(name, day, "gap-at") * len(slots))]
    return start, GAP_LENGTHS[int(_u(name, day, "gap-len") * len(GAP_LENGTHS))]


def walk_place(name, day, registry):
    """The open-air sector of a Sunday morning walk; None in rain or snow or without one."""
    if almanac.weather_of(day, registry.town)[0] in BAD_WEATHER:
        return None
    outdoors = sorted(s for s in registry.sectors
                      if registry.is_outdoor(s) and not registry.is_private(s))
    return outdoors[int(_u(name, day, "walk") * len(outdoors))] if outdoors else None


def weather_keeps_in(name, now, sector, registry=None) -> str:
    """The weather as a reason to give up going out to an open-air sector: its word
    ("fırtınalı"), or '' to go. Rain or snow put most off (a draw per resident, day and hour),
    a storm everyone. Off-town, indoors or in fine weather ''."""
    registry = registry or places.active()
    if not (now and sector and registry.is_outdoor(sector)):
        return ""
    weather = almanac.weather_of(now.date(), registry.town)[0]
    chance = STAY_IN.get(weather, 0.0)
    if chance and _u(name, now.date(), f"stay-in-{now.hour}") < chance:
        return weather
    if _lit is not None and is_night(now) and fold(sector) not in _lit \
            and _u(name, now.date(), f"dark-{now.hour}") < DARK_STAY:
        return "karanlık"  # "Hava karanlık; Arasta'ya gitmekten vazgeçiyor."
    return ""


def plan_line(scratch) -> str:
    """One short Turkish line for the day-plan prompt; '' without a town or a date. A hint a
    plan may follow or not: shifts, health and goals come first."""
    now = getattr(scratch, "curr_time", None)
    registry = places.active()
    if not now or not registry.sectors:
        return ""
    day, name = now.date(), scratch.name or ""
    start, length = gap(name, day)
    parts = [f"{start // 60:02d}:{start % 60:02d} civarı {length} dk plansız vakit"]
    if tea_tonight(name, day):
        parts.append("akşam yemeğinden sonra kıraathanede çay")
    if is_sunday(day):
        parts.insert(0, "pazar: geç kalkıp ağır ağır kahvaltı")
        out = walk_place(name, day, registry)
        if out:
            parts.append(f"sabah {out} civarında yürüyüş")
    return "GÜNÜN AKIŞI (isteğe bağlı): " + "; ".join(parts) + "."
