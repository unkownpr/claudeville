"""Regression tests for claude_structure session handling and parsing (no real Claude calls)."""

import asyncio
import datetime
import json
import unittest
from types import SimpleNamespace
from unittest import mock

from claude_agent_sdk.types import ResultMessage

from persona.prompt_template import claude_structure as cs

NAME = "Ayşe Yılmaz"


def result_message(text, tokens=1000, cost=None):
    return ResultMessage(
        subtype="success",
        duration_ms=1,
        duration_api_ms=1,
        is_error=False,
        num_turns=1,
        session_id="s",
        total_cost_usd=cost,
        usage={"input_tokens": tokens},
        result=text,
    )


class FakeClient:
    """Stand-in for ClaudeSDKClient with the SDK's single FIFO response stream.

    `script(prompt, n)` returns (tokens, cost) for the n-th answered prompt.
    Prompts in `slow` stall (or raise TimeoutError) the first time they are
    awaited and stay at the head of the stream, like a CLI turn still running.
    """

    def __init__(self, script=None, slow=(), slow_raises=False):
        self.script = script or (lambda prompt, n: (1000, None))
        self.slow = set(slow)
        self.slow_raises = slow_raises
        self.prompts = []
        self.pending = []
        self.answered = 0
        self.disconnected = False

    async def connect(self):
        pass

    async def disconnect(self):
        self.disconnected = True

    async def query(self, prompt):
        self.prompts.append(prompt)
        self.pending.append(prompt)

    async def receive_response(self):
        head = self.pending[0]
        if head in self.slow:
            self.slow.discard(head)
            if self.slow_raises:
                raise asyncio.TimeoutError
            await asyncio.sleep(10)
        self.pending.pop(0)
        tokens, cost = self.script(head, self.answered)
        self.answered += 1
        yield result_message(json.dumps({"continuing": True, "echo": head}), tokens, cost)


class SessionTestBase(unittest.TestCase):
    def setUp(self):
        self.created = []
        self.next_clients = []
        for d in (cs._persona_clients, cs._persona_locks, cs._persona_usage,
                  cs._persona_initialized, cs._session_cost_seen):
            d.clear()
        patches = [
            mock.patch.object(cs, "ClaudeSDKClient", self._make_client),
            mock.patch.object(cs, "_spent_usd", 0.0),
            mock.patch.object(cs, "BUDGET_USD", 1000.0),
            mock.patch.object(cs, "DEBUG_VERBOSITY", 0),
            mock.patch.object(cs.cli, "print_error", lambda *a, **k: None),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.client = cs.UnifiedPersonaClient(SimpleNamespace(name=NAME))

    def _make_client(self, options):
        c = self.next_clients.pop(0) if self.next_clients else FakeClient()
        self.created.append(c)
        return c

    def install(self, fake, initialized=True):
        cs._persona_clients[NAME] = fake
        cs._persona_initialized[NAME] = initialized
        cs._persona_usage[NAME] = {"context_tokens": 0}


class CompactionTest(SessionTestBase):
    def test_threshold_compaction_sends_one_summary(self):
        # Context starts over the 160K limit and grows 600 tokens per call
        fake = FakeClient(lambda p, n: (160_500 + 600 * n, None) if n < 20 else (1000, None))
        self.install(fake)

        text, _ = asyncio.run(self.client._send_prompt("STEP PROMPT"))

        self.assertEqual(json.loads(text)["echo"], "STEP PROMPT")
        summaries = [p for p in fake.prompts if p.startswith("Please create a memory summary")]
        self.assertEqual(len(summaries), 1, f"{len(fake.prompts)} prompts sent")
        self.assertEqual(len(fake.prompts), 2)
        self.assertTrue(fake.disconnected)
        self.assertNotIn(NAME, cs._persona_clients)
        self.assertFalse(cs._persona_initialized[NAME])

    def test_step_over_budget_returns_response_instead_of_raising(self):
        # The step answer itself pushes spend over budget; it must not be discarded
        fake = FakeClient(lambda p, n: (170_000, 1.5))
        self.install(fake)
        with mock.patch.object(cs, "BUDGET_USD", 1.0):
            text, _ = asyncio.run(self.client._send_prompt("STEP PROMPT"))
        self.assertEqual(json.loads(text)["echo"], "STEP PROMPT")


class TimeoutTest(SessionTestBase):
    def test_timeout_does_not_shift_later_answers(self):
        stale = FakeClient(slow={"P1"})
        self.install(stale)

        first = asyncio.run(self.client._send_prompt("P1", timeout=0.05))
        self.assertEqual(first, ("", None))

        text, _ = asyncio.run(self.client._send_prompt("P2"))
        self.assertEqual(json.loads(text)["echo"], "P2")
        self.assertTrue(stale.disconnected)

    def test_step_after_timeout_is_not_retried_and_the_next_step_reinitializes(self):
        # A failed call (last_error) is not asked again in the same step; the dropped
        # session is rebuilt (INIT first) by the next step.
        first = FakeClient(slow={"STEP"}, slow_raises=True)
        self.install(first)
        with mock.patch.object(cs, "build_step_prompt", lambda *a, **k: "STEP"), \
                mock.patch.object(cs, "build_initial_prompt", lambda *a, **k: "INIT"):
            timed_out = asyncio.run(self.client.step([], [], {}, [], {}, {}))
            self.assertEqual(self.client.last_error, "timeout")
            self.assertEqual(first.prompts, ["STEP"])
            self.assertEqual(len(self.created), 0)
            self.assertTrue(timed_out.parse_errors)

            result = asyncio.run(self.client.step([], [], {}, [], {}, {}))

        self.assertEqual(len(self.created), 1)
        fresh = self.created[0]
        self.assertEqual(fresh.prompts[0], "INIT")
        self.assertEqual(len(fresh.prompts), 2)
        self.assertEqual(result.parse_errors, [])
        self.assertIsNone(self.client.last_error)
        self.assertTrue(cs._persona_initialized[NAME])


class CostBaselineTest(SessionTestBase):
    def test_new_session_cost_counts_in_full(self):
        old = FakeClient(lambda p, n: (1000, 0.20))
        self.install(old)
        cs._session_cost_seen[NAME] = 0.15
        asyncio.run(self.client._trigger_compaction())  # summary: session total 0.20
        spent_before = cs.spent_usd()

        self.next_clients.append(FakeClient(lambda p, n: (1000, 0.25)))
        asyncio.run(self.client._send_prompt("NEW SESSION"))

        self.assertAlmostEqual(cs.spent_usd() - spent_before, 0.25)


def parse(payload):
    return cs.parse_step_response(json.dumps(payload), NAME, ["cafe"], {"cafe": ["kitchen"]}, {})


class ParseStepResponseTest(unittest.TestCase):
    def action(self, duration):
        return {"action": {"description": "kahve", "duration_minutes": duration,
                           "location": {"sector": "cafe", "arena": "kitchen", "object": "x"}}}

    def test_quoted_duration_becomes_int(self):
        r = parse(self.action("30"))
        self.assertEqual(r.action.duration_minutes, 30)
        self.assertIsInstance(r.action.duration_minutes, int)

    def test_garbage_duration_falls_back(self):
        for bad in ("yarım saat", None, [1]):
            r = parse(self.action(bad))
            self.assertIsInstance(r.action.duration_minutes, int, bad)

    def test_thought_importance_and_schedule_update_are_ints(self):
        r = parse({"continuing": True,
                   "thoughts": [{"content": "a", "importance": "7"},
                                {"content": "b", "importance": "çok"}],
                   "schedule_update": [["iş", "60"], ["kötü", "x"], ["tek"]]})
        self.assertEqual([t.importance for t in r.thoughts], [7, 5])
        self.assertEqual(r.schedule_update, [("iş", 60)])


class RemainingScheduleTest(unittest.TestCase):
    def test_items_listed_with_start_time(self):
        scratch = SimpleNamespace(
            f_daily_schedule=[["sleeping", 420], ["morning routine", 60],
                              ["have breakfast", 30], ["work", 180]],
            curr_time=datetime.datetime(2023, 2, 13, 7, 30),
        )
        self.assertEqual(
            cs._format_remaining_schedule(scratch).splitlines(),
            ["- 07:00-08:00 morning routine",
             "- 08:00-08:30 have breakfast",
             "- 08:30-11:30 work"],
        )

    def test_times_past_midnight_wrap(self):
        scratch = SimpleNamespace(
            f_daily_schedule=[["day", 1380], ["sleep", 120]],
            curr_time=datetime.datetime(2023, 2, 13, 23, 30),
        )
        self.assertEqual(cs._format_remaining_schedule(scratch), "- 23:00-01:00 sleep")


if __name__ == "__main__":
    unittest.main()
