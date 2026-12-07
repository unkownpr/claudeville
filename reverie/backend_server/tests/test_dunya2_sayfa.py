"""Deney alanı 2 on the page, run by node: the Dünya tab's catalog, Kaldır / Duvar yık, Sakini taşı,
the card's Taşı, Elektrik kesintisi, Geri al and Hepsini temizle (outside_script); the world block
drawing icons, knocked-down walls and the light holes in the night (main_script `// ---- world`);
the drag block dragging a wall or a thing and the grab cursor (main_script `// ---- drag`)."""

import datetime
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import props
from persona import dayflow
from tests import test_dunya_sayfa, test_tasima
from tests.test_outside_page import render

TEMPLATES = test_tasima.DragScriptRunTest.TEMPLATES


def run_node(driver, files):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node yok")
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in files.items():
            (Path(tmp) / name).write_text(text, encoding="utf-8")
        (Path(tmp) / "d.js").write_text(driver, encoding="utf-8")
        done = subprocess.run([node, "d.js", *files], cwd=tmp, capture_output=True, text=True, timeout=60)
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout.strip().splitlines()[-1])


def block(name):
    js = (TEMPLATES / "main_script.html").read_text(encoding="utf-8")
    return js.split(f"// ---- {name}:")[1].split(f"// ---- end {name}")[0].split("\n", 1)[1]


def _night_curve():
    js = (TEMPLATES / "main_script.html").read_text(encoding="utf-8")
    return "\n" + js.split("let nightCurve")[1].split("const TR_MONTHS")[0].join(["let nightCurve", ""])


class PanelTest(unittest.TestCase):
    def test_the_world_pane_has_the_new_controls(self):
        # the İnşa tray lives in the command bar (home.html); Taşı stays on the resident's card
        html = render("outside_panel.html") + (TEMPLATES / "home.html").read_text(encoding="utf-8")
        for ident in ("world-catalog", "world-own", "world-hint", "world-power", "world-undo",
                      "world-clear", "sel-carry"):
            self.assertIn(f'id="{ident}"', html)
        for label in ('data-world-mode="carry"', "Sakini taşı", "sürükleyip taşıyabilirsin",
                      "Kendi eşyan", "Elektrik kesintisi", "Geri al", "Hepsini temizle",
                      "Duvar yık", ">Taşı<"):
            self.assertIn(label, html)


# the Dünya tab's driver with a richer DOM (children, a catalog in the world, confirm, dragSettle)
DRIVER = test_dunya_sayfa.WorldScriptRunTest.DRIVER.split("const tick = ")[0].replace(
    'const modes = ["block", "prop", "remove"]', 'const modes = ["block", "prop", "remove", "carry"]'
).replace(
    "world: { weather:",
    "world: { catalog: CATALOG, power: true, undo: true, breaks: [[2, 2]], weather:"
).replace(
    "const sandbox = { document: doc,",
    """const confirms = [], settled = [], placed = [];
let pressed = null, confirmAnswer = false;
const sandbox = { document: doc, confirm: q => { confirms.push(q); return confirmAnswer; },
  pressedResident: () => pressed,
  dragSettle: async (n, x, y) => { settled.push([n, x, y]); return { ok: true, message: "Sakin yerleştirildi." }; },
  dragPlace: (n, t) => placed.push([n, t]),"""
).replace(
    'return { ok: true, status: 200, json: async () => ({ message: "Engel kondu." }) };',
    'const b = JSON.parse(opts.body); return { ok: true, status: 200, json: async () => (b.type === "undo" '
    '? { message: "Son değişiklik geri alındı.", undo: { type: "move", name: "Ali Veli", x: 3, y: 4 } } : { message: "Tamam." }) };'
) + r"""
const tick = () => new Promise(r => setImmediate(r));
const click = b => b.handlers.click.forEach(f => f.call(b, {}));
const buttons = () => byId("world-catalog").children.flatMap(g => g.children).filter(b => b.dataset.prop !== undefined);
const out = {};
(async () => {
  await tick();
  sandbox.window.setUiMode("build");                // İnşa (was the Dünya tab)
  click(modes[1]);                                  // Eşya koy: the catalog opens
  out.catalog = [byId("world-catalog").hidden, byId("world-own").hidden, buttons().length,
    byId("world-catalog").children[0].children.map(c => c.textContent)];   // the category tabs
  const grids = byId("world-catalog").children.slice(1);
  out.one_row = grids.filter(g => !g.hidden).map(g => g.dataset.group);   // one category at a time
  click(byId("world-catalog").children[0].children[1]);                   // Süs
  out.row_after = grids.filter(g => !g.hidden).map(g => g.dataset.group);
  const fence = buttons().find(b => b.dataset.prop === "çit");
  out.fence = [fence.children.map(c => c.textContent), fence.title];
  click(fence);
  out.picked = buttons().filter(b => b.attrs["aria-pressed"] === "true").map(b => b.dataset.prop);
  sandbox.window.worldClick(9, 9); await tick();
  byId("world-prop").value = "eski bisiklet";       // the owner's own thing wins over the pick
  sandbox.window.worldClick(9, 10); await tick();
  click(modes[2]);                                  // Kaldır / Duvar yık
  out.closed = [byId("world-catalog").hidden, byId("world-own").hidden];
  sandbox.window.worldClick(2, 2); await tick();    // a knocked-down wall: put back
  sandbox.window.worldClick(1, 1); await tick();    // anything else: knock down (the server decides)
  click(modes[3]);                                  // Sakini taşı
  out.carry_flag = sandbox.window.carryMode;
  out.carry_none = [sandbox.window.worldClick(6, 6), byId("world-msg").textContent];
  pressed = "Ali Veli";
  sandbox.window.worldClick(6, 6);
  out.carry_pick = byId("world-msg").textContent;
  pressed = null;
  sandbox.window.worldClick(20, 21); await tick();
  out.carry_settled = settled.slice();
  click(byId("world-power")); await tick();
  click(byId("world-undo")); await tick(); await tick();
  out.placed = placed;
  click(byId("world-clear")); await tick();         // the owner says no: nothing is sent
  confirmAnswer = true;
  click(byId("world-clear")); await tick();
  out.confirms = confirms.length;
  // the card's Taşı (Yaşam): the selected resident, the next tile, then the mode is off
  sandbox.window.setUiMode("life");
  sandbox.window.syncCard("person", "Ayşe Kaya");
  click(byId("sel-carry"));
  out.card_flag = sandbox.window.carryMode;
  out.card_click = sandbox.window.worldClick(7, 7); await tick(); await tick();
  out.card_after = [settled[settled.length - 1], sandbox.window.carryMode, sandbox.window.worldClick(8, 8)];
  // a slow reply to Elektrik kesintisi must not overwrite the line the next click wrote
  let release; const gate = new Promise(r => { release = r; });
  const realFetch = sandbox.fetch;
  sandbox.fetch = async (url, opts) => (opts && opts.method === "POST"
    ? (await gate, { ok: true, status: 200, json: async () => ({ message: "Elektrik geldi." }) }) : realFetch(url, opts));
  click(byId("world-power")); await tick();
  click(modes[3]);
  release(); await tick(); await tick();
  out.race = byId("world-msg").textContent;
  out.posts = posts;
  console.log(JSON.stringify(out));
})();
"""


class WorldTabRunTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        driver = "const CATALOG = " + json.dumps(props.public(), ensure_ascii=False) + ";\n" + DRIVER
        cls.got = run_node(driver.replace("process.argv[2]", '"page.html"'),
                           {"page.html": render("outside_script.html")})

    def test_the_catalog_is_a_grouped_grid_of_icon_and_name(self):
        g = self.got
        hidden_cat, hidden_own, count, groups = g["catalog"]
        self.assertEqual((hidden_cat, hidden_own), (False, False))
        self.assertEqual(count, len(props.public()))
        self.assertGreaterEqual(count, 20)
        self.assertEqual(groups, ["Oturma", "Süs", "Duyuru", "Olay", "Engelleyici", "Yiyecek", "Işık"])
        self.assertEqual(g["fence"], [["🪵", "çit"], "çit (yolu kapatır)"])
        self.assertEqual(g["picked"], ["çit"])
        self.assertEqual(g["closed"], [True, True])
        self.assertEqual(g["one_row"], ["oturma"])
        self.assertEqual(g["row_after"], ["süs"])

    def test_a_late_reply_does_not_overwrite_the_latest_users_message(self):
        self.assertEqual(self.got["race"], "Bir sakine, sonra gideceği kareye tıkla")

    def test_carry_mode_picks_a_resident_then_a_tile(self):
        g = self.got
        self.assertTrue(g["carry_flag"])
        self.assertEqual(g["carry_none"], [True, "Önce taşınacak sakine tıkla"])
        self.assertEqual(g["carry_pick"], "Ali seçildi; şimdi gideceği kareye tıkla")
        self.assertEqual(g["carry_settled"], [["Ali Veli", 20, 21]])

    def test_the_cards_carry_button_moves_the_selected_one_once(self):
        g = self.got
        self.assertTrue(g["card_flag"])
        self.assertTrue(g["card_click"])
        self.assertEqual(g["card_after"], [["Ayşe Kaya", 7, 7], False, False])

    def test_undo_clear_and_power_post_and_an_undone_move_shows_at_once(self):
        g = self.got
        self.assertEqual(g["placed"], [["Ali Veli", [3, 4]]])
        self.assertEqual(g["confirms"], 2)
        self.assertEqual(g["posts"], [
            {"type": "prop", "x": 9, "y": 9, "name": "çit"},
            {"type": "prop", "x": 9, "y": 10, "name": "eski bisiklet"},
            {"type": "break", "x": 2, "y": 2, "on": False},
            {"type": "break", "x": 1, "y": 1, "on": True},
            {"type": "power", "on": False},
            {"type": "undo"},
            {"type": "clear"},
        ])


HOURS = [0, 3, 5 + 10 / 60, 6.5, 7.75, 12, 17, 18.5, 19, 21, 23, 23.5]


class WorldDrawRunTest(unittest.TestCase):
    """main_script's world block: things drawn as their icon, a knocked-down wall as bare ground
    with rubble, and the night layer (a RenderTexture) with a soft hole where a light burns or a
    room is lit; the night strength by hour."""

    DRIVER = r"""
const vm = require("vm"), fs = require("fs");
const code = fs.readFileSync("w.js", "utf8");
const T = 32, texts = [], shapes = [], rts = [], textures = {};
const chain = (log) => new Proxy({ calls: log }, { get: (t, k) => (k in t ? t[k] : (...a) => { log.push([k, ...a]); return chain(log); }) });
const rt = () => { const o = { log: [], alpha: 1, width: 0, height: 0 };
  for (const k of ["setOrigin", "setScale", "setDepth", "setBlendMode", "fill", "clear", "erase", "draw"])
    o[k] = (...a) => { o.log.push([k, ...a]); return o; };
  o.setAlpha = (a) => { o.alpha = a; return o; };
  o.texture = { setFilter() {} };
  return o; };
const img = () => { const i = { width: 256, a: 1, hist: [] };
  i.setOrigin = () => i; i.setScale = (s) => { i.scale = s; return i; }; i.setAlpha = (a) => { i.a = a; i.hist.push(a); return i; };
  i.setTint = () => i; i.destroy = () => {}; return i; };
const sb = {
  tile_width: T, mapBounds: { width: 140 * T, height: 100 * T }, NIGHT_DEPTH: 2.5, LABEL_DEPTH: 4,
  nightOverlay: null, zoomLevel: 1, console,
  Phaser: { BlendModes: { ADD: 1 }, Textures: { FilterMode: { LINEAR: 1 } } },
  document: { getElementById: () => null, querySelector: () => null, createElement: () => ({}) },
  gameScene: {
    add: { graphics: () => { const log = []; shapes.push(log); return chain(log); },
      renderTexture: (...a) => { const o = rt(); o.size = a; rts.push(o); return o; },
      text: (x, y, s, st) => { const o = { x, y, s, st, vis: true, setOrigin() { return o; }, setDepth() { return o; }, setVisible(v) { o.vis = v; return o; }, destroy() {} }; texts.push(o); return o; } },
    make: { image: () => img() },
    textures: { exists: (k) => k in textures, remove: (k) => { delete textures[k]; },
      createCanvas: (k, w, h) => { textures[k] = [w, h]; return { getContext: () => chain([]), refresh() {} }; } },
  },
};
const HOURS = %HOURS%, DEC7 = %DEC7%;
vm.runInNewContext(code + "\n;this.api = { setWorld, makeNightLayers, calculateNightOpacity, worldLabelShow, worldHover };", sb);
sb.api.makeNightLayers(sb.gameScene, 140 * T, 100 * T);
const [night, glow] = rts;
const out = {
  size: night.size.slice(2), scale: night.log.find(c => c[0] === "setScale")[1], night_alpha0: night.alpha,
  no_curve: sb.api.calculateNightOpacity(3, 0),
  curve: HOURS.map(h => sb.api.calculateNightOpacity(Math.floor(h), (h % 1) * 60, DEC7)),
};
sb.api.setWorld({ blocks: [[1, 1]], breaks: [[3, 4]], props: [{ x: 5, y: 6, name: "fener", icon: "🏮", walk: true, light: 2 }],
  lights: [[5, 6, 2]], rooms: [[10, 10, 14, 12]], now: null });
out.icons = texts.map(t => t.s);
const lab = () => texts[1].vis;
out.label = [lab()];                                 // zoom 1, pointer elsewhere: the name is hidden
sb.api.worldHover(5 * T + 3, 6 * T + 3); out.label.push(lab());   // pointer on its tile
sb.api.worldHover(0, 0); out.label.push(lab());
sb.zoomLevel = 2; sb.api.worldLabelShow(); out.label.push(lab());  // zoomed in: every name shows
sb.zoomLevel = 1; sb.api.worldLabelShow();
out.boxes = shapes[0].filter(c => c[0] === "fillStyle" && c[1] === 0 && c[2] === 0.25).length;
out.rubble = shapes[0].filter(c => c[0] === "fillRect").map(c => c.slice(1));
out.erased = night.log.filter(c => c[0] === "erase").map(c => c.slice(2));
out.glowed = glow.log.filter(c => c[0] === "draw").length;
out.open = night.log.filter(c => c[0] === "erase").map(c => c[1].hist[0]);   // room, lamp: how much dark each erases
out.warm = glow.log.filter(c => c[0] === "draw").map(c => c[1].hist[1]);
out.glow_blend = glow.log.filter(c => c[0] === "setBlendMode").length;
out.filled = night.log.filter(c => c[0] === "fill").length;
sb.nightOverlay.setAlpha(0.7);
sb.api.setWorld({ blocks: [], breaks: [], props: [], lights: [], rooms: [], now: null, power: false });
out.erased_cut = night.log.slice(night.log.map(c => c[0]).lastIndexOf("fill")).filter(c => c[0] === "erase").length;
console.log(JSON.stringify(out));
"""

    @classmethod
    def setUpClass(cls):
        driver = cls.DRIVER.replace("%HOURS%", json.dumps(HOURS)).replace(
            "%DEC7%", json.dumps(dayflow.night_curve(datetime.date(2026, 12, 7))))
        cls.g = run_node(driver, {"w.js": block("world") + _night_curve()})

    def test_icons_rubble_and_soft_light_holes(self):
        g = self.g
        self.assertEqual(g["icons"], ["🏮", "fener"])
        self.assertIn([3 * 32, 4 * 32, 32, 32], g["rubble"])  # the bare ground of the opening
        # half-resolution night layer drawn 2x; the room and the lamp are each erased once, at half scale
        self.assertEqual(g["size"], [2240, 1600])
        self.assertEqual(g["scale"], 2)
        self.assertEqual(g["erased"], [[(10 * 32 - 38.4) / 2, (10 * 32 - 38.4) / 2], [(5 * 32 + 16) / 2, (6 * 32 + 16) / 2]])
        self.assertEqual(g["glowed"], 2)
        # run 4 (23:00): the lamp erased 95% of the dark and an ADD glow saturated the green, so grass
        # under it was brighter than by day and yellow-green. Now a lit spot stays darker than day
        # (at most ~65% opened) and the warm tone is laid with the normal blend, not additively.
        self.assertTrue(all(o <= 0.65 for o in g["open"]), g["open"])
        self.assertTrue(all(0.25 <= w <= 0.5 for w in g["warm"]), g["warm"])
        self.assertEqual(g["glow_blend"], 0)
        self.assertEqual(g["label"], [False, True, False, True])  # name on hover or zoom >= 1.5 only
        self.assertEqual(g["boxes"], 0)  # no dark box behind a thing that blocks the way
        self.assertEqual(g["erased_cut"], 0)  # a power cut with no lantern: nothing erased, all dark

    def test_the_page_draws_the_servers_night_curve(self):
        # one definition (dayflow.night_curve): the page's alpha is the server's darkness, so
        # the dark drawn and is_night agree. Run 3: 05:12 in December was nearly day-light.
        for h, alpha in zip(HOURS, self.g["curve"]):
            when = datetime.datetime(2026, 12, 7, int(h), int(h % 1 * 60))
            self.assertAlmostEqual(alpha, dayflow.darkness(when), places=6, msg=h)
            self.assertEqual(alpha >= dayflow.NIGHT_DARK, dayflow.is_night(when), h)
        c = dict(zip(HOURS, self.g["curve"]))
        self.assertGreaterEqual(c[5 + 10 / 60], 0.75)  # before dawn: deep night
        self.assertTrue(0.1 < c[7.75] < dayflow.NIGHT_DARK)  # 07:45 in December: the dawn
        self.assertEqual(c[12], 0)
        self.assertTrue(dayflow.is_night(datetime.datetime(2026, 12, 7, 17, 30)))
        self.assertGreaterEqual(c[23], 0.7)
        self.assertEqual((self.g["night_alpha0"], self.g["no_curve"]), (0, 0))


DRAG = test_tasima.DragScriptRunTest.DRIVER.split("const px = ")[0] + r"""
const px = (x, y, down = true) => ({ x, y, worldX: x, worldY: y, isDown: down, button: 0 });
const tick = () => new Promise(r => setImmediate(r));
(async () => {
  const out = {};
  const world = JSON.stringify({ blocks: [[21, 21]], props: [{ x: 22, y: 22, name: "çit", icon: "🪵" }] });
  // a thing pressed and dragged past the threshold: a shift with its tiles, the map stays
  let e = mk({ sb: { worldKey: world } });
  e.sb.gameScene.add.text = () => { const t = { destroy() { e.killed.push("ghost"); } }; t.setOrigin = () => t; t.setDepth = () => t; t.setPosition = () => t; return t; };
  e.api.dragPress(px(22 * T + 5, 22 * T + 5));
  out.thing_move = e.api.dragMove(px(25 * T + 5, 22 * T + 5));
  const fills = () => e.sb.marks.calls.filter(k => k[0] === "fillStyle");
  out.thing_green = fills().pop()[1];
  e.api.dragMove(px(21 * T + 5, 21 * T + 5));
  out.thing_red = fills().pop()[1];
  e.api.dragMove(px(25 * T + 5, 22 * T + 5));
  out.thing_release = e.api.dragRelease(px(25 * T + 5, 22 * T + 5, false));
  await tick();
  out.thing_sent = e.sent;
  out.thing_killed = e.killed;
  // a wall dragged and refused: the message shows, nothing else moves
  e = mk({ refuse: true, sb: { worldKey: world } });
  e.sb.gameScene.add.rectangle = () => { const r = { destroy() {} }; r.setDepth = () => r; r.setPosition = () => r; return r; };
  e.api.dragPress(px(21 * T + 5, 21 * T + 5));
  e.api.dragMove(px(21 * T + 5, 24 * T + 5));
  e.api.dragRelease(px(21 * T + 5, 24 * T + 5, false));
  await tick();
  out.wall_sent = e.sent;
  out.wall_msg = e.els["drag-msg"].textContent;
  // the press remembers who was under it (the carry mode reads it); the grab cursor in that mode
  e = mk();
  const canvas = { style: { cursor: "" }, dataset: {} };
  e.sb.gameScene.game = { canvas };
  e.sb.window = { carryMode: true };
  e.api.dragPress(px(10 * T + 16, 10 * T + 20));
  out.pressed = vm.runInNewContext("pressedResident()", e.sb);
  e.api.dragRelease(px(10 * T + 16, 10 * T + 20, false));
  e.api.dragMove(px(10 * T + 16, 10 * T + 20, false));
  out.grab = canvas.style.cursor;
  e.api.dragMove(px(300, 300, false));
  out.grab_off = canvas.style.cursor;
  console.log(JSON.stringify(out));
})();
"""


class DragThingRunTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.got = run_node(DRAG.replace("process.argv[2]", '"b.js"'), {"b.js": block("drag")})

    def test_a_thing_drags_to_a_free_tile_as_one_shift(self):
        g = self.got
        self.assertTrue(g["thing_move"])
        self.assertEqual((g["thing_green"], g["thing_red"]), (0x2ecc71, 0xe74c3c))
        self.assertTrue(g["thing_release"])
        self.assertEqual(g["thing_sent"], [{"type": "shift", "x": 22, "y": 22, "to_x": 25, "to_y": 22}])
        self.assertEqual(g["thing_killed"], ["ghost", "mark"])

    def test_a_refused_wall_stays_with_the_message(self):
        self.assertEqual(self.got["wall_sent"], [{"type": "shift", "x": 21, "y": 21, "to_x": 21, "to_y": 24}])
        self.assertEqual(self.got["wall_msg"], "Bu karede biri duruyor.")

    def test_the_press_is_remembered_and_the_carry_mode_grabs(self):
        self.assertEqual(self.got["pressed"], "A")
        self.assertEqual((self.got["grab"], self.got["grab_off"]), ("grab", ""))


if __name__ == "__main__":
    unittest.main()
