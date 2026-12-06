"""The owner's world (Dünya tab): weather, walls and things on the map, as the town lives with
them. Pure code on the real Çınarlı map; no model call."""

import datetime
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import outside
from maze import Maze
from path_finder import PathFinder
from persona import almanac, dayflow, heart, money, places, work
from tests.fakes import TownRun
from tests.test_reverie_api import StepPersona, make_step_server
from utils import collision_block_id

REGISTRY = places.Registry({"town": "Çınarlı", "sectors": {
    "Arasta": {"outdoor": True}, "Has Fırın": {"shop": True}, "Yurt": {"private": True}}})
NOON = datetime.datetime(2026, 12, 7, 12, 0)  # a Monday


def open_tile(maze, taken=()):
    """A street tile of the town with every neighbour walkable and a straight row of 7 around
    it. Not on the strip round the map that (0, 0) is on: no way leads from it into town."""
    taken = set(taken) | (maze.region({(0, 0)}) if hasattr(maze, "region") else set())
    for y in range(2, maze.maze_height - 2):
        for x in range(4, maze.maze_width - 4):
            if (x, y) in taken or maze.tiles[y][x]["sector"]:
                continue
            ring = [(x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)]
            row = [(x + dx, y) for dx in range(-3, 4)]
            if all(maze.walkable(t) for t in ring + row) and not maze.tiles[y][x]["game_object"]:
                return (x, y)
    raise AssertionError("no open tile")


class WorldCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.addCleanup(almanac.set_owner_weather, None)
        places.set_active(REGISTRY)
        self.addCleanup(places.set_active, None)
        self.server = make_step_server([StepPersona("A"), StepPersona("B")])
        self.server.sim_code = "sim"
        self.server.curr_time = NOON
        for p in self.server.personas.values():
            p.scratch.player_inbox = []
            p.scratch.sightings = []
            p.scratch.act_address = "Çınarlı:Has Fırın:satış alanı:tezgah"
            p.scratch.planned_path = []
            p.scratch.act_path_set = False
            p.scratch.curr_time = NOON
        self.desk = outside.Desk(self.dir, self.server)

    def do(self, **cmd):
        reply = self.desk.submit(cmd)
        if reply[0]:
            self.desk.apply_pending(self.server)
        return reply


class WeatherTest(WorldCase):
    def setUp(self):
        super().setUp()
        self.server.maze = None

    def test_owner_weather_is_the_towns_until_given_back(self):
        self.assertTrue(self.do(type="weather", weather="fırtınalı", feel="serin")[0])
        self.assertEqual(almanac.weather_of(NOON.date(), "Çınarlı"), ("fırtınalı", "serin"))
        self.assertIn("hava fırtınalı ve serin", almanac.day_line(NOON, "Çınarlı"))
        self.assertTrue(work.bad_weather(NOON, "Çınarlı"))
        self.assertEqual(self.desk.public_world()["now"], ["fırtınalı", "serin"])
        self.assertTrue(self.do(type="weather", weather=None)[0])
        self.assertIsNone(almanac._owner)
        self.assertEqual(self.desk.feed_after(0)[-1]["type"], "weather")

    def test_weather_survives_a_save_and_a_load_cuts_it_back(self):
        self.do(type="weather", weather="karlı")
        saved = outside.feed_last(self.dir)
        self.do(type="weather", weather="açık")
        almanac.set_owner_weather(None)
        outside.Desk(self.dir, self.server)  # a restart: the feed holds it
        self.assertEqual(almanac.weather_of(NOON.date(), "x")[0], "açık")
        outside.trim_feed(self.dir, saved)  # a load of the save made before "açık"
        desk = outside.Desk(self.dir, self.server)
        self.assertEqual(desk.world["weather"], "karlı")
        self.assertEqual(almanac.weather_of(NOON.date(), "x"), ("karlı", "ayaz"))

    def test_bad_input_is_400(self):
        for cmd in ({"weather": "tsunami"}, {"weather": None, "feel": "serin"},
                    {"weather": "açık", "feel": "kavurucu"}, {"weather": 3}):
            with self.subTest(cmd=cmd):
                reply = self.desk.submit({"type": "weather", **cmd})
                self.assertEqual((reply[0], reply.status), (False, 400))

    def test_a_change_is_seen_outside_and_heard_inside_with_a_feeling(self):
        a, b = self.server.personas["A"], self.server.personas["B"]
        a.scratch.act_address = "Çınarlı:Arasta:meydan:bank"  # outdoors
        self.server.personas_tile = {"A": (10, 10), "B": (40, 10)}
        seeds = []
        with mock.patch.object(heart, "seed", side_effect=lambda p, key, item, *r: seeds.append((p.name, key))), \
                mock.patch("persona.needs.is_asleep", return_value=False):
            self.do(type="weather", weather="fırtınalı")
            self.assertEqual(a.scratch.town_news, ["Gördün: Fırtına çıktı (saat 12:00)"])
            self.assertEqual(b.scratch.town_news, [])  # not reached yet
            self.server.curr_time = NOON + datetime.timedelta(minutes=10)
            self.desk.apply_pending(self.server)
        self.assertEqual(len(b.scratch.town_news), 1)
        self.assertIn("Fırtına çıktı", b.scratch.town_news[0])
        self.assertNotIn("Gördün", b.scratch.town_news[0])
        self.assertEqual(sorted(n for n, k in seeds if k.startswith("news@hava")), ["A", "B"])
        self.server.curr_time = NOON + datetime.timedelta(minutes=outside.WEATHER_NEWS_MIN + 1)
        self.desk.apply_pending(self.server)
        self.assertEqual(a.scratch.town_news, [])  # old news fades


class OutdoorsInBadWeatherTest(unittest.TestCase):
    def setUp(self):
        places.set_active(REGISTRY)
        self.addCleanup(places.set_active, None)
        self.addCleanup(almanac.set_owner_weather, None)

    def scratch(self, job=None):
        return SimpleNamespace(name="Halime Korkmaz", curr_time=NOON, job=job or {},
                               act_address="Çınarlı:Yurt:oda:yatak")

    def test_a_storm_keeps_everyone_in_and_fine_weather_lets_them_go(self):
        to = "Çınarlı:Arasta:meydan:bank"
        almanac.set_owner_weather("açık")
        self.assertEqual(work.closed_door(self.scratch(), to, "Arasta'da yürüyüş"), (to, "Arasta'da yürüyüş"))
        almanac.set_owner_weather("fırtınalı")
        self.assertEqual(work.closed_door(self.scratch(), to, "Arasta'da yürüyüş"),
                         ("Çınarlı:Yurt:oda:yatak", "Hava fırtınalı; Arasta'ya gitmekten vazgeçiyor."))
        # indoors is no matter of weather; one already outside stays there
        self.assertEqual(work.closed_door(self.scratch(), "Çınarlı:Has Fırın:a:b", "fırına")[0],
                         "Çınarlı:Has Fırın:a:b")
        there = self.scratch()
        there.act_address = "Çınarlı:Arasta:meydan:çeşme"
        self.assertEqual(work.closed_door(there, to, "yürüyor")[0], to)

    def test_rain_puts_most_off_by_a_stable_draw(self):
        almanac.set_owner_weather("yağmurlu")
        names = [f"Sakin {i}" for i in range(200)]
        kept = [n for n in names if dayflow.weather_keeps_in(n, NOON, "Arasta")]
        self.assertTrue(80 < len(kept) < 160, len(kept))
        self.assertEqual(kept, [n for n in names if dayflow.weather_keeps_in(n, NOON, "Arasta")])
        self.assertEqual(dayflow.weather_keeps_in("x", NOON, "Has Fırın"), "")

    def test_a_shift_outdoors_goes_on_but_its_trade_falls(self):
        s = self.scratch(job={"shifts": [{"at": "Arasta", "from": "09:00", "to": "18:00", "wage": 45}]})
        almanac.set_owner_weather("fırtınalı")
        to = "Çınarlı:Arasta:meydan:bank"
        self.assertEqual(work.closed_door(s, to, "berber koltuğuna")[0], to)
        self.assertEqual(money.weather_trade("Arasta", NOON), 0.0)
        almanac.set_owner_weather("yağmurlu")
        self.assertEqual(money.weather_trade("Arasta", NOON), 0.5)
        self.assertEqual(money.weather_trade("Has Fırın", NOON), 1.0)
        almanac.set_owner_weather("açık")
        self.assertEqual(money.weather_trade("Arasta", NOON), 1.0)

    def test_a_storm_outdoors_is_felt(self):
        self.assertIn("fırtınalı", heart.BAD_WEATHER)


class BlockTest(WorldCase):
    def setUp(self):
        super().setUp()
        self.maze = self.server.maze = Maze("cinarli")
        self.tile = open_tile(self.maze)
        far = open_tile(self.maze, {(x, y) for x in range(self.tile[0] + 10) for y in range(100)})
        self.server.personas_tile = {"A": far, "B": (far[0] + 1, far[1])}

    def block(self, tile, on=True):
        return self.do(type="block", x=tile[0], y=tile[1], on=on)

    def test_a_wall_turns_the_path_aside_and_comes_down_again(self):
        x, y = self.tile
        start, end = (x - 3, y), (x + 3, y)
        straight = PathFinder(self.maze.collision_maze, collision_block_id).find_path(start, end)
        self.assertIn(self.tile, straight)
        self.assertTrue(self.block(self.tile)[0])
        round_ = PathFinder(self.maze.collision_maze, collision_block_id).find_path(start, end)
        self.assertTrue(round_)
        self.assertNotIn(self.tile, round_)
        self.assertTrue(self.maze.tiles[y][x]["collision"])
        self.assertTrue(self.block(self.tile, on=False)[0])
        self.assertEqual(self.maze.collision_maze[y][x], "0")
        self.assertFalse(self.maze.tiles[y][x]["collision"])

    def test_a_walk_planned_through_the_wall_is_planned_again(self):
        a = self.server.personas["A"].scratch
        a.planned_path, a.act_path_set = [(self.tile[0] - 1, self.tile[1]), self.tile], True
        self.block(self.tile)
        self.assertEqual((a.planned_path, a.act_path_set), ([], False))

    def test_a_wall_that_shuts_a_door_or_stands_on_someone_is_refused(self):
        door = next(t for t in sorted(self.maze.doorways) if self.maze.cuts_off(t))
        reply = self.block(door)
        self.assertEqual((reply[0], reply.status), (False, 400))
        self.assertIn("tümden kapatır", reply[1])
        self.assertNotEqual(self.maze.collision_maze[door[1]][door[0]], collision_block_id)
        self.assertFalse(self.block(self.server.personas_tile["A"])[0])
        thing = next((x, y) for y in range(100) for x in range(140)
                     if self.maze.tiles[y][x]["game_object"] and self.maze.walkable((x, y)))
        self.assertFalse(self.block(thing)[0])

    def test_bad_input_is_400(self):
        for cmd in ({"x": -1, "y": 3}, {"x": 140, "y": 3}, {"x": 3, "y": 100}, {"x": "3", "y": 3},
                    {"x": True, "y": 3}, {"x": 3.0, "y": 3}, {"y": 3},
                    {"x": self.tile[0], "y": self.tile[1], "on": "yes"},
                    {"x": self.tile[0], "y": self.tile[1], "on": False}):
            with self.subTest(cmd=cmd):
                reply = self.desk.submit({"type": "block", **cmd})
                self.assertEqual((reply[0], reply.status), (False, 400))
        for cmd in ({"name": "x" * 61}, {"name": ""}, {"name": "a\nb"}, {"name": 5}):
            with self.subTest(cmd=cmd):
                reply = self.desk.submit({"type": "prop", "x": self.tile[0], "y": self.tile[1], **cmd})
                self.assertEqual((reply[0], reply.status), (False, 400))
        wall = next((x, y) for y in range(100) for x in range(140) if not self.maze.walkable((x, y)))
        self.assertFalse(self.desk.submit({"type": "prop", "x": wall[0], "y": wall[1], "name": "bank"})[0])

    def test_walls_and_things_are_capped(self):
        with mock.patch.object(outside, "WORLD_MAX", 1):
            self.assertTrue(self.block(self.tile)[0])
            reply = self.do(type="prop", x=self.tile[0] + 1, y=self.tile[1] + 1, name="bank")
            self.assertEqual((reply[0], reply.status), (False, 409))

    def test_walls_and_things_survive_a_restart_on_a_fresh_map(self):
        self.block(self.tile)
        self.do(type="prop", x=self.tile[0] + 1, y=self.tile[1] + 1, name="çiçek saksısı")
        self.server.maze = fresh = Maze("cinarli")
        desk = outside.Desk(self.dir, self.server)
        x, y = self.tile
        self.assertEqual(fresh.collision_maze[y][x], collision_block_id)
        self.assertEqual(desk.public_world()["props"], [{"x": x + 1, "y": y + 1, "name": "çiçek saksısı",
                                                         "icon": "🪴", "walk": True, "light": 0}])
        self.assertEqual(desk.public_world()["blocks"], [[x, y]])

    def test_a_thing_is_seen_by_those_near_it_once(self):
        a, b = self.server.personas["A"], self.server.personas["B"]
        x, y = self.tile
        self.server.personas_tile = {"A": (x + 1, y), "B": (x + 40, y) if x + 40 < 140 else (x - 40, y)}
        with mock.patch("persona.needs.is_asleep", return_value=False):
            self.do(type="prop", x=x, y=y, name="pankart")
            self.desk.apply_pending(self.server)
        self.assertEqual([i["text"] for i in a.scratch.sightings],
                         ["Yakında bir pankart asılı"])
        self.assertEqual(b.scratch.sightings, [])


class LongRunWithWallsTest(unittest.TestCase):
    """One sim day of six residents on the scripted model with walls on their ways and a storm
    at noon: nobody walks into a wall, nobody is stuck, nothing raises; a save and a load keep
    the walls."""

    @classmethod
    def setUpClass(cls):
        cls.addClassCleanup(almanac.set_owner_weather, None)
        cls.on_wall = []
        with TownRun(provider="openai", sec_per_step=30, start="December 7, 2026, 06:00:00") as town:
            server = town.server
            town.start_web()
            cls.walls = cls.wall_the_ways(town)
            cls.moved = {n: {tuple(t)} for n, t in server.personas_tile.items()}
            end = server.curr_time + datetime.timedelta(days=1)
            storm = server.curr_time.replace(hour=12)
            while server.curr_time < end:
                if server.curr_time >= storm and not getattr(cls, "storm", None):
                    cls.storm = town.outside(type="weather", weather="fırtınalı").status_code
                town.step(1)
                for name, tile in server.personas_tile.items():
                    cls.moved[name].add(tuple(tile))
                    if tuple(tile) in cls.walls:
                        cls.on_wall.append((name, tuple(tile), server.curr_time))
            cls.errors = list(town.errors)
            server.save()
            town.reopen()
            town.step(1)
            maze = town.server.maze
            cls.after_load = sorted(t for t in cls.walls if maze.collision_maze[t[1]][t[0]] == collision_block_id)

    @staticmethod
    def wall_the_ways(town):
        """A wall in the middle of each resident's way to the Arasta, where the town allows it."""
        server = town.server
        maze = server.maze
        target = sorted(next(v for k, v in maze.address_tiles.items() if k.count(":") == 1
                             and k.split(":")[1] == "Arasta"))
        walls = set()
        for name, tile in sorted(server.personas_tile.items()):
            path, _ = PathFinder(maze.collision_maze, collision_block_id).find_path_to_nearest(
                tuple(tile), target[:: max(1, len(target) // 6)])
            for t in path[len(path) // 3:]:
                if town.outside(type="block", x=t[0], y=t[1]).status_code == 200:
                    walls.add(t)
                    break
        return walls

    def test_walls_went_up_on_the_ways(self):
        self.assertGreaterEqual(len(self.walls), 3)
        self.assertEqual(self.storm, 200)

    def test_nobody_walks_into_a_wall_and_nothing_raised(self):
        self.assertEqual(self.on_wall, [])
        self.assertEqual(self.errors, [])

    def test_nobody_is_stuck(self):
        for name, tiles in self.moved.items():
            self.assertGreater(len(tiles), 5, name)

    def test_walls_survive_a_save_and_a_load(self):
        self.assertEqual(self.after_load, sorted(self.walls))


if __name__ == "__main__":
    unittest.main()
