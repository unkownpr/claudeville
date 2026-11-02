"""Regression tests for villager behaviour bugs seen in a real 8-sim-hour run
(base_the_ville_isabella_maria_klaus_20261102_195923). No real Claude calls."""

import asyncio
import contextlib
import datetime
import io
import os
import tempfile
import unittest
from types import SimpleNamespace as N
from unittest import mock

import reverie
from persona import emotions
from persona.prompt_template import claude_structure as cs
from persona.prompt_template.claude_structure import StepResponse
from tests.test_emotions_money_needs import FreshMinds, praise
from tests.test_persona import T0, Grid, make_persona
from tests.test_reverie_loop import FakePersona, make_server
from tests.test_yasam_olc import yo


def quiet_body():
    """Body/money/urge checks off, so only the walking logic decides."""
    stack = contextlib.ExitStack()
    for target, value in (
        ("persona.persona.needs.update", None),
        ("persona.persona.money.update", None),
        ("persona.persona.needs.urgent", False),
        ("persona.persona.emotions.new_urges", False),
    ):
        stack.enter_context(mock.patch(target, return_value=value))
    return stack


def doing(p, description, address, minutes_ago=2, duration=15):
    s = p.scratch
    s.act_description = description
    s.act_address = address
    s.act_pronunciatio = "🚶"
    s.act_start_time = T0 - datetime.timedelta(minutes=minutes_ago)
    s.act_duration = duration


class Upstairs:
    """Cafe counter at (5, 2) whose north neighbour (5, 1) is the flat above.

    Same shape as the_ville's Hobbs Cafe counter (78..81, 19): (78, 18) and
    (79, 18) belong to Isabella Rodriguez's apartment.
    """

    def __init__(self):
        self.collision_maze = [["0"] * 10 for _ in range(10)]
        self.address_tiles = {
            "w:cafe:kitchen:counter": {(5, 2)},
            "w:cafe:kitchen": {(x, y) for x in range(10) for y in range(2, 10)},
        }

    def access_tile(self, tile):
        x, y = tile
        if y <= 1:
            return {"world": "w", "sector": "flat", "arena": "main room", "game_object": ""}
        obj = "counter" if (x, y) == (5, 2) else ""
        return {"world": "w", "sector": "cafe", "arena": "kitchen", "game_object": obj}


class ArrivalEndsWalkTest(unittest.TestCase):
    """yasam-1: a walk that has arrived must not keep the persona 'walking' on the spot."""

    def walker(self, description):
        p = make_persona("A", (7, 1))
        doing(p, description, "w:cafe:kitchen:coffee machine")
        p.scratch.act_path_set = True  # path was set and has been walked to the end
        p.scratch.planned_path = []
        return p

    def skip(self, p, maze):
        with quiet_body():
            return p._should_skip_llm_call(False, [], [], maze, {"A": p})

    def test_arrived_walk_asks_for_a_new_decision_once(self):
        maze = Grid({(7, 1), (8, 1), (9, 1)})
        p = self.walker("Hobbs Cafe'ye yürüyor, açılışa hazırlanacak")
        self.assertIsNone(self.skip(p, maze))
        # The LLM may still choose to continue; that must not loop every step
        again = self.skip(p, maze)
        self.assertIsNotNone(again)
        self.assertEqual(again[0], (7, 1))

    def test_arrived_activity_just_continues(self):
        maze = Grid({(7, 1), (8, 1), (9, 1)})
        p = self.walker("kahve makinesini ısıtıyor")
        self.assertIsNotNone(self.skip(p, maze))

    def test_arrival_is_told_to_the_persona(self):
        maze = Grid({(7, 1), (8, 1), (9, 1)})
        p = self.walker("cafe'ye doğru yürüyor")
        p.perceive = lambda maze: []
        p._build_perception_strings = lambda maze, nodes: ["You are in kitchen (cafe)"]
        p._get_nearby_personas = lambda maze, personas, tiles: []
        p._build_accessible_locations = lambda maze: ({}, [], {}, {})
        seen = {}

        async def step(**kwargs):
            seen.update(kwargs)
            return StepResponse(continuing=True)

        p.unified_client = N(step=step)
        with quiet_body(), mock.patch("persona.persona.emotions.feel"):
            asyncio.run(p.move(maze, {"A": p}, {}, (7, 1), T0))
        self.assertTrue(any("arrived" in line for line in seen["perceptions"]))


class StandingTileTest(unittest.TestCase):
    """yasam-1b: next to an object means next to it inside its own room."""

    def test_counter_spot_is_in_the_cafe_not_the_flat_above(self):
        maze = Upstairs()
        for _ in range(10):
            p = make_persona("A", (5, 0))
            p.scratch.act_path_set = False
            p.scratch.planned_path = []
            p._resolve_location_to_tile("w:cafe:kitchen:counter", maze, {"A": p})
            end = p.scratch.planned_path[-1]
            self.assertEqual(maze.access_tile(end)["sector"], "cafe", end)

    def test_isabella_reaches_the_real_hobbs_cafe_counter(self):
        from tests.test_world import MAZE

        addr = "the Ville:Hobbs Cafe:cafe:behind the cafe counter"
        p = make_persona("Isabella Rodriguez", (75, 14))  # her flat, upstairs
        p.scratch.act_path_set = False
        p.scratch.planned_path = []
        p._resolve_location_to_tile(addr, MAZE, {p.name: p})
        self.assertTrue(p.scratch.planned_path, "no path from the flat to the counter")
        end = p.scratch.planned_path[-1]
        self.assertEqual(MAZE.access_tile(end)["sector"], "Hobbs Cafe", end)
        # Where she stood in the run, (78, 18), is her flat: not the counter
        self.assertFalse(make_persona("I", (78, 18))._at_destination(addr, MAZE))


class NoSleepwalkTest(unittest.TestCase):
    """yasam-3: an interruption clears the path flags; a sleeper must stay put."""

    def sleeper(self, tile, address):
        p = make_persona("A", tile)
        doing(p, "yatakta uyuyor", address, minutes_ago=60, duration=420)
        p.scratch.act_pronunciatio = "😴"
        p.scratch.act_path_set = False  # cleared by an urge / needs check
        p.scratch.planned_path = []
        return p

    def assert_stays(self, p, maze):
        start = p.scratch.curr_tile
        for _ in range(5):
            with quiet_body():
                result = p._should_skip_llm_call(False, [], [], maze, {"A": p})
            self.assertIsNotNone(result)
            self.assertEqual(result[0], start)

    def test_sleeper_with_unmatched_bed_name_stays_in_the_room(self):
        maze = Grid({(7, 1), (8, 1), (9, 1)})
        self.assert_stays(self.sleeper((8, 1), "w:cafe:kitchen:yatak"), maze)

    def test_persona_next_to_their_object_stays(self):
        maze = Grid({(7, 1), (8, 1), (9, 1)})
        self.assert_stays(self.sleeper((7, 1), "w:cafe:kitchen:coffee machine"), maze)

    def test_interrupted_walk_still_resumes(self):
        maze = Grid({(7, 1), (8, 1), (9, 1)})
        p = self.sleeper((1, 1), "w:cafe:kitchen:coffee machine")
        self.assertTrue(p._should_resume_walking(maze))


class FeelingsFlowTest(FreshMinds):
    """yasam-2: feelings are asked for honestly, logged, and talk reaches limbic."""

    def test_prompt_asks_for_feelings_also_when_continuing(self):
        p = make_persona("A")
        with mock.patch.object(cs, "_get_recent_memories", return_value=""):
            text = cs.build_initial_prompt(p)
        cont = text.split("Example of continuing:")[1].split("```", 2)[1]
        # No ready-made feeling to copy (review of e83e8a4), but it is allowed
        self.assertIn('"feelings": []', cont)
        feel = text.split("=== FEELINGS ===")[1].split("===")[0]
        self.assertIn("also while you are continuing", feel)
        self.assertIn("asleep", feel)
        # Reminded every step too: after a compaction the session forgets the system text
        self.assertIn('"feelings"', cs.build_step_prompt(p, [], [], {}))

    def test_each_feeling_is_logged_next_to_limbic_db(self):
        root = tempfile.mkdtemp()
        emotions.DB_PATH = os.path.join(root, "limbic.db")
        p = make_persona("Maria")
        emotions.feel(p, [praise("Klaus"), "bozuk"], present={"Klaus"})
        with open(os.path.join(root, "feelings.log"), encoding="utf-8") as f:
            lines = f.read().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("Maria", lines[0])
        self.assertIn("bana yardım etti", lines[0])

    def test_in_memory_db_writes_no_log_file(self):
        cwd = os.getcwd()
        os.chdir(tempfile.mkdtemp())
        self.addCleanup(os.chdir, cwd)
        emotions.feel(make_persona("Maria"), [praise("Klaus")], present={"Klaus"})
        self.assertEqual(os.listdir("."), [])

    def test_conversation_updates_both_relationships(self):
        maria, klaus = make_persona("Maria Lopez"), make_persona("Klaus Mueller")
        chat = [["Maria Lopez", "Klaus, selam! Burada mısın?"],
                ["Klaus Mueller", "Selam Maria! Makaleyi bitirmeye çalışıyorum."]]
        for me, other in ((maria, "Klaus Mueller"), (klaus, "Maria Lopez")):
            me.scratch.chatting_with = other
            me.scratch.chat = [list(line) for line in chat]
            me.perceive = lambda maze: []
            me._build_perception_strings = lambda maze, nodes: []
            me._get_nearby_personas = lambda maze, personas, tiles, o=other: [(o, ("is", "talking"), 2)]
            me._should_skip_llm_call = lambda *a: None
            me._build_accessible_locations = lambda maze: ({}, [], {}, {})
            me._process_step_response = lambda *a: (None, None, None)

            async def step(**kwargs):
                return StepResponse(continuing=True)  # no feelings volunteered

            me.unified_client = N(step=step)
            for _ in range(2):  # the same lines heard twice count once
                asyncio.run(me.move(None, {}, {}, me.scratch.curr_tile, T0))
        for me, other in ((maria, "Klaus Mueller"), (klaus, "Maria Lopez")):
            rel = emotions.mind(me).state.relationships.get(other)
            self.assertIsNotNone(rel, f"{me.name} has no relationship with {other}")
            self.assertEqual(rel["interactions"], 1)
            self.assertGreater(rel["affection"], 0)


class StudyIsWorkTest(unittest.TestCase):
    """yasam-4: a student's paid gig words are not their whole working day."""

    def run_for(self, learned, acts):
        t0 = datetime.datetime(2023, 2, 13, 10)
        ser = [(i, t0 + datetime.timedelta(minutes=10 * i), {"act": a, "addr": "w:Oak Hill College:library:desk"})
               for i, a in enumerate(acts)]
        run = N(h=10 / 60, scratch={"Maria": {"learned": learned,
                                              "job": {"words": ["stream", "yayın"]}}})
        return yo._work_score(run, "Maria", ser, 2, 9)

    def test_student_studying_counts_as_work(self):
        acts = ["Kütüphane masasında termodinamik ödevinin entropi sorularını çözüyor"] * 12
        acts += ["mutfakta tost yiyor"] * 12
        score = self.run_for("Maria Lopez is a student at Oak Hill College studying physics", acts)
        self.assertEqual(score, 1.0)

    def test_non_student_studying_is_not_their_job(self):
        acts = ["Kütüphane masasında termodinamik ödevinin entropi sorularını çözüyor"] * 24
        self.assertEqual(self.run_for("Maria Lopez is a cafe owner", acts), 0.0)

    def test_trying_to_sleep_or_eating_before_class_is_not_studying(self):
        acts = ["yatağına girip uyumaya çalışıyor"] * 12
        acts += ["Mutfakta yoğurt yiyip dersten önce kendine gelmeye çalışıyor"] * 12
        score = self.run_for("Maria Lopez is a student at Oak Hill College", acts)
        self.assertEqual(score, 0.0)


class CostPrintTest(unittest.TestCase):
    """yasam-5: every CLI run and exit reports what it cost."""

    def test_run_and_exit_print_spent_usd(self):
        server = make_server([FakePersona("A")])
        server.sim_code, server.fork_sim_code = "run_x", "base_x"
        server.curr_time = reverie.datetime.datetime(2023, 2, 13, 8)
        server.run_steps = lambda n: None
        out = io.StringIO()
        with (
            mock.patch.object(reverie.cli, "get_prompt", side_effect=["run 3", "quit"]),
            mock.patch.object(reverie.cli, "print_simulation_started"),
            mock.patch.object(reverie.cli, "print_sim_info"),
            mock.patch.object(reverie, "spent_usd", return_value=0.4321),
            contextlib.redirect_stdout(out),
        ):
            server.open_server()
        self.assertEqual(out.getvalue().count("$0.4321"), 2, out.getvalue())


if __name__ == "__main__":
    unittest.main()
