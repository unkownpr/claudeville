"""Frontend animation support: live tiles in /status and the replay backend."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

from flask import Flask

from tests.test_reverie_api import StepPersona, make_step_server

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # reverie/

import replay_backend  # noqa: E402


class StatusLiveTilesTest(unittest.TestCase):
    """A reloaded page spawns sprites where the frontend will next animate from."""

    def status(self, server):
        server.sim_code = "sim"
        server.flask_app = Flask("test")
        server._setup_flask_routes()
        return server.flask_app.test_client().get("/status").get_json()

    def test_status_reports_current_tiles(self):
        server = make_step_server([StepPersona("A"), StepPersona("B")])
        self.assertEqual(self.status(server)["personas_tile"], {"A": [10, 10], "B": [11, 10]})

    def test_status_uses_oldest_queued_movement_when_frontend_lags(self):
        server = make_step_server([StepPersona("A")])
        server.personas_tile["A"] = (14, 10)  # backend is 4 steps ahead
        server._pending_movements = [
            {"persona": {"A": {"movement": [11, 10]}}},
            {"persona": {"A": {"movement": [12, 10]}}},
        ]
        self.assertEqual(self.status(server)["personas_tile"], {"A": [11, 10]})


def write_run(root, steps=5):
    run = Path(root) / "sim_x"
    (run / "movement").mkdir(parents=True)
    for s in range(steps):
        movement = {
            "persona": {
                "A": {"movement": [s, 0], "pronunciatio": "🚶", "description": "a @ x"},
                "B": {"movement": [9, s], "pronunciatio": "😴", "description": "b @ y"},
            },
            "meta": {"step": s, "curr_time": f"February 13, 2023, 08:00:{s:02d}"},
        }
        (run / "movement" / f"{s}.json").write_text(json.dumps(movement))
    return run


class ReplayBackendTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run_dir = write_run(tmp.name)

    def client(self, start=2, loop=False):
        return replay_backend.create_app(self.run_dir, start, loop).test_client()

    def test_status_shape_matches_real_backend(self):
        status = self.client().get("/status").get_json()
        self.assertEqual(status["sim_code"], "sim_x")
        self.assertEqual(status["step"], 2)
        self.assertEqual(status["curr_time"], "February 13, 2023, 08:00:02")
        self.assertEqual(sorted(status["personas"]), ["A", "B"])
        # tiles before step 2 runs = result of step 1
        self.assertEqual(status["personas_tile"], {"A": [1, 0], "B": [9, 1]})

    def test_simulate_queues_recorded_steps_in_order(self):
        c = self.client()
        self.assertEqual(c.get("/movements").get_json(), {"empty": True, "step": 2})
        r = c.post("/simulate", json={"steps": 2}).get_json()
        self.assertEqual(r, {"status": "ok", "steps_run": 2, "current_step": 4, "queued_movements": 2})
        self.assertEqual(c.get("/movements").get_json()["meta"]["step"], 2)
        self.assertEqual(c.get("/movements").get_json()["persona"]["A"]["movement"], [3, 0])
        self.assertTrue(c.get("/movements").get_json()["empty"])

    def test_simulate_caps_batch_at_ten_like_real_backend(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        app = replay_backend.create_app(write_run(tmp.name, steps=30), 0, False)
        r = app.test_client().post("/simulate", json={"steps": 50}).get_json()
        self.assertEqual(r["steps_run"], 10)

    def test_end_of_run_stops_like_budget_without_loop(self):
        c = self.client(start=3)
        r = c.post("/simulate", json={"steps": 5}).get_json()
        self.assertEqual(r["status"], "budget")
        self.assertEqual(r["queued_movements"], 2)  # steps 3 and 4

    def test_loop_wraps_to_start_step(self):
        c = self.client(start=3, loop=True)
        c.post("/simulate", json={"steps": 3})
        steps = [c.get("/movements").get_json()["meta"]["step"] for _ in range(3)]
        self.assertEqual(steps, [3, 4, 3])

    def test_side_endpoints_answer_without_claude(self):
        c = self.client()
        self.assertEqual(c.post("/save").get_json()["status"], "saved")
        self.assertIn("saves", c.get("/saves").get_json())
        self.assertEqual(c.post("/start").get_json()["start_id"], "replay")
        self.assertFalse(c.post("/stop").get_json()["started"])
        self.assertEqual(c.post("/player_say", json={"target": "A", "text": "hi"}).status_code, 404)
        feed = c.get("/feed?after=0").get_json()
        self.assertEqual((feed["items"], feed["last"]), ([], 0))
        self.assertEqual(c.post("/outside", json={"type": "say", "name": "A", "text": "hi"}).status_code, 501)


HOME_JS = Path(__file__).resolve().parents[3] / "environment/frontend_server/templates/home/main_script.html"


def js_function(src, name):
    """Body of `function name(...) { ... }` in src (brace matched)."""
    start = src.index(f"function {name}(")
    i = src.index("{", start)
    depth = 0
    for j in range(i, len(src)):
        depth += {"{": 1, "}": -1}.get(src[j], 0)
        if depth == 0:
            return src[i + 1:j]
    raise ValueError(name)


class SeatedPoseTest(unittest.TestCase):
    """No JS engine in the image: these pin the seated pose rules in the source."""

    def setUp(self):
        self.src = HOME_JS.read_text()

    def test_seated_idle_never_glances_or_turns(self):
        body = js_function(self.src, "setIdle")
        # The seated branch returns before the partner turn and the glance
        seated = body.index("if (seat) return applySeated(name, seat)")
        self.assertLess(seated, body.index("glanceDir("))
        self.assertLess(seated, body.index("chatting_with"))
        seat_body = js_function(self.src, "applySeated")
        self.assertNotIn("glanceDir", seat_body)
        # a stale timer would glance the moment the sitter stands up
        self.assertIn("delete glances[name]", seat_body)

    def test_sitter_faces_furniture_from_the_seat_tile(self):
        seat_for = js_function(self.src, "seatFor")
        self.assertIn("return { x: x + dx, y: y + dy, dir: seatFacing(", seat_for)
        facing = js_function(self.src, "seatFacing")
        # the table/desk/counter is a collision tile beside the chair
        self.assertIn("blockedAt(x + ox, y + oy)", facing)
        apply = js_function(self.src, "applySeated")
        self.assertIn("showIdleFrame(s, seat.dir)", apply)
        self.assertIn("tileFeet([seat.x, seat.y])", apply)
        self.assertIn("s.setCrop(0, 0, s.width, s.height - SEAT_CROP)", apply)

    def test_standing_up_resets_the_seat(self):
        self.assertIn("s.seatOn = null", js_function(self.src, "resetPose"))


if __name__ == "__main__":
    unittest.main()
