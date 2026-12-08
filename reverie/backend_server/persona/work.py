"""Work, hours and shops as the persona meets them: the late-for-shift line, which shops
are shut, the shut door and a public holiday. No model call, no randomness: everything is
read from the clock, the shifts (money) and the date (almanac). The one test of a shop's
being open is money.shop_open; this module only tells and acts on it.
"""

import datetime
import re

from persona import almanac, dayflow, health, money, places, visitor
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
    return here, f"{sector} kapalı olduğundan olduğu yerde kalıyor."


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


def _works_at(scratch, sector) -> bool:
    """The resident owns the place or has a shift there."""
    job = getattr(scratch, "job", None) or {}
    want = fold(sector or "")
    return bool(want) and (any(fold(o) == want for o in job.get("owns") or [])
                           or any(fold(x.get("at") or "") == want for x in job.get("shifts") or []))


def _home(scratch) -> str:
    """Folded sector of the resident's home ("Yılmazların evi" or "Çınarlı:Yılmazların evi:...")."""
    parts = (getattr(scratch, "living_area", None) or "").split(":")
    return fold(parts[1] if len(parts) > 1 else parts[0])


def visitor_customer(scratch):
    """The visitor (the player) as this resident names them, when they stand here and talk
    (the body channel; their lines wait or are being answered); None otherwise. A message
    from an unknown number or an unseen voice is nobody in the shop."""
    if not (getattr(scratch, "player_inbox", None) or getattr(scratch, "player_heard", None)) \
            or visitor.channel(scratch) != visitor.BODY:
        return None
    return visitor.speaker(scratch, visitor.VISITOR)


def shop_state(scratch, here, lookup):
    """(sector, customers) while the resident stands in a place that sells and works there:
    `here` are the others awake in that building, `lookup(name)` their scratch (None: unknown,
    taken as a customer); the visitor talking to them is a customer too (visitor_customer).
    Co-workers and people of the same household are no customers. None anywhere else."""
    sector = _sector(getattr(scratch, "act_address", None))
    if not sector or not _sells(sector) or not _works_at(scratch, sector):
        return None
    home = _home(scratch)
    customers = []
    for name in here or ():
        other = lookup(name)
        if other is not None and (_works_at(other, sector) or (home and home == _home(other))):
            continue
        customers.append(name)
    guest = visitor_customer(scratch)
    return sector, (customers + [guest] if guest else customers)


# The caption serves customers (greets, sells, hands over) in a shop nobody is in. Waiting for
# them or getting ready for them stays: "müşteri bekliyor", "müşterilere sunmak için düzenliyor".
_CUSTOMER_RE = re.compile(r"musteri")
# the serving verb forms only: "verileri", "satırları" are no serving
_SERVING_RE = re.compile(r"karsil|\bsun|uzat|servis|tanit|agirla|hizmet|ilgilen"
                         r"|\bver(?:iyor|ir|di|me|ip|erek|ecek)|\bsat(?:iyor|ar|ti|ma|ip|acak)")
_NOT_YET_RE = re.compile(r"bekl|\bicin\b|hazirla|gelmesi|gelecek|diye")
ALONE_CAPTION = "müşteri gelmesini bekleyerek kendi işine bakıyor"


def empty_shop_caption(description):
    """`description` with the customers it serves taken out, when it serves any; the whole
    caption is swapped for ALONE_CAPTION (a clause cannot be cut out of free Turkish safely)."""
    low = fold(description or "")
    if _CUSTOMER_RE.search(low) and _SERVING_RE.search(low) and not _NOT_YET_RE.search(low):
        return ALONE_CAPTION
    return description
