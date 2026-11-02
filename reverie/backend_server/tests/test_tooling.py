"""Regression tests for tooling: demo compression, startup config (no Claude calls)."""

import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[3]
FRONTEND = REPO / "environment" / "frontend_server"
sys.path.append(str(REPO / "reverie"))  # compress_sim_storage.py
sys.path.insert(0, str(FRONTEND))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "frontend_server.settings")

import django  # noqa: E402

django.setup()

from django.http import Http404  # noqa: E402
from django.test import RequestFactory  # noqa: E402

import reverie  # noqa: E402
from translator import views  # noqa: E402

PERSONA = "Isabella Rodriguez"


def step_file(movement, description, chat=None):
    return {
        "persona": {
            PERSONA: {
                "movement": movement,
                "pronunciatio": "🙂",
                "description": description,
                "chat": chat,
            }
        },
        "meta": {"curr_time": "February 13, 2023, 00:00:10"},
    }


class CompressSimStorageTest(unittest.TestCase):
    def setUp(self):
        import compress_sim_storage  # per-test so a broken import fails each test

        self.mod = compress_sim_storage
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        self.run = f"{self.root}/storage/runs/sim_a"
        os.makedirs(f"{self.run}/personas/{PERSONA}/bootstrap_memory")
        os.makedirs(f"{self.run}/reverie")
        os.makedirs(f"{self.run}/movement")
        with open(f"{self.run}/personas/{PERSONA}/bootstrap_memory/scratch.json", "w") as f:
            json.dump({"name": PERSONA}, f)
        with open(f"{self.run}/reverie/meta.json", "w") as f:
            json.dump({"start_date": "February 13, 2023", "sec_per_step": 10}, f)

    def tearDown(self):
        self._tmp.cleanup()

    def write_step(self, i, data):
        with open(f"{self.run}/movement/{i}.json", "w") as f:
            json.dump(data, f)

    def test_compress_reads_runs_layout_and_writes_demo_files(self):
        self.write_step(0, step_file([1, 1], "sleeping"))
        self.write_step(1, step_file([1, 1], "sleeping"))  # unchanged -> dropped
        self.write_step(2, step_file([2, 1], "walking"))

        self.mod.compress("sim_a", frontend_root=self.root)

        out = f"{self.root}/compressed_storage/sim_a"
        with open(f"{out}/master_movement.json") as f:
            master = json.load(f)
        self.assertEqual(sorted(master), ["0", "1", "2"])
        self.assertEqual(master["0"][PERSONA]["movement"], [1, 1])
        self.assertEqual(master["1"], {})
        self.assertEqual(master["2"][PERSONA]["description"], "walking")
        with open(f"{out}/meta.json") as f:
            self.assertEqual(json.load(f)["sec_per_step"], 10)
        self.assertTrue(
            os.path.exists(f"{out}/personas/{PERSONA}/bootstrap_memory/scratch.json")
        )

    def test_compress_without_recorded_steps_fails_clearly(self):
        with self.assertRaises(SystemExit) as ctx:
            self.mod.compress("sim_a", frontend_root=self.root)
        self.assertIn("movement", str(ctx.exception.code))
        self.assertFalse(os.path.exists(f"{self.root}/compressed_storage/sim_a"))


class DemoMissingTest(unittest.TestCase):
    def test_demo_for_uncompressed_sim_is_404_not_500(self):
        old = os.getcwd()
        with tempfile.TemporaryDirectory() as root:
            os.chdir(root)
            try:
                request = RequestFactory().get("/demo/nope/0/2/")
                with self.assertRaises(Http404):
                    views.demo(request, "nope", "0", "2")
            finally:
                os.chdir(old)


class LastSimulationTest(unittest.TestCase):
    def test_deleted_last_simulation_is_not_offered(self):
        with tempfile.TemporaryDirectory() as runs:
            os.makedirs(f"{runs}/alive")
            with mock.patch.object(reverie, "fs_storage_runs", runs):
                self.assertEqual(reverie.existing_last_simulation("alive"), "alive")
                self.assertIsNone(reverie.existing_last_simulation("gone"))
                self.assertIsNone(reverie.existing_last_simulation(None))

    def test_path_tester_mode_clears_last_simulation(self):
        server = reverie.ReverieServer.__new__(reverie.ReverieServer)
        server.personas = {}
        server.personas_tile = {}
        server.step = 0
        server.sim_code = "run_x"
        server.fork_sim_code = "base_x"
        server.curr_time = reverie.datetime.datetime(2023, 2, 13, 8)
        server._step_lock = threading.Lock()
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(f"{root}/runs/run_x")
            cfg_path = f"{root}/local_config.json"
            cfg = {"default_fork": "base_x", "last_simulation": "run_x"}
            with open(cfg_path, "w") as f:
                json.dump(cfg, f)
            with (
                mock.patch.object(reverie, "fs_storage_runs", f"{root}/runs"),
                mock.patch.object(
                    reverie, "load_local_config", lambda: (dict(cfg), cfg_path)
                ),
                mock.patch.object(
                    reverie.cli,
                    "get_prompt",
                    side_effect=["start path tester mode", "quit"],
                ),
                mock.patch.object(reverie.ReverieServer, "start_path_tester_server"),
                mock.patch.object(reverie.cli, "print_simulation_started"),
                mock.patch.object(reverie.cli, "print_sim_info"),
                mock.patch.object(reverie.cli, "print_warning"),
            ):
                server.open_server()
            self.assertFalse(os.path.exists(f"{root}/runs/run_x"))
            with open(cfg_path) as f:
                self.assertIsNone(json.load(f)["last_simulation"])


if __name__ == "__main__":
    unittest.main()
