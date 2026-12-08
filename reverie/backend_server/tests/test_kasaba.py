"""The Çınarlı cast and its two start bases (no Claude calls).

reverie/build_town.py --bases writes storage/base/cinarli_n16 and cinarli_n6 from
reverie/towns/cinarli.json (cast) and the cinarli matrix; the_ville stays byte for byte.
"""

import datetime
import hashlib
import json
import os
import re
import sys
import unittest
from urllib.parse import quote, unquote_to_bytes

from maze import Maze
from persona.memory_structures.associative_memory import AssociativeMemory
from persona.memory_structures.scratch import Scratch
from persona.memory_structures.spatial_memory import MemoryTree

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "../../.."))
FRONT = os.path.join(REPO, "environment/frontend_server")
ASSETS = os.path.join(FRONT, "static_dirs/assets")
BASES = os.path.join(FRONT, "storage/base")
CHARS = os.path.join(ASSETS, "characters")
sys.path.insert(0, os.path.join(REPO, "reverie"))

WORLD = "Çınarlı"
SETS = {"cinarli_n16": 16, "cinarli_n8": 8, "cinarli_n6": 6}
TR_LETTERS = re.compile("[şıçğöüŞİÇĞÖÜ]")
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

# Digest of every file under each tree (relative path + bytes), taken before WP12 wrote anything
# the_ville sets the start panel offers carry soul_parts (persona/soul.py, 2026-12-06)
THE_VILLE_TREES = {
    "storage/base/the_ville_n10": "313a30b1b537d300100d527a588b34d8dc898428bc8696046bc9f11a4ee70f16",
    "storage/base/the_ville_n25": "1e8928c67840628c80e33eadfc4d2b6cd5010da136a5a68391d7086257cff3ce",
    "storage/base/the_ville_isabella_maria_klaus":
        "1334e222abafe644f4686f5cc4f935552feb67e44a7c74e952abc973b1e13ed3",
    "static_dirs/assets/the_ville": "a2bc027009f672b223f3063da34b44520299188a7248461cd58fe967a4fe850f",
}
# The 25 sprite sheets that existed before WP12 (name + bytes)
OLD_SPRITES = "8c07e4a47bac68484b282f3e7da7a9a4f2fb2a8a2dbc8a2345d4dc489e1f4e40"


def tree_digest(root):
    h = hashlib.sha256()
    for r, dirs, files in os.walk(root):
        dirs.sort()
        for f in sorted(files):
            p = os.path.join(r, f)
            with open(p, "rb") as fh:
                h.update(os.path.relpath(p, root).encode() + b"\0" + fh.read() + b"\0")
    return h.hexdigest()


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def meta(base):
    return load_json(f"{BASES}/{base}/reverie/meta.json")


def scratch(base, name):
    return Scratch(f"{BASES}/{base}/personas/{name}/bootstrap_memory/scratch.json")


def sprite_file(name):
    return os.path.join(CHARS, name.replace(" ", "_") + ".png")


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.maze = Maze("cinarli")
        cls.places = load_json(f"{ASSETS}/cinarli/matrix/places.json")
        cls.town = load_json(os.path.join(REPO, "reverie/towns/cinarli.json"))
        cls.names16 = meta("cinarli_n16")["persona_names"]
        cls.names6 = meta("cinarli_n6")["persona_names"]

    def bed_arenas(self):
        bed = self.places["objects"]["bed"]
        return {
            f'{t["sector"]}:{t["arena"]}'
            for row in self.maze.tiles
            for t in row
            if t["game_object"] == bed
        }


class BasesLoad(Fixture):
    def test_meta(self):
        for base, n in SETS.items():
            m = meta(base)
            self.assertEqual(m["maze_name"], "cinarli")
            self.assertEqual(m["fork_sim_code"], f"base_{base}")
            self.assertEqual(m["sec_per_step"], 10)
            self.assertEqual(m["step"], 0)
            self.assertEqual(len(m["persona_names"]), n)
            self.assertEqual(len(set(m["persona_names"])), n)
            start = datetime.datetime.strptime(m["curr_time"], "%B %d, %Y, %H:%M:%S")
            self.assertEqual(start.weekday(), 0, "the town starts on a Monday")
            for name in m["persona_names"]:  # R2b: the start day is a working day for everyone
                shifts = (scratch(base, name).job or {}).get("shifts") or []
                self.assertTrue(not shifts or any(start.weekday() in x["days"] for x in shifts),
                                (base, name))
            self.assertEqual(m["start_date"], f"{start.strftime('%B')} {start.day}, {start.year}")
            folders = sorted(os.listdir(f"{BASES}/{base}/personas"))
            self.assertEqual(folders, sorted(m["persona_names"]))

    def test_every_persona_loads(self):
        for base in SETS:
            for name in meta(base)["persona_names"]:
                root = f"{BASES}/{base}/personas/{name}/bootstrap_memory"
                s = scratch(base, name)
                self.assertEqual(s.name, name)
                self.assertEqual(f"{s.first_name} {s.last_name}", name)
                self.assertIsInstance(s.age, int)
                for field in (s.innate, s.learned, s.currently, s.lifestyle, s.soul, s.daily_plan_req):
                    self.assertTrue(field and field.strip(), (name, field))
                self.assertIsNone(s.curr_time)
                self.assertIsNone(s.curr_tile)
                self.assertTrue(MemoryTree(f"{root}/spatial_memory.json").tree)
                AssociativeMemory(f"{root}/associative_memory")
                self.assertEqual(load_json(f"{root}/associative_memory/nodes.json"), {})

    def test_environment_positions_are_in_the_residents_own_room(self):
        for base in SETS:
            env = load_json(f"{BASES}/{base}/environment/0.json")
            self.assertEqual(set(env), set(meta(base)["persona_names"]))
            for name, pos in env.items():
                self.assertEqual(pos["maze"], "cinarli")
                tile = self.maze.tiles[pos["y"]][pos["x"]]
                self.assertFalse(tile["collision"], name)
                home = scratch(base, name).living_area
                self.assertEqual(f'{tile["world"]}:{tile["sector"]}:{tile["arena"]}', home, name)

    def test_every_address_resolves_in_the_cinarli_maze(self):
        tiles = self.maze.address_tiles
        for base in SETS:
            for name in meta(base)["persona_names"]:
                s = scratch(base, name)
                self.assertIn(s.living_area, tiles, (name, s.living_area))
                self.assertTrue(s.living_area.startswith(f"{WORLD}:"))
                tree = MemoryTree(
                    f"{BASES}/{base}/personas/{name}/bootstrap_memory/spatial_memory.json"
                ).tree
                self.assertEqual(set(tree), {WORLD})
                for sector, arenas in tree[WORLD].items():
                    self.assertIn(f"{WORLD}:{sector}", tiles, (name, sector))
                    for arena, objects in arenas.items():
                        self.assertIn(f"{WORLD}:{sector}:{arena}", tiles, (name, sector, arena))
                        for obj in objects:
                            self.assertIn(f"{WORLD}:{sector}:{arena}:{obj}", tiles, (name, obj))

    def test_spatial_memory_has_own_home_and_every_public_place_but_no_other_private_home(self):
        public = {n for n, p in self.places["sectors"].items() if not p["private"]}
        for base in SETS:
            for name in meta(base)["persona_names"]:
                tree = MemoryTree(
                    f"{BASES}/{base}/personas/{name}/bootstrap_memory/spatial_memory.json"
                ).tree[WORLD]
                home_sector = scratch(base, name).living_area.split(":")[1]
                self.assertTrue(public <= set(tree), (name, public - set(tree)))
                self.assertIn(home_sector, tree)
                for sector in set(tree) - public - {home_sector}:
                    self.fail(f"{name} knows the private place {sector}")

    def test_everyone_has_a_bed_in_their_own_room(self):
        beds = self.bed_arenas()
        bed = self.places["objects"]["bed"]
        for base in SETS:
            homes = []
            for name in meta(base)["persona_names"]:
                s = scratch(base, name)
                _, sector, arena = s.living_area.split(":")
                self.assertIn(f"{sector}:{arena}", beds, (name, s.living_area))
                self.assertTrue(self.places["arenas"][f"{sector}:{arena}"]["bedroom"])
                tree = MemoryTree(
                    f"{BASES}/{base}/personas/{name}/bootstrap_memory/spatial_memory.json"
                ).tree
                self.assertIn(bed, tree[WORLD][sector][arena], name)
                homes.append(s.living_area)
            self.assertEqual(len(set(homes)), len(homes), "two residents share one room")


class Cast(Fixture):
    def test_jobs_follow_the_new_schema(self):
        sectors = set(self.places["sectors"])
        for name in self.names16:
            job = scratch("cinarli_n16", name).job
            self.assertEqual(set(job) - {"owns"}, {"title", "shifts", "daily_income", "rent_per_day"}, name)
            self.assertTrue(job["title"])
            self.assertIsInstance(job["daily_income"], (int, float))
            self.assertIsInstance(job["rent_per_day"], (int, float))
            self.assertIn("shifts", job)
            self.assertNotIn("words", job)
            self.assertNotIn("wage_per_hour", job)
            for sector in job.get("owns", []):
                self.assertIn(sector, sectors)
            for sh in job["shifts"]:
                self.assertEqual(set(sh), {"at", "from", "to", "days", "wage"}, name)
                self.assertIn(sh["at"], sectors, name)
                self.assertRegex(sh["from"], HHMM)
                self.assertRegex(sh["to"], HHMM)
                self.assertLess(sh["from"], sh["to"], "a shift stays inside one day")
                self.assertTrue(sh["days"] and set(sh["days"]) <= set(range(7)), name)
                self.assertGreaterEqual(sh["wage"], 0)
            self.assertGreater(scratch("cinarli_n16", name).money, 0)

    def test_every_counter_venue_and_the_restaurant_have_an_owner_in_the_cast(self):
        owners = {}
        for name in self.names16:
            for sector in scratch("cinarli_n16", name).job.get("owns", []):
                self.assertNotIn(sector, owners, f"{sector} has two owners")
                owners[sector] = name
        tills = {n for n, p in self.places["sectors"].items() if p["service"] == "counter"}
        self.assertEqual(len(tills), 5)
        self.assertLessEqual(tills | {"Gül Lokanta"}, set(owners))
        for sector, owner in owners.items():
            at = {sh["at"] for sh in scratch("cinarli_n16", owner).job["shifts"]}
            self.assertIn(sector, at, f"{owner} never works at {sector}")

    def test_trades_present(self):
        titles = " ".join(scratch("cinarli_n16", n).job["title"] for n in self.names16).lower()
        for trade in ("fırıncı", "çırağ", "bakkal", "eczacı", "nalbur", "lokantacı", "aşçı",
                      "garson", "kıraathane", "öğretmen", "muhtar", "emekli", "öğrenci",
                      "terzi", "berber"):
            self.assertIn(trade, titles)

    def test_everyone_has_an_errand_at_a_real_place(self):
        words = set()
        for sector, info in self.places["sectors"].items():
            words |= {a.lower() for a in info["aliases"]} | {sector.lower()}
        for name in self.names16:
            s = scratch("cinarli_n16", name)
            self.assertEqual(len(s.daily_req), 1, name)
            errand = s.daily_req[0].lower()
            self.assertTrue(any(w in errand for w in words), (name, errand))
            self.assertIn(errand, s.daily_plan_req.lower())

    def test_sleep_and_wake_times_exist(self):
        for name in self.names16:
            s = scratch("cinarli_n16", name)
            bed, wake = s.temperament["sleep_hours"]
            self.assertTrue(0 <= bed <= 24 and 0 <= wake <= 12, name)
            self.assertEqual(s.wake_up_hour, wake, name)

    def test_names_are_turkish_and_some_need_special_letters(self):
        self.assertEqual(len(self.names16), 16)
        self.assertEqual(sum(1 for n in self.names16 if TR_LETTERS.search(n)) >= 3, True)

    def test_n6_is_a_subset_with_the_same_people_and_no_stranger_in_its_texts(self):
        self.assertLessEqual(set(self.names6), set(self.names16))
        self.assertEqual(self.names6[: len(self.names6)], [n for n in self.names16 if n in self.names6])
        self.assertEqual(len(self.names6), 6)
        titles = {n: scratch("cinarli_n16", n).job["title"].lower() for n in self.names6}
        for want in ("fırıncı", "bakkal", "kıraathane", "öğretmen", "emekli", "öğrenci"):
            self.assertTrue(any(want in t for t in titles.values()), want)
        absent = set(self.names16) - set(self.names6)
        for name in self.names6:
            a, b = scratch("cinarli_n16", name), scratch("cinarli_n6", name)
            for field in ("age", "innate", "living_area", "job", "money", "lifestyle", "temperament",
                          "daily_req"):
                self.assertEqual(getattr(a, field), getattr(b, field), (name, field))
            text = " ".join([b.learned, b.currently, b.soul, b.daily_plan_req, *b.daily_req])
            for other in absent:
                self.assertNotIn(other, text, f"{name} mentions {other}, who is not in n6")
        # the six know each other: every one names another of the six
        for name in self.names6:
            b = scratch("cinarli_n6", name)
            text = b.learned + b.currently
            self.assertTrue(any(o in text for o in self.names6 if o != name), name)

    def test_n16_ties_name_neighbours_and_relatives(self):
        ties = 0
        for name in self.names16:
            s = scratch("cinarli_n16", name)
            text = s.learned + s.currently
            ties += sum(1 for o in self.names16 if o != name and o in text)
        self.assertGreaterEqual(ties, 20)


class Sprites(Fixture):
    def test_each_resident_has_a_png_sprite_sheet_of_their_own(self):
        seen = {}
        for name in self.names16:
            path = sprite_file(name)
            self.assertTrue(os.path.isfile(path), path)
            with open(path, "rb") as f:
                data = f.read()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(int.from_bytes(data[16:20], "big"), 96, name)
            self.assertEqual(int.from_bytes(data[20:24], "big"), 128, name)
            digest = hashlib.sha256(data).hexdigest()
            self.assertNotIn(digest, seen, f"{name} looks like {seen.get(digest)}")
            seen[digest] = name

    def test_page_key_is_the_name_with_underscores(self):
        for name in self.names16:
            self.assertEqual(os.path.basename(sprite_file(name)), name.replace(" ", "_") + ".png")
            self.assertEqual(os.path.basename(sprite_file(name)).count(" "), 0)

    def test_static_get_returns_200_for_names_with_turkish_letters(self):
        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "frontend_server.settings")
        sys.path.insert(0, FRONT)
        import django

        django.setup()
        from django.contrib.staticfiles.handlers import StaticFilesHandler
        from django.core.wsgi import get_wsgi_application
        from django.test import RequestFactory

        app = StaticFilesHandler(get_wsgi_application())
        special = [n for n in self.names16 if TR_LETTERS.search(n)]
        self.assertTrue(special)
        for name in special:
            url = "/static/assets/characters/" + quote(name.replace(" ", "_") + ".png")
            got = {}
            environ = RequestFactory().get("/").environ
            # a WSGI server hands PATH_INFO over percent-decoded, as latin-1 text of the UTF-8 bytes
            environ["PATH_INFO"] = unquote_to_bytes(url).decode("iso-8859-1")
            body = b"".join(app(environ, lambda status, headers, got=got: got.update(s=status)))
            self.assertTrue(got["s"].startswith("200"), (name, got))
            self.assertEqual(body[:4], b"\x89PNG", name)


class Frozen(unittest.TestCase):
    def test_the_ville_bases_and_assets_are_byte_identical(self):
        for rel, want in THE_VILLE_TREES.items():
            self.assertEqual(tree_digest(os.path.join(FRONT, rel)), want, rel)

    def test_the_old_sprites_are_untouched(self):
        h = hashlib.sha256()
        for f in sorted(os.listdir(CHARS)):
            if f.endswith(".png") and f in OLD_FILES:
                with open(os.path.join(CHARS, f), "rb") as fh:
                    h.update(f.encode() + b"\0" + fh.read() + b"\0")
        self.assertEqual(h.hexdigest(), OLD_SPRITES)


OLD_FILES = {
    "Abigail_Chen.png", "Adam_Smith.png", "Arthur_Burton.png", "Ayesha_Khan.png",
    "Carlos_Gomez.png", "Carmen_Ortiz.png", "Eddy_Lin.png", "Francisco_Lopez.png",
    "Giorgio_Rossi.png", "Hailey_Johnson.png", "Isabella_Rodriguez.png", "Jane_Moreno.png",
    "Jennifer_Moore.png", "John_Lin.png", "Klaus_Mueller.png", "Latoya_Williams.png",
    "Maria_Lopez.png", "Mei_Lin.png", "Rajiv_Patel.png", "Ryan_Park.png", "Sam_Moore.png",
    "Tamara_Taylor.png", "Tom_Moreno.png", "Wolfgang_Schulz.png", "Yuriko_Yamamoto.png",
}


class Generator(unittest.TestCase):
    def test_deterministic_and_committed(self):
        import build_town

        a = build_town.render_bases("cinarli")
        b = build_town.render_bases("cinarli")
        self.assertEqual(a, b)
        self.assertEqual({k.split("/", 1)[0] for k in a}, set(SETS))
        for rel, text in a.items():
            with open(f"{BASES}/{rel}", encoding="utf-8", newline="") as f:
                self.assertEqual(f.read(), text, rel)
        # no stray file left behind in the generated bases
        for base in SETS:
            on_disk = set()
            for r, _, files in os.walk(f"{BASES}/{base}"):
                on_disk |= {os.path.relpath(os.path.join(r, f), BASES) for f in files}
            self.assertEqual(on_disk, {k for k in a if k.startswith(base + "/")})

    def test_sprites_come_from_existing_sheets_and_are_listed_in_the_cast(self):
        import build_town

        town = load_json(os.path.join(REPO, "reverie/towns/cinarli.json"))
        sources = [r["sprite"] for r in town["cast"]]
        self.assertEqual(len(set(sources)), 16)
        for src in sources:
            self.assertIn(src + ".png", OLD_FILES)
        self.assertTrue(callable(build_town.write_bases))

    def test_the_cast_does_not_leave_a_placeholder_house_name(self):
        town = load_json(os.path.join(REPO, "reverie/towns/cinarli.json"))
        for placeholder in ("Demirlerin", "Gamze", "Merve", "Can'ın", "Ayşe'nin", "Mehmet'in",
                            "Elif'in", "Hasan'ın", "Zeynep'in"):
            self.assertNotIn(placeholder, json.dumps(town, ensure_ascii=False), placeholder)

    def test_cli_accepts_bases_flag_and_refuses_the_ville(self):
        import build_town

        with self.assertRaises(SystemExit):
            build_town.main(["the_ville", "--bases"])
        with self.assertRaises(SystemExit):
            build_town.main(["cinarli", "--nonsense"])


if __name__ == "__main__":
    unittest.main()
