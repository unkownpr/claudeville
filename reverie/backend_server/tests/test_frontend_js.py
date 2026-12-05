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

    def test_seat_falls_back_to_own_tile_object(self):
        js = (self.TEMPLATES / "main_script.html").read_text()
        body = js.split("function seatFor(data)")[1].split("function seatFacing")[0]
        self.assertIn("const own = objectAt(x, y)", body)


if __name__ == "__main__":
    unittest.main()
