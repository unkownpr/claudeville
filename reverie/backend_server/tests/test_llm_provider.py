"""CLAUDEVILLE_LLM_PROVIDER=openai: the resident's calls go through llm_openai (HTTP faked)."""

import asyncio
import json
import os
import tempfile
import unittest
from unittest import mock

from persona.prompt_template import claude_structure as cs
from persona.prompt_template import llm_openai as lo
from persona.prompt_template import local_prompt as lp
from tests.test_claude_structure import FakeClient, SessionTestBase
from tests.test_llm_local_prompt import persona as make_persona

STEP_JSON = json.dumps({"continuing": True, "social": {"wants_to_talk": False}})
PLAN_JSON = json.dumps({"wake_up_hour": 7, "daily_goals": ["a"],
                        "schedule": [{"activity": "uyuyor", "duration_minutes": 420},
                                     {"activity": "çalışıyor", "duration_minutes": 1020}]})


def completion(text, finish="stop", pt=11, ct=7):
    return 200, {"choices": [{"message": {"content": text}, "finish_reason": finish}],
                 "usage": {"prompt_tokens": pt, "completion_tokens": ct}}


class ProviderBase(unittest.TestCase):
    def setUp(self):
        for d in (cs._persona_clients, cs._persona_locks, cs._persona_usage,
                  cs._persona_initialized, cs._session_cost_seen):
            d.clear()
        cs.llm_reset()
        for p in (mock.patch.object(cs, "PROVIDER", "openai"),
                  mock.patch.object(cs, "LLM_CTX", 16384),
                  mock.patch.object(cs, "LLM_BASE_URL", "http://fake/v1"),
                  mock.patch.object(cs, "LLM_MODEL", "m"),
                  mock.patch.object(cs, "_run_dir", None),
                  mock.patch.object(cs, "DEBUG_VERBOSITY", 0),
                  mock.patch.object(cs.emotions, "DB_PATH", ":memory:"),
                  mock.patch.object(cs, "build_step_prompt", lambda *a, **k: "STEP-PROMPT"),
                  mock.patch.object(cs, "build_day_planning_prompt", lambda *a, **k: "PLAN-PROMPT"),
                  mock.patch.object(cs.cli, "print_error", lambda *a, **k: None)):
            p.start()
            self.addCleanup(p.stop)
        self.persona = make_persona()
        self.persona.name = "Aylin Demir"
        self.client = cs.UnifiedPersonaClient(self.persona)

    def http(self, *replies):
        fake = mock.Mock(side_effect=list(replies))
        p = mock.patch.object(lo, "_http", fake)
        p.start()
        self.addCleanup(p.stop)
        return fake

    def step(self, sectors=("Çınar Fırın",), nearby=(("Ali Usta", "x", 3),)):
        return asyncio.run(self.client.step([], list(nearby), {}, list(sectors), {}, {}))

    def plan(self):
        return asyncio.run(self.client.plan_day("Monday, February 13, 2023"))

    @staticmethod
    def body(fake, i=0):
        return fake.call_args_list[i].args[2]


class CallShapeTest(ProviderBase):
    def test_step_goes_with_messages_schema_and_max_tokens(self):
        fake = self.http(completion(STEP_JSON))
        result = self.step()
        self.assertEqual(fake.call_count, 1)
        body = self.body(fake)
        self.assertEqual(body["messages"], lp.build_messages(self.persona, "step", "STEP-PROMPT", 16384, 480))
        self.assertEqual(body["max_tokens"], 480)
        self.assertEqual(body["model"], "m")
        schema = body["response_format"]["json_schema"]["schema"]
        self.assertEqual(schema, lp.step_schema(["Çınar Fırın"], ["Ali Usta"], visitor=False))
        self.assertEqual(fake.call_args.args[:2], ("POST", "http://fake/v1/chat/completions"))
        self.assertEqual(result.parse_errors, [])
        self.assertIsNone(self.client.last_error)

    def test_plan_goes_with_plan_schema(self):
        fake = self.http(completion(PLAN_JSON))
        result = self.plan()
        body = self.body(fake)
        self.assertEqual(body["messages"], lp.build_messages(self.persona, "plan", "PLAN-PROMPT", 16384, 1600))
        self.assertEqual(body["max_tokens"], 1600)
        self.assertEqual(body["response_format"]["json_schema"]["schema"], lp.plan_schema())
        self.assertEqual(result.parse_errors, [])

    def test_text_and_diary_are_schemaless(self):
        for kind, tokens in (("text", 200), ("diary", 600)):
            with self.subTest(kind=kind):
                fake = self.http(completion("<think>hmm</think> Düz metin."))
                text, _ = asyncio.run(self.client._send_prompt("P", kind=kind))
                body = self.body(fake)
                self.assertEqual(text, "Düz metin.")  # <think> dropped
                self.assertNotIn("response_format", body)
                self.assertEqual(body["max_tokens"], tokens)
                self.assertEqual(body["messages"], lp.build_messages(self.persona, kind, "P", 16384, tokens))

    def test_dream_uses_text_kind(self):
        import datetime
        self.persona.scratch.curr_time = datetime.datetime(2023, 2, 13, 23, 0)
        fake = self.http(completion("Bir rüya gördüm."))
        with mock.patch.object(cs, "dream_prompt", lambda p: "DREAM"), \
                mock.patch.object(cs, "_dreams_path", lambda: None), \
                mock.patch.object(cs, "print", lambda *a, **k: None, create=True):
            asyncio.run(self.client._dream())
        self.assertEqual(self.body(fake)["max_tokens"], 200)
        self.assertEqual(self.body(fake)["messages"][1]["content"], "DREAM")

    def test_diary_line_reaches_the_memory_block(self):
        self.persona.scratch.diary_yesterday = "Dün fırın doluydu."
        fake = self.http(completion("ok"))
        asyncio.run(self.client._send_prompt("P", kind="text"))
        self.assertIn("Dün fırın doluydu.", self.body(fake)["messages"][0]["content"])

    def test_call_log_has_tokens_for_openai(self):
        self.http(completion(STEP_JSON, pt=40, ct=9))
        with tempfile.TemporaryDirectory() as d, mock.patch.object(cs, "_run_dir", d):
            self.step()
            with open(os.path.join(d, cs.CALL_LOG), encoding="utf-8") as f:
                row = json.loads(f.read().splitlines()[-1])
        self.assertEqual((row["provider"], row["model"], row["ok"]), ("openai", "m", True))
        self.assertEqual((row["in_tokens"], row["out_tokens"], row["kind"]), (40, 9, "step"))


class ContextTest(ProviderBase):
    def test_too_big_prompt_makes_no_http_call(self):
        fake = self.http()
        text, usage = asyncio.run(self.client._send_prompt("x" * 100_000, kind="step"))
        self.assertEqual((text, usage), ("", None))
        self.assertEqual(self.client.last_error, "context")
        fake.assert_not_called()


class RetryTest(ProviderBase):
    def test_unusable_step_answer_retries_once(self):
        fake = self.http(completion("hiç json yok"), completion(STEP_JSON))
        result = self.step()
        self.assertEqual(fake.call_count, 2)
        self.assertEqual(self.body(fake, 1)["max_tokens"], 480)
        self.assertEqual(result.parse_errors, [])

    def test_json_without_action_or_continuing_retries(self):
        fake = self.http(completion('{"thoughts": []}'), completion(STEP_JSON))
        self.step()
        self.assertEqual(fake.call_count, 2)

    def test_still_unusable_stops_after_one_retry(self):
        fake = self.http(completion("yok"), completion("yine yok"))
        result = self.step()
        self.assertEqual(fake.call_count, 2)
        self.assertTrue(result.parse_errors)

    def test_unusable_plan_retries_once(self):
        fake = self.http(completion("yok"), completion(PLAN_JSON))
        self.assertEqual(self.plan().parse_errors, [])
        self.assertEqual(fake.call_count, 2)

    def test_length_doubles_max_tokens(self):
        fake = self.http(completion('{"continuing": tr', finish="length"), completion(STEP_JSON))
        self.step()
        self.assertEqual([self.body(fake, i)["max_tokens"] for i in range(2)], [480, 960])

    def test_length_on_text_doubles_too(self):
        fake = self.http(completion("yarım", finish="length", pt=5, ct=200), completion("tam", pt=6, ct=20))
        text, usage = asyncio.run(self.client._send_prompt("P", kind="text"))
        self.assertEqual(text, "tam")
        self.assertEqual([self.body(fake, i)["max_tokens"] for i in range(2)], [200, 400])
        self.assertEqual(usage, {"in_tokens": 11, "out_tokens": 220})

    def test_style_problems_are_accepted(self):
        fake = self.http(completion(json.dumps({"action": {
            "description": "ben ekmek yapıyorum", "duration_minutes": 30,
            "location": {"sector": "Çınar Fırın", "arena": "a", "object": "o"}, "emoji": "x"}})))
        self.step()
        self.assertEqual(fake.call_count, 1)

    def test_failed_call_is_not_retried(self):
        for error_reply, error in ((OSError("down"), "transport"), ((500, {"error": "x"}), "api")):
            with self.subTest(error=error):
                fake = self.http(error_reply, completion(STEP_JSON))
                self.step()
                self.assertEqual(fake.call_count, 1)
                self.assertEqual(self.client.last_error, error)

    def test_failed_call_on_a_plan_is_not_retried(self):
        fake = self.http((500, {"error": "x"}), completion(PLAN_JSON))
        self.plan()
        self.assertEqual(fake.call_count, 1)


class NoSessionTest(ProviderBase):
    def test_no_init_prompt_no_session_no_compaction(self):
        fake = self.http(completion(STEP_JSON), completion(PLAN_JSON))
        with mock.patch.object(cs, "ClaudeSDKClient", side_effect=AssertionError("SDK client")), \
                mock.patch.object(cs, "build_initial_prompt", side_effect=AssertionError("init")), \
                mock.patch.object(cs.UnifiedPersonaClient, "_trigger_compaction",
                                  side_effect=AssertionError("compaction")), \
                mock.patch.object(cs.UnifiedPersonaClient, "_drop_session",
                                  side_effect=AssertionError("drop")):
            self.step()
            self.plan()
        self.assertEqual(fake.call_count, 2)
        self.assertEqual(cs._persona_clients, {})

    def test_sleep_compaction_is_skipped(self):
        cs._persona_usage[self.client.persona_name] = {"context_tokens": 10**6}
        self.http(completion("rüya"))
        with mock.patch.object(cs, "dream_prompt", lambda p: "D"), \
                mock.patch.object(cs, "_dreams_path", lambda: None), \
                mock.patch.object(cs.UnifiedPersonaClient, "_trigger_compaction",
                                  side_effect=AssertionError("compaction")):
            import datetime
            self.persona.scratch.curr_time = datetime.datetime(2023, 2, 13, 23, 0)
            asyncio.run(self.client.compact_for_sleep())

    def test_no_budget(self):
        with mock.patch.object(cs, "_spent_usd", 10**6), mock.patch.object(cs, "BUDGET_USD", 0.0):
            self.assertFalse(cs.over_budget())
        with mock.patch.object(cs, "PROVIDER", "claude"), \
                mock.patch.object(cs, "_spent_usd", 10**6), mock.patch.object(cs, "BUDGET_USD", 1.0):
            self.assertTrue(cs.over_budget())


class ProbeTest(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.object(cs, "LLM_BASE_URL", "http://fake/v1"),
                  mock.patch.object(cs, "LLM_MODEL", "m"), mock.patch.object(cs, "LLM_CTX", 16384)):
            p.start()
            self.addCleanup(p.stop)

    def server(self, ctx=32768, warm=None):
        def fake(method, url, body, timeout):
            if method == "GET":
                return 200, {"data": [{"id": "m", "context_length": ctx}]}
            return completion(warm if warm is not None else '{"continuing": true}')
        p = mock.patch.object(lo, "_http", fake)
        p.start()
        self.addCleanup(p.stop)

    def test_claude_needs_no_probe(self):
        with mock.patch.object(cs, "PROVIDER", "claude"):
            self.assertEqual(cs.llm_probe(), (True, ""))

    def test_ok(self):
        self.server()
        with mock.patch.object(cs, "PROVIDER", "openai"):
            ok, message = cs.llm_probe()
        self.assertTrue(ok)
        self.assertTrue(message)

    def test_small_context_and_bad_warmup_fail(self):
        with mock.patch.object(cs, "PROVIDER", "openai"):
            self.server(ctx=4096)
            ok, message = cs.llm_probe()
            self.assertFalse(ok)
            self.assertIn("4096", message)
            self.server(warm="json değil")
            self.assertFalse(cs.llm_probe()[0])

    def test_unreachable_server(self):
        with mock.patch.object(cs, "PROVIDER", "openai"), \
                mock.patch.object(lo, "_http", side_effect=OSError("down")):
            ok, message = cs.llm_probe()
        self.assertFalse(ok)
        self.assertTrue(message)


class ClaudePathUnchangedTest(SessionTestBase):
    """provider=claude: the prompt that reaches the SDK is the step prompt, byte for byte."""

    def test_step_prompt_and_answer_unchanged(self):
        cs.llm_reset()
        fake = FakeClient()
        self.install(fake)
        self.client.persona = make_persona()
        for p in (mock.patch.object(cs, "PROVIDER", "claude"),
                  mock.patch.object(cs, "_run_dir", None),
                  mock.patch.object(cs.emotions, "DB_PATH", ":memory:"),
                  mock.patch.object(cs, "build_step_prompt", lambda *a, **k: "STEP-PROMPT é\nline2")):
            p.start()
            self.addCleanup(p.stop)
        with mock.patch.object(lo, "_http", side_effect=AssertionError("http")):
            result = asyncio.run(self.client.step([], [("Ali Usta", "x", 3)], {}, ["S"], {}, {}))
        self.assertEqual(fake.prompts, ["STEP-PROMPT é\nline2"])
        self.assertEqual(result.parse_errors, [])
        self.assertTrue(result.continuing)


if __name__ == "__main__":
    unittest.main()
