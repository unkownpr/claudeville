"""A "tehlike" event (an earthquake): the residents inside the buildings of its place and the
ones near run out to open ground at once, with no model call on the way. Çınarlı, scripted
model."""

import datetime
import unittest
from unittest import mock

import outside
from persona import places
from persona.persona import FLEE_TEXT
from tests.fakes import TownRun

NOON = "December 8, 2026, 12:00:00"


class DangerSendsTheTownOutdoors(unittest.TestCase):
    def setUp(self):
        self.town = TownRun(start=NOON)
        self.addCleanup(self.town.close)
        self.assertEqual(self.town.start_web().status_code, 200)
        self.town.step(3)  # the first steps ask the model for the day
        self.server = self.town.server

    def sector(self, name):
        return self.server.maze.access_tile(self.server.personas_tile[name])["sector"]

    def indoors(self):
        reg = places.active()
        return [n for n in self.server.personas
                if self.sector(n) and not reg.is_outdoor(self.sector(n))]

    def outdoors(self, name):
        sector = self.sector(name)
        return not sector or bool(places.active().is_outdoor(sector))

    def test_those_inside_the_place_run_out_without_a_model_call(self):
        inside = self.indoors()
        self.assertTrue(inside, "someone is in a building at noon")
        place = self.sector(inside[0])
        here = [n for n in inside if self.sector(n) == place]
        self.assertEqual(self.town.outside(type="event", text="DEPREM!", place=place,
                                           kind="tehlike").status_code, 200)
        mark = len(self.town.llm.calls)
        moved = self.town.step(1)[0]
        for name in here:
            # what the page is sent keeps the run's own words, not "sokağa yürüyor"
            self.assertTrue(moved["persona"][name]["description"].startswith(FLEE_TEXT), name)
        for name in here:
            s = self.server.personas[name].scratch
            self.assertEqual(s.act_description, FLEE_TEXT, name)
            self.assertIn(s.act_address.split(":")[1], {"sokak", "Arasta"}, name)
        for _ in range(60):
            if all(self.outdoors(n) for n in here):
                break
            self.town.step(1)
        self.assertTrue(all(self.outdoors(n) for n in here), [self.sector(n) for n in here])
        asked = set(self.town.llm.personas[mark:])  # nobody of them asked the model on the way
        self.assertFalse(asked & set(here), asked & set(here))

    def test_near_buildings_count_far_ones_and_other_kinds_do_not(self):
        inside = self.indoors()
        place = self.sector(inside[0])
        tiles = outside._place_tiles(self.server, place)

        def gap(name):
            x, y = self.server.personas_tile[name]
            return min(max(abs(x - a), abs(y - b)) for a, b in tiles)
        for name in inside:
            near = outside._near_danger(self.server, {"place": place},
                                        self.server.personas[name])
            self.assertEqual(near, self.sector(name) == place or gap(name) <= outside.EVAC_NEAR,
                             (name, gap(name)))
        self.town.outside(type="event", text="Kutlama var", place=place, kind="kutlama")
        self.town.step(1)
        self.assertFalse([n for n, p in self.server.personas.items()
                          if p.scratch.act_description == FLEE_TEXT])

    def test_without_a_way_out_the_talk_is_kept(self):
        inside = self.indoors()
        name = inside[0]
        persona = self.server.personas[name]
        persona.scratch.chatting_with = "Başka Biri"
        with mock.patch.object(type(persona), "flee_path", return_value=None), \
                mock.patch.object(outside, "_leave_talk") as left:
            self.town.outside(type="event", text="DEPREM!", place=self.sector(name),
                              kind="tehlike")
            self.town.step(1)
        left.assert_not_called()
        self.assertNotEqual(persona.scratch.act_description, FLEE_TEXT)

    def test_a_new_day_ends_the_run(self):
        name = self.indoors()[0]
        persona = self.server.personas[name]
        persona._fleeing = persona.scratch.curr_time + datetime.timedelta(minutes=5)
        persona._should_skip_llm_call("New day", [], [], self.server.maze, self.server.personas)
        self.assertIsNone(persona._fleeing)


if __name__ == "__main__":
    unittest.main()
