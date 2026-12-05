"""The second map 'cinarli': the_ville geometry with Turkish names (no Claude calls).

Maze(name) reads <assets>/<name>/matrix; reverie/build_town.py writes the
cinarli matrix from reverie/towns/cinarli.json; the_ville stays byte for byte.
"""

import hashlib
import json
import os
import re
import sys
import unittest

from maze import Maze

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "../../.."))
ASSETS = os.path.join(REPO, "environment/frontend_server/static_dirs/assets")
sys.path.insert(0, os.path.join(REPO, "reverie"))

# sha256 of every the_ville matrix file, taken before the generator existed
THE_VILLE_HASHES = {
    "maze/arena_maze.csv": "c7b594db0ba13ad28139829e141c04436e735cff8b20a76ce279d5d62f71654a",
    "maze/collision_maze.csv": "5f6b4e205422ff741c0ec1106732f60a87ce1ecf075e354195c605c61d80facf",
    "maze/game_object_maze.csv": "39f8a58e7752722615bbef2c99ea0f5955fe2f541ae2191db42bc28ce5d56b88",
    "maze/sector_maze.csv": "0f0bb69a9b1290858c68cde3f129d8243344e63ef8e6a8411af28761c00ca334",
    "maze/spawning_location_maze.csv": "1343ba4dc76e7af3909fd6684a416a264c303525605d3b9b8e3d8ad04656c6a8",
    "maze_meta_info.json": "ec00d804d5af905c3ced2f6b5e0b8a428d57f8f23b308dd02d3781736ffdecd2",
    "special_blocks/arena_blocks.csv": "b19c13af553768c4ab93b288184ac593024e251fe12835ab7b4fb7e825daea1e",
    "special_blocks/game_object_blocks.csv": "7ac009fc014baef2602b31d6185fb67907019d8e118f44d784c1fb29b800da9a",
    "special_blocks/sector_blocks.csv": "ebbc9cdc4d18db2e6b78cffdce1ca0991da72683567d51d57d62cb277b9ca0b4",
    "special_blocks/spawning_location_blocks.csv": "1bcfe7575cc56ab5b424c753c37449dc0c09ca047ef7e106480acde8cfaab996",
    "special_blocks/world_blocks.csv": "310441a4b17e0324e33b3e36e15bfaa2b38d417fd8b8e067e059c31fe8bbfbad",
}
# Maze("the_ville") before the change: addresses, address-tile pairs, doorways, digest
THE_VILLE_COUNTS = (310, 6921, 71)
THE_VILLE_DIGEST = "f78380a9ac846e0661b37b2b83132d245e07b4a478ff4f83493f1e3e5965502e"
ENGLISH = re.compile(
    r"\b(house|apartment|room|cafe|park|store|market|pharmacy|pub|college|dorm|"
    r"bathroom|kitchen|garden|family|supply|the|and|of)\b",
    re.I,
)


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def fingerprint(maze):
    pairs = sorted((k, sorted(v)) for k, v in maze.address_tiles.items())
    return (
        len(maze.address_tiles),
        sum(len(v) for v in maze.address_tiles.values()),
        len(maze.doorways),
    ), hashlib.sha256(repr(pairs).encode()).hexdigest()


class TheVilleUnchanged(unittest.TestCase):
    def test_files_are_byte_identical(self):
        for rel, want in THE_VILLE_HASHES.items():
            self.assertEqual(sha(f"{ASSETS}/the_ville/matrix/{rel}"), want, rel)

    def test_maze_loads_as_before(self):
        counts, digest = fingerprint(Maze("the_ville"))
        self.assertEqual(counts, THE_VILLE_COUNTS)
        self.assertEqual(digest, THE_VILLE_DIGEST)

    def test_unknown_name_is_not_silently_the_ville(self):
        with self.assertRaises(FileNotFoundError):
            Maze("no_such_town")


class Cinarli(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.maze = Maze("cinarli")
        cls.ville = Maze("the_ville")
        cls.places = json.load(open(f"{ASSETS}/cinarli/matrix/places.json"))

    def sectors(self):
        return {t["sector"] for row in self.maze.tiles for t in row if t["sector"]}

    def arenas(self):
        return {
            f'{t["sector"]}:{t["arena"]}'
            for row in self.maze.tiles
            for t in row
            if t["arena"]
        }

    def test_loads_by_name_on_the_same_grid(self):
        self.assertEqual(self.maze.maze_name, "cinarli")
        self.assertEqual(
            (self.maze.maze_width, self.maze.maze_height),
            (self.ville.maze_width, self.ville.maze_height),
        )
        for i in range(self.maze.maze_height):
            for j in range(self.maze.maze_width):
                self.assertEqual(
                    self.maze.tiles[i][j]["collision"], self.ville.tiles[i][j]["collision"]
                )

    def test_every_sector_arena_object_is_turkish(self):
        worlds = {t["world"] for row in self.maze.tiles for t in row}
        self.assertEqual(worlds, {"Çınarlı"})
        names = set(self.sectors())
        names |= {a.split(":", 1)[1] for a in self.arenas()}
        names |= {t["game_object"] for row in self.maze.tiles for t in row if t["game_object"]}
        old = {t[k] for row in self.ville.tiles for t in row for k in ("sector", "arena", "game_object")}
        self.assertFalse(names & old, names & old)
        for n in names:
            self.assertIsNone(ENGLISH.search(n), n)

    def test_market_is_split_into_pharmacy_and_grocery(self):
        pharm = {(j, i) for i, row in enumerate(self.maze.tiles) for j, t in enumerate(row) if t["sector"] == "Ak Eczane"}
        groc = {(j, i) for i, row in enumerate(self.maze.tiles) for j, t in enumerate(row) if t["sector"] == "Şen Bakkal"}
        self.assertTrue(pharm and groc)
        self.assertLessEqual(max(x for x, _ in pharm), 79)
        self.assertGreaterEqual(min(x for x, _ in groc), 80)
        for x in range(74, 80):
            t = self.maze.tiles[42][x]
            self.assertEqual((t["sector"], t["arena"]), ("", ""), x)
        # 248 market tiles, 6 untagged; doorway claims may add tiles to either
        door = self.maze.doorways
        self.assertEqual(len(pharm - door) + len(groc - door), 248 - 6)
        # the only doorway that goes is (74, 42), the strip tile the split untags
        self.assertEqual(self.maze.doorways, self.ville.doorways - {(74, 42)})
        for row in self.maze.tiles:
            for j, t in enumerate(row):
                if "eczane" in t["game_object"]:
                    self.assertTrue(75 <= j <= 79, (j, t["game_object"]))
                if "bakkal" in t["game_object"]:
                    self.assertGreaterEqual(j, 81, t["game_object"])

    def test_places_json_matches_the_maze(self):
        p = self.places
        self.assertEqual(p["town"], "Çınarlı")
        self.assertEqual(set(p["sectors"]), self.sectors())
        self.assertEqual(set(p["arenas"]), self.arenas())
        for name, s in p["sectors"].items():
            for k in ("private", "shop", "food", "service", "prices", "aliases", "travel"):
                self.assertIn(k, s, name)
            self.assertIn(s["service"], ("counter", "table", None), name)
            self.assertEqual(set(s["prices"]), {"meal", "snack", "drink", "purchase"}, name)
        for name, a in p["arenas"].items():
            self.assertEqual(set(a), {"bedroom", "wc"}, name)
        objs = {t["game_object"] for row in self.maze.tiles for t in row if t["game_object"]}
        self.assertIn(p["objects"]["bed"], objs)
        self.assertIn(p["objects"]["toilet"], objs)

    def test_beds_and_toilets_flags_follow_the_objects(self):
        bed, toilet = self.places["objects"]["bed"], self.places["objects"]["toilet"]
        has = {}
        for row in self.maze.tiles:
            for t in row:
                if t["arena"]:
                    key = f'{t["sector"]}:{t["arena"]}'
                    h = has.setdefault(key, set())
                    h.add(t["game_object"])
        for key, a in self.places["arenas"].items():
            self.assertEqual(a["bedroom"], bed in has[key], key)
            self.assertEqual(a["wc"], toilet in has[key], key)
        self.assertTrue(any(a["bedroom"] for a in self.places["arenas"].values()))
        self.assertTrue(any(a["wc"] for a in self.places["arenas"].values()))

    def test_named_venues_exist(self):
        s = self.sectors()
        for n in ("Has Fırın", "Şen Bakkal", "Ak Eczane", "Öz Nalbur", "Gül Lokanta",
                  "Çınaraltı Kıraathane", "Arasta"):
            self.assertIn(n, s)


class Generator(unittest.TestCase):
    def test_deterministic_and_committed(self):
        import build_town

        a = build_town.render("cinarli")
        b = build_town.render("cinarli")
        self.assertEqual(a, b)
        self.assertIn("places.json", a)
        before = {rel: sha(f"{ASSETS}/the_ville/matrix/{rel}") for rel in THE_VILLE_HASHES}
        for rel, text in a.items():
            with open(f"{ASSETS}/cinarli/matrix/{rel}", encoding="utf-8", newline="") as f:
                self.assertEqual(f.read(), text, rel)
        self.assertEqual(before, THE_VILLE_HASHES)

    def test_unknown_town_is_refused(self):
        import build_town

        with self.assertRaises(SystemExit):
            build_town.main(["nowhere"])


if __name__ == "__main__":
    unittest.main()
