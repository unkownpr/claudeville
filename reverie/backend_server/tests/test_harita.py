"""Map data checks on the real CSVs and Tiled map (no Claude calls).

Bathrooms near where people live and work, furniture blocks that sit on
the furniture drawn, and the UI's Tiled layers in step with the CSVs the
backend reads.
"""

import json
import os
import tempfile
import unittest

from maze import Maze
from persona.memory_structures.scratch import Scratch
from persona.persona import Persona
from utils import env_visuals

MAZE = Maze("the_ville")
W = "the Ville"
CAFE_TOILET = f"{W}:Hobbs Cafe:cafe bathroom:toilet"
DORM_TOILET = f"{W}:Dorm for Oak Hill College:east bathroom:toilet"
PERSONAS = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "../../../environment/frontend_server/storage/base/the_ville_isabella_maria_klaus/personas",
)
MAX_WALK = 12  # tiles


def make_persona(name, tile):
    p = Persona.__new__(Persona)
    p.name = name
    p.scratch = Scratch(os.path.join(tempfile.gettempdir(), "no-such-scratch.json"))
    p.scratch.name = name
    p.scratch.curr_tile = tile
    return p


def walk(start, address):
    """Steps a persona at start takes to reach address, and where it ends."""
    p = make_persona("Walker", start)
    first = p._resolve_location_to_tile(address, MAZE, {})
    if tuple(first) == tuple(start):
        return 0, tuple(start)
    return len(p.scratch.planned_path), tuple(p.scratch.planned_path[-1])


def arena_of(tile):
    return MAZE.access_tile(tile)["arena"]


class BathroomTest(unittest.TestCase):
    def test_new_toilets_exist(self):
        for address in (CAFE_TOILET, DORM_TOILET):
            tiles = MAZE.address_tiles.get(address)
            self.assertTrue(tiles, address)
            for t in tiles:
                self.assertEqual(MAZE.access_tile(t)["game_object"], "toilet")

    def test_cafe_counter_to_toilet(self):
        counter = MAZE.address_tiles[f"{W}:Hobbs Cafe:cafe:behind the cafe counter"]
        steps = []
        for start in counter:
            n, end = walk(start, CAFE_TOILET)
            self.assertEqual(arena_of(end), "cafe bathroom", (start, end))
            steps.append(n)
        self.assertLessEqual(min(steps), MAX_WALK)

    def test_klaus_room_to_dorm_toilet(self):
        room = f"{W}:Dorm for Oak Hill College:Klaus Mueller's room"
        for obj in ("desk", "bed"):
            for start in MAZE.address_tiles[f"{room}:{obj}"]:
                n, end = walk(start, DORM_TOILET)
                self.assertEqual(arena_of(end), "east bathroom", (obj, start, end))
                self.assertLessEqual(n, MAX_WALK, (obj, start))

    def test_dorm_toilet_door_is_not_the_womens_bathroom(self):
        # The way in must not cross the women's bathroom doorway
        p = make_persona("Klaus Mueller", (131, 47))
        p._resolve_location_to_tile(DORM_TOILET, MAZE, {})
        crossed = {arena_of(t) for t in p.scratch.planned_path}
        self.assertNotIn("woman's bathroom", crossed)


class FurnitureTest(unittest.TestCase):
    def test_piano_player_sits_at_82_26(self):
        piano = f"{W}:Hobbs Cafe:cafe:piano"
        for start in ((77, 22), (76, 26), (80, 19), (72, 21)):
            n, end = walk(start, piano)
            self.assertEqual(end, (82, 26), start)

    def test_sofa_blocks_on_drawn_sofa(self):
        expected = {
            f"{W}:Dorm for Oak Hill College:common room:common room sofa":
                {(113, 50), (113, 51), (113, 52)},
            f"{W}:artist's co-living space:common room:common room sofa":
                {(34, 30), (34, 31), (34, 32), (36, 33)},
            f"{W}:Oak Hill College:library:library sofa": {(118, 20), (119, 20)},
        }
        for address, tiles in expected.items():
            self.assertEqual(MAZE.address_tiles.get(address), tiles, address)
            for t in tiles:
                self.assertFalse(MAZE.access_tile(t)["collision"], (address, t))

    def test_sitting_down_lands_on_the_sofa(self):
        sofa = f"{W}:Dorm for Oak Hill College:common room:common room sofa"
        n, end = walk((116, 51), sofa)
        self.assertIn(end, MAZE.address_tiles[sofa])


class TiledMatchesCsvTest(unittest.TestCase):
    """The UI draws and seats people from the Tiled map; the backend uses the CSVs."""

    @classmethod
    def setUpClass(cls):
        with open(f"{env_visuals}/the_ville_jan7.json") as f:
            layers = {la["name"].strip(): la for la in json.load(f)["layers"]}
        cls.layers = layers

    def tiled(self, name, tile):
        x, y = tile
        return self.layers[name]["data"][y * MAZE.maze_width + x] & 0x1FFFFFFF

    def test_object_and_collision_layers_match(self):
        for y in range(MAZE.maze_height):
            for x in range(MAZE.maze_width):
                self.assertEqual(
                    bool(self.tiled("Collisions", (x, y))),
                    MAZE.collision_maze[y][x] != "0", (x, y))
        for address in (CAFE_TOILET, DORM_TOILET, f"{W}:Hobbs Cafe:cafe:piano"):
            for t in MAZE.address_tiles[address]:
                self.assertTrue(self.tiled("Object Interaction Blocks", t), (address, t))
        self.assertEqual(self.tiled("Object Interaction Blocks", (82, 26)), 0)

    def test_toilets_are_drawn(self):
        for address in (CAFE_TOILET, DORM_TOILET):
            (x, y), = MAZE.address_tiles[address]
            self.assertTrue(self.tiled("Interior Furniture L1", (x, y)), address)
            self.assertTrue(self.tiled("Interior Furniture L1", (x, y - 2)), address)


class SpatialMemoryTest(unittest.TestCase):
    def known(self, name):
        path = os.path.join(PERSONAS, name, "bootstrap_memory", "spatial_memory.json")
        with open(path) as f:
            return json.load(f)[W]

    def test_new_bathrooms_are_known(self):
        for name in ("Isabella Rodriguez", "Klaus Mueller", "Maria Lopez"):
            self.assertIn("toilet", self.known(name)["Hobbs Cafe"]["cafe bathroom"], name)
        for name in ("Klaus Mueller", "Maria Lopez"):
            dorm = self.known(name)["Dorm for Oak Hill College"]
            self.assertIn("toilet", dorm["east bathroom"], name)


if __name__ == "__main__":
    unittest.main()
