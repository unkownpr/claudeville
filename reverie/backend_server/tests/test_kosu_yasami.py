"""Run life cycle: autosave, resume after a restart, bad saves, a new town on purpose.

Real ReverieServer over the 3-resident base copied into a temporary runs folder;
nothing writes to the real storage/runs and no Claude call is made.
"""

import datetime
import json
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import reverie
from persona import emotions, money
from persona.prompt_template import claude_structure

BASE3 = "base_the_ville_isabella_maria_klaus"
ISA = "Isabella Rodriguez"


class RunLifeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kosu-")
        self.runs = os.path.join(self.tmp, "runs")
        temp = os.path.join(self.tmp, "temp")
        os.makedirs(self.runs)
        os.makedirs(temp)
        patches = [
            mock.patch.object(reverie, "fs_storage_runs", self.runs),
            mock.patch.object(reverie, "fs_storage", self.runs),
            mock.patch.object(reverie, "fs_temp_storage", temp),
            mock.patch.object(reverie, "SERVE", True),
            mock.patch.object(reverie, "over_budget", lambda: False),
            mock.patch.object(claude_structure, "over_budget", lambda: False),
            mock.patch.object(claude_structure, "ClaudeSDKClient"),
            mock.patch.object(emotions, "_store", None),
            mock.patch.object(emotions, "_minds", {}),
            mock.patch.object(emotions, "DB_PATH", ":memory:"),
            mock.patch.object(reverie.cli, "print_error"),
            mock.patch.dict(money.OWNERS, {}, clear=True),
            mock.patch.dict(money._pending_income, {}, clear=True),
            mock.patch.dict(money._guests, {}, clear=True),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def run_dir(self, server):
        return Path(self.runs, server.sim_code)

    def meta(self, server):
        return json.loads((self.run_dir(server) / "reverie" / "meta.json").read_text())

    def new_server(self, name="run_a"):
        return reverie.ReverieServer(BASE3, name)

    def tick(self, server, to):
        """One recorded step that ends at time `to` (as _end_step advances the clock)."""
        server.curr_time = to - datetime.timedelta(seconds=server.sec_per_step)
        server._end_step({"persona": {}, "meta": {}})

    # --- autosave -----------------------------------------------------------

    def test_autosave_on_the_hour_but_not_between(self):
        s = self.new_server()
        with mock.patch.object(s, "_save_unlocked") as save:
            self.tick(s, datetime.datetime(2023, 2, 13, 8, 30))
            save.assert_not_called()
            s.curr_time = datetime.datetime(2023, 2, 13, 8, 59, 50)
            s._end_step({"persona": {}, "meta": {}})
            self.assertEqual(save.call_count, 1)

    def test_autosave_on_the_day_change(self):
        s = self.new_server()
        s.curr_time = datetime.datetime(2023, 2, 13, 23, 59, 50)
        with mock.patch.object(s, "_save_unlocked") as save:
            s._end_step({"persona": {}, "meta": {}})
        self.assertEqual(save.call_count, 1)
        self.assertEqual(s.curr_time.day, 14)

    def test_autosave_writes_meta_and_world(self):
        s = self.new_server()
        money._pending_income["Tom Moreno"] = [("Klaus Mueller", 12.0, "Hobbs Cafe")]
        s.curr_time = datetime.datetime(2023, 2, 13, 8, 59, 50)
        s._end_step({"persona": {}, "meta": {}})
        self.assertEqual(self.meta(s)["step"], s.step)
        self.assertEqual(self.meta(s)["curr_time"], "February 13, 2023, 09:00:00")
        self.assertTrue((self.run_dir(s) / "reverie" / "world.json").exists())

    def test_failing_autosave_never_breaks_the_step(self):
        s = self.new_server()
        s.curr_time = datetime.datetime(2023, 2, 13, 8, 59, 50)
        step = s.step
        with mock.patch.object(s, "_save_unlocked", side_effect=OSError("disk")):
            s._end_step({"persona": {}, "meta": {}})
        self.assertEqual(s.step, step + 1)

    def test_stop_saves(self):
        s = self.new_server()
        s.started = True
        s.start_id = None
        threads = []
        with mock.patch.object(s, "_save_unlocked",
                               side_effect=lambda: threads.append(threading.current_thread())):
            resp = s.flask_app.test_client().post("/stop")
        self.assertEqual(resp.status_code, 200)
        # on the loop's thread: a call's answer never lands halfway through the save
        self.assertEqual(threads, [claude_structure._loop_thread])
        self.assertFalse(s.started)

    def test_fresh_saves_the_old_town_on_the_loop_thread(self):
        a = self.new_server()
        a.step = 5
        threads = []
        real = a._save_unlocked

        def save():
            threads.append(threading.current_thread())
            real()
        with mock.patch.object(a, "_save_unlocked", side_effect=save):
            resp = a.flask_app.test_client().post("/start", json={"fresh": True})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(threads, [claude_structure._loop_thread])

    # --- resume -------------------------------------------------------------

    def test_killed_run_resumes_with_the_same_step_and_money(self):
        a = self.new_server()
        a.personas[ISA].scratch.money = 777.5
        money._pending_income["Tom Moreno"] = [("Klaus Mueller", 12.0, "Hobbs Cafe")]
        a.curr_time = datetime.datetime(2023, 2, 13, 8, 59, 50)
        a._end_step({"persona": {}, "meta": {}})  # hour boundary: full save
        saved_step = a.step
        self.tick(a, datetime.datetime(2023, 2, 13, 9, 10))  # after the save: lost
        self.tick(a, datetime.datetime(2023, 2, 13, 9, 20))
        self.assertGreater(a.step, saved_step)
        sim_code = a.sim_code
        stale = Path(self.runs, sim_code, "movement", f"{saved_step}.json")
        self.assertTrue(stale.exists())
        del a
        money._pending_income.clear()
        money._guests.clear()
        money.OWNERS.clear()

        b = reverie.open_serve_server(BASE3)
        self.assertEqual(b.sim_code, sim_code)
        self.assertEqual(b.step, saved_step)
        self.assertEqual(b.personas[ISA].scratch.money, 777.5)
        self.assertEqual(money._pending_income["Tom Moreno"], [("Klaus Mueller", 12.0, "Hobbs Cafe")])
        self.assertFalse(stale.exists())  # R2a: movement files after the save are removed
        self.assertTrue(Path(self.runs, sim_code, "movement", f"{saved_step - 1}.json").exists())

    def test_resume_picks_the_newest_run(self):
        a = self.new_server("run_a")
        a.curr_time = datetime.datetime(2023, 2, 13, 8, 59, 50)
        a._end_step({"persona": {}, "meta": {}})
        b = self.new_server("run_b")
        b.curr_time = datetime.datetime(2023, 2, 13, 8, 59, 50)
        b._end_step({"persona": {}, "meta": {}})
        os.utime(self.run_dir(a) / "reverie" / "meta.json", (1, 1))
        self.assertEqual(reverie.open_serve_server(BASE3).sim_code, "run_b")

    def test_no_run_opens_a_new_one(self):
        s = reverie.open_serve_server(BASE3)
        self.assertTrue(s.sim_code.startswith(BASE3 + "_"))
        self.assertEqual(s.step, 0)

    def test_bad_scratch_opens_a_new_run_and_keeps_the_old_folder(self):
        a = self.new_server()
        a.curr_time = datetime.datetime(2023, 2, 13, 8, 59, 50)
        a._end_step({"persona": {}, "meta": {}})
        old = self.run_dir(a)
        scratch = old / "personas" / ISA / "bootstrap_memory" / "scratch.json"
        scratch.write_text("{not json")
        del a
        with mock.patch.object(reverie.cli, "print_error") as err:
            b = reverie.open_serve_server(BASE3)
        self.assertNotEqual(b.sim_code, old.name)
        self.assertEqual(b.step, 0)
        self.assertTrue(old.is_dir())
        self.assertEqual(scratch.read_text(), "{not json")
        self.assertTrue(err.called)

    def test_bad_world_file_opens_a_new_run(self):
        a = self.new_server()
        a.curr_time = datetime.datetime(2023, 2, 13, 8, 59, 50)
        a._end_step({"persona": {}, "meta": {}})
        old = self.run_dir(a)
        (old / "reverie" / "world.json").write_text("[]")
        del a
        b = reverie.open_serve_server(BASE3)
        self.assertNotEqual(b.sim_code, old.name)
        self.assertTrue(old.is_dir())

    def test_unreadable_meta_is_not_a_candidate(self):
        a = self.new_server()
        (self.run_dir(a) / "reverie" / "meta.json").write_text("nope")
        self.assertIsNone(reverie.latest_run())

    # --- new town on purpose ------------------------------------------------

    def test_start_with_fresh_opens_a_new_run_of_the_chosen_base(self):
        a = self.new_server()
        a.curr_time = datetime.datetime(2023, 2, 13, 8, 59, 50)
        a._end_step({"persona": {}, "meta": {}})  # stepped run
        old = a.sim_code
        client = a.flask_app.test_client()
        resp = client.post("/start", json={"base": "10", "fresh": True})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        self.assertTrue(resp.get_json()["reload"])
        self.assertNotEqual(a.sim_code, old)
        self.assertEqual(a.step, 0)
        self.assertEqual(len(a.personas), 10)
        self.assertTrue(Path(self.runs, old).is_dir())

    def test_fresh_without_a_base_keeps_the_resident_set(self):
        a = self.new_server()
        a.step = 5
        old = a.sim_code
        resp = a.flask_app.test_client().post("/start", json={"fresh": True})
        self.assertEqual(resp.status_code, 200)
        self.assertNotEqual(a.sim_code, old)
        self.assertEqual((a.step, len(a.personas)), (0, 3))

    def test_fresh_must_be_a_boolean(self):
        a = self.new_server()
        resp = a.flask_app.test_client().post("/start", json={"fresh": "yes"})
        self.assertEqual(resp.status_code, 400)

    def test_fresh_is_refused_while_started(self):
        a = self.new_server()
        client = a.flask_app.test_client()
        self.assertEqual(client.post("/start", json={}).status_code, 200)
        self.assertEqual(client.post("/start", json={"fresh": True}).status_code, 409)

    def test_base_change_without_fresh_stays_409_on_a_stepped_run(self):
        a = self.new_server()
        a.step = 5
        old = a.sim_code
        resp = a.flask_app.test_client().post("/start", json={"base": "10"})
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(a.sim_code, old)

    def test_switch_clears_the_old_world_state(self):
        a = self.new_server()
        money._pending_income["X"] = [("Y", 1.0, "Z")]
        resp = a.flask_app.test_client().post("/start", json={"fresh": True})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(money._pending_income, {})

    # --- status -------------------------------------------------------------

    def test_status_has_the_llm_block(self):
        a = self.new_server()
        body = a.flask_app.test_client().get("/status").get_json()
        self.assertEqual(body["llm"], claude_structure.llm_stats())
        self.assertIn("calls", body["llm"])


if __name__ == "__main__":
    unittest.main()
