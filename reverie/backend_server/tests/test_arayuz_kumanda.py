"""The command bar (home.html) and its modes (outside_script.html): Yaşam · İnşa · Ziyaretçi.

The page script runs in node against a small fake DOM: the mode decides what a map click
means, every old action fires from its new place (Konuş's channels, the visitor tray, the
feed box), and the keyboard shortcuts stay quiet while the user types in a field.
"""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_outside_page import render

TEMPLATES = Path(__file__).resolve().parents[3] / "environment" / "frontend_server" / "templates" / "home"

DRIVER = r"""
const vm = require("vm");
const fs = require("fs");
const code = fs.readFileSync(process.argv[2], "utf8").replace(/^\s*<script[^>]*>/, "").replace(/<\/script>\s*$/, "");
const cache = {};
class El {
  constructor(id, tag) {
    this.id = id; this.tagName = tag || "DIV"; this.type = ""; this.hidden = false; this.dataset = {}; this.attrs = {};
    this.handlers = {}; this.children = []; this.value = ""; this.disabled = false; this.style = {}; this.scrollTop = 0;
    this.scrollHeight = 0; this.offsetWidth = 0; this.tabIndex = 0; this.className = ""; this._text = ""; this.title = "";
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
const group = (attr, values) => values.map(v => { const b = new El(attr + "-" + v, "BUTTON"); b.dataset[attr] = v; return b; });
const modes = group("uiMode", ["life", "build", "visit"]);
const visitBtns = group("visitTab", ["order", "event"]);
const tabs = group("tab", ["state", "say", "rel", "diary", "order", "event"]);
const talk = group("talk", ["say", "phone", "give"]);
const tools = group("worldMode", ["prop", "block", "remove", "carry"]);
const chips = ["Ayşe Demir", "Hasan Yılmaz"].map(n => { const c = new El("chip-" + n); c.attrs["data-persona-name"] = n; return c; });
const QS = { "#mode-switch [data-ui-mode]": modes, "#visit-tray [data-visit-tab]": visitBtns, "#card-tabs .sc-tab": tabs,
  "#talk-channel [data-talk]": talk, "#world-mode [data-world-mode]": tools, ".persona-chip": chips };
byId("outside-action").value = "say";
byId("speed_slider").value = "5";
const docHandlers = {};
const body = new El("body", "BODY");
const doc = {
  body,
  getElementById: byId,
  createElement: () => new El("new"),
  createTextNode: () => new El("text"),
  querySelector: sel => (sel === "#outside-form .sc-fields" ? byId("sc-fields") : null),
  querySelectorAll: sel => QS[sel] || [],
  addEventListener: (t, f) => { (docHandlers[t] = docHandlers[t] || []).push(f); },
};
let feed = { run: "r", items: [], last: 0, visitor: { money: 5 }, events: [], places: ["Fırın"], shops: ["Fırın"], stats: null };
const posts = [];
const calls = { select: [], closeCard: 0, visitor: [] };
let pressed = null;
const sandbox = { document: doc, CSRF_TOKEN: "t", webStarted: true, console,
  Event: class { constructor(t) { this.type = t; } },
  fetch: async (url, opt) => {
    if (opt && opt.method === "POST") { posts.push(JSON.parse(opt.body)); return { ok: true, status: 200, json: async () => ({ message: "tamam" }) }; }
    return { ok: true, status: 200, json: async () => feed };
  },
  setInterval() {}, setTimeout() { return 0; }, clearTimeout() {},
  selectPersona: n => calls.select.push(n),
  closeCard: () => { calls.closeCard++; },
  selectVisitor: t => calls.visitor.push(t),
  pressedResident: () => pressed,
};
sandbox.window = sandbox;  // a page script's globals are window's
vm.runInNewContext(code, sandbox);
const tick = () => new Promise(r => setImmediate(r));
const click = b => (b.handlers.click || []).forEach(f => f.call(b, {}));
const key = (code, k, target, extra) => {
  const e = Object.assign({ code, key: k, target, repeat: false, shiftKey: false, prevented: false,
    preventDefault() { this.prevented = true; } }, extra || {});
  for (const f of docHandlers.keydown || []) f(e);
  return e.prevented;
};
const field = (tag, type) => { const t = new El("f", tag); t.type = type || ""; return t; };
const out = {};
(async () => {
  await tick();
  const W = sandbox.worldClick;
  // ---- the mode decides what a map click means
  out.life_click = W(3, 4);
  out.life_posts = posts.length;
  click(modes[1]);  // İnşa
  out.build_bar = byId("control-bar").dataset.uiMode;
  out.build_pressed = modes.map(b => b.attrs["aria-pressed"]);
  out.build_closed_card = calls.closeCard;
  out.build_no_tool = [W(3, 4), posts.length, byId("world-msg").textContent];
  click(tools[1]);  // Engel koy
  out.build_block = W(3, 4); await tick();
  out.build_post = posts[posts.length - 1];
  click(modes[2]);  // Ziyaretçi: the tool is put down
  out.visit_tool_off = tools[1].attrs["aria-pressed"];
  const before = posts.length;
  out.visit_out_of_town = [W(5, 6), posts.length - before, byId("body-msg").textContent];
  feed = Object.assign({}, feed, { visitor: { money: 5, tile: [1, 1], near: [] } });
  click(byId("body-toggle")); await tick(); await tick(); await tick();
  out.enter_post = posts[posts.length - 1];
  out.visit_walk = W(5, 6); await tick();
  out.walk_post = posts[posts.length - 1];
  pressed = "Ayşe Demir";
  out.visit_on_resident = W(5, 6);
  pressed = null;
  // arrows walk one tile in Ziyaretçi, never while typing
  const n0 = posts.length;
  key("ArrowUp", "ArrowUp", field("INPUT", "text")); await tick();
  out.arrow_in_field = posts.length - n0;
  key("ArrowUp", "ArrowUp", body); await tick();
  out.arrow_on_map = posts[posts.length - 1];
  click(modes[0]);  // back to Yaşam
  out.life_again = W(3, 4);
  // ---- keys: 1 / 2 / 3 = speed, Tab = next resident, never inside a field
  const slider = byId("speed_slider");
  let inputs = 0; slider.addEventListener("input", () => inputs++);
  key("Digit2", "2", body);
  out.speed_body = [slider.value, inputs];
  key("Digit3", "3", field("INPUT", "text"));
  key("Digit3", "3", field("SELECT"));
  key("Digit3", "3", field("TEXTAREA"));
  out.speed_fields = [slider.value, inputs];
  key("Digit1", "1", field("INPUT", "range"));  // the slider itself is not a text field
  out.speed_range = slider.value;
  out.tab_body = [key("Tab", "Tab", body), calls.select.slice()];
  out.tab_field = [key("Tab", "Tab", field("INPUT", "text")), calls.select.length];
  out.tab_button = [key("Tab", "Tab", field("BUTTON")), calls.select.length];  // Tab still moves the focus
  // ---- the panel: Durum first in Yaşam; Konuş's three ways
  sandbox.syncCard("person", "Ayşe Demir");
  out.person_life = [byId("sel-vitals").hidden, byId("outside-form").hidden, tabs[0].attrs["aria-selected"]];
  click(tabs[1]);  // Konuş
  out.konus = [byId("talk-channel").hidden, byId("outside-action").value, byId("outside-form").hidden];
  click(talk[1]);  // Telefon
  out.telefon = [byId("pane-phone").hidden, byId("outside-form").hidden, tabs[1].attrs["aria-selected"],
    talk.map(b => b.attrs["aria-pressed"])];
  byId("phone-text").value = "Merhaba";
  click(byId("phone-send")); await tick();
  out.phone_post = posts[posts.length - 1];
  click(talk[2]);  // Para ver
  out.para = [byId("outside-action").value, byId("pane-phone").hidden, byId("outside-form").hidden];
  click(tabs[0]); click(tabs[1]);  // Durum, then Konuş again: the last way comes back
  out.konus_back = byId("outside-action").value;
  sandbox.syncCard(null);
  click(modes[2]);
  sandbox.syncCard("person", "Hasan Yılmaz");  // picked on the map in Ziyaretçi: opens on Konuş
  out.person_visit = [tabs[1].attrs["aria-selected"], byId("outside-form").hidden];
  // ---- the visitor tray opens Sipariş / Olay; syncCard opens the asked tab
  click(visitBtns[0]); click(visitBtns[1]);
  out.visitor_calls = calls.visitor.slice();
  sandbox.syncCard("visitor", null, "event");
  out.visitor_event = [byId("outside-action").value, tabs[5].attrs["aria-selected"], byId("say-mode").hidden];
  // ---- Akış: folded box, a line about a resident selects them (from İnşa it goes to Yaşam)
  click(modes[1]);
  feed = Object.assign({}, feed, { items: [{ type: "reply", name: "Ayşe Demir", text: "Selam" }], last: 1 });
  byId("phone-text").value = "x"; click(byId("phone-send")); await tick(); await tick();
  const log = byId("player-log").children;
  const lineEl = log[log.length - 1];
  out.feed_line = [lineEl.dataset.name, byId("feed-toast").hidden];
  const sel0 = calls.select.length;
  click(lineEl);
  out.feed_goto = [calls.select.slice(sel0), byId("control-bar").dataset.uiMode];
  click(byId("feed-toggle"));
  out.feed_open = [byId("pane-feed").hidden, byId("feed-toggle").attrs["aria-expanded"], byId("feed-new").hidden];
  out.close_feed = [sandbox.closeFeed(), sandbox.closeFeed(), byId("pane-feed").hidden];
  console.log(JSON.stringify(out));
})();
"""


class CommandBarScriptRunTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node yok")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "page.html").write_text(render("outside_script.html"), encoding="utf-8")
            (Path(tmp) / "driver.js").write_text(DRIVER, encoding="utf-8")
            done = subprocess.run([node, "driver.js", "page.html"], cwd=tmp, capture_output=True, text=True, timeout=60)
        if done.returncode != 0:
            raise AssertionError(done.stderr)
        cls.got = json.loads(done.stdout.strip().splitlines()[-1])

    def test_mode_changes_what_a_map_click_means(self):
        g = self.got
        self.assertFalse(g["life_click"])  # Yaşam: main_script selects the resident
        self.assertEqual(g["life_posts"], 0)
        self.assertEqual(g["build_bar"], "build")
        self.assertEqual(g["build_pressed"], ["false", "true", "false"])
        self.assertGreaterEqual(g["build_closed_card"], 1)
        taken, posts, msg = g["build_no_tool"]
        self.assertTrue(taken)  # İnşa without a tool: nothing is selected, nothing is sent
        self.assertIn("araç seç", msg)
        self.assertTrue(g["build_block"])
        self.assertEqual(g["build_post"], {"type": "block", "x": 3, "y": 4, "on": True})
        self.assertEqual(g["visit_tool_off"], "false")
        taken, sent, msg = g["visit_out_of_town"]
        self.assertTrue(taken)
        self.assertEqual(sent, 0)
        self.assertIn("kasabaya gir", msg)
        self.assertEqual(g["enter_post"], {"type": "enter"})
        self.assertTrue(g["visit_walk"])
        self.assertEqual(g["walk_post"], {"type": "walk", "x": 5, "y": 6})
        self.assertFalse(g["visit_on_resident"])  # a resident under the click: their card opens
        self.assertFalse(g["life_again"])

    def test_keys_never_fire_inside_a_field(self):
        g = self.got
        self.assertEqual(g["arrow_in_field"], 0)
        self.assertEqual(g["arrow_on_map"]["type"], "walk")
        self.assertEqual(g["speed_body"], ["15", 1])
        self.assertEqual(g["speed_fields"], ["15", 1])  # text, select, textarea: untouched
        self.assertEqual(g["speed_range"], "5")
        self.assertEqual(g["tab_body"], [True, ["Ayşe Demir"]])
        self.assertEqual(g["tab_field"], [False, 1])
        self.assertEqual(g["tab_button"], [False, 1])

    def test_old_actions_fire_from_their_new_places(self):
        g = self.got
        self.assertEqual(g["person_life"], [False, True, "true"])  # Yaşam opens on Durum
        self.assertEqual(g["konus"], [False, "say", False])
        hidden_phone, hidden_form, konus_lit, pressed = g["telefon"]
        self.assertEqual((hidden_phone, hidden_form, konus_lit), (False, True, "true"))
        self.assertEqual(pressed, ["false", "true", "false"])
        self.assertEqual(g["phone_post"], {"type": "phone", "name": "Ayşe Demir", "text": "Merhaba"})
        self.assertEqual(g["para"], ["give", True, False])
        self.assertEqual(g["konus_back"], "give")
        self.assertEqual(g["person_visit"], ["true", False])
        self.assertEqual(g["visitor_calls"], ["order", "event"])
        self.assertEqual(g["visitor_event"], ["event", "true", True])  # Konuş's channel note stays in Konuş

    def test_feed_box_folds_and_a_line_goes_to_the_resident(self):
        g = self.got
        self.assertEqual(g["feed_line"], ["Ayşe Demir", False])  # folded: the toast shows it
        self.assertEqual(g["feed_goto"], [["Ayşe Demir"], "life"])
        self.assertEqual(g["feed_open"], [False, "true", True])
        self.assertEqual(g["close_feed"], [True, False, True])


class CommandBarTemplateTest(unittest.TestCase):
    def test_bar_holds_modes_trays_and_the_old_controls(self):
        home = (TEMPLATES / "home.html").read_text()
        bar = home.split('id="control-bar"')[1].split('id="status-strip"')[0]
        for ident in ("game-time-content", "play_button", "pause_button", "skip_button", "speed_slider",
                      "sim-status", "mode-switch", "bottom-strip", "chip-list", "pane-world", "visit-tray",
                      "pane-body", "body-toggle", "outside-wallet", "voice_button", "save_button", "settings_button",
                      "world-env", "world-weather", "world-power", "world-undo", "world-clear", "world-catalog"):
            self.assertIn(f'id="{ident}"', bar)
        for mode, label in (("life", "Yaşam"), ("build", "İnşa"), ("visit", "Ziyaretçi")):
            self.assertRegex(bar, rf'data-ui-mode="{mode}" aria-pressed="(true|false)"[^>]*>[\s\S]*?{label}')
        for tray in ("life", "build", "visit"):
            self.assertIn(f'data-tray="{tray}"', bar)
        self.assertNotIn('id="visitor-chip"', home)  # the visitor is a mode now, not a chip
        css = (TEMPLATES.parents[1] / "static_dirs/css/style.css").read_text()
        self.assertIn('.cmd-bar[data-ui-mode="build"] [data-tray="build"]', css)
        self.assertIn(".mode-btn:focus-visible", css)
        self.assertIn('.mode-btn[aria-pressed="true"]', css)


if __name__ == "__main__":
    unittest.main()
