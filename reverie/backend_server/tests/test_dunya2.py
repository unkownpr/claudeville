"""Deney alanı 2: the thing catalog, knocking the map's walls down, dragging a wall or a thing,
Geri al / Hepsini temizle, and light: lamps, lanterns, lit rooms, a power cut and the dark as
the residents live it. Pure code on the real Çınarlı map; no model call."""

from types import SimpleNamespace
from unittest import mock

import outside
import props
from maze import Maze
from path_finder import PathFinder
from persona import dayflow, heart, places
from persona.cognitive_modules import perceive
from tests.test_dunya import NOON, WorldCase, open_tile
from utils import collision_block_id

NIGHT = NOON.replace(hour=22)


def wall_tile(maze):
    """A wall of the map itself (no thing on it, not on the edge) between two walkable tiles."""
    for y in range(2, maze.maze_height - 2):
        for x in range(2, maze.maze_width - 2):
            t = maze.tiles[y][x]
            if maze.walkable((x, y)) or t["game_object"]:
                continue
            if maze.walkable((x - 1, y)) and maze.walkable((x + 1, y)):
                return (x, y)
    raise AssertionError("no wall tile")


def path(maze, a, b):
    return PathFinder(maze.collision_maze, collision_block_id).find_path(a, b)


class CatalogTest(WorldCase):
    def setUp(self):
        super().setUp()
        self.maze = self.server.maze = Maze("cinarli")
        self.tile = open_tile(self.maze)
        far = open_tile(self.maze, {(x, y) for x in range(self.tile[0] + 10) for y in range(100)})
        self.server.personas_tile = {"A": far, "B": (far[0] + 1, far[1])}

    def test_the_catalog_has_twenty_things_in_every_group_each_with_its_data(self):
        cat = props.public()
        self.assertGreaterEqual(len(cat), 20)
        self.assertEqual({c["group"] for c in cat}, set(props.GROUPS))
        for name in ("bank", "sandalye", "çiçek saksısı", "heykel", "fener", "pankart", "afiş",
                     "ilan panosu", "sandık", "mektup", "kayıp cüzdan", "hediye paketi", "çit",
                     "bariyer", "çukur", "su birikintisi", "simit tezgâhı", "çay ocağı", "sokak lambası"):
            e = props.find(name)
            self.assertEqual(e["name"], name)
            self.assertTrue(e["icon"] and e["line"], name)
        self.assertIs(props.find("eski bisiklet"), props.OWN)
        self.assertEqual(props.find("ÇİT")["name"], "çit")

    def test_a_fence_is_a_wall_on_the_maze_and_a_lantern_is_not(self):
        x, y = self.tile
        before = path(self.maze, (x - 3, y), (x + 3, y))
        self.assertIn(self.tile, before)
        self.assertTrue(self.do(type="prop", x=x, y=y, name="Çit")[0])
        self.assertFalse(self.maze.walkable(self.tile))
        self.assertNotIn(self.tile, path(self.maze, (x - 3, y), (x + 3, y)))
        self.assertEqual(self.desk.public_world()["props"][0],
                         {"x": x, "y": y, "name": "çit", "icon": "🪵", "walk": False, "light": 0})
        self.assertTrue(self.do(type="prop", x=x, y=y, on=False)[0])
        self.assertTrue(self.maze.walkable(self.tile))
        self.assertTrue(self.do(type="prop", x=x, y=y, name="fener")[0])
        self.assertTrue(self.maze.walkable(self.tile))

    def test_a_fence_follows_the_wall_rules(self):
        reply = self.do(type="prop", x=self.server.personas_tile["A"][0],
                        y=self.server.personas_tile["A"][1], name="bariyer")
        self.assertEqual(reply[1], "Bu karede biri duruyor.")
        door = next(t for t in sorted(self.maze.doorways) if self.maze.cuts_off(t))
        self.assertIn("tümden kapatır", self.do(type="prop", x=door[0], y=door[1], name="çukur")[1])

    def test_a_blocking_thing_survives_a_restart(self):
        self.do(type="prop", x=self.tile[0], y=self.tile[1], name="çit")
        self.server.maze = fresh = Maze("cinarli")
        outside.Desk(self.dir, self.server)
        self.assertFalse(fresh.walkable(self.tile))

    def test_the_catalog_line_and_its_feeling_reach_who_sees_it(self):
        a = self.server.personas["A"]
        x, y = self.tile
        self.server.personas_tile = {"A": (x + 1, y), "B": (x + 40, y) if x + 40 < 140 else (x - 40, y)}
        seeds = []
        with mock.patch("persona.needs.is_asleep", return_value=False), \
                mock.patch.object(heart, "seed", side_effect=lambda p, key, item, *r: seeds.append((p.name, key, item))):
            self.do(type="prop", x=x, y=y, name="hediye paketi")
            self.desk.apply_pending(self.server)
        self.assertEqual([i["text"] for i in a.scratch.sightings],
                         ["Yerde kurdeleli bir hediye paketi duruyor"])
        self.assertEqual([(n, k, i["event"]) for n, k, i in seeds], [("A", f"prop@{x},{y}", "joy")])


class BreakTest(WorldCase):
    def setUp(self):
        super().setUp()
        self.maze = self.server.maze = Maze("cinarli")
        self.wall = wall_tile(self.maze)
        self.server.personas_tile = {"A": (1, 1), "B": (2, 1)}

    def brk(self, tile, on=True):
        return self.do(type="break", x=tile[0], y=tile[1], on=on)

    def test_a_knocked_down_wall_lets_the_way_through_and_comes_back(self):
        x, y = self.wall
        left, right = (x - 1, y), (x + 1, y)
        self.assertNotIn(self.wall, path(self.maze, left, right))
        self.assertEqual(self.brk(self.wall)[1], "Duvar yıkıldı.")
        self.assertTrue(self.maze.walkable(self.wall))
        self.assertFalse(self.maze.tiles[y][x]["collision"])
        self.assertEqual(path(self.maze, left, right), [left, self.wall, right])
        self.assertEqual(self.desk.public_world()["breaks"], [[x, y]])
        self.assertEqual(self.brk(self.wall, on=False)[1], "Duvar geri kondu.")
        self.assertFalse(self.maze.walkable(self.wall))
        self.assertTrue(self.maze.tiles[y][x]["collision"])

    def test_the_edge_a_thing_and_open_ground_are_refused(self):
        edge = (5, 0)  # the map's edge, wall or not
        self.assertEqual(self.brk(edge)[1], "Haritanın kenarındaki duvar yıkılamaz.")
        thing = next((x, y) for y in range(1, 99) for x in range(1, 139)
                     if self.maze.tiles[y][x]["game_object"] and not self.maze.walkable((x, y)))
        self.assertIn("yıkılamaz", self.brk(thing)[1])
        self.assertFalse(self.maze.walkable(thing))
        self.assertIn("zaten yürünebilir", self.brk(open_tile(self.maze))[1])
        self.assertEqual(self.brk(self.wall, on=False)[1], "Bu karede yıktığın bir duvar yok.")

    def test_put_back_waits_for_whoever_stands_there(self):
        self.brk(self.wall)
        self.server.personas_tile["A"] = self.wall
        self.assertEqual(self.brk(self.wall, on=False)[1], "Bu karede biri duruyor.")

    def test_a_knocked_down_wall_survives_a_restart_and_counts_to_the_cap(self):
        self.brk(self.wall)
        self.server.maze = fresh = Maze("cinarli")
        desk = outside.Desk(self.dir, self.server)
        self.assertTrue(fresh.walkable(self.wall))
        self.assertEqual(desk.public_world()["breaks"], [list(self.wall)])
        with mock.patch.object(outside, "WORLD_MAX", 1):
            reply = desk.submit({"type": "block", "x": 5, "y": 5})
            self.assertEqual(reply.status, 409)


class ShiftTest(WorldCase):
    def setUp(self):
        super().setUp()
        self.maze = self.server.maze = Maze("cinarli")
        self.tile = open_tile(self.maze)
        far = open_tile(self.maze, {(x, y) for x in range(self.tile[0] + 10) for y in range(100)})
        self.server.personas_tile = {"A": far, "B": (far[0] + 1, far[1])}
        x, y = self.tile
        self.to = (x + 1, y)

    def shift(self, src, dst):
        return self.do(type="shift", x=src[0], y=src[1], to_x=dst[0], to_y=dst[1])

    def test_a_thing_and_a_wall_move_to_another_tile(self):
        self.do(type="prop", x=self.tile[0], y=self.tile[1], name="bank")
        self.assertEqual(self.shift(self.tile, self.to)[1], "Yeri değişti.")
        self.assertEqual(self.desk.world["props"], {self.to: "bank"})
        self.do(type="block", x=self.tile[0], y=self.tile[1])
        self.assertTrue(self.shift(self.tile, (self.tile[0] - 1, self.tile[1]))[0])
        self.assertTrue(self.maze.walkable(self.tile))
        self.assertFalse(self.maze.walkable((self.tile[0] - 1, self.tile[1])))
        self.server.maze = Maze("cinarli")
        desk = outside.Desk(self.dir, self.server)  # the feed rebuilds the shifted world
        self.assertEqual(desk.world["props"], {self.to: "bank"})
        self.assertEqual(desk.world["blocks"], {(self.tile[0] - 1, self.tile[1])})

    def test_a_bad_target_leaves_it_where_it_was(self):
        self.do(type="prop", x=self.tile[0], y=self.tile[1], name="çit")
        wall = next((x, y) for y in range(100) for x in range(140) if not self.maze.walkable((x, y))
                    and (x, y) != self.tile)
        reply = self.shift(self.tile, wall)
        self.assertEqual((reply[0], reply.status), (False, 400))
        self.assertEqual(self.desk.world["props"], {self.tile: "çit"})
        self.assertFalse(self.maze.walkable(self.tile))
        self.assertIn("taşınacak", self.shift((self.tile[0] + 2, self.tile[1]), self.to)[1])

    def test_those_near_see_it_moved_once(self):
        a = self.server.personas["A"]
        x, y = self.tile
        self.server.personas_tile = {"A": (x, y + 1), "B": (x + 40, y) if x + 40 < 140 else (x - 40, y)}
        with mock.patch("persona.needs.is_asleep", return_value=False):
            self.do(type="prop", x=x, y=y, name="pankart")
            self.shift(self.tile, self.to)
            self.desk.apply_pending(self.server)
        self.assertEqual([i["text"] for i in a.scratch.sightings][-1],
                         "pankart yer değiştirmiş, artık burada duruyor")
        self.assertEqual(len(a.scratch.sightings), 2)


class UndoClearTest(WorldCase):
    def setUp(self):
        super().setUp()
        self.maze = self.server.maze = Maze("cinarli")
        self.tile = open_tile(self.maze)
        far = open_tile(self.maze, {(x, y) for x in range(self.tile[0] + 10) for y in range(100)})
        self.far = far
        self.server.personas_tile = {"A": far, "B": (far[0] + 3, far[1])}
        for p in self.server.personas.values():
            p.scratch.curr_tile = None
            p.end_talk_action = lambda: None
        self.server._end_and_store_conversation = lambda *a: None

    def test_undo_takes_the_last_change_back_one_by_one(self):
        x, y = self.tile
        self.assertEqual(self.do(type="undo")[1], "Geri alınacak bir değişiklik yok.")
        self.do(type="block", x=x, y=y)
        self.do(type="prop", x=x + 1, y=y, name="fener")
        self.assertTrue(self.desk.public_world()["undo"])
        self.assertTrue(self.do(type="undo")[0])
        self.assertEqual(self.desk.world["props"], {})
        self.assertTrue(self.do(type="undo")[0])
        self.assertEqual(self.desk.world["blocks"], set())
        self.assertTrue(self.maze.walkable(self.tile))
        self.assertFalse(self.do(type="undo")[0])
        self.server.maze = Maze("cinarli")
        self.assertEqual(outside.Desk(self.dir, self.server).done, [])  # a restart keeps the book

    def test_undo_carries_a_resident_back(self):
        with mock.patch("persona.needs.is_asleep", return_value=False), \
                mock.patch.object(heart, "seed_moved"):
            self.assertTrue(self.do(type="move", name="A", x=self.far[0] + 1, y=self.far[1])[0])
            reply = self.do(type="undo")
        self.assertTrue(reply[0])
        self.assertEqual(reply.extra["undo"], {"type": "move", "name": "A", "x": self.far[0], "y": self.far[1]})
        self.assertEqual(tuple(self.server.personas_tile["A"]), self.far)

    def test_clear_takes_everything_off_and_puts_walls_back(self):
        x, y = self.tile
        wall = wall_tile(self.maze)
        self.do(type="block", x=x, y=y)
        self.do(type="prop", x=x + 1, y=y, name="çit")
        self.do(type="break", x=wall[0], y=wall[1])
        self.assertTrue(self.do(type="clear")[0])
        w = self.desk.world
        self.assertEqual((w["blocks"], w["props"], w["breaks"]), (set(), {}, set()))
        self.assertTrue(self.maze.walkable(self.tile) and self.maze.walkable((x + 1, y)))
        self.assertFalse(self.maze.walkable(wall))
        self.assertEqual(self.do(type="undo")[1], "Geri alınacak bir değişiklik yok.")
        self.assertEqual(self.do(type="clear")[1], "Temizlenecek bir şey yok.")
        self.server.maze = fresh = Maze("cinarli")
        desk = outside.Desk(self.dir, self.server)
        self.assertEqual((desk.world["blocks"], desk.world["props"], desk.world["breaks"]), (set(), {}, set()))
        self.assertFalse(fresh.walkable(wall))


class LightTest(WorldCase):
    def setUp(self):
        super().setUp()
        self.maze = self.server.maze = Maze("cinarli")
        self.addCleanup(dayflow.set_lit, None)
        self.street = open_tile(self.maze)
        reg = places.active()
        self.room = next((x, y) for y in range(100) for x in range(140)
                         if self.maze.tiles[y][x]["sector"] and self.maze.walkable((x, y))
                         and not reg.is_outdoor(self.maze.tiles[y][x]["sector"]))
        self.server.personas_tile = {"A": self.street, "B": self.room}
        self.server.curr_time = NIGHT
        for p in self.server.personas.values():
            p.scratch.curr_time = NIGHT
            p.scratch.temperament = {}
        self.seeds = []
        patches = [mock.patch("persona.needs.is_asleep", return_value=False),
                   mock.patch.object(heart, "seed", side_effect=lambda p, key, item, *r: self.seeds.append((p.name, key)))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def step(self):
        self.desk.apply_pending(self.server)
        return {n: p.scratch.in_dark for n, p in self.server.personas.items()}

    def test_at_night_outdoors_with_no_light_is_dark_indoors_is_lit(self):
        self.assertEqual(self.step(), {"A": True, "B": False})
        a = self.server.personas["A"].scratch
        self.assertTrue(a.day_line.endswith(outside.DARK_LINE))
        self.assertIn(("A", "dark"), self.seeds)
        self.assertNotIn(("B", "dark"), self.seeds)
        (x0, y0, x1, y1), = self.desk.public_world()["rooms"]  # B's room is lit
        self.assertTrue(x0 <= self.room[0] <= x1 and y0 <= self.room[1] <= y1)

    def test_by_day_nobody_is_in_the_dark(self):
        self.server.curr_time = NOON
        for p in self.server.personas.values():
            p.scratch.curr_time = NOON
        self.assertEqual(self.step(), {"A": False, "B": False})
        self.assertNotIn(outside.DARK_LINE, self.server.personas["A"].scratch.day_line)

    def test_a_street_lamp_lights_the_street_until_the_power_goes(self):
        x, y = self.street
        self.do(type="prop", x=x + 2, y=y, name="sokak lambası")
        self.assertEqual(self.step()["A"], False)
        self.assertEqual(self.desk.public_world()["lights"], [[x + 2, y, 4]])
        self.assertEqual(self.do(type="power", on=False)[1], "Elektrik kesildi.")
        self.assertEqual(self.step(), {"A": True, "B": True})  # the room goes dark too
        self.assertEqual(self.desk.public_world()["lights"], [])
        self.assertEqual(self.desk.public_world()["rooms"], [])
        self.assertEqual(self.server.personas["A"].scratch.town_news, ["Elektrikler kesildi (saat 22:00)"])

    def test_a_lantern_burns_in_a_power_cut(self):
        x, y = self.room
        self.do(type="power", on=False)
        self.do(type="prop", x=self.street[0] + 1, y=self.street[1], name="fener")
        self.assertEqual(self.step()["A"], False)
        self.assertEqual(self.step()["B"], True)
        self.server.maze = Maze("cinarli")
        desk = outside.Desk(self.dir, self.server)  # a restart keeps the power cut
        self.assertFalse(desk.world["power"])
        self.assertEqual(desk.public_world()["lights"], [[self.street[0] + 1, self.street[1], 2]])

    def test_a_bold_resident_is_not_frightened_a_touchy_one_is(self):
        p = SimpleNamespace(name="A", scratch=SimpleNamespace(curr_time=NIGHT, temperament={"negative_sensitivity": 0.6}))
        self.assertFalse(heart.seed_dark(p))
        p.scratch.temperament = {"negative_sensitivity": 1.4}
        self.assertTrue(heart.seed_dark(p) is not False)

    def test_dark_cuts_the_sight(self):
        maze = mock.MagicMock()
        maze.get_nearby_tiles.return_value = []
        maze.get_tile_path.return_value = "x"
        scratch = SimpleNamespace(curr_tile=(5, 5), vision_r=8, in_dark=True)
        persona = SimpleNamespace(scratch=scratch, s_mem=SimpleNamespace(tree={}))
        try:
            perceive.perceive(persona, maze)
        except Exception:
            pass
        maze.get_nearby_tiles.assert_called_with((5, 5), perceive.DARK_VISION)

    def test_an_outing_at_night_to_an_unlit_open_place_is_given_up_by_some(self):
        names = [f"Sakin {i}" for i in range(200)]
        dayflow.set_lit(set())
        kept = [n for n in names if dayflow.weather_keeps_in(n, NIGHT, "Arasta") == "karanlık"]
        self.assertTrue(50 < len(kept) < 150, len(kept))
        dayflow.set_lit({"arasta"})
        self.assertEqual([n for n in names if dayflow.weather_keeps_in(n, NIGHT, "Arasta")], [])
        dayflow.set_lit(set())
        self.assertEqual(dayflow.weather_keeps_in("Sakin 1", NOON, "Arasta"), "")
        self.assertEqual(dayflow.weather_keeps_in("Sakin 1", NIGHT, "Has Fırın"), "")


del WorldCase  # imported only as a base class


if __name__ == "__main__":
    import unittest
    unittest.main()
