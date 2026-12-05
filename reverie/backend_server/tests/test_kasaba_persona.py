"""WP14: persona.py in the Turkish town 'Çınarlı' (no Claude calls).

With places.set_active(<cinarli registry>) the bed, the toilet, private homes, spoken place
words and the fallback day plan work with the town's names; without a registry (the_ville)
nothing changes. Personas are loaded from the generated base storage/base/cinarli_n16.
"""

import datetime
import os
import unittest
from unittest import mock

from maze import Maze
from persona import needs, places
from persona.persona import Persona, town_schedule

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "../../.."))
FRONT = os.path.join(REPO, "environment/frontend_server")
ASSETS = os.path.join(FRONT, "static_dirs/assets")
BASE = os.path.join(FRONT, "storage/base/cinarli_n16")

MONDAY = datetime.datetime(2026, 12, 7, 6, 0)  # weekday 0, the bases' start day
WEDNESDAY = datetime.datetime(2026, 12, 2, 6, 0)  # weekday 2
SUNDAY = datetime.datetime(2026, 12, 6, 6, 0)  # weekday 6


def load(name):
    return Persona(name, os.path.join(BASE, "personas", name))


def names():
    return sorted(os.listdir(os.path.join(BASE, "personas")))


class Town(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.maze = Maze("cinarli")
        cls.registry = places.load(os.path.join(ASSETS, "cinarli"))
        cls.residents = set(needs.RESIDENTS)  # Persona() adds first names to a global
        cls.people = {n: load(n) for n in names()}

    @classmethod
    def tearDownClass(cls):
        needs.RESIDENTS.clear()
        needs.RESIDENTS.update(cls.residents)

    def setUp(self):
        places.set_active(self.registry)

    def tearDown(self):
        places.set_active(None)


class BedAndToilet(Town):
    def test_sixteen_residents(self):
        self.assertEqual(len(self.people), 16)

    def test_every_bed_and_toilet_resolves(self):
        keys = self.maze.address_tiles
        for name, p in self.people.items():
            with self.subTest(name=name):
                s = p.scratch
                bed = f"{s.living_area}:yatak"
                self.assertIn(bed, keys)
                s.curr_tile = sorted(keys[bed])[0]
                s.curr_time = WEDNESDAY
                got = p._nearest_toilet(bed, self.maze)
                self.assertTrue(got.endswith(":tuvalet"), got)
                self.assertIn(got, keys)
                # Someone else's home is no toilet to walk into
                sector = got.split(":")[1]
                own = s.living_area.split(":")[1]
                self.assertTrue(sector == own or not self.registry.is_private(sector), got)

    def test_sleep_address_is_the_town_bed(self):
        s = self.people["Fatma Arslan"].scratch
        s.act_address = None
        self.assertEqual(Persona._bed_address(s), f"{s.living_area}:yatak")

    def test_bedroom_in_sleep_hours_is_in_bed(self):
        p = self.people["Fatma Arslan"]
        s = p.scratch
        s.curr_time = datetime.datetime(2026, 12, 2, 2, 0)
        s.act_description = "odasında duruyor"
        s.act_address = f"{s.living_area}:yatak"
        self.assertTrue(Persona._in_bed(s))
        s.act_address = "Çınarlı:Arslanların dairesi:ana oda:masa"
        self.assertTrue(Persona._in_bed(s))
        s.act_address = "Çınarlı:Gül Lokanta:salon:masa"
        self.assertFalse(Persona._in_bed(s))

    def test_toilet_hold_and_note_know_the_town_toilet(self):
        p = self.people["Fatma Arslan"]
        other = self.people["Recep Şen"]
        other.scratch.act_address = "Çınarlı:Şenlerin dairesi:banyo:tuvalet"
        other.scratch.act_description = "banyoda"
        self.assertTrue(p._toilet_note("Recep Şen", {"Recep Şen": other}, note=False))
        other.scratch.act_address = "Çınarlı:Şenlerin dairesi:ana oda:yatak"
        other.scratch.act_description = "kitap okuyor"
        self.assertFalse(p._toilet_note("Recep Şen", {"Recep Şen": other}, note=False))


class SpokenPlaces(Town):
    def says(self, who, text, address):
        p = self.people[who]
        s = p.scratch
        keys = self.maze.address_tiles
        s.curr_tile = sorted(keys[address])[0]
        s.curr_time = WEDNESDAY.replace(hour=15)
        return p._said_destination(text, address, self.maze)

    def test_bakery_word_goes_to_the_bakery(self):
        got = self.says("Recep Şen", "fırına gidiyor", "Çınarlı:Şen Bakkal:bakkal dükkânı")
        self.assertEqual(got.split(":")[:2], ["Çınarlı", "Has Fırın"])

    def test_dative_alias_and_home_words(self):
        got = self.says("Recep Şen", "kıraathaneye yürüyor",
                        "Çınarlı:Şen Bakkal:bakkal dükkânı")
        self.assertEqual(got.split(":")[1], "Çınaraltı Kıraathane")
        got = self.says("Recep Şen", "eve doğru yürüyor", "Çınarlı:Şen Bakkal:bakkal dükkânı")
        self.assertEqual(got, self.people["Recep Şen"].scratch.living_area)

    def test_standing_in_the_named_place_stays(self):
        addr = "Çınarlı:Has Fırın:fırın salonu"
        if addr not in self.maze.address_tiles:
            addr = next(a for a in self.maze.address_tiles if a.startswith("Çınarlı:Has Fırın:"))
        self.assertEqual(self.says("Recep Şen", "fırına gidiyor", addr), addr)


def minute_texts(schedule):
    out = []
    for text, minutes in schedule:
        out += [text] * minutes
    return out


class FallbackDay(Town):
    def plan(self, who, when):
        p = self.people[who]
        p.scratch.curr_time = when
        return p, town_schedule(p.scratch)

    def test_covers_exactly_one_day(self):
        for name in self.people:
            for when in (WEDNESDAY, SUNDAY):
                with self.subTest(name=name, day=when.weekday()):
                    _, schedule = self.plan(name, when)
                    self.assertEqual(sum(m for _, m in schedule), 1440)
                    self.assertTrue(all(m > 0 and isinstance(t, str) for t, m in schedule))
                    self.assertIn("uyku", schedule[0][0])
                    self.assertIn("uyku", schedule[-1][0])

    def test_shift_minutes_are_at_the_shift_sector(self):
        worked = 0
        for name, p in self.people.items():
            # R2b: shop shifts are Monday-Saturday now, so the start day (Monday) is covered too
            for when in (MONDAY, WEDNESDAY, SUNDAY):
                _, schedule = self.plan(name, when)
                texts = minute_texts(schedule)
                for shift in p.scratch.job.get("shifts") or []:
                    if when.weekday() not in shift["days"]:
                        continue
                    h1, m1 = map(int, shift["from"].split(":"))
                    h2, m2 = map(int, shift["to"].split(":"))
                    for minute in range(h1 * 60 + m1, h2 * 60 + m2):
                        with self.subTest(name=name, day=when.weekday(), minute=minute):
                            self.assertIn(shift["at"], texts[minute])
                    worked += 1
        self.assertGreater(worked, 20)

    def test_wake_prep_at_home_and_sleep_in_bed(self):
        for name, p in self.people.items():
            _, schedule = self.plan(name, WEDNESDAY)
            first = next(t for t, _ in schedule if "uyku" not in t)
            with self.subTest(name=name):
                self.assertIn("evde", first)
                self.assertIn("hazırlan", first)
                late = minute_texts(schedule)[23 * 60 + 45]
                self.assertTrue("uyku" in late or "yatma" in late, late)

    def test_errand_is_in_the_plan_at_its_shop(self):
        expect = {
            "Recep Şen": "Has Fırın", "Fatma Arslan": "Has Fırın",
            "Burak Yıldırım": "Şen Bakkal", "Hatice Koç": "Ak Eczane",
            "Nermin Şahin": "Gül Lokanta", "Kadir Öztürk": "Çınaraltı Kıraathane",
            "Müzeyyen Doğan": "Öz Nalbur", "Sinan Doğan": "Has Fırın",
        }
        for name, p in self.people.items():
            _, schedule = self.plan(name, WEDNESDAY)
            texts = [t for t, _ in schedule]
            with self.subTest(name=name):
                self.assertTrue(any("uğray" in t for t in texts), texts)
        for name, shop in expect.items():
            _, schedule = self.plan(name, WEDNESDAY)
            with self.subTest(name=name, shop=shop):
                self.assertTrue(any("uğray" in t and shop in t for t, _ in schedule))

    def test_errand_stays_on_a_day_off(self):
        _, schedule = self.plan("Hasan Yılmaz", datetime.datetime(2026, 11, 30, 6))  # Monday
        self.assertTrue(any("uğray" in t and "Şen Bakkal" in t for t, _ in schedule))

    def test_retired_resident_has_a_day(self):
        _, schedule = self.plan("Halil Korkmaz", WEDNESDAY)
        self.assertTrue(any("Has Fırın" in t for t, _ in schedule))

    def test_fallback_is_what_a_failed_plan_sets(self):
        p = self.people["Recep Şen"]
        p.scratch.curr_time = WEDNESDAY
        p.scratch.f_daily_schedule = []
        p._set_default_schedule()
        self.assertEqual(p.scratch.f_daily_schedule, town_schedule(p.scratch))
        self.assertEqual(p.scratch.f_daily_schedule_hourly_org, p.scratch.f_daily_schedule)
        self.assertTrue(p.scratch.daily_req)  # the errand is kept

    def test_errand_survives_a_model_plan(self):
        import asyncio
        from types import SimpleNamespace
        p = self.people["Recep Şen"]
        p.scratch.curr_time = WEDNESDAY
        p.a_mem = mock.Mock()
        errand = p.scratch.daily_req[0]
        plan = SimpleNamespace(parse_errors=[], wake_up_hour=6, daily_goals=["dükkânı aç"],
                               schedule=[["çalışma", 1440]])
        p.unified_client = mock.Mock()
        p.unified_client.last_error = None
        p.unified_client.plan_day = mock.AsyncMock(return_value=plan)
        asyncio.run(p._handle_new_day("New day"))
        self.assertIn(errand, p.scratch.daily_req)
        self.assertIn("dükkânı aç", p.scratch.daily_req)

    def test_empty_model_plan_falls_back(self):
        import asyncio
        from types import SimpleNamespace
        p = self.people["Recep Şen"]
        p.scratch.curr_time = WEDNESDAY
        p.a_mem = mock.Mock()
        plan = SimpleNamespace(parse_errors=[], wake_up_hour=6, daily_goals=[], schedule=[])
        p.unified_client = mock.Mock()
        p.unified_client.last_error = None
        p.unified_client.plan_day = mock.AsyncMock(return_value=plan)
        asyncio.run(p._handle_new_day("New day"))
        self.assertEqual(p.scratch.f_daily_schedule, town_schedule(p.scratch))


class TheVilleUnchanged(unittest.TestCase):
    def test_no_registry_no_shifts_is_the_old_default(self):
        places.set_active(None)
        p = Persona.__new__(Persona)
        from persona.memory_structures.scratch import Scratch
        p.scratch = Scratch(os.path.join("/nonexistent", "scratch.json"))
        p.scratch.curr_time = WEDNESDAY
        self.assertIsNone(town_schedule(p.scratch))
        p._set_default_schedule()
        self.assertEqual(p.scratch.f_daily_schedule[0], ["uyku", 420])
        self.assertEqual(sum(m for _, m in p.scratch.f_daily_schedule), 1440)
        self.assertEqual(p.scratch.daily_req, [])
        self.assertEqual(Persona._bed_address(p.scratch), "")

    def test_the_ville_bed_stays_bed(self):
        places.set_active(None)
        from types import SimpleNamespace
        s = SimpleNamespace(living_area="the Ville:Isabella Rodriguez's apartment:main room")
        self.assertEqual(Persona._bed_address(s), f"{s.living_area}:bed")


if __name__ == "__main__":
    unittest.main()
