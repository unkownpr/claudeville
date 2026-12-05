"""WP05: the step loop's correctness. A failed model call is harmless (action, visitor's
lines, notes and arrival line stay), a lost day plan is asked again (day_plan_pending), a
resident who fell out of an encounter does not move twice in a step, a broken resident
stops asking for a while, a resident with a visitor waiting starts first. Measured in steps
and calls, never seconds. No real model calls."""

import asyncio
import datetime
import json
import tempfile
import unittest
from unittest import mock

import reverie
from persona import persona as persona_mod
from persona.prompt_template import claude_structure as cs
from tests.fakes import FakeLLM, fail
from tests.test_persona import T0, make_persona
from tests.test_reverie_api import StepPersona, make_step_server
from tests.test_yasam_davranis import quiet_body
from tests.test_yasam_tur30b import MAZE, run_move, stub_world

NAME = "Ayşe Yılmaz"
KEEP = '{"continuing": true}'
PLAN = json.dumps({"wake_up_hour": 7, "daily_goals": ["ekmek"],
                   "schedule": [{"activity": "fırında çalışıyor", "duration_minutes": 1440}]})
STEP = datetime.timedelta(seconds=10)


def eat_inbox(persona, *a, **k):
    """What build_step_prompt does to the visitor's lines: inbox -> heard."""
    s = persona.scratch
    s.player_heard, s.player_inbox = s.player_inbox, []
    return "P"


class Loop(unittest.TestCase):
    def setUp(self):
        for patcher in (
            mock.patch.object(cs, "_spent_usd", 0.0),
            mock.patch.object(cs, "BUDGET_USD", 1000.0),
            mock.patch.object(cs, "DEBUG_VERBOSITY", 0),
            mock.patch.object(cs, "_run_dir", None),
            mock.patch.object(cs, "build_step_prompt", eat_inbox),
            mock.patch.object(cs, "build_day_planning_prompt", lambda p, d: "PLAN"),
            mock.patch.object(cs.UnifiedPersonaClient, "_ensure_initialized",
                              mock.AsyncMock()),
            mock.patch.object(cs.cli, "print_error", lambda *a, **k: None),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        for d in (cs._persona_clients, cs._persona_locks, cs._persona_usage,
                  cs._persona_initialized, cs._session_cost_seen):
            d.clear()
        self.now = T0

    def resident(self):
        p = make_persona(NAME)
        p.a_mem = mock.MagicMock()
        p.unified_client = cs.UnifiedPersonaClient(p)
        s = p.scratch
        s.act_description, s.act_pronunciatio = "fırında ekmek yapıyor", "🍞"
        s.act_address = "the Ville:Bakery:kitchen:oven"
        s.act_start_time, s.act_duration = T0, 600
        stub_world(p)
        p._get_nearby_conversations = lambda personas: []
        return p

    def move(self, p, skip=True):
        """One step, ten seconds on; skip=False lets a new day be seen."""
        self.now += STEP
        if skip:
            return run_move(p, {NAME: p}, self.now)
        with quiet_body(), mock.patch("persona.persona.emotions.feel"), \
                mock.patch("persona.persona.cli"):
            return asyncio.run(p.move(MAZE, {NAME: p}, {NAME: p.scratch.curr_tile},
                                      p.scratch.curr_tile, self.now))

    def next_day(self, p):
        """The next move is the first one of a new day (10:00, the day is not asleep)."""
        p.scratch.curr_time = self.now - datetime.timedelta(days=1)


class FailedStepTest(Loop):
    def test_failed_call_keeps_action_inbox_notes_and_arrival(self):
        p = self.resident()
        p.scratch.player_inbox = [("Ziyaretçi", "Merhaba")]
        p._notes = ["Ekmek bitiyor"]
        p._arrival_context = "You have arrived at the bakery"
        with FakeLLM([fail("timeout")]) as llm:
            *_, desc, called = self.move(p)
        self.assertEqual(len(llm.calls), 1)
        self.assertFalse(called)
        self.assertIn("fırında ekmek yapıyor", desc)
        s = p.scratch
        self.assertEqual(s.act_description, "fırında ekmek yapıyor")
        self.assertEqual(s.player_inbox, [("Ziyaretçi", "Merhaba")])
        self.assertEqual(s.player_heard, [])
        self.assertIsNone(s.player_reply, "an empty answer is no reply to the visitor")
        self.assertEqual(p._notes, ["Ekmek bitiyor"])
        self.assertEqual(p._arrival_context, "You have arrived at the bakery")

    def test_next_step_answers_the_visitor_after_a_failure(self):
        p = self.resident()
        p.scratch.player_inbox = [("Ziyaretçi", "Merhaba")]
        with FakeLLM([fail("api"), json.dumps(
                {"continuing": True, "visitor_reply": "Buyurun!"})]):
            self.move(p)
            self.move(p)
        self.assertEqual(p.scratch.player_reply, "Buyurun!")
        self.assertEqual(p.scratch.player_inbox, [])


class DayPlanTest(Loop):
    def test_failed_plan_call_is_asked_again_next_step(self):
        p = self.resident()
        self.next_day(p)
        # R1: a move whose plan call failed asks no step call (no second timeout)
        with FakeLLM([fail("timeout"), PLAN, KEEP]) as llm:
            self.move(p, skip=False)
            self.assertEqual(p.scratch.day_plan_pending, {"kind": "New day", "tries": 1})
            self.move(p)
        self.assertEqual([k for _, k, _ in llm.calls], ["plan", "plan", "step"])
        self.assertIsNone(getattr(p.scratch, "day_plan_pending", None))
        self.assertEqual(p.scratch.daily_req, ["ekmek"])

    def test_plan_is_given_up_after_three_tries(self):
        p = self.resident()
        self.next_day(p)
        with FakeLLM(respond=lambda pr, kind, sc: fail("timeout") if kind == "plan" else KEEP) \
                as llm:
            self.move(p, skip=False)
            for _ in range(4):
                self.move(p)
        self.assertEqual([k for _, k, _ in llm.calls].count("plan"), persona_mod.PLAN_TRIES)
        self.assertIsNone(getattr(p.scratch, "day_plan_pending", None))

    def test_plan_survives_a_midnight_step_that_raises(self):
        p = self.resident()
        self.next_day(p)
        boom = mock.AsyncMock(side_effect=RuntimeError("boom"))
        with mock.patch.object(p, "_handle_new_day", boom), self.assertRaises(RuntimeError):
            self.move(p, skip=False)
        self.assertEqual(p.scratch.day_plan_pending["kind"], "New day")
        with FakeLLM([PLAN, KEEP]) as llm:
            self.move(p)  # the clock moved on: no new day is seen, the pending plan runs
        self.assertEqual([k for _, k, _ in llm.calls], ["plan", "step"])
        self.assertIsNone(getattr(p.scratch, "day_plan_pending", None))

    def test_pending_plan_is_not_skipped_past(self):
        p = self.resident()
        p.scratch.day_plan_pending = {"kind": "New day", "tries": 1}
        asked = mock.Mock(return_value=None)
        p._should_skip_llm_call = asked
        with FakeLLM([PLAN, KEEP]):
            self.move(p, skip=False)
        self.assertTrue(asked.call_args.args[0], "a pending plan forbids the skip")


class StreakTest(Loop):
    def calls_over(self, replies, moves):
        p = self.resident()
        with FakeLLM(replies) as llm:
            counts = []
            for _ in range(moves):
                self.move(p)
                counts.append(len(llm.calls))
        return counts

    def test_three_failures_in_a_row_silence_five_steps(self):
        p = self.resident()
        seen = []
        with FakeLLM(respond=lambda *a: fail("transport")) as llm:
            for _ in range(10):
                *_, desc, called = self.move(p)
                seen.append((len(llm.calls), called))
                self.assertIn("fırında ekmek yapıyor", desc)
        calls = [c for c, _ in seen]
        self.assertEqual(calls, [1, 2, 3] + [3] * persona_mod.COOLDOWN_STEPS + [4, 5])
        self.assertFalse(any(called for _, called in seen))

    def test_a_success_resets_the_streak(self):
        counts = self.calls_over([fail("api"), fail("api"), KEEP, fail("api"), fail("api"), KEEP], 6)
        self.assertEqual(counts, [1, 2, 3, 4, 5, 6])


def encounter_server(personas, pairs=()):
    server = make_step_server(personas)
    server._detect_new_encounters = lambda: list(pairs)
    server._give_the_floor = server._feel_after_talk = lambda: None
    return server


def run_server_step(testcase, server):
    env = {n: {"x": t[0], "y": t[1]} for n, t in server.personas_tile.items()}
    tmp = tempfile.TemporaryDirectory()
    testcase.addCleanup(tmp.cleanup)
    with mock.patch.object(reverie, "fs_temp_storage", tmp.name), \
            mock.patch.object(reverie.emotions, "mood", return_value="calm"), \
            mock.patch.object(reverie.cli, "print_error"), \
            mock.patch.object(reverie.cli, "print_info"), \
            mock.patch("traceback.print_exc"), mock.patch("traceback.print_exception"):
        return server._process_step_unlocked({"environment": env})


class Counting(StepPersona):
    log = None

    def __init__(self, name, fails_first=False, inbox=None):
        super().__init__(name)
        self.fails_first = fails_first
        self.moves = 0
        self.scratch.player_inbox = inbox or []

    async def move(self, maze, personas, personas_tile, curr_tile, curr_time):
        self.moves += 1
        if self.log is not None:
            self.log.append(self.name)
        if self.fails_first and self.moves == 1:
            raise RuntimeError("model call failed")
        x, y = curr_tile
        return (x + 1, y), "🚶", f"{self.name} walks", True


class EncounterTest(unittest.TestCase):
    def test_failed_initiator_is_not_asked_again_in_the_same_step(self):
        a, b = Counting("A", fails_first=True), Counting("B")
        movements = run_server_step(self, encounter_server([a, b], [("A", "B")]))
        self.assertEqual((a.moves, b.moves), (1, 1))
        self.assertEqual(sorted(movements["persona"]), ["A", "B"])
        self.assertFalse(movements["persona"]["A"]["had_action"])

    def test_failed_second_is_not_asked_again_either(self):
        a, b = Counting("A"), Counting("B", fails_first=True)
        server = encounter_server([a, b], [("A", "B")])
        server.step = 0  # A has the initiative; B is the one asked second
        movements = run_server_step(self, server)
        self.assertEqual((a.moves, b.moves), (1, 1))
        self.assertEqual(sorted(movements["persona"]), ["A", "B"])


class VisitorFirstTest(unittest.TestCase):
    def test_resident_with_a_waiting_visitor_starts_first(self):
        log = []
        people = [Counting("A"), Counting("B"), Counting("C", inbox=[("Z", "Merhaba")]),
                  Counting("D")]
        for p in people:
            p.log = log
        movements = run_server_step(self, encounter_server(people))
        self.assertEqual(log[0], "C")
        self.assertEqual(sorted(log), ["A", "B", "C", "D"])
        self.assertEqual(sorted(movements["persona"]), ["A", "B", "C", "D"])


if __name__ == "__main__":
    unittest.main()
