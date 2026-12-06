"""Work, hours and shops as the persona meets them: the late-for-shift line, which shops
are shut, the shut door and a public holiday. No model call, no randomness: everything is
read from the clock, the shifts (money) and the date (almanac). The one test of a shop's
being open is money.shop_open; this module only tells and acts on it.
"""

import datetime

from persona import almanac, dayflow, health, money, places
from persona.turkce import dative, fold

LATE_AFTER_MIN = 10  # a shift this old with its worker elsewhere is told as late
SOON_MIN = 120  # a shut shop is told only when it opens within this, or its owner is late
SHOWN_SHOPS = 3
_MICRO = datetime.timedelta(microseconds=1)


def _sector(address):
    parts = (address or "").split(":")
    return parts[1] if len(parts) > 1 else ""


def late_minutes(scratch) -> tuple[str, int]:
    """(sector, minutes) of the shift under way whose place the resident is not at; ("", 0)
    when none or within LATE_AFTER_MIN. Walking there (its address) is not late."""
    now = getattr(scratch, "curr_time", None)
    job = getattr(scratch, "job", None) or {}
    here = fold(_sector(getattr(scratch, "act_address", None)))
    if not now or not job.get("shifts") or health.stays_home(scratch):
        return "", 0  # too ill to leave the house is no lateness
    for at in dict.fromkeys(s.get("at") or "" for s in job["shifts"]):
        for w_from, _, _ in money._shift_windows(job, at, now, now + _MICRO):
            late = int((now - w_from).total_seconds() // 60)
            if w_from <= now and late >= LATE_AFTER_MIN and here != fold(at):
                return at, late
    return "", 0


def shift_lines(scratch) -> list[str]:
    """ "Vardiyan Has Fırın'da 40 dk önce başladı; sen hâlâ orada değilsin." Names the
    state; what to do about it is the resident's call."""
    from persona.persona import _locative  # persona.persona imports the prompt module

    at, late = late_minutes(scratch)
    if not at:
        return []
    return [f"Vardiyan {_locative(at)} {late} dk önce başladı; sen hâlâ orada değilsin."]


def closed_shops(town, now, skip=()) -> list[tuple[str, str]]:
    """[(shop, note)] of the registry's owned shops shut now, as money.shop_closed_note
    words it: only those that open soon, or whose owner is late."""
    out = []
    for name in places.active().sectors:
        if not _sells(name) or name in skip:
            continue
        note = money.shop_closed_note(name, now) if money.shop_open(town, name, now) is False else ""
        if not note:
            continue
        if note[:2].isdigit():  # "08:00'de açılır": today only, and soon
            opens = datetime.datetime.combine(now.date(), datetime.time.fromisoformat(note[:5]))
            if opens - now > datetime.timedelta(minutes=SOON_MIN):
                continue
        elif note not in ("sahibi henüz gelmedi", "sahibi hasta"):
            continue
        out.append((name, note))
    return out


def closed_shop_lines(scratch) -> list[str]:
    """ "Şu an kapalı: Şen Bakkal (08:00'de açılır)." for the shops about to open, else []."""
    now = getattr(scratch, "curr_time", None)
    town = places.active().town
    if not town or not now:
        return []
    mine = set(getattr(scratch, "job", None) and scratch.job.get("owns") or [])
    shut = closed_shops(town, now, mine)[:SHOWN_SHOPS]
    if not shut:
        return []
    return ["Şu an kapalı: " + "; ".join(f"{name} ({note})" for name, note in shut) + "."]


def _sells(sector):
    """A place that sells over a counter or a table: a shop, an eatery, the coffee house."""
    reg = places.active()
    return bool(reg.is_shop(sector) or reg.is_food(sector))


def _sick_owner(sector):
    seen = money._people.get(money._owner_of(sector))
    return bool(seen is not None and health.stays_home(seen))


def closed_door(scratch, address, description):
    """(address, description) of a step that heads for a shut shop: the resident stays where
    they are and the caption says why. The owner and a shift's staff are let in; so is
    anyone already inside; so is whoever goes to open a sick owner's shop for them. A place that
    sells is a shop, an eatery or the coffee house (a shut one sells nothing: money.may_eat).
    Shops with no owner or no hours are open (money.shop_open)."""
    reg = places.active()
    now = getattr(scratch, "curr_time", None)
    sector = _sector(address)
    here = getattr(scratch, "act_address", None) or ""
    if not (reg.town and now and here and sector and _sells(sector)
            and fold(sector) != fold(_sector(here))
            and money._owner_of(sector) not in (None, scratch.name)
            and not money._on_shift(scratch, sector)
            and not (money.stand_in_text(description) and _sick_owner(sector))
            and not money.shop_open(reg.town, sector, now)):
        return _weather_door(scratch, address, description, here, sector, now)
    return here, f"{sector} şu an kapalı ({money.shop_closed_note(sector, now)}); gitmekten vazgeçiyor."


def _weather_door(scratch, address, description, here, sector, now):
    """A step out to an open-air place in rain, snow or a storm (dayflow.weather_keeps_in): the
    resident stays where they are. A shift there and anyone already there go on."""
    if not (here and sector and now) or fold(sector) == fold(_sector(here)) \
            or money._on_shift(scratch, sector):
        return address, description
    weather = dayflow.weather_keeps_in(scratch.name or "", now, sector)
    if not weather:
        return address, description
    return here, f"Hava {weather}; {dative(sector)} gitmekten vazgeçiyor."


def holiday_line(scratch) -> str:
    """ "Bugün resmî tatil (Yılbaşı): okul ve resmî kurumlar kapalı, esnaf açık; vardiyan yok."
    on a public day. What is open is the town file's `holiday_open` (money._shift_windows)."""
    now = getattr(scratch, "curr_time", None)
    name = almanac.HOLIDAYS.get((now.month, now.day)) if now else None
    if not name:
        return ""
    reg = places.active()
    text = f"Bugün resmî tatil ({name}): "
    job = getattr(scratch, "job", None) or {}
    ats = list(dict.fromkeys(x.get("at") or "" for x in job.get("shifts") or []))
    if not any(reg.holiday_open(n) for n in reg.sectors):
        return text + "vardiya yok, dükkânlar kapalı."
    text += "okul ve resmî kurumlar kapalı, esnaf açık"
    day0 = datetime.datetime.combine(now.date(), datetime.time())
    if health.stays_home(scratch):
        pass  # the body's line already says they cannot go to work
    elif any(money._shift_windows(job, at, day0, day0 + datetime.timedelta(days=1)) for at in ats):
        text += "; vardiyan sürüyor"
    elif any(not reg.holiday_open(at) for at in ats):
        text += "; vardiya yok"
    return text + "."


def bad_weather(now, town) -> bool:
    """Rain, snow or a storm today (the town's almanac or its owner); False off-town."""
    return bool(town and now and almanac.weather_of(now.date(), town)[0] in almanac.ROUGH)
