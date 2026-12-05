"""FakeLLM: sequenced and scripted answers, injected faults, recorded calls, accounting."""

import asyncio
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from persona.prompt_template import claude_structure as cs
from tests.fakes import FakeLLM, fail

NAME = "Ayşe Yılmaz"


class FakeLLMTest(unittest.TestCase):
    def setUp(self):
        for d in (cs._persona_clients, cs._persona_locks, cs._persona_usage,
                  cs._persona_initialized, cs._session_cost_seen):
            d.clear()
        for p in (mock.patch.object(cs, "_spent_usd", 0.0),
                  mock.patch.object(cs, "BUDGET_USD", 1000.0),
                  mock.patch.object(cs, "DEBUG_VERBOSITY", 0),
                  mock.patch.object(cs, "_run_dir", None),
                  mock.patch.object(cs.emotions, "DB_PATH", ":memory:"),
                  mock.patch.object(cs.cli, "print_error", lambda *a, **k: None)):
            p.start()
            self.addCleanup(p.stop)
        self.client = cs.UnifiedPersonaClient(SimpleNamespace(name=NAME))

    def send(self, prompt="P", **kw):
        return asyncio.run(self.client._send_prompt(prompt, **kw))

    def test_replies_come_in_order_and_calls_are_recorded(self):
        with FakeLLM(["a", "b"]) as llm:
            self.assertEqual(self.send("P1")[0], "a")
            self.assertEqual(self.send("P2", kind="plan", schema={"x": 1})[0], "b")
        self.assertEqual(llm.calls, [("P1", "step", None), ("P2", "plan", {"x": 1})])
        self.assertEqual(llm.personas, [NAME, NAME])

    def test_function_answers_by_prompt(self):
        with FakeLLM(respond=lambda p, k, s: p.upper()) as llm:
            self.assertEqual(self.send("abc")[0], "ABC")
        self.assertEqual(len(llm.calls), 1)

    def test_injected_fault_sets_last_error_and_returns_nothing(self):
        for error in ("timeout", "transport", "api", "context"):
            with FakeLLM([fail(error)]):
                self.assertEqual(self.send(), ("", None))
            self.assertEqual(self.client.last_error, error)

    def test_a_good_call_clears_last_error(self):
        with FakeLLM([fail("api"), "ok"]):
            self.send()
            self.assertEqual(self.client.last_error, "api")
            self.assertEqual(self.send()[0], "ok")
            self.assertIsNone(self.client.last_error)

    def test_accounting_runs_under_the_fake(self):
        with tempfile.TemporaryDirectory() as run:
            cs.set_run_dir(run)
            try:
                with FakeLLM(["fine", fail("timeout")]):
                    self.send("SECRET PROMPT TEXT")
                    self.send("another")
            finally:
                cs.set_run_dir(None)
            stats = cs.llm_stats()
            self.assertEqual((stats["calls"], stats["failed"]), (2, 1))
            with open(os.path.join(run, "llm_calls.jsonl"), encoding="utf-8") as f:
                raw = f.read()
        rows = [json.loads(line) for line in raw.splitlines()]
        self.assertEqual([r["ok"] for r in rows], [True, False])
        self.assertEqual(rows[1]["error"], "timeout")
        self.assertNotIn("SECRET PROMPT TEXT", raw)

    def test_uninstall_restores_the_real_method(self):
        real = cs.UnifiedPersonaClient._call_model
        with FakeLLM(["x"]):
            self.assertIsNot(cs.UnifiedPersonaClient._call_model, real)
        self.assertIs(cs.UnifiedPersonaClient._call_model, real)

    def test_install_uninstall_without_context_manager(self):
        llm = FakeLLM(["x"]).install()
        try:
            self.assertEqual(self.send()[0], "x")
        finally:
            llm.uninstall()


if __name__ == "__main__":
    unittest.main()
