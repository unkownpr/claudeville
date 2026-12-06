"""Word of mouth (W8d): an event at a place reaches the town by distance, not all at once.

A leaf module, pure: no model call, no randomness, no I/O. Those standing in the event's place
when it starts SEE it. Everyone else HEARS it later, the nearer the sooner, from the nearest
resident who knew before them (or from the town at large when nobody did). The Desk
(outside.py) keeps the plan on the event and turns it into each resident's town_news line;
belief.label gives the "X'ten duydun, ..." wording.
"""

import datetime

BASE_MIN = 2         # minutes before the first word of mouth lands
TILES_PER_MIN = 6    # how far news walks in a minute (about a walking pace)
KINDS = {            # event kind -> (limbic event word, valence, intensity, summary)
    "tehlike": ("fear", -0.5, 0.55, "Kasabada tehlikeli bir şey oldu"),
    "kutlama": ("joy", 0.5, 0.5, "Kasabada güzel bir şey kutlanıyor"),
    "kötü haber": ("sadness", -0.45, 0.5, "Kasabada kötü bir haber var"),
}
# The owner's weather change as news (outside.py): weather -> (news text, seed as in KINDS or None)
WEATHER_NEWS = {
    "açık": ("Hava açtı", ("pleasure", 0.25, 0.25, "Hava açtı")),
    "bulutlu": ("Hava bulutlandı", None),
    "yağmurlu": ("Yağmur başladı", ("annoyance", -0.25, 0.3, "Yağmur başladı")),
    "karlı": ("Kar yağmaya başladı", ("joy", 0.3, 0.3, "Kar yağıyor")),
    "rüzgârlı": ("Rüzgâr çıktı", None),
    "sisli": ("Sis çöktü", None),
    "fırtınalı": ("Fırtına çıktı", ("fear", -0.45, 0.45, "Fırtına çıktı")),
}
# The owner's power cut (outside.py): on -> (news text, seed as in KINDS)
POWER_NEWS = {
    False: ("Elektrikler kesildi", ("fear", -0.3, 0.35, "Elektrikler kesildi")),
    True: ("Elektrikler geldi", ("relief", 0.25, 0.25, "Elektrikler geldi")),
}
HEARD_FACTOR = 0.7   # a feeling from hearsay is weaker than one from the sight


def _dist(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def plan(start, tiles, where, in_place):
    """{name: (when, seen, teller)}: when each resident learns of the event, whether they saw
    it, and who told them (None: they saw it, or heard it from no resident).

    start: when the event begins; tiles: the place's tiles; where: name -> (x, y);
    in_place: the names standing in the place at `start`."""
    out = {n: (start, True, None) for n in in_place if n in where}
    rest = sorted((min(_dist(where[n], t) for t in tiles), n) for n in where if n not in out)
    for dist, name in rest:
        when = start + datetime.timedelta(minutes=BASE_MIN + dist // TILES_PER_MIN)
        knew = [(_dist(where[name], where[w]), w) for w, (t, _, _) in out.items() if t < when]
        out[name] = (when, False, min(knew)[1] if knew else None)
    return out
