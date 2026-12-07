"""Fixes from the UI audit on the live page (2026-12-06), run by node against small fake DOMs.

Each test runs the page's own script (a function or a marked block of main_script.html /
outside_script.html), not a copy of it. Skipped where there is no node.
"""

import re
import unittest
from pathlib import Path

from tests.test_simsui import FAKE_DOM, run_node

TEMPLATES = Path(__file__).resolve().parents[3] / "environment/frontend_server/templates/home"
CSS = TEMPLATES.parents[1] / "static_dirs/css/style.css"
MAIN = TEMPLATES / "main_script.html"

# FAKE_DOM's El, plus what these blocks also call
EXTRA = r"""
El.prototype.getAttribute = function (k) { return k in this.attrs ? this.attrs[k] : null; };
El.prototype.replaceChildren = function () { this.children = []; };
"""


def js_function(src: str, name: str) -> str:
    """The source of `function name(...) {...}` (braces counted; the bodies used here have
    no braces inside strings)."""
    start = src.index(f"function {name}(")
    depth = 0
    for i in range(src.index("{", start), len(src)):
        depth += {"{": 1, "}": -1}.get(src[i], 0)
        if depth == 0:
            return src[start:i + 1]
    raise ValueError(name)


class StatusDotTest(unittest.TestCase):
    """The dot said "Hazır" (grey) 90% of the time while the town ran: between two /simulate
    batches. Running reads as running, Duraklat as paused."""

    DRIVER = FAKE_DOM + r"""
const sb = {};
vm.runInNewContext(code + "\n;this.f = simStatusView;", sb);
const v = sb.f;
console.log(JSON.stringify({
  between: v("Hazır", false, "", true, false),
  paused: v("Hazır", false, "", false, true),
  not_started: v("Hazır", false, "", false, false),
  stopped: v("Durduruldu", false, "", false, false),
  batch: v("Simüle ediliyor...", true, "", true, false),
  model_waits: v("Hazır", false, "waiting", true, false),
  model_down: v("Hazır", false, "down", true, false),
}));
"""

    def test_running_town_is_green_between_batches_and_pause_is_red(self):
        got = run_node(self.DRIVER, js_function(MAIN.read_text(), "simStatusView"))
        self.assertEqual(got["between"], ["Simüle ediliyor", "simulating"])
        self.assertEqual(got["paused"], ["Duraklatıldı", "paused"])
        self.assertEqual(got["not_started"], ["Hazır", "ready"])
        self.assertEqual(got["stopped"], ["Duraklatıldı", "paused"])
        self.assertEqual(got["batch"], ["Simüle ediliyor", "simulating"])
        self.assertEqual(got["model_waits"], ["Model bekleniyor", "waiting"])
        self.assertEqual(got["model_down"], ["Duraklatıldı", "paused"])

    def test_play_and_pause_repaint_the_dot(self):
        js = MAIN.read_text()
        for button in ("play_button", "pause_button"):
            handler = js.split(f'document.getElementById("{button}").addEventListener("click"')[1]
            self.assertIn("renderSimStatus();", handler.split("});")[0], button)


class ChipWarnTitleTest(unittest.TestCase):
    """The chip's red dot (a critical need) had no words, not even on hover."""

    DRIVER = FAKE_DOM + EXTRA + r"""
const sb = { document, console };
vm.runInNewContext(code + "\n;this.chipVitals = chipVitals;", sb);
const chip = new El("chip"); chip.attrs["data-persona-name"] = "Ayşe Demir";
const out = {};
sb.chipVitals(chip, { mood: "", needs: { hunger: 90, fatigue: 10, bladder: 95 } });
out.urgent = [chip.title, chip.classList.contains("chip-warn")];
sb.chipVitals(chip, { mood: "", needs: { hunger: 10, fatigue: 10, bladder: 10 } });
out.fine = [chip.title, chip.classList.contains("chip-warn")];
console.log(JSON.stringify(out));
"""

    def test_red_dot_names_the_needs_in_the_title(self):
        block = MAIN.read_text().split("// ---- simsui")[1].split("// ---- end simsui")[0].split("\n", 1)[1]
        block = re.sub(r"\{% url 'api_start' %\}", "/api/start/", block)
        got = run_node(self.DRIVER, block)
        self.assertEqual(got["urgent"], ["Ayşe Demir · acil: Tokluk, Rahatlık", True])
        self.assertEqual(got["fine"], ["Ayşe Demir", False])


class ProfileFormTest(unittest.TestCase):
    """Ekle with an empty form complained; a later good Ekle left the complaint on screen."""

    DRIVER = FAKE_DOM + EXTRA + r"""
const msgs = [];
const store = new Map();
const sb = { document: { getElementById: byId, createElement: () => new El("new"), querySelectorAll: () => [] },
  localStorage: { getItem: k => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, v) },
  fetch: async () => ({ json: async () => ({}) }), LLM_STATUS_URL: "/api/status/",
  showStartMessage: t => msgs.push(t), console };
byId("pf-kind").value = "openai";
vm.runInNewContext(code, sb);
const click = id => byId(id).handlers.click.forEach(f => f.call(byId(id), {}));
const out = {};
click("pf-add");
out.empty = msgs[msgs.length - 1];
byId("pf-name").value = "opencode"; byId("pf-model").value = "glm-5.3"; byId("pf-base-url").value = "https://x/v1";
click("pf-add");
out.after_good = msgs[msgs.length - 1];
const li = byId("llm-profile-list").children[0];
out.del_label = li.children[1].attrs["aria-label"];
console.log(JSON.stringify(out));
"""

    def test_a_good_add_clears_the_complaint_and_sil_names_the_profile(self):
        js = MAIN.read_text()
        block = js.split("// ---- model profiles")[1].split("// ---- end model profiles")[0].split("\n", 1)[1]
        got = run_node(self.DRIVER, block)
        self.assertEqual(got["empty"], "Profil için ad (genel olmayan) ve model adı gerekli.")
        self.assertEqual(got["after_good"], "")
        self.assertEqual(got["del_label"], "opencode profilini sil")

    def test_profile_inputs_have_names_not_only_placeholders(self):
        home = (TEMPLATES / "home.html").read_text()
        form = home.split('id="llm-profile-form"')[1].split('<div class="sp-row">')[0]
        for field in re.findall(r"<(?:input|select)\b[^>]*>", form):
            self.assertIn("aria-label=", field, field)


class WeatherIconTest(unittest.TestCase):
    """The weather in the bar was an emoji with a hover title only; empty weather left a gap."""

    DRIVER = FAKE_DOM + EXTRA + r"""
const icon = byId("weather-icon");
const sb = { document: { getElementById: byId, querySelector: () => null },
  WEATHER_ICON: { "yağmurlu": "🌧️" }, worldSky: null, gameScene: null, console };
vm.runInNewContext(code + "\n;this.setSky = setSky;", sb);
const out = {};
sb.setSky("yağmurlu", "ayaz");
out.rain = [icon.textContent, icon.attrs.role, icon.attrs["aria-label"], icon.hidden];
sb.setSky(null, null);
out.none = [icon.textContent, icon.hidden];
console.log(JSON.stringify(out));
"""

    def test_icon_is_read_out_and_hidden_without_weather(self):
        got = run_node(self.DRIVER, js_function(MAIN.read_text(), "setSky"))
        self.assertEqual(got["rain"], ["🌧️", "img", "Hava: yağmurlu, ayaz", False])
        self.assertEqual(got["none"], ["", True])


class CardFormTest(unittest.TestCase):
    """outside_script on a fake card: an error stayed when another tab was opened, an empty
    Konuş did nothing, and an empty diary looked like an error (orange)."""

    DRIVER = FAKE_DOM + EXTRA + r"""
const tabs = ["say", "give", "diary", "rel"].map(t => { const b = new El("tab-" + t); b.dataset.tab = t; return b; });
const fields = new El("fields");
let diary = { ok: true, status: 200, body: { entries: [] } };
const feed = { run: "r", items: [], last: 0, visitor: { money: 5 }, events: [], places: [], shops: [], stats: null };
const sb = { window: {}, CSRF_TOKEN: "t", webStarted: true, console,
  Event: class { constructor(t) { this.type = t; } },
  document: { getElementById: byId, createElement: () => new El("new"), createTextNode: () => new El("text"),
    querySelector: sel => (sel === "#outside-form .sc-fields" ? fields : null),
    querySelectorAll: sel => (sel === "#card-tabs .sc-tab" ? tabs : []) },
  fetch: async url => (String(url).includes("/api/diary/")
    ? { ok: diary.ok, status: diary.status, json: async () => diary.body }
    : { ok: true, status: 200, json: async () => feed }),
  setInterval() {}, setTimeout() {}, clearTimeout() {} };
byId("outside-action").value = "say";
vm.runInNewContext(code.replace(/^\s*<script[^>]*>/, "").replace(/<\/script>\s*$/, ""), sb);
const tick = () => new Promise(r => setImmediate(r));
const click = b => b.handlers.click.forEach(f => f.call(b, {}));
const submit = () => byId("outside-form").handlers.submit.forEach(f => f.call(byId("outside-form"),
  { type: "submit", preventDefault() {} }));
const out = {};
(async () => {
  await tick();
  sb.window.syncCard("person", "Ayşe Demir");
  click(tabs[1]);                                  // Ver
  byId("outside-error").textContent = "Yeterli paran yok (1000 TL kaldı).";
  click(tabs[0]);                                  // Konuş
  out.after_switch = byId("outside-error").textContent;
  byId("outside-text").value = "  ";
  submit(); await tick();
  out.empty_say = byId("outside-error").textContent;
  click(tabs[2]); await tick(); await tick();      // Günlük, nothing written yet
  out.diary_empty = [byId("diary-msg").textContent, byId("diary-msg").classList.contains("pp-empty")];
  diary = { ok: false, status: 500, body: {} };
  click(tabs[0]); click(tabs[2]); await tick(); await tick();
  out.diary_error = [byId("diary-msg").textContent, byId("diary-msg").classList.contains("pp-empty")];
  console.log(JSON.stringify(out));
})();
"""

    def test_errors_belong_to_their_tab_and_empty_is_not_an_error(self):
        got = run_node(self.DRIVER, (TEMPLATES / "outside_script.html").read_text())
        self.assertEqual(got["after_switch"], "")
        self.assertEqual(got["empty_say"], "Ne söyleyeceğini yaz")
        self.assertEqual(got["diary_empty"], ["Henüz günlük yazılmadı.", True])
        self.assertEqual(got["diary_error"], ["Günlük okunamadı.", False])

    def test_relations_and_feed_empty_states_use_the_quiet_style(self):
        panel = (TEMPLATES / "outside_panel.html").read_text()
        self.assertIn('id="rel-empty" class="pp-note pp-empty"', panel)
        css = CSS.read_text()
        self.assertIn("#player-log:empty::before", css)
        self.assertRegex(css, r"\.pp-note\.pp-empty,\s*#player-log:empty::before \{[^}]*font-style: italic")


class LayoutTest(unittest.TestCase):
    """What the screenshots showed: the visitor card cut Dünya's map buttons off at 280 px, and
    on a 390 px phone ⚙ ran off the bar and the weather icon sat on Oynat."""

    def rule(self, css, selector):
        return css.split(selector + " {", 1)[1].split("}", 1)[0]

    def test_card_height_is_the_same_for_both_modes(self):
        css = CSS.read_text()
        self.assertIn("max-height: min(460px, calc(100vh - var(--cmd-h) - 72px));", self.rule(css, "\n.side-card"))
        self.assertNotIn("max-height: 280px", css)
        self.assertNotIn('.side-card[data-mode="person"] {', css)

    def test_bar_items_do_not_shrink_and_a_phone_gets_two_rows_and_40px_targets(self):
        css = CSS.read_text()
        self.assertIn("flex: none;", self.rule(css, "\n.time-display"))
        self.assertIn("flex: none;", self.rule(css, "\n.control-btn"))
        # a phone: the command bar takes three rows (controls, modes, the mode's tray)
        touch = css.split("@media (max-width: 700px) {")[1].split("\n}\n")[0]
        self.assertIn('grid-template-areas: "left right" "modes modes" "mid mid";', touch)
        self.assertIn("min-height: 40px;", touch)
        self.assertIn("width: 40px;", touch)

    def test_percentages_read_in_turkish(self):
        js = MAIN.read_text()
        self.assertIn("zoomIndicator.textContent = '%' + Math.round(zoomLevel * 100);", js)
        self.assertIn('<span id="zoom-indicator">%100</span>', (TEMPLATES / "home.html").read_text())


if __name__ == "__main__":
    unittest.main()


# -- after the audit (2026-12-06, second pass): fog, the far zoom, a crowd, the Akış place ---
def js_const(src: str, name: str) -> str:
    """`const NAME = {...};` (braces counted) out of a page script."""
    start = src.index(f"const {name} = ")
    depth = 0
    for i in range(src.index("{", start), len(src)):
        depth += {"{": 1, "}": -1}.get(src[i], 0)
        if depth == 0:
            return src[start:i + 1] + ";"
    raise ValueError(name)


class FogTest(unittest.TestCase):
    """Fog was a light grey veil (alpha 0.32) hard to tell from snow; now a darker veil plus
    pale banks drifting across the view."""

    DRIVER = FAKE_DOM + EXTRA + r"""
const calls = [];
const g = new Proxy({}, { get: (t, k) => (...a) => { calls.push([k, ...a]); return g; } });
let tick = null;
const sb = { document: { getElementById: () => null, querySelector: () => null }, worldSky: null,
  mapBounds: { width: 100, height: 100 }, NIGHT_DEPTH: 3, LABEL_DEPTH: 4, Math, console,
  nightOverlay: { alpha: 0.8 },
  gameScene: { add: { graphics: () => g }, scale: { width: 800, height: 600 }, cameras: { main: { zoom: 0.25 } },
    time: { addEvent: o => { tick = o.callback; return { remove() {} }; } } } };
vm.runInNewContext(code + "\n;this.setSky = setSky; this.tint = WEATHER_TINT;", sb);
sb.setSky("sisli", null);
tick(); tick();
const last = k => calls.filter(c => c[0] === k).pop();
console.log(JSON.stringify({ tint: sb.tint, ellipses: calls.filter(c => c[0] === "fillEllipse").length,
  scale: last("setScale"), pos: last("setPosition"),
  depths: calls.filter(c => c[0] === "setDepth").map(c => c[1]),
  alphas: calls.filter(c => c[0] === "setAlpha").map(c => c[1]) }));
"""

    def test_fog_is_darker_than_snow_and_its_banks_drift(self):
        js = MAIN.read_text()
        code = "\n".join([js_const(js, "WEATHER_TINT"), js_const(js, "WEATHER_FALL"),
                          re.search(r"const FOG_BANKS = .*;", js).group(0),
                          js_function(js, "setSky"), js_function(js, "syncSky")])
        got = run_node(self.DRIVER, code)
        # run 3 (2026-12-07): the pale banks lay over the night; now under it (depth below
        # NIGHT_DEPTH 3) and the veil and banks fade with the night (night 0.8: alpha 0.2)
        self.assertTrue(all(d < 3 for d in got["depths"]), got["depths"])
        self.assertEqual([round(a, 6) for a in got["alphas"]], [0.2, 0.2])
        fog, snow = got["tint"]["sisli"], got["tint"]["karlı"]
        self.assertGreaterEqual(fog[1], 0.4)
        self.assertLess(fog[0] & 0xff, snow[0] & 0xff)  # a grey, not snow's pale blue
        self.assertGreaterEqual(got["ellipses"], 2 * 6)  # every bank drawn on every tick
        # zoomed out to 0.25 the banks still cover the whole view, not a patch in the middle
        self.assertEqual((got["scale"], got["pos"]), (["setScale", 4], ["setPosition", -1200, -900]))


class FarZoomTest(unittest.TestCase):
    """At 0.25 the map (140x100 tiles) is narrower than a wide window: Phaser pinned it left and
    left a black strip on the right. Bounds widened to the view keep the map in the middle."""

    DRIVER = FAKE_DOM + r"""
const sb = {};
vm.runInNewContext(code + "\n;this.f = cameraBounds;", sb);
console.log(JSON.stringify({ far: sb.f(4480, 3200, 1920, 1080, 0.25), near: sb.f(4480, 3200, 1920, 1080, 1),
  phone: sb.f(4480, 3200, 390, 844, 0.25) }));
"""

    def test_a_small_map_sits_in_the_middle_of_the_view(self):
        got = run_node(self.DRIVER, js_function(MAIN.read_text(), "cameraBounds"))
        self.assertEqual(got["far"], [-1600, -560, 7680, 4320])  # the map's middle is the view's
        self.assertEqual(got["near"], [0, 0, 4480, 3200])        # a big map keeps its own bounds
        self.assertEqual(got["phone"], [0, -88, 4480, 3376])

    def test_the_ground_round_the_map_is_the_page_ground(self):
        page = re.search(r"body\s*\{[^}]*background:\s*(#[0-9a-f]{6})", CSS.read_text()).group(1)
        self.assertIn(f'backgroundColor: "{page}"', MAIN.read_text())


class CrowdTest(unittest.TestCase):
    """In a crowd the name labels and balloons lay over each other ("Bu Halime")."""

    DRIVER = FAKE_DOM + r"""
const sb = {};
vm.runInNewContext(code + "\n;this.stack = stackLabels; this.small = smallBubbles;", sb);
const L = (key, x, y) => ({ key, x, y, w: 60, h: 20 });
const B = (key, x, y, rank) => ({ key, x, y, w: 160, h: 40, rank });
console.log(JSON.stringify({
  three: sb.stack([L("c", 100, 100), L("a", 100, 100), L("b", 110, 105)]),
  apart: sb.stack([L("a", 0, 0), L("b", 200, 0)]),
  bubbles: [...sb.small([B("old/s", 100, 50, -1), B("new/s", 120, 60, -2), B("x/a", 110, 40, 1e9 - 3),
    B("far/s", 900, 50, -4)])].sort(),
}));
"""

    def test_labels_stack_and_only_the_front_balloon_is_whole(self):
        got = run_node(self.DRIVER, "\n".join(
            js_function(MAIN.read_text(), f) for f in ("overlaps", "stackLabels", "smallBubbles")))
        self.assertEqual(sorted(got["three"].values()), [0, 21, 42])
        self.assertEqual(got["apart"], {"a": 0, "b": 0})
        # the newest speech line stays whole; the older line and the action over it shrink
        self.assertEqual(got["bubbles"], ["old/s", "x/a"])

    PLACE = FAKE_DOM + r"""
const box = () => ({ setPosition() { return this; }, setScale(v) { this.scale = v; return this; },
  setDepth(v) { this.depth = v; return this; } });
const sb = { speechBubbles: { A: { box: box(), small: false } }, actionBubbles: { B: { box: box(), small: true } },
  pronunciatios: { A: { x: 0, y: 0 }, B: { x: 0, y: 0 } }, placeMoodDot() {}, LABEL_DEPTH: 4, zoomLevel: 1,
  BUBBLE_SMALL: 0.55 };
vm.runInNewContext(code, sb);
sb.placeBubble("A"); sb.placeBubble("B");
const a = sb.speechBubbles.A.box, b = sb.actionBubbles.B.box;
console.log(JSON.stringify({ whole: [a.scale, a.depth], small: [b.scale, b.depth] }));
"""

    def test_a_shrunk_balloon_sits_under_the_whole_one(self):
        """Screen check: the small action balloons lay on top of the line being read."""
        got = run_node(self.PLACE, js_function(MAIN.read_text(), "placeBubble"))
        self.assertEqual(got["whole"], [1, 4.6])
        self.assertEqual(got["small"], [0.55, 4.5])

    def test_every_label_position_goes_through_the_stack(self):
        js = MAIN.read_text()
        self.assertNotIn("nameLabels[name].setPosition(", js)
        self.assertIn("declutter();", js.split("function update(")[1].split("tickBubbles(")[0])


class FeedPlaceTest(unittest.TestCase):
    """Akış said "engel koydu (45, 7)"; the server now sends the place with its cases."""

    DRIVER = FAKE_DOM + r"""
const sb = { ITEM_TR: {} };
vm.runInNewContext(code + "\n;this.F = FEED_LINES;", sb);
const F = sb.F;
console.log(JSON.stringify([
  F.block({ x: 45, y: 7, on: true, place_to: "Arasta'ya", place_in: "Arasta'da" }),
  F.block({ x: 45, y: 7, on: false, place_to: "Arasta'ya", place_in: "Arasta'da" }),
  F.block({ x: 45, y: 7, on: true }),
  F.prop({ x: 3, y: 4, name: "bank", on: true, place_to: "Has Fırın'a", place_in: "Has Fırın'da" }),
  F.prop({ x: 3, y: 4, name: "bank", on: false, place_in: "Has Fırın'da" }),
  F.prop({ x: 3, y: 4, name: "bank", on: false }),
]));
"""

    def test_the_line_names_the_place_and_a_street_keeps_the_tile(self):
        js = (TEMPLATES / "outside_script.html").read_text()
        code = js_function(js, "tileText") + "\n" + js_function(js, "joinNames") + "\n" + \
            js_const(js, "FEED_LINES")
        got = run_node(self.DRIVER, code)
        self.assertEqual([g[1] for g in got], [
            "Arasta'ya engel koydu", "Arasta'daki engeli kaldırdı", "engel koydu (45, 7)",
            "Has Fırın'a bank kondu", "Has Fırın'daki bank kaldırıldı", "bank kaldırıldı (3, 4)"])


class DragRefusalLineTest(unittest.TestCase):
    """A refused drop showed its message twice: as the drag's note and, left over, on the open
    card's Konuş line (seen on the screen check, 2026-12-06)."""

    DRIVER = FAKE_DOM + r"""
const err = new El("outside-error");
const sb = { window: {}, $: id => err, lastReply: { message: "Sakin yerleştirildi." }, console,
  send: async c => { if (c.bad) { err.textContent = "Bu kare yürünemez (duvar ya da engel)."; return false; } return true; } };
vm.runInNewContext(code, sb);
(async () => {
  const bad = await sb.window.moveSend({ bad: true }), left = err.textContent;
  const good = await sb.window.moveSend({});
  console.log(JSON.stringify({ bad, left, good }));
})();
"""

    def test_the_refusal_goes_to_the_drag_and_not_to_the_card(self):
        js = (TEMPLATES / "outside_script.html").read_text()
        block = re.search(r"\twindow\.moveSend = async function[\s\S]*?\n\t\};", js).group(0)
        got = run_node(self.DRIVER, block)
        self.assertEqual(got["bad"], {"ok": False, "message": "Bu kare yürünemez (duvar ya da engel)."})
        self.assertEqual(got["left"], "")
        self.assertEqual(got["good"], {"ok": True, "message": "Sakin yerleştirildi."})
