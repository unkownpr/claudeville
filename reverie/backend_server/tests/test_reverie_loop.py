"""Regression tests for the reverie step loop (no real Claude calls)."""

import asyncio
import json
import os
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from flask import Flask

import reverie


class FakePersona:
    """Stand-in for Persona: counts move() calls, can greet a target."""

    def __init__(self, name, greets=None):
        self.name = name
        self.greets = greets
        self.move_calls = 0
        self.saved_with_lock = None
        self.scratch = SimpleNamespace(
            chatting_with=None,
            chat=None,
            act_pronunciatio="🙂",
            act_description=f"{name} is idle",
        )

    async def move(self, maze, personas, personas_tile, curr_tile, curr_time):
        self.move_calls += 1
        if self.greets:
            self.scratch.chatting_with = self.greets
            self.scratch.chat = [[self.name, "Merhaba"]]
        x, y = curr_tile
        return (x + 1, y), "🙂", f"{self.name} walks", False


def make_server(personas, tiles=None):
    server = reverie.ReverieServer.__new__(reverie.ReverieServer)
    server.personas = {p.name: p for p in personas}
    server.personas_tile = tiles or {
        p.name: (10 + i, 10) for i, p in enumerate(personas)
    }
    server.step = 0
    server.curr_time = None
    server.maze = None
    server._step_lock = threading.Lock()
    server._pending_movements = []
    server._movements_lock = threading.Lock()
    return server


class SequentialEncounterTest(unittest.TestCase):
    def run_encounters(self, server, pairs):
        with mock.patch.object(reverie.cli, "print_info"):
            return asyncio.run(server._run_sequential_encounters(pairs))

    def test_persona_in_two_pairs_moves_once(self):
        a, b, c = FakePersona("A"), FakePersona("B"), FakePersona("C")
        server = make_server([a, b, c])

        results = self.run_encounters(server, [("A", "B"), ("A", "C")])

        self.assertEqual([a.move_calls, b.move_calls, c.move_calls], [1, 1, 1])
        names = [r[0] for r in results]
        self.assertEqual(sorted(names), ["A", "B", "C"])
        self.assertEqual(len(names), len(set(names)))

    def test_placeholder_persona_is_not_moved_by_a_later_pair(self):
        # A greets B -> B waits this step; B must not move for pair (B, C)
        a, b, c = FakePersona("A", greets="B"), FakePersona("B"), FakePersona("C")
        server = make_server([a, b, c])

        results = self.run_encounters(server, [("A", "B"), ("B", "C")])

        self.assertEqual([a.move_calls, b.move_calls, c.move_calls], [1, 0, 1])
        by_name = {r[0]: r for r in results}
        self.assertEqual(len(results), 3)
        self.assertEqual(by_name["B"][1], server.personas_tile["B"])  # stays put


class SaveLockTest(unittest.TestCase):
    def setUp(self):
        self.p = FakePersona("A")
        self.server = server = make_server([self.p])
        server.fork_sim_code = "base_x"
        server.sim_code = "run_x"
        server.start_time = reverie.datetime.datetime(2023, 2, 13)
        server.curr_time = reverie.datetime.datetime(2023, 2, 13, 8)
        server.sec_per_step = 10
        server.maze = SimpleNamespace(maze_name="the_ville")

        def persona_save(folder):
            self.p.saved_with_lock = server._step_lock.locked()

        self.p.save = persona_save
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        os.makedirs(f"{self.root}/run_x/reverie")
        patcher = mock.patch.object(reverie, "fs_storage", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_save_holds_step_lock(self):
        self.server.save()

        with open(f"{self.root}/run_x/reverie/meta.json") as f:
            self.assertEqual(json.load(f)["step"], 0)
        self.assertTrue(self.p.saved_with_lock)
        self.assertFalse(self.server._step_lock.locked())  # released afterwards

    def test_save_waits_for_running_step(self):
        self.server._step_lock.acquire()  # a step is in progress
        t = threading.Thread(target=self.server.save)
        t.start()
        t.join(timeout=1)
        self.assertTrue(t.is_alive())  # blocked behind the step
        self.assertIsNone(self.p.saved_with_lock)
        self.server._step_lock.release()
        t.join(timeout=30)
        self.assertFalse(t.is_alive())
        self.assertTrue(self.p.saved_with_lock)


class DiscardTest(unittest.TestCase):
    def run_discard(self, last_simulation):
        server = make_server([FakePersona("A")])
        server.sim_code = "run_x"
        server.fork_sim_code = "base_x"
        server.curr_time = reverie.datetime.datetime(2023, 2, 13, 8)
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(f"{root}/runs/run_x")
            cfg_path = f"{root}/local_config.json"
            cfg = {"default_fork": "base_x", "last_simulation": last_simulation}
            with open(cfg_path, "w") as f:
                json.dump(cfg, f)
            with (
                mock.patch.object(reverie, "fs_storage_runs", f"{root}/runs"),
                mock.patch.object(
                    reverie, "load_local_config", lambda: (dict(cfg), cfg_path)
                ),
                mock.patch.object(reverie.cli, "get_prompt", return_value="discard"),
                mock.patch.object(reverie.cli, "print_simulation_started"),
                mock.patch.object(reverie.cli, "print_sim_info"),
                mock.patch.object(reverie.cli, "print_warning"),
            ):
                server.open_server()
            self.assertFalse(os.path.exists(f"{root}/runs/run_x"))
            with open(cfg_path) as f:
                return json.load(f)

    def test_discard_clears_last_simulation(self):
        self.assertIsNone(self.run_discard("run_x")["last_simulation"])

    def test_discard_keeps_other_last_simulation(self):
        self.assertEqual(self.run_discard("other")["last_simulation"], "other")


class SimulateBudgetTest(unittest.TestCase):
    def test_batch_stops_when_budget_is_crossed(self):
        server = make_server([FakePersona("A")])
        server.started = True  # web lock is on by default
        server.flask_app = Flask("test")
        server._setup_flask_routes()

        def fake_step(data):
            server.step += 1  # every step "spends" the rest of the budget

        server._process_step_unlocked = fake_step
        with (
            mock.patch.object(reverie, "over_budget", lambda: server.step >= 1),
            mock.patch.object(reverie, "spent_usd", lambda: 1.0),
            mock.patch.object(reverie.cli, "print_step_start"),
        ):
            resp = server.flask_app.test_client().post(
                "/simulate", json={"steps": 5}
            )

        body = resp.get_json()
        self.assertEqual(server.step, 1)
        self.assertEqual(body["status"], "budget")
        self.assertEqual(body["steps_run"], 1)
        self.assertFalse(server._step_lock.locked())


if __name__ == "__main__":
    unittest.main()
