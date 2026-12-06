"""The Dünya tab on the page: the card's pane, the script run by node (mode, map click, the body
it posts) and Django's allow-list of owner actions."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from django.test import Client
from django.test.utils import setup_test_environment, teardown_test_environment

from tests.test_django import InRunDir, backend_reply, start_session
from tests.test_outside_page import FRONTEND, render
from translator import views


def setUpModule():
    setup_test_environment()


def tearDownModule():
    teardown_test_environment()


class DunyaPanelTest(unittest.TestCase):
    def test_the_build_mode_holds_the_world_tray(self):
        # the Dünya tab became the İnşa mode of the command bar (home.html)
        html = (FRONTEND / "templates" / "home" / "home.html").read_text(encoding="utf-8")
        self.assertIn('data-ui-mode="build"', html)
        self.assertIn(">İnşa<", html)
        self.assertNotIn('data-tab="world"', render("outside_panel.html"))
        for ident in ("pane-world", "world-weather", "world-feel", "world-weather-send", "world-mode",
                      "world-prop", "world-msg"):
            self.assertIn(f'id="{ident}"', html)
        for label in ("Engel koy", "Eşya koy", "Kaldır", "Fırtınalı", "Takvime bırak"):
            self.assertIn(label, html)
        self.assertIn('id="world-prop" maxlength="60"', html)

    def test_main_script_hands_a_still_click_to_the_world_and_draws_names_as_text(self):
        js = (FRONTEND / "templates" / "home" / "main_script.html").read_text(encoding="utf-8")
        world = js[js.index("// ---- world"):js.index("// ---- end world")]
        self.assertIn("worldClick(Math.floor(pointer.worldX / tile_width)", js)
        self.assertIn("gameScene.add.text(", world)
        self.assertNotIn("innerHTML", world)


class WorldScriptRunTest(unittest.TestCase):
    """outside_script.html run by node against a small fake DOM: the Dünya tab, its modes and
    what a map click posts."""

    DRIVER = r'''
const vm = require("vm");
const fs = require("fs");
const code = fs.readFileSync(process.argv[2], "utf8").replace(/^\s*<script[^>]*>/, "").replace(/<\/script>\s*$/, "");
const cache = {};
class El {
  constructor(id) {
    this.id = id; this.hidden = false; this.dataset = {}; this.attrs = {}; this.handlers = {};
    this.children = []; this.value = ""; this.disabled = false; this.style = {}; this.scrollTop = 0;
    this.scrollHeight = 0; this.offsetWidth = 0; this.tabIndex = 0; this.className = ""; this._text = "";
    this.classList = { add() {}, remove() {}, toggle() {}, contains() { return false; } };
  }
  set textContent(v) { this._text = String(v); this.children = []; }
  get textContent() { return this._text; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return this.attrs[k] === undefined ? null : this.attrs[k]; }
  addEventListener(t, f) { (this.handlers[t] = this.handlers[t] || []).push(f); }
  dispatchEvent(e) { for (const f of this.handlers[e.type] || []) f.call(this, e); }
  appendChild(c) { this.children.push(c); return c; }
  closest() { return null; }
  focus() {}
  querySelector() { return null; }
}
const byId = id => cache[id] || (cache[id] = new El(id));
const tabs = ["order", "event", "world", "feed"].map(t => { const b = new El("tab-" + t); b.dataset.tab = t; return b; });
const modes = ["block", "prop", "remove"].map(m => { const b = new El("mode-" + m); b.dataset.worldMode = m; return b; });
const fields = new El("fields");
byId("outside-action").value = "say";
const doc = {
  getElementById: byId,
  createElement: () => new El("new"),
  createTextNode: () => new El("text"),
  querySelector: sel => sel === "#outside-form .sc-fields" ? fields : null,
  querySelectorAll: sel => sel === "#card-tabs .sc-tab" ? tabs : sel === "#world-mode [data-world-mode]" ? modes : [],
};
const feed = { run: "r", items: [], last: 0, visitor: { money: 5 }, events: [], places: [], shops: [], stats: null,
  world: { weather: "karlı", feel: "ayaz", now: ["karlı", "ayaz"], blocks: [[3, 4]], props: [{ x: 7, y: 8, name: "bank" }] } };
const posts = [];
const drawn = [];
const sandbox = { document: doc, window: {}, CSRF_TOKEN: "t", webStarted: true, Event: class { constructor(t) { this.type = t; } },
  setWorld: w => drawn.push(w),
  fetch: async (url, opts) => {
    if (opts && opts.method === "POST") { posts.push(JSON.parse(opts.body)); return { ok: true, status: 200, json: async () => ({ message: "Engel kondu." }) }; }
    return { ok: true, status: 200, json: async () => feed };
  },
  setInterval() {}, setTimeout() {}, clearTimeout() {}, console };
vm.runInNewContext(code, sandbox);
const tick = () => new Promise(r => setImmediate(r));
const click = b => b.handlers.click.forEach(f => f.call(b, {}));
const out = {};
(async () => {
  await tick();
  out.selects = [byId("world-weather").value, byId("world-feel").value];
  out.drawn = drawn.length;
  sandbox.window.setUiMode("build");                // İnşa (was the Dünya tab)
  out.pane = [byId("control-bar").dataset.uiMode];
  out.free_click = [sandbox.window.worldClick(1, 2), posts.length];  // no tool yet: taken, nothing sent
  click(modes[0]);                                  // Engel koy
  out.pressed = modes.map(b => b.attrs["aria-pressed"]);
  out.block_click = sandbox.window.worldClick(5, 6); await tick(); await tick();
  out.msg = byId("world-msg").textContent;
  click(modes[1]);                                  // Eşya koy, no name yet
  sandbox.window.worldClick(9, 9); await tick();
  out.no_name = [posts.length, byId("world-msg").textContent];
  byId("world-prop").value = "  çiçek saksısı ";
  sandbox.window.worldClick(9, 9); await tick();
  click(modes[2]);                                  // Kaldır
  sandbox.window.worldClick(3, 4); await tick();
  sandbox.window.worldClick(7, 8); await tick();
  sandbox.window.worldClick(1, 1); await tick();
  out.nothing = byId("world-msg").textContent;
  byId("world-weather").value = "fırtınalı"; byId("world-feel").value = "serin";
  click(byId("world-weather-send")); await tick();
  byId("world-weather").value = ""; click(byId("world-weather-send")); await tick();
  sandbox.window.setUiMode("life");                 // Yaşam: the tool goes off
  out.off = [modes.map(b => b.attrs["aria-pressed"]), sandbox.window.worldClick(5, 6)];
  out.posts = posts;
  console.log(JSON.stringify(out));
})();
'''

    def test_world_tab_modes_and_map_clicks_post_the_right_bodies(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node yok")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "page.html").write_text(render("outside_script.html"), encoding="utf-8")
            (Path(tmp) / "driver.js").write_text(self.DRIVER, encoding="utf-8")
            done = subprocess.run([node, "driver.js", "page.html"], cwd=tmp, capture_output=True,
                                  text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(got["selects"], ["karlı", "ayaz"])  # the run's choice fills the form
        self.assertEqual(got["drawn"], 1)                    # main_script got the world to draw
        self.assertEqual(got["pane"], ["build"])
        self.assertEqual(got["free_click"], [True, 0])
        self.assertEqual(got["pressed"], ["true", "false", "false"])
        self.assertTrue(got["block_click"])
        self.assertEqual(got["msg"], "Engel kondu.")
        self.assertEqual(got["no_name"], [1, "Önce bir eşya seç ya da adını yaz"])
        self.assertEqual(got["nothing"], "Engel kondu.")  # a map wall: the server's own answer
        self.assertEqual(got["off"], [["false", "false", "false"], False])
        self.assertEqual(got["posts"], [
            {"type": "block", "x": 5, "y": 6, "on": True},
            {"type": "prop", "x": 9, "y": 9, "name": "çiçek saksısı"},
            {"type": "block", "x": 3, "y": 4, "on": False},
            {"type": "prop", "x": 7, "y": 8, "on": False},
            {"type": "break", "x": 1, "y": 1, "on": True},  # nothing of the owner's: knock the wall down
            {"type": "weather", "weather": "fırtınalı", "feel": "serin"},
            {"type": "weather", "weather": None, "feel": None},
        ])


class OutsideAllowListTest(InRunDir):
    def post(self, body):
        client = Client()
        start_session(client)
        ok = backend_reply({"status": "queued", "message": "Engel kondu."})
        with mock.patch.object(views.requests, "post", return_value=ok) as post:
            resp = client.post("/api/outside/", data=json.dumps(body), content_type="application/json")
        return resp, post

    def test_world_actions_pass_and_unknown_ones_stop_at_django(self):
        for body in ({"type": "weather", "weather": "karlı"}, {"type": "block", "x": 1, "y": 2},
                     {"type": "prop", "x": 1, "y": 2, "name": "bank"}, {"type": "say", "name": "A", "text": "x"}):
            with self.subTest(body=body):
                resp, post = self.post(body)
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(post.call_args.kwargs["json"], body)
        for body in ({"type": "teleport", "x": 1}, {"x": 1}, {"type": ["block"]}):
            with self.subTest(body=body):
                resp, post = self.post(body)
                self.assertEqual(resp.status_code, 400)
                post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
