"""Backend invariants the frontend (home/main_script.html) relies on.

animateMovements indexes movements["persona"][name] for every persona, so a
step must contain an entry for each persona even when a move raises.
"""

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
        for ident in ("control-bar", "bottom-strip", "visitor-chip", "settings_button", "settings-pop",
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
        self.assertIn("Claudeville", bar)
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

    def test_strip_has_a_chip_per_resident_and_a_visitor_chip(self):
        home = (self.TEMPLATES / "home.html").read_text()
        chip = home.split('id="chip__{{ p_name_os }}"')[1].split("{% endfor %}")[0]
        self.assertIn('data-persona-name="{{ p_name }}"', chip)
        self.assertIn('role="button" tabindex="0" aria-pressed="false"', chip)
        self.assertIn("{{ p_name.split.0 }}", chip)  # first name only
        self.assertIn("chip-new", chip)  # new conversation / reply dot
        self.assertRegex(home, r'id="visitor-chip"[^>]*role="button"[^>]*tabindex="0"')
        self.assertRegex(home, r'id="visitor-chip"[\s\S]*id="outside-wallet"')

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
        self.assertIn("closest('#bottom-strip, #side-card, #settings-pop, #start-hero')", js)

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
        self.assertIn("bottom-strip", body)
        self.assertIn("control-bar", body)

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
        self.assertNotIn("localStorage", js)  # not remembered
        caption = self.js_body(js, "showCaption")
        self.assertIn("el.textContent =", caption)
        self.assertNotIn("innerHTML", caption)
        home = (self.TEMPLATES / "home.html").read_text()
        for ident in ('id="video_button"', 'id="video-badge"', 'id="video-caption"', 'id="video-clock"',
                      "Claudeville · yapay zekâ kasabası"):
            self.assertIn(ident, home)
        css = (self.TEMPLATES.parents[1] / "static_dirs/css/style.css").read_text()
        # video mode hides the bar, the strip, the card, the popover and the status line: map + title + clock + caption
        for sel in ("body.video-mode .top-bar", "body.video-mode .bottom-strip", "body.video-mode .side-card",
                    "body.video-mode .settings-pop", "body.video-mode .status-strip", "body.video-mode .start-hero"):
            self.assertIn(sel, css)
        self.assertIn("prefers-reduced-motion: reduce", css)
        # no selection: the newest changed action of anyone becomes the caption
        self.assertIn("if (!selectedPersona || curr_persona_name === selectedPersona) showCaption(curr_persona_name, actionText);", js)
        self.assertIn("'#settings-pop, #side-card, #bottom-strip'", js)  # focus must not stay in a hidden surface

    def test_surfaces_share_one_grid(self):
        css = (self.TEMPLATES.parents[1] / "static_dirs/css/style.css").read_text()
        self.assertIn("--ui-gap: 16px;", css)
        self.assertIn("top: var(--ui-gap);", css.split(".top-bar {")[1].split("}")[0])
        strip = css.split(".bottom-strip {")[1].split("}")[0]
        for line in ("left: var(--ui-gap);", "right: var(--ui-gap);", "bottom: var(--ui-gap);"):
            self.assertIn(line, strip)
        card = css.split(".side-card {")[1].split("}")[0]
        self.assertIn("right: var(--ui-gap);", card)
        self.assertIn("bottom: calc(var(--ui-gap) + var(--strip-h) + 8px);", card)  # sits right above the strip
        self.assertIn("width: 320px;", card)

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


if __name__ == "__main__":
    unittest.main()
