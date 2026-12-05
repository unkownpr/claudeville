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

    def test_diary_entries_are_shown_with_text_content(self):
        js = (self.TEMPLATES / "outside_script.html").read_text()
        body = js.split("async function loadDiary()")[1].split('$("outside-action")')[0]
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

        def short(addr):
            parts = [p.strip() for p in str(addr or "").split(":") if p.strip()]
            if len(parts) >= 3:
                return parts[1] + " · " + parts[2]
            if len(parts) == 2:
                return parts[1]
            return parts[0] if parts else ""

        for addr, want in (
            ("Çınarlı:Yılmazların evi:ana oda:kapı", "Yılmazların evi · ana oda"),
            ("Çınarlı:Çınaraltı Kıraathane:kıraathane salonu:çay ocağı", "Çınaraltı Kıraathane · kıraathane salonu"),
            ("Çınarlı:Şenlerin dairesi:ana oda:yatak", "Şenlerin dairesi · ana oda"),
            ("Çınarlı:Ev:oda", "Ev · oda"),
            ("Çınarlı:Fırın", "Fırın"),
            ("", ""),
        ):
            self.assertEqual(short(addr), want, addr)

    def test_card_shows_short_place_with_full_address_in_title(self):
        js = (self.TEMPLATES / "main_script.html").read_text()
        self.assertIn('placeEl.textContent = fullAddress ? "📍 " + shortAddress(fullAddress) : "";', js)
        self.assertIn("placeEl.title = fullAddress;", js)
        home = (self.TEMPLATES / "home.html").read_text()
        for gone in ("Ne yapıyor:", "Ruh hali:", "Para:", "Nerede:"):
            self.assertNotIn(gone, home)
        for ident in ("current_action__", "mood__", "money__", "target_address__"):
            self.assertIn(f'id="{ident}{{{{ p_name_os }}}}"', home)

    def test_card_click_goes_to_the_resident_and_selects_them(self):
        js = (self.TEMPLATES / "main_script.html").read_text()
        body = self.js_body(js, "focusPersona")
        self.assertIn("mainCamera.startFollow(personas[personaName]", body)
        self.assertIn("selectPersona(personaName)", body)
        sel = self.js_body(js, "selectPersona")
        self.assertIn("['outside-name', 'diary-name']", sel)
        self.assertIn("sel.value = name;", sel)
        self.assertIn("paintNameLabel(nameLabels[n], n === name)", sel)
        self.assertNotIn("innerHTML", sel + body)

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
        for ident in ('id="video_button"', 'id="video-badge"', 'id="video-caption"', "Claudeville · yapay zekâ kasabası"):
            self.assertIn(ident, home)
        css = (self.TEMPLATES.parents[1] / "static_dirs/css/style.css").read_text()
        self.assertIn("body.video-mode .side-panel", css)
        self.assertIn("body.video-mode #player-panel", css)
        self.assertIn("prefers-reduced-motion: reduce", css)

    def test_panels_share_one_grid(self):
        css = (self.TEMPLATES.parents[1] / "static_dirs/css/style.css").read_text()
        home = (self.TEMPLATES / "home.html").read_text()
        self.assertIn("--ui-gap: 16px;", css)
        side = css.split(".side-panel {")[1].split("}")[0]
        for line in ("top: var(--panel-top);", "right: var(--ui-gap);", "bottom: var(--ui-gap);"):
            self.assertIn(line, side)
        self.assertIn("top: var(--ui-gap);", css.split(".top-bar {")[1].split("}")[0])
        self.assertIn("left:var(--ui-gap);top:var(--panel-top);bottom:var(--ui-gap)", home)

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

    def test_card_has_no_placeholders_before_data(self):
        home = (self.TEMPLATES / "home.html").read_text()
        css = (self.TEMPLATES.parents[1] / "static_dirs/css/style.css").read_text()
        # place is its own row after the mood · money row; nothing prefilled with "-"
        self.assertRegex(home, r'persona-meta">[\s\S]*?</div>\s*<div class="persona-place" id="target_address__')
        self.assertNotIn('">-</span>', home)
        self.assertIn(".persona-card:not(.has-data) .persona-meta", css)
        js = (self.TEMPLATES / "main_script.html").read_text()
        self.assertIn('cardEl.classList.add("has-data")', js)

    def test_selected_residents_new_action_becomes_a_caption(self):
        js = (self.TEMPLATES / "main_script.html").read_text()
        self.assertIn("if (curr_persona_name === selectedPersona) showCaption(curr_persona_name, actionText);", js)

    def test_empty_feed_card_shrinks(self):
        home = (self.TEMPLATES / "home.html").read_text()
        self.assertIn("#player-panel #feed-card{flex:0 0 auto;", home)
        self.assertIn("#feed-card:has(#player-log:not(:empty)){flex:1 0 140px;min-height:140px}", home)

    def test_seat_falls_back_to_own_tile_object(self):
        js = (self.TEMPLATES / "main_script.html").read_text()
        body = js.split("function seatFor(data)")[1].split("function seatFacing")[0]
        self.assertIn("const own = objectAt(x, y)", body)


if __name__ == "__main__":
    unittest.main()
