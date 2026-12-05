"""Night skip: when everyone is asleep in the night and no visitor's message waits, one
step jumps the clock to the step before the first wake-up (or a need turning critical, or
midnight: the new day's plan, compaction and dream run at that step as before). Asked as
"Gece herkes uyuduğunda hemen sabah olsun"; a night was ~2880 steps of 10 s with no
Claude call. No real Claude calls."""

import datetime
import json
import os
import tempfile
import unittest
from types import SimpleNamespace as N
from unittest import mock

from flask import Flask

import reverie
from persona import needs
from tests.test_reverie_api import make_step_server
from tests.test_yasam_tur9b import at
from tests.test_yasam_tur14b import Town, resident
from tests.test_yasam_tur30b import run_move, stub_world

ISA, MARIA, KLAUS = "Isabella Rodriguez", "Maria Lopez", "Klaus Mueller"
ISA_BED = "the Ville:Isabella Rodriguez's apartment:main room:bed"
DORM = "the Ville:Dorm for Oak Hill College"
MARIA_BED = DORM + ":Maria Lopez's room:bed"
KLAUS_BED = DORM + ":Klaus Mueller's room:bed"
SEC = datetime.timedelta(seconds=10)
DAY = datetime.timedelta(days=1)
FMT = "%B %d, %Y, %H:%M:%S"
BODY = {"hunger": 30.0, "fatigue": 70.0, "bladder": 20.0}


def no_llm(p):
    """A client whose every call fails the test: the skip asks nobody."""
    p.unified_client = mock.Mock(**{
        m: mock.AsyncMock(side_effect=AssertionError(f"LLM {m}"))
        for m in ("step", "plan_day", "compact_for_sleep")})
    return p.unified_client


def sleeper(name, bed, tile, wake_hour, bed_at, now):
    """In bed since bed_at, the night stretched to wake_hour (_sleep_the_night)."""
    p = resident(name, bed, bed_at, tile=tile)
    s = p.scratch
    s.living_area = bed.rsplit(":", 1)[0]
    s.act_description, s.act_pronunciatio = "yatakta uyuyor", "😴"
    s.act_start_time, s.act_duration, s.wake_up_hour = bed_at, 30, wake_hour
    p._sleep_the_night()
    s.needs, s.needs_time, s.curr_time = dict(BODY), now - SEC, now - SEC
    no_llm(p)
    return p


def town(now, bed_at):
    return [sleeper(ISA, ISA_BED, (73, 14), 6, bed_at, now),
            sleeper(MARIA, MARIA_BED, (123, 57), 9, bed_at, now),
            sleeper(KLAUS, KLAUS_BED, (126, 46), 7, bed_at, now)]


class NightSkip(Town):
    def server(self, people, now):
        server = make_step_server(people)
        server.personas_tile = {p.name: p.scratch.curr_tile for p in people}
        server.curr_time, server.sim_code = now, "sim"
        server._give_the_floor = server._feel_after_talk = lambda: None
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.makedirs(os.path.join(tmp.name, "sim", "movement"))
        self.runs = tmp.name
        for attr in ("fs_temp_storage", "fs_storage_runs"):
            patcher = mock.patch.object(reverie, attr, tmp.name)
            patcher.start()
            self.addCleanup(patcher.stop)
        return server

    def step(self, server, moves=None):
        """One server step; moves (name -> AsyncMock) stand in for Persona.move."""
        env = {n: {"x": t[0], "y": t[1]} for n, t in server.personas_tile.items()}
        with mock.patch.object(reverie.emotions, "mood", return_value="calm"), \
                mock.patch.object(reverie.cli, "print_error"), \
                mock.patch.object(reverie.cli, "print_info", create=True):
            for name, move in (moves or {}).items():
                server.personas[name].move = move
            return server._process_step_unlocked({"environment": env})

    def mover(self, p):
        return mock.AsyncMock(return_value=(p.scratch.curr_tile, "😴", "x", False))


class EveryoneAsleepTest(NightSkip):
    def test_the_clock_jumps_to_the_first_wake_up(self):
        now = at(0, 30)
        people = town(now, at(23, 0) - DAY)
        server = self.server(people, now)
        moves = {p.name: self.mover(p) for p in people}
        step = server.step

        movements = self.step(server, moves)

        self.assertEqual(server.curr_time, at(6, 0), "Isabella wakes at 06:00")
        self.assertEqual(movements["meta"]["curr_time"], (at(6, 0) - SEC).strftime(FMT))
        self.assertEqual(movements["meta"]["skipped_night"],
                         {"from": now.strftime(FMT), "to": at(6, 0).strftime(FMT)})
        self.assertEqual(server.step, step + 1, "one step, one movement file")
        self.assertEqual(sorted(os.listdir(os.path.join(self.runs, "sim", "movement"))),
                         [f"{step}.json"])
        self.assertIs(server._pending_movements[-1], movements)
        for p in people:
            moves[p.name].assert_not_called()
            for m in ("step", "plan_day", "compact_for_sleep"):
                getattr(p.unified_client, m).assert_not_called()
            entry = movements["persona"][p.name]
            self.assertEqual(tuple(entry["movement"]), p.scratch.curr_tile)
            self.assertEqual(entry["pronunciatio"], "😴")
            self.assertIn("yatakta uyuyor", entry["description"])
            self.assertFalse(entry["had_action"])
            self.assertTrue(p._night_goes_on(), "still asleep at the skip's step")

    def test_needs_move_on_as_in_sleep(self):
        now = at(0, 30)
        people = town(now, at(23, 0) - DAY)
        server = self.server(people, now)
        self.step(server, {p.name: self.mover(p) for p in people})
        minutes = (at(6, 0) - SEC - (now - SEC)).total_seconds() / 60
        with open(os.path.join(self.runs, "sim", "movement", f"{server.step - 1}.json")) as f:
            saved = json.load(f)
        for p in people:
            got = p.scratch.needs
            self.assertAlmostEqual(got["hunger"], 30 + needs.RISE["hunger"] * minutes / 3)
            self.assertAlmostEqual(got["bladder"], 20 + needs.RISE["bladder"] * minutes / 3)
            self.assertEqual(got["fatigue"], 0.0, "a night's sleep rests")
            self.assertLess(got["hunger"], needs.CRITICAL)
            self.assertEqual(p.scratch.needs_time, at(6, 0) - SEC)
            self.assertEqual(saved["persona"][p.name]["needs"], got)

    def test_a_need_turning_critical_ends_the_skip_there(self):
        now = at(0, 30)
        people = town(now, at(23, 0) - DAY)
        people[2].scratch.needs["bladder"] = 80.0  # Klaus: 72 min asleep to CRITICAL
        server = self.server(people, now)
        self.step(server, {p.name: self.mover(p) for p in people})
        due = now - SEC + datetime.timedelta(minutes=72)
        self.assertEqual(server.curr_time, due)
        self.assertLess(people[2].scratch.needs["bladder"], needs.CRITICAL)

    def test_midnight_is_lived_and_its_compaction_and_dream_run_once(self):
        now = at(23, 40)
        people = town(now, at(23, 0))
        server = self.server(people, now)
        movements = self.step(server, {p.name: self.mover(p) for p in people})
        midnight = at(0, 0) + DAY
        self.assertEqual(server.curr_time, midnight, "the new day's step is not skipped")
        self.assertEqual(movements["meta"]["skipped_night"]["to"], midnight.strftime(FMT))

        # The midnight step: the real move, new day -> plan, sleep on, compact (dream)
        for p in people:
            del p.move  # the real one (self.step's stand-in is gone)
            stub_world(p)
            p.a_mem = mock.Mock()
            p.unified_client = mock.Mock(
                step=mock.AsyncMock(side_effect=AssertionError("asked at midnight")),
                plan_day=mock.AsyncMock(return_value=N(parse_errors=["x"], daily_goals=[])),
                compact_for_sleep=mock.AsyncMock(),
                # the night's diary entry is asked before the dream (WP21); an unanswered
                # one would be owed and hold the night skip
                _send_prompt=mock.AsyncMock(return_value=(
                    "Bugün işe gittim, akşam eve döndüm ve çok yoruldum.", None)),
                last_error=None)
        self.assertIsNone(server._night_skip_to(), "midnight is a new day: no skip")
        for p in people:
            run_move(p, server.personas, midnight, skip=False)
        server.curr_time, server.step = midnight + SEC, server.step + 1
        for p in people:
            p.unified_client.plan_day.assert_awaited_once()
            p.unified_client.compact_for_sleep.assert_awaited_once()

        self.step(server, {p.name: self.mover(p) for p in people})
        self.assertEqual(server.curr_time, at(6, 0) + DAY)
        for p in people:
            p.unified_client.compact_for_sleep.assert_awaited_once()  # not again
            p.unified_client.step.assert_not_called()


class NoSkipTest(NightSkip):
    def assert_normal_step(self, people, now):
        server = self.server(people, now)
        self.assertIsNone(server._night_skip_to())
        moves = {p.name: self.mover(p) for p in people}
        movements = self.step(server, moves)
        self.assertEqual(server.curr_time, now + SEC)
        self.assertNotIn("skipped_night", movements["meta"])
        for move in moves.values():
            move.assert_awaited_once()

    def test_one_awake_keeps_the_night_running(self):
        now = at(0, 30)
        people = town(now, at(23, 0) - DAY)
        people[1].scratch.act_description = "bilgisayarının başında Twitch yayını yapıyor"
        self.assert_normal_step(people, now)

    def test_a_visitor_message_keeps_it_running(self):
        now = at(0, 30)
        people = town(now, at(23, 0) - DAY)
        people[0].scratch.player_inbox = [("Ziyaretçi", "Uyuyor musun?")]
        self.assert_normal_step(people, now)

    def test_nobody_asleep_in_the_day(self):
        now = at(14, 0)
        people = town(now, at(23, 0) - DAY)
        for p in people:
            p.scratch.act_description, p.scratch.act_start_time = "masada ders çalışıyor", now
        self.assert_normal_step(people, now)

    def test_the_wake_up_step_itself_is_not_skipped(self):
        now = at(6, 0)
        people = town(now, at(23, 0) - DAY)
        self.assert_normal_step(people, now)


class SimulateReplyTest(unittest.TestCase):
    def setUp(self):
        self.server = make_step_server([])
        self.server.sim_code = "sim"
        self.server.started, self.server.start_id = True, None
        self.server.flask_app = Flask("test")
        self.server._setup_flask_routes()
        self.client = self.server.flask_app.test_client()
        for target, attr, value in ((reverie, "over_budget", lambda: False),
                                    (reverie.cli, "print_step_start", lambda *a: None)):
            patcher = mock.patch.object(target, attr, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def reply(self, metas):
        steps = iter(metas)
        self.server._process_step_unlocked = lambda data: {"persona": {}, "meta": next(steps)}
        return self.client.post("/simulate", json={"steps": len(metas)}).get_json()

    def test_a_skip_is_told_with_its_span(self):
        skip = {"from": "February 13, 2023, 23:40:00", "to": "February 14, 2023, 00:00:00"}
        late = {"from": "February 14, 2023, 00:00:10", "to": "February 14, 2023, 06:00:00"}
        body = self.reply([{"skipped_night": skip}, {}, {"skipped_night": late}])
        self.assertEqual(body["skipped_night"], {"from": skip["from"], "to": late["to"]})

    def test_no_skip_no_field(self):
        self.assertNotIn("skipped_night", self.reply([{}, {}]))


if __name__ == "__main__":
    unittest.main()
