"""R1: the eight faults the independent review found in waves 0-1. Each test was red
before its fix. No real model calls, no network."""

import asyncio
import json
import os
import unittest
from unittest import mock

from persona import needs
from persona.prompt_template import claude_structure as cs
from persona.prompt_template import llm_openai
from tests.fakes import FakeLLM, fail
from tests.test_adim_dongusu import KEEP, PLAN, Loop
from tests.test_claude_structure import NAME as PNAME
from tests.test_saglayici_sozlesme import SeamBase
from tests.test_turkce_kurallar import bed

COMPOSE = os.path.join(os.path.dirname(__file__), "..", "..", "..", "docker-compose.yml")


class CompactionKeepsTheCallErrorTest(SeamBase):
    def test_failed_summary_call_does_not_fail_the_paid_answer(self):
        with FakeLLM(["step answer", fail("timeout")], context_tokens=170_000) as llm:
            text, _ = asyncio.run(self.client._send_prompt("STEP"))
        self.assertEqual(len(llm.calls), 2, "the compaction ran")
        self.assertEqual(text, "step answer")
        self.assertIsNone(self.client.last_error)

    def test_failed_main_call_keeps_its_error(self):
        with FakeLLM([fail("api")], context_tokens=170_000):
            text, _ = asyncio.run(self.client._send_prompt("STEP"))
        self.assertEqual((text, self.client.last_error), ("", "api"))


class ConcurrencyDefaultTest(SeamBase):
    def test_compose_does_not_force_a_limit(self):
        with open(COMPOSE, encoding="utf-8") as f:
            line = next(x for x in f if "CLAUDEVILLE_LLM_CONCURRENCY" in x)
        self.assertIn("${CLAUDEVILLE_LLM_CONCURRENCY:-}", line)

    def test_empty_value_is_the_provider_default(self):
        self.env(CLAUDEVILLE_LLM_CONCURRENCY="")
        with mock.patch.object(cs, "PROVIDER", "claude"):
            self.assertEqual(cs._concurrency(), 0, "claude: unlimited as before")
        with mock.patch.object(cs, "PROVIDER", "openai"):
            self.assertEqual(cs._concurrency(), 1)  # one MLX-Serve slot (2026-12-08 measurement)

    def test_set_value_wins(self):
        self.env(CLAUDEVILLE_LLM_CONCURRENCY="2")
        with mock.patch.object(cs, "PROVIDER", "claude"):
            self.assertEqual(cs._concurrency(), 2)


class FeelingsShapeTest(unittest.TestCase):
    def parse(self, feelings):
        return cs.parse_step_response(
            json.dumps({"continuing": True, "feelings": feelings}), PNAME, [], {}, {})

    def test_non_list_feelings_are_coerced(self):
        for value in (5, True, "üzgün", {"a": 1}):
            with self.subTest(value=value):
                r = self.parse(value)
                self.assertEqual(r.feelings, [])
                self.assertIn("type:feelings", r.coercions)

    def test_list_is_unchanged(self):
        r = self.parse([{"feeling": "x"}, "junk"])
        self.assertEqual(r.feelings, [{"feeling": "x"}])


class CantSleepTest(unittest.TestCase):
    ASLEEP = ("rahat uyuyabilmek için ışığı söndürüp yatakta uyuyor",
              "dün gece uyumadığı için bitkin, yatağında derin uykuya dalıyor",
              "uykusuz geçen günün ardından yatakta uyuyor")
    AWAKE = ("uykuya dalamıyor", "yatağa giremedi", "uyuyamıyor", "yatağında uyuyamıyor")

    def test_a_sleep_verb_after_the_negation_is_sleep(self):
        for text in self.ASLEEP:
            with self.subTest(text=text):
                self.assertTrue(needs._relieving("fatigue", text))
                self.assertFalse(needs._awake_in_bed(text))

    def test_the_cannot_sleep_cases_stay(self):
        for text in self.AWAKE:
            with self.subTest(text=text):
                self.assertFalse(needs._relieving("fatigue", text))
                self.assertFalse(needs.is_asleep(bed(text), text))


class PlanTheDayTest(Loop):
    def plan_thoughts(self, p):
        return [c for c in p.a_mem.add_thought.call_args_list if "planım" in c.args[5]]

    def test_failed_plans_write_no_memory_and_set_the_default_once(self):
        p = self.resident()
        self.next_day(p)
        with mock.patch.object(p, "_set_default_schedule",
                               wraps=p._set_default_schedule) as default, \
                FakeLLM([fail("timeout"), fail("timeout")]) as llm:
            self.move(p, skip=False)
            self.move(p)
        self.assertEqual(default.call_count, 1)
        self.assertEqual(self.plan_thoughts(p), [])
        self.assertEqual([k for _, k, _ in llm.calls], ["plan", "plan"])

    def test_default_schedule_is_not_reset_by_a_later_failed_try(self):
        p = self.resident()
        self.next_day(p)
        with FakeLLM([fail("timeout"), fail("timeout")]):
            self.move(p, skip=False)
            p.scratch.f_daily_schedule = [["marker", 60]]
            self.move(p)
        self.assertEqual(p.scratch.f_daily_schedule, [["marker", 60]])

    def test_a_failed_plan_call_means_no_step_call_in_that_move(self):
        p = self.resident()
        self.next_day(p)
        with FakeLLM([fail("timeout"), PLAN, KEEP]) as llm:
            *_, called = self.move(p, skip=False)
            self.assertFalse(called)
            self.assertEqual([k for _, k, _ in llm.calls], ["plan"])
            self.move(p)
        self.assertEqual([k for _, k, _ in llm.calls], ["plan", "plan", "step"])
        self.assertEqual(p._llm_fails, 0)

    def test_the_plan_thought_comes_with_the_plan(self):
        p = self.resident()
        self.next_day(p)
        with FakeLLM([fail("timeout"), PLAN, KEEP]):
            self.move(p, skip=False)
            self.move(p)
        self.assertEqual(len(self.plan_thoughts(p)), 1)
        self.assertEqual(p.scratch.daily_req, ["ekmek"])


class EncounterKeptTest(Loop):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(cs, "build_step_prompt",
                                    lambda persona, perceptions, *a, **k: "|".join(perceptions))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_failed_call_offers_the_encounter_again(self):
        p = self.resident()
        p._encounter_context = "You can see Klaus (reading)"
        with FakeLLM([fail("timeout"), KEEP]) as llm:
            self.move(p)
            del p._encounter_context  # what reverie.py does after the move
            self.move(p)
        self.assertIn("You can see Klaus", llm.calls[0][0])
        self.assertIn("You can see Klaus", llm.calls[1][0])

    def test_a_served_encounter_is_not_repeated(self):
        p = self.resident()
        p._encounter_context = "You can see Klaus (reading)"
        with FakeLLM([KEEP, KEEP]) as llm:
            self.move(p)
            del p._encounter_context
            self.move(p)
        self.assertNotIn("You can see Klaus", llm.calls[1][0])


class UsageTokensTest(unittest.TestCase):
    def test_openai_reply_usage_is_counted(self):
        self.assertEqual(cs._usage_tokens({"in_tokens": 11, "out_tokens": 7}), (11, 7))

    def test_claude_and_prompt_completion_shapes_still_count(self):
        self.assertEqual(cs._usage_tokens({"input_tokens": 3, "output_tokens": 2}), (3, 2))
        self.assertEqual(cs._usage_tokens({"prompt_tokens": 4, "completion_tokens": 1}), (4, 1))


class NetworkGuardTest(unittest.TestCase):
    def test_a_stray_network_call_fails_the_test_not_the_reply(self):
        with self.assertRaises(BaseException) as caught:
            llm_openai.chat([], model="m", base_url="http://x/v1", max_tokens=1)
        self.assertNotIsInstance(caught.exception, Exception)


if __name__ == "__main__":
    unittest.main()
