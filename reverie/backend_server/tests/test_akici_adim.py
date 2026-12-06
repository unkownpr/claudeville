"""A slow model call does not hold the step: the resident thinks across steps and the answer
lands in the first step after it came; the owner's commands still land in the next step; the
step and the calls write from one thread. Steps are counted, not seconds."""

import asyncio
import datetime
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from flask import Flask

import reverie
from persona.prompt_template import claude_structure
from tests.test_reverie_api import StepPersona, make_step_server


class Slow(StepPersona):
    """A resident whose call answers only when the test lets it (release())."""

    def __init__(self, name, inbox=None):
        super().__init__(name)
        self.moves = 0
        self.released = threading.Event()
        self.parked = False  # inside the call, waiting for release()
        self.scratch.act_address = "Çınarlı:Kıraathane"
        self.scratch.player_inbox = inbox or []

    def release(self):
        self.released.set()

    async def move(self, maze, personas, personas_tile, curr_tile, curr_time):
        self.moves += 1
        end = time.time() + 3  # a blocking step (the old loop) fails the test instead of hanging
        self.parked = not self.released.is_set()
        while not self.released.is_set() and time.time() < end:
            await asyncio.sleep(0.005)
        self.parked = False
        x, y = curr_tile
        return (x, y + 1), "☕", f"{self.name} çay içiyor", True


class Fast(Slow):
    def __init__(self, name, inbox=None):
        super().__init__(name, inbox)
        self.release()


def until_parked(server, seen=None):
    """asyncio.wait for the step: returns once every call has either finished or parked in a
    Slow resident's wait (an event, not a timeout: a loaded machine changes nothing).
    seen: the timeouts the step asked for are appended to it."""
    real_wait = asyncio.wait

    async def wait(tasks, timeout=None, return_when=asyncio.ALL_COMPLETED):
        if seen is not None:
            seen.append(timeout)
        tasks = set(tasks)
        if timeout is None or return_when == asyncio.FIRST_COMPLETED:  # the lag hold: real
            return await real_wait(tasks, timeout=timeout, return_when=return_when)

        def parked(task):
            return any(t is task and getattr(server.personas[n], "parked", False)
                       for n, (t, _, _) in server._thinking.items())
        while any(not t.done() and not parked(t) for t in tasks):
            await asyncio.sleep(0)
        return {t for t in tasks if t.done()}, {t for t in tasks if not t.done()}
    return wait


def run_step(test, server, wait=1.0, seen=None):
    env = {n: {"x": t[0], "y": t[1]} for n, t in server.personas_tile.items()}
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    server._step_wait = lambda: wait
    with mock.patch.object(reverie.asyncio, "wait", until_parked(server, seen)), \
            mock.patch.object(reverie, "fs_temp_storage", tmp.name), \
            mock.patch.object(reverie, "fs_storage_runs", tmp.name), \
            mock.patch.object(reverie.emotions, "mood", return_value="calm"), \
            mock.patch.object(reverie.cli, "print_error"), \
            mock.patch("traceback.print_exception"):
        return server._process_step_unlocked({"environment": env})


def settle(server, name, timeout=5):
    """Wait (wall clock, outside the step) until the thinking call has finished."""
    task = server._thinking[name][0]
    end = time.time() + timeout
    while not task.done() and time.time() < end:
        time.sleep(0.005)


class ThinkingAcrossStepsTest(unittest.TestCase):
    def setUp(self):
        self.slow, self.fast = Slow("A"), Fast("B")
        self.server = make_step_server([self.slow, self.fast])
        self.addCleanup(self.server._drop_thinking)

    def test_slow_call_does_not_hold_the_step_and_lands_in_the_first_step_after(self):
        first = run_step(self, self.server)
        a = first["persona"]["A"]
        self.assertTrue(a["thinking"])
        self.assertEqual(tuple(a["movement"]), (10, 10))  # stays, doing what it did
        self.assertEqual(a["description"], "A is sleeping @ Çınarlı:Kıraathane")
        self.assertFalse(a["had_action"])
        self.assertEqual(tuple(first["persona"]["B"]["movement"]), (11, 11))
        self.assertEqual(first["meta"]["active_personas"], ["B"])

        second = run_step(self, self.server)
        self.assertTrue(second["persona"]["A"]["thinking"])
        self.assertEqual(self.slow.moves, 1)  # not asked again while its call is out

        self.slow.release()
        settle(self.server, "A")
        third = run_step(self, self.server)
        a = third["persona"]["A"]
        self.assertNotIn("thinking", a)
        self.assertEqual(tuple(a["movement"]), (10, 11))
        self.assertTrue(a["had_action"])
        self.assertIn("A", third["meta"]["active_personas"])
        self.assertEqual(self.server.personas_tile["A"], (10, 11))
        self.assertEqual(self.server._thinking, {})
        self.assertEqual(self.slow.moves, 1)
        # recorded in step order, one record per step
        self.assertEqual([m["meta"]["step"] for m in self.server._pending_movements], [3, 4, 5])

        fourth = run_step(self, self.server)  # asked again once its answer was used
        self.assertEqual(self.slow.moves, 2)
        self.assertEqual(tuple(fourth["persona"]["A"]["movement"]), (10, 12))

    def test_waiting_for_all_calls_is_the_old_blocking_step(self):
        timer = threading.Timer(0.1, self.slow.release)
        timer.start()
        self.addCleanup(timer.cancel)
        first = run_step(self, self.server, wait=None)
        self.assertNotIn("thinking", first["persona"]["A"])
        self.assertEqual(tuple(first["persona"]["A"]["movement"]), (10, 11))
        self.assertEqual(self.server._thinking, {})

    def test_carried_while_thinking_stands_where_put(self):
        run_step(self, self.server)
        self.server.personas_tile["A"] = (30, 30)  # the owner moved them (outside.py)
        self.slow.release()
        settle(self.server, "A")
        moved = run_step(self, self.server)
        self.assertEqual(tuple(moved["persona"]["A"]["movement"]), (30, 30))
        self.assertEqual(self.slow.scratch.planned_path, [])

    def test_carried_while_thinking_drops_the_old_call_and_asks_from_the_new_tile(self):
        run_step(self, self.server)  # A thinks on (10, 10)
        task = self.server._thinking["A"][0]
        self.server.personas_tile["A"] = (30, 30)  # the owner moved them (outside._move_apply)
        with mock.patch.object(claude_structure, "forget_sessions") as forget:
            reverie._on_loop(lambda: self.server._drop_call_of("A"))
        forget.assert_called_once_with(["A"])
        self.assertNotIn("A", self.server._thinking)
        self.slow.release()
        moved = run_step(self, self.server)
        self.assertTrue(task.cancelled())
        self.assertEqual(self.slow.moves, 2)  # asked again, from where they were put
        self.assertEqual(tuple(moved["persona"]["A"]["movement"]), (30, 31))

    def test_a_talk_call_of_two_is_kept_when_one_is_carried(self):
        self.server._thinking = {"A": ("t", (10, 10), 3), "B": ("t", (11, 11), 3)}
        self.server._drop_call_of("A")
        self.assertEqual(set(self.server._thinking), {"A", "B"})
        self.server._thinking = {}

    def test_failed_call_after_thinking_keeps_the_place(self):
        async def broken(*a, **k):
            self.slow.parked = True
            while not self.slow.released.is_set():
                await asyncio.sleep(0.005)
            raise claude_structure.BudgetExceeded("spent")
        self.slow.move = broken
        run_step(self, self.server)
        self.slow.release()
        settle(self.server, "A")
        after = run_step(self, self.server)
        self.assertEqual(tuple(after["persona"]["A"]["movement"]), (10, 10))
        self.assertFalse(after["persona"]["A"]["had_action"])
        self.assertEqual(self.server._thinking, {})

    def test_a_thinker_at_the_lag_bound_holds_the_clock_until_the_answer(self):
        run_step(self, self.server)  # A thinks from step 3
        self.server.step += reverie.THINK_LAG_STEPS - 2
        below = run_step(self, self.server)  # one step under the bound: no hold
        self.assertTrue(below["persona"]["A"]["thinking"])
        wait = below["meta"]["model_wait"]
        self.assertEqual((wait["lag"], wait["limit"]), (reverie.THINK_LAG_STEPS - 1, reverie.THINK_LAG_STEPS))
        self.server._pending_movements = []  # held even with nothing queued: the bound is the bound
        timer = threading.Timer(0.2, self.slow.release)
        timer.start()
        self.addCleanup(timer.cancel)
        held = run_step(self, self.server)
        self.assertNotIn("thinking", held["persona"]["A"])  # the answer landed in the held step
        self.assertTrue(held["persona"]["A"]["had_action"])
        self.assertEqual(held["meta"]["model_wait"]["lag"], 0)

    def test_a_hung_call_holds_one_step_at_most_lag_hold_max(self):
        run_step(self, self.server)
        self.server.step += reverie.THINK_LAG_STEPS
        with mock.patch.object(reverie, "LAG_HOLD_MAX_S", 0.05):
            held = run_step(self, self.server)
        self.assertTrue(held["persona"]["A"]["thinking"])
        self.assertGreater(held["meta"]["model_wait"]["lag"], reverie.THINK_LAG_STEPS)

    def test_the_lag_bound_is_set_by_env(self):
        self.assertEqual(reverie._lag_steps_env("30"), 30)
        for bad in (None, "", "0", "-3", "x"):
            self.assertEqual(reverie._lag_steps_env(bad), 12)

    def test_no_night_skip_while_someone_thinks(self):
        self.server._thinking = {"A": (None, (10, 10), 3)}
        self.assertIsNone(self.server._night_skip_to())
        self.server._thinking = {}


class OwnerCommandLatencyTest(unittest.TestCase):
    """The owner's command is applied at the start of the next step and a visitor's resident
    is asked in that step, even while someone else's call is still out."""

    def test_visitor_line_is_asked_in_the_next_step_while_another_thinks(self):
        slow, other = Slow("A"), Fast("C")
        server = make_step_server([slow, other])
        self.addCleanup(server._drop_thinking)
        applied = []
        desk = SimpleNamespace(apply_pending=lambda rs: applied.append(rs.step),
                               public_world=lambda: {}, feed_add=lambda item: None)
        server.sim_code = "sim"
        server._get_desk = lambda: desk
        run_step(self, server)  # A starts thinking
        steps_before = other.moves
        other.scratch.player_inbox = [("Ziyaretçi", "Merhaba")]  # the command lands
        command_step = server.step
        moved = run_step(self, server)
        self.assertEqual(applied[-1], command_step)  # applied in the very next step
        self.assertEqual(other.moves, steps_before + 1)  # and the resident asked in it
        self.assertTrue(moved["persona"]["C"]["had_action"])
        self.assertTrue(moved["persona"]["A"]["thinking"])


class WorldOnQueuedStepsTest(unittest.TestCase):
    def test_a_world_change_goes_onto_the_steps_already_made(self):
        server = make_step_server([StepPersona("A")])
        server.sim_code = "sim"
        world = {"weather": "açık"}
        desk = SimpleNamespace(_queue=[{"type": "weather"}], public_world=lambda: dict(world))

        def apply(rs):
            desk._queue = []
            world["weather"] = "yağmurlu"
        desk.apply_pending = apply
        server._pending_movements = [{"meta": {"world": {"weather": "açık"}}}, {"meta": {}}]
        server._apply_owner(desk)
        self.assertEqual([m["meta"]["world"]["weather"] for m in server._pending_movements],
                         ["yağmurlu", "yağmurlu"])
        server._pending_movements.append({"meta": {"world": {"weather": "x"}}})
        server._apply_owner(desk)  # nothing queued: the steps stay as they are
        self.assertEqual(server._pending_movements[-1]["meta"]["world"]["weather"], "x")


class StatusBufferTest(unittest.TestCase):
    def test_status_shows_buffer_depth_age_and_who_thinks(self):
        server = make_step_server([StepPersona("A"), StepPersona("B")])
        server.sim_code, server.started, server.start_id = "sim", True, None
        server.flask_app = Flask("t")
        server._setup_flask_routes()
        server._pending_movements = [{"persona": {}, "meta": {"made_at": time.time() - 2.5}},
                                     {"persona": {}, "meta": {"made_at": time.time()}}]
        server._thinking = {"A": (None, (10, 10), 1)}
        with mock.patch.object(reverie, "spent_usd", return_value=0), \
                mock.patch.object(reverie.voice.VOICE, "status", return_value={}), \
                mock.patch.object(reverie.claude_structure, "llm_stats", return_value={}):
            body = server.flask_app.test_client().get("/status").get_json()
        self.assertEqual(body["buffer"]["queued"], 2)
        self.assertGreaterEqual(body["buffer"]["oldest_s"], 2.5)
        self.assertEqual(body["buffer"]["thinking"], {"A": 2})


class OneWriterTest(unittest.TestCase):
    def test_save_runs_on_the_loop_thread(self):
        server = make_step_server([StepPersona("A")])
        seen = []
        server._save_unlocked = lambda: seen.append(threading.current_thread())
        server.save()
        self.assertIs(seen[0], claude_structure._loop_thread)

    def test_run_async_from_the_loop_thread_fails_instead_of_hanging(self):
        async def inner():
            return 1

        async def outer():
            claude_structure._run_async(inner())

        with self.assertRaises(RuntimeError):
            claude_structure._run_async(outer())


class Answers(StepPersona):
    """A resident whose call waits for an answer the test hands in (answer()) and then writes
    the run's state, as the part of Persona.move after the call does."""

    def __init__(self, name, state, wrote):
        super().__init__(name)
        self.state, self.wrote, self.fut, self.parked = state, wrote, None, False
        self.scratch.act_address = "Çınarlı:Kıraathane"

    async def move(self, maze, personas, personas_tile, curr_tile, curr_time):
        self.fut = asyncio.get_running_loop().create_future()
        self.parked = True
        await self.fut
        self.state[self.name] = "the old run's feeling"
        self.wrote.set()
        return curr_tile, "☕", "çay", True

    def answer(self):
        if not self.fut.done():
            self.fut.set_result(None)


class FakeClient:
    async def disconnect(self):
        pass


class SwitchWhileThinkingTest(unittest.TestCase):
    def test_an_answer_that_comes_during_the_switch_never_writes_into_the_new_run(self):
        state, wrote = {}, threading.Event()
        slow = Answers("A", state, wrote)
        server = make_step_server([slow, Fast("B")])
        server.sim_code = None  # no desk: the step applies no owner command
        self.addCleanup(server._drop_thinking)
        run_step(self, server)  # A's call is out
        self.assertIn("A", server._thinking)
        claude_structure._persona_clients["A"] = FakeClient()
        self.addCleanup(claude_structure._persona_clients.pop, "A", None)

        def reset():  # the module state of the new run, and A's answer arriving right then
            state.clear()
            if threading.current_thread() is claude_structure._loop_thread:
                slow.answer()
            else:
                claude_structure._get_or_start_loop().call_soon_threadsafe(slow.answer)
                wrote.wait(5)  # the answer was applied (old order: before the cancel)

        with mock.patch.object(reverie, "_reset_modules", reset), \
                mock.patch.object(server, "_load_run", lambda *a: None), \
                mock.patch.object(reverie.cli, "print_info"):
            server._switch_base("base_x")
        reverie._on_loop(lambda: None)  # what the loop still had queued has run
        reverie._on_loop(lambda: None)
        self.assertEqual(state, {})
        self.assertNotIn("A", claude_structure._persona_clients)  # its late answer goes nowhere
        self.assertEqual(getattr(server, "_thinking", {}), {})


class CarriedDuringBatchTest(unittest.TestCase):
    """/simulate builds the environment once per batch; a move the owner queued while the
    batch ran is applied at the next step's start and the resident walks from the new tile."""

    def test_move_queued_while_a_batch_runs_lands(self):
        desk = SimpleNamespace(_queue=[], public_world=lambda: {}, feed_add=lambda item: None)

        def apply(rs):
            for name, tile in desk._queue:
                rs.personas_tile[name] = tile
            desk._queue = []
        desk.apply_pending = apply

        class Carried(StepPersona):
            async def move(self, *a, **k):
                if not desk._queue and self.name == "A" and not getattr(self, "asked", False):
                    self.asked = True
                    desk._queue.append(("A", (30, 30)))  # /outside lands mid-batch
                return await super().move(*a, **k)

        server = make_step_server([Carried("A"), StepPersona("B")])
        server.sim_code, server.started, server.start_id = "sim", True, None
        server._get_desk = lambda: desk
        server.flask_app = Flask("t")
        server._setup_flask_routes()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with mock.patch.object(reverie.asyncio, "wait", until_parked(server)), \
                mock.patch.object(reverie, "SERVE", False), \
                mock.patch.object(reverie, "over_budget", return_value=False), \
                mock.patch.object(reverie.claude_structure, "llm_down", return_value=False), \
                mock.patch.object(reverie, "fs_temp_storage", tmp.name), \
                mock.patch.object(reverie, "fs_storage_runs", tmp.name), \
                mock.patch.object(reverie.emotions, "mood", return_value="calm"), \
                mock.patch.object(reverie.cli, "print_step_start"), \
                mock.patch.object(reverie.cli, "print_error"):
            body = server.flask_app.test_client().post("/simulate", json={"steps": 2}).get_json()
        self.assertEqual(body["steps_run"], 2)
        steps = server._pending_movements
        self.assertEqual(tuple(steps[0]["persona"]["A"]["movement"]), (11, 10))
        self.assertEqual(tuple(steps[1]["persona"]["A"]["movement"]), (31, 30))  # from (30, 30)
        self.assertEqual(tuple(server.personas_tile["A"]), (31, 30))
        self.assertEqual(tuple(steps[1]["persona"]["B"]["movement"]), (13, 10))


class LoopStartTest(unittest.TestCase):
    def test_two_callers_while_the_loop_starts_get_one_loop(self):
        gate, made = threading.Event(), []
        real_new = asyncio.new_event_loop

        def new_loop():
            loop = real_new()
            run = loop.run_forever

            def gated():
                gate.wait(5)  # the thread has started but the loop does not run yet
                run()
            loop.run_forever = gated
            made.append(loop)
            return loop

        got = []
        with mock.patch.object(claude_structure, "_loop", None), \
                mock.patch.object(claude_structure, "_loop_thread", None), \
                mock.patch.object(claude_structure.asyncio, "new_event_loop", new_loop), \
                mock.patch.object(claude_structure.atexit, "register"):
            first = threading.Thread(target=lambda: got.append(claude_structure._get_or_start_loop()))
            first.start()
            while not made:  # the first caller has made its loop
                time.sleep(0.001)
            second = threading.Thread(target=lambda: got.append(claude_structure._get_or_start_loop()))
            second.start()
            second.join(0.2)  # the old code answers at once; the fixed one waits for the loop
            gate.set()
            first.join(5)
            second.join(5)
        for loop in made:
            loop.call_soon_threadsafe(loop.stop)
        self.assertEqual(len(made), 1)
        self.assertIs(got[0], got[1])


if __name__ == "__main__":
    unittest.main()


class SlotPriorityTest(unittest.TestCase):
    """At concurrency 1 a freed slot goes to the most urgent call, not the first asked."""

    def test_a_freed_slot_goes_to_the_most_urgent_waiter_then_the_earliest(self):
        async def main():
            slots = claude_structure._Slots(1)
            await slots.acquire()  # a call is out
            order = []

            async def want(tag, priority):
                await slots.acquire(priority)
                order.append(tag)
                slots.release()
            tasks = [asyncio.ensure_future(want(tag, p)) for tag, p in
                     (("rutin-1", 2), ("rutin-2", 2), ("uyanan", 1), ("ziyaretçi", 0), ("rutin-3", 2))]
            await asyncio.sleep(0)
            tasks[1].cancel()  # a dropped waiter (another town loaded) is skipped
            await asyncio.sleep(0)
            slots.release()
            await asyncio.gather(*tasks, return_exceptions=True)
            return order
        self.assertEqual(asyncio.run(main()), ["ziyaretçi", "uyanan", "rutin-1", "rutin-3"])

    def test_who_goes_first(self):
        def scratch(**kw):
            base = dict(chatting_with=None, player_inbox=[], player_heard=[], sightings=[],
                        act_description="kahve içiyor", curr_time=datetime.datetime(2026, 12, 7, 10),
                        temperament={}, needs={})
            return SimpleNamespace(**{**base, **kw})
        priority = claude_structure.call_priority
        self.assertEqual(priority(scratch()), 2)
        self.assertEqual(priority(None), 2)
        self.assertEqual(priority(scratch(player_inbox=[("Ziyaretçi", "Merhaba")])), 0)
        self.assertEqual(priority(scratch(chatting_with="Hasan Yılmaz")), 0)
        self.assertEqual(priority(scratch(sightings=[{"text": "Buse birden burada belirdi"}])), 0)
        self.assertEqual(priority(scratch(act_description="yatakta uyuyor",
                                          curr_time=datetime.datetime(2026, 12, 7, 6))), 1)
