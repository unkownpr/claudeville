"""Live run 2026-12-09 (Çınarlı, 16 residents, Gemma-4 12B): at 13:58 11 of 16 sat at
bladder 100, Hasan "used the toilet" three times without relief. No real model calls.

A. Relief: every toilet line of the run relieves once one stands in the toilet; Hasan's
   did not because Yusuf stood on the one-tile corridor to it (persona path), so he never
   arrived (on_site False). Pinned here so a regex change cannot break it.
B. A critical need asked once at the CRITICAL crossing and never again, and the prompt
   named it only in an English tier.
"""

import datetime
import json
import unittest
from pathlib import Path
from types import SimpleNamespace as N
from unittest import mock

from maze import Maze
from persona import money, needs, persist, places
from persona.memory_structures.scratch import Scratch
from persona.prompt_template import claude_structure as cs
from tests.test_emotions_money_needs import FreshMinds
from tests.test_persona import make_persona

ROOT = Path(__file__).resolve().parents[3]
MIN = datetime.timedelta(minutes=1)
T = datetime.datetime(2026, 12, 7, 10, 41)
BAKERY_WC = "Çınarlı:Has Fırın:fırın tuvaleti:tuvalet"
LIBRARY_WC = "Çınarlı:Çınarlı Okulu:kütüphane:tuvalet"
COUNTER = "Çınarlı:Has Fırın:fırın salonu:fırın tezgâhı"


class Cinarli(unittest.TestCase):
    def setUp(self):
        saved = places.active()
        places.set_active(places.load(ROOT / "environment/frontend_server/static_dirs/assets/cinarli"))
        self.addCleanup(places.set_active, saved)


def resident(act, address, bladder=80.0, hunger=20.0, at=T, **kw):
    s = N(curr_time=at, needs_time=at, act_description=act, act_address=address,
          needs={"hunger": hunger, "fatigue": 40.0, "bladder": bladder}, needs_alerted=set(),
          planned_path=[], on_site=True, relief_hold=None, temperament={}, last_meal=None)
    for key, value in kw.items():
        setattr(s, key, value)
    return s


def after(s, minutes, act=None):
    if act is not None:
        s.act_description = act
    s.curr_time += minutes * MIN
    needs.update(s)
    return s.needs["bladder"]


class ToiletLinesOfTheRunTest(Cinarli):
    """A: the run's own lines empty the bladder in 5 minutes on site."""

    LINES = (("fırın tuvaletinde işini hallediyor", BAKERY_WC, 80.9),      # Hasan 2047
             ("fırın tuvaletine girip işini hallediyor", BAKERY_WC, 83.2),  # Hasan 2118
             ("tuvaleti kullanıyor", BAKERY_WC, 84.7),                      # Hasan 2249
             ("tuvaleti kullanıyor", LIBRARY_WC, 66.5),                     # Selin 2121
             ("tuvalete gidip işini hallediyor", BAKERY_WC, 89.6),          # Buse 3036
             ("fırın tuvaletine gidip işini hallediyor", BAKERY_WC, 92.9))  # Buse 3130

    def test_on_site_they_relieve(self):
        for act, address, level in self.LINES:
            s = resident(act, address, bladder=level)
            self.assertEqual(after(s, 5), 0.0, act)

    def test_buse_done_in_the_toilet_relieves_under_the_hold(self):
        # 3135 "işini hallediyor" carries no toilet word: the arrival's hold drains it
        s = resident("işini hallediyor", BAKERY_WC, bladder=90.0)
        s.relief_hold = ("bladder", T + 10 * MIN, "tuvalete gidip işini hallediyor", BAKERY_WC)
        self.assertEqual(after(s, 5), 0.0)

    def test_hasan_walled_in_is_not_relieved(self):
        # 2047-2236 he stood at [77,19], Yusuf on [76,19], the only way in: never arrived
        s = resident("fırın tuvaletinde işini hallediyor", BAKERY_WC, bladder=80.9,
                     on_site=False)
        self.assertGreater(after(s, 5), 80.9)

    def test_washing_hands_is_still_no_relief(self):
        # Selin 2120: the next action "tuvaleti kullanıyor" relieved her (2121 -> 2139: 66 -> 6)
        s = resident("tuvalete gidip ellerini yıkıyor", LIBRARY_WC, bladder=66.2)
        self.assertGreater(after(s, 1), 66.2)


class CriticalNeedAsksAgainTest(Cinarli):
    """B: Yusuf at the counter, bladder 100 from 11:00, hunger >= 85 for 254 minutes."""

    def yusuf(self, bladder=100.0, hunger=20.0, act="fırın salonundaki tezgâhı toparlıyor"):
        return resident(act, COUNTER, bladder=bladder, hunger=hunger)

    def test_bladder_asks_again_every_half_hour(self):
        s = self.yusuf()
        self.assertTrue(needs.urgent(s))  # the crossing
        s.curr_time += 10 * MIN
        self.assertFalse(needs.urgent(s))
        s.curr_time += 21 * MIN
        self.assertTrue(needs.urgent(s), "31 minutes at 100 and still working")
        self.assertFalse(needs.urgent(s))

    def test_hunger_asks_again_every_hour(self):
        s = self.yusuf(bladder=10.0, hunger=90.0)
        self.assertTrue(needs.urgent(s))
        s.curr_time += 31 * MIN
        self.assertFalse(needs.urgent(s))
        s.curr_time += 30 * MIN
        self.assertTrue(needs.urgent(s))

    def test_not_again_on_the_way_or_in_the_toilet(self):
        s = self.yusuf()
        self.assertTrue(needs.urgent(s))
        s.curr_time += 40 * MIN
        s.act_description, s.act_address = "fırın tuvaletine doğru yürüyor", BAKERY_WC
        s.planned_path = [(74, 20)]
        self.assertFalse(needs.urgent(s))
        s.planned_path = []
        s.act_description = needs.TOILET_ACTION
        self.assertFalse(needs.urgent(s))

    def test_not_again_while_eating(self):
        s = self.yusuf(bladder=10.0, hunger=90.0)
        self.assertTrue(needs.urgent(s))
        s.curr_time += 70 * MIN
        s.act_description = "sıcak simidi ağzına atıp yiyor"
        self.assertFalse(needs.urgent(s))

    def test_not_again_asleep(self):
        s = self.yusuf()
        s.needs_alerted.add("bladder")
        s.needs_asked_at = {"bladder": T - 60 * MIN}
        s.act_description = "yatakta uyuyor"
        self.assertFalse(needs.urgent(s))

    def test_a_save_without_the_stamp_waits_a_round(self):
        s = self.yusuf()
        s.needs_alerted.add("bladder")  # persisted; needs_asked_at is not
        self.assertFalse(needs.urgent(s))
        s.curr_time += 31 * MIN
        self.assertTrue(needs.urgent(s))


class CriticalNeedNamedTest(FreshMinds, Cinarli):
    """B: YOUR BODY names a critical bladder and hunger in Turkish, not while seeing to it."""

    def setUp(self):
        FreshMinds.setUp(self)
        Cinarli.setUp(self)

    def body_line(self, act, address=COUNTER, **level):
        p = make_persona("Yusuf Korkmaz")
        s = p.scratch
        s.curr_time, s.act_description, s.act_address = T, act, address
        s.needs = {"hunger": 20.0, "fatigue": 40.0, "bladder": 10.0, **level}
        with mock.patch.object(cs.needs, "update"), mock.patch.object(money, "update"):
            text = cs.build_step_prompt(p, [], [], {})
        return next(x for x in text.splitlines() if x.startswith("YOUR BODY"))

    def test_bladder_at_100_is_named(self):
        self.assertIn("Çişin çok sıkıştı", self.body_line("tezgâhı toparlıyor", bladder=100.0))

    def test_hunger_critical_is_named(self):
        self.assertIn("Karnın çok aç", self.body_line("tezgâhı toparlıyor", hunger=88.0))

    def test_below_critical_or_in_the_toilet_is_not(self):
        self.assertNotIn("Çişin", self.body_line("tezgâhı toparlıyor", bladder=80.0))
        self.assertNotIn("Çişin", self.body_line(needs.TOILET_ACTION, BAKERY_WC, bladder=100.0))
        self.assertNotIn("Karnın çok aç", self.body_line("simidini yiyor", hunger=88.0))


class PersistTest(unittest.TestCase):
    def test_needs_asked_at_survives_a_save(self):
        s = Scratch("/nonexistent")
        s.needs_asked_at = {"bladder": T, "hunger": T + MIN}
        r = Scratch("/nonexistent")
        persist.load_state(r, json.loads(json.dumps(persist.dump_state(s))))
        self.assertEqual(getattr(r, "needs_asked_at", None), {"bladder": T, "hunger": T + MIN})


MAZE = None


def cinarli_maze():
    global MAZE
    if MAZE is None:
        MAZE = Maze("cinarli")
    return MAZE


def walker(name, tile, address=""):
    p = make_persona(name, tile)
    p.scratch.act_address = address
    p.scratch.act_path_set, p.scratch.planned_path = False, []
    return p


class WalledInTest(Cinarli):
    """1: Hasan at [77,19], Yusuf on [76,19], the one-tile corridor to the bakery toilet."""

    def test_a_resident_in_the_corridor_is_passed(self):
        maze = cinarli_maze()
        hasan, yusuf = walker("Hasan Yılmaz", (77, 19)), walker("Yusuf Korkmaz", (76, 19))
        hasan._resolve_location_to_tile(BAKERY_WC, maze, {"Hasan Yılmaz": hasan,
                                                          "Yusuf Korkmaz": yusuf})
        path = [tuple(t) for t in hasan.scratch.planned_path]
        self.assertTrue(path, "walled in by Yusuf")
        self.assertIn((76, 19), path)
        self.assertTrue(hasan._at_destination(BAKERY_WC, maze) or path[-1] in {
            tuple(t) for t in hasan._get_adjacent_walkable_tiles(
                set(maze.address_tiles[BAKERY_WC]), maze)})

    def test_with_a_way_round_a_resident_is_still_avoided(self):
        maze = cinarli_maze()
        alone = walker("Hasan Yılmaz", (77, 19))
        alone._resolve_location_to_tile(BAKERY_WC, maze, {"Hasan Yılmaz": alone})
        free = [tuple(t) for t in alone.scratch.planned_path]
        # A tile of the free path in the open hall below the corridor (rows 21-25)
        stand = next(t for t in free if 21 <= t[1] <= 25 and t[0] >= 74)
        hasan, other = walker("Hasan Yılmaz", (77, 19)), walker("Yusuf Korkmaz", stand)
        hasan._resolve_location_to_tile(BAKERY_WC, maze, {"Hasan Yılmaz": hasan,
                                                          "Yusuf Korkmaz": other})
        path = [tuple(t) for t in hasan.scratch.planned_path]
        self.assertTrue(path)
        self.assertNotIn(stand, path)


class ToiletTheMapHasTest(Cinarli):
    """2: Selin's "Çınarlı Okulu:kütüphane:tuvalet" (2121) is no toilet of the map."""

    TREE = {"Çınarlı": {
        "Çınarlı Okulu": {"kütüphane": ["kütüphane koltuğu", "kitaplık", "kütüphane masası"]},
        "Has Fırın": {"fırın tuvaleti": ["tuvalet"]},
        "Öğrenci Yurdu": {"kadın tuvaleti": ["tuvalet"]}}}

    def selin(self):
        p = walker("Selin Aksoy", (118, 24), LIBRARY_WC)
        p.s_mem = N(tree=self.TREE)
        return p

    def test_the_address_snaps_to_a_real_toilet(self):
        maze = cinarli_maze()
        self.assertFalse(LIBRARY_WC in maze.address_tiles)
        for slots in ("", "Çınarlı Okulu kütüphanesinde ders çalışmak"):
            p = self.selin()
            with mock.patch.object(type(p), "_next_slots", return_value=slots):
                got = p._nearest_toilet(LIBRARY_WC, maze, "tuvaleti kullanıyor")
            self.assertTrue(got in maze.address_tiles, f"{slots!r}: {got}")
            self.assertTrue(got.endswith(":tuvalet"), got)

    def test_a_toilet_the_map_lacks_is_not_on_site(self):
        maze = cinarli_maze()
        p = self.selin()
        p.scratch.act_description = "tuvaleti kullanıyor"
        p._note_place(maze)
        self.assertFalse(p.scratch.on_site, "relieved at her library desk")
        s = resident("tuvaleti kullanıyor", LIBRARY_WC, bladder=66.5, on_site=False)
        self.assertGreater(after(s, 5), 66.5)

    def test_in_the_real_toilet_room_is_on_site(self):
        maze = cinarli_maze()
        room = maze.address_tiles["Çınarlı:Has Fırın:fırın tuvaleti"]
        tile = next(t for t in sorted(room) if maze.collision_maze[t[1]][t[0]] == "0")
        p = walker("Hasan Yılmaz", tile, BAKERY_WC)
        p._note_place(maze)
        self.assertTrue(p.scratch.on_site)


if __name__ == "__main__":
    unittest.main()
