"""Start gate: no Claude call before the user presses Başlat.

Backend (Flask) keeps a process-wide lock, the spend limit and the resident set
(an allow-listed base); Django keeps a per-visitor session. No real Claude
calls, no real backend.
"""

import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from flask import Flask

REPO = Path(__file__).resolve().parents[3]
FRONTEND = REPO / "environment" / "frontend_server"
sys.path.insert(0, str(FRONTEND))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "frontend_server.settings")

import django  # noqa: E402

django.setup()

from django.test import Client  # noqa: E402
from django.test.utils import (  # noqa: E402
    setup_test_environment,
    teardown_test_environment,
)

import reverie  # noqa: E402
from persona import emotions, money  # noqa: E402
from persona.prompt_template import claude_structure  # noqa: E402
from tests.test_reverie_api import StepPersona, make_step_server  # noqa: E402
from translator import views  # noqa: E402

TOKEN = "b" * 32
SID = "sid-0123456789abcdef"
BASE3 = "base_the_ville_isabella_maria_klaus"
BASE10 = "base_the_ville_n10"


def setUpModule():
    setup_test_environment()


def tearDownModule():
    teardown_test_environment()


# =============================================================================
# Backend (reverie.py Flask)
# =============================================================================


class BackendLockTest(unittest.TestCase):
    def setUp(self):
        self.runs = tempfile.TemporaryDirectory()
        self.addCleanup(self.runs.cleanup)
        self.server = make_step_server([StepPersona("A")])
        self.server.sim_code = "sim"
        self.server.fork_sim_code = BASE3
        self.server.personas["A"].scratch.player_inbox = []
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
            # The setter changes the module value: put it back after each test
            mock.patch.object(claude_structure, "BUDGET_USD", 1.0),
            mock.patch.object(claude_structure, "_spent_usd", 0.25),
            mock.patch.dict(os.environ, {}, clear=False),
        ]
        os.environ.pop("CLAUDEVILLE_BUDGET_MAX_USD", None)
        self.sdk = patches[0].start()
        for p in patches[1:]:
            p.start()
        for p in patches:
            self.addCleanup(p.stop)

    def start(self, **body):
        resp = self.client.post("/start", json=body or None)
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        body = resp.get_json()
        self.assertTrue(body["started"])
        return body["start_id"]

    def post(self, path, sid=None, **kw):
        headers = {reverie.START_ID_HEADER: sid} if sid is not None else {}
        return self.client.post(path, headers=headers, **kw)

    def sim(self, sid=None, steps=2):
        return self.post("/simulate", sid, json={"steps": steps})

    def status(self):
        return self.client.get("/status").get_json()

    def test_new_server_is_locked(self):
        self.assertFalse(reverie.ReverieServer.started)
        self.assertFalse(self.status()["started"])

    def test_locked_simulate_runs_no_step_and_no_claude(self):
        resp = self.post("/simulate", json={"steps": 5})
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.get_json()["status"], "locked")
        self.steps.assert_not_called()
        self.sdk.assert_not_called()
        self.assertEqual(self.server.step, 3)

    def test_start_unlocks_and_stop_locks_again(self):
        sid = self.start()
        self.assertTrue(self.status()["started"])
        body = self.sim(sid).get_json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(self.steps.call_count, 2)

        self.assertEqual(self.post("/stop", sid).get_json()["started"], False)
        self.assertEqual(self.sim(sid).status_code, 403)
        self.assertEqual(self.steps.call_count, 2)

    def test_start_id_is_random_and_kept_while_started(self):
        sid = self.start()
        self.assertGreaterEqual(len(sid), 16)
        self.assertEqual(self.start(), sid)  # a second tab joins the same run
        self.post("/stop", sid)
        self.assertNotEqual(self.start(), sid)

    def test_status_never_reveals_start_id(self):
        sid = self.start()
        self.assertNotIn(sid, self.client.get("/status").get_data(as_text=True))

    def test_stale_or_missing_start_id_is_locked(self):
        sid = self.start()
        for bad in (None, "", sid + "x", "nope"):
            with self.subTest(bad=bad):
                for path in ("/simulate", "/stop", "/save", "/outside", "/budget"):
                    resp = self.post(
                        path, bad, json={"steps": 1, "type": "say", "name": "A", "text": "x", "budget_usd": 5}
                    )
                    self.assertEqual(resp.status_code, 403, path)
                    self.assertEqual(resp.get_json()["status"], "locked")
        self.steps.assert_not_called()
        self.assertTrue(self.server.started)
        self.assertEqual(self.server.personas["A"].scratch.player_inbox, [])
        self.assertEqual(claude_structure.BUDGET_USD, 1.0)

    def test_start_and_budget_only_from_loopback(self):
        resp = self.client.post("/start", environ_base={"REMOTE_ADDR": "10.0.0.7"})
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(self.server.started)
        sid = self.start()
        resp = self.client.post(
            "/budget",
            json={"budget_usd": 5},
            headers={reverie.START_ID_HEADER: sid},
            environ_base={"REMOTE_ADDR": "10.0.0.7"},
        )
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(claude_structure.BUDGET_USD, 1.0)

    def test_player_say_is_gone(self):
        sid = self.start()
        resp = self.post("/player_say", sid, json={"target": "A", "text": "hi"})
        self.assertEqual(resp.status_code, 404)

    def test_outside_say_needs_start_and_keeps_at_most_two(self):
        sid = self.start()
        self.server._get_desk().visitor["tile"] = [10, 11]  # beside A: a spoken line needs the body near
        self.server.personas["A"].scratch.act_description = "okuyor"  # awake (a sleeper is woken)
        self.server.personas["A"].scratch.curr_time = self.server.curr_time
        codes = [
            self.post("/outside", sid, json={"type": "say", "name": "A", "text": f"m{i}"}).status_code
            for i in range(3)
        ]
        self.assertEqual(codes, [200, 200, 409])
        inbox = self.server.personas["A"].scratch.player_inbox
        self.assertEqual([t for _, t in inbox], ["m0", "m1"])
        self.steps.assert_not_called()

    def test_save_needs_start(self):
        save = mock.MagicMock()
        self.server.save = save
        self.assertEqual(self.post("/save").status_code, 403)
        save.assert_not_called()
        self.assertEqual(self.post("/save", self.start()).status_code, 200)
        save.assert_called_once()

    def test_steps_must_be_int_1_to_10(self):
        sid = self.start()
        for bad in ("x", "2", 0, -1, 11, 2.5, True, None, [2]):
            with self.subTest(bad=bad):
                self.assertEqual(self.sim(sid, bad).status_code, 400)
        self.steps.assert_not_called()
        self.assertFalse(self.server._step_lock.locked())
        self.assertEqual(self.sim(sid, 10).get_json()["steps_run"], 10)

    def test_cli_run_steps_ignores_the_web_lock(self):
        with mock.patch.object(self.server, "_process_step") as step:
            self.server.run_steps(2)
        self.assertEqual(step.call_count, 2)

    def test_serve_mode_saves_after_each_batch(self):
        sid = self.start()
        save = mock.MagicMock()
        self.server._save_unlocked = save
        with mock.patch.object(reverie, "SERVE", True):
            self.sim(sid)
        save.assert_called_once()
        self.assertFalse(self.server._step_lock.locked())

    def test_local_mode_does_not_autosave(self):
        sid = self.start()
        save = mock.MagicMock()
        self.server._save_unlocked = save
        with mock.patch.object(reverie, "SERVE", False):
            self.sim(sid)
        save.assert_not_called()

    # --- resident set (base) ---------------------------------------------

    def test_start_bases_are_a_fixed_allow_list(self):
        self.assertEqual(
            reverie.START_BASES,
            {"6": "base_cinarli_n6", "8": "base_cinarli_n8", "16": "base_cinarli_n16", "3": BASE3,
             "10": BASE10},
        )

    def test_start_rejects_base_outside_the_allow_list(self):
        for bad in ("5", "25", BASE10, "the_ville_n10", "../runs/x", "", 10, ["10"], {"b": 1}):
            with self.subTest(bad=bad):
                resp = self.client.post("/start", json={"base": bad, "budget_usd": 3})
                self.assertEqual(resp.status_code, 400)
        self.assertFalse(self.server.started)
        self.load.assert_not_called()

    def test_start_switches_base_before_the_first_step(self):
        self.server.step = 0
        resp = self.client.post("/start", json={"base": "10", "budget_usd": 3})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["reload"])
        fork, target = self.load.call_args.args
        self.assertEqual(fork, BASE10)
        self.assertTrue(target.startswith(BASE10 + "_"))
        self.assertTrue(self.server.started)

    def test_start_fresh_opens_a_new_run_of_a_stepped_one(self):
        resp = self.client.post("/start", json={"base": "3", "fresh": True})  # step 3
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["reload"])
        self.load.assert_called_once()
        self.assertEqual(self.load.call_args.args[0], BASE3)

    def test_start_fresh_must_be_a_boolean(self):
        resp = self.client.post("/start", json={"fresh": 1})
        self.assertEqual(resp.status_code, 400)
        self.load.assert_not_called()

    def test_status_has_the_llm_block(self):
        self.assertEqual(self.status()["llm"], claude_structure.llm_stats())

    def test_start_with_the_running_base_keeps_the_run(self):
        self.server.step = 0
        for fork in (BASE3, BASE3.removeprefix("base_")):  # local_config may drop "base_"
            with self.subTest(fork=fork):
                self.server.fork_sim_code = fork
                resp = self.client.post("/start", json={"base": "3", "budget_usd": 3})
                self.assertEqual(resp.status_code, 200)
                self.assertFalse(resp.get_json()["reload"])
        self.load.assert_not_called()

    def test_base_change_is_refused_once_the_run_took_a_step(self):
        resp = self.client.post("/start", json={"base": "10", "budget_usd": 3})  # step 3
        self.assertEqual(resp.status_code, 409)
        self.assertIn("yeniden başlat", resp.get_json()["message"])
        self.assertFalse(self.server.started)
        self.load.assert_not_called()

    def test_base_change_is_refused_while_started(self):
        self.server.step = 0
        self.start(base="3", budget_usd=3)
        resp = self.client.post("/start", json={"base": "10", "budget_usd": 3})
        self.assertEqual(resp.status_code, 409)
        self.load.assert_not_called()

    def test_base_change_is_refused_while_a_step_runs(self):
        self.server.step = 0
        with self.server._step_lock:
            resp = self.client.post("/start", json={"base": "10", "budget_usd": 3})
        self.assertEqual(resp.status_code, 409)
        self.assertFalse(self.server.started)
        self.load.assert_not_called()

    def test_switch_resets_owners_and_moods_of_the_old_set(self):
        self.server.step = 0
        self.server._pending_movements.append({"old": 1})
        with (
            mock.patch.dict(money.OWNERS, {"Hobbs Cafe": "Isabella Rodriguez"}, clear=True),
            mock.patch.object(emotions, "_minds", {"Isabella Rodriguez": object()}),
            mock.patch.object(emotions, "_store", object()),
        ):
            resp = self.client.post("/start", json={"base": "10", "budget_usd": 3})
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(money.OWNERS, {})
            self.assertEqual(emotions._minds, {})
            self.assertIsNone(emotions._store)
        self.assertEqual(self.server._pending_movements, [])

    # --- spend limit ------------------------------------------------------

    def test_start_sets_the_budget(self):
        self.start(base="3", budget_usd=4.5)
        self.assertEqual(claude_structure.BUDGET_USD, 4.5)

    def test_budget_must_be_a_number_in_range(self):
        # A missing limit (None) keeps the current one; anything else is checked
        for bad in (0, 0.05, -1, 20.01, 1e9, "3", True, [3], math.inf, math.nan):
            with self.subTest(bad=bad):
                resp = self.client.post("/start", json={"base": "3", "budget_usd": bad})
                self.assertEqual(resp.status_code, 400)
        self.assertFalse(self.server.started)
        self.assertEqual(claude_structure.BUDGET_USD, 1.0)
        for good in (0.1, 3, 20):
            with self.subTest(good=good):
                self.assertEqual(
                    self.client.post("/start", json={"base": "3", "budget_usd": good}).status_code, 200
                )
                self.assertEqual(claude_structure.BUDGET_USD, good)

    def test_budget_ceiling_comes_from_env(self):
        with mock.patch.dict(os.environ, {"CLAUDEVILLE_BUDGET_MAX_USD": "50"}):
            self.start(base="3", budget_usd=40)
            self.assertEqual(self.status()["budget_max_usd"], 50)
        self.assertEqual(claude_structure.BUDGET_USD, 40)
        with mock.patch.dict(os.environ, {"CLAUDEVILLE_BUDGET_MAX_USD": "çok"}):
            self.assertEqual(self.status()["budget_max_usd"], 20)

    def test_budget_endpoint_needs_start_id_and_a_valid_number(self):
        self.assertEqual(self.post("/budget", json={"budget_usd": 5}).status_code, 403)
        sid = self.start(base="3", budget_usd=3)
        for bad in (0, 21, "5", None, math.nan):
            with self.subTest(bad=bad):
                self.assertEqual(self.post("/budget", sid, json={"budget_usd": bad}).status_code, 400)
        self.assertEqual(claude_structure.BUDGET_USD, 3)
        body = self.post("/budget", sid, json={"budget_usd": 7.5}).get_json()
        self.assertEqual((body["status"], body["budget_usd"]), ("ok", 7.5))
        self.assertEqual(claude_structure.BUDGET_USD, 7.5)

    def test_status_reports_spend_limit_and_resident_set(self):
        st = self.status()
        self.assertEqual(st["spent_usd"], 0.25)
        self.assertEqual(st["budget_usd"], 1.0)
        self.assertEqual(st["budget_max_usd"], 20)
        self.assertEqual(st["base"], "3")
        self.server.fork_sim_code = "some_old_run"
        self.assertIsNone(self.status()["base"])

    def test_status_names_the_set_a_new_town_opens_with(self):
        # the page's "Yeni kasaba" switches its list to this set (a 6-resident run kept opening 6)
        self.assertEqual(self.status()["default_base"], "8")
        self.server.default_fork = reverie.START_BASES["16"]
        self.assertEqual(self.status()["default_base"], "16")

    def test_open_serve_server_keeps_the_default_set(self):
        with (
            mock.patch.object(reverie, "latest_run", lambda: None),
            mock.patch.object(reverie, "ReverieServer", lambda fork, code: types.SimpleNamespace(step=0)),
        ):
            server = reverie.open_serve_server(reverie.START_BASES["6"])
        self.assertEqual(server.default_fork, reverie.START_BASES["6"])

    def test_raising_the_limit_lets_steps_run_again(self):
        sid = self.start(base="3", budget_usd=1)
        with (
            mock.patch.object(reverie, "over_budget", claude_structure.over_budget),
            mock.patch.object(claude_structure, "_spent_usd", 1.0),
        ):
            self.assertEqual(self.sim(sid).get_json()["status"], "budget")
            self.steps.assert_not_called()
            self.post("/budget", sid, json={"budget_usd": 2})
            self.assertEqual(self.sim(sid).get_json()["status"], "ok")
        self.assertEqual(self.steps.call_count, 2)


class ServeModeStartupTest(unittest.TestCase):
    def test_serve_mode_does_not_warm_sessions_at_boot(self):
        # Warm-up sends each persona's initial prompt: a Claude call per persona
        # on every start, before anyone pressed Başlat.
        server = make_step_server([StepPersona("A")])
        with (
            mock.patch.object(reverie, "SERVE", True),
            mock.patch.object(claude_structure, "initialize_all_personas_sync") as warm,
        ):
            server._warm_sessions()
        warm.assert_not_called()

    def test_local_mode_still_warms_sessions(self):
        server = make_step_server([StepPersona("A")])
        with (
            mock.patch.object(reverie, "SERVE", False),
            mock.patch.object(claude_structure, "initialize_all_personas_sync") as warm,
        ):
            server._warm_sessions()
        warm.assert_called_once_with(server.personas)

    def test_serve_mode_picks_new_run_without_stdin(self):
        with (
            mock.patch.object(reverie, "SERVE", True),
            mock.patch("builtins.input", side_effect=EOFError) as ask,
        ):
            origin, target = reverie.pick_simulation("base_x", "old_run")
        ask.assert_not_called()
        self.assertEqual(origin, "base_x")
        self.assertTrue(target.startswith("base_x_"))

    def test_serve_mode_waits_on_http_instead_of_cli(self):
        rs = mock.MagicMock()
        with mock.patch.object(reverie, "SERVE", True):
            reverie.run_server(rs)
        rs.start_http_server.assert_called_once()
        rs.flask_thread.join.assert_called_once()
        rs.open_server.assert_not_called()

    def test_local_mode_keeps_cli(self):
        rs = mock.MagicMock()
        with mock.patch.object(reverie, "SERVE", False):
            reverie.run_server(rs)
        rs.open_server.assert_called_once()


# =============================================================================
# n10 resident set: build it through the real ReverieServer, step with a fake
# Claude (UnifiedPersonaClient._send_prompt is the one call site).
# =============================================================================

PLAN = json.dumps(
    {
        "wake_up_hour": 5,
        "daily_goals": ["günü güzel geçirmek"],
        "schedule": [
            {"activity": "uyuyor", "duration_minutes": 300},
            {"activity": "kahvaltı hazırlayıp yiyor", "duration_minutes": 60},
            {"activity": "işine gidip çalışıyor", "duration_minutes": 480},
        ],
    },
    ensure_ascii=False,
)
STEP = json.dumps(
    {
        "continuing": False,
        "action": {"description": "kahvaltı yapıyor", "duration_minutes": 30, "emoji": "🍳"},
    },
    ensure_ascii=False,
)


class N10ResidentSetTest(unittest.TestCase):
    """The 10-person base loads, keeps its owners and money, and steps."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="n10-")
        runs = os.path.join(cls.tmp, "runs")
        temp = os.path.join(cls.tmp, "temp")
        os.makedirs(runs)
        os.makedirs(temp)
        cls.prompts = []

        async def fake_send(client, prompt, timeout=120.0, check_compaction=True, **kw):
            cls.prompts.append(client.persona_name)
            return (PLAN if "wake_up_hour" in prompt else STEP), None

        cls.patches = [
            mock.patch.object(reverie, "fs_storage_runs", runs),
            mock.patch.object(reverie, "fs_storage", runs),
            mock.patch.object(reverie, "fs_temp_storage", temp),
            mock.patch.object(reverie, "SERVE", True),
            mock.patch.object(reverie, "over_budget", lambda: False),
            mock.patch.object(claude_structure, "over_budget", lambda: False),
            mock.patch.object(claude_structure, "ClaudeSDKClient"),
            mock.patch.object(claude_structure.UnifiedPersonaClient, "_send_prompt", fake_send),
            mock.patch.object(emotions, "_store", None),
            mock.patch.object(emotions, "_minds", {}),
            mock.patch.dict(money.OWNERS, {}, clear=True),
        ]
        for p in cls.patches:
            p.start()
        cls.sdk = claude_structure.ClaudeSDKClient
        cls.server = reverie.ReverieServer(BASE10, "n10_smoke")
        # Tests run in name order: keep the as-loaded state for the load test
        cls.loaded_step = cls.server.step
        cls.loaded_owners = dict(money.OWNERS)

    @classmethod
    def tearDownClass(cls):
        for p in reversed(cls.patches):
            p.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_ten_personas_with_owners_and_money(self):
        s = self.server
        self.assertEqual(len(s.personas), 10)
        self.assertEqual(self.loaded_step, 0)
        self.assertEqual(
            self.loaded_owners,
            {
                "Hobbs Cafe": "Isabella Rodriguez",
                "The Rose and Crown Pub": "Arthur Burton",
                "The Willows Market and Pharmacy": "Tom Moreno",
            },
        )
        self.assertEqual(s.personas["Sam Moore"].scratch.money, 4000)
        self.assertEqual(len(set(s.personas_tile.values())), 10)
        self.sdk.assert_not_called()

    def test_steps_move_every_persona_without_claude(self):
        s = self.server
        with mock.patch.object(reverie.cli, "print_error") as err:
            for _ in range(3):
                env = {n: {"x": t[0], "y": t[1]} for n, t in s.personas_tile.items()}
                movements = s._process_step_unlocked({"environment": env})
                self.assertEqual(sorted(movements["persona"]), sorted(s.personas))
        err.assert_not_called()
        self.assertEqual(s.step, 3)
        self.assertEqual(set(self.prompts), set(s.personas))
        self.sdk.assert_not_called()
        s._save_unlocked()
        meta = json.loads(Path(reverie.fs_storage_runs, "n10_smoke", "reverie", "meta.json").read_text())
        self.assertEqual((meta["step"], len(meta["persona_tiles"])), (3, 10))

    def test_switch_from_three_to_ten_through_start(self):
        with mock.patch.object(claude_structure, "BUDGET_USD", 1.0):
            s = reverie.ReverieServer(BASE3, "three_smoke")
            client = s.flask_app.test_client()
            self.assertEqual((len(s.personas), client.get("/status").get_json()["base"]), (3, "3"))
            resp = client.post("/start", json={"base": "10", "budget_usd": 2.5})
            self.assertEqual(resp.status_code, 200)
            self.assertTrue(resp.get_json()["reload"])
            st = client.get("/status").get_json()
            self.assertEqual((st["base"], len(st["personas"]), st["budget_usd"]), ("10", 10, 2.5))
            self.assertTrue(st["sim_code"].startswith(BASE10 + "_"))
            self.assertEqual(money.OWNERS["The Rose and Crown Pub"], "Arthur Burton")
            self.assertEqual(len(s.personas_tile), 10)
            self.assertTrue(Path(reverie.fs_storage_runs, st["sim_code"], "personas", "Sam Moore").is_dir())
        self.sdk.assert_not_called()


# =============================================================================
# Django gate (translator/views.py)
# =============================================================================


def backend_reply(payload, status=200):
    resp = mock.MagicMock()
    resp.status_code = status
    resp.json.return_value = payload
    resp.raise_for_status.return_value = None
    return resp


class DjangoGateTest(unittest.TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.client.cookies["csrftoken"] = TOKEN
        self.post = mock.patch.object(
            views.requests,
            "post",
            return_value=backend_reply(
                {"status": "ok", "started": True, "start_id": SID, "reload": False}
            ),
        ).start()
        self.addCleanup(mock.patch.stopall)

    def api(self, url, body=None, **extra):
        return self.client.post(
            url,
            data=json.dumps(body or {}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=TOKEN,
            **extra,
        )

    def start(self, **body):
        return self.api("/api/start/", body or {"base": "3", "budget_usd": 3})

    def backend_paths(self):
        return [c.args[0].removeprefix(views.BACKEND_URL) for c in self.post.call_args_list]

    def test_no_password_gate_is_left(self):
        for name in ("START_PASSWORD_ENV", "_start_fails", "_same_secret", "_client_ip"):
            self.assertFalse(hasattr(views, name), name)
        page = (FRONTEND / "templates" / "home" / "home.html").read_text()
        self.assertNotIn("password", page)

    def test_start_forwards_only_base_and_budget(self):
        resp = self.api("/api/start/", {"base": "10", "budget_usd": 4, "password": "x", "path": "/etc"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.backend_paths(), ["/start"])
        self.assertEqual(self.post.call_args.kwargs["json"], {"base": "10", "budget_usd": 4})
        self.assertTrue(self.client.session["started"])
        self.assertEqual(self.client.session["start_id"], SID)

    def test_start_forwards_fresh_for_a_new_town(self):
        self.api("/api/start/", {"base": "10", "fresh": True})
        self.assertEqual(self.post.call_args.kwargs["json"], {"base": "10", "budget_usd": None, "fresh": True})

    def test_start_passes_the_reload_flag(self):
        self.post.return_value = backend_reply({"status": "ok", "started": True, "start_id": SID, "reload": True})
        self.assertTrue(self.start().json()["reload"])

    def test_backend_refusal_passes_through_and_does_not_start(self):
        for status, body in (
            (400, {"error": "budget_usd must be a number 0.1..20"}),
            (409, {"status": "conflict", "message": "Yeni sakin seti için sunucuyu yeniden başlat."}),
        ):
            with self.subTest(status=status):
                self.post.return_value = backend_reply(body, status=status)
                resp = self.start()
                self.assertEqual(resp.status_code, status)
                self.assertEqual(resp.json(), body)
                self.assertFalse(self.client.session.get("started"))

    def test_start_needs_csrf_token(self):
        resp = Client(enforce_csrf_checks=True).post(
            "/api/start/", data=json.dumps({"base": "3", "budget_usd": 3}), content_type="application/json"
        )
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(self.backend_paths(), [])

    def test_start_starts_session_and_backend(self):
        self.assertEqual(self.start().status_code, 200)
        self.post.return_value = backend_reply({"status": "ok", "current_step": 4, "queued_movements": 1})
        resp = self.api("/api/simulate/", {"steps": 2})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.backend_paths()[-1], "/simulate")
        self.assertEqual(self.post.call_args.kwargs["headers"], {views.START_ID_HEADER: SID})

        self.post.return_value = backend_reply({"status": "ok", "started": False})
        self.assertEqual(self.api("/api/stop/").status_code, 200)
        self.assertEqual(self.backend_paths()[-1], "/stop")
        self.assertEqual(self.api("/api/simulate/", {"steps": 2}).status_code, 403)

    def test_budget_needs_a_started_session(self):
        resp = self.api("/api/budget/", {"budget_usd": 5})
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["status"], "locked")
        self.assertEqual(self.backend_paths(), [])

    def test_budget_forwards_only_the_number_with_start_id(self):
        self.start()
        self.post.return_value = backend_reply({"status": "ok", "budget_usd": 5, "spent_usd": 0.4})
        resp = self.api("/api/budget/", {"budget_usd": 5, "base": "10"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.backend_paths(), ["/start", "/budget"])
        self.assertEqual(self.post.call_args.kwargs["json"], {"budget_usd": 5})
        self.assertEqual(self.post.call_args.kwargs["headers"], {views.START_ID_HEADER: SID})
        self.post.return_value = backend_reply({"error": "budget_usd must be a number 0.1..20"}, status=400)
        self.assertEqual(self.api("/api/budget/", {"budget_usd": 99}).status_code, 400)

    def test_session_cookie_is_signed_and_http_only(self):
        from django.conf import settings

        self.assertEqual(settings.SESSION_ENGINE, "django.contrib.sessions.backends.signed_cookies")
        self.start()
        cookie = self.client.cookies[settings.SESSION_COOKIE_NAME]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Lax")

    def test_no_session_simulate_stop_save_say_budget_are_403(self):
        for url in ("/api/simulate/", "/api/stop/", "/api/save/", "/api/outside/", "/api/budget/"):
            with self.subTest(url=url):
                resp = self.api(url, {"steps": 2, "type": "say", "name": "A", "text": "x", "budget_usd": 5})
                self.assertEqual(resp.status_code, 403)
                self.assertEqual(resp.json()["status"], "locked")
        self.assertEqual(self.backend_paths(), [])

    def test_started_session_forwards_save_and_say_with_start_id(self):
        self.start()
        self.post.return_value = backend_reply({"status": "queued"})
        self.assertEqual(
            self.api("/api/outside/", {"type": "say", "name": "A", "text": "selam"}).status_code, 200
        )
        self.assertEqual(self.post.call_args.kwargs["headers"], {views.START_ID_HEADER: SID})
        self.post.return_value = backend_reply({"status": "saved", "step": 3})
        self.assertEqual(self.api("/api/save/").status_code, 200)
        self.assertEqual(self.backend_paths()[-2:], ["/outside", "/save"])
        self.assertEqual(self.post.call_args.kwargs["headers"], {views.START_ID_HEADER: SID})

    def test_feed_proxy_passes_after_and_needs_no_start(self):
        body = {"run": "sim", "items": [], "last": 4}
        with mock.patch.object(views.requests, "get", return_value=backend_reply(body)) as get:
            resp = self.client.get("/api/feed/?after=3")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), body)
        self.assertEqual(get.call_args.args[0], f"{views.BACKEND_URL}/feed")
        self.assertEqual(get.call_args.kwargs["params"], {"after": 3})
        self.assertEqual(self.client.get("/api/feed/?after=x").status_code, 400)

    def test_outside_proxy_is_post_only(self):
        self.assertEqual(self.client.get("/api/outside/").status_code, 405)

    def test_backend_rejecting_start_id_locks_the_session(self):
        # Old cookie: the backend restarted or was stopped from another tab
        self.start()
        self.post.return_value = backend_reply({"status": "locked"}, status=403)
        resp = self.api("/api/simulate/", {"steps": 2})
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["status"], "locked")
        self.assertFalse(self.client.session.get("started"))
        calls = len(self.post.call_args_list)
        self.assertEqual(self.api("/api/simulate/", {"steps": 2}).status_code, 403)
        self.assertEqual(len(self.post.call_args_list), calls)

    def test_backend_400_passes_through(self):
        self.start()
        self.post.return_value = backend_reply({"error": "steps must be 1..10"}, status=400)
        self.assertEqual(self.api("/api/simulate/", {"steps": "x"}).status_code, 400)

    def test_start_without_start_id_from_backend_fails_closed(self):
        self.post.return_value = backend_reply({"status": "ok", "started": True})
        self.assertEqual(self.start().status_code, 502)
        self.assertFalse(self.client.session.get("started"))

    def test_session_lasts_twelve_hours(self):
        from django.conf import settings

        self.assertEqual(settings.SESSION_COOKIE_AGE, 12 * 3600)

    def test_home_page_reports_started_only_with_session_and_live_backend(self):
        get = mock.patch.object(views.requests, "get").start()
        get.return_value = backend_reply({"sim_code": "nosuch", "step": 1, "started": True})
        with mock.patch.object(views.os.path, "isdir", return_value=True), mock.patch.object(
            views, "_run_personas", return_value=([], set())
        ), mock.patch.object(views, "_persona_init_pos", return_value=[]):
            self.assertFalse(self.client.get("/simulator_home").context["started"])
            self.start()
            self.assertTrue(self.client.get("/simulator_home").context["started"])
            get.return_value = backend_reply({"sim_code": "nosuch", "step": 1, "started": False})
            self.assertFalse(self.client.get("/simulator_home").context["started"])

    def test_home_page_carries_resident_set_and_budget_ceiling(self):
        get = mock.patch.object(views.requests, "get").start()
        get.return_value = backend_reply(
            {"sim_code": "nosuch", "step": 0, "base": "10", "budget_max_usd": 50}
        )
        with mock.patch.object(views.os.path, "isdir", return_value=True), mock.patch.object(
            views, "_run_personas", return_value=([], set())
        ), mock.patch.object(views, "_persona_init_pos", return_value=[]):
            page = self.client.get("/simulator_home")
        self.assertEqual(page.context["base"], "10")
        self.assertEqual(page.context["budget_max_usd"], 50)
        html = page.content.decode()
        self.assertRegex(html, r'<option value="10" selected')
        self.assertRegex(html, r'id="start-budget"[^>]*max="50"')


class SettingsFromEnvTest(unittest.TestCase):
    """Settings are read at import: check them in a fresh interpreter."""

    def load(self, env):
        code = (
            "import django; django.setup(); from django.conf import settings as s; "
            "import json; print(json.dumps([s.DEBUG, s.ALLOWED_HOSTS, s.CSRF_TRUSTED_ORIGINS, "
            "s.SESSION_COOKIE_SECURE, s.CSRF_COOKIE_SECURE, list(s.SECURE_PROXY_SSL_HEADER)]))"
        )
        base = {k: v for k, v in os.environ.items() if not k.startswith("DJANGO_")}
        base["DJANGO_SETTINGS_MODULE"] = "frontend_server.settings"
        return subprocess.run(
            [sys.executable, "-c", code],
            cwd=FRONTEND,
            env={**base, **env},
            capture_output=True,
            text=True,
        )

    def test_local_defaults(self):
        r = self.load({})
        self.assertEqual(r.returncode, 0, r.stderr)
        debug, hosts, _, secure_session, _, proxy = json.loads(r.stdout)
        self.assertTrue(debug)
        self.assertIn("localhost", hosts)
        self.assertFalse(secure_session)
        self.assertEqual(proxy, ["HTTP_X_FORWARDED_PROTO", "https"])

    def test_prod_without_secret_key_refuses_to_start(self):
        r = self.load({"DJANGO_DEBUG": "0"})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("DJANGO_SECRET_KEY", r.stderr)

    def resolves(self, env, paths):
        code = (
            "import django, json; django.setup(); from django.urls import resolve, Resolver404\n"
            "def ok(p):\n"
            "    try:\n        resolve(p); return True\n"
            "    except Resolver404:\n        return False\n"
            f"print(json.dumps([ok(p) for p in {paths!r}]))"
        )
        base = {k: v for k, v in os.environ.items() if not k.startswith("DJANGO_")}
        base["DJANGO_SETTINGS_MODULE"] = "frontend_server.settings"
        r = subprocess.run(
            [sys.executable, "-c", code], cwd=FRONTEND, env={**base, **env},
            capture_output=True, text=True,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    DEBUG_ONLY = [
        "/admin/",
        "/path_tester/",
        "/path_tester_update/",
        "/replay/sim/1/",
        "/replay_persona_state/sim/1/Isabella_Rodriguez/",
        "/demo/sim/1/2/",
    ]
    PUBLIC = [
        "/", "/simulator_home", "/api/start/", "/api/budget/", "/api/simulate/",
        "/api/status/", "/api/movements/",
    ]

    def test_debug_only_urls_are_gone_without_debug(self):
        prod = {"DJANGO_DEBUG": "0", "DJANGO_SECRET_KEY": "x" * 50}
        self.assertEqual(self.resolves(prod, self.DEBUG_ONLY), [False] * len(self.DEBUG_ONLY))
        self.assertEqual(self.resolves(prod, self.PUBLIC), [True] * len(self.PUBLIC))
        self.assertEqual(self.resolves({}, self.DEBUG_ONLY), [True] * len(self.DEBUG_ONLY))

    def test_settings_from_env(self):
        r = self.load(
            {
                "DJANGO_DEBUG": "0",
                "DJANGO_SECRET_KEY": "x" * 50,
                "DJANGO_ALLOWED_HOSTS": "village.example, other.example",
                "DJANGO_CSRF_TRUSTED_ORIGINS": "https://village.example",
            }
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        debug, hosts, origins, secure_session, secure_csrf, _ = json.loads(r.stdout)
        self.assertFalse(debug)
        self.assertEqual(hosts, ["village.example", "other.example"])
        self.assertEqual(origins, ["https://village.example"])
        self.assertTrue(secure_session and secure_csrf)


class LocalComposeTest(unittest.TestCase):
    """Local only: one compose file, loopback port, web mode by default."""

    def test_no_published_deploy_file(self):
        self.assertFalse((REPO / "docker-compose.prod.yml").exists())

    def test_local_compose_is_loopback_and_web_mode(self):
        compose = (REPO / "docker-compose.yml").read_text()
        ports = [line.strip() for line in compose.splitlines() if line.strip().startswith('- "')]
        self.assertTrue(ports)
        for line in ports:
            self.assertTrue(line.startswith('- "127.0.0.1:'), line)
        self.assertIn("CLAUDEVILLE_SERVE=${CLAUDEVILLE_SERVE:-1}", compose)
        self.assertIn("CLAUDEVILLE_BUDGET_MAX_USD", compose)

    def test_dockerignore_keeps_secrets_out_of_image(self):
        ignored = (REPO / ".dockerignore").read_text().split()
        for path in (".git", ".env", ".wt"):
            self.assertIn(path, ignored)


if __name__ == "__main__":
    unittest.main()
