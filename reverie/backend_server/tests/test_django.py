"""Regression tests for the Django frontend (translator views); no real backend."""

import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[3]
FRONTEND = REPO / "environment" / "frontend_server"
sys.path.insert(0, str(FRONTEND))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "frontend_server.settings")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402

import requests  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import (  # noqa: E402
    setup_test_environment,
    teardown_test_environment,
)

from translator import views  # noqa: E402

TOKEN = "a" * 32
PERSONA = "Isabella Rodriguez"


def setUpModule():
    setup_test_environment()


def tearDownModule():
    teardown_test_environment()


def backend_reply(payload, status=200):
    resp = mock.MagicMock()
    resp.status_code = status
    resp.json.return_value = payload
    resp.raise_for_status.return_value = None
    return resp


def start_session(client):
    """The visitor pressed Başlat: api/simulate is locked without this."""
    session = client.session
    session["started"] = True
    session.save()
    client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key


def csrf_client():
    client = Client(enforce_csrf_checks=True)
    client.cookies["csrftoken"] = TOKEN
    return client


class InRunDir(unittest.TestCase):
    """Runs each test inside a scratch frontend_server cwd (views use relative paths)."""

    def setUp(self):
        self._old_cwd = os.getcwd()
        self._tmp = tempfile.TemporaryDirectory()
        os.chdir(self._tmp.name)
        os.makedirs("temp_storage")

    def tearDown(self):
        os.chdir(self._old_cwd)
        self._tmp.cleanup()

    def make_run(self, sim_code, tiles=None, env=None):
        run = Path("storage/runs") / sim_code
        (run / "personas" / PERSONA).mkdir(parents=True)
        (run / "environment").mkdir()
        (run / "reverie").mkdir()
        for step, data in (env or {"0": {PERSONA: {"x": 1, "y": 1}}}).items():
            (run / "environment" / f"{step}.json").write_text(json.dumps(data))
        meta = {"step": 7, "persona_names": [PERSONA]}
        if tiles is not None:
            meta["persona_tiles"] = tiles
        (run / "reverie" / "meta.json").write_text(json.dumps(meta))

    def write_stale_temp_files(self, sim_code):
        Path("temp_storage/curr_sim_code.json").write_text(
            json.dumps({"sim_code": sim_code})
        )
        Path("temp_storage/curr_step.json").write_text(json.dumps({"step": 3}))


class CsrfTest(InRunDir):
    """django-1: state-changing endpoints must reject cross-site POSTs."""

    CASES = [
        ("/api/simulate/", '{"steps": 10}'),
        ("/api/outside/", '{"type": "say", "name": "%s", "text": "hi"}' % PERSONA),
        ("/api/save/", ""),
        ("/path_tester_update/", '{"camera": {"x": 1}}'),
    ]

    def test_cross_site_simple_request_is_rejected(self):
        for url, body in self.CASES:
            with self.subTest(url=url), mock.patch.object(views.requests, "post") as post:
                resp = Client(enforce_csrf_checks=True).post(
                    url, data=body, content_type="text/plain"
                )
                self.assertEqual(resp.status_code, 403)
                post.assert_not_called()
        self.assertFalse(Path("temp_storage/path_tester_env.json").exists())

    def test_page_token_lets_same_origin_requests_through(self):
        self.make_run("sim", tiles={PERSONA: [50, 60]})
        client = Client(enforce_csrf_checks=True)
        status = backend_reply({"sim_code": "sim", "step": 7})
        with mock.patch.object(views.requests, "get", return_value=status):
            page = client.get("/simulator_home")
        self.assertEqual(page.status_code, 200)
        self.assertIn("csrftoken", page.cookies)
        token = re.search(r'CSRF_TOKEN = "([^"]+)"', page.content.decode())
        self.assertIsNotNone(token, "home page must expose the CSRF token to JS")
        start_session(client)

        ok = backend_reply({"status": "ok", "current_step": 8, "queued_movements": 1})
        with mock.patch.object(views.requests, "post", return_value=ok) as post:
            resp = client.post(
                "/api/simulate/",
                data='{"steps": 2}',
                content_type="application/json",
                HTTP_X_CSRFTOKEN=token.group(1),
            )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(post.call_args.kwargs["json"], {"steps": 2})

    def test_frontend_sends_token_on_every_post(self):
        templates = FRONTEND / "templates"
        home = "".join(
            (templates / "home" / f).read_text() for f in ("main_script.html", "outside_script.html")
        )
        # +2: the voice block (audio request, settings push), each with the token
        self.assertEqual(home.count("method: 'POST'") + home.count('method: "POST"'), 8)
        self.assertEqual(home.count('"X-CSRFToken": CSRF_TOKEN'), 8)
        outside = (templates / "home" / "outside_script.html").read_text()
        self.assertEqual(outside.count('method: "POST"'), 1)
        self.assertEqual(outside.count('"X-CSRFToken": CSRF_TOKEN'), 1)
        tester = (templates / "path_tester" / "main_script.html").read_text()
        self.assertIn('setRequestHeader("X-CSRFToken"', tester)

    def test_compose_publishes_port_on_loopback_only(self):
        compose = (REPO / "docker-compose.yml").read_text()
        ports = re.findall(r'^\s*-\s*"([^"]*:8000)"\s*$', compose, re.M)
        self.assertEqual(ports, ["127.0.0.1:8000:8000"])


class HomePositionsTest(InRunDir):
    """django-2: personas start at the saved tiles, not at environment/0.json."""

    def get_home(self, sim_code="sim", step=7):
        status = backend_reply({"sim_code": sim_code, "step": step})
        with mock.patch.object(views.requests, "get", return_value=status):
            return Client().get("/simulator_home")

    def test_home_uses_meta_persona_tiles(self):
        self.make_run("sim", tiles={PERSONA: [50, 60]})
        resp = self.get_home()
        self.assertEqual(resp.context["persona_init_pos"], [[PERSONA, 50, 60]])
        self.assertEqual(resp.context["step"], 7)

    def test_replay_uses_meta_persona_tiles(self):
        self.make_run("sim", tiles={PERSONA: [50, 60]})
        resp = Client().get("/replay/sim/7/")
        self.assertEqual(resp.context["persona_init_pos"], [[PERSONA, 50, 60]])

    def test_home_prefers_live_backend_tiles_over_saved_meta(self):
        # meta.json holds the last save; a reload must spawn at the live tile
        self.make_run("sim", tiles={PERSONA: [50, 60]})
        status = backend_reply(
            {"sim_code": "sim", "step": 7, "personas_tile": {PERSONA: [51, 60], "Ghost": [1, 1]}}
        )
        with mock.patch.object(views.requests, "get", return_value=status):
            resp = Client().get("/simulator_home")
        self.assertEqual(resp.context["persona_init_pos"], [[PERSONA, 51, 60]])

    def test_a_running_town_renders_connecting_not_basla(self):
        # someone else's run is going: no Başlat while the page joins it (main_script joinAtLoad)
        self.make_run("sim", tiles={PERSONA: [50, 60]})
        for started, hidden in ((True, True), (False, False)):
            status = backend_reply({"sim_code": "sim", "step": 7, "started": started})
            with self.subTest(started=started), mock.patch.object(views.requests, "get", return_value=status):
                page = Client().get("/simulator_home").content.decode()
                self.assertIn(f"const RUNNING_AT_LOAD = {str(started).lower()};", page)
                self.assertEqual(bool(re.search(r'id="hero-start"[^>]*\bhidden\b', page)), hidden)
                self.assertEqual(bool(re.search(r'id="hero-message"[^>]*>Kasabaya bağlanılıyor…', page)), hidden)

    def test_legacy_run_falls_back_to_newest_environment_file(self):
        env = {"0": {PERSONA: {"x": 1, "y": 1}}, "12": {PERSONA: {"x": 9, "y": 8}}}
        self.make_run("sim", env=env)
        resp = self.get_home()
        self.assertEqual(resp.context["persona_init_pos"], [[PERSONA, 9, 8]])


class HomeLivenessTest(InRunDir):
    """django-3: liveness comes from the backend, not from stale temp files."""

    def test_stale_step_file_with_backend_down_shows_start_page(self):
        self.make_run("sim", tiles={PERSONA: [50, 60]})
        self.write_stale_temp_files("sim")
        down = requests.ConnectionError("refused")
        with mock.patch.object(views.requests, "get", side_effect=down):
            resp = Client().get("/simulator_home")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("home/error_start_backend.html", [t.name for t in resp.templates])

    def test_missing_run_folder_shows_start_page_not_500(self):
        self.write_stale_temp_files("deleted_sim")
        status = backend_reply({"sim_code": "deleted_sim", "step": 3})
        with mock.patch.object(views.requests, "get", return_value=status):
            resp = Client().get("/simulator_home")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("home/error_start_backend.html", [t.name for t in resp.templates])

    def test_live_backend_sim_code_wins_over_stale_files(self):
        self.make_run("live", tiles={PERSONA: [50, 60]})
        self.write_stale_temp_files("old")
        status = backend_reply({"sim_code": "live", "step": 7})
        with mock.patch.object(views.requests, "get", return_value=status) as get:
            resp = Client().get("/simulator_home")
        self.assertEqual(resp.context["sim_code"], "live")
        self.assertEqual(resp.context["step"], 7)
        self.assertTrue(get.call_args.args[0].endswith("/status"))


class SimulateTimeoutTest(InRunDir):
    """django-4: the proxy must outlast a synchronous batch of Claude-backed steps."""

    def test_read_timeout_covers_ten_steps_of_claude_calls(self):
        ok = backend_reply({"status": "ok", "current_step": 8, "queued_movements": 1})
        client = csrf_client()
        start_session(client)
        with mock.patch.object(views.requests, "post", return_value=ok) as post:
            resp = client.post(
                "/api/simulate/",
                data='{"steps": 2}',
                content_type="application/json",
                HTTP_X_CSRFTOKEN=TOKEN,
            )
        self.assertEqual(resp.status_code, 200)
        timeout = post.call_args.kwargs["timeout"]
        read = timeout[1] if isinstance(timeout, tuple) else timeout
        # Flask caps a batch at 10 steps; one Claude call may take 120 s.
        self.assertGreaterEqual(read, 10 * 120)

    def test_frontend_keeps_counters_on_busy_reply(self):
        home = (FRONTEND / "templates" / "home" / "main_script.html").read_text()
        self.assertRegex(home, r"result\.status === 'ok' \|\| result\.status === 'busy'")


if __name__ == "__main__":
    unittest.main()
