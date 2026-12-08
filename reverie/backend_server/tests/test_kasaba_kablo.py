"""WP18: the server wires the Çınarlı town (registry, tills), offers the new resident
sets, refuses a local start on a dead model, pauses instead of burning steps when the
model goes away, serves the diary, and holds the night skip for a pending diary.
No real Claude, network or MLX call."""

import datetime
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from flask import Flask

REPO = Path(__file__).resolve().parents[3]
FRONTEND = REPO / "environment" / "frontend_server"
sys.path.insert(0, str(FRONTEND))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "frontend_server.settings")

import django  # noqa: E402

django.setup()

from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment, teardown_test_environment  # noqa: E402

import reverie  # noqa: E402
from persona import emotions, money, places  # noqa: E402
from persona.prompt_template import claude_structure  # noqa: E402
from tests.test_reverie_api import StepPersona, make_step_server  # noqa: E402
from translator import views  # noqa: E402

N6 = "base_cinarli_n6"
N8 = "base_cinarli_n8"
N16 = "base_cinarli_n16"
BASE3 = "base_the_ville_isabella_maria_klaus"
BASE10 = "base_the_ville_n10"
TILLS_N6 = {
    "Şen Bakkal": "Recep Şen",
    "Has Fırın": "Hasan Yılmaz",
    "Çınaraltı Kıraathane": "Cemal Aydın",
}


def setUpModule():
    setup_test_environment()


def tearDownModule():
    teardown_test_environment()


class TownWiringTest(unittest.TestCase):
    """A real server on the Çınarlı base loads registry and tills; the_ville drops both."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="kablo-")
        runs, temp = os.path.join(cls.tmp, "runs"), os.path.join(cls.tmp, "temp")
        os.makedirs(runs)
        os.makedirs(temp)
        cls.patches = [
            mock.patch.object(reverie, "fs_storage_runs", runs),
            mock.patch.object(reverie, "fs_storage", runs),
            mock.patch.object(reverie, "fs_temp_storage", temp),
            mock.patch.object(reverie, "SERVE", True),
            mock.patch.object(reverie, "over_budget", lambda: False),
            mock.patch.object(claude_structure, "ClaudeSDKClient"),
            mock.patch.object(claude_structure, "PROVIDER", "claude"),
            mock.patch.object(emotions, "_store", None),
            mock.patch.object(emotions, "_minds", {}),
            mock.patch.dict(money.OWNERS, {}, clear=True),
            mock.patch.dict(money.TILLS, {}, clear=True),
            mock.patch.object(places, "_active", places.Registry()),
        ]
        for p in cls.patches:
            p.start()

    @classmethod
    def tearDownClass(cls):
        for p in reversed(cls.patches):
            p.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_cinarli_opens_with_registry_and_tills_then_the_ville_clears_both(self):
        server = reverie.ReverieServer(N6, "kablo_n6")
        self.assertEqual(places.active().service("Has Fırın"), "counter")
        self.assertEqual(dict(money.TILLS), TILLS_N6)
        client = server.flask_app.test_client()
        with mock.patch.object(claude_structure, "BUDGET_USD", 1.0):
            resp = client.post("/start", json={"base": "3", "budget_usd": 2})
            self.assertEqual(resp.status_code, 200)
            self.assertTrue(resp.get_json()["reload"])
            self.assertEqual(places.active().sectors, {})
            self.assertEqual(dict(money.TILLS), {})
            # and back: the registry and the tills return with the set
            server.started = False
            resp = client.post("/start", json={"base": "6", "budget_usd": 2})
            self.assertEqual(resp.status_code, 200)
        self.assertEqual(dict(money.TILLS), TILLS_N6)
        self.assertEqual(places.active().service("Gül Lokanta"), "table")

    def test_resume_of_a_cinarli_run_wires_the_town_again(self):
        reverie.ReverieServer(N6, "kablo_resume")
        places.set_active(None)
        money.set_tills({})
        reverie.ReverieServer(N6, "kablo_resume")  # same run folder: the resume path
        self.assertEqual(dict(money.TILLS), TILLS_N6)
        self.assertTrue(places.active().sectors)

    def test_the_ville_run_has_no_registry_and_no_tills(self):
        places.set_active(places.load("../../environment/frontend_server/static_dirs/assets/cinarli"))
        money.set_tills(TILLS_N6)
        reverie.ReverieServer(BASE3, "kablo_ville")
        self.assertEqual(places.active().sectors, {})
        self.assertEqual(dict(money.TILLS), {})


class StartBasesTest(unittest.TestCase):
    def test_five_keys_and_the_default(self):
        self.assertEqual(
            reverie.START_BASES, {"6": N6, "8": N8, "16": N16, "3": BASE3, "10": BASE10}
        )
        with mock.patch("builtins.open", side_effect=FileNotFoundError):
            config, _ = reverie.load_local_config()
        self.assertEqual(config["default_fork"], N8)

    def test_home_page_offers_five_sets_and_the_fresh_box(self):
        html = (FRONTEND / "templates" / "home" / "home.html").read_text()
        for value in ("6", "8", "16", "3", "10"):
            self.assertIn(f'<option value="{value}"', html)
        self.assertIn("6 kişi: Çınarlı", html)
        self.assertIn("8 kişi: Çınarlı", html)
        self.assertIn("16 kişi: tam kasaba, yavaş", html)
        self.assertEqual(html.count("Smallville (eski)"), 2)
        self.assertIn('id="start-fresh"', html)
        self.assertIn("Yeni kasaba", html)


class StartPanelScriptTest(unittest.TestCase):
    """The start panel script (main_script.html) sends fresh and handles llm_down."""

    @classmethod
    def setUpClass(cls):
        cls.js = (FRONTEND / "templates" / "home" / "main_script.html").read_text()

    def test_fresh_is_sent_only_when_the_box_is_checked_and_then_cleared(self):
        self.assertIn('getElementById("start-fresh").checked) body.fresh = true', self.js)
        self.assertIn('getElementById("start-fresh").checked = false', self.js)

    def test_llm_down_branch_pauses_and_shows_the_message_as_text(self):
        i = self.js.index("result.status === 'llm_down'")
        branch = self.js[i : self.js.index("} else if (result.error)", i)]
        self.assertIn("updateSimStatus(result.message", branch)
        self.assertIn("isSimulating = false", branch)
        self.assertIn("simDownUntil", branch)
        self.assertNotIn("simulationActive = false", branch)
        self.assertNotIn("innerHTML", branch)
        self.assertIn("Date.now() >= simDownUntil", self.js)

    def test_status_text_is_set_with_textcontent(self):
        i = self.js.index("function updateSimStatus")
        self.assertNotIn("innerHTML", self.js[i : i + 400])


class ServerCase(unittest.TestCase):
    def setUp(self):
        self.runs = tempfile.TemporaryDirectory()
        self.addCleanup(self.runs.cleanup)
        self.server = make_step_server([StepPersona("A")])
        self.server.sim_code = "sim"
        self.server.flask_app = Flask("test")
        self.server._setup_flask_routes()
        self.steps = mock.MagicMock()
        self.server._process_step_unlocked = self.steps
        self.load = mock.MagicMock()
        self.server._load_run = self.load
        self.client = self.server.flask_app.test_client()
        patches = [
            mock.patch.object(claude_structure, "ClaudeSDKClient"),
            mock.patch.object(reverie, "over_budget", lambda: False),
            mock.patch.object(reverie.cli, "print_step_start"),
            mock.patch.object(reverie, "fs_storage_runs", self.runs.name),
            mock.patch.object(claude_structure, "BUDGET_USD", 1.0),
            mock.patch.object(reverie, "LLM_PROBE_WAIT", 0),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def start(self):
        resp = self.client.post("/start", json={})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        return resp.get_json()["start_id"]

    def sim(self, sid, steps=2):
        return self.client.post(
            "/simulate", headers={reverie.START_ID_HEADER: sid}, json={"steps": steps}
        )


class StartProbeTest(ServerCase):
    def test_dead_local_model_refuses_the_start(self):
        with (
            mock.patch.object(claude_structure, "PROVIDER", "openai"),
            mock.patch.object(claude_structure, "llm_probe", return_value=(False, "Yerel model kapalı.")) as probe,
        ):
            resp = self.client.post("/start", json={})
        self.assertEqual(resp.status_code, 503)
        body = resp.get_json()
        self.assertEqual(body["status"], "llm_unreachable")
        self.assertEqual(body["message"], "Yerel model kapalı.")
        self.assertFalse(self.server.started)
        self.assertIsNone(self.server.start_id)
        self.assertEqual(probe.call_count, 1)
        self.load.assert_not_called()

    def test_live_local_model_starts(self):
        with (
            mock.patch.object(claude_structure, "PROVIDER", "openai"),
            mock.patch.object(claude_structure, "llm_probe", return_value=(True, "")),
        ):
            resp = self.client.post("/start", json={})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(self.server.started)

    def test_start_after_a_down_streak_clears_down_once_the_local_probe_passes(self):
        # the page pressed Başlat after the model server was restarted: /status must stop saying down
        with (
            mock.patch.object(claude_structure, "PROVIDER", "openai"),
            mock.patch.object(claude_structure, "llm_probe", return_value=(True, "")),
            mock.patch.dict(claude_structure._stats, {"streak": claude_structure.DOWN_AFTER}),
        ):
            self.assertTrue(claude_structure.llm_down())
            resp = self.client.post("/start", json={})
            self.assertEqual(resp.status_code, 200)
            self.assertFalse(claude_structure.llm_down())
            self.assertFalse(claude_structure.llm_stats()["down"])

    def test_start_keeps_down_when_the_local_probe_fails(self):
        with (
            mock.patch.object(claude_structure, "PROVIDER", "openai"),
            mock.patch.object(claude_structure, "llm_probe", return_value=(False, "x")),
            mock.patch.dict(claude_structure._stats, {"streak": claude_structure.DOWN_AFTER}),
        ):
            self.assertEqual(self.client.post("/start", json={}).status_code, 503)
            self.assertTrue(claude_structure.llm_down())

    def test_joining_a_running_town_waits_on_no_probe(self):
        self.start()
        sid = self.server.start_id
        with (
            mock.patch.object(claude_structure, "PROVIDER", "openai"),
            mock.patch.object(claude_structure, "llm_probe", return_value=(True, "")) as probe,
            mock.patch.dict(claude_structure._stats, {"streak": claude_structure.DOWN_AFTER}),
        ):
            resp = self.client.post("/start", json={})  # a second page (main_script joinRunning)
            self.assertTrue(claude_structure.llm_down())  # joining lifts no outage
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["start_id"], sid)
        probe.assert_not_called()

    def test_claude_never_probes(self):
        with (
            mock.patch.object(claude_structure, "PROVIDER", "claude"),
            mock.patch.object(claude_structure, "llm_probe") as probe,
        ):
            resp = self.client.post("/start", json={})
        self.assertEqual(resp.status_code, 200)
        probe.assert_not_called()


class OutageTest(ServerCase):
    def test_down_model_that_stays_away_runs_no_step_and_keeps_the_clock(self):
        sid = self.start()
        before = (self.server.step, self.server.curr_time)
        with (
            mock.patch.object(claude_structure, "PROVIDER", "openai"),  # R4: the probe is the local path's
            mock.patch.object(claude_structure, "llm_down", return_value=True),
            mock.patch.object(claude_structure, "llm_probe", return_value=(False, "x")) as probe,
            mock.patch.object(claude_structure, "llm_reset") as reset,
        ):
            resp = self.sim(sid)
        body = resp.get_json()
        self.assertEqual(body["status"], "llm_down")
        self.assertTrue(body["message"])
        self.steps.assert_not_called()
        reset.assert_not_called()
        self.assertEqual(probe.call_count, 5)
        self.assertTrue(self.server.started)
        self.assertEqual((self.server.step, self.server.curr_time), before)
        self.assertFalse(self.server._step_lock.locked())

    def test_model_that_comes_back_resets_and_the_batch_continues(self):
        sid = self.start()
        answers = iter([(False, "x"), (False, "x"), (True, "")])
        down = {"on": True}

        def reset():
            down["on"] = False

        with (
            mock.patch.object(claude_structure, "PROVIDER", "openai"),  # R4: the probe is the local path's
            mock.patch.object(claude_structure, "llm_down", side_effect=lambda: down["on"]),
            mock.patch.object(claude_structure, "llm_probe", side_effect=lambda: next(answers)) as probe,
            mock.patch.object(claude_structure, "llm_reset", side_effect=reset) as reset_mock,
        ):
            body = self.sim(sid).get_json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(self.steps.call_count, 2)
        self.assertEqual(probe.call_count, 3)
        reset_mock.assert_called_once()

    def test_a_model_that_is_up_is_never_probed(self):
        sid = self.start()
        with (
            mock.patch.object(claude_structure, "llm_down", return_value=False),
            mock.patch.object(claude_structure, "llm_probe") as probe,
        ):
            self.assertEqual(self.sim(sid).get_json()["status"], "ok")
        probe.assert_not_called()
        self.assertEqual(self.steps.call_count, 2)


class DiaryEndpointTest(ServerCase):
    ENTRIES = [
        {"date": "2026-12-01", "time": "22:10", "text": "bir"},
        {"date": "2026-12-02", "time": "22:20", "text": "iki"},
        {"date": "2026-12-03", "time": "22:30", "text": "üç"},
    ]

    def setUp(self):
        super().setUp()
        self.server.personas["A"].diary_entries = list(self.ENTRIES)

    def get(self, query):
        return self.client.get(f"/diary?{query}")

    def test_newest_first_and_limit(self):
        body = self.get("name=A").get_json()
        self.assertEqual(body["name"], "A")
        self.assertEqual([e["text"] for e in body["entries"]], ["üç", "iki", "bir"])
        body = self.get("name=A&limit=2").get_json()
        self.assertEqual([e["text"] for e in body["entries"]], ["üç", "iki"])

    def test_resident_without_a_diary_has_no_entries(self):
        del self.server.personas["A"].diary_entries
        resp = self.get("name=A")
        self.assertEqual((resp.status_code, resp.get_json()["entries"]), (200, []))

    def test_unknown_name_is_404_with_a_turkish_message(self):
        for query in ("name=Z", "name=", ""):
            with self.subTest(query=query):
                resp = self.get(query)
                self.assertEqual(resp.status_code, 404)
                body = resp.get_json()
                self.assertTrue(body["error"] and body["message"])

    def test_bad_limit_is_400(self):
        for bad in ("x", "0", "-1", "1.5", ""):
            with self.subTest(bad=bad):
                self.assertEqual(self.get(f"name=A&limit={bad}").status_code, 400)

    def test_remote_callers_are_refused(self):
        resp = self.client.get("/diary?name=A", environ_overrides={"REMOTE_ADDR": "10.0.0.5"})
        self.assertEqual(resp.status_code, 403)


class DjangoDiaryProxyTest(unittest.TestCase):
    def test_body_and_status_pass_through(self):
        for status, payload in ((200, {"name": "A", "entries": []}), (404, {"error": "e", "message": "m"})):
            with self.subTest(status=status):
                reply = mock.MagicMock(status_code=status)
                reply.json.return_value = payload
                with mock.patch.object(views.requests, "get", return_value=reply) as get:
                    resp = Client().get("/api/diary/?name=A&limit=2")
                self.assertEqual((resp.status_code, resp.json()), (status, payload))
                self.assertEqual(get.call_args.args[0], f"{views.BACKEND_URL}/diary")
                self.assertEqual(get.call_args.kwargs["params"], {"name": "A", "limit": "2"})

    def test_limit_is_left_out_when_absent_and_backend_down_is_502(self):
        reply = mock.MagicMock(status_code=200)
        reply.json.return_value = {"name": "A", "entries": []}
        with mock.patch.object(views.requests, "get", return_value=reply) as get:
            Client().get("/api/diary/?name=A")
        self.assertEqual(get.call_args.kwargs["params"], {"name": "A"})
        with mock.patch.object(views.requests, "get", side_effect=views.requests.RequestException("x")):
            self.assertEqual(Client().get("/api/diary/?name=A").status_code, 502)


class NightSkipDiaryTest(unittest.TestCase):
    """A resident with an unwritten diary keeps the night from being skipped."""

    def server(self, pending):
        now = datetime.datetime(2026, 12, 7, 1)
        scratch = SimpleNamespace(
            curr_time=now,
            player_inbox=[],
            player_heard=[],
            chatting_with=None,
            act_start_time=now,
            act_duration=400,
            needs_time=None,
        )
        if pending is not None:
            scratch.diary_pending = pending
        persona = SimpleNamespace(scratch=scratch, _night_goes_on=lambda: True)
        server = make_step_server([])
        server.personas = {"A": persona}
        server.curr_time = now
        server._asleep_at = lambda s, when: True
        return server

    def test_pending_diary_stops_the_skip(self):
        with mock.patch.object(reverie.needs, "critical_in", return_value=None):
            self.assertIsNotNone(self.server(None)._night_skip_to())  # control: it skips
            self.assertIsNotNone(self.server(False)._night_skip_to())
            self.assertIsNone(self.server(True)._night_skip_to())


if __name__ == "__main__":
    unittest.main()
