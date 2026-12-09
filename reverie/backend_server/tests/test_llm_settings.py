"""Model settings from the page: /start {"llm": {...}} is checked, applied all or nothing,
shown by /status, read by the call path; Django passes the object on and nothing else.
No real Claude, network or MLX call."""

import asyncio
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "environment" / "frontend_server"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "frontend_server.settings")

import django  # noqa: E402

django.setup()

from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment, teardown_test_environment  # noqa: E402

import reverie  # noqa: E402
from persona.prompt_template import claude_structure  # noqa: E402
from tests import test_kasaba_kablo as kablo  # noqa: E402
from translator import views  # noqa: E402



def setUpModule():
    setup_test_environment()


def tearDownModule():
    teardown_test_environment()


MODULE_VARS = ("PROVIDER", "CLAUDE_MODEL", "LLM_BASE_URL", "LLM_MODEL", "LLM_CTX", "LLM_CONCURRENCY")


def pin_module_vars(case):
    """Put every setting back after the test (the order of tests must not matter)."""
    for name in MODULE_VARS:
        p = mock.patch.object(claude_structure, name, getattr(claude_structure, name))
        p.start()
        case.addCleanup(p.stop)


class CheckLlmTest(unittest.TestCase):
    def test_every_field_has_a_bad_value(self):
        bad = {
            "provider": ["gpt", 1, ["claude"], "Claude"],
            "model": ["Opus", "a b", "-x", "x" * 65, 3, "o/p"],
            "base_url": ["file:///etc/passwd", "javascript:alert(1)", "ftp://h/v1", "http://",
                         "http://u:p@h/v1", "http://u@h/v1", "http://h:99999/v1", "http://h /v1",
                         "http://" + "h" * 200, 7],
            "local_model": ["/x", "a b", "a" * 121, "x;rm"],
            "ctx": [2047, 262145, True, False, 4096.5, "4096", -1],
            "concurrency": [0, 17, True, False, 2.5, "2", -1],
        }
        for field, values in bad.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    out, message = reverie.check_llm({field: value})
                    self.assertEqual(out, {})
                    self.assertTrue(message)

    def test_empty_fields_keep_the_servers_values(self):
        # 2026-12-09: an empty field of the page must not override the server's env value
        for field in ("provider", "model", "base_url", "local_model", "ctx"):
            for value in ("", None):
                with self.subTest(field=field, value=value):
                    self.assertEqual(reverie.check_llm({field: value}), ({}, None))

    def test_not_an_object_is_refused(self):
        for value in ("x", [], 3, None, True):
            with self.subTest(value=value):
                self.assertTrue(reverie.check_llm(value)[1])

    def test_good_values_and_the_edges_pass(self):
        out, message = reverie.check_llm({
            "provider": "openai", "model": "claude-sonnet-4.5", "base_url": "https://host.docker.internal:11234/v1",
            "local_model": "mlx-community/Qwen3.5-9B-4bit", "ctx": 2048, "concurrency": 16})
        self.assertIsNone(message)
        self.assertEqual(out["ctx"], 2048)
        self.assertEqual(out["concurrency"], 16)
        self.assertEqual(reverie.check_llm({"ctx": 262144, "concurrency": 1})[0], {"ctx": 262144, "concurrency": 1})
        self.assertEqual(reverie.check_llm({"concurrency": None})[0], {"concurrency": None})
        self.assertEqual(reverie.check_llm({})[0], {})


class StartLlmTest(kablo.ServerCase):
    def setUp(self):
        super().setUp()
        pin_module_vars(self)
        for name, value in (("PROVIDER", "claude"), ("CLAUDE_MODEL", None), ("LLM_CONCURRENCY", None)):
            p = mock.patch.object(claude_structure, name, value)
            p.start()
            self.addCleanup(p.stop)
        # an untouched run (no step, no open session): the model may change. Other test
        # modules can leave sessions in the module pool, so this does not look at it.
        self.server.step = 0
        p = mock.patch.object(claude_structure, "has_sessions", return_value=False)
        p.start()
        self.addCleanup(p.stop)

    def post(self, llm, **extra):
        return self.client.post("/start", json={"llm": llm, **extra})

    def snapshot(self):
        return {name: getattr(claude_structure, name) for name in MODULE_VARS}

    def status_llm(self):
        return self.client.get("/status").get_json()["llm"]

    def test_valid_body_is_applied_and_status_shows_it(self):
        resp = self.post({
            "provider": "claude", "model": "haiku", "base_url": "http://127.0.0.1:9/v1",
            "local_model": "m/x", "ctx": 8192, "concurrency": 3})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        llm = self.status_llm()
        self.assertEqual(llm["provider"], "claude")
        self.assertEqual(llm["claude_model"], "haiku")
        self.assertEqual(llm["model"], "haiku")
        self.assertEqual(
            (llm["base_url"], llm["local_model"], llm["ctx"], llm["concurrency"]),
            ("http://127.0.0.1:9/v1", "m/x", 8192, 3))
        # null concurrency goes back to the default
        self.assertEqual(self.post({"concurrency": None}).status_code, 200)
        self.assertIsNone(self.status_llm()["concurrency"])

    def test_local_provider_is_probed_with_the_new_values(self):
        seen = {}

        def probe():
            seen.update(url=claude_structure.LLM_BASE_URL, model=claude_structure.LLM_MODEL,
                        ctx=claude_structure.LLM_CTX)
            return True, ""

        with mock.patch.object(claude_structure, "llm_probe", probe):
            resp = self.post({"provider": "openai", "base_url": "http://h:1/v1", "local_model": "q", "ctx": 4096})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(seen, {"url": "http://h:1/v1", "model": "q", "ctx": 4096})
        self.assertEqual(self.status_llm()["provider"], "openai")
        self.assertEqual(self.status_llm()["model"], "q")

    def test_dead_probe_keeps_the_new_values_for_the_next_try(self):
        with mock.patch.object(claude_structure, "llm_probe", return_value=(False, "kapalı")):
            resp = self.post({"provider": "openai", "local_model": "q"})
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(claude_structure.LLM_MODEL, "q")
        self.assertFalse(self.server.started)

    def test_any_bad_field_refuses_the_whole_body_and_changes_nothing(self):
        before = self.snapshot()
        bad = [
            {"provider": "gpt"}, {"model": "Opus"}, {"base_url": "file:///etc/passwd"},
            {"base_url": "javascript:alert(1)"}, {"base_url": "http://u:p@h/v1"},
            {"local_model": "/x"}, {"ctx": 100}, {"ctx": True}, {"concurrency": 99}, {"concurrency": True},
            # a good field next to a bad one: still nothing applied
            {"model": "haiku", "ctx": 1}, {"provider": "openai", "model": "haiku", "concurrency": 0},
            "text", ["x"],
        ]
        for llm in bad:
            with self.subTest(llm=llm):
                resp = self.post(llm)
                self.assertEqual(resp.status_code, 400)
                self.assertTrue(resp.get_json()["message"])
                self.assertEqual(self.snapshot(), before)
                self.assertFalse(self.server.started)
        self.load.assert_not_called()

    def test_bad_llm_is_refused_before_the_probe(self):
        with mock.patch.object(claude_structure, "llm_probe") as probe:
            resp = self.post({"provider": "openai", "ctx": 1})
        self.assertEqual(resp.status_code, 400)
        probe.assert_not_called()

    def test_without_llm_nothing_changes(self):
        before = self.snapshot()
        for body in ({}, {"budget_usd": 2}):
            resp = self.client.post("/start", json=body)
            self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.snapshot(), before)

    def test_stopped_stepped_run_takes_a_provider_or_model_change_and_drops_the_sessions(self):
        self.server.step = 3  # stepped, not running
        self.assertFalse(self.server.started)
        with (
            mock.patch.object(claude_structure, "drop_sessions") as drop,
            mock.patch.object(claude_structure, "llm_probe", return_value=(True, "")),
        ):
            resp = self.post({"model": "haiku"})
            self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
            drop.assert_called_once_with()
            self.assertEqual(self.status_llm()["claude_model"], "haiku")
            self.server.started = False  # Durdur
            resp = self.post({"provider": "openai"})
            self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
            self.assertEqual(drop.call_count, 2)
        self.assertEqual(self.status_llm()["provider"], "openai")
        self.assertEqual(self.server.step, 3)  # the town was not replaced
        self.load.assert_not_called()
        self.assertFalse(self.server._step_lock.locked())

    def test_open_sessions_are_really_closed(self):
        client = mock.MagicMock()
        client.disconnect = mock.AsyncMock()
        pools = (claude_structure._persona_clients, claude_structure._persona_usage,
                 claude_structure._persona_initialized, claude_structure._session_cost_seen)
        claude_structure._persona_clients["X"] = client
        claude_structure._persona_usage["X"] = {"context_tokens": 9, "prompt_chars": 5}
        claude_structure._persona_initialized["X"] = True
        claude_structure._session_cost_seen["X"] = 1.5
        self.addCleanup(lambda: [pool.pop("X", None) for pool in pools])
        self.server.step = 3
        resp = self.post({"model": "haiku"})
        self.assertEqual(resp.status_code, 200)
        client.disconnect.assert_awaited_once()
        self.assertTrue(all("X" not in pool for pool in pools))

    def test_running_town_refuses_a_provider_or_model_change(self):
        self.start()
        before = self.snapshot()
        for llm in ({"model": "haiku"}, {"provider": "openai"}):
            with self.subTest(llm=llm), mock.patch.object(claude_structure, "drop_sessions") as drop:
                for extra in ({}, {"fresh": True}):
                    resp = self.post(llm, **extra)
                    self.assertEqual(resp.status_code, 409)
                    self.assertEqual(
                        resp.get_json()["message"],
                        "Sağlayıcıyı ya da Claude modelini değiştirmek için önce durdur.")
                    self.assertEqual(self.snapshot(), before)
                drop.assert_not_called()

    def test_running_town_still_takes_stateless_changes(self):
        self.start()
        resp = self.post({"ctx": 9000, "concurrency": 2, "local_model": "z"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual((claude_structure.LLM_CTX, claude_structure.LLM_CONCURRENCY), (9000, 2))

    def test_step_in_flight_refuses_the_change_and_applies_nothing(self):
        self.server.step = 3
        before = self.snapshot()
        self.server._step_lock.acquire()
        self.addCleanup(self.server._step_lock.release)
        with mock.patch.object(claude_structure, "drop_sessions") as drop:
            resp = self.post({"model": "haiku", "ctx": 5000})
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.get_json()["message"], "Bir adım sürüyor; biraz sonra tekrar dene.")
        self.assertEqual(self.snapshot(), before)
        drop.assert_not_called()

    def test_stepped_run_still_takes_stateless_changes_and_the_same_model(self):
        self.server.step = 3
        with mock.patch.object(claude_structure, "drop_sessions") as drop:
            resp = self.post({"provider": "claude", "model": claude_structure.llm_settings()["model"],
                              "ctx": 9000, "concurrency": 2, "base_url": "http://h:2/v1", "local_model": "z"})
            self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
            drop.assert_not_called()
        self.assertEqual((claude_structure.LLM_CTX, claude_structure.LLM_CONCURRENCY), (9000, 2))

    def test_new_town_with_a_model_change_takes_the_lock_once_and_applies(self):
        self.server.step = 3
        with mock.patch.object(claude_structure, "drop_sessions") as drop:
            resp = self.post({"model": "haiku"}, fresh=True)
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        drop.assert_called_once_with()
        self.assertEqual(claude_structure.CLAUDE_MODEL, "haiku")
        self.load.assert_called_once()
        self.assertFalse(self.server._step_lock.locked())

    def test_a_refused_new_town_does_not_keep_the_new_model(self):
        self.server.step = 3
        resp = self.post({"ctx": 5000}, base="6")  # stepped, another set, no fresh: refused
        self.assertEqual(resp.status_code, 409)
        self.assertNotEqual(claude_structure.LLM_CTX, 5000)
        self.assertFalse(self.server._step_lock.locked())


class CallPathUsesTheSettingsTest(unittest.TestCase):
    def setUp(self):
        pin_module_vars(self)

    def open_session(self):
        persona = SimpleNamespace(name="Test Sakin")
        self.addCleanup(claude_structure._persona_clients.pop, "Test Sakin", None)
        self.addCleanup(claude_structure._persona_usage.pop, "Test Sakin", None)
        self.addCleanup(claude_structure._persona_initialized.pop, "Test Sakin", None)
        client = mock.MagicMock()
        client.connect = mock.AsyncMock()
        with (
            mock.patch.object(claude_structure, "ClaudeAgentOptions") as options,
            mock.patch.object(claude_structure, "ClaudeSDKClient", return_value=client),
        ):
            asyncio.run(claude_structure.UnifiedPersonaClient(persona)._get_or_create_client())
        return options.call_args.kwargs

    def test_new_session_takes_the_chosen_claude_model(self):
        claude_structure.CLAUDE_MODEL = "haiku"
        kwargs = self.open_session()
        self.assertEqual(kwargs["model"], "haiku")
        self.assertEqual(kwargs["tools"], [])  # still no tool schemas

    def test_env_is_the_default_when_nothing_was_chosen(self):
        claude_structure.CLAUDE_MODEL = None
        with mock.patch.dict(os.environ, {"CLAUDEVILLE_MODEL": "sonnet"}):
            kwargs = self.open_session()
        self.assertEqual(kwargs["model"], "sonnet")

    def test_model_name_follows_the_provider(self):
        claude_structure.PROVIDER = "claude"
        claude_structure.CLAUDE_MODEL = "opus"
        self.assertEqual(claude_structure._model_name(), "opus")
        claude_structure.PROVIDER = "openai"
        claude_structure.LLM_MODEL = "local-m"
        self.assertEqual(claude_structure._model_name(), "local-m")

    def test_chosen_concurrency_beats_the_env_and_none_returns_to_it(self):
        claude_structure.PROVIDER = "claude"
        with mock.patch.dict(os.environ, {"CLAUDEVILLE_LLM_CONCURRENCY": "5"}):
            claude_structure.LLM_CONCURRENCY = 2
            self.assertEqual(claude_structure._concurrency(), 2)
            claude_structure.set_llm(concurrency=None)
            self.assertEqual(claude_structure._concurrency(), 5)

    def test_set_llm_changes_only_what_it_is_given(self):
        claude_structure.set_llm(ctx=3000)
        self.assertEqual(claude_structure.LLM_CTX, 3000)
        before = claude_structure.llm_settings()
        claude_structure.set_llm()
        self.assertEqual(claude_structure.llm_settings(), before)


class DjangoPassesLlmTest(unittest.TestCase):
    def start(self, body):
        reply = mock.Mock(status_code=200)
        reply.json.return_value = {"status": "ok", "start_id": "abc", "reload": False}
        with mock.patch.object(views.requests, "post", return_value=reply) as post:
            resp = Client().post("/api/start/", data=body, content_type="application/json")
        return resp, post.call_args.kwargs["json"]

    def test_llm_object_goes_through_untouched(self):
        llm = {"provider": "openai", "ctx": 4096, "evil": "x"}  # the backend checks the values
        resp, payload = self.start({"base": "6", "budget_usd": 2, "llm": llm})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(payload["llm"], llm)

    def test_nothing_else_is_passed_on(self):
        _, payload = self.start({"base": "6", "budget_usd": 2, "fresh": True, "llm": {"model": "haiku"},
                                 "provider": "openai", "base_url": "http://x", "sim_code": "y"})
        self.assertEqual(set(payload), {"base", "budget_usd", "fresh", "llm"})

    def test_no_llm_or_a_non_object_adds_no_key(self):
        for body in ({"base": "6"}, {"base": "6", "llm": "x"}, {"base": "6", "llm": ["a"]}, {"llm": None}):
            with self.subTest(body=body):
                _, payload = self.start(body)
                self.assertNotIn("llm", payload)

    def test_the_servers_model_notice_reaches_the_page(self):
        reply = mock.Mock(status_code=200)
        reply.json.return_value = {"status": "ok", "start_id": "abc", "reload": False,
                                   "notice": "Seçili model yok", "local_model": "b/x"}
        with mock.patch.object(views.requests, "post", return_value=reply):
            resp = Client().post("/api/start/", data={"llm": {}}, content_type="application/json")
        self.assertEqual((resp.json()["notice"], resp.json()["local_model"]), ("Seçili model yok", "b/x"))

    def test_backend_refusal_reaches_the_page(self):
        reply = mock.Mock(status_code=400)
        reply.json.return_value = {"error": "invalid llm settings", "message": "Model ayarları geçersiz."}
        with mock.patch.object(views.requests, "post", return_value=reply):
            resp = Client().post("/api/start/", data={"llm": {"ctx": 1}}, content_type="application/json")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["message"], "Model ayarları geçersiz.")


if __name__ == "__main__":
    unittest.main()


class StartFallsBackToTheServersModelTest(kablo.ServerCase):
    """2026-12-09: the page remembered a local model the server no longer serves; /start
    failed with "Model bulunamadı" although the server had another model loaded."""

    def setUp(self):
        super().setUp()
        pin_module_vars(self)
        for name, value in (("PROVIDER", "claude"), ("CLAUDE_MODEL", None), ("LLM_CONCURRENCY", None)):
            p = mock.patch.object(claude_structure, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.server.step = 0
        p = mock.patch.object(claude_structure, "has_sessions", return_value=False)
        p.start()
        self.addCleanup(p.stop)

    post = StartLlmTest.post
    status_llm = StartLlmTest.status_llm

    def serve(self, listed):
        def fake(method, url, body, timeout):
            if method == "GET":
                return 200, {"data": [{"id": m, "context_length": 32768} for m in listed]}
            return 200, {"choices": [{"message": {"content": '{"continuing": true}'}, "finish_reason": "stop"}],
                         "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
        p = mock.patch.object(claude_structure.llm_openai, "_http", fake)
        p.start()
        self.addCleanup(p.stop)

    def test_a_model_the_server_does_not_list_runs_on_the_servers_model_and_says_so(self):
        self.serve(["loaded/b"])
        with mock.patch.dict(os.environ, {"CLAUDEVILLE_LLM_MODEL": "loaded/b"}):
            resp = self.post({"provider": "openai", "base_url": "http://h:1/v1", "local_model": "old/a"})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        got = resp.get_json()
        self.assertEqual(got["local_model"], "loaded/b")
        self.assertIn("old/a", got["notice"])
        self.assertIn("loaded/b", got["notice"])
        self.assertEqual(self.status_llm()["local_model"], "loaded/b")
        # the server's model now: no notice the next time
        resp = self.post({"provider": "openai", "local_model": "loaded/b"})
        self.assertNotIn("notice", resp.get_json())

    def test_without_the_env_model_listed_the_first_listed_is_used(self):
        self.serve(["x/1", "x/2"])
        with mock.patch.dict(os.environ, {"CLAUDEVILLE_LLM_MODEL": "gone/z"}):
            resp = self.post({"provider": "openai", "local_model": "old/a"})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        self.assertEqual(claude_structure.LLM_MODEL, "x/1")

    def test_an_empty_server_still_fails_with_the_message(self):
        self.serve([])
        resp = self.post({"provider": "openai", "local_model": "old/a"})
        self.assertEqual(resp.status_code, 503)
        self.assertIn("Model bulunamadı", resp.get_json()["message"])

    def test_null_concurrency_keeps_the_env_value_and_status_shows_it(self):
        with mock.patch.dict(os.environ, {"CLAUDEVILLE_LLM_CONCURRENCY": "8"}):
            resp = self.post({"concurrency": None, "local_model": None, "base_url": ""})
            self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
            llm = self.status_llm()
            self.assertEqual(llm["concurrency_used"], 8)
            self.assertEqual(claude_structure._concurrency(), 8)
