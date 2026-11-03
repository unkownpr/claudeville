"""Regression tests for the B14a/b review (inceleme-b14, items 1-9): a served guest
blocked after a walk inside the cafe, the slot in progress marked done, plan slots
that merely mention someone, a plain question taken for an offer, a silent-pair nudge
repeated after every reset, a handover and a promise in one sentence, an aorist
promise billed, an absent owner named as serving, and a host-only farewell.
No real Claude calls."""

from unittest import mock

from persona import money
from persona.prompt_template import claude_structure as cs
from persona.prompt_template.claude_structure import ActionDecision, SocialDecision
from tests.test_persona import make_persona
from tests.test_yasam_tur2 import server_with, talking
from tests.test_yasam_tur7 import sync
from tests.test_yasam_tur9a import COUNTER, ISA, KLAUS, MARIA, MIN, OWNERS, Ville, wallet
from tests.test_yasam_tur14a import CAFE, Owned, at, body, owner_here, step
from tests.test_yasam_tur14b import LIBRARY, TOILET, Town, mute_pair, resident

T0 = at(10, 0)


# --------------------------------------------------------------------------- 1. walk inside

class ServedSurvivesWalkInsideTest(Owned):
    """#1: a walk to the toilet inside the cafe keeps the serving of the visit."""

    def served_maria(self):
        isa = owner_here()
        maria = body(wallet(MARIA, "masada oturuyor", CAFE, at=T0), hunger=60)
        money.update(maria, OWNERS)
        money.served(isa, "Buyur Maria, kahven sıcacık.", MARIA)
        self.assertEqual(maria.money, 500 - money.DRINK_PRICE)
        return isa, maria

    def test_toilet_walk_and_back_still_drinks_once_billed(self):
        isa, maria = self.served_maria()
        maria.planned_path = [(12, 1)]
        step(maria, "tuvalete gidiyor", address=TOILET)
        maria.planned_path = []
        step(maria, "kafenin banyosunda ihtiyacını gideriyor", address=TOILET)
        maria.planned_path = [(3, 1)]
        step(maria, "masasına dönüp kahvesini içiyor", address=CAFE)
        self.assertEqual(money.unserved(isa), [])
        maria.planned_path = []
        step(maria, "masasına dönüp kahvesini içiyor", address=CAFE)
        self.assertTrue(money.may_eat(maria, "drink"))
        self.assertEqual(maria.money, 500 - money.DRINK_PRICE)
        self.assertEqual(money.unserved(isa), [])
        self.assertIsNotNone(money._guests["Hobbs Cafe"][MARIA]["served"])

    def test_leaving_the_place_still_ends_the_entry(self):
        _isa, maria = self.served_maria()
        maria.planned_path = [(16, 1)]
        step(maria, "yurda yürüyor", address="the Ville:Dorm:common room")
        self.assertNotIn(MARIA, money._guests.get("Hobbs Cafe", {}))

    def test_what_was_paid_this_visit_may_be_eaten(self):
        _isa, maria = self.served_maria()
        money._guests["Hobbs Cafe"][MARIA]["served"] = None  # lost entry state
        self.assertTrue(money.may_eat(maria, "drink"))
        self.assertFalse(money.may_eat(maria, "meal"))


# --------------------------------------------------------------------------- 2. in progress

class SlotInProgressNotDoneTest(Owned):
    """#2: the action under way is not "done" for its own slot."""

    BATTER = "mutfakta yarınki parti için kek hamurunu hazırlıyor"

    def scratch(self, done):
        return wallet(ISA, self.BATTER, COUNTER, at=at(13, 40), act_start_time=at(13, 35),
                      done_today=done)

    def test_current_action_is_not_done(self):
        s = self.scratch([(at(13, 35), self.BATTER)])
        self.assertEqual(cs._already_done(s, "yarınki parti için kek hamurunu hazırlamak"), "")

    def test_earlier_batter_is_still_done(self):
        s = self.scratch([(at(11, 31), self.BATTER), (at(13, 35), self.BATTER)])
        self.assertIn("11:31", cs._already_done(s, "yarınki parti için kek hamurunu hazırlamak"))


# --------------------------------------------------------------------------- 3. planned with

class PlannedWithCompanionTest(Town):
    """#3: only a slot done together with someone is a plan with them."""

    def test_mentioning_is_no_plan(self):
        maria = resident(MARIA, CAFE, at(8, 0))
        maria.scratch.f_daily_schedule = [["uyuyor", 540],
                                          ["Isabella'nın partisi için hediye almak", 60],
                                          ["Klaus'un makalesini okumak", 60], ["uyuyor", 780]]
        self.assertEqual(cs.unasked_plans(maria.scratch, [ISA, KLAUS]), [])

    def test_together_is_a_plan(self):
        for task, name in (("Klaus ve arkadaşlarıyla oyun gecesi", KLAUS),
                           ("Maria ile kampüs bahçesinde yürüyüş", MARIA),
                           ("Klaus'la kahve içmek", KLAUS),
                           ("Isabella'nın partisine Maria ile birlikte gitmek", MARIA)):
            s = wallet(ISA, "", at=at(8, 0), f_daily_schedule=[["uyuyor", 540], [task, 60]])
            self.assertEqual(len(cs.planned_with(s, name, at(8, 0))), 1, task)


# --------------------------------------------------------------------------- 4. plan offer

ISA_PLAN = [["uyuyor", 420], ["kafede çalışıyor", 600],
            ["Maria ve Klaus'la kafede sohbet etmek", 120], ["uyuyor", 300]]


class QuestionIsNoOfferTest(Town):
    """#4: "Maria, kafede bir şey daha ister misin?" books no evening."""

    def pair(self, when):
        isa = resident(ISA, COUNTER, when)
        isa.scratch.f_daily_schedule = [list(x) for x in ISA_PLAN]
        maria = resident(MARIA, CAFE, when)
        talking(isa, MARIA, [[MARIA, "Günaydın.", ISA]])
        talking(maria, ISA, [[MARIA, "Günaydın.", ISA]])
        return isa, maria

    def say(self, speaker, hearer, line):
        speaker._line(line, [hearer.name])
        hearer._hear_social([[speaker.name, line, hearer.name]])

    def test_service_question_and_yes_make_no_appointment(self):
        isa, maria = self.pair(at(10, 14))
        self.say(isa, maria, "Maria, kafede bir şey daha ister misin?")
        self.say(maria, isa, "Tamam, bir kahve daha alayım.")
        for p in (isa, maria):
            self.assertFalse(getattr(p.scratch, "appointments", None), p.name)

    def test_place_word_alone_is_no_fit(self):
        isa, _maria = self.pair(at(10, 14))
        self.assertIsNone(isa._plan_offer("Maria, kafeye uğrar mısın?", ISA, MARIA))

    def test_invitation_with_the_day_part_is_an_offer(self):
        isa, _maria = self.pair(at(10, 14))
        found = isa._plan_offer("Maria, bu akşam kafeye gelir misin?", ISA, MARIA)
        self.assertIsNotNone(found)
        self.assertEqual(found[0], at(17, 0))


# --------------------------------------------------------------------------- 5. silent pair

class SilentPairCooldownTest(Town):
    """#5: a pair is nudged at most once an hour; never at work in one's own place."""

    def test_reset_by_a_walk_does_not_nudge_again_within_the_hour(self):
        server, maria, klaus = mute_pair()
        sync(server, T0)
        sync(server, T0 + 11 * MIN)
        self.assertTrue(maria._nudge_talk)
        maria._nudge_talk = klaus._nudge_talk = False
        klaus.scratch.planned_path = [(7, 1)]
        sync(server, T0 + 12 * MIN)
        klaus.scratch.planned_path = []
        sync(server, T0 + 13 * MIN)
        sync(server, T0 + 25 * MIN)
        self.assertFalse(maria._nudge_talk, "nudged again within the hour")
        sync(server, T0 + 75 * MIN)
        self.assertTrue(maria._nudge_talk, "an hour later a new stretch is nudged")

    def test_owner_behind_her_counter_is_not_nudged(self):
        maze = Ville()
        isa, maria = make_persona(ISA, (1, 1)), make_persona(MARIA, (3, 1))
        isa.scratch.act_description = "tezgâhın arkasında müşteri bekliyor"
        isa.scratch.act_address = COUNTER
        isa.scratch.job = {"owns": ["Hobbs Cafe"]}
        maria.scratch.act_description = "masada kahvesini içiyor"
        maria.scratch.act_address = CAFE
        maria.scratch.learned = "Isabella Rodriguez'in kafesine sık gelir."
        server = server_with(isa, maria)
        server.maze = maze
        with mock.patch.object(money, "OWNERS", OWNERS):
            sync(server, T0)
            sync(server, T0 + 11 * MIN)
        self.assertFalse(getattr(maria, "_nudge_talk", False))
        self.assertFalse(getattr(isa, "_nudge_talk", False))

    def test_one_on_the_toilet_is_not_nudged(self):
        server, maria, klaus = mute_pair()
        maria.scratch.act_description = "kafenin banyosunda ihtiyacını gideriyor"
        maria.scratch.act_address = TOILET
        sync(server, T0)
        sync(server, T0 + 11 * MIN)
        self.assertFalse(getattr(maria, "_nudge_talk", False))
        self.assertFalse(getattr(klaus, "_nudge_talk", False))

    def test_sleeper_is_not_nudged(self):
        server, maria, klaus = mute_pair()
        maria.scratch.act_description = "uyuyor"
        sync(server, T0)
        sync(server, T0 + 11 * MIN)
        self.assertFalse(getattr(klaus, "_nudge_talk", False))


# --------------------------------------------------------------------------- 6-7. promises

class HandoverAndPromiseTest(Owned):
    """#6, #7: the coffee handed over is served; the cake promised (also aorist) is not."""

    def test_split_sentences_serve_the_coffee_only(self):
        for line in ("Buyur Klaus, kahven, kek de birazdan gelir.",
                     "Buyur Klaus, kahven sıcacık; kek şimdi gelir."):
            money._guests.clear()
            isa = owner_here()
            klaus = wallet(KLAUS, "masada oturuyor", CAFE, at=T0)
            money.update(klaus, OWNERS)
            money.served(isa, line, KLAUS)
            entry = money._guests["Hobbs Cafe"][KLAUS]
            self.assertIsNotNone(entry["served"], line)
            self.assertEqual(entry["served"]["what"], "coffee", line)
            self.assertEqual(klaus.money, 500 - money.DRINK_PRICE, line)
            self.assertTrue(money.may_eat(klaus, "drink"), line)
            self.assertFalse(money.may_eat(klaus, "snack"), line)

    def test_promise_about_the_same_thing_still_serves_nothing(self):
        self.assertEqual(money._serving("Maria, kek hazır, şimdi gelir."), [])
        self.assertEqual(money._serving("Kahven hazır, şimdi getiriyorum."), [])

    def test_aorist_promise_is_no_serving(self):
        self.assertEqual(money._serving("Maria, kekten bir dilim getiririm."), [])
        self.assertEqual(money._serving("Size birer kahve getiririz."), [])


# --------------------------------------------------------------------------- 8. absent owner

class AbsentOwnerTest(Town):
    """#8: the blocked guest is not told an absent owner serves here."""

    def blocked_klaus(self):
        with mock.patch.object(money, "OWNERS", OWNERS):
            p = make_persona(KLAUS)
            s = p.scratch
            s.curr_time, s.act_address, s.act_description = at(11, 8), CAFE, "masaya oturuyor"
            s.act_start_time, s.act_duration = s.curr_time, 30
            s.money, s.money_time = 500.0, s.curr_time
            s.living_area = "the Ville:Dorm:room"
            s.needs = {"hunger": 100.0, "fatigue": 10.0, "bladder": 10.0}
            s.needs_time = s.curr_time
            money.update(s, OWNERS)
            s.curr_time += MIN
            s.act_description = "kurabiyesini yiyor"
            money.update(s, OWNERS)
        return p

    def prompt(self, p):
        with mock.patch.object(money, "OWNERS", OWNERS):
            return cs.build_step_prompt(p, [], [], {})

    def test_owner_out_of_the_building(self):
        p = self.blocked_klaus()
        resident(ISA, LIBRARY, at(11, 9))
        text = self.prompt(p)
        self.assertIn("Isabella şu an burada değil; tezgâhtan kendin alabilirsin", text)
        self.assertNotIn("burada servis ediyor", text)

    def test_owner_in_the_cafe(self):
        p = self.blocked_klaus()
        resident(ISA, COUNTER, at(11, 9))
        self.assertIn("Isabella burada servis ediyor", self.prompt(p))


# --------------------------------------------------------------------------- 9. host farewell

class HostOnlyFarewellTest(Town):
    """#9: a guest who never spoke to the owner is not told "hâlâ konuşuyordun"."""

    def test_host_only_note(self):
        klaus = make_persona(KLAUS, (6, 1))
        klaus.scratch.act_address = CAFE
        leave = ActionDecision("kafeden çıkıp yurda dönüyor", 10, "Dorm", "common room", "",
                               "🚶", (KLAUS, "walk", "dorm"))
        with mock.patch.object(money, "OWNERS", OWNERS):
            self.assertTrue(klaus._farewell_slot(None, None, SocialDecision(), False, leave,
                                                 "the Ville:Dorm:common room:", Ville(), {ISA}))
        note = klaus._notes[-1]
        self.assertIn("Isabella", note)
        self.assertNotIn("hâlâ konuşuyordun", note)

    def test_after_a_talk_still_says_talking(self):
        klaus = make_persona(KLAUS, (6, 1))
        klaus.scratch.act_address = CAFE
        talking(klaus, ISA, [[ISA, "Kek nasıl?", KLAUS]])
        klaus.scratch.chatting_with = None
        leave = ActionDecision("kafeden çıkıp yurda dönüyor", 10, "Dorm", "common room", "",
                               "🚶", (KLAUS, "walk", "dorm"))
        with mock.patch.object(money, "OWNERS", OWNERS):
            self.assertTrue(klaus._farewell_slot(None, None, SocialDecision(), False, leave,
                                                 "the Ville:Dorm:common room:", Ville(), {ISA}))
        self.assertIn("hâlâ konuşuyordun", klaus._notes[-1])


if __name__ == "__main__":
    import unittest
    unittest.main()
