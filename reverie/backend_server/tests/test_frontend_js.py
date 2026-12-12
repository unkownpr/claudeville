"""Backend invariants the frontend (home/main_script.html) relies on.

animateMovements indexes movements["persona"][name] for every persona, so a
step must contain an entry for each persona even when a move raises.
"""

import re
import tempfile
from pathlib import Path
import unittest
from unittest import mock

import reverie
from tests.test_reverie_api import StepPersona, make_step_server


class EncounterFailureKeepsEveryPersonaTest(unittest.TestCase):
    def run_step(self, personas):
        server = make_step_server(personas)
        server._detect_new_encounters = lambda: [("A", "B")]
        env = {n: {"x": t[0], "y": t[1]} for n, t in server.personas_tile.items()}
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with (
            mock.patch.object(reverie, "fs_temp_storage", tmp.name),
            mock.patch.object(reverie.emotions, "mood", return_value="calm"),
            mock.patch.object(reverie.cli, "print_error"),
            mock.patch.object(reverie.cli, "print_info"),
            mock.patch("traceback.print_exc"),
            mock.patch("traceback.print_exception"),
        ):
            return server, server._process_step_unlocked({"environment": env})

    def test_second_of_encounter_fails(self):
        # step 3 is odd: B has initiative, A moves second and fails
        server, movements = self.run_step(
            [StepPersona("A", fails=True), StepPersona("B")]
        )
        self.assertEqual(sorted(movements["persona"]), ["A", "B"])
        self.assertEqual(tuple(movements["persona"]["A"]["movement"]), (10, 10))
        self.assertFalse(movements["persona"]["A"]["had_action"])

    def test_first_of_encounter_fails(self):
        server, movements = self.run_step(
            [StepPersona("A"), StepPersona("B", fails=True)]
        )
        self.assertEqual(sorted(movements["persona"]), ["A", "B"])
        self.assertEqual(tuple(movements["persona"]["B"]["movement"]), (11, 10))


class HomeTemplatesTest(unittest.TestCase):
    TEMPLATES = Path(__file__).resolve().parents[3] / "environment/frontend_server/templates/home"

    def test_outside_templates_never_use_inner_html(self):
        for name in ("outside_panel.html", "outside_script.html"):
            self.assertNotIn("innerHTML", (self.TEMPLATES / name).read_text(), name)

    def test_show_form_sets_every_text_with_text_content(self):
        js = (self.TEMPLATES / "outside_script.html").read_text()
        body = js.split("async function showSend()")[1].split('$("outside-form").addEventListener("submit"')[0]
        self.assertIn("msg.textContent =", body)
        self.assertIn('$("outside-error").textContent =', body)
        self.assertNotIn("innerHTML", body)
        # the Enter key in the show text must not post an announcement
        self.assertIn('if (type === "event" && showMode === "some") { showSend(); return; }', js)

    def test_diary_entries_are_shown_with_text_content(self):
        js = (self.TEMPLATES / "outside_script.html").read_text()
        body = js.split("async function loadDiary()")[1].split("// ---- end diary")[0]
        self.assertIn("t.textContent = e.text", body)
        self.assertIn("h.textContent =", body)
        self.assertNotIn("innerHTML", body)

    def js_body(self, src, name):
        start = src.index(f"function {name}(")
        i = src.index("{", start)
        depth = 0
        for j in range(i, len(src)):
            depth += {"{": 1, "}": -1}.get(src[j], 0)
            if depth == 0:
                return src[i + 1:j]
        raise ValueError(name)

    def test_short_address_keeps_sector_and_arena_only(self):
        # No JS engine in the image: the source is pinned and a Python port of the same
        # rule (split on ":", drop world and object) checks real addresses.
        js = (self.TEMPLATES / "main_script.html").read_text()
        body = self.js_body(js, "shortAddress")
        self.assertIn('split(":")', body)
        self.assertIn('parts[1] + " · " + parts[2]', body)
        self.assertIn("if (parts.length === 2) return parts[1];", body)
        # UI4: an arena that only repeats the sector name is dropped ("Fırın · Fırın" -> "Fırın")
        self.assertIn("if (sameName(parts[1], parts[2])) return parts[1];", body)

        def same(a, b):
            a, b = a.lower().replace("İ", "i"), b.lower().replace("İ", "i")
            return a == b or (min(len(a), len(b)) >= 4 and (a in b or b in a))

        def short(addr):
            parts = [p.strip() for p in str(addr or "").split(":") if p.strip()]
            if len(parts) >= 3:
                if same(parts[1], parts[2]):
                    return parts[1]
                return parts[1] + " · " + parts[2]
            if len(parts) == 2:
                return parts[1]
            return parts[0] if parts else ""

        for addr, want in (
            ("Çınarlı:Yılmazların evi:ana oda:kapı", "Yılmazların evi · ana oda"),
            ("Çınarlı:Çınaraltı Kıraathane:kıraathane salonu:çay ocağı", "Çınaraltı Kıraathane · kıraathane salonu"),
            ("Çınarlı:Şenlerin dairesi:ana oda:yatak", "Şenlerin dairesi · ana oda"),
            ("Çınarlı:Ev:oda", "Ev · oda"),
            ("Çınarlı:Ev:çevre", "Ev · çevre"),
            ("Çınarlı:Fırın:Fırın:tezgâh", "Fırın"),
            ("Çınarlı:Çınaraltı Kıraathane:Çınaraltı Kıraathane salonu:masa", "Çınaraltı Kıraathane"),
            ("Çınarlı:Fırın", "Fırın"),
            ("", ""),
        ):
            self.assertEqual(short(addr), want, addr)

    def test_card_shows_short_place_with_full_address_in_title(self):
        js = (self.TEMPLATES / "main_script.html").read_text()
        self.assertIn('placeEl.textContent = v.address ? "📍 " + shortAddress(v.address) : "";', js)
        self.assertIn("placeEl.title = v.address;", js)
        home = (self.TEMPLATES / "home.html").read_text()
        panel = (self.TEMPLATES / "outside_panel.html").read_text()
        for gone in ("Ne yapıyor:", "Ruh hali:", "Para:", "Nerede:"):
            self.assertNotIn(gone, home + panel)
        # the chip keeps the short action line and the mood emoji; money and place live in the one card
        for ident in ("current_action__", "mood__"):
            self.assertIn(f'id="{ident}{{{{ p_name_os }}}}"', home)
        for ident in ("money__", "target_address__"):
            self.assertNotIn(ident, home)
        for ident in ("sel-name", "sel-action", "sel-mood", "sel-money", "sel-place"):
            self.assertIn(f'id="{ident}"', panel)

    def test_layout_is_bar_strip_and_one_card(self):
        home = (self.TEMPLATES / "home.html").read_text()
        panel = (self.TEMPLATES / "outside_panel.html").read_text()
        for ident in ("control-bar", "bottom-strip", "mode-switch", "settings_button", "settings-pop",
                      "start-hero", "status-strip", "game-time-content", "speed_slider", "play_button",
                      "pause_button", "skip_button"):
            self.assertIn(f'id="{ident}"', home)
        self.assertIn('id="side-card"', panel)
        self.assertEqual((home + panel).count('id="side-card"'), 1)
        # the two panels and the conversation popup are gone
        for gone in ('id="persona-panel"', 'id="player-panel"', "toggle-panel", "pp-toggle", "chat-popup",
                     'id="diary-name"', "pp-start-row"):
            self.assertNotIn(gone, home + panel)
        main = (self.TEMPLATES / "main_script.html").read_text()
        for gone in ("persona-panel", "toggle-panel", "chat-popup", "updateChatPopup", "reorderPersonaPanel"):
            self.assertNotIn(gone, main)
        css = (self.TEMPLATES.parents[1] / "static_dirs/css/style.css").read_text()
        for gone in (".side-panel", ".chat-popup", ".persona-card", "#player-panel"):
            self.assertNotIn(gone, css)
        self.assertNotIn("<style>", home)  # one stylesheet

    def test_bar_is_one_thin_line_with_settings_popover(self):
        home = (self.TEMPLATES / "home.html").read_text()
        bar = home.split('id="control-bar"')[1].split('id="status-strip"')[0]
        self.assertIn("Çınarlı", bar)
        self.assertNotIn("Claudeville", bar)
        for ident in ("game-time-content", "play_button", "pause_button", "skip_button", "speed_label",
                      "sim-status", "settings_button"):
            self.assertIn(f'id="{ident}"', bar)
        self.assertNotIn("zoom-indicator", bar)  # zoom moved into the popover
        pop = home.split('id="settings-pop"')[1].split('id="bottom-strip"')[0]
        for ident in ("start-form", "start-base", "start-fresh", "start-budget", "start-button", "budget-panel",
                      "budget-spent", "budget-input", "budget-button", "start-message", "zoom-indicator",
                      "video_button"):
            self.assertIn(f'id="{ident}"', pop)
        self.assertRegex(home, r'id="settings_button"[^>]*aria-expanded="false"')
        main = (self.TEMPLATES / "main_script.html").read_text()
        self.assertIn("TR_MONTHS_SHORT", main)  # "07 Ara 06:29", one line

    def test_start_hero_is_shown_only_before_the_start(self):
        home = (self.TEMPLATES / "home.html").read_text()
        self.assertRegex(home, r'id="start-hero"[\s\S]*id="hero-base"[\s\S]*id="hero-start"')
        main = (self.TEMPLATES / "main_script.html").read_text()
        body = self.js_body(main, "setStarted")
        self.assertIn('getElementById("start-hero").hidden = on;', body)
        # the hero button goes through the one start form (same fetch, same CSRF)
        self.assertIn('getElementById("start-form").requestSubmit()', main)
        self.assertEqual(main.count('"{% url \'api_start\' %}"'), 1)

    def test_strip_has_a_chip_per_resident_and_the_visitor_is_a_mode(self):
        home = (self.TEMPLATES / "home.html").read_text()
        chip = home.split('id="chip__{{ p_name_os }}"')[1].split("{% endfor %}")[0]
        self.assertIn('data-persona-name="{{ p_name }}"', chip)
        self.assertIn('role="button" tabindex="0" aria-pressed="false"', chip)
        self.assertIn("{{ p_name.split.0 }}", chip)  # first name only
        self.assertIn("chip-new", chip)  # new conversation / reply dot
        # the visitor chip became the bar's Ziyaretçi mode; its wallet sits in that tray
        self.assertNotIn('id="visitor-chip"', home)
        self.assertRegex(home, r'class="mode-btn" data-ui-mode="visit" aria-pressed="false"')
        self.assertRegex(home, r'id="visit-tray"[\s\S]*id="outside-wallet"')

    def test_chip_click_selects_the_resident_and_opens_the_card(self):
        js = (self.TEMPLATES / "main_script.html").read_text()
        body = self.js_body(js, "selectPersona")
        self.assertIn("mainCamera.startFollow(personas[name]", body)
        self.assertIn("openCard(", body)
        self.assertIn("paintNameLabel(nameLabels[n], n === name)", body)
        self.assertIn("syncCard(", body)
        self.assertNotIn("innerHTML", body)
        card = self.js_body(js, "renderCard")
        self.assertIn("textContent", card)
        self.assertNotIn("innerHTML", card)
        # Space and Enter select; the global Space (pause) hotkey leaves strip, card and popover alone
        self.assertRegex(js, r"e\.key === 'Enter' \|\| e\.key === ' '")
        self.assertIn("closest('#control-bar, #side-card, #settings-pop, #start-hero, #feed-box')", js)

    def test_a_still_click_on_a_sprite_or_label_selects_it(self):
        js = (self.TEMPLATES / "main_script.html").read_text()
        up = js.split("this.input.on('pointerup'")[1].split("// Mouse wheel zoom")[0]
        self.assertIn("pointer.getDistance()", up)  # a drag pans, a still pointerup selects
        self.assertIn("personaAtPoint(pointer.worldX, pointer.worldY)", up)
        self.assertIn("selectPersona(", up)
        hit = self.js_body(js, "personaAtPoint")
        self.assertIn("pillSize", hit)  # the name label counts as well as the sprite

    def test_card_closes_with_x_and_esc_before_the_menu(self):
        js = (self.TEMPLATES / "main_script.html").read_text()
        esc = js.split("// ESC key handler")[1].split("// Menu button handlers")[0]
        self.assertLess(esc.index("closeCard()"), esc.index("toggleMenu()"))
        self.assertIn("closeSettings()", esc)
        self.assertIn("getElementById('card-close').addEventListener('click', closeCard)", js)

    def test_followed_resident_stays_clear_of_the_card(self):
        js = (self.TEMPLATES / "main_script.html").read_text()
        body = self.js_body(js, "updateFollowOffset")
        self.assertIn("side-card", body)
        self.assertIn("control-bar", body)
        self.assertIn("card.right + 8", body)  # the panel is on the left now: the resident sits right of it

    def test_sleeping_resident_label_gets_zzz_and_labels_stay_a_dark_pill(self):
        js = (self.TEMPLATES / "main_script.html").read_text()
        self.assertIn("💤", self.js_body(js, "setNameLabelSleep"))
        self.assertIn("setNameLabelSleep(nameLabels[curr_persona_name], isSleepy(personaData))", self.js_body(js, "startSegment"))
        self.assertIn("function isSleepy(", js)

    def test_new_conversation_or_reply_puts_a_dot_on_the_chip(self):
        js = (self.TEMPLATES / "main_script.html").read_text()
        mark = self.js_body(js, "markChipNew")
        self.assertIn("chip-has-new", mark)
        self.assertIn("markChipNew(name, false)", self.js_body(js, "selectPersona"))
        out = (self.TEMPLATES / "outside_script.html").read_text()
        self.assertIn('typeof markChipNew === "function"', out)

    def test_every_css_transition_stays_within_250_ms(self):
        css = (self.TEMPLATES.parents[1] / "static_dirs/css/style.css").read_text()
        import re

        css = css.split("prefers-reduced-motion")[0]  # the motion-off block is allowed 1 ms
        for fast, slide in re.findall(r"--ui-fast:\s*([\d.]+)s;[\s\S]*?--ui-slide:\s*([\d.]+)s;", css):
            self.assertTrue(0.15 <= float(fast) <= 0.25 and 0.15 <= float(slide) <= 0.25)
        for decl in re.findall(r"transition:[^;]+;", css):
            for sec in re.findall(r"(?<![\w.-])(\d*\.?\d+)s\b", decl):
                self.assertLessEqual(float(sec), 0.25, decl)

    def test_status_dot_states(self):
        js = (self.TEMPLATES / "main_script.html").read_text()
        view = self.js_body(js, "simStatusView")
        for label, state in (
            ("Duraklatıldı", "paused"), ("Model bekleniyor", "waiting"),
            ("Simüle ediliyor", "simulating"), ("Hazır", "ready"),
        ):
            self.assertIn(f'["{label}", "{state}"]', view)
        home = (self.TEMPLATES / "home.html").read_text()
        self.assertNotIn('class="ui-overlay sim-status"', home)  # the corner box is gone
        self.assertRegex(home, r'<div id="control-bar"[\s\S]*id="sim-status"[\s\S]*id="sim-status-text"')
        css = (self.TEMPLATES.parents[1] / "static_dirs/css/style.css").read_text()
        self.assertIn('.sim-status[data-state="waiting"] .sim-dot', css)
        self.assertIn("white-space: nowrap;", css.split(".time-display {")[1].split("}")[0])

    def test_video_mode_hook(self):
        js = (self.TEMPLATES / "main_script.html").read_text()
        self.assertIn("e.code !== 'KeyV'", js)
        self.assertIn("document.body.classList.toggle('video-mode', on)", js)
        self.assertIn("const CAPTION_MS = 6000;", js)
        # not remembered: the only localStorage uses are the model settings block (the user's model choice)
        # (the profiles block beside it holds the named models, never a key) and the balloons block (the "Balonlar" checkbox)
        block = js.split("// ---- model settings")[1].split("// ---- end model settings")[0]
        profiles = js.split("// ---- model profiles")[1].split("// ---- end model profiles")[0]
        balloons = js.split("// ---- balloons")[1].split("// ---- end balloons")[0]
        voice = js.split("// ---- voice:")[1].split("// ---- end voice")[0]  # the sound switch and level (off by default)
        self.assertNotIn("localStorage", js.replace(block, "").replace(profiles, "").replace(balloons, "").replace(voice, ""))
        caption = self.js_body(js, "showCaption")
        self.assertIn("el.textContent =", caption)
        self.assertNotIn("innerHTML", caption)
        home = (self.TEMPLATES / "home.html").read_text()
        for ident in ('id="video_button"', 'id="video-badge"', 'id="video-caption"', 'id="video-clock"',
                      "Çınarlı · yapay zekâ kasabası"):
            self.assertIn(ident, home)
        css = (self.TEMPLATES.parents[1] / "static_dirs/css/style.css").read_text()
        # video mode hides the bar, the strip, the card, the popover and the status line: map + title + clock + caption
        for sel in ("body.video-mode .cmd-bar", "body.video-mode .feed-box", "body.video-mode .side-card",
                    "body.video-mode .settings-pop", "body.video-mode .status-strip", "body.video-mode .start-hero"):
            self.assertIn(sel, css)
        self.assertIn("prefers-reduced-motion: reduce", css)
        # no selection: the newest changed action of anyone becomes the caption
        self.assertIn("if (!selectedPersona || curr_persona_name === selectedPersona) showCaption(curr_persona_name, actionText);", js)
        self.assertIn("'#settings-pop, #side-card, #control-bar, #feed-box'", js)  # focus must not stay in a hidden surface

    def test_surfaces_share_one_grid(self):
        css = (self.TEMPLATES.parents[1] / "static_dirs/css/style.css").read_text()
        self.assertIn("--ui-gap: 16px;", css)
        self.assertIn("top: var(--ui-gap);", css.split(".feed-box {")[1].split("}")[0])
        bar = css.split(".cmd-bar {")[1].split("}")[0]
        for line in ("left: var(--ui-gap);", "right: var(--ui-gap);", "bottom: var(--ui-gap);"):
            self.assertIn(line, bar)
        card = css.split(".side-card {")[1].split("}")[0]
        self.assertIn("left: var(--ui-gap);", card)
        self.assertIn("bottom: calc(var(--ui-gap) + var(--cmd-h) + 8px);", card)  # sits right above the bar
        self.assertIn("width: 360px;", card)
        js = (self.TEMPLATES / "main_script.html").read_text()
        self.assertIn("setProperty('--cmd-h', bar.offsetHeight + 'px')", js)  # the bar's real height

    def test_name_label_is_a_pill_1_6x_larger(self):
        js = (self.TEMPLATES / "main_script.html").read_text()
        self.assertIn('const NAME_FONT = "bold 16px sans-serif";', js)  # was 10px
        body = self.js_body(js, "makeNameLabel")
        self.assertIn("resolution: 4", body)
        self.assertIn("scene.add.container(0, 0, [pill, text])", body)
        self.assertIn("fillRoundedRect", self.js_body(js, "paintNameLabel"))

    def test_home_script_sets_user_text_with_text_content(self):
        js = (self.TEMPLATES / "main_script.html").read_text()
        self.assertIn("actionEl.textContent = actionText;", js)
        self.assertNotIn(".innerHTML = formatTimeTr", js)
        self.assertNotIn(".innerHTML", self.js_body(js, "startSegment"))

    def test_status_ignores_missing_model_stats(self):
        # replay /feed stats may lack `down`/`waiting`: only down === true is red,
        # only a numeric waiting > 0 is yellow
        out = (self.TEMPLATES / "outside_script.html").read_text()
        self.assertIn('stats.down === true ? "down"', out)
        self.assertIn('typeof stats.waiting === "number" && stats.waiting > 0', out)

    def test_chip_has_no_placeholders_before_data(self):
        css = (self.TEMPLATES.parents[1] / "static_dirs/css/style.css").read_text()
        home = (self.TEMPLATES / "home.html").read_text()
        chips = home.split('id="chip-list"')[1].split("{% endfor %}")[0]
        self.assertNotIn('">-</span>', chips)  # (the visitor chip's wallet shows "-" until the feed answers)
        self.assertIn(".persona-chip:not(.has-data) .chip-action", css)
        js = (self.TEMPLATES / "main_script.html").read_text()
        self.assertIn('chipEl.classList.add("has-data")', js)

    def test_selected_residents_new_action_becomes_a_caption(self):
        js = (self.TEMPLATES / "main_script.html").read_text()
        self.assertIn("showCaption(curr_persona_name, actionText);", js)

    def test_empty_talk_log_points_the_way_and_shows_the_last_four_lines(self):
        css = (self.TEMPLATES.parents[1] / "static_dirs/css/style.css").read_text()
        self.assertIn("Henüz konuşma yok. Aşağıya yazıp gönder.", css)
        out = (self.TEMPLATES / "outside_script.html").read_text()
        self.assertIn("const TALK_SHOWN = 4;", out)
        self.assertIn("slice(-TALK_SHOWN)", out)

    def test_seat_falls_back_to_own_tile_object(self):
        js = (self.TEMPLATES / "main_script.html").read_text()
        body = js.split("function seatFor(data)")[1].split("function seatFacing")[0]
        self.assertIn("const own = objectAt(x, y)", body)


class ModelSettingsScriptRunTest(unittest.TestCase):
    """The model settings block of the start panel (main_script.html), run by node against a
    small fake DOM: fields follow the provider, the /start body carries the llm object,
    the choice survives in localStorage. Skipped where there is no node (the Docker image)."""

    TEMPLATES = Path(__file__).resolve().parents[3] / "environment/frontend_server/templates/home"
    DRIVER = '\nconst vm = require("vm");\nconst fs = require("fs");\nconst code = fs.readFileSync(process.argv[2], "utf8");\nclass El {\n  constructor(id, value, options) {\n    this.id = id; this.value = value || ""; this.hidden = false; this.handlers = {};\n    this.options = (options || []).map(v => ({ value: v, textContent: v }));\n    this._cls = new Set(); this.textContent = "";\n    this.classList = { toggle: (c, on) => { if (on) this._cls.add(c); else this._cls.delete(c); },\n      add: c => this._cls.add(c), remove: c => this._cls.delete(c), contains: c => this._cls.has(c) };\n  }\n  addEventListener(t, f) { (this.handlers[t] = this.handlers[t] || []).push(f); }\n  fire(t) { for (const f of this.handlers[t] || []) f.call(this, { type: t, target: this }); }\n  appendChild(c) { this.options.push(c); return c; }\n}\nfunction env(saved, status) {\n  const els = {};\n  const add = (id, v, o) => (els[id] = new El(id, v, o));\n  add("llm-provider", "claude", ["claude", "openai"]); add("llm-model", "haiku", ["haiku", "sonnet", "opus"]);\n  for (const id of ["llm-claude-fields", "llm-local-fields", "llm-settings", "settings-pop", "llm-base-url",\n    "llm-local-model", "llm-ctx", "llm-concurrency"]) add(id);\n  els["llm-local-fields"].hidden = true;\n  const store = new Map(); if (saved) store.set("claudeville.llm", JSON.stringify(saved));\n  const calls = { fetch: 0, set: [] };\n  const sandbox = {\n    document: { getElementById: id => els[id], createElement: () => new El("new") },\n    localStorage: { getItem: k => (store.has(k) ? store.get(k) : null),\n      setItem: (k, v) => { store.set(k, v); calls.set.push(v); } },\n    fetch: async () => { calls.fetch++; if (!status) throw new Error("502"); return { json: async () => status }; },\n    console,\n  };\n  vm.runInNewContext(code, sandbox);\n  return { els, sandbox, calls, store };\n}\nconst tick = () => new Promise(r => setImmediate(r));\nconst view = e => ({ provider: e.els["llm-provider"].value, model: e.els["llm-model"].value,\n  claudeHidden: e.els["llm-claude-fields"].hidden, localHidden: e.els["llm-local-fields"].hidden,\n  pickLocal: e.els["settings-pop"].classList.contains("pick-local"),\n  url: e.els["llm-base-url"].value, name: e.els["llm-local-model"].value, ctx: e.els["llm-ctx"].value,\n  conc: e.els["llm-concurrency"].value, options: e.els["llm-model"].options.map(o => o.value) });\n(async () => {\n  const out = {};\n  const st = { llm: { provider: "openai", claude_model: "sonnet", base_url: "http://h:1/v1", local_model: "m/x",\n    ctx: 8192, concurrency: null } };\n  // A: nothing saved: /status fills the form, a local provider shows the local fields\n  let e = env(null, st); await tick();\n  out.a = view(e); out.a_body = e.sandbox.llmBody(); out.a_fetch = e.calls.fetch;\n  // B: a Claude model outside the list becomes an option\n  e = env(null, { llm: { provider: "claude", claude_model: "weird-model" } }); await tick();\n  out.b = view(e); out.b_body = e.sandbox.llmBody();\n  // C: a full saved choice wins and /status is not asked\n  e = env({ provider: "openai", claude_model: "haiku", base_url: "http://s/v1", local_model: "sm", ctx: "4096",\n    concurrency: "3" }, st); await tick();\n  out.c = view(e); out.c_body = e.sandbox.llmBody(); out.c_fetch = e.calls.fetch;\n  // D: a saved choice with a gap: /status fills the gap only\n  e = env({ provider: "claude", claude_model: "haiku", base_url: "", local_model: "sm", ctx: "4096", concurrency: "" }, st);\n  await tick(); out.d = view(e); out.d_fetch = e.calls.fetch;\n  // E: the provider select swaps the fields and saves the choice\n  e = env(null, { llm: { provider: "claude", claude_model: "opus" } }); await tick();\n  out.e_before = view(e);\n  e.els["llm-provider"].value = "openai"; e.els["llm-provider"].fire("change");\n  out.e_after = view(e); out.e_saved = JSON.parse(e.calls.set[e.calls.set.length - 1]);\n  e.els["llm-provider"].value = "claude"; e.els["llm-provider"].fire("change");\n  out.e_back = view(e);\n  // F: local body: empty concurrency is null, empty ctx is left out, texts are trimmed\n  e = env(null, { llm: { provider: "openai" } }); await tick();\n  e.els["llm-base-url"].value = " http://q:2/v1 "; e.els["llm-local-model"].value = "n";\n  out.f_body = e.sandbox.llmBody();\n  // G: /status unreachable and a Claude saved by an earlier page: no provider is sent\n  e = env({ provider: "claude", claude_model: "haiku" }, null); await tick();\n  out.g_body = e.sandbox.llmBody();\n  // H: the same saved Claude, the server on the local model, then Claude picked here on purpose\n  e = env({ provider: "claude", claude_model: "haiku" }, st); await tick();\n  out.h_before = e.sandbox.llmBody();\n  e.els["llm-provider"].value = "claude"; e.els["llm-provider"].fire("change");\n  out.h_after = e.sandbox.llmBody();\n  // I: a remembered model the server does not serve; the server concurrency as a hint only\n  e = env({ provider: "openai", local_model: "old/a", concurrency: "" }, { llm: { provider: "openai", local_model: "b/x", concurrency: null, concurrency_used: 8 } }); await tick();\n  out.i_ph = e.els["llm-concurrency"].placeholder; out.i_body = e.sandbox.llmBody();\n  out.i_notice = e.sandbox.llmTakeServerModel({ notice: "not", local_model: "b/x" });\n  out.i_after = e.sandbox.llmBody(); out.i_saved = JSON.parse(e.store.get("claudeville.llm"));\n  out.i_none = e.sandbox.llmTakeServerModel({ status: "ok" });\n  console.log(JSON.stringify(out));\n})();\n'

    @classmethod
    def block(cls):
        js = (cls.TEMPLATES / "main_script.html").read_text()
        body = js.split("// ---- model settings")[1].split("// ---- end model settings")[0]
        body = body.split("\n", 1)[1]  # the rest of the marker line is a comment
        return body.replace("{% url 'api_status' %}", "/api/status/")

    def run_node(self):
        import json
        import shutil
        import subprocess

        node = shutil.which("node")
        if not node:
            self.skipTest("node yok")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "block.js").write_text(self.block(), encoding="utf-8")
            (Path(tmp) / "driver.js").write_text(self.DRIVER, encoding="utf-8")
            done = subprocess.run([node, "driver.js", "block.js"], cwd=tmp, capture_output=True,
                                  text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout.strip().splitlines()[-1])

    def test_fields_follow_the_provider_and_the_body_carries_the_llm_object(self):
        got = self.run_node()
        # A: /status fills an empty form; local picked: local fields shown, dollars hidden
        self.assertEqual(got["a"]["provider"], "openai")
        self.assertEqual((got["a"]["claudeHidden"], got["a"]["localHidden"], got["a"]["pickLocal"]), (True, False, True))
        self.assertEqual((got["a"]["url"], got["a"]["name"], got["a"]["ctx"], got["a"]["conc"]),
                         ("http://h:1/v1", "m/x", "8192", ""))
        self.assertEqual(got["a_body"], {"provider": "openai", "base_url": "http://h:1/v1", "local_model": "m/x",
                                         "ctx": 8192, "concurrency": None})
        self.assertEqual(got["a_fetch"], 1)
        # B: an unlisted Claude model is added to the select; Claude fields shown
        self.assertEqual(got["b"]["options"], ["haiku", "sonnet", "opus", "weird-model"])
        self.assertEqual((got["b"]["claudeHidden"], got["b"]["localHidden"], got["b"]["pickLocal"]), (False, True, False))
        self.assertEqual(got["b_body"], {"provider": "claude", "model": "weird-model"})
        # F: texts trimmed, empty ctx left out, empty concurrency is null
        self.assertEqual(got["f_body"], {"provider": "openai", "base_url": "http://q:2/v1", "local_model": "n",
                                         "concurrency": None})

    def test_saved_choice_comes_back_and_wins_over_status(self):
        got = self.run_node()
        # C: a full saved choice: values from storage, numbers as numbers; /status is asked for the provider
        self.assertEqual(got["c_fetch"], 1)
        self.assertEqual(got["c"]["provider"], "openai")
        self.assertEqual(got["c_body"], {"provider": "openai", "base_url": "http://s/v1", "local_model": "sm",
                                         "ctx": 4096, "concurrency": 3})
        # D: a saved choice with an empty address: the model stays, only the gap is filled
        self.assertEqual(got["d_fetch"], 1)
        self.assertEqual(got["d"]["model"], "haiku")
        self.assertEqual((got["d"]["url"], got["d"]["name"], got["d"]["ctx"]), ("http://h:1/v1", "sm", "4096"))

    def test_a_saved_claude_does_not_override_the_servers_provider(self):
        # 2026-12-08: the server was opened on the local model, the page's stored "claude" went to
        # /start and the residents called Claude ("Invalid API key", paused as llm_down)
        got = self.run_node()
        self.assertEqual(got["d"]["provider"], "openai")              # the server's provider is shown
        self.assertEqual(got["h_before"]["provider"], "openai")       # and sent
        self.assertNotIn("provider", got["g_body"])                   # unknown: the server keeps its own
        self.assertEqual(got["h_after"], {"provider": "claude", "model": "haiku"})  # picked on purpose: sent

    def test_a_missing_model_is_replaced_by_the_servers_and_empty_concurrency_stays_the_servers(self):
        # 2026-12-09: a remembered local model the server did not serve stopped /start, and an
        # empty concurrency looked like it overrode the server's CLAUDEVILLE_LLM_CONCURRENCY=8
        got = self.run_node()
        self.assertEqual(got["i_ph"], "sunucu: 8")
        self.assertEqual(got["i_body"]["concurrency"], None)  # None: the server's own value
        self.assertEqual(got["i_body"]["local_model"], "old/a")
        self.assertEqual(got["i_notice"], "not")
        self.assertEqual(got["i_after"]["local_model"], "b/x")
        self.assertEqual(got["i_saved"]["local_model"], "b/x")
        self.assertEqual(got["i_none"], "")

    def test_changing_the_provider_swaps_the_fields_and_saves(self):
        got = self.run_node()
        self.assertEqual((got["e_before"]["claudeHidden"], got["e_before"]["localHidden"]), (False, True))
        self.assertEqual((got["e_after"]["claudeHidden"], got["e_after"]["localHidden"], got["e_after"]["pickLocal"]),
                         (True, False, True))
        self.assertEqual(got["e_saved"]["provider"], "openai")
        self.assertEqual((got["e_back"]["claudeHidden"], got["e_back"]["localHidden"], got["e_back"]["pickLocal"]),
                         (False, True, False))


class StartBaseScriptRunTest(unittest.TestCase):
    """The start panel's set picker (main_script `// ---- start base`), run by node: "Yeni kasaba"
    switches to the server's default set unless a set was picked by hand. 2026-12-08: with a
    6-resident run open the list kept 6 and a new town opened 6, never the 8 new souls."""

    DRIVER = r"""
const vm = require("vm"), fs = require("fs");
const code = fs.readFileSync("block.js", "utf8");
class El {
  constructor(id, value, options) { this.id = id; this.value = value || ""; this.checked = false; this.handlers = {};
    this.options = (options || []).map(v => ({ value: v, cloneNode() { return { value: v }; } })); }
  addEventListener(t, f) { (this.handlers[t] = this.handlers[t] || []).push(f); }
  async fire(t) { for (const f of this.handlers[t] || []) await f.call(this, { type: t }); }
  appendChild(c) { this.options.push(c); return c; }
}
function env(running) {
  const els = { "start-base": new El("start-base", running, ["8", "6", "16", "3", "10"]), "hero-base": new El("hero-base"),
    "start-fresh": new El("start-fresh"), "hero-start": new El("hero-start"), "start-form": new El("start-form") };
  const sb = { document: { getElementById: id => els[id] }, console,
    fetch: async () => ({ json: async () => ({ base: running, default_base: "8" }) }) };
  vm.runInNewContext(code, sb);
  const pick = () => [els["start-base"].value, els["hero-base"].value];
  const tick = async (on) => { els["start-fresh"].checked = on; await els["start-fresh"].fire("change"); };
  return { els, pick, tick };
}
(async () => {
  const out = {};
  let e = env("6");
  out.start = e.pick();
  await e.tick(true); out.fresh = e.pick();
  await e.tick(false); out.unfresh = e.pick();
  e = env("6");                                     // a set picked by hand stays
  e.els["start-base"].value = "16"; await e.els["start-base"].fire("change");
  await e.tick(true); out.hand = e.pick();
  e = env("6");                                     // picked on the hero, then fresh
  e.els["hero-base"].value = "3"; await e.els["hero-base"].fire("change");
  await e.tick(true); out.hero_hand = e.pick();
  console.log(JSON.stringify(out));
})();
"""

    def test_new_town_switches_to_the_default_set_unless_picked_by_hand(self):
        import json
        import shutil
        import subprocess

        node = shutil.which("node")
        if not node:
            self.skipTest("node yok")
        js = (ModelSettingsScriptRunTest.TEMPLATES / "main_script.html").read_text()
        block = js.split("// ---- start base")[1].split("// ---- end start base")[0].split("\n", 1)[1]
        block = block.replace("{% url 'api_status' %}", "/api/status/")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "block.js").write_text(block, encoding="utf-8")
            (Path(tmp) / "driver.js").write_text(self.DRIVER, encoding="utf-8")
            done = subprocess.run([node, "driver.js"], cwd=tmp, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(got["start"], ["6", "6"])        # the running set is shown
        self.assertEqual(got["fresh"], ["8", "8"])        # Yeni kasaba: the server's default set
        self.assertEqual(got["unfresh"], ["6", "6"])      # unticked: the running set again
        self.assertEqual(got["hand"], ["16", "16"])       # picked by hand: left alone
        self.assertEqual(got["hero_hand"], ["3", "3"])


class BalloonScriptRunTest(unittest.TestCase):
    """The balloon block of main_script.html (speech lines in order, action bubbles, the setting),
    run by node against a fake Phaser scene. Skipped where there is no node (the Docker image)."""

    TEMPLATES = Path(__file__).resolve().parents[3] / "environment/frontend_server/templates/home"
    DRIVER = r"""
const vm = require("vm");
const fs = require("fs");
const code = fs.readFileSync(process.argv[2], "utf8");
function mk(store) {
  const boxes = [], talk = [], caps = [], chips = [];
  const calls = [];
  const gfx = () => new Proxy({}, { get: (_t, k) => (...a) => { calls.push([k, ...a]); return gfx(); } });
  const scene = { add: {
    text: (x, y, t, st) => ({ text: t, style: st, width: 60, height: 12, setPosition() { return this; } }),
    graphics: gfx,
    container: (x, y, kids) => { const c = { kids, dead: false, setDepth() { return c; },
      setPosition() { return c; }, setScale(v) { c.scale = v; return c; }, destroy() { c.dead = true; } };
      boxes.push(c); return c; },
  } };
  const sb = { gameScene: scene, LABEL_DEPTH: 5, playbackSpeed: 5, console,
    zoomLevel: 1, personas: { A: {}, B: {} }, pronunciatios: { A: { x: 1, y: 30 }, B: { x: 9, y: 30 } },
    addTalkLine: (v, s, l) => talk.push([v, s, l]), markChipNew: (n) => chips.push(n),
    showCaption: (n, l) => caps.push([n, l]), placeMoodDot: () => {},
    localStorage: { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = v; } },
    document: { getElementById: () => null } };
  vm.runInNewContext(code + "\n;this.api = { showNewChatLines, tickBubbles, showActionBubble };", sb);
  const live = () => boxes.filter(b => !b.dead).map(b => ({ text: b.kids[1].text,
    italic: /italic/.test(b.kids[1].style.font) }));
  return { api: sb.api, live, boxes, talk, caps, chips, calls, sb };
}
const chat = n => [["A", "l1"], ["B", "l2"], ["A", "l3"], ["B", "l4"], ["A", "l5"]].slice(0, n);
const mv = n => ({ persona: { A: { chat: chat(n), chatting_with: "B" }, B: { chat: chat(n), chatting_with: "A" } } });
const out = {};
// a: four new lines come one after the other, none twice
let e = mk({});
out.a_need = e.api.showNewChatLines(mv(4));
out.a_seq = [e.live().map(b => b.text)];
for (let i = 0; i < 4; i++) { e.api.tickBubbles(4000); out.a_seq.push(e.live().map(b => b.text)); }
out.a_again = e.api.showNewChatLines(mv(4));
out.a_after_again = e.live().length;
out.a_talk = e.talk.filter(t => t[0] === t[1]).map(t => t[2]);
out.a_caps = e.caps.map(c => c[1]);
out.a_chips = e.chips.length;
e.api.showNewChatLines(mv(5));
out.a_fifth = e.live().map(b => b.text);
// g: a group talk; a resident who joined late carries the same line at another index (2026-12-12 live run)
e = mk({});
e.api.showNewChatLines({ persona: { A: { chat: [["A", "g1"], ["B", "g2"]], chatting_with: "B" },
                                    B: { chat: [["B", "g2"]], chatting_with: "A" } } });
out.g_talk = e.talk.filter(t => t[0] === t[1]).map(t => t[2]);
// b: action bubble
e = mk({});
e.api.showActionBubble("A", "Çay demliyor", false);
out.b_first = e.live();
e.api.tickBubbles(4001);
out.b_gone = e.live().length;
e.api.showActionBubble("A", "Çay demliyor", false);
out.b_same = e.live().length;
e.api.showActionBubble("A", "Kitap okuyor", false);
out.b_changed = e.live().map(b => b.text);
e = mk({});
e.api.showActionBubble("A", "x".repeat(90), false);
out.b_long = e.live()[0].text;
e = mk({});
e.api.showNewChatLines({ persona: { A: { chat: [["A", "merhaba"]], chatting_with: "B" }, B: {} } });
e.api.showActionBubble("A", "Çay demliyor", false);
out.b_speaking = e.live().map(b => b.text);
e = mk({});
e.api.showActionBubble("A", "Uyuyor", true);
out.b_asleep = e.live().length;
// d: the action bubble reads as well as speech: opaque light box, dark bold text >= 11 px, thought tail
e = mk({});
e.api.showActionBubble("A", "Çay demliyor", false);
const ab = e.boxes[0].kids[1].style;
out.d_style = { font: ab.font, color: ab.color };
out.d_fill = e.calls.filter(c => c[0] === "fillStyle");
out.d_line = e.calls.filter(c => c[0] === "lineStyle");
out.d_circles = e.calls.filter(c => c[0] === "fillCircle").length;
out.d_triangles = e.calls.filter(c => c[0] === "fillTriangle").length;
const sp = mk({});
sp.api.showNewChatLines({ persona: { A: { chat: [["A", "merhaba"]], chatting_with: "B" }, B: {} } });
out.d_speech_fill = sp.calls.filter(c => c[0] === "fillStyle");
out.d_speech_triangles = sp.calls.filter(c => c[0] === "fillTriangle").length;
// e: zoomed out the box grows back, zoomed in it stays 1
for (const z of [1, 2, 0.5, 0.3]) {
  e = mk({}); e.sb.zoomLevel = z;
  e.api.showActionBubble("A", "Çay demliyor", false);
  (out.e_scale = out.e_scale || []).push(e.boxes[0].scale);
}
// c: the setting is off
e = mk({ "claudeville.balloons": "0" });
e.api.showActionBubble("A", "Çay demliyor", false);
out.c_action = e.live().length;
e.api.showNewChatLines({ persona: { A: { chat: [["A", "merhaba"]], chatting_with: "B" }, B: {} } });
out.c_speech = e.live().map(b => b.text);
console.log(JSON.stringify(out));
"""

    @classmethod
    def block(cls):
        js = (cls.TEMPLATES / "main_script.html").read_text()
        return js.split("// ---- balloons")[1].split("// ---- end balloons")[0].split("\n", 1)[1]

    def run_node(self):
        import json
        import shutil
        import subprocess

        node = shutil.which("node")
        if not node:
            self.skipTest("node yok")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "block.js").write_text(self.block(), encoding="utf-8")
            (Path(tmp) / "driver.js").write_text(self.DRIVER, encoding="utf-8")
            done = subprocess.run([node, "driver.js", "block.js"], cwd=tmp, capture_output=True,
                                  text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout.strip().splitlines()[-1])

    def test_a_burst_of_lines_is_shown_one_after_the_other_without_repeats(self):
        got = self.run_node()
        self.assertEqual(got["a_seq"], [["l1"], ["l2"], ["l3"], ["l4"], []])
        self.assertEqual(got["a_need"], 4000)  # four lines need 10 s at 5x: cut at 20 s / speed
        self.assertEqual(got["a_again"], 0)
        self.assertEqual(got["a_after_again"], 0)
        self.assertEqual(got["a_talk"], ["l1", "l2", "l3", "l4"])
        self.assertEqual(got["a_caps"], ["l1", "l2", "l3", "l4"])
        self.assertEqual(got["a_chips"], 2)  # only the first line of a conversation dots the chips
        self.assertEqual(got["a_fifth"], ["l5"])
        self.assertEqual(got["g_talk"], ["g1", "g2"])  # the late joiner's copy is not shown again

    def test_action_bubble_follows_a_changed_action_only(self):
        got = self.run_node()
        self.assertEqual(got["b_first"], [{"text": "Çay demliyor", "italic": False}])
        self.assertEqual(got["b_gone"], 0)
        self.assertEqual(got["b_same"], 0)
        self.assertEqual(got["b_changed"], ["Kitap okuyor"])
        self.assertEqual(len(got["b_long"]), 60)
        self.assertTrue(got["b_long"].endswith("…"))

    def test_action_bubble_is_opaque_dark_on_light_and_not_a_speech_balloon(self):
        got = self.run_node()
        size = int(re.match(r"(?:bold )?(\d+)px", got["d_style"]["font"]).group(1))
        self.assertGreaterEqual(size, 11)
        self.assertNotIn("italic", got["d_style"]["font"])
        self.assertEqual(got["d_style"]["color"], "#1b1b1b")  # as dark as the speech text
        self.assertEqual(got["d_fill"], [["fillStyle", 0xfff4cc, 1]])  # alpha 1: not see-through
        self.assertEqual(got["d_line"][0][1], 1)
        self.assertEqual((got["d_circles"], got["d_triangles"]), (2, 0))  # a thought tail, not the speech tail
        self.assertEqual(got["d_speech_fill"], [["fillStyle", 0xffffff, 0.95]])
        self.assertEqual(got["d_speech_triangles"], 1)

    def test_bubbles_grow_back_when_the_camera_zooms_out(self):
        self.assertEqual(self.run_node()["e_scale"], [1, 1, 2, 2.5])

    def test_no_action_bubble_while_speaking_or_asleep(self):
        got = self.run_node()
        self.assertEqual(got["b_speaking"], ["merhaba"])
        self.assertEqual(got["b_asleep"], 0)

    def test_setting_off_keeps_speech_but_drops_action_bubbles(self):
        got = self.run_node()
        self.assertEqual(got["c_action"], 0)
        self.assertEqual(got["c_speech"], ["merhaba"])

    def test_home_has_the_balloon_checkbox_on_by_default(self):
        html = (self.TEMPLATES / "home.html").read_text()
        self.assertRegex(html, r'<input id="balloons-on" type="checkbox" checked>')
        self.assertIn("claudeville.balloons", (self.TEMPLATES / "main_script.html").read_text())


class ZoomStepsScriptRunTest(unittest.TestCase):
    """Wheel zoom lands only on steps where 32 * zoom is a whole number (no tile seams); run by node."""

    TEMPLATES = Path(__file__).resolve().parents[3] / "environment/frontend_server/templates/home"
    DRIVER = r"""
const vm = require("vm"), fs = require("fs");
const sb = {};
vm.runInNewContext(fs.readFileSync(process.argv[2], "utf8") + "\n;this.api = { ZOOM_STEPS, stepZoom };", sb);
const { ZOOM_STEPS, stepZoom } = sb.api;
const out = { steps: ZOOM_STEPS };
let z = 1; const ins = [];
for (let i = 0; i < 12; i++) { z = stepZoom(z, 1); ins.push(z); }
out.ins = ins;
z = 1; const outs = [];
for (let i = 0; i < 12; i++) { z = stepZoom(z, -1); outs.push(z); }
out.outs = outs;
out.between = [stepZoom(0.7, 1), stepZoom(0.7, -1), stepZoom(1.3, 1), stepZoom(1.3, -1), stepZoom(9, -1), stepZoom(0.1, 1)];
console.log(JSON.stringify(out));
"""

    def test_every_step_is_a_whole_number_of_pixels_per_tile_and_the_ends_hold(self):
        import json
        import shutil
        import subprocess

        node = shutil.which("node")
        if not node:
            self.skipTest("node yok")
        js = (self.TEMPLATES / "main_script.html").read_text()
        block = js.split("// ---- zoom steps")[1].split("// ---- end zoom steps")[0]
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "b.js").write_text(block, encoding="utf-8")
            (Path(tmp) / "d.js").write_text(self.DRIVER, encoding="utf-8")
            done = subprocess.run([node, "d.js", "b.js"], cwd=tmp, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(done.stdout.strip().splitlines()[-1])
        for z in got["steps"]:
            self.assertEqual(32 * z, int(32 * z), z)
        self.assertEqual(got["steps"], sorted(got["steps"]))
        self.assertEqual(got["ins"], [1.25, 1.5, 2, 2.5, 3] + [3] * 7)
        self.assertEqual(got["outs"], [0.75, 0.5, 0.25] + [0.25] * 9)
        self.assertEqual(got["between"], [0.75, 0.5, 1.5, 1.25, 2.5, 0.25])
        # the wheel handler uses the steps, not an additive fractional step
        self.assertNotIn("zoomStep", js)


if __name__ == "__main__":
    unittest.main()
