"""The model-call seam: _send_prompt accounting, slots, failures, outage counter."""

import asyncio
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from claude_agent_sdk.types import ResultMessage

from persona import persist
from persona.prompt_template import claude_structure as cs
from tests.fakes import FakeLLM, fail
from tests.test_claude_structure import FakeClient, SessionTestBase

NAME = "Ayşe Yılmaz"
STEP_OK = json.dumps({"continuing": True})
PLAN_OK = json.dumps({"wake_up_hour": 7, "daily_goals": ["a"],
                      "schedule": [{"activity": "uyuyor", "duration_minutes": 420},
                                   {"activity": "çalışıyor", "duration_minutes": 600}]})
SUMMARY_START = "Please create a memory summary"


class SeamBase(unittest.TestCase):
    def setUp(self):
        for d in (cs._persona_clients, cs._persona_locks, cs._persona_usage,
                  cs._persona_initialized, cs._session_cost_seen):
            d.clear()
        cs.llm_reset()
        for p in (mock.patch.object(cs, "_spent_usd", 0.0),
                  mock.patch.object(cs, "BUDGET_USD", 1000.0),
                  mock.patch.object(cs, "DEBUG_VERBOSITY", 0),
                  mock.patch.object(cs, "_run_dir", None),
                  mock.patch.object(cs.emotions, "DB_PATH", ":memory:"),
                  mock.patch.object(cs, "build_step_prompt", lambda *a, **k: "STEP"),
                  mock.patch.object(cs, "build_day_planning_prompt", lambda *a, **k: "PLAN"),
                  mock.patch.object(cs.cli, "print_error", lambda *a, **k: None)):
            p.start()
            self.addCleanup(p.stop)
        self.client = cs.UnifiedPersonaClient(SimpleNamespace(name=NAME))
        self.client._ensure_initialized = mock.AsyncMock()

    def env(self, **values):
        p = mock.patch.dict(os.environ, values)
        p.start()
        self.addCleanup(p.stop)

    def step(self):
        return asyncio.run(self.client.step([], [], {}, [], {}, {}))

    def plan(self):
        return asyncio.run(self.client.plan_day("Monday, February 13, 2023"))


class FailureTest(SeamBase):
    def test_every_fault_sets_last_error_and_the_step_is_not_retried(self):
        for error in ("timeout", "transport", "api", "context"):
            with self.subTest(error=error), FakeLLM([fail(error), STEP_OK]) as llm:
                result = self.step()
                self.assertEqual(self.client.last_error, error)
                self.assertEqual(len(llm.calls), 1)
                self.assertTrue(result.parse_errors)

    def test_every_fault_and_the_day_plan_is_not_retried(self):
        for error in ("timeout", "transport", "api", "context"):
            with self.subTest(error=error), FakeLLM([fail(error), PLAN_OK]) as llm:
                self.plan()
                self.assertEqual(self.client.last_error, error)
                self.assertEqual(len(llm.calls), 1)

    def test_a_real_parse_error_is_still_retried_once(self):
        with FakeLLM(["no json at all", STEP_OK]) as llm:
            result = self.step()
        self.assertEqual(len(llm.calls), 2)
        self.assertEqual(result.parse_errors, [])
        self.assertIsNone(self.client.last_error)

    def test_a_broken_plan_is_still_retried_once(self):
        with FakeLLM(["no json at all", PLAN_OK]) as llm:
            result = self.plan()
        self.assertEqual(len(llm.calls), 2)
        self.assertEqual(result.parse_errors, [])

    def test_kinds_reach_the_model(self):
        with FakeLLM([STEP_OK]) as llm:
            self.step()
        with FakeLLM([PLAN_OK]) as llm2:
            self.plan()
        self.assertEqual(llm.calls[0][1], "step")
        self.assertEqual(llm2.calls[0][1], "plan")

    def test_max_tokens_table(self):
        self.assertEqual(cs.MAX_TOKENS, {"step": 480, "plan": 1600, "text": 200, "diary": 600})

    def test_openai_provider_failure_is_a_transport_error(self):
        # WP13 built the openai call path (tests/test_llm_provider.py); here only the seam
        from persona.prompt_template import llm_openai
        from tests.test_llm_local_prompt import persona as full_persona

        self.client.persona = full_persona()
        with mock.patch.object(cs, "PROVIDER", "openai"), \
                mock.patch.object(llm_openai, "_http", side_effect=OSError("down")):
            self.assertEqual(asyncio.run(self.client._send_prompt("P")), ("", None))
            self.assertEqual(self.client.last_error, "transport")
            self.assertEqual(cs.llm_stats()["provider"], "openai")


class OutageCounterTest(SeamBase):
    def test_llm_down_after_five_timeouts_and_a_success_clears_it(self):
        with FakeLLM(respond=lambda p, k, s: fail("timeout")):
            for _ in range(4):
                asyncio.run(self.client._send_prompt("P"))
                self.assertFalse(cs.llm_down())
            asyncio.run(self.client._send_prompt("P"))
            self.assertTrue(cs.llm_down())
            self.assertTrue(cs.llm_stats()["down"])
        with FakeLLM(["fine"]):
            asyncio.run(self.client._send_prompt("P"))
        self.assertFalse(cs.llm_down())

    def test_transport_counts_and_a_success_in_between_resets(self):
        replies = [fail("transport")] * 4 + ["ok"] + [fail("transport")] * 4
        with FakeLLM(replies):
            for _ in replies:
                asyncio.run(self.client._send_prompt("P"))
        self.assertFalse(cs.llm_down())

    def test_stats_and_reset(self):
        with FakeLLM(["a", fail("api")]):
            asyncio.run(self.client._send_prompt("P"))
            asyncio.run(self.client._send_prompt("P"))
        stats = cs.llm_stats()
        self.assertEqual(set(stats), {"provider", "model", "calls", "failed", "waiting",
                                      "down", "last_error", "claude_model", "base_url",
                                      "local_model", "ctx", "concurrency", "concurrency_used", "profiles",
                                      "assignments"})
        self.assertEqual((stats["calls"], stats["failed"], stats["waiting"]), (2, 1, 0))
        self.assertEqual(stats["last_error"], "api")
        cs.llm_reset()
        stats = cs.llm_stats()
        self.assertEqual((stats["calls"], stats["failed"], stats["last_error"]), (0, 0, None))


class CallLogTest(SeamBase):
    def test_one_json_line_per_call_without_the_prompt(self):
        with tempfile.TemporaryDirectory() as run:
            cs.set_run_dir(run)
            self.addCleanup(cs.set_run_dir, None)
            with FakeLLM(["a", fail("timeout")]):
                asyncio.run(self.client._send_prompt("Kimlik 12345678901 gizli", kind="plan"))
                asyncio.run(self.client._send_prompt("ikinci"))
            with open(os.path.join(run, "llm_calls.jsonl"), encoding="utf-8") as f:
                raw = f.read()
        rows = [json.loads(line) for line in raw.splitlines()]
        self.assertEqual(len(rows), 2)
        self.assertEqual(set(rows[0]), {"ts", "persona", "kind", "provider", "profile", "model", "ms",
                                        "ok", "error", "finish", "in_tokens", "out_tokens"})
        self.assertEqual(rows[0]["profile"], "genel")
        self.assertEqual((rows[0]["persona"], rows[0]["kind"], rows[0]["ok"]), (NAME, "plan", True))
        self.assertEqual((rows[0]["in_tokens"], rows[0]["out_tokens"]), (10, 5))
        self.assertEqual((rows[1]["ok"], rows[1]["error"]), (False, "timeout"))
        self.assertNotIn("12345678901", raw)
        self.assertNotIn("ikinci", raw)

    def test_no_run_dir_writes_nothing_and_does_not_fail(self):
        with tempfile.TemporaryDirectory() as cwd:
            old = os.getcwd()
            os.chdir(cwd)
            try:
                with FakeLLM(["a"]):
                    self.assertEqual(asyncio.run(self.client._send_prompt("P"))[0], "a")
                self.assertEqual(os.listdir(cwd), [])
            finally:
                os.chdir(old)

    def test_run_dir_follows_the_limbic_db_when_not_set(self):
        with tempfile.TemporaryDirectory() as run:
            with mock.patch.object(cs.emotions, "DB_PATH", os.path.join(run, "limbic.db")):
                with FakeLLM(["a"]):
                    asyncio.run(self.client._send_prompt("P"))
            self.assertTrue(os.path.exists(os.path.join(run, "llm_calls.jsonl")))


class SlotTest(SeamBase):
    def test_concurrency_limit_is_respected(self):
        self.env(CLAUDEVILLE_LLM_CONCURRENCY="2")

        async def main():
            await asyncio.gather(*(self.client._send_prompt(f"P{i}") for i in range(6)))

        with FakeLLM(respond=lambda p, k, s: "x", delay=0.02) as llm:
            asyncio.run(main())
        self.assertEqual(llm.max_in_flight, 2)
        self.assertEqual(len(llm.calls), 6)

    def test_zero_means_unlimited_and_default_for_claude_is_unlimited(self):
        async def main():
            await asyncio.gather(*(self.client._send_prompt(f"P{i}") for i in range(12)))

        self.env(CLAUDEVILLE_LLM_CONCURRENCY="0")
        with FakeLLM(respond=lambda p, k, s: "x", delay=0.02) as llm:
            asyncio.run(main())
        self.assertEqual(llm.max_in_flight, 12)
        del os.environ["CLAUDEVILLE_LLM_CONCURRENCY"]
        with FakeLLM(respond=lambda p, k, s: "x", delay=0.02) as llm:
            asyncio.run(main())
        # R1: Claude had no limit before the seam; the default stays unlimited (was 8)
        self.assertEqual(llm.max_in_flight, 12)

    def test_waiting_is_counted_and_not_part_of_the_timeout(self):
        self.env(CLAUDEVILLE_LLM_CONCURRENCY="1")
        seen = []

        async def main():
            a = asyncio.create_task(self.client._send_prompt("A", timeout=0.5))
            b = asyncio.create_task(self.client._send_prompt("B", timeout=0.5))
            await asyncio.sleep(0.01)
            seen.append(cs.llm_stats()["waiting"])
            await asyncio.gather(a, b)

        with FakeLLM(respond=lambda p, k, s: "x", delay=0.05) as llm:
            asyncio.run(main())
        self.assertEqual(seen, [1])
        self.assertEqual(llm.timeouts, [0.5, 0.5])
        self.assertEqual(cs.llm_stats()["waiting"], 0)

    def test_compaction_does_not_deadlock_with_one_slot(self):
        self.env(CLAUDEVILLE_LLM_CONCURRENCY="1")
        with FakeLLM(["step answer", "summary"], context_tokens=170_000) as llm:
            text, _ = asyncio.run(asyncio.wait_for(self.client._send_prompt("STEP"), 5))
        self.assertEqual(text, "step answer")
        self.assertEqual(len(llm.calls), 2)
        self.assertTrue(llm.calls[1][0].startswith(SUMMARY_START))

    def test_budget_exceeded_does_not_leak_the_slot(self):
        self.env(CLAUDEVILLE_LLM_CONCURRENCY="1")

        def spend(prompt, kind, schema):
            cs._spent_usd = 5.0  # the first call pushes spend over while B waits
            return "x"

        async def main():
            a = asyncio.create_task(self.client._send_prompt("A"))
            b = asyncio.create_task(self.client._send_prompt("B"))
            await a
            with self.assertRaises(cs.BudgetExceeded):
                await b
            with self.assertRaises(cs.BudgetExceeded):  # checked before taking a slot too
                await self.client._send_prompt("B2")
            cs._spent_usd = 0.0
            return await asyncio.wait_for(self.client._send_prompt("C"), 2)

        with mock.patch.object(cs, "BUDGET_USD", 1.0):
            with FakeLLM(respond=spend, delay=0.02) as llm:
                text, _ = asyncio.run(main())
        self.assertEqual(text, "x")
        self.assertEqual([c[0] for c in llm.calls], ["A", "C"])

    def test_the_semaphore_is_cached_per_loop_and_limit(self):
        self.env(CLAUDEVILLE_LLM_CONCURRENCY="3")

        async def main():
            return cs._slot_semaphore(), cs._slot_semaphore()

        a, b = asyncio.run(main())
        self.assertIs(a, b)
        c, _ = asyncio.run(main())
        self.assertIsNot(a, c)


class ClaudeFaultTest(SessionTestBase):
    """The real Claude path of _call_model, with the SDK client faked."""

    def setUp(self):
        super().setUp()
        cs.llm_reset()
        p = mock.patch.object(cs, "_run_dir", None)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(cs.emotions, "DB_PATH", ":memory:")
        p.start()
        self.addCleanup(p.stop)

    def test_timeout_drops_the_session_and_sets_timeout(self):
        stale = FakeClient(slow={"P1"})
        self.install(stale)
        self.assertEqual(asyncio.run(self.client._send_prompt("P1", timeout=0.05)), ("", None))
        self.assertEqual(self.client.last_error, "timeout")
        self.assertTrue(stale.disconnected)
        self.assertNotIn(NAME, cs._persona_clients)

    def test_other_exception_drops_the_session_and_sets_transport(self):
        class Boom(FakeClient):
            async def receive_response(self):
                raise RuntimeError("pipe closed")
                yield

        broken = Boom()
        self.install(broken)
        self.assertEqual(asyncio.run(self.client._send_prompt("P")), ("", None))
        self.assertEqual(self.client.last_error, "transport")
        self.assertTrue(broken.disconnected)
        self.assertNotIn(NAME, cs._persona_clients)

    def test_connect_timeout_is_a_reply_not_a_raise(self):
        class Never(FakeClient):
            async def connect(self):
                raise asyncio.TimeoutError

        self.next_clients.append(Never())
        self.assertEqual(asyncio.run(self.client._send_prompt("P")), ("", None))
        self.assertEqual(self.client.last_error, "timeout")

    def test_is_error_result_is_api_and_the_text_is_not_an_answer(self):
        class Erroring(FakeClient):
            async def receive_response(self):
                yield ResultMessage(subtype="error_during_execution", duration_ms=1,
                                    duration_api_ms=1, is_error=True, num_turns=1,
                                    session_id="s", total_cost_usd=None,
                                    usage={"input_tokens": 5},
                                    result="API Error: 529 overloaded")

        self.install(Erroring())
        text, _ = asyncio.run(self.client._send_prompt("P"))
        self.assertEqual(text, "")
        self.assertEqual(self.client.last_error, "api")
        self.assertEqual(cs.llm_stats()["failed"], 1)

    def test_a_good_call_leaves_no_error_and_is_counted(self):
        self.install(FakeClient())
        asyncio.run(self.client._send_prompt("P"))
        self.assertIsNone(self.client.last_error)
        self.assertEqual(cs.llm_stats()["calls"], 1)


class PersistKeysTest(unittest.TestCase):
    def test_new_state_keys_are_listed(self):
        for key in ("day_plan_pending", "player_talk", "player_tries", "player_inbox",
                    "diary_pending", "appointments", "promises", "money_ledger", "meals_eaten"):
            self.assertIn(key, persist.STATE_KEYS)
        self.assertEqual(len(persist.STATE_KEYS), len(set(persist.STATE_KEYS)))

    def test_nothing_in_the_list_is_already_saved_by_scratch(self):
        import re
        src = os.path.join(os.path.dirname(__file__), "..", "persona", "memory_structures",
                           "scratch.py")
        with open(src, encoding="utf-8") as f:
            saved = set(re.findall(r'scratch\["(\w+)"\]\s*=', f.read()))
        self.assertEqual(saved & set(persist.STATE_KEYS), set())


if __name__ == "__main__":
    unittest.main()
