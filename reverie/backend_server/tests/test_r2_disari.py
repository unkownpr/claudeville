"""R2a: outside interaction and run-life defects found by the independent review.

Orders at table places, waiting-line counting, restart consistency (wallet, feed, events,
movement files), the page's run switch, the desk's lazy setup and visitor tries.
"""

import datetime
import inspect
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import outside
import reverie
from persona import money, places
from tests.test_outside_actions import ActionsBase
from tests.test_outside_page import render
from tests.test_reverie_api import make_step_server

TOWN = {"town": "t", "sectors": {
    "Fırın": {"service": "counter", "prices": {"meal": 70, "snack": 30}},
    "Gül Lokanta": {"service": "table", "prices": {"meal": 60}},
    "Park": {},
}}


class R2Base(ActionsBase):
    def setUp(self):
        super().setUp()
        places.set_active(places.Registry(TOWN))
        money.OWNERS.clear()
        self.addCleanup(money.OWNERS.clear)

    def give(self, amount, name="Bora"):
        return self.run_cmd({"type": "give", "name": name, "amount": amount})


class TableOrderTest(R2Base):
    ORDER = {"type": "order", "place": "Gül Lokanta", "item": "meal"}

    def test_table_place_pays_its_owner(self):
        money.OWNERS["Gül Lokanta"] = "Bora"
        self.assertTrue(self.run_cmd(self.ORDER)[0])
        self.assertEqual(self.desk.visitor["money"], 940)
        self.assertEqual(money._pending_income["Bora"], [("Ziyaretçi", 60, "Gül Lokanta")])
        self.assertEqual(self.feed("order")[0]["owner"], "Bora")

    def test_place_without_owner_is_refused_and_costs_nothing(self):
        reply = self.run_cmd(self.ORDER)
        self.assertFalse(reply[0])
        self.assertEqual(reply.status, 400)
        self.assertIn("sahib", reply[1])
        self.assertEqual(self.desk.visitor["money"], 1000)
        self.assertEqual((self.feed("order"), money._pending_income), ([], {}))

    def test_counter_till_still_wins(self):
        self.assertTrue(self.run_cmd({"type": "order", "place": "Fırın", "item": "meal"})[0])
        self.assertEqual(self.feed("order")[0]["owner"], "Ayşe")


class SayWaitingTest(R2Base):
    SAY = {"type": "say", "name": "Bora", "text": "merhaba"}

    def test_lines_in_a_running_call_count_as_waiting(self):
        self.B.scratch.player_heard = [["Ziyaretçi", "bir"], ["Ziyaretçi", "iki"]]
        reply = self.desk.submit(self.SAY)
        self.assertEqual((reply[0], reply.status), (False, 409))

    def test_heard_and_queue_together_are_capped(self):
        self.B.scratch.player_heard = [["Ziyaretçi", "bir"]]
        self.assertTrue(self.desk.submit(self.SAY)[0])
        self.assertEqual(self.desk.submit(self.SAY).status, 409)

    def test_accepted_line_is_kept_until_there_is_room(self):
        self.B.scratch.player_inbox = [["Ziyaretçi", "bir"], ["Ziyaretçi", "iki"]]
        self.desk._queue.append(dict(self.SAY))  # accepted (200) earlier
        self.desk.apply_pending(self.server)
        self.assertEqual(self.desk.queued("say", "Bora"), 1)
        self.assertEqual(self.feed("say"), [])
        self.B.scratch.player_inbox = []  # the resident answered
        self.desk.apply_pending(self.server)
        self.assertEqual(self.desk.queued("say", "Bora"), 0)
        self.assertEqual(self.B.scratch.player_inbox, [["Ziyaretçi", "merhaba"]])
        self.assertEqual(len(self.feed("say")), 1)


class TriesResetTest(R2Base):
    def test_turning_to_another_resident_resets_the_one_left_behind(self):
        self.run_cmd({"type": "say", "name": "Bora", "text": "bir"})
        self.B.scratch.player_channel = "body"  # the owner stood by Bora and walked on
        self.B.scratch.player_tries = 2
        self.run_cmd({"type": "say", "name": "Cem", "text": "iki"})
        self.assertEqual(self.B.scratch.player_tries, 0)


class RestartTest(R2Base):
    def test_feed_trimmed_to_the_save_restores_wallet_and_length(self):
        self.give(100)
        saved_n = self.desk.last
        self.give(50)
        self.run_cmd({"type": "order", "place": "Fırın", "item": "snack"})
        self.assertEqual(self.desk.visitor["money"], 1000 - 100 - 50 - 30)
        outside.trim_feed(self.dir, saved_n)  # what a resume does before the Desk opens
        again = outside.Desk(self.dir, self.server)
        self.assertEqual(again.visitor["money"], 900)
        self.assertEqual((again.last, len(again.feed_after(0))), (saved_n, saved_n))
        with open(again.feed_path, encoding="utf-8") as f:
            self.assertEqual(len(f.read().splitlines()), saved_n)

    def test_trim_without_a_saved_length_keeps_the_feed(self):
        self.give(10)
        outside.trim_feed(self.dir, None)
        self.assertEqual(outside.Desk(self.dir, self.server).last, 1)

    def test_event_already_started_is_not_woken_again(self):
        self.run_cmd({"type": "event", "text": "Pazar", "at": "14:00"})
        self.assertFalse(self.desk.events[0]["woken"])
        self.server.curr_time = datetime.datetime(2023, 2, 13, 15)  # saved at 15:00
        again = outside.Desk(self.dir, self.server)
        self.assertTrue(again.events[0]["woken"])
        again.apply_pending(self.server)
        self.assertIsNone(self.A.scratch.town_due)

    def test_event_still_ahead_stays_to_wake(self):
        self.run_cmd({"type": "event", "text": "Pazar", "at": "14:00"})
        again = outside.Desk(self.dir, self.server)  # saved at 08:00
        self.assertFalse(again.events[0]["woken"])


class ResumeFilesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.sim = tmp.name
        os.makedirs(f"{self.sim}/movement")
        for n in range(6):
            Path(f"{self.sim}/movement/{n}.json").write_text("{}")
        Path(f"{self.sim}/movement/notes.txt").write_text("x")
        Path(f"{self.sim}/movement/x.json").write_text("x")
        os.makedirs(f"{self.sim}/movement/9.json.d")
        self.server = make_step_server([])

    def left(self):
        return sorted(os.listdir(f"{self.sim}/movement"))

    def test_movement_files_after_the_save_are_removed(self):
        self.server._trim_to_save(self.sim, {"step": 3})
        self.assertEqual(self.left(), ["0.json", "1.json", "2.json", "9.json.d", "notes.txt", "x.json"])

    def test_resume_trims_the_feed_to_the_saved_length(self):
        for n in (1, 2, 3):
            outside.Desk(self.sim).feed_add({"type": "give", "name": "A", "amount": n})
        self.server._trim_to_save(self.sim, {"step": 3, "feed_n": 2})
        self.assertEqual(outside.Desk(self.sim).last, 2)

    def test_load_run_goes_through_it(self):
        source = inspect.getsource(reverie.ReverieServer._load_run)
        self.assertIn("self._trim_to_save(sim_folder, reverie_meta)", source)


class SaveWritesFeedLengthTest(unittest.TestCase):
    def test_full_save_records_the_feed_length(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.makedirs(f"{tmp.name}/run_x/reverie")
        for n in range(3):
            outside.Desk(f"{tmp.name}/run_x").feed_add({"type": "give", "name": "A", "amount": 1})
        server = make_step_server([])
        server.sim_code = "run_x"
        server.start_time = datetime.datetime(2023, 2, 13)
        server.maze = SimpleNamespace(maze_name="the_ville")
        server.personas = {"A": SimpleNamespace(save=lambda folder: None)}
        server.personas_tile = {"A": (1, 2)}
        with mock.patch.object(reverie, "fs_storage", tmp.name):
            server.save()
        with open(f"{tmp.name}/run_x/reverie/meta.json") as f:
            self.assertEqual(json.load(f)["feed_n"], 3)


class PageRunSwitchTest(unittest.TestCase):
    def test_a_new_run_resets_after_and_the_list(self):
        js = render("outside_script.html")
        self.assertRegex(js, r"data\.run\b")
        self.assertGreaterEqual(js.count("after = 0"), 2)
        self.assertRegex(js, r'log\.textContent\s*=\s*""')


class DeskSetupTest(unittest.TestCase):
    def test_concurrent_first_calls_build_one_desk(self):
        built = []

        class Slow:
            def __init__(self, run_dir, rev):
                time.sleep(0.05)
                self.run_dir = run_dir
                built.append(self)

        server = make_step_server([])
        server.sim_code = "run_x"
        got = []
        with mock.patch.object(reverie.outside, "Desk", Slow):
            threads = [threading.Thread(target=lambda: got.append(server._get_desk()))
                       for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(len(built), 1)
        self.assertEqual(len({id(d) for d in got}), 1)


if __name__ == "__main__":
    unittest.main()
