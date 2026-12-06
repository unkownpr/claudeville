"""Aşama 2 polish of the page, run in node against a small fake DOM.

Durum (main_script's simsui block): the mood's reason from the needs, a yellow / red need with a
sign, the three closest people with a direction, the last thing said, an empty state, a sleep /
talk / walk badge on the portrait. outside_script: feed rows with a kind icon and the game time,
only the newest rows with "Daha eski", the last line a resident said, the Sesle way that names
where the voice comes from, the strip arrows, the read mark on a phone message.
"""

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_outside_page import render
from tests.test_simsui import FAKE_DOM, TEMPLATES

SIMSUI_DRIVER = FAKE_DOM + r"""
const sb = { document, console, CSRF_TOKEN: "t",
  lastPersonaData: { "Ali Can": { chatting_with: "Ayşe" }, "Uyku Su": { sleep: true }, "Yol Cu": {}, "Dur An": {} },
  walkFrom: { "Yol Cu": [0, 0], "Dur An": [32, 32] },
  personaTile: { "Yol Cu": [3, 3], "Dur An": [1, 1] },
  tileFeet: t => [t[0] * 32, t[1] * 32],
  isSleepy: d => !!d.sleep };
vm.runInNewContext(code + "\n;this.api = { renderVitals, moodWhy, chipVitals };", sb);
const api = sb.api;
const out = {};
api.renderVitals({ mood: "😐 sakin", action: "Okuyor", needs: { hunger: 90, fatigue: 65, bladder: 10 },
  relations: [{ name: "Ayşe Demir", score: 70, label: "dost" }, { name: "Cemal Aydın", score: -40, label: "kırgın" },
    { name: "Hasan", score: 20, label: "yakın" }, { name: "Zehra", score: 5, label: "tanıdık" }],
  said: "Bugün fırın kalabalık" });
out.why = byId("sel-why").textContent;
out.needs = ["hunger", "fatigue", "bladder"].map(k => [byId("need-" + k).has("low"), byId("need-" + k).has("warn"),
  byId("need-" + k + "-pct").textContent]);
out.hunger_title = byId("need-hunger").title;
out.close = byId("sel-close-list").children.map(c => [c.textContent, c.className]);
out.close_hidden = byId("sel-close").hidden;
out.said = [byId("sel-said").hidden, byId("sel-said").textContent];
out.empty = byId("sel-empty").hidden;
api.renderVitals({});
out.none = [byId("sel-why").textContent, byId("sel-close").hidden, byId("sel-said").hidden, byId("sel-empty").hidden];
out.calm = api.moodWhy({ needs: { hunger: 59, fatigue: 0, bladder: 0 } });
out.worst_first = api.moodWhy({ needs: { hunger: 61, fatigue: 0, bladder: 95 } });
const chip = name => { const c = new El("chip"); c.getAttribute = k => (k === "data-persona-name" ? name : null); return c; };
const states = {};
for (const n of ["Ali Can", "Uyku Su", "Yol Cu", "Dur An", "Yok Biri"]) {
  const c = chip(n);
  api.chipVitals(c, { mood: "😊 neşeli", action: "Yürüyor", needs: { hunger: 90 } });
  states[n] = [c.dataset.state, byId("state__" + n.replace(/ /g, "_")).textContent,
    byId("state__" + n.replace(/ /g, "_")).title, c.attrs["aria-label"]];
}
out.states = states;
console.log(JSON.stringify(out));
"""

OUTSIDE_DRIVER = r"""
const vm = require("vm");
const fs = require("fs");
const code = fs.readFileSync(process.argv[2], "utf8").replace(/^\s*<script[^>]*>/, "").replace(/<\/script>\s*$/, "");
const cache = {};
class El {
  constructor(id, tag) {
    this.id = id; this.tagName = tag || "DIV"; this.hidden = false; this.dataset = {}; this.attrs = {}; this.handlers = {};
    this.children = []; this.value = ""; this.disabled = false; this.style = {}; this.scrollTop = 0; this.scrollHeight = 0;
    this.scrollLeft = 0; this.scrollWidth = 0; this.clientWidth = 0; this.className = ""; this._text = ""; this.title = "";
    this.classList = { add() {}, remove() {}, toggle() {}, contains() { return false; } };
  }
  set textContent(v) { this._text = String(v); this.children = []; }
  get textContent() { return this._text + this.children.map(c => c.textContent).join(""); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return this.attrs[k] === undefined ? null : this.attrs[k]; }
  addEventListener(t, f) { (this.handlers[t] = this.handlers[t] || []).push(f); }
  dispatchEvent(e) { for (const f of this.handlers[e.type] || []) f.call(this, e); }
  appendChild(c) { this.children.push(c); return c; }
  removeChild(c) { this.children.splice(this.children.indexOf(c), 1); return c; }
  closest() { return null; }
  focus() {}
  querySelector() { return null; }
}
const byId = id => cache[id] || (cache[id] = new El(id));
const group = (attr, values) => values.map(v => { const b = new El(attr + "-" + v, "BUTTON"); b.dataset[attr] = v; return b; });
const tabs = group("tab", ["state", "say", "rel", "diary", "order", "event"]);
const talk = group("talk", ["say", "phone", "give"]);
const arrows = group("strip", ["-1", "1"]);
const QS = { "#card-tabs .sc-tab": tabs, "#talk-channel [data-talk]": talk, "#bottom-strip [data-strip]": arrows };
byId("outside-action").value = "say";
const list = byId("chip-list");
list.scrollWidth = 900; list.clientWidth = 400;
const doc = {
  body: new El("body", "BODY"), getElementById: byId,
  createElement: tag => new El("new", String(tag).toUpperCase()), createTextNode: t => { const e = new El("text"); e.textContent = t; return e; },
  querySelector: sel => (sel === "#outside-form .sc-fields" ? byId("sc-fields") : null),
  querySelectorAll: sel => QS[sel] || [], addEventListener() {},
};
const items = [];
for (let i = 1; i <= 34; i++) items.push({ n: i, t: "2026-02-13T06:" + String(i).padStart(2, "0") + ":00", type: "weather", weather: "açık" });
items.push({ n: 35, t: "2026-02-13T07:10:00", type: "event", text: "Panayır", place: "Meydan" });
items.push({ n: 36, t: null, type: "enter", x: 1, y: 2 });
items.push({ n: 37, t: "2026-02-13T07:12:00", type: "phone", name: "Ayşe Demir", text: "Selam" });
items.push({ n: 38, t: "2026-02-13T07:13:00", type: "phone_seen", name: "Ayşe Demir" });
let feed = { run: "r", items, last: 38, visitor: { money: 5, tile: [1, 1], near: [] }, events: [], places: [], shops: [], stats: null };
const sandbox = { document: doc, CSRF_TOKEN: "t", webStarted: true, console,
  Event: class { constructor(t) { this.type = t; } },
  fetch: async (url, opt) => (opt && opt.method === "POST"
    ? { ok: true, status: 200, json: async () => ({}) } : { ok: true, status: 200, json: async () => feed }),
  setInterval() {}, setTimeout() { return 0; }, clearTimeout() {} };
sandbox.window = sandbox;
vm.runInNewContext(code, sandbox);
const tick = () => new Promise(r => setImmediate(r));
const click = b => (b.handlers.click || []).forEach(f => f.call(b, {}));
const out = {};
(async () => {
  await tick(); await tick();
  const rows = byId("player-log").children;
  const row = r => ({ kind: r.dataset.kind, icon: r.children[0].textContent,
    time: r.children.length > 2 ? r.children[1].textContent : "", text: r.children[r.children.length - 1].textContent });
  out.count = rows.length;
  out.shown = rows.filter(r => !r.hidden).length;
  out.event = row(rows[34]);
  out.enter = row(rows[35]);
  out.phone = row(rows[36]);
  out.weather = row(rows[0]);
  out.older = [byId("feed-older").hidden, byId("feed-older").textContent];
  click(byId("feed-older"));
  out.older_open = [rows.filter(r => !r.hidden).length, byId("feed-older").hidden];
  // the last line a resident said (main_script passes conversation lines in)
  sandbox.addTalkLine("Hasan Yılmaz", "Hasan Yılmaz", "Çay demledim", "theirs");
  sandbox.addTalkLine("Hasan Yılmaz", "Zehra Erdem", "Ellerine sağlık", "theirs");  // the partner's line in Hasan's log
  out.said = [sandbox.lastSaidBy("Hasan Yılmaz"), sandbox.lastSaidBy("Zehra Erdem"), sandbox.lastSaidBy("Kimse")];
  // Durum drops the empty body; Sesle names the way the voice goes
  sandbox.syncCard("person", "Ayşe Demir");
  out.tab_state = byId("side-card").dataset.tab;
  click(tabs[1]);
  out.far = [byId("talk-say-icon").textContent, byId("talk-say-label").textContent, byId("side-card").dataset.tab];
  // a poll brings the body beside Ayşe and a second message of the owner
  feed = Object.assign({}, feed, { items: [{ n: 39, t: "2026-02-13T07:14:00", type: "phone", name: "Ayşe Demir", text: "x" }],
    last: 39, visitor: { money: 5, tile: [1, 1], near: ["Ayşe Demir"] } });
  byId("phone-text").value = "x"; click(byId("phone-send")); await tick(); await tick(); await tick();
  out.near = [byId("talk-say-icon").textContent, byId("talk-say-label").textContent];
  // Telefon: the read mark is a class of its own (✓✓ in another colour)
  click(talk[1]);
  const plog = byId("phone-log").children;
  const status = plog.map(r => r.children.find(c => String(c.className).startsWith("pp-status"))).filter(Boolean);
  out.phone_status = status.map(s => [s.className, s.textContent]);
  // strip arrows: shown when the portraits overflow; the left one is off at the start
  out.arrows = arrows.map(b => [b.hidden, b.disabled]);
  click(arrows[1]);
  out.after_right = [list.scrollLeft > 0, arrows[0].disabled];
  list.scrollWidth = 400; sandbox.syncStripArrows();
  out.fit = arrows.map(b => b.hidden);
  console.log(JSON.stringify(out));
})();
"""


def run_node(driver, page):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node yok")
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "page.js").write_text(page, encoding="utf-8")
        (Path(tmp) / "driver.js").write_text(driver, encoding="utf-8")
        done = subprocess.run([node, "driver.js", "page.js"], cwd=tmp, capture_output=True, text=True, timeout=60)
    if done.returncode != 0:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout.strip().splitlines()[-1])


class DurumScriptRunTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        js = (TEMPLATES / "main_script.html").read_text()
        block = js.split("// ---- simsui")[1].split("// ---- end simsui")[0].split("\n", 1)[1]
        block = re.sub(r"\{% url 'api_start' %\}", "/api/start/", block)
        cls.got = run_node(SIMSUI_DRIVER, block)

    def test_mood_reason_comes_from_the_worst_needs(self):
        g = self.got
        self.assertEqual(g["why"], "çok aç, yorgun")
        self.assertEqual(g["calm"], "")  # below 60 nothing is worth saying
        self.assertEqual(g["worst_first"], "çok tuvaleti var, aç")

    def test_needs_turn_yellow_then_red_with_their_percent(self):
        g = self.got
        self.assertEqual(g["needs"], [[True, False, "%10"], [False, True, "%35"], [False, False, "%90"]])
        self.assertIn("acil", g["hunger_title"])

    def test_three_closest_people_with_a_direction(self):
        g = self.got
        self.assertEqual(g["close"], [["▲ Ayşe · dost", "sc-close-item warm"], ["▼ Cemal · kırgın", "sc-close-item cool"],
                                      ["▲ Hasan · yakın", "sc-close-item warm"]])
        self.assertFalse(g["close_hidden"])

    def test_last_said_and_the_empty_state(self):
        g = self.got
        self.assertEqual(g["said"], [False, "💬 “Bugün fırın kalabalık”"])
        self.assertTrue(g["empty"])
        self.assertEqual(g["none"], ["", True, True, False])  # no data yet: the guiding line shows

    def test_portrait_badge_for_sleep_talk_and_walk(self):
        s = self.got["states"]
        self.assertEqual(s["Ali Can"][:3], ["talk", "💬", "konuşuyor"])
        self.assertEqual(s["Uyku Su"][:3], ["sleep", "💤", "uyuyor"])
        self.assertEqual(s["Yol Cu"][:3], ["walk", "👣", "yürüyor"])
        self.assertEqual(s["Dur An"][:3], ["", "", ""])  # standing where the step began
        self.assertEqual(s["Yok Biri"][:3], ["", "", ""])
        self.assertEqual(s["Ali Can"][3], "Ali Can · konuşuyor · acil: Tokluk · 😊 neşeli · Yürüyor")


class PanelAndFeedScriptRunTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.got = run_node(OUTSIDE_DRIVER, render("outside_script.html"))

    def test_feed_rows_carry_a_kind_icon_and_the_game_time(self):
        g = self.got
        self.assertEqual(g["weather"], {"kind": "weather", "icon": "🌦", "time": "06:01", "text": "Hava: açık"})
        self.assertEqual(g["event"], {"kind": "news", "icon": "📣", "time": "07:10",
                                      "text": "Olay duyuruldu: Panayır · Meydan"})
        self.assertEqual(g["enter"], {"kind": "owner", "icon": "🧑", "time": "", "text": "Ziyaretçi: kasabaya girdi (1, 2)"})
        self.assertEqual(g["phone"]["kind"], "talk")

    def test_only_the_newest_rows_show_until_daha_eski(self):
        g = self.got
        self.assertEqual(g["count"], 38)
        self.assertEqual(g["shown"], 30)
        self.assertEqual(g["older"], [False, "Daha eski (8)"])
        self.assertEqual(g["older_open"], [38, True])

    def test_last_line_said_by_each_resident(self):
        # Zehra's line sits in Hasan's Konuş log, but it is neither Hasan's word nor (from that call) Zehra's
        self.assertEqual(self.got["said"], ["Çay demledim", "", ""])

    def test_durum_tab_and_the_sesle_way(self):
        g = self.got
        self.assertEqual(g["tab_state"], "state")
        self.assertEqual(g["far"], ["👻", "Görünmeyen ses", "say"])
        self.assertEqual(g["near"], ["🗣", "Yanında"])

    def test_phone_read_mark_has_its_own_class(self):
        self.assertEqual(self.got["phone_status"], [["pp-status seen", "✓✓ görüldü"], ["pp-status", "✓ gönderildi"]])

    def test_strip_arrows_follow_the_overflow(self):
        g = self.got
        self.assertEqual(g["arrows"], [[False, True], [False, False]])
        self.assertEqual(g["after_right"], [True, False])
        self.assertEqual(g["fit"], [True, True])


class PageMarkupTest(unittest.TestCase):
    def test_build_tray_tools_have_icons_and_the_tray_holds_the_own_field(self):
        home = (TEMPLATES / "home.html").read_text()
        tools = home.split('id="world-mode"')[1].split("</div>")[0]
        self.assertEqual(len(re.findall(r'class="bt-btn" data-world-mode="\w+"[^>]*><span class="bt-icon"', tools)), 4)
        pop = home.split('class="bt-pop"')[1].split('id="world-env"')[0]
        for ident in ("world-msg", "world-hint", "world-catalog", "world-own", "world-prop"):
            self.assertIn(f'id="{ident}"', pop)
        css = (TEMPLATES.parents[1] / "static_dirs/css/style.css").read_text()
        self.assertIn("bottom: calc(100% + 8px);", css.split(".bt-pop {")[1].split("}")[0])  # above the bar

    def test_every_button_has_a_name_and_touch_targets_are_40px(self):
        html = "".join((TEMPLATES / f).read_text() for f in ("home.html", "outside_panel.html"))
        for btn in re.findall(r"<button\b[^>]*>[\s\S]*?</button>", html):
            text = re.sub(r"<span[^>]*aria-hidden=\"true\"[^>]*>[\s\S]*?</span>|<[^>]+>|\s", "", btn)
            self.assertTrue(text or "aria-label=" in btn, btn)
        css = (TEMPLATES.parents[1] / "static_dirs/css/style.css").read_text()
        self.assertIn("--tap: 40px;", css)
        polish = css.split("AŞAMA 2")[1]
        self.assertIn("width: var(--tap);\n  height: var(--tap);", polish.split(".control-btn {")[1].split("}")[0] + "}")

    def test_mode_change_fades_in_quickly_and_not_with_reduced_motion(self):
        css = (TEMPLATES.parents[1] / "static_dirs/css/style.css").read_text()
        rule = css.split('.cmd-bar[data-ui-mode="visit"] [data-tray="visit"] {')[1].split("}")[0]
        sec = float(re.search(r"animation: cb-tray-in ([\d.]+)s", rule).group(1))
        self.assertLessEqual(sec, 0.15)
        self.assertIn("animation: none !important;", css.split("prefers-reduced-motion: reduce")[1])

    def test_no_favicon_request_and_a_dark_scrollbar_on_ayarlar(self):
        base = (TEMPLATES.parent / "base.html").read_text()
        self.assertRegex(base, r'<link rel="icon" href="data:image/svg\+xml,')
        css = (TEMPLATES.parents[1] / "static_dirs/css/style.css").read_text()
        self.assertIn("color-scheme: dark;", css.split("html {")[1].split("}")[0])
        self.assertIn("scrollbar-color:", css.split("Ayarlar: a dark scrollbar")[1])


if __name__ == "__main__":
    unittest.main()
