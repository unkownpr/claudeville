"""WP20: the whole town end to end. A real ReverieServer over a copy of the Çınarlı base,
a scripted model (FakeLLM, or the openai path over a faked HTTP call), real Flask routes.
No real Claude, network or MLX call; every run lives in a temporary folder.

Measures steps and calls, never seconds. A test that goes red here shows a production
defect: it is reported, its expectation is not loosened."""

import datetime
import json
import unittest
from unittest import mock
from collections import Counter
from pathlib import Path

from persona import diary, money, places
from persona import visitor as visitor_mod
from tests.fakes import DIARY_TEXT, TownRun, fail, tr_reply

BAKER, GROCER, TEAHOUSE_KEEPER = "Hasan Yılmaz", "Recep Şen", "Cemal Aydın"
TEACHER, RETIRED, STUDENT = "Zehra Erdem", "Halil Korkmaz", "Burak Yıldırım"
TILLS_N6 = {"Şen Bakkal": GROCER, "Has Fırın": BAKER, "Çınaraltı Kıraathane": TEAHOUSE_KEEPER}
LAG = datetime.timedelta(minutes=90)  # walking to a shift and the model's turn to ask


def at(hour, minute=0, day=8):
    return datetime.datetime(2026, 12, day, hour, minute)


class Base(unittest.TestCase):
    def town(self, **kw) -> TownRun:
        town = TownRun(**kw)
        self.addCleanup(town.close)
        return town

    @staticmethod
    def tile_sector(town, name):
        return town.server.maze.access_tile(town.server.personas_tile[name])["sector"]

    @staticmethod
    def calls_of(town, kind, name=None, since=0):
        return [prompt for (prompt, k, _), who in zip(town.llm.calls[since:], town.llm.personas[since:])
                if k == kind and (name is None or who == name)]

    @staticmethod
    def kind_counts(town):
        return Counter(k for _, k, _ in town.llm.calls)

    def snapshot(self, town):
        """What the residents keep: action, address, visitor box, notes."""
        return {name: (p.scratch.act_description, p.scratch.act_address, p.scratch.act_start_time)
                for name, p in town.server.personas.items()}

    def waiting(self, town, name):
        """The visitor's lines still waiting for the resident (box and the call in hand)."""
        s = town.server.personas[name].scratch
        return [text for _, text in list(s.player_inbox) + list(s.player_heard)]


# --- a. the morning ------------------------------------------------------------------------


class MorningTest(Base):
    def test_six_residents_live_a_morning(self):
        town = self.town()
        server = town.server
        self.assertEqual((server.step, server.curr_time), (0, at(5)))
        on_shift = Counter()
        while server.curr_time < at(12):
            moved = town.step(60)
            for out in moved:
                self.assertEqual(set(out["persona"]), set(server.personas))  # nobody dropped
            for name, persona in server.personas.items():
                window = town.shift_window(name)
                if window and server.curr_time >= window[0] + LAG:
                    on_shift[name] += 1
                    self.assertEqual(self.tile_sector(town, name), window[2], (name, server.curr_time))
                    self.assertEqual(persona.scratch.act_address.split(":")[1], window[2], name)
        self.assertEqual(set(on_shift), {BAKER, GROCER, TEAHOUSE_KEEPER, TEACHER, STUDENT})
        self.assertEqual(town.errors, [])  # no move failed, no save failed

        for name, persona in server.personas.items():
            address = persona.scratch.act_address
            self.assertTrue(address.startswith("Çınarlı:"), (name, address))
            self.assertIn(address, server.maze.address_tiles, name)
        registry = places.active()
        self.assertEqual(len(registry.sectors), 20)
        self.assertEqual(registry.service("Has Fırın"), "counter")
        self.assertEqual(dict(money.TILLS), TILLS_N6)
        for place, owner in money.TILLS.items():  # every counter has its keeper, who owns it
            self.assertIn(place, server.personas[owner].scratch.job["owns"])
            self.assertEqual(money.OWNERS[place], owner)

        counts = self.kind_counts(town)
        self.assertEqual(counts["plan"], 6)  # one plan per resident, none failed
        self.assertLessEqual(counts["step"], 400)  # skipping works: far under a call per step
        self.assertEqual(counts["diary"], 0)  # nobody went to bed yet

    def test_the_web_loop_runs_the_same_steps(self):
        town = self.town()
        self.assertEqual(town.start_web().status_code, 200)
        body = town.post("/simulate", {"steps": 5}).get_json()
        self.assertEqual((body["status"], body["steps_run"], body["current_step"]), ("ok", 5, 5))
        self.assertEqual(town.server.curr_time, at(5) + datetime.timedelta(seconds=50))
        self.assertEqual(town.errors, [])
        movement = Path(town.run_dir, "movement", "4.json")
        self.assertEqual(set(json.loads(movement.read_text())["persona"]), set(town.server.personas))


# --- b. save and load ----------------------------------------------------------------------


class SaveLoadTest(Base):
    def state(self, town):
        server = town.server
        return {
            "step": server.step,
            "time": server.curr_time,
            "tiles": dict(server.personas_tile),
            "money": {n: p.scratch.money for n, p in server.personas.items()},
            "diary": {n: list(p.diary_entries) for n, p in server.personas.items()},
            "talk": {n: list(p.scratch.player_talk) for n, p in server.personas.items()},
            "pending": {k: list(v) for k, v in money._pending_income.items()},
            "feed": town.feed(),
        }

    def test_a_restart_continues_the_same_town(self):
        town = self.town(start="December 8, 2026, 20:00:00")
        town.start_web()
        town.step(60)
        self.assertEqual(town.outside(type="say", name=TEAHOUSE_KEEPER, text="Merhaba").status_code, 200)
        town.step(3)
        self.assertEqual(town.outside(type="give", name=RETIRED, amount=50).status_code, 200)
        town.step_to(at(23, 30))
        self.assertTrue(town.feed_items("reply"))
        self.assertTrue(any(p.diary_entries for p in town.server.personas.values()))
        # an order left unsettled: its income is world state, not a resident's
        # (the bakery is shut at this hour and sells nothing, R6 #4: the hours are not what this tests)
        with mock.patch.object(money, "shop_open", return_value=True):
            self.assertEqual(town.outside(type="order", place="Has Fırın", item="meal").status_code, 200)
        self.assertTrue(money._pending_income)
        self.assertEqual(town.post("/save").get_json()["status"], "saved")
        before = self.state(town)
        world = json.loads(Path(town.run_dir, "reverie", "world.json").read_text())
        old_run = town.server.sim_code

        server = town.reopen()
        self.assertEqual(server.sim_code, old_run)
        after = self.state(town)
        self.assertEqual(after, before)  # step, clock, tiles, wallets, diaries, talk, income, feed
        self.assertEqual(after["feed"]["visitor"]["money"], 1000 - 50 - 60)
        self.assertEqual(len(after["feed"]["items"]), len(before["feed"]["items"]))
        server.save()
        self.assertEqual(json.loads(Path(town.run_dir, "reverie", "world.json").read_text()), world)

        town.start_web()  # a restarted server is locked until Başlat
        town.step(20)
        self.assertEqual(town.server.step, before["step"] + 20)
        self.assertEqual(town.errors, [])

    def test_a_broken_save_opens_a_new_run_and_keeps_the_old_folder(self):
        town = self.town()
        town.start_web()
        town.step(30)
        town.post("/save")
        old = Path(town.run_dir)
        broken = old / "personas" / GROCER / "bootstrap_memory" / "scratch.json"
        broken.write_text("{not json")

        server = town.reopen()
        self.assertNotEqual(server.sim_code, old.name)
        self.assertEqual(server.step, 0)
        self.assertEqual(len(server.personas), 6)
        self.assertTrue(old.is_dir())
        self.assertEqual(broken.read_text(), "{not json")
        self.assertTrue(any("Could not continue" in e for e in town.errors), town.errors)
        town.step(5)  # the new town lives
        self.assertEqual(server.step, 5)


# --- c. faults -----------------------------------------------------------------------------


class FaultTest(Base):
    NOT_JSON = "Üzgünüm, şu an cevap veremiyorum."
    NULLS = json.dumps({"continuing": None, "action": None, "social": None, "thoughts": None,
                        "feelings": None, "visitor_reply": None})

    def window(self, town, fault, steps=120):
        """Grocer at the till at 08:20 with a visitor's line and an order note waiting; then
        `steps` steps in which every step call gets `fault`. Returns (snapshot before, calls made)."""
        town.start_web()
        town.step_to(at(8, 20))
        self.assertEqual(town.outside(type="say", name=GROCER, text="Merhaba").status_code, 200)
        self.assertEqual(town.outside(type="order", place="Şen Bakkal", item="snack").status_code, 200)
        before = self.snapshot(town)
        mark = len(town.llm.calls)
        town.override = lambda prompt, kind, schema, name: fault if kind == "step" else None
        town.step(steps)
        return before, self.calls_of(town, "step", since=mark)

    def test_failed_calls_keep_action_box_and_notes(self):
        for error in ("timeout", "transport"):
            with self.subTest(error=error):
                town = self.town()
                before, calls = self.window(town, fail(error))
                self.assertTrue(calls)  # the model was asked and failed
                self.assertEqual(town.errors, [])
                grocer = town.server.personas[GROCER]
                self.assertEqual(self.snapshot(town), before)  # nobody's action changed
                self.assertEqual(self.waiting(town, GROCER), ["Merhaba"])
                self.assertEqual(town.feed_items("reply"), [])
                self.assertEqual(grocer._notes, ["Ziyaretçi atıştırmalık sipariş verdi (20 TL)."])
                # the model comes back: the line is answered and the note is told, once
                town.override = None
                mark = len(town.llm.calls)
                town.step(60)
                self.assertTrue(town.feed_items("reply"))
                self.assertEqual(self.waiting(town, GROCER), [])
                told = [p for p in self.calls_of(town, "step", GROCER, mark) if "sipariş verdi" in p]
                self.assertEqual(len(told), 1)

    def test_unusable_answers_never_crash_and_keep_the_action(self):
        for label, answer in (("not json", self.NOT_JSON), ("null fields", self.NULLS)):
            with self.subTest(answer=label):
                town = self.town()
                before, calls = self.window(town, answer)
                self.assertTrue(calls)
                self.assertEqual(town.errors, [])
                self.assertEqual(self.snapshot(town), before)
                # the visitor is not left hanging: two put-backs, then a plain "no answer"
                replies = town.feed_items("reply")
                self.assertEqual([r["text"] for r in replies], [visitor_mod.NO_REPLY])
                self.assertEqual(self.waiting(town, GROCER), [])

    def test_a_failed_plan_stays_pending_and_is_asked_three_times_at_most(self):
        for error in ("timeout",):
            with self.subTest(error=error):
                town = self.town()
                town.override = lambda prompt, kind, schema, name: fail(error) if kind == "plan" else None
                town.step(1)
                for name, persona in town.server.personas.items():
                    self.assertEqual(persona.scratch.day_plan_pending, {"kind": "First day", "tries": 1}, name)
                town.step_to(at(9))  # the sleepers ask again once they are up
                self.assertEqual(town.errors, [])
                for name, persona in town.server.personas.items():
                    self.assertEqual(len(self.calls_of(town, "plan", name)), 3, name)
                    self.assertFalse(getattr(persona.scratch, "day_plan_pending", None), name)
                    self.assertTrue(persona.scratch.f_daily_schedule, name)  # the code-built day

    def test_five_failures_stop_the_clock_until_the_model_answers_again(self):
        town = self.town(provider="openai")
        cs = town.cs
        self.assertEqual(town.start_web().status_code, 200)
        town.step_to(at(8, 20))
        self.assertFalse(cs.llm_down())
        town.override = lambda prompt, kind, schema, name: fail("timeout") if kind == "step" else None
        town.step_to(at(9, 0))
        self.assertTrue(cs.llm_down())
        self.assertEqual(cs.llm_stats()["last_error"], "timeout")

        town.probe_ok = False
        before = (town.server.step, town.server.curr_time, len(town.llm.calls))
        body = town.post("/simulate", {"steps": 3}).get_json()
        self.assertEqual((body["status"], body["steps_run"]), ("llm_down", 0))
        self.assertTrue(body["message"])
        self.assertEqual((town.server.step, town.server.curr_time, len(town.llm.calls)), before)
        self.assertTrue(town.server.started)
        self.assertFalse(town.server._step_lock.locked())

        town.probe_ok = True
        town.override = None
        body = town.post("/simulate", {"steps": 3}).get_json()
        self.assertEqual((body["status"], body["steps_run"]), ("ok", 3))
        self.assertFalse(cs.llm_down())
        self.assertEqual(town.server.step, before[0] + 3)


# --- d. the visitor ------------------------------------------------------------------------


class VisitorTest(Base):
    def at_nine(self):
        town = self.town(start="December 8, 2026, 09:00:00")
        town.start_web()
        town.step(60)
        return town

    def test_a_line_to_a_resident_is_answered_in_turkish_within_three_steps(self):
        town = self.at_nine()
        self.assertEqual(town.outside(type="say", name=GROCER, text="Merhaba, bir şey sorabilir miyim?").status_code, 200)
        said = []
        for _ in range(3):
            said += [m["persona"][n]["chat"] for m in town.step(1) for n in m["persona"]]
            if town.feed_items("reply"):
                break
        replies = town.feed_items("reply")
        self.assertEqual([(r["name"], r["text"]) for r in replies], [(GROCER, tr_reply(GROCER))])
        self.assertTrue(any(c in replies[0]["text"] for c in "çğıöşü"))
        self.assertLessEqual(len(replies[0]["text"]), visitor_mod.MAX_REPLY)
        # the reply lives in the visitor's feed and talk only, never in town speech
        for persona in town.server.personas.values():
            self.assertFalse(persona.scratch.chat, persona.name)
            self.assertNotIn(replies[0]["text"], json.dumps(persona.scratch.chat))
        self.assertFalse([c for c in said if c])
        self.assertEqual([i for i in town.feed()["items"] if i["type"] == "social"], [])
        self.assertEqual(town.server.personas[GROCER].scratch.player_talk[-1], [GROCER, tr_reply(GROCER)])

    def test_an_answer_in_the_social_field_does_not_reach_the_town(self):
        town = self.at_nine()
        leaked = "Merhaba ziyaretçi, hoş geldin!"
        wrong = json.dumps({"continuing": True, "social": {
            "wants_to_talk": True, "target": None, "conversation_line": leaked}}, ensure_ascii=False)
        town.override = lambda prompt, kind, schema, name: \
            wrong if kind == "step" and "=== ZİYARETÇİ ===" in prompt else None
        town.outside(type="say", name=GROCER, text="Merhaba")
        outputs = []
        for _ in range(3):
            outputs += town.step(1)
        for persona in town.server.personas.values():
            self.assertFalse(persona.scratch.chat, persona.name)
        for out in outputs:
            for name, row in out["persona"].items():
                self.assertNotIn(leaked, json.dumps(row.get("chat")), name)
        self.assertNotIn(leaked, json.dumps(town.feed()["items"], ensure_ascii=False))
        # two put-backs and the third call: the visitor gets the plain "no answer"
        self.assertEqual([r["text"] for r in town.feed_items("reply")], [visitor_mod.NO_REPLY])

    def test_give_moves_money_from_the_visitor_to_the_resident(self):
        town = self.at_nine()
        halil = town.server.personas[RETIRED].scratch
        before = halil.money
        self.assertEqual(town.outside(type="give", name=RETIRED, amount=40, text="999 TL").status_code, 200)
        self.assertEqual(halil.money, before + 40)
        self.assertEqual(town.feed()["visitor"]["money"], 960)
        gives = town.feed_items("give")
        self.assertEqual([(g["name"], g["amount"]) for g in gives], [(RETIRED, 40)])
        town.step(30)  # the wallet is not touched again by the town
        self.assertEqual(town.feed()["visitor"]["money"], 960)

    def test_an_order_pays_the_till_keeper(self):
        town = self.at_nine()
        grocer = town.server.personas[GROCER].scratch
        before = grocer.money
        price = places.active().price("Şen Bakkal", "meal")
        self.assertEqual(town.outside(type="order", place="Şen Bakkal", item="meal").status_code, 200)
        self.assertEqual(town.feed()["visitor"]["money"], 1000 - price)
        orders = town.feed_items("order")
        self.assertEqual([(o["place"], o["item"], o["price"], o["owner"]) for o in orders],
                         [("Şen Bakkal", "meal", price, GROCER)])
        self.assertEqual(money._pending_income[GROCER], [("Ziyaretçi", price, "Şen Bakkal")])
        town.step(30)
        self.assertEqual(money._pending_income.get(GROCER), None)  # settled into the wallet
        self.assertGreaterEqual(grocer.money, before + price)
        self.assertEqual(town.feed()["visitor"]["money"], 1000 - price)

    def test_an_event_reaches_every_resident_and_a_cancel_takes_it_back(self):
        town = self.at_nine()
        text = "Akşam Arasta'da pazar kurulacak"
        self.assertEqual(town.outside(type="event", text=text).status_code, 200)
        mark = len(town.llm.calls)
        for persona in town.server.personas.values():
            self.assertEqual(len(persona.scratch.town_news), 1, persona.name)
            self.assertIn(text, persona.scratch.town_news[0])
        self.assertEqual([e["text"] for e in town.feed()["events"]], [text])
        told = set()
        for _ in range(30):
            town.step(5)
            told = {name for name in town.server.personas
                    if any(text in p for p in self.calls_of(town, "step", name, mark))}
            if told == set(town.server.personas):
                break
        self.assertEqual(told, set(town.server.personas))

        event_id = town.feed()["events"][0]["id"]
        self.assertEqual(town.outside(type="event_cancel", id=event_id).status_code, 200)
        self.assertEqual(town.feed()["events"], [])
        self.assertEqual(len(town.feed_items("event_cancel")), 1)
        for persona in town.server.personas.values():
            self.assertEqual(persona.scratch.town_news, [], persona.name)
        mark = len(town.llm.calls)
        town.step(150)
        self.assertGreater(len(town.llm.calls), mark)  # the town went on asking the model
        self.assertEqual([p for p in self.calls_of(town, "step", since=mark) if text in p], [])
        self.assertEqual(town.errors, [])


# --- e. the local provider -----------------------------------------------------------------


class LocalProviderTest(Base):
    """One evening and night over the openai path: plan, steps, dream, diary, next morning."""

    @classmethod
    def setUpClass(cls):
        cls.world = TownRun(http=True, start="December 8, 2026, 20:00:00")
        cls.addClassCleanup(cls.world.close)
        assert cls.world.start_web().status_code == 200  # the real probe over the fake wire
        cls.world.requests.clear()
        cls.world.step_to(at(8, 0, day=9))

    def test_requests_carry_system_schema_and_no_thinking(self):
        town = self.world
        requests = town.requests
        self.assertGreater(len(requests), 20)
        for body in requests:
            self.assertEqual(body["messages"][0]["role"], "system")
            self.assertTrue(body["messages"][0]["content"].strip())
            self.assertEqual(body["chat_template_kwargs"], {"enable_thinking": False})
            self.assertEqual(body["model"], "fake/model")
        shaped = [b for b in requests if "response_format" in b]
        for body in shaped:
            fmt = body["response_format"]
            self.assertEqual(fmt["type"], "json_schema")
            self.assertEqual(fmt["json_schema"]["schema"]["type"], "object")
        steps = [b for b in shaped if "continuing" in b["response_format"]["json_schema"]["schema"]["properties"]]
        self.assertTrue(steps)
        sector = steps[0]["response_format"]["json_schema"]["schema"]["properties"]["action"][
            "properties"]["location"]["properties"]["sector"]
        self.assertIn("Has Fırın", json.dumps(sector, ensure_ascii=False))
        plain = [b for b in requests if "response_format" not in b]
        self.assertTrue(plain)  # the dream and the diary ask for prose
        self.assertEqual(len(shaped) + len(plain), len(requests))
        self.assertEqual(town.errors, [])

    def test_no_session_and_no_compaction(self):
        town = self.world
        town.cs.ClaudeSDKClient.assert_not_called()
        self.assertEqual(town.cs._persona_clients, {})
        self.assertEqual(town.cs._persona_initialized, {})
        for body in town.requests:  # every request is one plain turn: system + the prompt
            self.assertEqual([m["role"] for m in body["messages"]], ["system", "user"])

    def test_every_call_is_a_line_in_llm_calls_jsonl(self):
        town = self.world
        rows = [json.loads(line) for line in Path(town.run_dir, "llm_calls.jsonl").read_text().splitlines()]
        self.assertEqual(len(rows), len(town.requests))  # none retried: every answer was usable
        self.assertEqual({r["provider"] for r in rows}, {"openai"})
        self.assertEqual({r["model"] for r in rows}, {"fake/model"})
        self.assertEqual({r["kind"] for r in rows}, {"step", "plan", "text", "diary"})
        self.assertTrue(all(r["ok"] and r["error"] is None for r in rows))
        self.assertTrue(all(r["in_tokens"] == 20 and r["out_tokens"] == 8 for r in rows))
        self.assertEqual({r["persona"] for r in rows}, set(town.server.personas))

    def test_yesterdays_diary_comes_back_in_the_system_message(self):
        town = self.world
        for name in (BAKER, GROCER, TEAHOUSE_KEEPER, TEACHER, RETIRED):
            self.assertEqual(town.server.personas[name].scratch.diary_yesterday, DIARY_TEXT, name)
        morning = [b for b in town.requests if "DÜNKÜ GÜNLÜĞÜN" in b["messages"][0]["content"]]
        self.assertTrue(morning)
        self.assertTrue(all(DIARY_TEXT in b["messages"][0]["content"] for b in morning))


class LocalThinkTest(Base):
    def test_a_think_block_is_dropped_and_the_answer_is_acted_on(self):
        town = self.town(http=True, start="December 8, 2026, 20:00:00")
        self.assertEqual(town.start_web().status_code, 200)
        town.requests.clear()
        thinking = "<think>Önce düşüneyim; ne yapmalıyım?</think>\n"
        sent = []

        def think_once(prompt, kind, schema, name):
            if kind == "step" and name == BAKER and not sent:
                sent.append(name)
                return thinking + town.scripted(prompt, kind, name)
            return None

        town.override = think_once
        town.step(60)
        self.assertEqual(sent, [BAKER])
        rows = [json.loads(line) for line in Path(town.run_dir, "llm_calls.jsonl").read_text().splitlines()]
        self.assertEqual(len(rows), len(town.requests))  # no second try: the answer was usable
        self.assertTrue(all(r["ok"] for r in rows))
        self.assertIsNone(town.server.personas[BAKER].unified_client.last_error)
        self.assertEqual(town.errors, [])


# --- f. diaries ----------------------------------------------------------------------------


class DiaryNightTest(Base):
    """One evening, night and morning with the scripted model that always answers."""

    @classmethod
    def setUpClass(cls):
        cls.world = TownRun(start="December 8, 2026, 20:00:00")
        cls.addClassCleanup(cls.world.close)
        cls.world.start_web()
        cls.world.step_to(at(8, 0, day=9))

    def test_every_resident_leaves_one_entry_for_the_night_and_the_page_reads_it(self):
        town = self.world
        self.assertEqual(town.errors, [])
        for name, persona in town.server.personas.items():
            dates = [e["date"] for e in persona.diary_entries]
            self.assertEqual(dates, ["2026-12-08"], name)  # one entry, for the evening's date
            self.assertEqual(persona.diary_entries[0]["text"], DIARY_TEXT, name)
            self.assertFalse(persona.scratch.diary_pending, name)
            body = town.client.get(f"/diary?name={name}").get_json()
            self.assertEqual(body, {"name": name, "entries": persona.diary_entries})
        asked = Counter(who for (_, k, _), who in zip(town.llm.calls, town.llm.personas) if k == "diary")
        self.assertEqual(asked, Counter({name: 1 for name in town.server.personas}))  # one call each

    def test_the_next_morning_everyone_who_went_to_bed_before_midnight_remembers_yesterday(self):
        for name in (BAKER, GROCER, TEAHOUSE_KEEPER, TEACHER, RETIRED):
            self.assertEqual(self.world.server.personas[name].scratch.diary_yesterday, DIARY_TEXT, name)

    def test_a_bedtime_after_midnight_is_remembered_the_next_morning_too(self):
        """The student goes to bed at 01:00 (sleep_hours [1, 8]); his entry belongs to the night
        of the 8th and must be what the 9th remembers."""
        student = self.world.server.personas[STUDENT]
        self.assertEqual([(e["date"], e["time"]) for e in student.diary_entries], [("2026-12-08", "01:00")])
        self.assertEqual(student.scratch.diary_yesterday, DIARY_TEXT)


class DiaryFailureTest(Base):
    def test_a_failing_diary_call_holds_the_night_then_leaves_the_fallback_line(self):
        town = self.town(start="December 8, 2026, 20:00:00")
        # the student sleeps with everyone else, so the whole town can skip the night
        town.server.personas[STUDENT].scratch.temperament["sleep_hours"] = [22, 8]
        town.override = lambda prompt, kind, schema, name: fail("timeout") if kind == "diary" else None
        town.step_to(at(23, 30))
        town.step_to(at(3, 0, day=9), limit=5000)
        self.assertEqual(town.errors, [])
        asked = Counter(who for (_, k, _), who in zip(town.llm.calls, town.llm.personas) if k == "diary")
        self.assertEqual(asked, Counter({name: diary.MAX_TRIES for name in town.server.personas}))
        for name, persona in town.server.personas.items():
            self.assertEqual([(e["date"], e["text"]) for e in persona.diary_entries],
                             [("2026-12-08", diary.FALLBACK)], name)
            self.assertFalse(persona.scratch.diary_pending, name)
        # the night waited for the lines, then it was skipped
        self.assertTrue(town.skips)
        self.assertFalse([s for s in town.skips if s["diary_owed"]], town.skips)

    def test_a_diary_call_that_recovers_in_time_writes_the_real_entry(self):
        town = self.town(start="December 8, 2026, 20:00:00")
        failed = Counter()

        def flaky(prompt, kind, schema, name):
            if kind == "diary" and failed[name] < 2:
                failed[name] += 1
                return fail("transport")
            return None

        town.override = flaky
        town.step_to(at(1, 30, day=9))
        for name, persona in town.server.personas.items():
            self.assertEqual([e["text"] for e in persona.diary_entries], [DIARY_TEXT], name)


if __name__ == "__main__":
    unittest.main()
