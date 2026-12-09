"""Place registry: what the town's sectors are, read from <maze>/matrix/places.json.

A leaf module (it imports only turkce). Every predicate answers per sector name and
returns None for a name the registry does not know, so the caller falls back to its own
legacy regex and a name outside the registry behaves exactly as it did before. The
default active registry is empty: nothing changes until a town's registry is set.

places.json: {town, sectors: {name: {private, shop, food, service: 'counter'|'table',
prices: {meal, snack, drink, purchase}, aliases: [], travel: [], outdoor,
holiday_open, shared}},
arenas: {'sector:arena': {bedroom, wc}}, objects: {bed, toilet}}

shared: a building whose rooms are separate households (a dorm); household() keys it per room.
"""

import json
import os
import re

from persona.turkce import fold


class Registry:
    def __init__(self, data=None):
        data = data or {}
        self.town = data.get("town", "")
        self.sectors = data.get("sectors") or {}
        self.arenas = data.get("arenas") or {}
        self.objects = data.get("objects") or {}
        self._by_fold = {fold(name): name for name in self.sectors}
        # Longest alias first, so "kıraathane bahçesi" wins over "kıraathane"
        pairs = [(fold(a), name) for name, s in self.sectors.items()
                 for a in [name] + list(s.get("aliases") or [])]
        self._aliases = sorted(set(pairs), key=lambda p: -len(p[0]))

    def _sector(self, sector):
        name = self._by_fold.get(fold(sector))
        return self.sectors[name] if name is not None else None

    def _flag(self, sector, key):
        found = self._sector(sector)
        return None if found is None else bool(found.get(key))

    def is_private(self, sector):
        return self._flag(sector, "private")

    def is_shop(self, sector):
        return self._flag(sector, "shop")

    def is_shared(self, sector):
        return self._flag(sector, "shared")

    def is_outdoor(self, sector):
        return self._flag(sector, "outdoor")

    def is_food(self, sector):
        return self._flag(sector, "food")

    def holiday_open(self, sector):
        """The place keeps its shifts and its door open on a public holiday (a tradesman's shop).
        False for a school, an office and for a name or a flag the town file does not give."""
        return bool(self._flag(sector, "holiday_open"))

    def service(self, sector):
        found = self._sector(sector)
        return None if found is None else found.get("service")

    def price(self, sector, kind):
        found = self._sector(sector)
        return None if found is None else (found.get("prices") or {}).get(kind)

    def aliases(self, sector):
        found = self._sector(sector)
        return list(found.get("aliases") or []) if found else []

    def bed_object(self):
        return self.objects.get("bed")

    def toilet_object(self):
        return self.objects.get("toilet")

    def match_place(self, text):
        """The sector a spoken text names (name or alias, folded, so "kiraathaneye" and
        "Kıraathane'ye" both match), or None. Case suffixes follow the alias."""
        spoken = fold(text)
        for alias, name in self._aliases:
            if alias and re.search(rf"(?<!\w){re.escape(alias)}", spoken):
                return name
        return None


def load(maze_dir_or_path):
    """The registry of a maze: a places.json path, or a maze directory holding
    matrix/places.json. A missing file is an empty registry."""
    path = str(maze_dir_or_path)
    if os.path.isdir(path):
        path = os.path.join(path, "matrix", "places.json")
    if not os.path.isfile(path):
        return Registry()
    with open(path, encoding="utf-8") as f:
        return Registry(json.load(f))


_active = Registry()


def set_active(registry):
    global _active
    _active = registry if registry is not None else Registry()


def active():
    return _active


def household(living_area):
    """The household key of a living_area ("world:sector:arena" or a bare sector): its sector,
    or "sector:arena" when the registry says the sector is shared (dorm rooms). '' when none."""
    parts = str(living_area or "").split(":")
    sector = parts[1] if len(parts) > 1 else parts[0]
    if len(parts) > 2 and _active.is_shared(sector):
        return f"{sector}:{parts[2]}"
    return sector
