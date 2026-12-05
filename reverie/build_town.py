"""Build a town's matrix from the_ville's geometry and a Turkish name source.

Usage: python reverie/build_town.py cinarli

Reads the_ville's special_blocks, maze CSVs and maze_meta_info.json plus
reverie/towns/<town>.json, and writes environment/.../assets/<town>/matrix
(the same files Maze() reads, plus places.json). Pure stdlib and
deterministic: the same inputs give the same bytes. the_ville is only read.
"""

import csv
import io
import json
import os
import sys

REPO = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
ASSETS = os.path.join(REPO, "environment/frontend_server/static_dirs/assets")
SOURCE = os.path.join(ASSETS, "the_ville/matrix")
TOWNS = os.path.join(REPO, "reverie/towns")

MAZES = ("arena", "collision", "game_object", "sector", "spawning_location")
BLOCKS = ("arena", "game_object", "sector", "spawning_location", "world")


def _read(rel):
    with open(os.path.join(SOURCE, rel), encoding="utf-8", newline="") as f:
        return f.read()


def _rows(text):
    return [[c.strip() for c in row] for row in csv.reader(io.StringIO(text)) if row]


def _lines(rows):
    return "".join(", ".join(r) + "\n" for r in rows)


def _grid(text):
    return text.rstrip("\n").split(",")


def _join(cells):
    return ",".join(cells) + "\n"


def _tr(table, name, what):
    if name not in table:
        raise KeyError(f"cinarli.json has no {what} for {name!r}")
    return table[name]


def _injective(table, what):
    if len(set(table.values())) != len(table):
        raise ValueError(f"{what} names are not unique")


def render(town):
    """Return {path relative to <town>/matrix: file text} for the town."""
    path = os.path.join(TOWNS, f"{town}.json")
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    with open(path, encoding="utf-8") as f:
        src = json.load(f)
    world = src["world"]
    sectors, arenas, objects = src["sectors"], src["arenas"], src["objects"]
    overrides = src.get("arena_overrides", {})
    sp = src["split"]
    _injective(sectors, "sector")
    _injective(objects, "object")

    def arena_name(sector, arena):
        return overrides.get(sector, {}).get(arena) or _tr(arenas, arena, "arena")

    meta = _read("maze_meta_info.json")
    if '"the ville"' not in meta:
        raise ValueError("maze_meta_info.json has no world_name to rename")
    out = {"maze_meta_info.json": meta.replace('"the ville"', json.dumps(world, ensure_ascii=False))}

    grids = {k: _grid(_read(f"maze/{k}_maze.csv")) for k in MAZES}
    width = json.loads(meta)["maze_width"]

    # The market becomes two buildings: tiles left of the split are the pharmacy,
    # the untagged strip above its wall belongs to neither.
    sector_ids = {r[0]: r[-1] for r in _rows(_read("special_blocks/sector_blocks.csv"))}
    arena_ids = {r[0]: r[-1] for r in _rows(_read("special_blocks/arena_blocks.csv"))}
    market_id = next(k for k, v in sector_ids.items() if v == sp["sector"])
    store_id = next(k for k, v in arena_ids.items() if v == sp["arena"])
    for key, grid in (("sector", grids["sector"]), ("arena", grids["arena"])):
        old, new = (market_id, sp["new_sector_id"]) if key == "sector" else (store_id, sp["new_arena_id"])
        for i, cell in enumerate(grid):
            if cell.strip() != old:
                continue
            x, y = i % width, i // width
            if sp["untag"]["y"] == y and sp["untag"]["x_from"] <= x <= sp["untag"]["x_to"]:
                grid[i] = cell.replace(old, "0")
            elif x <= sp["max_x"]:
                grid[i] = cell.replace(old, new)
    for k in MAZES:
        out[f"maze/{k}_maze.csv"] = _join(grids[k])

    # Special blocks: translate each level, keep ids and row order.
    def sector_name(en):
        return _tr(sectors, en, "sector")

    arena_final = {}  # arena id -> final name
    for kind in BLOCKS:
        rows = _rows(_read(f"special_blocks/{kind}_blocks.csv"))
        new = []
        for r in rows:
            r = list(r)
            r[1] = world
            if kind == "sector":
                r[2] = sector_name(r[2])
            elif kind == "arena":
                r[3] = arena_name(r[2], r[3])
                arena_final[r[0]] = r[3]
                r[2] = sector_name(r[2])
            elif kind == "game_object":
                r[3] = _tr(objects, r[3], "object")
            elif kind == "spawning_location":
                r[3] = arena_name(r[2], r[3])
                r[2] = sector_name(r[2])
            new.append(r)
        if kind == "sector":
            new.append([sp["new_sector_id"], world, sp["new_sector"]])
        elif kind == "arena":
            new.append([sp["new_arena_id"], world, sp["new_sector"], sp["new_arena"]])
            arena_final[sp["new_arena_id"]] = sp["new_arena"]
        out[f"special_blocks/{kind}_blocks.csv"] = _lines(new)

    sector_tr = {k: sector_name(v) for k, v in sector_ids.items()}
    sector_tr[sp["new_sector_id"]] = sp["new_sector"]
    out["places.json"] = _places(src, grids, arena_final, sector_tr)
    return out


def _places(src, grids, arena_final, sector_tr):
    """places.json: the registry sectors plus bedroom/wc flags read off the maze."""
    obj_ids = {r[0]: r[-1] for r in _rows(_read("special_blocks/game_object_blocks.csv"))}
    found = {}  # 'sector:arena' -> english object names on it
    used = set()
    for s, a, o in zip(grids["sector"], grids["arena"], grids["game_object"]):
        s, a, o = s.strip(), a.strip(), o.strip()
        if s != "0":
            used.add(sector_tr[s])
        if a == "0":
            continue
        objs = found.setdefault(f"{sector_tr.get(s, '')}:{arena_final[a]}", set())
        if o != "0":
            objs.add(obj_ids[o])

    bed, toilet = src["bed_object"], src["toilet_object"]
    registry = src["places"]
    for n in used:
        if n not in registry:
            raise KeyError(f"cinarli.json places has no entry for {n!r}")
    doc = {
        "town": src["town"],
        "sectors": {n: registry[n] for n in sorted(used)},
        "arenas": {
            k: {"bedroom": bed in v, "wc": toilet in v} for k, v in sorted(found.items())
        },
        "objects": {"bed": src["objects"][bed], "toilet": src["objects"][toilet]},
    }
    return json.dumps(doc, ensure_ascii=False, indent=2) + "\n"


def write(town):
    files = render(town)
    root = os.path.join(ASSETS, town, "matrix")
    for rel, text in files.items():
        dest = os.path.join(root, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8", newline="") as f:
            f.write(text)
    return root


def main(argv):
    if len(argv) != 1:
        sys.exit("usage: python reverie/build_town.py <town>")
    town = argv[0]
    if town == "the_ville" or not os.path.isfile(os.path.join(TOWNS, f"{town}.json")):
        sys.exit(f"no town source reverie/towns/{town}.json")
    print(f"wrote {write(town)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
