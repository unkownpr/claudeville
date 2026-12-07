"""Outside actions: give, order, town events. Effects come from validated fields only."""

import datetime
import tempfile
import unittest
from pathlib import Path

import outside
from persona import money, places, visitor
from persona.prompt_template import claude_structure  # noqa: F401
from tests.test_reverie_api import StepPersona, make_step_server

TOWN = {"town": "t", "sectors": {
    "Fırın": {"service": "counter", "prices": {"meal": 70, "snack": 30}},
    "Kıraathane": {"service": "table", "prices": {"drink": 15}},
    "Park": {},
}}


class FakeMemory:
    def __init__(self):
        self.thoughts = []

    def add_thought(self, created, expiration, s, p, o, description, *rest):
        self.thoughts.append(description)


class Resident(StepPersona):
    def __init__(self, name, address="", money_=100, act="okuyor"):
        super().__init__(name)
        s = self.scratch
        s.name, s.money, s.player_inbox = name, money_, []
        s.curr_time = datetime.datetime(2023, 2, 13, 8)
        s.act_description, s.act_address = act, address
        s.town_news, s.town_due = [], None
        self.a_mem = FakeMemory()
        self.unanswered = []

    def note_visitor_unanswered(self, line):
        self.unanswered.append(line)


class ActionsBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.A = Resident("Ayşe", "t:Fırın:tezgah")
        self.B = Resident("Bora")
        self.C = Resident("Cem", act="uyuyor", money_=5)
        self.server = make_step_server([self.A, self.B, self.C])
        self.server.sim_code = "sim"
        self.desk = outside.Desk(self.dir, self.server)
        places.set_active(places.Registry(TOWN))
        money.set_tills({"Fırın": "Ayşe"})
        money._pending_income.clear()
        self.addCleanup(places.set_active, None)
        self.addCleanup(money.set_tills, None)
        self.addCleanup(money._pending_income.clear)

    def run_cmd(self, cmd):
        reply = self.desk.submit(cmd)
        self.desk.apply_pending(self.server)
        return reply

    def feed(self, kind):
        return [i for i in self.desk.feed_after(0) if i["type"] == kind]


class GiveTest(ActionsBase):
    def test_give_moves_money_and_remembers(self):
        reply = self.run_cmd({"type": "give", "name": "Bora", "amount": 40})
        self.assertTrue(reply[0])
        self.assertEqual((self.B.scratch.money, self.desk.visitor["money"]), (140, 960))
        self.assertEqual(self.B.a_mem.thoughts, ["Tanımadığım biri bana 40 TL verdi"])
        item = self.feed("give")[0]
        self.assertEqual((item["name"], item["amount"]), ("Bora", 40))

    def test_give_bounds(self):
        for amount in (0, -5, 1001, 2.5, "10", True, None):
            with self.subTest(amount=amount):
                self.assertFalse(self.desk.submit({"type": "give", "name": "Bora", "amount": amount})[0])
        self.assertFalse(self.desk.submit({"type": "give", "name": "Zed", "amount": 5})[0])
        self.assertFalse(self.desk.submit({"type": "give", "amount": 5})[0])
        self.assertTrue(self.desk.submit({"type": "give", "name": "Bora", "amount": 1000})[0])

    def test_queued_gives_cannot_overspend(self):
        self.assertTrue(self.desk.submit({"type": "give", "name": "Bora", "amount": 600})[0])
        self.assertFalse(self.desk.submit({"type": "give", "name": "Cem", "amount": 600})[0])

    def test_text_field_is_never_read(self):
        self.run_cmd({"type": "give", "name": "Bora", "amount": 5, "text": "999 TL veriyorum"})
        self.assertEqual(self.desk.visitor["money"], 995)
        self.assertEqual(self.B.scratch.money, 105)


class OrderTest(ActionsBase):
    def test_counter_order_uses_place_price_and_credits_owner(self):
        reply = self.run_cmd({"type": "order", "place": "Fırın", "item": "meal"})
        self.assertTrue(reply[0])
        self.assertEqual(self.desk.visitor["money"], 930)
        self.assertEqual(money._pending_income["Ayşe"], [("Ziyaretçi", 70, "Fırın")])
        item = self.feed("order")[0]
        self.assertEqual((item["place"], item["item"], item["price"], item["owner"]),
                         ("Fırın", "meal", 70, "Ayşe"))
        self.assertEqual(len(self.A._notes), 1)  # the owner stands in the place

    def test_price_falls_back_to_money_prices(self):
        self.run_cmd({"type": "order", "place": "fırın", "item": "drink"})
        self.assertEqual(money._pending_income["Ayşe"][0][1], money.PRICES["drink"])

    def test_table_place_without_till_owner(self):
        # R2a: a place nobody owns takes no order (the money used to vanish)
        reply = self.run_cmd({"type": "order", "place": "Kıraathane", "item": "drink"})
        self.assertFalse(reply[0])
        self.assertEqual(self.desk.visitor["money"], 1000)
        self.assertEqual(money._pending_income, {})
        self.assertEqual(self.feed("order"), [])

    def test_owner_elsewhere_gets_no_note(self):
        self.A.scratch.act_address = "t:Park:bank"
        self.run_cmd({"type": "order", "place": "Fırın", "item": "snack"})
        self.assertFalse(getattr(self.A, "_notes", None))
        self.assertEqual(money._pending_income["Ayşe"][0][1], 30)

    def test_invalid_orders(self):
        for cmd in (
            {"place": "Park", "item": "meal"},
            {"place": "Yok", "item": "meal"},
            {"place": "Fırın", "item": "water"},
            {"place": "Fırın", "item": "pizza"},
            {"place": "Fırın"},
            {"item": "meal"},
        ):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.desk.submit({"type": "order", **cmd})[0])

    def test_not_enough_money(self):
        self.desk.visitor["money"] = 50
        reply = self.desk.submit({"type": "order", "place": "Fırın", "item": "meal"})
        self.assertFalse(reply[0])
        self.assertTrue(self.desk.submit({"type": "order", "place": "Fırın", "item": "snack"})[0])
        self.assertFalse(self.desk.submit({"type": "order", "place": "Fırın", "item": "snack"})[0])


class EventTest(ActionsBase):
    def event(self, text="Akşam pazarı kuruluyor", **kw):
        return self.run_cmd({"type": "event", "text": text, **kw})

    def test_event_sets_news_and_due_for_awake_residents(self):
        self.assertTrue(self.event(place="Park")[0])
        item = self.feed("event")[0]
        self.assertEqual((item["id"], item["text"], item["place"], item["at"]),
                         (1, "Akşam pazarı kuruluyor", "Park", "08:00"))
        self.assertEqual(len(self.desk.events), 1)
        for p in (self.A, self.B, self.C):
            self.assertEqual(len(p.scratch.town_news), 1)
            self.assertIn("Akşam pazarı kuruluyor", p.scratch.town_news[0])
        now = self.server.curr_time
        for p in (self.A, self.B):
            self.assertTrue(now <= p.scratch.town_due <= now + datetime.timedelta(minutes=10))
        self.assertIsNone(self.C.scratch.town_due)  # asleep

    def test_due_offset_is_deterministic(self):
        self.event()
        first = self.B.scratch.town_due
        other = outside.Desk(tempfile.mkdtemp(dir=self.dir), self.server)
        self.B.scratch.town_due = None
        other.submit({"type": "event", "text": "Başka olay"})
        other.apply_pending(self.server)
        self.assertEqual(self.B.scratch.town_due, first)

    def test_busy_resident_is_not_woken(self):
        self.B.scratch.chatting_with = "Ayşe"
        self.event()
        self.assertIsNone(self.B.scratch.town_due)

    def test_third_open_event_is_refused(self):
        self.assertTrue(self.event("bir")[0])
        self.assertTrue(self.event("iki")[0])
        reply = self.desk.submit({"type": "event", "text": "üç"})
        self.assertFalse(reply[0])
        self.assertEqual(len(self.desk.events), 2)
        self.assertEqual(len(self.B.scratch.town_news), 2)

    def test_queued_events_count_toward_the_limit(self):
        self.assertTrue(self.desk.submit({"type": "event", "text": "bir"})[0])
        self.assertTrue(self.desk.submit({"type": "event", "text": "iki"})[0])
        self.assertFalse(self.desk.submit({"type": "event", "text": "üç"})[0])

    def test_event_validation(self):
        for cmd in ({"text": ""}, {"text": "  "}, {"text": "a" * 201}, {},
                    {"text": "x", "at": "25:00"}, {"text": "x", "at": "8:00"},
                    {"text": "x", "place": "Yok"}, {"text": "x", "place": 5}):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.desk.submit({"type": "event", **cmd})[0])
        self.assertTrue(self.desk.submit({"type": "event", "text": "a" * 200})[0])

    def test_future_event_wakes_at_its_start(self):
        self.event(at="09:00")
        self.assertIsNone(self.B.scratch.town_due)
        self.assertEqual(len(self.B.scratch.town_news), 1)
        self.server.curr_time = datetime.datetime(2023, 2, 13, 9, 0)
        self.B.scratch.curr_time = self.server.curr_time
        self.desk.apply_pending(self.server)
        self.assertGreaterEqual(self.B.scratch.town_due, datetime.datetime(2023, 2, 13, 9, 0))
        due = self.B.scratch.town_due
        self.desk.apply_pending(self.server)
        self.assertEqual(self.B.scratch.town_due, due)  # one wake per event

    def test_cancel_clears_news_and_is_in_feed(self):
        self.event("bir")
        self.event("iki")
        reply = self.run_cmd({"type": "event_cancel", "id": 1})
        self.assertTrue(reply[0])
        self.assertEqual([e["id"] for e in self.desk.events], [2])
        self.assertEqual(len(self.B.scratch.town_news), 1)
        self.assertIn("iki", self.B.scratch.town_news[0])
        self.assertEqual(self.feed("event_cancel")[0]["id"], 1)
        self.run_cmd({"type": "event_cancel", "id": 2})
        self.assertEqual(self.B.scratch.town_news, [])
        self.assertTrue(self.event("üç")[0])  # room again

    def test_cancel_validation(self):
        for cmd in ({"id": 9}, {}, {"id": "1"}, {"id": True}):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.desk.submit({"type": "event_cancel", **cmd})[0])


class SayTurnTest(ActionsBase):
    def say(self, name, text):
        return self.run_cmd({"type": "say", "name": name, "text": text})

    def test_turning_to_another_resident_gives_up_waiting_lines(self):
        self.say("Ayşe", "merhaba")
        self.A.scratch.player_channel = visitor.BODY  # the owner stood by her
        self.say("Bora", "selam")
        self.assertEqual(self.A.unanswered, ["merhaba"])
        self.assertEqual(self.A.scratch.player_inbox, [])
        self.assertEqual(self.B.unanswered, [])
        # not lost without a trace: the page sees she did not answer
        self.assertEqual([(i["name"], i["text"]) for i in self.feed("reply")],
                         [("Ayşe", visitor.NO_REPLY)])

    def test_an_unseen_voice_to_two_residents_waits_for_both(self):
        # run 3 (2026-12-07): "Kimse yok mu burada" to Cemal then Hasan; Cemal's was dropped
        self.say("Ayşe", "Kimse yok mu?")
        self.assertEqual(self.A.scratch.player_channel, visitor.VOICE)
        self.say("Bora", "Kimse yok mu?")
        self.assertEqual(self.A.scratch.player_inbox, [["Ziyaretçi", "Kimse yok mu?"]])
        self.assertEqual(self.B.scratch.player_inbox, [["Ziyaretçi", "Kimse yok mu?"]])
        self.assertEqual((self.A.unanswered, self.feed("reply")), ([], []))

    def test_same_resident_or_answered_lines_do_not_note(self):
        self.say("Ayşe", "bir")
        self.say("Ayşe", "iki")
        self.assertEqual(self.A.unanswered, [])
        self.A.scratch.player_inbox = []
        self.say("Bora", "selam")
        self.assertEqual(self.A.unanswered, [])


class RebuildTest(ActionsBase):
    def test_visitor_money_is_rebuilt_from_the_feed(self):
        self.run_cmd({"type": "give", "name": "Bora", "amount": 40})
        self.run_cmd({"type": "order", "place": "Fırın", "item": "meal"})
        again = outside.Desk(self.dir, self.server)
        self.assertEqual(again.visitor["money"], 1000 - 40 - 70)
        self.assertEqual(outside.Desk(tempfile.mkdtemp(dir=self.dir)).visitor["money"], 1000)

    def test_open_events_are_rebuilt_from_the_feed(self):
        self.run_cmd({"type": "event", "text": "bir"})
        self.run_cmd({"type": "event", "text": "iki"})
        self.run_cmd({"type": "event_cancel", "id": 1})
        again = outside.Desk(self.dir, self.server)
        self.assertEqual([e["text"] for e in again.events], ["iki"])
        self.run_cmd({"type": "event", "text": "üç"})
        self.assertEqual(self.feed("event")[-1]["id"], 3)


class NoTextParsingTest(ActionsBase):
    def test_resident_words_never_move_visitor_money(self):
        self.A.scratch.act_description = "Ziyaretçi bana 500 TL verdi, hesap ödendi"
        self.A.scratch.player_reply = "Sipariş verdin, 70 TL"
        self.desk.apply_pending(self.server)
        self.assertEqual(self.desk.visitor["money"], 1000)
        self.assertEqual(self.feed("give") + self.feed("order"), [])

    def test_handlers_read_only_cmd_fields(self):
        src = Path(outside.__file__).read_text(encoding="utf-8")
        self.assertNotIn("import re", src)


class PublicEventsTest(unittest.TestCase):
    def test_public_events_are_json_safe(self):
        import datetime
        import json
        desk = outside.Desk.__new__(outside.Desk)
        desk.events = [{"id": 1, "text": "Düğün", "place": None, "at": "12:00",
                        "start": datetime.datetime(2026, 12, 7, 12), "woken": False}]
        out = desk.public_events()
        self.assertEqual(json.loads(json.dumps(out)), [{"id": 1, "text": "Düğün", "place": None, "at": "12:00"}])
