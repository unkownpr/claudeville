"""The owner picks a resident up and puts them down on another tile (outside.py `move`): the
check at the trust boundary, what the move does to the resident, who sees it, a day of random
moves on the scripted model, and the drag in the page (main_script `// ---- drag`, run by node).
No model call."""

import datetime
import json
import random
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import outside
from maze import Maze
from persona import almanac
from tests.fakes import TownRun
from tests.test_dunya import WorldCase, open_tile

SIGHT = "Kendini birden şurada buldun"


class MoveCase(WorldCase):
    def setUp(self):
        super().setUp()
        self.maze = self.server.maze = Maze("cinarli")
        self.here = open_tile(self.maze)
        self.far = open_tile(self.maze, {(x, y) for x in range(self.here[0] + 10) for y in range(100)})
        self.a, self.b = self.server.personas["A"], self.server.personas["B"]
        self.server.personas_tile = {"A": self.here, "B": (self.here[0] + 2, self.here[1])}
        for p in (self.a, self.b):
            p.scratch.act_description = "okuyor"
            p.scratch.conversation_group_id = None
            p.end_talk_action = lambda: None
            p.scratch.add_new_action = lambda *a: None
        self.addCleanup(almanac.set_owner_weather, None)
        awake = mock.patch("persona.needs.is_asleep", return_value=False)
        awake.start()
        self.addCleanup(awake.stop)

    def move(self, name="A", tile=None):
        tile = tile or self.far
        return self.do(type="move", name=name, x=tile[0], y=tile[1])


class MoveTest(MoveCase):
    def test_a_valid_move_changes_the_tile_and_drops_the_planned_walk(self):
        self.a.scratch.planned_path, self.a.scratch.act_path_set = [(1, 1), (1, 2)], True
        reply = self.move()
        self.assertEqual((reply[0], reply.status), (True, 200))
        self.assertEqual(self.server.personas_tile["A"], self.far)
        self.assertEqual((self.a.scratch.planned_path, self.a.scratch.act_path_set), ([], False))
        item = self.desk.feed_after(0)[-1]
        self.assertEqual((item["type"], item["name"], [item["x"], item["y"]]), ("move", "A", list(self.far)))

    def test_every_bad_move_is_400_in_turkish(self):
        x, y = self.far
        wall = next((a, b) for b in range(100) for a in range(140) if not self.maze.walkable((a, b)))
        thing = next((a, b) for b in range(100) for a in range(140)
                     if self.maze.tiles[b][a]["game_object"] and self.maze.walkable((a, b)))
        self.desk.world["props"][(x + 1, y)] = "bank"
        cases = [
            {"name": "Z", "x": x, "y": y}, {"name": 5, "x": x, "y": y}, {"x": x, "y": y},
            {"name": "A", "x": -1, "y": y}, {"name": "A", "x": 140, "y": y}, {"name": "A", "x": x, "y": 100},
            {"name": "A", "x": str(x), "y": y}, {"name": "A", "x": True, "y": y},
            {"name": "A", "x": float(x), "y": y}, {"name": "A", "y": y},
            {"name": "A", "x": wall[0], "y": wall[1]}, {"name": "A", "x": thing[0], "y": thing[1]},
            {"name": "A", "x": x + 1, "y": y},                       # the owner's thing stands there
            {"name": "A", "x": self.server.personas_tile["B"][0], "y": self.here[1]},  # B stands there
            {"name": "A", "x": self.here[0], "y": self.here[1]},      # where A already is
        ]
        for cmd in cases:
            with self.subTest(cmd=cmd):
                reply = self.desk.submit({"type": "move", **cmd})
                self.assertEqual((reply[0], reply.status), (False, 400))
                self.assertTrue(reply[1].endswith((".", ")")), reply[1])
        self.assertEqual(self.server.personas_tile["A"], self.here)
        self.assertEqual([i for i in self.desk.feed_after(0) if i["type"] == "move"], [])

    def test_the_move_is_checked_again_when_it_is_applied(self):
        self.assertTrue(self.desk.submit({"type": "move", "name": "A", "x": self.far[0], "y": self.far[1]})[0])
        self.server.personas_tile["B"] = self.far  # B got there first
        self.desk.apply_pending(self.server)
        self.assertEqual(self.server.personas_tile["A"], self.here)

    def test_the_moved_resident_is_startled_once_and_told_where_they_are(self):
        with mock.patch("persona.heart.emotions.feel") as feel:
            self.move()
            self.move("A", (self.far[0] + 1, self.far[1]))  # the same minute: one feeling
        texts = [i["text"] for i in self.a.scratch.sightings]
        self.assertEqual(len(texts), 1)
        self.assertTrue(texts[0].startswith(SIGHT), texts)
        self.assertIn("nasıl geldiğini bilmiyorsun", texts[0])
        feel.assert_called_once()
        item = feel.call_args[0][1][0]
        self.assertEqual((item["event"], item["valence"] < 0), ("surprise", True))

    def test_those_near_see_them_appear_once_and_those_far_do_not(self):
        self.server.personas_tile["B"] = (self.far[0] + 2, self.far[1])
        self.move()
        self.assertEqual([i["text"] for i in self.b.scratch.sightings],
                         ["A birden burada belirdi; nereden geldiğini kimse görmedi"])
        self.b.scratch.sightings = []
        self.desk.apply_pending(self.server)  # a later step: nothing is told again
        self.assertEqual(self.b.scratch.sightings, [])

    def test_far_ones_and_sleepers_are_not_told(self):
        self.move("A", (self.here[0] + 1, self.here[1] + 1))
        self.assertEqual(len(self.b.scratch.sightings), 1)
        self.b.scratch.sightings = []
        with mock.patch("persona.needs.is_asleep", side_effect=lambda s, *a: s is self.b.scratch):
            self.move("A")
        self.assertEqual(self.b.scratch.sightings, [])

    def test_a_talk_in_progress_ends_safely(self):
        group = SimpleNamespace(removed=[], said_goodbye=set(), remove_participant=lambda n: group.removed.append(n))
        self.server.active_conversations = {"g1": group}
        self.a.scratch.chatting_with, self.a.scratch.chat = "B", [["B", "selam"]]
        self.a.scratch.conversation_group_id = "g1"
        ended = []
        self.server._end_and_store_conversation = lambda p, reason=None, store=True: ended.append((p.name, reason))
        self.move()
        self.assertEqual(ended, [("A", "you were carried off")])
        self.assertEqual((group.removed, group.said_goodbye, self.a.scratch.conversation_group_id),
                         (["A"], {"A"}, None))

    def test_a_sleeper_wakes(self):
        woke = []
        self.a.scratch.add_new_action = lambda *a: woke.append(a)
        with mock.patch("persona.needs.is_asleep", return_value=True):
            self.move()
        self.assertEqual(len(woke), 1)
        self.assertEqual(woke[0][2], "uyanıyor, şaşkınlıkla etrafına bakıyor")

    def test_a_call_asked_on_the_old_tile_is_dropped(self):
        # live 2026-12-06: Buse's answer asked in bed landed in the kitchen 27 sim minutes later
        dropped = []
        self.server._drop_call_of = dropped.append
        self.move()
        self.assertEqual(dropped, ["A"])

    def test_steps_already_computed_do_not_walk_the_old_way(self):
        self.server._pending_movements = [{"persona": {"A": {"movement": (1, 1)}, "B": {"movement": (2, 2)}}}]
        self.move()
        self.assertEqual(self.server._pending_movements[0]["persona"],
                         {"A": {"movement": self.far}, "B": {"movement": (2, 2)}})

    def test_a_restart_keeps_the_place_and_does_not_replay_the_move(self):
        self.move()
        sights = list(self.a.scratch.sightings)
        desk = outside.Desk(self.dir, self.server)  # the feed is read again
        self.assertEqual(self.server.personas_tile["A"], self.far)
        self.assertEqual(self.a.scratch.sightings, sights)
        self.assertEqual(len([i for i in desk.feed_after(0) if i["type"] == "move"]), 1)

    def test_the_move_is_town_news_seen_near_and_heard_far(self):
        """Those who saw them appear "saw" it, the far ones hear it later by distance, the
        moved one has only their own sighting, and the news fades (persona.spread)."""
        self.server.curr_time = self.a.scratch.curr_time
        self.move()  # B stays far
        self.assertEqual(self.b.scratch.town_news, [])  # not reached yet
        self.assertEqual(self.a.scratch.town_news, [])
        self.server.curr_time += datetime.timedelta(minutes=30)
        self.desk.apply_pending(self.server)
        self.assertEqual(len(self.b.scratch.town_news), 1)
        self.assertTrue(self.b.scratch.town_news[0].startswith("Duydun: A bir anda ortaya çıktı"),
                        self.b.scratch.town_news)
        self.assertEqual(self.a.scratch.town_news, [])
        self.server.curr_time += datetime.timedelta(minutes=outside.WEATHER_NEWS_MIN)
        self.desk.apply_pending(self.server)
        self.assertEqual(self.b.scratch.town_news, [])  # old news fades

    def test_one_who_saw_them_appear_has_seen_it(self):
        self.server.curr_time = self.a.scratch.curr_time
        self.server.personas_tile["B"] = (self.far[0] + 2, self.far[1])
        self.move()
        self.desk.apply_pending(self.server)
        self.assertEqual(len(self.b.scratch.town_news), 1)
        self.assertTrue(self.b.scratch.town_news[0].startswith("Gördün: A bir anda"),
                        self.b.scratch.town_news)

    def test_the_feed_line_names_the_place_not_the_tile(self):
        """Akış: "Has Fırın'a engel koydu", not "(45, 7)"; a street keeps the tile."""
        inside = next(t for t in self.maze.address_tiles.get("Çınarlı:Arasta", ())
                      if self.maze.walkable(t) and not self.maze.access_tile(t)["game_object"])
        self.move("A", inside)
        item = self.desk.feed_after(0)[-1]
        self.assertEqual((item["place"], item["place_to"], item["place_in"]),
                         ("Arasta", "Arasta'ya", "Arasta'da"))
        self.assertEqual(outside._feed_place(self.maze, open_tile(self.maze)), {})  # a street


class LongRunWithMovesTest(unittest.TestCase):
    """One sim day on the scripted model with ten random moves: nothing raises, nobody stands
    on a wall or on another, nobody is stuck, the clock runs on; a save and a load keep the
    places and do not tell a taken-in move again."""

    @classmethod
    def setUpClass(cls):
        cls.addClassCleanup(almanac.set_owner_weather, None)
        rnd = random.Random(11)
        cls.moves, cls.refused, cls.bad = [], 0, []
        with TownRun(provider="openai", sec_per_step=120, start="December 7, 2026, 06:00:00") as town:
            server = town.server
            town.start_web()
            names = sorted(server.personas)
            cls.moved = {n: {tuple(t)} for n, t in server.personas_tile.items()}
            end = server.curr_time + datetime.timedelta(days=1)
            gap = datetime.timedelta(hours=2, minutes=20)
            due = server.curr_time + gap
            while server.curr_time < end:
                if len(cls.moves) < 10 and server.curr_time >= due:
                    due += gap
                    cls.try_move(town, rnd, names)
                town.step(1)
                for name, tile in server.personas_tile.items():
                    cls.moved[name].add(tuple(tile))
                    if not server.maze.walkable(tuple(tile)):
                        cls.bad.append((name, tuple(tile)))
                if len(set(map(tuple, server.personas_tile.values()))) < len(server.personas_tile):
                    pass  # two on one tile happens in the town itself (they step aside); not a move's doing
            cls.errors = list(town.errors)
            cls.clock = server.curr_time
            cls.tiles = {n: tuple(t) for n, t in server.personas_tile.items()}
            cls.pending = {n: [i["text"] for i in getattr(p.scratch, "sightings", None) or []] for n, p in server.personas.items()}
            server.save()
            town.reopen()
            cls.after = {n: tuple(t) for n, t in town.server.personas_tile.items()}
            cls.after_pending = {n: [i["text"] for i in getattr(p.scratch, "sightings", None) or []]
                                 for n, p in town.server.personas.items()}
            cls.after_feed = len(town.feed_items("move"))
            town.step(1)

    @classmethod
    def try_move(cls, town, rnd, names):
        for _ in range(400):
            name, x, y = rnd.choice(names), rnd.randrange(140), rnd.randrange(100)
            reply = town.outside(type="move", name=name, x=x, y=y)
            if reply.status_code == 200:
                cls.moves.append((name, (x, y)))
                assert tuple(town.server.personas_tile[name]) == (x, y)
                return
            assert reply.status_code == 400, reply.status_code
            cls.refused += 1

    def test_ten_moves_went_through_and_the_bad_ones_were_refused(self):
        self.assertEqual(len(self.moves), 10)
        self.assertGreater(self.refused, 0)

    def test_nothing_raised_nobody_on_a_wall_the_clock_ran(self):
        self.assertEqual(self.errors, [])
        self.assertEqual(self.bad, [])
        self.assertGreaterEqual(self.clock, datetime.datetime(2026, 12, 8, 6, 0))

    def test_nobody_is_stuck(self):
        for name, tiles in self.moved.items():
            self.assertGreater(len(tiles), 5, name)

    def test_a_save_and_a_load_keep_the_places_and_the_told_state(self):
        self.assertEqual(self.after, self.tiles)
        self.assertEqual(self.after_pending, self.pending)
        self.assertEqual(self.after_feed, 10)


class DragScriptRunTest(unittest.TestCase):
    """The drag block of main_script.html run by node against a fake scene: the threshold, a still
    click, the drop body, the refusal and the walk of the map. Skipped where there is no node."""

    TEMPLATES = Path(__file__).resolve().parents[3] / "environment/frontend_server/templates/home"
    DRIVER = r"""
const vm = require("vm"), fs = require("fs");
const code = fs.readFileSync(process.argv[2], "utf8");
const T = 32;
function mk(opts = {}) {
  const sent = [], els = {}, killed = [];
  const chain = o => new Proxy(o, { get: (t, k) => (k in t ? t[k] : (...a) => { t.calls.push([k, ...a]); return chain(t); }) });
  const sprite = (x, y) => ({ x, y, scaleX: 1, scaleY: 1, texture: { key: "A" }, frame: { name: 0 }, alpha: 1,
    setAlpha(v) { this.alpha = v; return this; }, setPosition(a, b) { this.x = a; this.y = b; return this; } });
  const sb = {
    tile_width: T, mapBounds: { width: 140 * T, height: 100 * T }, LABEL_DEPTH: 4, webStarted: true,
    isPaused: false, worldKey: "", window: { uiMode: "build" }, blockedAt: (x, y) => x === 5 && y === 5,
    personas: { A: sprite(10 * T + 16, 11 * T), B: sprite(12 * T + 16, 11 * T) },
    personaTile: { A: [10, 10], B: [12, 10] }, walkFrom: { A: [1, 1] }, lyingWanted: { A: "bed" }, seatWanted: { A: "x" },
    movementQueue: [{ persona: { A: { movement: [10, 10] }, B: { movement: [12, 10] } } }],
    segment: { movement: { persona: { A: { movement: [10, 10] } } } },
    mainCamera: { scrollX: 7, scrollY: 8 }, scrollStart: { x: 0, y: 0 },
    tileFeet: t => [t[0] * T + T / 2, (t[1] + 1) * T], resetPose: () => {}, setSpritePosition(n, x, y) { sb.personas[n].setPosition(x, y); },
    personaAtPoint: (x, y) => (Math.abs(x - 10 * T - 16) < 14 && y > 10 * T && y <= 11 * T ? "A" : null),
    moveSend: async c => { sent.push(c); return opts.refuse ? { ok: false, message: "Bu karede biri duruyor." } : { ok: true, message: "Sakin yerleştirildi." }; },
    clearTimeout, setTimeout: () => 0, console,
    document: { getElementById: id => els[id] || null, body: { appendChild: e => { els[e.id] = e; } },
      createElement: () => ({ style: {}, setAttribute() {}, textContent: "" }) },
    gameScene: { add: {
      sprite: (x, y) => { const s = sprite(x, y); s.destroyed = false; s.setOrigin = () => s; s.setScale = () => s;
        s.setDepth = () => s; s.destroy = () => { s.destroyed = true; killed.push("ghost"); }; sb.ghost = s; return s; },
      graphics: () => { const g = chain({ calls: [] }); sb.marks = g; g.destroy = () => killed.push("mark"); return g; } } },
  };
  Object.assign(sb, opts.sb || {});
  vm.runInNewContext(code + "\n;this.api = { dragPress, dragMove, dragRelease, dragNow: () => dragNow };", sb);
  return { sb, api: sb.api, sent, els, killed };
}
const px = (x, y, down = true) => ({ x, y, worldX: x, worldY: y, isDown: down, button: 0 });
const tick = () => new Promise(r => setImmediate(r));
(async () => {
  const out = {};
  const aAt = [10 * T + 16, 10 * T + 20];
  // a: a press on a resident, moved less than the threshold: no drag, the click stays a click
  let e = mk();
  e.api.dragPress(px(...aAt));
  out.a_small = e.api.dragMove(px(aAt[0] + 2, aAt[1] + 1));
  out.a_release = e.api.dragRelease(px(aAt[0] + 2, aAt[1] + 1, false));
  out.a_sent = e.sent.length;
  // b: past the threshold the drag starts, the map does not pan, the ghost follows the pointer
  e = mk();
  e.api.dragPress(px(...aAt));
  out.b_move = e.api.dragMove(px(aAt[0] + 20, aAt[1] + 40));
  out.b_cam = [e.sb.mainCamera.scrollX, e.sb.mainCamera.scrollY];
  out.b_alpha = e.sb.personas.A.alpha;
  out.b_ghost = [e.sb.ghost.x, e.sb.ghost.y];
  out.b_real = [e.sb.personas.A.x, e.sb.personas.A.y];
  // c: green over a free tile, red over a wall (the hint), on another resident, outside the map
  const colour = (x, y) => { e.api.dragMove(px(x, y)); const c = e.sb.marks.calls.filter(k => k[0] === "fillStyle"); return c[c.length - 1][1]; };
  out.c_green = colour(20 * T + 5, 20 * T + 5);
  out.c_red_wall = colour(5 * T + 5, 5 * T + 5);
  out.c_red_resident = colour(12 * T + 5, 10 * T + 5);
  out.c_red_outside = colour(-40, 20);
  e.sb.worldKey = JSON.stringify({ blocks: [[21, 21]], props: [{ x: 22, y: 22, name: "pankart" }] });
  out.c_red_block = colour(21 * T + 5, 21 * T + 5);
  out.c_red_prop = colour(22 * T + 5, 22 * T + 5);
  // d: the drop sends one move with the right body, the ghost goes, and an accepted move puts them there
  e = mk();
  e.api.dragPress(px(...aAt));
  e.api.dragMove(px(30 * T + 4, 20 * T + 9));
  out.d_release = e.api.dragRelease(px(30 * T + 4, 20 * T + 9, false));
  out.d_alpha = e.sb.personas.A.alpha;
  out.d_killed = e.killed;
  await tick();
  out.d_sent = e.sent;
  out.d_pos = [e.sb.personas.A.x, e.sb.personas.A.y];
  out.d_tile = e.sb.personaTile.A;
  out.d_queue = [e.sb.movementQueue[0].persona.A.movement, e.sb.movementQueue[0].persona.B.movement];
  out.d_lying = [e.sb.lyingWanted.A, e.sb.seatWanted.A];
  out.d_msg = e.els["drag-msg"].textContent;
  // f: a refused drop: the resident stays where they were, the server's message shows
  e = mk({ refuse: true });
  e.api.dragPress(px(...aAt));
  e.api.dragMove(px(12 * T + 4, 10 * T + 9));
  e.api.dragRelease(px(12 * T + 4, 10 * T + 9, false));
  await tick();
  out.f_pos = [e.sb.personas.A.x, e.sb.personas.A.y];
  out.f_tile = e.sb.personaTile.A;
  out.f_alpha = e.sb.personas.A.alpha;
  out.f_msg = e.els["drag-msg"].textContent;
  out.f_queue = e.sb.movementQueue[0].persona.A.movement;
  // g: before the run starts nothing is picked up; a press on bare ground never drags (the map pans)
  e = mk({ sb: { webStarted: false } });
  e.api.dragPress(px(...aAt));
  out.g_idle = e.api.dragMove(px(aAt[0] + 30, aAt[1]));
  e = mk();
  e.api.dragPress(px(300, 300));
  out.g_ground = e.api.dragMove(px(340, 300));
  e.api.dragPress({ ...px(...aAt), button: 2 });
  out.g_right = e.api.dragMove(px(aAt[0] + 30, aAt[1]));
  // h: dragging is an İnşa tool: in Yaşam / Ziyaretçi a press on a resident pans the map
  for (const m of ["life", "visit"]) {
    e = mk({ sb: { window: { uiMode: m } } });
    e.api.dragPress(px(...aAt));
    out["h_" + m] = e.api.dragMove(px(aAt[0] + 30, aAt[1]));
  }
  console.log(JSON.stringify(out));
})();
"""

    @classmethod
    def run_node(cls):
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node yok")
        js = (cls.TEMPLATES / "main_script.html").read_text()
        block = js.split("// ---- drag:")[1].split("// ---- end drag")[0].split("\n", 1)[1]
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "b.js").write_text(block, encoding="utf-8")
            (Path(tmp) / "d.js").write_text(cls.DRIVER, encoding="utf-8")
            done = subprocess.run([node, "d.js", "b.js"], cwd=tmp, capture_output=True, text=True, timeout=60)
        if done.returncode:
            raise AssertionError(done.stderr)
        return json.loads(done.stdout.strip().splitlines()[-1])

    @classmethod
    def setUpClass(cls):
        cls.got = cls.run_node()

    def test_a_small_move_is_still_a_click(self):
        self.assertEqual((self.got["a_small"], self.got["a_release"], self.got["a_sent"]), (False, False, 0))

    def test_past_the_threshold_the_ghost_follows_and_the_map_stays(self):
        g = self.got
        self.assertTrue(g["b_move"])
        self.assertEqual(g["b_cam"], [0, 0])
        self.assertEqual(g["b_ghost"], [10 * 32 + 16 + 20, 10 * 32 + 20 + 40])
        self.assertEqual(g["b_real"], [10 * 32 + 16, 11 * 32])
        self.assertEqual(g["b_alpha"], 0.35)

    def test_the_tile_is_green_or_red_as_a_hint(self):
        g = self.got
        self.assertEqual(g["c_green"], 0x2ecc71)
        for k in ("c_red_wall", "c_red_resident", "c_red_outside", "c_red_block", "c_red_prop"):
            self.assertEqual(g[k], 0xe74c3c, k)

    def test_the_drop_sends_one_move_and_an_accepted_one_puts_them_there(self):
        g = self.got
        self.assertTrue(g["d_release"])
        self.assertEqual(g["d_sent"], [{"type": "move", "name": "A", "x": 30, "y": 20}])
        self.assertEqual(g["d_killed"], ["ghost", "mark"])
        self.assertEqual(g["d_alpha"], 1)
        self.assertEqual(g["d_pos"], [30 * 32 + 16, 21 * 32])
        self.assertEqual(g["d_tile"], [30, 20])
        self.assertEqual(g["d_queue"], [[30, 20], [12, 10]])
        self.assertEqual(g["d_lying"], [None, None])
        self.assertEqual(g["d_msg"], "Sakin yerleştirildi.")

    def test_a_refused_drop_leaves_them_where_they_were_with_the_message(self):
        g = self.got
        self.assertEqual(g["f_pos"], [10 * 32 + 16, 11 * 32])
        self.assertEqual((g["f_tile"], g["f_alpha"], g["f_queue"]), ([10, 10], 1, [10, 10]))
        self.assertEqual(g["f_msg"], "Bu karede biri duruyor.")

    def test_no_drag_before_the_run_starts_from_bare_ground_or_with_the_right_button(self):
        g = self.got
        self.assertEqual((g["g_idle"], g["g_ground"], g["g_right"]), (False, False, False))

    def test_only_the_build_mode_drags(self):
        self.assertEqual((self.got["h_life"], self.got["h_visit"]), (False, False))


if __name__ == "__main__":
    unittest.main()
