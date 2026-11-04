"""Publish gate: no Claude call before a visitor starts the sim with the password.

Backend (Flask) keeps a process-wide lock; Django checks the password and
keeps a per-visitor session. No real Claude calls, no real backend.
"""

import json
import os
import subprocess
import sys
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
from persona.prompt_template import claude_structure  # noqa: E402
from tests.test_reverie_api import StepPersona, make_step_server  # noqa: E402
from translator import views  # noqa: E402

TOKEN = "b" * 32
PASSWORD = "dogru-parola"
SID = "sid-0123456789abcdef"


def setUpModule():
    setup_test_environment()


def tearDownModule():
    teardown_test_environment()


# =============================================================================
# Backend (reverie.py Flask)
# =============================================================================


class BackendLockTest(unittest.TestCase):
    def setUp(self):
        self.server = make_step_server([StepPersona("A")])
        self.server.sim_code = "sim"
        self.server.personas["A"].scratch.player_inbox = []
        self.server.flask_app = Flask("test")
        self.server._setup_flask_routes()
        self.steps = mock.MagicMock()
        self.server._process_step_unlocked = self.steps
        self.client = self.server.flask_app.test_client()
        patches = [
            mock.patch.object(claude_structure, "ClaudeSDKClient"),
            mock.patch.object(reverie, "over_budget", lambda: False),
            mock.patch.object(reverie.cli, "print_step_start"),
        ]
        self.sdk = patches[0].start()
        for p in patches[1:]:
            p.start()
        for p in patches:
            self.addCleanup(p.stop)

    def start(self):
        body = self.client.post("/start").get_json()
        self.assertTrue(body["started"])
        return body["start_id"]

    def post(self, path, sid=None, **kw):
        headers = {reverie.START_ID_HEADER: sid} if sid is not None else {}
        return self.client.post(path, headers=headers, **kw)

    def sim(self, sid=None, steps=2):
        return self.post("/simulate", sid, json={"steps": steps})

    def test_new_server_is_locked(self):
        self.assertFalse(reverie.ReverieServer.started)
        self.assertFalse(self.client.get("/status").get_json()["started"])

    def test_locked_simulate_runs_no_step_and_no_claude(self):
        resp = self.post("/simulate", json={"steps": 5})
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.get_json()["status"], "locked")
        self.steps.assert_not_called()
        self.sdk.assert_not_called()
        self.assertEqual(self.server.step, 3)

    def test_start_unlocks_and_stop_locks_again(self):
        sid = self.start()
        self.assertTrue(self.client.get("/status").get_json()["started"])
        body = self.sim(sid).get_json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(self.steps.call_count, 2)

        self.assertEqual(self.post("/stop", sid).get_json()["started"], False)
        self.assertEqual(self.sim(sid).status_code, 403)
        self.assertEqual(self.steps.call_count, 2)

    def test_start_id_is_random_and_kept_while_started(self):
        sid = self.start()
        self.assertGreaterEqual(len(sid), 16)
        self.assertEqual(self.start(), sid)  # a second visitor joins the same run
        self.post("/stop", sid)
        self.assertNotEqual(self.start(), sid)

    def test_status_never_reveals_start_id(self):
        sid = self.start()
        self.assertNotIn(sid, self.client.get("/status").get_data(as_text=True))

    def test_stale_or_missing_start_id_is_locked(self):
        sid = self.start()
        for bad in (None, "", sid + "x", "nope"):
            with self.subTest(bad=bad):
                for path in ("/simulate", "/stop", "/save", "/player_say"):
                    resp = self.post(path, bad, json={"steps": 1, "target": "A", "text": "x"})
                    self.assertEqual(resp.status_code, 403, path)
                    self.assertEqual(resp.get_json()["status"], "locked")
        self.steps.assert_not_called()
        self.assertTrue(self.server.started)
        self.assertEqual(self.server.personas["A"].scratch.player_inbox, [])

    def test_start_only_from_loopback(self):
        resp = self.client.post("/start", environ_base={"REMOTE_ADDR": "10.0.0.7"})
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(self.server.started)

    def test_player_say_needs_start_and_keeps_last_five(self):
        sid = self.start()
        for i in range(8):
            resp = self.post("/player_say", sid, json={"target": "A", "text": f"m{i}"})
            self.assertEqual(resp.status_code, 200)
        inbox = self.server.personas["A"].scratch.player_inbox
        self.assertEqual([t for _, t in inbox], ["m3", "m4", "m5", "m6", "m7"])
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


class ServeModeStartupTest(unittest.TestCase):
    def test_serve_mode_does_not_warm_sessions_at_boot(self):
        # Warm-up sends each persona's initial prompt: a Claude call per persona
        # on every container start, before anyone entered the password.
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
        views._start_fails.clear()
        self.client = Client(enforce_csrf_checks=True)
        self.client.cookies["csrftoken"] = TOKEN
        env = mock.patch.dict(os.environ, {"CLAUDEVILLE_START_PASSWORD": PASSWORD})
        env.start()
        self.addCleanup(env.stop)
        self.post = mock.patch.object(
            views.requests,
            "post",
            return_value=backend_reply({"status": "ok", "started": True, "start_id": SID}),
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

    def start(self, password, **extra):
        return self.api("/api/start/", {"password": password}, **extra)

    def backend_paths(self):
        return [c.args[0].removeprefix(views.BACKEND_URL) for c in self.post.call_args_list]

    def test_wrong_password_is_403_and_backend_untouched(self):
        resp = self.start("yanlis")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(self.backend_paths(), [])

    def test_missing_or_empty_env_always_refuses(self):
        for env in ({}, {"CLAUDEVILLE_START_PASSWORD": ""}):
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(self.start("").status_code, 403)
                self.assertEqual(self.start(PASSWORD).status_code, 403)
        self.assertEqual(self.backend_paths(), [])

    def test_start_needs_csrf_token(self):
        resp = Client(enforce_csrf_checks=True).post(
            "/api/start/", data=json.dumps({"password": PASSWORD}), content_type="application/json"
        )
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(self.backend_paths(), [])

    def test_five_wrong_then_429_even_with_right_password(self):
        for _ in range(5):
            self.assertEqual(self.start("yanlis").status_code, 403)
        self.assertEqual(self.start(PASSWORD).status_code, 429)
        self.assertEqual(self.backend_paths(), [])

    def test_limit_is_per_cloudflare_ip(self):
        for _ in range(5):
            self.start("yanlis", HTTP_CF_CONNECTING_IP="1.1.1.1")
        self.assertEqual(self.start("x", HTTP_CF_CONNECTING_IP="1.1.1.1").status_code, 429)
        self.assertEqual(self.start("x", HTTP_CF_CONNECTING_IP="2.2.2.2").status_code, 403)

    def test_forwarded_for_is_ignored(self):
        # A client picks its own X-Forwarded-For: rotating it must not reset the count
        for i in range(5):
            self.start("yanlis", HTTP_X_FORWARDED_FOR=f"9.9.9.{i}")
        self.assertEqual(self.start("x", HTTP_X_FORWARDED_FOR="8.8.8.8").status_code, 429)

    def test_global_limit_stops_ip_rotation(self):
        for i in range(30):
            self.assertEqual(self.start("yanlis", HTTP_CF_CONNECTING_IP=f"10.0.0.{i}").status_code, 403)
        self.assertEqual(self.start(PASSWORD, HTTP_CF_CONNECTING_IP="10.9.9.9").status_code, 429)
        self.assertEqual(self.backend_paths(), [])

    def test_fail_table_drops_expired_keys(self):
        with mock.patch.object(views.time, "monotonic", return_value=1000.0):
            for i in range(20):
                self.start("yanlis", HTTP_CF_CONNECTING_IP=f"10.0.1.{i}")
        self.assertEqual(len(views._start_fails), 20)
        with mock.patch.object(views.time, "monotonic", return_value=1000.0 + 601):
            self.start("yanlis", HTTP_CF_CONNECTING_IP="10.0.2.1")
        self.assertEqual(list(views._start_fails), ["10.0.2.1"])

    def test_fail_table_has_a_hard_key_cap(self):
        with mock.patch.object(views, "START_MAX_FAILS_ALL", 10**6):
            for i in range(views.START_MAX_KEYS + 50):
                self.start("yanlis", HTTP_CF_CONNECTING_IP=f"k{i}")
        self.assertLessEqual(len(views._start_fails), views.START_MAX_KEYS)

    def test_password_compared_as_equal_length_digests(self):
        real = views.hmac.compare_digest
        with mock.patch.object(views.hmac, "compare_digest", side_effect=real) as cmp:
            self.start("kisa")
        a, b = cmp.call_args.args
        self.assertEqual((len(a), len(b)), (32, 32))

    def test_old_failures_expire_after_ten_minutes(self):
        with mock.patch.object(views.time, "monotonic", return_value=1000.0):
            for _ in range(5):
                self.start("yanlis")
        with mock.patch.object(views.time, "monotonic", return_value=1000.0 + 601):
            self.assertEqual(self.start("yanlis").status_code, 403)

    def test_right_password_starts_session_and_backend(self):
        resp = self.start(PASSWORD)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.backend_paths(), ["/start"])
        self.assertTrue(self.client.session["started"])
        self.assertEqual(self.client.session["start_id"], SID)

        self.post.return_value = backend_reply({"status": "ok", "current_step": 4, "queued_movements": 1})
        resp = self.api("/api/simulate/", {"steps": 2})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.backend_paths()[-1], "/simulate")
        self.assertEqual(self.post.call_args.kwargs["headers"], {views.START_ID_HEADER: SID})

        self.post.return_value = backend_reply({"status": "ok", "started": False})
        self.assertEqual(self.api("/api/stop/").status_code, 200)
        self.assertEqual(self.backend_paths()[-1], "/stop")
        self.assertEqual(self.api("/api/simulate/", {"steps": 2}).status_code, 403)

    def test_session_cookie_is_signed_and_http_only(self):
        from django.conf import settings

        self.assertEqual(settings.SESSION_ENGINE, "django.contrib.sessions.backends.signed_cookies")
        self.start(PASSWORD)
        cookie = self.client.cookies[settings.SESSION_COOKIE_NAME]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Lax")

    def test_no_session_simulate_stop_save_say_are_403(self):
        for url in ("/api/simulate/", "/api/stop/", "/api/save/", "/api/player_say/"):
            with self.subTest(url=url):
                resp = self.api(url, {"steps": 2, "target": "A", "text": "x"})
                self.assertEqual(resp.status_code, 403)
                self.assertEqual(resp.json()["status"], "locked")
        self.assertEqual(self.backend_paths(), [])

    def test_started_session_forwards_save_and_say_with_start_id(self):
        self.start(PASSWORD)
        self.post.return_value = backend_reply({"status": "queued"})
        self.assertEqual(self.api("/api/player_say/", {"target": "A", "text": "selam"}).status_code, 200)
        self.assertEqual(self.post.call_args.kwargs["headers"], {views.START_ID_HEADER: SID})
        self.post.return_value = backend_reply({"status": "saved", "step": 3})
        self.assertEqual(self.api("/api/save/").status_code, 200)
        self.assertEqual(self.backend_paths()[-2:], ["/player_say", "/save"])
        self.assertEqual(self.post.call_args.kwargs["headers"], {views.START_ID_HEADER: SID})

    def test_player_say_text_over_500_is_400(self):
        self.start(PASSWORD)
        resp = self.api("/api/player_say/", {"target": "A", "text": "a" * 501})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(self.backend_paths(), ["/start"])
        self.post.return_value = backend_reply({"status": "queued"})
        self.assertEqual(self.api("/api/player_say/", {"target": "A", "text": "a" * 500}).status_code, 200)

    def test_backend_rejecting_start_id_locks_the_session(self):
        # Old cookie: the backend restarted or was stopped by someone else
        self.start(PASSWORD)
        self.post.return_value = backend_reply({"status": "locked"}, status=403)
        resp = self.api("/api/simulate/", {"steps": 2})
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["status"], "locked")
        self.assertFalse(self.client.session.get("started"))
        calls = len(self.post.call_args_list)
        self.assertEqual(self.api("/api/simulate/", {"steps": 2}).status_code, 403)
        self.assertEqual(len(self.post.call_args_list), calls)

    def test_backend_400_passes_through(self):
        self.start(PASSWORD)
        self.post.return_value = backend_reply({"error": "steps must be 1..10"}, status=400)
        self.assertEqual(self.api("/api/simulate/", {"steps": "x"}).status_code, 400)

    def test_start_without_start_id_from_backend_fails_closed(self):
        self.post.return_value = backend_reply({"status": "ok", "started": True})
        self.assertEqual(self.start(PASSWORD).status_code, 502)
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
            self.start(PASSWORD)
            self.assertTrue(self.client.get("/simulator_home").context["started"])
            get.return_value = backend_reply({"sim_code": "nosuch", "step": 1, "started": False})
            self.assertFalse(self.client.get("/simulator_home").context["started"])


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
    PUBLIC = ["/", "/simulator_home", "/api/start/", "/api/simulate/", "/api/status/", "/api/movements/"]

    def test_debug_only_urls_are_gone_in_prod(self):
        prod = {"DJANGO_DEBUG": "0", "DJANGO_SECRET_KEY": "x" * 50}
        self.assertEqual(self.resolves(prod, self.DEBUG_ONLY), [False] * len(self.DEBUG_ONLY))
        self.assertEqual(self.resolves(prod, self.PUBLIC), [True] * len(self.PUBLIC))
        self.assertEqual(self.resolves({}, self.DEBUG_ONLY), [True] * len(self.DEBUG_ONLY))

    def test_prod_settings_from_env(self):
        r = self.load(
            {
                "DJANGO_DEBUG": "0",
                "DJANGO_SECRET_KEY": "x" * 50,
                "DJANGO_ALLOWED_HOSTS": "village.example.com, other.example",
                "DJANGO_CSRF_TRUSTED_ORIGINS": "https://village.example.com",
            }
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        debug, hosts, origins, secure_session, secure_csrf, _ = json.loads(r.stdout)
        self.assertFalse(debug)
        self.assertEqual(hosts, ["village.example.com", "other.example"])
        self.assertEqual(origins, ["https://village.example.com"])
        self.assertTrue(secure_session and secure_csrf)


class ProdFilesTest(unittest.TestCase):
    def test_prod_compose_has_no_published_port_and_no_env_file(self):
        compose = (REPO / "docker-compose.prod.yml").read_text()
        self.assertNotRegex(compose, r"(?m)^\s*ports:")
        self.assertNotIn("env_file", compose)
        self.assertNotRegex(compose, r"(?m)^\s*(stdin_open|tty):")
        self.assertIn("CLAUDEVILLE_SERVE", compose)
        self.assertIn("--insecure", compose)

    def test_dockerignore_keeps_secrets_out_of_image(self):
        ignored = (REPO / ".dockerignore").read_text().split()
        for path in (".git", ".env", ".wt"):
            self.assertIn(path, ignored)


if __name__ == "__main__":
    unittest.main()
