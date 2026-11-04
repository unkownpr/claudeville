"""Regression tests for the reverie HTTP API paths (no real Claude calls)."""

import asyncio
import datetime
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from flask import Flask

import reverie
from persona.persona import Persona
from persona.prompt_template.claude_structure import BudgetExceeded


class StepPersona:
    """Stand-in for Persona inside _process_step_unlocked; can fail its move."""

    def __init__(self, name, fails=False):
        self.name = name
        self.fails = fails
        self.scratch = SimpleNamespace(
            chatting_with=None,
            chat=None,
            act_pronunciatio="😴",
            act_description=f"{name} is sleeping",
            planned_path=[(1, 1)],
            money=12.4,
            player_reply=None,
            get_curr_event_and_desc=lambda: (name, None, None, None),
            get_curr_obj_event_and_desc=lambda: ("obj", None, None, None),
        )

    async def move(self, maze, personas, personas_tile, curr_tile, curr_time):
        if self.fails:
            raise BudgetExceeded("$1.00 of $1.00 spent")
        x, y = curr_tile
        return (x + 1, y), "🚶", f"{self.name} walks", True


def make_step_server(personas):
    server = reverie.ReverieServer.__new__(reverie.ReverieServer)
    server.fork_sim_code = "base_the_ville_isabella_maria_klaus"
    server.personas = {p.name: p for p in personas}
    server.personas_tile = {p.name: (10 + i, 10) for i, p in enumerate(personas)}
    server.step = 3
    server.sec_per_step = 10
    server.curr_time = datetime.datetime(2023, 2, 13, 8)
    server.maze = mock.MagicMock()
    server._game_obj_cleanup = {}
    server.active_conversations = {}
    server._step_lock = threading.Lock()
    server._pending_movements = []
    server._movements_lock = threading.Lock()
    server._detect_new_encounters = lambda: []
    server._synchronize_conversations = lambda: None
    return server


class FailedMoveKeepsPersonaTest(unittest.TestCase):
    def test_failed_persona_gets_stay_in_place_entry(self):
        ok, bad = StepPersona("A"), StepPersona("B", fails=True)
        server = make_step_server([ok, bad])
        env = {
            n: {"x": t[0], "y": t[1]} for n, t in server.personas_tile.items()
        }
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with (
            mock.patch.object(reverie, "fs_temp_storage", tmp.name),
            mock.patch.object(reverie.emotions, "mood", return_value="calm"),
            mock.patch.object(reverie.cli, "print_error"),
            mock.patch("traceback.print_exception"),
        ):
            movements = server._process_step_unlocked({"environment": env})

        # The frontend indexes movements["persona"][name] for every persona
        self.assertEqual(sorted(movements["persona"]), ["A", "B"])
        b = movements["persona"]["B"]
        self.assertEqual(tuple(b["movement"]), (11, 10))  # stays on its tile
        self.assertEqual(b["pronunciatio"], "😴")
        self.assertEqual(b["description"], "B is sleeping")
        self.assertFalse(b["had_action"])
        self.assertEqual(b["money"], 12)
        self.assertEqual(server.personas_tile["B"], (11, 10))
        self.assertEqual(tuple(movements["persona"]["A"]["movement"]), (11, 10))
        self.assertEqual(movements["meta"]["active_personas"], ["A"])
        self.assertIs(server._pending_movements[-1], movements)


class HttpServerStderrTest(unittest.TestCase):
    def test_start_http_server_keeps_process_stderr(self):
        server = reverie.ReverieServer.__new__(reverie.ReverieServer)
        server.flask_app = Flask("test")
        running, release = threading.Event(), threading.Event()
        seen = {}

        def fake_run(**kwargs):
            seen["stderr"] = sys.stderr
            running.set()
            release.wait(timeout=30)

        original = sys.stderr
        server.flask_app.run = fake_run
        with mock.patch.object(reverie.cli, "print_info"):
            server.start_http_server()
        try:
            self.assertTrue(running.wait(timeout=30))
            # While Flask serves, tracebacks from other threads must stay visible
            self.assertIs(sys.stderr, original)
            self.assertIs(seen["stderr"], original)
        finally:
            release.set()
            server.flask_thread.join(timeout=30)
            sys.stderr = original


class VisitorMessageSurvivesFailedStepTest(unittest.TestCase):
    def make_persona(self, step_impl):
        p = Persona.__new__(Persona)
        p.name = "Ayse"
        p.scratch = SimpleNamespace(
            curr_time=datetime.datetime(2023, 2, 13, 8),
            curr_tile=None,
            chatting_with=None,
            chat=None,
            player_inbox=[("Ziyaretçi", "Merhaba")],
            player_heard=[],
            player_reply=None,
        )
        p.perceive = lambda maze: []
        p._build_perception_strings = lambda maze, nodes: []
        p._get_nearby_personas = lambda maze, personas, tiles: []
        p._should_skip_llm_call = lambda *a: None
        p._build_accessible_locations = lambda maze: ({}, [], {}, {})
        p._get_nearby_conversations = lambda personas: []
        p.unified_client = SimpleNamespace(step=step_impl)
        return p

    def move(self, p):
        return asyncio.run(
            p.move(None, {}, {}, (1, 1), datetime.datetime(2023, 2, 13, 8, 0, 10))
        )

    def test_inbox_restored_when_step_raises(self):
        holder = {}

        async def failing_step(**kwargs):
            # build_step_prompt consumes the inbox before the request is sent
            s = holder["p"].scratch
            s.player_heard, s.player_inbox = s.player_inbox, []
            raise BudgetExceeded("$1.00 of $1.00 spent")

        p = holder["p"] = self.make_persona(failing_step)
        with self.assertRaises(BudgetExceeded):
            self.move(p)

        self.assertEqual(p.scratch.player_inbox, [("Ziyaretçi", "Merhaba")])
        self.assertEqual(p.scratch.player_heard, [])
        self.assertIsNone(p.scratch.player_reply)

    def test_new_message_during_failed_step_kept_after_old_one(self):
        holder = {}

        async def failing_step(**kwargs):
            s = holder["p"].scratch
            s.player_heard, s.player_inbox = s.player_inbox, []
            s.player_inbox.append(("Ziyaretçi", "Orada misin?"))  # arrives mid-call
            raise TimeoutError("connect timed out")

        p = holder["p"] = self.make_persona(failing_step)
        with self.assertRaises(TimeoutError):
            self.move(p)

        self.assertEqual(
            p.scratch.player_inbox,
            [("Ziyaretçi", "Merhaba"), ("Ziyaretçi", "Orada misin?")],
        )


if __name__ == "__main__":
    unittest.main()
