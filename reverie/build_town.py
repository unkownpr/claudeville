"""Build a town's matrix from the_ville's geometry and a Turkish name source.

Usage: python reverie/build_town.py cinarli [--bases]

Reads the_ville's special_blocks, maze CSVs and maze_meta_info.json plus
reverie/towns/<town>.json, and writes environment/.../assets/<town>/matrix
(the same files Maze() reads, plus places.json). With --bases it also writes
the start bases of the town's cast (storage/base/<set>/, shaped like
the_ville_n10) and copies each resident's sprite sheet to
assets/characters/<Ad_Soyad>.png. Pure stdlib and deterministic: the same
inputs give the same bytes. the_ville and its bases are only read.
"""

import csv
import io
import json
import os
import re
import shutil
import sys

REPO = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
ASSETS = os.path.join(REPO, "environment/frontend_server/static_dirs/assets")
SOURCE = os.path.join(ASSETS, "the_ville/matrix")
TOWNS = os.path.join(REPO, "reverie/towns")
STORAGE = os.path.join(REPO, "environment/frontend_server/storage/base")
CHARACTERS = os.path.join(ASSETS, "characters")
TEMPLATE = os.path.join(STORAGE, "the_ville_n10")  # meta.json, scratch keys, empty memory files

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


def _json(doc):
    # ASCII escapes: Scratch and MemoryTree open their files without an encoding
    return json.dumps(doc, ensure_ascii=True, indent=2) + "\n"


def _template(rel):
    with open(os.path.join(TEMPLATE, rel), encoding="utf-8", newline="") as f:
        return f.read()


def _map(files):
    """The rendered maze as {sector: {arena: [objects]}} plus the grids, all by final name."""
    width = json.loads(files["maze_meta_info.json"])["maze_width"]
    names = {}
    for kind in ("sector", "arena", "game_object"):
        names[kind] = {r[0]: r[-1] for r in _rows(files[f"special_blocks/{kind}_blocks.csv"])}
    grid = {k: _grid(files[f"maze/{k}_maze.csv"]) for k in MAZES}
    tree = {}
    for s, a, o in zip(grid["sector"], grid["arena"], grid["game_object"]):
        s, a, o = s.strip(), a.strip(), o.strip()
        if s == "0" or a == "0":
            continue
        objs = tree.setdefault(names["sector"][s], {}).setdefault(names["arena"][a], [])
        if o != "0" and names["game_object"][o] not in objs:
            objs.append(names["game_object"][o])
    return width, names, grid, tree


def _start_tile(width, names, grid, sector, arena):
    """First walkable spawning tile (row by row) inside the resident's own room."""
    for i, (s, a, sp, c) in enumerate(
        zip(grid["sector"], grid["arena"], grid["spawning_location"], grid["collision"])
    ):
        s, a, sp, c = s.strip(), a.strip(), sp.strip(), c.strip()
        if sp != "0" and c == "0" and names["sector"].get(s) == sector and names["arena"].get(a) == arena:
            return {"x": i % width, "y": i // width}
    raise ValueError(f"no walkable spawning tile in {sector}:{arena}")


def _known(tree, places, home_sector, home_arena):
    """Spatial memory: every public place, the own home, and only the own bedroom."""
    out = {}
    for sector, arenas in tree.items():
        if places["sectors"][sector]["private"] and sector != home_sector:
            continue
        keep = {}
        for arena, objs in arenas.items():
            own = (sector, arena) == (home_sector, home_arena)
            if places["arenas"][f"{sector}:{arena}"]["bedroom"] and not own:
                continue
            keep[arena] = list(objs)
        out[sector] = keep
    return out


_SENTENCE = re.compile(r"(?<=[.!?;])\s+")  # sentences and "; " clauses
_LABEL = re.compile(r"^([A-Z][A-Za-z ]{0,30}:\s+)(.*)$")


def _absent(src, members):
    """Full and first names of the cast outside `members` (none for the whole cast)."""
    out = set()
    for c in src["cast"]:
        if c["name"] not in members:
            out |= {c["name"], c["name"].split()[0]}
    return [re.compile(rf"(?<!\w){re.escape(n)}(?!\w)") for n in sorted(out)]


def _without(text, absent):
    """`text` without the sentences (or "; " clauses) that name someone in `absent`; a
    "Label: ..." line keeps its label while a sentence of it is left, and goes whole when none is."""
    if not absent:
        return text
    lines = []
    for line in text.split("\n"):
        m = _LABEL.match(line)
        label, body = (m.group(1), m.group(2)) if m else ("", line)
        pieces = _SENTENCE.split(body)
        gone, skip = [], False
        for x in pieces:  # a clause after a dropped one leans on it ("...; he finds her stiff")
            gone.append(skip or any(p.search(x) for p in absent))
            skip = gone[-1] and x.endswith(";")
        kept = []
        for i, x in enumerate(pieces):
            if gone[i]:
                continue
            if x.endswith(";") and (i + 1 == len(pieces) or gone[i + 1]):
                x = x[:-1] + "."  # the clause after it went: end the sentence here
            kept.append(x)
        if any(x.strip() for x in kept):
            lines.append(label + " ".join(kept))
    return "\n".join(lines)


def _soul_parts(parts, absent):
    out = {}
    for key, value in parts.items():
        if isinstance(value, dict):  # insanlar: only people of this set
            out[key] = {n: _without(v, absent) for n, v in value.items()
                        if not any(p.search(n) for p in absent) and _without(v, absent)}
        elif isinstance(value, str):
            out[key] = _without(value, absent)
        else:
            out[key] = value
    return out


def _scratch(person, extra, src, members=(), base=""):
    s = json.loads(_template("personas/Klaus Mueller/bootstrap_memory/scratch.json"))
    first, last = person["name"].split(" ", 1)
    job = person["job"]
    errand = person["errand"]
    # a smaller set keeps every tie inside it: the sentences naming someone outside it go
    absent = [] if extra else _absent(src, members)
    s.update(
        daily_plan_req=f"{person['plan']}. Bugünkü iş: {errand}.",
        name=person["name"], first_name=first, last_name=last, age=person["age"],
        innate=person["innate"],
        learned=_without((person["learned"] + " " + person["learned_more"]).strip(), absent),
        currently=person["currently"],
        lifestyle=person["lifestyle"],
        living_area=f"{src['world']}:{person['home']}",
        daily_req=[errand],
        act_event=[person["name"], None, None],
        soul=_without(person["soul"], absent), temperament=person["temperament"],
        job=job, money=person["money"],
        wake_up_hour=person["temperament"]["sleep_hours"][1],
    )
    if person.get("voice"):  # tone examples; absent in older town files
        s["voice"] = person["voice"]
    if person.get("soul_parts"):  # the soul in parts (persona/soul.py)
        s["soul_parts"] = _soul_parts(person["soul_parts"], absent)
    # long-term goals; one about a person outside a smaller set could never be reached there
    # (a money goal may carry `targets`: {set: amount}, for a set whose town earns less or more)
    kept = []
    for g in person.get("goals", []):
        if extra or g.get("who") in (None, *members):
            targets = g.get("targets") or {}
            g = {k: v for k, v in g.items() if k != "targets"}
            g["target"] = targets.get(base, g["target"])
            kept.append(g)
    if kept:
        s["goals"] = kept
    return s


def render_bases(town):
    """Return {<set>/<path>: text} for each start base of the town's cast (sprites excluded)."""
    with open(os.path.join(TOWNS, f"{town}.json"), encoding="utf-8") as f:
        src = json.load(f)
    files = render(town)
    places = json.loads(files["places.json"])
    width, names, grid, tree = _map(files)
    cast = {c["name"]: c for c in src["cast"]}
    start = src["start"]
    out = {}
    for base, members in src["sets"].items():
        meta = json.loads(_template("reverie/meta.json"))
        meta.update(
            fork_sim_code=f"base_{base}", start_date=start["date"],
            curr_time=f"{start['date']}, {start['time']}", sec_per_step=start["sec_per_step"],
            maze_name=town, persona_names=list(members), step=0,
        )
        out[f"{base}/reverie/meta.json"] = _json(meta)
        env = {}
        for name in members:
            person = cast[name]
            home_sector, home_arena = person["home"].split(":")
            env[name] = {"maze": town, **_start_tile(width, names, grid, home_sector, home_arena)}
            root = f"{base}/personas/{name}/bootstrap_memory"
            extra = len(members) == len(cast)  # ties to people outside a smaller set are left out
            out[f"{root}/scratch.json"] = _json(_scratch(person, extra, src, members, base))
            out[f"{root}/spatial_memory.json"] = _json(
                {src["world"]: _known(tree, places, home_sector, home_arena)}
            )
            for rel in ("kw_strength.json", "nodes.json"):
                out[f"{root}/associative_memory/{rel}"] = _template(
                    f"personas/Klaus Mueller/bootstrap_memory/associative_memory/{rel}"
                )
        out[f"{base}/environment/0.json"] = _json(env)
    return out


def write_bases(town):
    """Write the bases (replacing earlier output) and copy the sprite sheets."""
    with open(os.path.join(TOWNS, f"{town}.json"), encoding="utf-8") as f:
        src = json.load(f)
    for base in src["sets"]:
        if not base.startswith(f"{town}_"):
            raise ValueError(f"base {base!r} must start with {town}_")
        shutil.rmtree(os.path.join(STORAGE, base), ignore_errors=True)
    for rel, text in render_bases(town).items():
        dest = os.path.join(STORAGE, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8", newline="") as f:
            f.write(text)
    for person in src["cast"]:
        shutil.copyfile(
            os.path.join(CHARACTERS, person["sprite"] + ".png"),
            os.path.join(CHARACTERS, person["name"].replace(" ", "_") + ".png"),
        )
    return STORAGE


def main(argv):
    flags = [a for a in argv if a.startswith("--")]
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 1 or set(flags) - {"--bases"}:
        sys.exit("usage: python reverie/build_town.py <town> [--bases]")
    town = args[0]
    if town == "the_ville" or not os.path.isfile(os.path.join(TOWNS, f"{town}.json")):
        sys.exit(f"no town source reverie/towns/{town}.json")
    print(f"wrote {write(town)}")
    if flags:
        print(f"wrote bases under {write_bases(town)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
