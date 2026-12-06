"""Life-sim style card (simsui): need bars, goal bar, now / next, relations, mood colours,
the joined run, the 403 text, the Konuş double line. The page script is run by node against a
small fake DOM (skipped where there is no node); the two new movement fields are checked in
Python (no model call, no real limbic)."""

import datetime
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import reverie
from tests.test_outside_page import render
from tests.test_reverie_api import StepPersona, make_step_server

TEMPLATES = Path(__file__).resolve().parents[3] / "environment/frontend_server/templates/home"


def at(hour, minute=0):
    return datetime.datetime(2023, 2, 13, hour, minute)


class PlanNextTest(unittest.TestCase):
    SCHEDULE = [["uyku", 420], ["kahvaltı", 60], ["Fırın'da çalışma", 240], ["öğle yemeği", 60]]

    def scratch(self, now, schedule=None):
        return SimpleNamespace(curr_time=now, f_daily_schedule=self.SCHEDULE if schedule is None else schedule)

    def test_next_is_the_following_slot_with_its_start(self):
        self.assertEqual(reverie._plan_next(self.scratch(at(7, 30))), {"at": "08:00", "text": "Fırın'da çalışma"})
        self.assertEqual(reverie._plan_next(self.scratch(at(8, 10))), {"at": "12:00", "text": "öğle yemeği"})
        self.assertEqual(reverie._plan_next(self.scratch(at(3))), {"at": "07:00", "text": "kahvaltı"})

    def test_same_task_in_a_row_is_skipped(self):
        schedule = [["uyku", 420], ["Uyku", 60], ["kahvaltı", 60]]
        self.assertEqual(reverie._plan_next(self.scratch(at(2), schedule)), {"at": "08:00", "text": "kahvaltı"})

    def test_none_without_a_plan_or_after_its_end(self):
        self.assertIsNone(reverie._plan_next(self.scratch(at(9), [])))
        self.assertIsNone(reverie._plan_next(self.scratch(at(13, 30))))  # last slot ends 13:00 -> past the plan
        self.assertIsNone(reverie._plan_next(SimpleNamespace(curr_time=None, f_daily_schedule=self.SCHEDULE)))
        self.assertIsNone(reverie._plan_next(SimpleNamespace(curr_time=at(9))))  # no schedule attribute

    def test_malformed_rows_are_ignored(self):
        schedule = [["uyku", 480], "x", ["kahvaltı"], ["çalışma", 60]]
        self.assertEqual(reverie._plan_next(self.scratch(at(1), schedule)), {"at": "08:00", "text": "çalışma"})


class RelationsTest(unittest.TestCase):
    def bonds(self, table):
        mind = SimpleNamespace(state=SimpleNamespace(relationships=table))
        return mock.patch.object(reverie.emotions, "mind", return_value=mind)

    def test_score_label_and_order(self):
        table = {
            "Ayşe": {"affection": 0.6, "trust": 0.4, "resentment": 0.0},
            "Cemal": {"affection": 0.3, "trust": 0.0, "resentment": 0.5},
            "Dilek": {"affection": 0.05, "trust": -0.3, "resentment": 0.0},
            "Eren": {"affection": 0.15, "trust": 0.0, "resentment": 0.0},
            "Boş": {"affection": 0.0, "trust": 0.0, "resentment": 0.0},
        }
        with self.bonds(table):
            rows = reverie._relations(SimpleNamespace())
        self.assertEqual([r["name"] for r in rows], ["Ayşe", "Cemal", "Eren", "Dilek"])  # strongest bond first; "Boş" has none
        by = {r["name"]: r for r in rows}
        self.assertEqual((by["Ayşe"]["score"], by["Ayşe"]["label"]), (80, "dost"))
        self.assertEqual((by["Cemal"]["score"], by["Cemal"]["label"]), (-20, "kırgın"))
        self.assertEqual((by["Dilek"]["score"], by["Dilek"]["label"]), (-10, "soğuk"))
        self.assertEqual((by["Eren"]["score"], by["Eren"]["label"]), (15, "tanıdık"))

    def test_at_most_eight_and_clamped(self):
        table = {f"K{i}": {"affection": 1.0, "trust": 1.0, "resentment": 0.0} for i in range(12)}
        with self.bonds(table):
            rows = reverie._relations(SimpleNamespace())
        self.assertEqual(len(rows), 8)
        self.assertTrue(all(-100 <= r["score"] <= 100 for r in rows))
        self.assertEqual(rows[0]["score"], 100)

    def test_no_bonds_or_a_failing_mind_is_an_empty_list(self):
        with self.bonds({}):
            self.assertEqual(reverie._relations(SimpleNamespace()), [])
        with mock.patch.object(reverie.emotions, "mind", side_effect=RuntimeError("no db")):
            self.assertEqual(reverie._relations(SimpleNamespace()), [])


class MovementPayloadTest(unittest.TestCase):
    def test_every_persona_entry_carries_needs_next_and_relations(self):
        a = StepPersona("A")
        a.scratch.needs = {"hunger": 40.0, "fatigue": 10.0, "bladder": 5.0}
        a.scratch.curr_time = at(7, 30)
        a.scratch.f_daily_schedule = [["uyku", 420], ["kahvaltı", 60], ["çalışma", 240]]
        server = make_step_server([a, StepPersona("B")])
        env = {n: {"x": t[0], "y": t[1]} for n, t in server.personas_tile.items()}
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with (
            mock.patch.object(reverie, "fs_temp_storage", tmp.name),
            mock.patch.object(reverie.emotions, "mood", return_value="calm"),
            mock.patch.object(reverie.emotions, "mind", side_effect=RuntimeError("no db")),
            mock.patch.object(reverie.cli, "print_error"),
            mock.patch.object(reverie.cli, "print_info"),
        ):
            movements = server._process_step_unlocked({"environment": env})
        got = movements["persona"]
        self.assertEqual(got["A"]["needs"], {"hunger": 40.0, "fatigue": 10.0, "bladder": 5.0})
        self.assertEqual(got["A"]["next"], {"at": "08:00", "text": "çalışma"})
        self.assertEqual(got["A"]["relations"], [])
        self.assertIsNone(got["B"]["next"])
        self.assertEqual(got["B"]["relations"], [])


def run_node(driver, code):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node yok")
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "block.js").write_text(code, encoding="utf-8")
        (Path(tmp) / "driver.js").write_text(driver, encoding="utf-8")
        done = subprocess.run([node, "driver.js", "block.js"], cwd=tmp, capture_output=True,
                              text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


FAKE_DOM = r"""
const vm = require("vm");
const fs = require("fs");
const code = fs.readFileSync(process.argv[2], "utf8");
class El {
  constructor(id) {
    this.id = id; this.hidden = false; this.children = []; this.style = {}; this.dataset = {};
    this.className = ""; this.title = ""; this.value = ""; this.disabled = false; this.tabIndex = 0; this.scrollTop = 0;
    this.scrollHeight = 0; this._text = ""; this._cls = new Set(); this.attrs = {};
    this.classList = { add: c => this._cls.add(c), remove: c => this._cls.delete(c),
      toggle: (c, on) => { if (on === undefined ? !this._cls.has(c) : on) this._cls.add(c); else this._cls.delete(c); },
      contains: c => this._cls.has(c) };
  }
  set textContent(v) { this._text = String(v); this.children = []; }
  get textContent() { return this._text; }
  appendChild(c) { this.children.push(c); return c; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  addEventListener(t, f) { (this.handlers = this.handlers || {})[t] = [...((this.handlers || {})[t] || []), f]; }
  dispatchEvent() {}
  closest() { return null; }
  focus() {}
  querySelector() { return null; }
  has(c) { return this._cls.has(c) || this.className.split(" ").includes(c); }
}
const cache = {};
const byId = id => cache[id] || (cache[id] = new El(id));
const document = { getElementById: byId, createElement: () => new El("new") };
"""


class SimsuiBlockTest(unittest.TestCase):
    DRIVER = FAKE_DOM + r"""
let webStartedCalls = [], sims = [], msgs = [], fetches = [];
const sb = { document, console, LLM_STATUS_URL: "/api/status/", CSRF_TOKEN: "t",
  webStarted: false,
  setStarted: on => webStartedCalls.push(on), updateSimStatus: t => sims.push(t),
  maybeRequestSimulation: () => sims.push("sim"), showStartMessage: t => msgs.push(t),
  fetch: async (url, opt) => { fetches.push([url, opt && opt.method]);
    return sb._reply(url); } };
vm.runInNewContext(code + "\n;this.api = { NEED_ROWS, needGood, needCritical, moodTone, moodColor, renderVitals," +
  " renderRelations, chipVitals, joinRunning, joinAtLoad, startFailText, healthSick, MOOD_DOT_FONT };", sb);
const api = sb.api;
const out = {};
out.need_rows = api.NEED_ROWS; out.mood_font = api.MOOD_DOT_FONT;
const needs = { hunger: 30, fatigue: 90, bladder: 0 };
// a: need bars
api.renderVitals({ needs, goalPercent: 40, action: "Çay demliyor", next: { at: "14:00", text: "Kütüphane" } });
out.a_width = ["hunger", "fatigue", "bladder"].map(k => byId("need-" + k + "-fill").style.width);
out.a_low = ["hunger", "fatigue", "bladder"].map(k => byId("need-" + k).has("low"));
out.a_good = [api.needGood(30), api.needGood(100), api.needGood(0), api.needGood(150), api.needGood(-5)];
out.a_crit = [api.needCritical(84), api.needCritical(85), api.needCritical(undefined)];
out.a_goal = [byId("sel-goal-bar").hidden, byId("sel-goal-fill").style.width, byId("sel-goal-pct").textContent];
out.a_now = byId("sel-now").textContent;
out.a_next = [byId("sel-next").hidden, byId("sel-next").textContent];
api.renderVitals({ needs: null, goalPercent: null, action: "", next: null });
out.a_empty = [byId("sel-goal-bar").hidden, byId("sel-next").hidden, byId("need-hunger-fill").style.width];
// b: relations
api.renderRelations([{ name: "Ayşe Demir", score: 80, label: "dost" }, { name: "Cemal", score: -40, label: "kırgın" }]);
const rows = byId("rel-list").children;
out.b_rows = rows.map(r => r.children.map(c => c.textContent));
const fill = r => r.children[1].children[0];
out.b_fill = rows.map(r => ({ cls: fill(r).className, left: fill(r).style.left, width: fill(r).style.width }));
out.b_empty_hidden = byId("rel-empty").hidden;
api.renderRelations([]);
out.b_none = [byId("rel-list").children.length, byId("rel-empty").hidden, byId("rel-empty").textContent];
api.renderRelations(undefined);
out.b_undef = byId("rel-empty").hidden;
api.renderRelations([{ name: "<b>x</b>", score: 10, label: "yakın" }]);
out.b_text = byId("rel-list").children[0].children[0].textContent;
// b2: values missing or extreme: nothing throws, text stays text, the bar stays inside the track
api.renderVitals({ needs: {}, goalPercent: null, action: "x".repeat(300), next: { text: "Kütüphane" } });
out.b2_next_no_time = byId("sel-next").textContent;
out.b2_now_long = byId("sel-now").textContent.length;
api.renderVitals({ needs: {}, next: { at: "14:00", text: "" } });
out.b2_next_empty = [byId("sel-next").hidden, byId("sel-next").textContent];
api.renderVitals({ needs: {}, next: { at: "14:00" } });
out.b2_next_no_text = byId("sel-next").hidden;
api.renderRelations([{ score: "x" }, { name: "A".repeat(80), score: 900, label: "çok yakın arkadaş" }, { name: "B", score: -900, label: null }]);
out.b2_rows = byId("rel-list").children.map(r => r.children.map(c => c.textContent));
out.b2_fill = byId("rel-list").children.map(r => { const f = r.children[1].children[0]; return [f.style.left, f.style.width]; });
// c: mood tones
out.c_tone = ["😊 neşeli", "🤩 coşkulu", "😄 mutlu", "😐 sakin", "🙂 huzurlu", "😕 keyifsiz", "😢 üzgün", "😞 çökkün",
  "😣 çok acı içinde", "garip bir şey", "", undefined].map(api.moodTone);
out.c_color = ["good", "neutral", "bad"].map(api.moodColor);
out.c_sick = ["🤒 hasta", "🤧 rahatsız", "😷 toparlanıyor", "", undefined].map(api.healthSick);
// d: chips
const chip = new El("chip");
api.chipVitals(chip, { mood: "😢 üzgün", needs: { hunger: 90, fatigue: 0, bladder: 0 } });
out.d_bad = [chip.has("mood-bad"), chip.has("mood-good"), chip.has("chip-warn")];
api.chipVitals(chip, { mood: "😊 neşeli", needs: { hunger: 50, fatigue: 0, bladder: 0 } });
out.d_good = [chip.has("mood-bad"), chip.has("mood-good"), chip.has("chip-warn")];
api.chipVitals(chip, { mood: "", needs: {} });
out.d_none = [chip.has("mood-bad"), chip.has("mood-good"), chip.has("mood-neutral"), chip.has("chip-warn")];
// e: 403 text
out.e = [api.startFailText(403, {}), api.startFailText(403, { message: "x" }), api.startFailText(409, { message: "Koşu ilerledi" }),
  api.startFailText(500, {}), api.startFailText(409, {})];
(async () => {
  // f: a run already going: the page joins it and shows the watching state
  sb._reply = url => url === "/api/status/"
    ? { ok: true, status: 200, json: async () => ({ started: true }) }
    : { ok: true, status: 200, json: async () => ({ status: "ok", started: true, reload: false }) };
  out.f_joined = await api.joinRunning();
  out.f_calls = webStartedCalls.slice(); out.f_fetches = fetches.slice(); out.f_sims = sims.slice();
  // g: nothing running: Başlat stays
  webStartedCalls = []; fetches = [];
  sb._reply = () => ({ ok: true, status: 200, json: async () => ({ started: false }) });
  out.g_joined = await api.joinRunning();
  out.g_calls = webStartedCalls.slice(); out.g_fetches = fetches.map(f => f[0]);
  // h: status unreachable: Başlat stays, no throw
  webStartedCalls = [];
  sb._reply = () => { throw new Error("down"); };
  out.h_joined = await api.joinRunning();
  out.h_calls = webStartedCalls.slice();
  // i: already watching: nothing is asked
  sb.webStarted = true; fetches = [];
  out.i_joined = await api.joinRunning(); out.i_fetches = fetches.length;
  // j: the join is refused (403): the reason is shown, Başlat stays
  sb.webStarted = false; webStartedCalls = []; msgs.length = 0;
  sb._reply = url => url === "/api/status/"
    ? { ok: true, status: 200, json: async () => ({ started: true }) }
    : { ok: false, status: 403, json: async () => ({}) };
  out.j_joined = await api.joinRunning();
  out.j_calls = webStartedCalls.slice(); out.j_msgs = msgs.slice();
  // k: loaded while the town runs: no Başlat while the join is out, then watching
  const hero = () => ["hero-label", "hero-base", "hero-start"].map(id => byId(id).hidden);
  webStartedCalls = []; out.k_during = null;
  sb._reply = url => {
    if (url !== "/api/status/") out.k_during = [hero(), byId("hero-message").textContent];
    return url === "/api/status/"
      ? { ok: true, status: 200, json: async () => ({ started: true }) }
      : { ok: true, status: 200, json: async () => ({ status: "ok", started: true }) };
  };
  out.k_joined = await api.joinAtLoad(true);
  out.k_after = [hero(), byId("hero-message").textContent, webStartedCalls.slice()];
  // l: the join is refused: Başlat comes back with the reason
  sb._reply = url => url === "/api/status/"
    ? { ok: true, status: 200, json: async () => ({ started: true }) }
    : { ok: false, status: 403, json: async () => ({}) };
  sb.showStartMessage = t => { byId("hero-message").textContent = t; };
  out.l_joined = await api.joinAtLoad(true);
  out.l_after = [hero(), byId("hero-message").textContent];
  // m: nothing running at load: no connecting line, the join is still tried
  byId("hero-message").textContent = ""; fetches = [];
  sb._reply = () => ({ ok: true, status: 200, json: async () => ({ started: false }) });
  out.m_joined = await api.joinAtLoad(false);
  out.m_after = [hero(), byId("hero-message").textContent, fetches.map(f => f[0])];
  console.log(JSON.stringify(out));
})();
"""

    @classmethod
    def block(cls):
        js = (TEMPLATES / "main_script.html").read_text()
        block = js.split("// ---- simsui")[1].split("// ---- end simsui")[0].split("\n", 1)[1]
        return re.sub(r"\{% url 'api_start' %\}", "/api/start/", block)

    @classmethod
    def setUpClass(cls):
        cls.got = run_node(cls.DRIVER, cls.block())

    def test_need_bars_are_full_when_good_and_low_class_at_the_critical_level(self):
        g = self.got
        # needs are severities (0 = fine, 100 = desperate: persona/needs.py): the bar shows 100 - value
        self.assertEqual(g["a_width"], ["70%", "10%", "100%"])
        self.assertEqual(g["a_low"], [False, True, False])
        self.assertEqual(g["a_good"], [70, 0, 100, 0, 100])
        self.assertEqual(g["a_crit"], [False, True, False])  # needs.CRITICAL = 85
        self.assertEqual(g["a_empty"][2], "100%")

    def test_goal_bar_now_and_next(self):
        g = self.got
        self.assertEqual(g["a_goal"], [False, "40%", "%40"])  # the bar width, then the Turkish label
        self.assertEqual(g["a_now"], "Şimdi: Çay demliyor")
        self.assertEqual(g["a_next"], [False, "Sırada: 14:00 · Kütüphane"])
        self.assertEqual(g["a_empty"][:2], [True, True])  # no goal, no next: both hidden

    def test_relations_list_and_empty_state(self):
        g = self.got
        self.assertEqual(g["b_rows"], [["Ayşe Demir", "", "dost"], ["Cemal", "", "kırgın"]])
        self.assertEqual(g["b_fill"][0], {"cls": "sc-rel-fill warm", "left": "50%", "width": "40%"})
        self.assertEqual(g["b_fill"][1], {"cls": "sc-rel-fill cool", "left": "30%", "width": "20%"})
        self.assertTrue(g["b_empty_hidden"])
        self.assertEqual(g["b_none"], [0, False, "Henüz kimseyle arası belli değil"])
        self.assertFalse(g["b_undef"])
        self.assertEqual(g["b_text"], "<b>x</b>")  # text, never markup

    def test_next_line_and_relations_survive_missing_and_extreme_values(self):
        g = self.got
        self.assertEqual(g["b2_next_no_time"], "Sırada: Kütüphane")
        self.assertEqual(g["b2_next_empty"], [True, ""])
        self.assertTrue(g["b2_next_no_text"])
        self.assertEqual(g["b2_rows"], [["", "", ""], ["A" * 80, "", "çok yakın arkadaş"], ["B", "", ""]])
        self.assertEqual(g["b2_fill"], [["50%", "0%"], ["50%", "50%"], ["0%", "50%"]])  # clamped to the track

    def test_long_card_lines_are_cut_with_an_ellipsis_not_wider_than_the_card(self):
        css = (TEMPLATES.parents[1] / "static_dirs/css/style.css").read_text()
        for sel in (".sc-line", ".sc-rel-name", ".sc-rel-label"):
            rule = css.split("\n" + sel + " {")[1].split("}")[0]
            for decl in ("white-space: nowrap", "overflow: hidden", "text-overflow: ellipsis"):
                self.assertIn(decl, rule, sel)

    def test_need_labels_name_the_good_end_of_the_bar(self):
        self.assertEqual([label for _k, label in self.got["need_rows"]], ["Tokluk", "Dinçlik", "Rahatlık"])

    def test_mood_mark_is_as_big_as_the_emoji_beside_it(self):
        g = self.got
        self.assertGreaterEqual(int(re.match(r"(\d+)px", g["mood_font"]).group(1)), 20)
        self.assertEqual(g["mood_font"], "22px sans-serif")

    def test_mood_colours_come_from_the_mood_words(self):
        g = self.got
        self.assertEqual(g["c_tone"], ["good", "good", "good", "neutral", "neutral", "bad", "bad", "bad",
                                       "bad", "neutral", "neutral", "neutral"])
        self.assertEqual(g["c_color"], ["#4caf50", "#e6c34a", "#e5534b"])
        self.assertEqual(g["c_sick"], [True, True, False, False, False])

    def test_chip_gets_a_mood_border_and_a_warning_dot_for_a_critical_need(self):
        g = self.got
        self.assertEqual(g["d_bad"], [True, False, True])
        self.assertEqual(g["d_good"], [False, True, False])
        self.assertEqual(g["d_none"], [False, False, True, False])  # unknown mood is neutral

    def test_403_names_the_reason(self):
        g = self.got
        self.assertEqual(g["e"][0], "Bu adresten başlatma izni yok (güvenlik). Sayfayı kasabanın kendi adresinden aç.")
        self.assertEqual(g["e"][1], g["e"][0])
        self.assertEqual(g["e"][2], "Koşu ilerledi")
        self.assertEqual(g["e"][3:], ["Bir hata oluştu.", "Bir hata oluştu."])

    def test_a_page_loaded_while_the_town_runs_shows_no_basla_until_joined(self):
        g = self.got
        self.assertEqual(g["k_during"], [[True, True, True], "Kasabaya bağlanılıyor…"])
        self.assertTrue(g["k_joined"])
        self.assertEqual(g["k_after"], [[False, False, False], "", [True]])  # (the hero is hidden by setStarted)
        self.assertFalse(g["l_joined"])
        self.assertEqual(g["l_after"], [[False, False, False], g["e"][0]])
        self.assertFalse(g["m_joined"])
        self.assertEqual(g["m_after"], [[False, False, False], "", ["/api/status/"]])

    def test_a_running_run_is_joined_by_the_page(self):
        g = self.got
        self.assertTrue(g["f_joined"])
        self.assertEqual(g["f_calls"], [True])
        self.assertEqual(g["f_fetches"], [["/api/status/", None], ["/api/start/", "POST"]])
        self.assertIn("sim", g["f_sims"])
        self.assertFalse(g["g_joined"])
        self.assertEqual((g["g_calls"], g["g_fetches"]), ([], ["/api/status/"]))
        self.assertEqual((g["h_joined"], g["h_calls"]), (False, []))
        self.assertEqual((g["i_joined"], g["i_fetches"]), (False, 0))
        self.assertFalse(g["j_joined"])
        self.assertEqual(g["j_calls"], [])
        self.assertEqual(g["j_msgs"], ["Bu adresten başlatma izni yok (güvenlik). Sayfayı kasabanın kendi adresinden aç."])


class TalkDedupTest(unittest.TestCase):
    DRIVER = FAKE_DOM + r"""
const code2 = code.replace(/^\s*<script[^>]*>/, "").replace(/<\/script>\s*$/, "");
const win = {};
const sb = { document: Object.assign(document, { createTextNode: () => new El("t"),
    querySelectorAll: () => [], querySelector: () => byId("fields") }),
  window: win, CSRF_TOKEN: "t", Event: class {}, fetch: async () => ({ ok: true, status: 200, json: async () => ({}) }),
  setInterval() {}, setTimeout() {}, clearTimeout() {}, console, renderRelations: () => {} };
vm.runInNewContext(code2, sb);
const out = {};
win.syncCard("person", "Ayşe Demir", "say");   // Konuş (the card opens on Durum otherwise)
byId("outside-form").hidden = false;
const shown = () => byId("talk-log").children.map(r => r.children[1].textContent);
win.addTalkLine("Ayşe Demir", "Ayşe Demir", "Merhaba", "theirs");
win.addTalkLine("Ayşe Demir", "Ayşe Demir", "Merhaba", "theirs");   // the same speaker, the same line, twice in a row
out.a = shown();
win.addTalkLine("Ayşe Demir", "Cemal", "Merhaba", "theirs");        // another speaker says it: kept
win.addTalkLine("Ayşe Demir", "Ayşe Demir", "Merhaba", "theirs");   // not in a row any more: kept
out.b = shown();
win.addTalkLine("Ayşe Demir", "Ziyaretçi", "Merhaba", "mine");     // the visitor says the same words: kept
out.c = shown();
console.log(JSON.stringify(out));
"""

    def test_a_speakers_same_line_twice_in_a_row_is_added_once(self):
        got = run_node(self.DRIVER, render("outside_script.html"))
        self.assertEqual(got["a"], ["Merhaba"])
        self.assertEqual(got["b"], ["Merhaba"] * 3)
        self.assertEqual(got["c"], ["Merhaba"] * 4)


class PanelMarkupTest(unittest.TestCase):
    def test_card_has_the_bars_the_now_next_lines_and_the_relations_tab(self):
        html = render("outside_panel.html")
        for ident in ("need-hunger-fill", "need-fatigue-fill", "need-bladder-fill", "sel-goal-bar", "sel-goal-fill",
                      "sel-now", "sel-next", "pane-rel", "rel-list", "rel-empty"):
            self.assertIn(f'id="{ident}"', html)
        for label in ("Tokluk", "Dinçlik", "Rahatlık", "İlişkiler"):
            self.assertIn(label, html)
        for old in ("Açlık", "Yorgunluk", "Tuvalet"):  # a full bar is good: the old words read backwards
            self.assertNotIn(old, html)
        self.assertRegex(html, r'data-tab="rel"')

    def test_scripts_never_put_resident_text_in_html(self):
        for name in ("main_script.html", "outside_script.html"):
            block = (TEMPLATES / name).read_text()
            if name == "main_script.html":
                block = block.split("// ---- simsui")[1].split("// ---- end simsui")[0]
            self.assertNotIn("innerHTML", block, name)

    def test_page_joins_a_running_run_on_load_and_the_map_dot_is_placed_with_the_bubble(self):
        js = (TEMPLATES / "main_script.html").read_text()
        self.assertIn("joinAtLoad(RUNNING_AT_LOAD);", js.split("// ---- end simsui")[1])
        body = js.split("function placeBubble(name) {")[1].split("\n\t}\n")[0]
        self.assertIn("placeMoodDot(name)", body)


if __name__ == "__main__":
    unittest.main()
