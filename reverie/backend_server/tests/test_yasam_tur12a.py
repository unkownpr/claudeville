"""Regression tests for run 13 (inceleme-b11 #1-3, 6, 9, 10; hakem-kosu13 #1, 5, 6, 8):
real eating recognised, meals billed only where food is sold and never on the road,
serving words and prices, the toilet held on arrival, the stream paid only while live,
and a starving body that is felt. Sentences are the run's own. No real Claude calls."""

import contextlib
import io
from unittest import mock

from persona import money, needs
from persona.prompt_template import claude_structure as cs
from tests.test_emotions_money_needs import FreshMinds
from tests.test_persona import T0, make_persona
from tests.test_yasam_davranis import quiet_body
from tests.test_yasam_tur9a import (
    COUNTER,
    ISA,
    KLAUS,
    MARIA,
    MIN,
    OWNERS,
    MoneyState,
    Ville,
    step,
    wallet,
)
from tests.test_yasam_tur11a import after, body

LIBRARY = "the Ville:Oak Hill College:library:library table"
DORM_KITCHEN = "the Ville:Dorm for Oak Hill College:kitchen:cooking area"
MARKET = "the Ville:The Willows Market and Pharmacy:store:counter"


# --------------------------------------------------------------------------- A. eating

class EatingRecognisedTest(FreshMinds):
    """inceleme #2/#10, hakem #1: Klaus ate for ~38 min and it fed nothing."""

    def test_the_runs_eating_lines_are_eating(self):
        for act, kind in (("tost makinesine ekmek koyup tost hazırlıyor, ayakta yiyor", "meal"),
                          ("masasındaki domates çorbasını kaşıkla yemeye başlıyor", "meal"),
                          ("Hobbs Cafe'de masasına oturup domates çorbasını yemeye başlıyor",
                           "meal"),
                          ("çorbasını yemeye devam ediyor", "meal"),
                          ("yemeğini yerken makalesini düşünüyor", "meal"),
                          ("sandviçini yiyor ve Isabella'yı bekliyor", "meal"),
                          ("tostunu ısırıyor", "meal"),
                          ("Hobbs Cafe'de akşam yemeğini bitiriyor", "meal"),
                          ("Maria'yla konuşurken kekten bir lokma alıyor", "snack")):
            self.assertEqual(needs.hunger_kind(act), kind, act)

    def test_made_waited_for_or_finished_earlier_is_not_eating(self):
        for act in ("kahvaltı saatini bekliyor", "yemeğinden sonra dinleniyor",
                    "akşam yemeğini sipariş ediyor", "Maria için tost hazırlıyor",
                    "mutfağa gidip tost hazırlıyor",
                    "çorbasını bitirdikten sonra kütüphaneye dönmek için yola çıkıyor",
                    "çalışmayı bitirip notlarını topluyor, odasına dönüp akşam yemeğine "
                    "hazırlanıyor",
                    "makalesini bitiriyor"):
            self.assertIsNone(needs.hunger_kind(act), act)

    def test_a_recognised_meal_takes_half_the_hunger_at_once(self):
        s = body("masasındaki domates çorbasını kaşıkla yemeye başlıyor", hunger=100.0)
        self.assertLessEqual(after(s, 1), 50.0)

    def test_a_snack_and_a_drink_keep_their_caps(self):
        snack = after(body("Maria'yla konuşurken kekten bir lokma alıyor", hunger=60.0), 30)
        self.assertGreaterEqual(snack, 35.0)
        drink = after(body("kahvesini yudumluyor", hunger=60.0), 30)
        self.assertGreaterEqual(drink, 50.0)


# --------------------------------------------------------------------------- B. road and place

class RoadAndPlaceTest(MoneyState):
    """inceleme #3: 60 TL billed in the library from a stale walk label."""

    def test_a_walk_after_a_finished_meal_is_a_walk(self):
        self.assertTrue(needs.is_travel(
            "çorbasını bitirdikten sonra kütüphaneye dönmek için yola çıkıyor"))
        self.assertTrue(needs.is_travel(
            "kütüphaneye doğru yürüyor, yürürken kafasında tartıştığı argümanları mırıldanıyor"))
        self.assertFalse(needs.is_travel("kahvaltı yapıyor, sonra işe gidiyor"))
        self.assertFalse(needs.is_travel("öğleden sonra kütüphanede ders çalışıyor"))

    def test_no_bill_in_the_library_for_the_walk_label(self):
        klaus = wallet(KLAUS, "çorbasını bitirdikten sonra kütüphaneye dönmek için yola çıkıyor",
                       LIBRARY)
        money.update(klaus, OWNERS)
        step(klaus, "çorbasını bitirdikten sonra kütüphaneye dönmek için yola çıkıyor")
        self.assertEqual(klaus.money, 500)

    def test_own_food_where_nobody_sells_it_is_free(self):
        for address in (LIBRARY, DORM_KITCHEN):
            klaus = wallet(KLAUS, "sandviçini yiyor", address, living_area="")
            money.update(klaus, OWNERS)
            step(klaus, "sandviçini yiyor", 5)
            self.assertEqual(klaus.money, 500, address)

    def test_food_is_billed_where_it_is_sold(self):
        klaus = wallet(KLAUS, "masasındaki domates çorbasını kaşıkla yemeye başlıyor")
        with mock.patch.object(money, "may_eat", return_value=True):  # served (tur14a gate)
            money.update(klaus, OWNERS)
        self.assertEqual(klaus.money, 500 - money.MEAL_PRICE)
        maria = wallet(MARIA, "marketin önünde sandviç yiyor", MARKET)
        money.update(maria, OWNERS)
        self.assertEqual(maria.money, 500 - money.MEAL_PRICE)

    def test_finishing_work_is_no_meal(self):
        maria = wallet(MARIA, "çalışmayı bitirip notlarını topluyor, odasına dönüp akşam "
                              "yemeğine hazırlanıyor")
        money.update(maria, OWNERS)
        step(maria, maria.act_description, 3)
        self.assertEqual(maria.money, 500)


# --------------------------------------------------------------------------- C. service

class ServiceTest(MoneyState):
    """inceleme #1/#6/#9, hakem #5: the till lied both ways."""

    def seat(self, *names):
        out = {}
        for name in names:
            out[name] = wallet(name, "masada oturuyor")
            money.update(out[name], OWNERS)
        return out

    def isa_says(self, line, to):
        money.served(wallet(ISA, "", COUNTER), line, to, OWNERS)

    def test_a_promise_to_one_and_a_serving_to_the_other_is_no_serving(self):
        g = self.seat(MARIA, KLAUS)
        self.isa_says("Maria, kek hazır, şimdi gelir. Klaus, sen de bekletmeyeyim, çorban "
                      "geliyor.", [MARIA, KLAUS])
        self.assertIsNone(money._guests["Hobbs Cafe"][KLAUS]["served"])
        self.assertIsNone(money._guests["Hobbs Cafe"][MARIA]["served"])
        self.assertEqual((g[MARIA].money, g[KLAUS].money), (500, 500))

    def test_the_guest_named_in_the_serving_clause_is_served(self):
        g = self.seat(MARIA, KLAUS)
        # "Buyur": a bare "hazır" is no handover (tur16a, run 15 #6)
        self.isa_says("Buyur Maria, kahven hazır. Klaus, çorban birazdan.", [MARIA, KLAUS])
        self.assertIsNotNone(money._guests["Hobbs Cafe"][MARIA]["served"])
        self.assertIsNone(money._guests["Hobbs Cafe"][KLAUS]["served"])
        self.assertEqual(g[KLAUS].money, 500)

    def test_an_apology_for_a_coffee_never_brought_is_free(self):
        g = self.seat(MARIA)
        self.isa_says("Maria, kusura bakma, kahveni galiba hiç getirememişim. Ne içersin, "
                      "hemen hazırlayayım?", MARIA)
        self.assertIsNone(money._guests["Hobbs Cafe"][MARIA]["served"])
        self.assertEqual(g[MARIA].money, 500)

    def test_handover_words_serve(self):
        g = self.seat(MARIA)
        self.isa_says("Kusura bakma Maria, kendimi kurabiyelere kaptırmışım. Bu kahve senin, "
                      "bir de sıcak kurabiyeden tat.", MARIA)
        self.assertIsNotNone(money._guests["Hobbs Cafe"][MARIA]["served"])
        self.assertEqual(g[MARIA].money, 500 - money.DRINK_PRICE - money.SNACK_PRICE)

    def test_carrying_it_to_the_table_serves(self):
        g = self.seat(MARIA)
        isa = wallet(ISA, "Maria'nın masasına sıcak bir kahve ve kurabiye götürüyor", COUNTER)
        money.update(isa, OWNERS)
        self.assertIsNotNone(money._guests["Hobbs Cafe"][MARIA]["served"])
        self.assertLess(g[MARIA].money, 500)

    def test_a_snack_costs_less_than_a_meal(self):
        g = self.seat(MARIA)
        self.isa_says("Kurabiyen geldi Maria, afiyet olsun.", MARIA)
        self.assertEqual(g[MARIA].money, 500 - money.SNACK_PRICE)
        self.assertLess(money.SNACK_PRICE, money.MEAL_PRICE)

    def test_the_bill_comes_at_the_serving_and_only_once(self):
        g = self.seat(KLAUS)
        self.isa_says("Buyur Klaus, çorban sıcacık, afiyet olsun.", KLAUS)
        self.assertEqual(g[KLAUS].money, 500 - money.MEAL_PRICE, "billed when served")
        for act in ("Isabella'ya teşekkür ediyor", "çorbasını kaşıkla yemeye başlıyor",
                    "telefonla Lena'yı arıyor"):
            step(g[KLAUS], act, 3)
        self.isa_says("Buyur Klaus, çorban sıcacık, afiyet olsun.", KLAUS)
        self.assertEqual(g[KLAUS].money, 500 - money.MEAL_PRICE)

    def test_a_coffee_served_after_the_meal_is_its_own_bill(self):
        g = self.seat(KLAUS)
        self.isa_says("Buyur Klaus, çorban sıcacık, afiyet olsun.", KLAUS)
        step(g[KLAUS], "çorbasını yiyor", 10)
        self.isa_says("Buyur Klaus, kahven hazır.", KLAUS)  # bare "hazır" serves no more
        self.assertEqual(g[KLAUS].money, 500 - money.MEAL_PRICE - money.DRINK_PRICE)


# --------------------------------------------------------------------------- D. toilet

class ToiletTest(FreshMinds):
    """hakem #6: a postponed toilet emptied the bladder; one trip was three actions."""

    def test_postponing_the_toilet_is_not_the_toilet(self):
        act = "kütüphanedeki koltuğa oturup bir süre dinleniyor, tuvalet ihtiyacını erteliyor"
        self.assertFalse(needs._relieving("bladder", act))
        self.assertFalse(needs._relieving("bladder", "tuvaletini sonraya bırakıp okuyor"))
        s = body(act)
        s.needs["bladder"] = 80.0
        s.curr_time += 5 * MIN
        needs.update(s)
        self.assertGreater(s.needs["bladder"], 80.0)

    def at_the_toilet(self):
        klaus = make_persona(KLAUS, (12, 1))  # in the cafe bathroom
        s = klaus.scratch
        s.act_description = "Hobbs Cafe'nin tuvaletine girip ihtiyacını gideriyor"
        s.act_address = "the Ville:Hobbs Cafe:cafe bathroom:toilet"
        s.act_start_time, s.act_duration, s.act_path_set, s.planned_path = T0, 5, True, []
        s.needs = {"hunger": 10.0, "fatigue": 10.0, "bladder": 82.0}
        return klaus

    def test_arriving_in_the_toilet_holds_without_a_call(self):
        klaus = self.at_the_toilet()
        with quiet_body():
            result = klaus._should_skip_llm_call(False, [], [], Ville(), {KLAUS: klaus})
        self.assertIsNotNone(result, "asked again in the toilet")
        hold = klaus.scratch.relief_hold
        self.assertEqual(hold[0], "bladder")
        self.assertEqual(hold[1], T0 + 5 * MIN)  # ceil(82 / 20)

    def test_a_toilet_action_given_again_keeps_the_hold(self):
        klaus = self.at_the_toilet()
        with quiet_body():
            klaus._should_skip_llm_call(False, [], [], Ville(), {KLAUS: klaus})
        s = klaus.scratch
        s.act_description = "tuvaleti kullanmaya devam ediyor"
        s.act_start_time = s.curr_time = T0 + 2 * MIN
        self.assertEqual(needs._held(s), "bladder")
        with quiet_body():
            result = klaus._should_skip_llm_call(False, [], [(ISA, ("is", "x"), 3)], Ville(),
                                                 {KLAUS: klaus})
        self.assertIsNotNone(result)
        self.assertEqual(s.relief_hold[1], T0 + 5 * MIN, "one visit, one hold")


# --------------------------------------------------------------------------- E. stream

class StreamTest(FreshMinds):
    """hakem #8: 40 TL for lying in bed before the stream; events never in the log."""

    def maria(self, act):
        return wallet(MARIA, act, "the Ville:Dorm for Oak Hill College:Maria Lopez's room:bed",
                      living_area="", stream_since=None, stream_told=0,
                      job={"words": ["stream", "yayın"], "wage_per_hour": 40,
                           "daily_income": 0, "rent_per_day": 0})

    def test_getting_ready_for_the_stream_is_not_paid(self):
        for act in ("yatakta uzanıp biraz dinleniyor, yayın öncesi enerjisini topluyor",
                    "yayın öncesi bilgisayarını açıp ekipmanını kontrol ediyor",
                    "yayın kurulumunu yapıyor", "yayın hakkında düşünüyor"):
            m = self.maria(act)
            money.update(m, {})
            m.curr_time += 30 * MIN
            money.update(m, {})
            self.assertEqual(m.money, 500, act)

    def test_streaming_is_paid(self):
        for act in ("odasında bilgisayarının başında Twitch yayını yapıyor ve oyun oynuyor",
                    "Twitch yayınını açıp oyun oynamaya başlıyor",
                    "odasında bilgisayarının başına geçip Twitch yayınına devam ediyor"):
            m = self.maria(act)
            money.update(m, {})
            m.curr_time += 30 * MIN
            money.update(m, {})
            self.assertEqual(m.money, 520, act)

    def streamed(self):
        m = self.maria("odasında Twitch yayını yapıyor")
        money.update(m, {})
        m.curr_time += 31 * MIN
        money.update(m, {})
        return m

    def test_the_event_is_in_the_log(self):
        m = self.streamed()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            line = money.stream_event(m)
        self.assertTrue(line)
        self.assertIn(f"Yayında: {line}", out.getvalue())

    def test_an_event_told_in_a_compacted_step_is_told_again(self):
        m = self.streamed()
        with contextlib.redirect_stdout(io.StringIO()):
            line = money.stream_event(m)
        money.stream_untold(m)
        self.assertTrue(money.stream_event_due(m))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(money.stream_event(m), line)
        m.curr_time += MIN
        money.stream_untold(m)  # told a step ago: not this step's
        self.assertFalse(money.stream_event_due(m))


# --------------------------------------------------------------------------- F. starving

class StarvingTest(FreshMinds):
    """hakem #1: Klaus at hunger 100 for 5.5 h felt nothing and was told nothing."""

    def starving(self, minutes):
        s = body("kütüphanede makale notlarını düzenliyor", hunger=96.0,
                 last_meal=T0.replace(hour=7, minute=20))
        s.curr_time = T0
        s.needs_time = T0
        needs.update(s)
        for _ in range(minutes):
            s.curr_time += MIN
            needs.update(s)
        return s

    def test_an_hour_starving_is_said_once_with_the_last_meal(self):
        self.assertEqual(needs.starving(self.starving(30)), ("", False))
        s = self.starving(61)
        line, new = needs.starving(s)
        self.assertIn("Çok açsın", line)
        self.assertIn("07:20", line)
        self.assertTrue(new)
        self.assertEqual(needs.starving(s)[1], False, "the feeling chance comes once")
        self.assertTrue(needs.starving(s)[0], "the line stays while it lasts")

    def test_an_hour_starving_wakes_once(self):
        s = self.starving(61)
        s.needs_alerted = {"hunger"}  # the 85 nudge was hours ago
        self.assertTrue(needs.urgent(s))
        self.assertFalse(needs.urgent(s))

    def test_the_prompt_says_it_and_offers_a_feeling(self):
        p = make_persona(KLAUS)
        s = p.scratch
        s.act_description = "kütüphanede makale notlarını düzenliyor"
        s.needs = {"hunger": 100.0, "fatigue": 10.0, "bladder": 10.0}
        s.hunger_high_since = T0 - 70 * MIN
        s.last_meal = T0.replace(hour=7, minute=20)
        with mock.patch.object(cs.needs, "update"), \
                mock.patch.object(cs, "_get_recent_memories", return_value=""):
            text = cs.build_step_prompt(p, [], [], {})
        self.assertIn("Çok açsın", text)
        self.assertIn("Az önce bir şey oldu", text)
