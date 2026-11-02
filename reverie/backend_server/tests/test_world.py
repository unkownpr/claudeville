"""Regression tests for world navigation and line of sight (no Claude calls)."""

import os
import tempfile
import unittest

from maze import Maze
from path_finder import PathFinder
from persona.memory_structures.scratch import Scratch
from persona.persona import Persona
from utils import collision_block_id

MAZE = Maze("the_ville")


def make_persona(name, tile):
    p = Persona.__new__(Persona)
    p.name = name
    p.scratch = Scratch(os.path.join(tempfile.gettempdir(), "no-such-scratch.json"))
    p.scratch.name = name
    p.scratch.curr_tile = tile
    return p


class PathFinderTest(unittest.TestCase):
    def test_unreachable_target_yields_empty_path(self):
        # world-1: a failed search must not look like a 1-tile path
        maze = [
            ["0", "0", "0", "0", "0"],
            ["#", "#", "#", "#", "0"],
            ["0", "#", "0", "0", "0"],
        ]
        pf = PathFinder(maze, "#")
        self.assertEqual(pf.find_path((0, 0), (0, 2)), [])
        path, target = pf.find_path_to_nearest((0, 0), [(0, 2), (2, 2)])
        self.assertEqual(target, (2, 2))
        self.assertEqual(path[0], (0, 0))
        self.assertEqual(path[-1], (2, 2))

    def test_no_reachable_target(self):
        pf = PathFinder([["0", "#", "0"]], "#")
        self.assertEqual(pf.find_path_to_nearest((0, 0), [(2, 0)]), ([], None))

    def test_same_start_and_end(self):
        pf = PathFinder([["0", "0"]], "#")
        self.assertEqual(pf.find_path((1, 0), (1, 0)), [(1, 0)])

    def test_path_longer_than_151_tiles(self):
        # world-3: no fixed iteration cap
        pf = PathFinder([["0"] * 200], "#")
        path = pf.find_path((0, 0), (199, 0))
        self.assertEqual(len(path), 200)
        self.assertEqual(path[0], (0, 0))
        self.assertEqual(path[-1], (199, 0))

    def test_real_map_klaus_to_latoya_bed(self):
        pf = PathFinder(MAZE.collision_maze, collision_block_id)
        path = pf.find_path((126, 46), (16, 18))
        self.assertEqual(len(path), 157)  # BFS distance 156 + start tile
        self.assertEqual((path[0], path[-1]), ((126, 46), (16, 18)))


class ResolveTileTest(unittest.TestCase):
    def test_cafe_cooking_area_reachable(self):
        # world-1 on the real map: (77,19) is only reachable across the object
        isabella = make_persona("Isabella Rodriguez", (72, 23))
        tile = isabella._resolve_location_to_tile(
            "the Ville:Hobbs Cafe:cafe:cooking area", MAZE, {}
        )
        self.assertNotEqual(tile, (72, 23))
        self.assertIn(isabella.scratch.planned_path[-1], {(74, 19), (75, 20)})

    def test_shared_bed_second_tile(self):
        # world-opus-1: partner already lies on the center tile of the bed
        addr = "the Ville:Lin family's house:Mei and John Lin's bedroom:bed"
        bed = set(MAZE.address_tiles[addr])
        john = make_persona("John Lin", (87, 73))
        center = john._get_center_tile(bed)
        mei = make_persona("Mei Lin", center)
        tile = john._resolve_location_to_tile(
            addr, MAZE, {"John Lin": john, "Mei Lin": mei}
        )
        self.assertNotEqual(tile, (87, 73))
        self.assertEqual(john.scratch.planned_path[-1], (bed - {center}).pop())

    def test_free_bed_targets_center(self):
        addr = "the Ville:Lin family's house:Mei and John Lin's bedroom:bed"
        john = make_persona("John Lin", (87, 73))
        center = john._get_center_tile(set(MAZE.address_tiles[addr]))
        john._resolve_location_to_tile(addr, MAZE, {"John Lin": john})
        self.assertEqual(john.scratch.planned_path[-1], center)


class LineOfSightTest(unittest.TestCase):
    def test_in_arena_wall_blocks_sight(self):
        # world-2: (86,12) is a bare apartment wall tagged with arena 'bathroom'
        self.assertEqual(MAZE.access_tile((86, 12))["game_object"], "")
        self.assertFalse(MAZE.has_line_of_sight((86, 11), (86, 13)))
        self.assertFalse(MAZE.has_line_of_sight((86, 13), (86, 11)))

    def test_thick_in_arena_wall_blocks_sight(self):
        # cafe -> Isabella's apartment: the counter does not let sight leave the cafe
        self.assertFalse(MAZE.has_line_of_sight((77, 22), (78, 15)))

    def test_counter_does_not_block_sight_inside_its_room(self):
        # collision tiles tagged 'cafe'/'pub' are the counter and tables
        self.assertTrue(MAZE.has_line_of_sight((78, 19), (72, 23)))  # behind cafe counter
        self.assertTrue(MAZE.has_line_of_sight((80, 19), (79, 22)))
        self.assertTrue(MAZE.has_line_of_sight((57, 20), (57, 23)))  # behind bar counter
        self.assertTrue(MAZE.has_line_of_sight((58, 20), (55, 24)))
        self.assertTrue(MAZE.has_line_of_sight((72, 22), (74, 24)))  # across a table

    def test_open_room_and_furniture(self):
        self.assertTrue(MAZE.has_line_of_sight((72, 22), (76, 22)))
        m = Maze.__new__(Maze)
        m.maze_width, m.maze_height = 3, 1
        free = {"collision": False, "sector": "S", "arena": "cafe", "game_object": ""}
        table = {"collision": True, "sector": "S", "arena": "cafe", "game_object": ""}
        m.tiles = [[free, table, free]]
        self.assertTrue(m.has_line_of_sight((0, 0), (2, 0)))
        # same tile is a wall for anyone outside its room
        m.tiles = [[free, table, dict(free, arena="street")]]
        self.assertFalse(m.has_line_of_sight((0, 0), (2, 0)))
        # sector-level wall (no arena) is always opaque
        m.tiles = [[free, dict(table, arena=""), free]]
        self.assertFalse(m.has_line_of_sight((0, 0), (2, 0)))

    def test_sealed_corner_blocks_sight(self):
        # world-4: diagonal step between walls (98,21) and (99,20)
        self.assertTrue(MAZE._is_wall(98, 21))
        self.assertTrue(MAZE._is_wall(99, 20))
        self.assertFalse(MAZE.has_line_of_sight((93, 13), (99, 21)))
        self.assertFalse(MAZE.has_line_of_sight((99, 21), (93, 13)))

    def test_order_independent(self):
        pairs = [((53, 8), (61, 14))]
        for a in [(53, 8), (93, 13), (72, 23), (40, 60)]:
            for dx in range(-8, 9, 3):
                for dy in range(-8, 9, 3):
                    pairs.append((a, (a[0] + dx, a[1] + dy)))
        for a, b in pairs:
            self.assertEqual(
                MAZE.has_line_of_sight(a, b), MAZE.has_line_of_sight(b, a), (a, b)
            )


if __name__ == "__main__":
    unittest.main()
