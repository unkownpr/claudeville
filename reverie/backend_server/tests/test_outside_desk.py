"""Outside desk: command queue, persistent feed, routes. No Claude, no real backend."""

import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from flask import Flask

import outside
import reverie
from persona.prompt_template import claude_structure  # noqa: F401
from tests.test_reverie_api import StepPersona, make_step_server


def server_with_desk(run_dir):
    server = make_step_server([StepPersona("A"), StepPersona("B")])
    server.sim_code = "sim"
    for p in server.personas.values():
        p.scratch.player_inbox = []
        p.scratch.act_description = "okuyor"  # awake: a line beside a sleeper wakes them first
        p.scratch.curr_time = server.curr_time  # read when they see the owner's body
    server.desk = outside.Desk(run_dir, server)
    server.desk.visitor["tile"] = [10, 11]  # beside A and B: a spoken line needs the body near
    return server


class DeskTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.server = server_with_desk(self.dir)
        self.desk = self.server.desk

    def say(self, name="A", text="merhaba"):
        return self.desk.submit({"type": "say", "name": name, "text": text})

    def test_say_waits_in_queue_until_applied(self):
        self.assertTrue(self.say()[0])
        self.assertEqual(self.server.personas["A"].scratch.player_inbox, [])
        self.assertEqual(self.desk.feed_after(0), [])
        self.desk.apply_pending(self.server)
        self.assertEqual(self.server.personas["A"].scratch.player_inbox, [["Ziyaretçi", "merhaba"]])
        item = self.desk.feed_after(0)[0]
        self.assertEqual((item["n"], item["type"], item["name"], item["text"]), (1, "say", "A", "merhaba"))
        self.assertTrue(item["t"].startswith("2023-02-13T08"))

    def test_say_validation(self):
        for cmd in (
            {"type": "say", "name": "Z", "text": "x"},
            {"type": "say", "name": "A", "text": ""},
            {"type": "say", "name": "A", "text": "   "},
            {"type": "say", "name": "A", "text": "a" * 201},
            {"type": "say", "name": "A"},
            {"type": "nope"},
            "x",
        ):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.desk.submit(cmd)[0])
        self.assertTrue(self.say(text="a" * 200)[0])
        self.assertEqual(self.say(text="a" * 201).status, 400)

    def test_third_waiting_line_is_refused_with_409(self):
        self.assertTrue(self.say(text="1")[0])
        self.assertTrue(self.say(text="2")[0])
        ok, message = third = self.say(text="3")
        self.assertFalse(ok)
        self.assertEqual(third.status, 409)
        self.assertTrue(message)
        self.desk.apply_pending(self.server)
        self.assertEqual([t for _, t in self.server.personas["A"].scratch.player_inbox], ["1", "2"])
        self.assertTrue(self.say("B", "other resident")[0])
        self.assertEqual(self.say(text="4").status, 409)  # inbox itself is full now

    def test_other_types_are_validated_not_placeholders(self):
        for kind in ("give", "order", "event", "event_cancel"):
            reply = self.desk.submit({"type": kind, "name": "A"})
            self.assertFalse(reply[0])
            self.assertNotEqual(reply.status, 501)

    def test_feed_survives_a_new_desk_and_after_is_strict(self):
        for i in range(3):
            self.desk.feed_add({"type": "say", "name": "A", "text": f"m{i}"})
        again = outside.Desk(self.dir, self.server)
        self.assertEqual(again.last, 3)
        self.assertEqual([i["n"] for i in again.feed_after(0)], [1, 2, 3])
        self.assertEqual([i["n"] for i in again.feed_after(2)], [3])
        self.assertEqual(again.feed_after(3), [])
        self.assertEqual(again.feed_add({"type": "reply", "name": "A", "text": "x"})["n"], 4)

    def test_torn_last_line_is_skipped(self):
        self.desk.feed_add({"type": "say", "name": "A", "text": "ok"})
        with open(self.desk.feed_path, "a") as f:
            f.write('{"n": 2, "ty')
        self.assertEqual(outside.Desk(self.dir).last, 1)

    def test_a_failing_command_does_not_stop_the_rest(self):
        self.say("A", "one")
        self.say("B", "two")
        real = outside._say_apply
        calls = []

        def flaky(desk, reverie_, cmd):
            calls.append(cmd["name"])
            if cmd["name"] == "A":
                raise RuntimeError("boom")
            real(desk, reverie_, cmd)

        with mock.patch.dict(outside.HANDLERS, {"say": (outside._say_check, flaky)}), mock.patch(
            "traceback.print_exc"
        ):
            self.desk.apply_pending(self.server)
        self.assertEqual(calls, ["A", "B"])
        self.assertEqual(self.server.personas["B"].scratch.player_inbox, [["Ziyaretçi", "two"]])


class RoutesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.runs = tmp.name
        patch = mock.patch.object(reverie, "fs_storage_runs", self.runs)
        patch.start()
        self.addCleanup(patch.stop)
        self.server = server_with_desk(str(Path(self.runs) / "sim"))
        del self.server.desk  # the route builds it from sim_code, like a real run
        self.server.fork_sim_code = "base_the_ville_isabella_maria_klaus"
        self.server.flask_app = Flask("test")
        self.server._setup_flask_routes()
        self.server.started = True
        self.addCleanup(lambda: setattr(reverie.ReverieServer, "started", False))
        self.server._get_desk().visitor["tile"] = [10, 11]  # beside A and B
        self.client = self.server.flask_app.test_client()

    def post(self, body, **kw):
        return self.client.post("/outside", json=body, **kw)

    def test_player_say_is_404(self):
        self.assertEqual(self.client.post("/player_say", json={"target": "A", "text": "x"}).status_code, 404)

    def test_say_applies_at_once_when_no_step_runs(self):
        resp = self.post({"type": "say", "name": "A", "text": "selam"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.server.personas["A"].scratch.player_inbox, [["Ziyaretçi", "selam"]])
        feed = self.client.get("/feed?after=0").get_json()
        self.assertEqual([i["type"] for i in feed["items"]], ["say"])
        self.assertEqual(feed["last"], 1)
        self.assertEqual(feed["run"], "sim")
        for key in ("visitor", "events", "places", "shops", "stats"):
            self.assertIn(key, feed)
        self.assertEqual(self.client.get("/feed?after=1").get_json()["items"], [])

    def test_command_during_a_step_waits_for_the_next_step_start(self):
        inbox = self.server.personas["A"].scratch.player_inbox
        with self.server._step_lock:  # a step is running
            resp = self.post({"type": "say", "name": "A", "text": "mid-step"})
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(inbox, [])
        self.server.maze = mock.MagicMock()
        with (
            mock.patch.object(reverie, "fs_temp_storage", self.runs),
            mock.patch.object(reverie.emotions, "mood", return_value="calm"),
            mock.patch.object(reverie.cli, "print_error"),
        ):
            env = {n: {"x": t[0], "y": t[1]} for n, t in self.server.personas_tile.items()}
            self.server._process_step_unlocked({"environment": env})
        self.assertEqual([t for _, t in inbox], ["mid-step"])

    def test_full_inbox_is_409_with_message(self):
        for i in range(2):
            self.assertEqual(self.post({"type": "say", "name": "A", "text": str(i)}).status_code, 200)
        resp = self.post({"type": "say", "name": "A", "text": "3"})
        self.assertEqual(resp.status_code, 409)
        self.assertTrue(resp.get_json()["message"])

    def test_actions_are_validated_and_bad_body_400(self):
        self.assertEqual(self.post({"type": "give", "name": "A", "amount": 0}).status_code, 400)
        self.assertEqual(self.post({"type": "say", "name": "Z", "text": "x"}).status_code, 400)
        self.assertEqual(self.client.post("/outside", data="nope").status_code, 400)

    def test_routes_refuse_non_loopback(self):
        far = {"REMOTE_ADDR": "10.0.0.7"}
        self.assertEqual(self.post({"type": "say", "name": "A", "text": "x"}, environ_base=far).status_code, 403)
        self.assertEqual(self.client.get("/feed", environ_base=far).status_code, 403)
        self.assertEqual(self.server.personas["A"].scratch.player_inbox, [])

    def test_outside_needs_a_started_run(self):
        self.server.started = False
        self.assertEqual(self.post({"type": "say", "name": "A", "text": "x"}).status_code, 403)

    def test_resident_reply_reaches_the_feed(self):
        self.server.personas["A"].scratch.player_reply = "Merhaba!"
        self.assertEqual(self.server._take_player_reply("A"), "Merhaba!")
        self.assertIsNone(self.server._take_player_reply("A"))
        items = self.client.get("/feed").get_json()["items"]
        self.assertEqual([(i["type"], i["name"], i["text"]) for i in items], [("reply", "A", "Merhaba!")])

    def test_feed_survives_restart_of_the_desk(self):
        self.post({"type": "say", "name": "A", "text": "bir"})
        del self.server.__dict__["_desk"]  # a new process opens the same run directory
        feed = self.client.get("/feed?after=0").get_json()
        self.assertEqual([i["n"] for i in feed["items"]], [1])
        self.assertEqual(self.client.get("/feed?after=1").get_json()["items"], [])

    def test_concurrent_submits_keep_the_inbox_limit(self):
        results = []

        def go(i):
            results.append(self.post({"type": "say", "name": "A", "text": str(i)}).status_code)

        threads = [threading.Thread(target=go, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(results), [200, 200, 409, 409, 409, 409])


if __name__ == "__main__":
    unittest.main()
