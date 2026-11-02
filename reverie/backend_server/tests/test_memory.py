"""Regression tests for memory save/load and recent-memory prompt (no real Claude calls)."""

import datetime
import json
import os
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import reverie
from persona.memory_structures.scratch import Scratch
from persona.prompt_template import claude_structure as cs


class ScratchNoneTimeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "scratch.json")

    def test_save_fresh_scratch_with_no_times(self):
        s = Scratch(self.path)  # file missing -> defaults, both times None
        self.assertIsNone(s.curr_time)
        self.assertIsNone(s.act_start_time)
        s.save(self.path)

        with open(self.path) as f:
            data = json.load(f)
        self.assertIsNone(data["curr_time"])
        self.assertIsNone(data["act_start_time"])
        loaded = Scratch(self.path)
        self.assertIsNone(loaded.curr_time)
        self.assertIsNone(loaded.act_start_time)

    def test_null_act_start_time_keeps_curr_time(self):
        s = Scratch(self.path)
        s.curr_time = datetime.datetime(2023, 2, 13, 9, 30)
        s.save(self.path)

        loaded = Scratch(self.path)
        self.assertEqual(loaded.curr_time, datetime.datetime(2023, 2, 13, 9, 30))
        self.assertIsNone(loaded.act_start_time)


class SaveOrderTest(unittest.TestCase):
    """A persona save failure must not leave meta.json ahead of the personas."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        os.makedirs(f"{self.root}/run_x/reverie")
        self.meta_f = f"{self.root}/run_x/reverie/meta.json"
        with open(self.meta_f, "w") as f:
            json.dump({"step": 0}, f)
        patcher = mock.patch.object(reverie, "fs_storage", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

        server = reverie.ReverieServer.__new__(reverie.ReverieServer)
        server.fork_sim_code = "base_x"
        server.sim_code = "run_x"
        server.start_time = datetime.datetime(2023, 2, 13)
        server.curr_time = datetime.datetime(2023, 2, 13, 8)
        server.sec_per_step = 10
        server.maze = SimpleNamespace(maze_name="the_ville")
        server.step = 5
        server._step_lock = threading.Lock()
        self.server = server

    def test_failed_persona_save_leaves_meta_untouched(self):
        def boom(folder):
            raise AttributeError("'NoneType' object has no attribute 'strftime'")

        self.server.personas = {"A": SimpleNamespace(save=boom)}
        self.server.personas_tile = {"A": (1, 2)}

        with self.assertRaises(AttributeError):
            self.server.save()

        with open(self.meta_f) as f:
            self.assertEqual(json.load(f)["step"], 0)

    def test_successful_save_writes_meta(self):
        saved = []
        self.server.personas = {"A": SimpleNamespace(save=saved.append)}
        self.server.personas_tile = {"A": (1, 2)}

        self.server.save()

        self.assertEqual(len(saved), 1)
        with open(self.meta_f) as f:
            meta = json.load(f)
        self.assertEqual(meta["step"], 5)
        self.assertEqual(meta["persona_tiles"], {"A": [1, 2]})


class RecentChatsTest(unittest.TestCase):
    def test_shows_latest_three_conversations_in_order(self):
        base = datetime.datetime(2023, 2, 13, 9, 0)
        chats = []
        for i in range(5):  # chat i happened at 09:0i
            node = SimpleNamespace(
                created=base + datetime.timedelta(minutes=i),
                filling=[["A", f"line {i}"]],
                object=f"P{i}",
            )
            chats[0:0] = [node]  # AssociativeMemory prepends: newest first
        persona = SimpleNamespace(
            scratch=SimpleNamespace(curr_time=base),
            a_mem=SimpleNamespace(seq_chat=chats, seq_event=[], seq_thought=[]),
        )

        out = cs._get_recent_memories(persona)

        for i in (0, 1):
            self.assertNotIn(f"Conversation with P{i}:", out)
        positions = [out.index(f"Conversation with P{i}:") for i in (2, 3, 4)]
        self.assertEqual(positions, sorted(positions))  # chronological


if __name__ == "__main__":
    unittest.main()
