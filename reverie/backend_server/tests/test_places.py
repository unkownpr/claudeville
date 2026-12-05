"""persona/places.py: the place registry (WP07)."""

import json
import os
import tempfile
import unittest

from persona import places

DATA = {
    "town": "Çınarlı",
    "sectors": {
        "Çınaraltı Kıraathane": {"shop": False, "food": True, "service": "counter",
                                 "prices": {"drink": 15, "meal": 70},
                                 "aliases": ["kıraathane", "kahvehane", "çay ocağı"]},
        "Bakkal Hasan": {"shop": True, "aliases": ["bakkal"], "private": False},
        "Yurt": {"private": True, "aliases": ["yurt", "yurdum"]},
    },
    "arenas": {"Yurt:oda": {"bedroom": True, "wc": False}},
    "objects": {"bed": "yatak", "toilet": "tuvalet"},
}


class RegistryTest(unittest.TestCase):
    def setUp(self):
        self.reg = places.Registry(DATA)

    def test_predicates_on_known_sectors(self):
        r = self.reg
        self.assertIs(r.is_food("Çınaraltı Kıraathane"), True)
        self.assertIs(r.is_shop("Çınaraltı Kıraathane"), False)
        self.assertIs(r.is_shop("Bakkal Hasan"), True)
        self.assertIs(r.is_private("Yurt"), True)
        self.assertIs(r.is_private("Bakkal Hasan"), False)
        self.assertEqual(r.service("Çınaraltı Kıraathane"), "counter")
        self.assertIsNone(r.service("Bakkal Hasan"))
        self.assertEqual(r.price("Çınaraltı Kıraathane", "drink"), 15)
        self.assertIsNone(r.price("Çınaraltı Kıraathane", "snack"))
        self.assertEqual(r.aliases("Yurt"), ["yurt", "yurdum"])
        self.assertEqual((r.bed_object(), r.toilet_object()), ("yatak", "tuvalet"))

    def test_lookup_ignores_case_and_diacritics(self):
        self.assertIs(self.reg.is_shop("bakkal hasan"), True)
        self.assertIs(self.reg.is_food("CINARALTI KIRAATHANE"), True)

    def test_unknown_names_answer_none(self):
        r = self.reg
        for name in ("Hobbs Cafe", "", None):
            self.assertIsNone(r.is_private(name))
            self.assertIsNone(r.is_shop(name))
            self.assertIsNone(r.is_food(name))
            self.assertIsNone(r.service(name))
            self.assertIsNone(r.price(name, "meal"))
            self.assertEqual(r.aliases(name), [])

    def test_empty_registry(self):
        r = places.Registry()
        self.assertIsNone(r.is_shop("Bakkal Hasan"))
        self.assertIsNone(r.bed_object())
        self.assertIsNone(r.match_place("kıraathane"))

    def test_match_place(self):
        r = self.reg
        self.assertEqual(r.match_place("Kiraathaneye gidiyor"), "Çınaraltı Kıraathane")
        self.assertEqual(r.match_place("KAHVEHANEDE çay içiyor"), "Çınaraltı Kıraathane")
        self.assertEqual(r.match_place("çay ocağına uğruyor"), "Çınaraltı Kıraathane")
        self.assertEqual(r.match_place("bakkala gidip ekmek alıyor"), "Bakkal Hasan")
        self.assertEqual(r.match_place("Çınaraltı Kıraathane'de oturuyor"),
                         "Çınaraltı Kıraathane")
        self.assertIsNone(r.match_place("parkta yürüyor"))
        self.assertIsNone(r.match_place("ayakkabıcıya bakıyor"))  # "bakkal" is not inside


class LoadTest(unittest.TestCase):
    def test_load_from_maze_dir_and_path(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "matrix"))
            path = os.path.join(d, "matrix", "places.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(DATA, f, ensure_ascii=False)
            for src in (d, path):
                reg = places.load(src)
                self.assertEqual(reg.town, "Çınarlı")
                self.assertIs(reg.is_shop("Bakkal Hasan"), True)

    def test_missing_file_is_an_empty_registry(self):
        with tempfile.TemporaryDirectory() as d:
            reg = places.load(d)
            self.assertEqual(reg.sectors, {})
            self.assertIsNone(reg.is_shop("Bakkal Hasan"))
            self.assertEqual(places.load(os.path.join(d, "yok.json")).sectors, {})

    def test_active_registry_defaults_empty_and_resets(self):
        self.assertEqual(places.active().sectors, {})
        places.set_active(places.Registry(DATA))
        self.addCleanup(places.set_active, None)
        self.assertIs(places.active().is_shop("Bakkal Hasan"), True)
        places.set_active(None)
        self.assertEqual(places.active().sectors, {})


if __name__ == "__main__":
    unittest.main()
