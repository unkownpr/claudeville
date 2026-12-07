"""The town's day line: season, weather and a public holiday, from the date alone.

A leaf module (stdlib only). No model call and no randomness: weather is derived from
sha256(town, date), so the same date in the same town gives the same line in every
process and after a save/load (Python's str hash() differs per process, never used here).
Weather comes in spells of 2-4 days: days are grouped into 9-day blocks, each split into
spells of 2, 3 and 4 days in an order the block's hash picks; one draw per spell.
"""

import datetime
import hashlib
import math

WEATHERS = ("açık", "bulutlu", "yağmurlu", "karlı", "rüzgârlı", "sisli")
OWNER_WEATHERS = WEATHERS + ("fırtınalı",)  # the town owner may also send a storm
ROUGH = ("yağmurlu", "karlı", "fırtınalı")  # weather that keeps people in and trade down
FEELS = ("ayaz", "serin", "ılık", "sıcak")
_owner = None  # (weather, feel or None) the owner set from the page; None: the almanac's own
SEASONS = {12: "kış", 1: "kış", 2: "kış", 3: "ilkbahar", 4: "ilkbahar", 5: "ilkbahar",
           6: "yaz", 7: "yaz", 8: "yaz", 9: "sonbahar", 10: "sonbahar", 11: "sonbahar"}
TR_MONTHS = ("Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos",
             "Eylül", "Ekim", "Kasım", "Aralık")

# Fixed-date public days. The religious holidays (Ramazan and Kurban Bayramı) move every
# year by the lunar calendar and need a dated table; they are left out on purpose.
HOLIDAYS = {
    (1, 1): "Yılbaşı",
    (4, 23): "Ulusal Egemenlik ve Çocuk Bayramı",
    (5, 1): "Emek ve Dayanışma Günü",
    (5, 19): "Atatürk'ü Anma, Gençlik ve Spor Bayramı",
    (7, 15): "Demokrasi ve Milli Birlik Günü",
    (8, 30): "Zafer Bayramı",
    (10, 29): "Cumhuriyet Bayramı",
}

# (weather, weight) per season: no snow outside winter.
_WEATHER = {
    "kış": (("açık", 2), ("bulutlu", 3), ("yağmurlu", 2), ("karlı", 3), ("rüzgârlı", 1), ("sisli", 2)),
    "ilkbahar": (("açık", 4), ("bulutlu", 3), ("yağmurlu", 3), ("rüzgârlı", 2), ("sisli", 1)),
    "yaz": (("açık", 8), ("bulutlu", 2), ("yağmurlu", 1), ("rüzgârlı", 2)),
    "sonbahar": (("açık", 3), ("bulutlu", 3), ("yağmurlu", 3), ("rüzgârlı", 2), ("sisli", 2)),
}
# (feel, weight) per month: no heat in winter, no frost in summer.
_FEEL = {
    1: (("ayaz", 3), ("serin", 1)), 2: (("ayaz", 2), ("serin", 2)),
    3: (("serin", 3), ("ılık", 1)), 4: (("serin", 2), ("ılık", 2)),
    5: (("ılık", 3), ("sıcak", 1)), 6: (("ılık", 1), ("sıcak", 3)),
    7: (("sıcak", 1),), 8: (("sıcak", 1),),
    9: (("ılık", 2), ("sıcak", 1), ("serin", 1)), 10: (("serin", 2), ("ılık", 2)),
    11: (("serin", 3), ("ayaz", 1)), 12: (("ayaz", 2), ("serin", 2)),
}
_SPELLS = ((2, 3, 4), (2, 4, 3), (3, 2, 4), (3, 4, 2), (4, 2, 3), (4, 3, 2))


def sun_hours(day: datetime.date) -> tuple[float, float]:
    """(sunrise, sunset) in local clock hours, a cosine over the year for a town near 40°N:
    about 07:30 and 16:45 at the winter solstice, 05:30 and 20:30 at the summer one."""
    winter = math.cos(2 * math.pi * (day.timetuple().tm_yday - 355) / 365.25)  # 1 on Dec 21
    return 6.5 + 1.0 * winter, 18.6 - 1.9 * winter


def _draw(*key) -> float:
    """A stable number in [0, 1) from the key."""
    digest = hashlib.sha256("|".join(str(k) for k in key).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") / 2.0 ** 64


def _pick(options, u):
    point = u * sum(w for _, w in options)
    for name, weight in options:
        point -= weight
        if point < 0:
            return name
    return options[-1][0]


def _spell_start(ordinal: int) -> int:
    """The first day (ordinal) of the weather spell that holds this day."""
    block, offset = divmod(ordinal, 9)
    start = block * 9
    for length in _SPELLS[int(_draw("spell", block) * len(_SPELLS))]:
        if offset < length:
            return start
        start += length
        offset -= length
    return start


def weather_of(day: datetime.date, town: str) -> tuple[str, str]:
    """(weather, feel) of the day: one draw per spell, filtered by the day's own month."""
    spell = _spell_start(day.toordinal())
    weather = _pick(_WEATHER[SEASONS[day.month]], _draw(town, "weather", spell))
    feel = "ayaz" if weather == "karlı" else _pick(_FEEL[day.month], _draw(town, "feel", spell))
    if _owner:  # the owner's weather holds until they change it or give it back
        weather = _owner[0]
        feel = _owner[1] or ("ayaz" if weather == "karlı" else feel)
    return weather, feel


def set_owner_weather(weather=None, feel=None):
    """The town owner's weather over the almanac's; None gives the almanac its own back.
    Module state like places.active(): the owner's desk (outside.py) sets it for its run."""
    global _owner
    _owner = (weather, feel or None) if weather else None


def day_line(day, town: str) -> str:
    """One short Turkish line: 'Bugün hava yağmurlu ve serin, sonbahar.' On a public day the
    day is named instead of the season. The weekday is not here (date_line has it)."""
    if isinstance(day, datetime.datetime):
        day = day.date()
    weather, feel = weather_of(day, town or "")
    holiday = HOLIDAYS.get((day.month, day.day))
    if holiday:
        return f"Bugün {day.day} {TR_MONTHS[day.month - 1]} {holiday}; hava {weather}, {feel}."
    return f"Bugün hava {weather} ve {feel}, {SEASONS[day.month]}."
