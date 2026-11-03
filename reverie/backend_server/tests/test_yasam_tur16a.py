"""Regression tests for the run-15 aliveness review (hakem-kosu15, new top 8 #4, #6, #7,
#8 and "Daily rhythm"): "karnını doyuruyor" not counted as eating, a lunch slot shown
again an hour after lunch, a treat making the whole visit free and the owner's fridge
free while she is out, "hazır" billed before the handover, a toilet walk with an
imaginary customer, and an evening of games nobody felt anything about.
No real Claude calls."""

from unittest import mock

import reverie
from persona import emotions, money, needs
from persona.prompt_template import claude_structure as cs
from tests.test_persona import T0, make_persona
from tests.test_yasam_tur2 import server_with, talking
from tests.test_yasam_tur7 import cafe_owner
from tests.test_yasam_tur9a import COUNTER, ISA, KLAUS, MARIA, OWNERS, wallet
from tests.test_yasam_tur14a import CAFE, Owned, at, body, step
from tests.test_yasam_tur14b import DORM_ROOM, LIBRARY, MARIA_ROOM, TOILET, Town, resident

DORM_KITCHEN = "the Ville:Dorm for Oak Hill College:kitchen:cooking area"
MARIA_HOME = "the Ville:Dorm for Oak Hill College:Maria Lopez's room"


class OwnerRegistry(Owned):
    """Owned, with money's record of where everyone is reset per test."""

    def setUp(self):
        super().setUp()
        if hasattr(money, "_people"):  # red run: missing before the fix
            patcher = mock.patch.dict(money._people, clear=True)
            patcher.start()
            self.addCleanup(patcher.stop)


# --------------------------------------------------------------------------- 1. doyuruyor

class FillingUpIsEatingTest(OwnerRegistry):
    """#4: Maria 19:53 "karnını doyuruyor" vanished, and she was "starving" at 20:34."""

    def test_verb_forms_are_a_meal(self):
        for act in ("mutfakta basit bir şeyler pişirip karnını doyuruyor",  # Maria 19:52
                    "buzdolabından bir şeyler alıp aç karnını doyuruyor",  # Isabella 16:09
                    "tostla karnını doyurarak ders çalışıyor",
                    "karnını doyurup kitabına dönüyor",
                    "akşam yemeğini yiyip bulaşıkları topluyor"):
            self.assertEqual(needs.hunger_kind(act), "meal", act)

    def test_adjective_and_purpose_are_not_eating(self):
        for act in ("doyurucu bir çorba tarifi okuyor",
                    "karnını doyurmak için mutfağa gidiyor",
                    "karnını doyurmak için tost hazırlıyor"):
            self.assertIsNone(needs.hunger_kind(act), act)

    def test_cooked_dinner_in_the_dorm_feeds_her(self):
        s = body(wallet(MARIA, "mutfakta basit bir şeyler pişirip karnını doyuruyor",
                        DORM_KITCHEN, at=at(19, 53), living_area=MARIA_HOME), hunger=68.0)
        step(s, s.act_description, minutes=5)
        self.assertLess(s.needs["hunger"], 30.0)
        self.assertEqual(len(getattr(s, "meals_eaten", None) or []), 1)
        self.assertEqual(s.money, 500)  # her own kitchen


# --------------------------------------------------------------------------- 2. meal slot

class EatenSlotIsFreeTimeTest(OwnerRegistry):
    """#4: Maria's 13:00 lunch slot at hunger 10, lunch eaten at 11:14."""

    PLAN = [["uyuyor", 480], ["kafede kuantum ödevine çalışıyor", 300], ["öğle yemeği", 60],
            ["Twitch yayını yapıyor", 240], ["akşam yemeği", 60]]

    def maria(self, now):
        return wallet(MARIA, "kafedeki piyanoya oturup birkaç tuşa basıyor", CAFE, at=now,
                      f_daily_schedule=self.PLAN, last_meal=at(11, 20),
                      meals_eaten=[(at(11, 14), "Hobbs Cafe'de sandviçini yiyor")])

    def lunch(self, now):
        text = cs._format_remaining_schedule(self.maria(now))
        return next(line for line in text.splitlines() if "13:00-14:00" in line)

    def test_slot_reads_as_free_time_and_skipped(self):
        line = self.lunch(at(13, 1))
        self.assertIn("serbest zaman", line)
        self.assertIn("(zaten 11:14'te yedin)", line)
        self.assertIn("bu öğünü atla", line)

    def test_other_meals_are_still_meals(self):
        text = cs._format_remaining_schedule(self.maria(at(13, 1)))
        dinner = next(line for line in text.splitlines() if "akşam yemeği" in line)
        self.assertNotIn("serbest zaman", dinner)

    def test_two_hours_on_it_is_a_meal_slot_again(self):
        self.assertNotIn("serbest zaman", self.lunch(at(13, 20)))


# --------------------------------------------------------------------------- 3. gift visit

class TreatIsNotAFreeVisitTest(OwnerRegistry):
    """Daily rhythm: 11:13 a treated sandwich, 13:04 Maria empties the fridge for free
    while Isabella is in the library (money.py:422-425)."""

    def isabella(self, now=None):
        isa = wallet(ISA, "tezgâhta bardak siliyor", COUNTER, at=now or at(11, 10),
                     job={"owns": ["Hobbs Cafe"]})
        money.update(isa, OWNERS)
        return isa

    def maria(self):
        maria = body(wallet(MARIA, "kafede kuantum ödevine çalışıyor", CAFE, at=at(11, 10)),
                     hunger=60.0)
        money.update(maria, OWNERS)
        return maria

    def out_to_the_library(self, isa):
        isa.curr_time, isa.act_address = at(13, 0), LIBRARY
        isa.act_description = "kütüphanede kitaplara göz atıyor"
        money.update(isa, OWNERS)

    def raid_the_fridge(self, maria, act="kafenin buzdolabından bir atıştırmalık alıp öğle "
                                          "yemeği yiyor"):
        maria.curr_time, maria.act_start_time = at(13, 1), at(13, 1)
        for _ in range(3):
            step(maria, act)

    def test_a_treated_sandwich_does_not_make_the_coffee_free(self):
        isa, maria = self.isabella(), self.maria()
        money.served(isa, "Ölçmeden bedava Maria, sandviç ikramdı zaten.", MARIA)
        step(maria, "Hobbs Cafe'de sandviçini yiyor")
        self.assertEqual(maria.money, 500)
        isa.curr_time = at(12, 34)
        money.served(isa, "Buyur Maria, kahven sıcacık.", MARIA)
        self.assertEqual(maria.money, 500 - money.DRINK_PRICE)

    def test_fridge_while_the_owner_is_out_is_paid_after_a_treat(self):
        isa, maria = self.isabella(), self.maria()
        money.served(isa, "Ölçmeden bedava Maria, sandviç ikramdı zaten.", MARIA)
        step(maria, "Hobbs Cafe'de sandviçini yiyor")
        self.out_to_the_library(isa)
        self.raid_the_fridge(maria)
        self.assertEqual(maria.money, 500 - money.MEAL_PRICE)
        isa.curr_time = at(13, 5)
        money.update(isa, OWNERS)
        self.assertEqual(isa.money, 500 + money.MEAL_PRICE)

    def test_fridge_while_out_is_a_new_purchase_and_one_kind(self):
        isa, maria = self.isabella(), self.maria()
        money.served(isa, "Buyur Maria, sandviçin hazır.", MARIA)
        step(maria, "Hobbs Cafe'de sandviçini yiyor")
        self.assertEqual(maria.money, 500 - money.MEAL_PRICE)
        self.out_to_the_library(isa)
        self.raid_the_fridge(maria, "kafenin buzdolabından bir sandviç ve kola alıp yiyor")
        self.assertEqual(maria.money, 500 - 2 * money.MEAL_PRICE)

    def test_owner_in_the_cafe_keeps_the_treat(self):
        isa, maria = self.isabella(), self.maria()
        money.served(isa, "Ölçmeden bedava Maria, sandviç ikramdı zaten.", MARIA)
        step(maria, "Hobbs Cafe'de sandviçini yiyor")
        isa.curr_time = at(13, 0)
        money.update(isa, OWNERS)
        self.raid_the_fridge(maria, "tezgâhtan sandviçinin kalanını alıp yiyor")
        self.assertEqual(maria.money, 500)


# --------------------------------------------------------------------------- 4. hazır

class ReadyIsNoHandoverTest(OwnerRegistry):
    """#6: 11:11 "Bir dakika sabret, fincanın hazır" billed 25 TL four minutes before
    "Buyur Klaus, küçük kahven hazır"."""

    def owner(self, act):
        return wallet(ISA, act, COUNTER, at=at(11, 11), job={"owns": ["Hobbs Cafe"]})

    def guest(self, name):
        g = wallet(name, "masada oturuyor", CAFE, at=at(11, 11))
        money.update(g, OWNERS)
        return g

    def test_wait_a_minute_is_no_serving(self):
        self.assertEqual(money._serving("Karar mı? Tamam, köpük kahveden sayılmaz ama benim "
                                        "kafemde kural benim. Bir dakika sabret, fincanın "
                                        "hazır."), [])
        self.assertEqual(money._serving("Biraz bekle, çayın hazır."), [])

    def test_klaus_is_billed_on_buyur_not_before(self):
        klaus = self.guest(KLAUS)
        isa = self.owner("Klaus için küçük bir kahve hazırlıyor")
        money.served(isa, "Bir dakika sabret, fincanın hazır.", KLAUS)
        self.assertEqual(klaus.money, 500)
        self.assertIsNone(money._guests["Hobbs Cafe"][KLAUS]["served"])
        isa.curr_time = at(11, 15)
        money.served(isa, "Buyur Klaus, küçük kahven hazır. Köpüğü de koydum, limit kâğıdını "
                          "cebine koy.", KLAUS)
        self.assertEqual(klaus.money, 500 - money.DRINK_PRICE)

    def test_ready_at_the_counter_while_making_it_is_no_serving(self):
        maria = self.guest(MARIA)
        isa = self.owner("Maria'nın kahvesini hazırlıyor")  # 12:34
        money.served(isa, "Maria, kahven hazır. Sorunu bitirince gel, soğutmam.", MARIA)
        self.assertEqual(maria.money, 500)

    def test_ready_while_carrying_it_over_serves(self):
        maria = self.guest(MARIA)
        isa = self.owner("hazırladığı sandviçleri Maria ve Klaus'un masasına götürüyor")
        money.served(isa, "Sandviçler hazır! Maria, senin payın burada.", MARIA)
        self.assertEqual(maria.money, 500 - money.MEAL_PRICE)


# --------------------------------------------------------------------------- 5. toilet walk

class ToiletWalkSaysSoTest(Town):
    """#7: 19:36 Isabella "tuvalete gitmekten vazgeçip" with relief "kafeye müşteri
    gelince"; Maria and Klaus were both in the dorm."""

    def isabella(self, on_the_way=True):
        p = resident(ISA, TOILET, at(19, 34))
        s = p.scratch
        s.act_description = "kafenin tuvaletine gidiyor"
        s.act_start_time, s.act_duration = at(19, 34), 5
        s.planned_path = [(12, 1)] if on_the_way else []
        s.on_site = not on_the_way
        s.job = {"owns": ["Hobbs Cafe"]}
        return p

    def prompt(self, p):
        with mock.patch.object(money, "OWNERS", OWNERS):
            return cs.build_step_prompt(p, [], [], {})

    def test_on_the_way_and_nobody_in_the_cafe(self):
        p = self.isabella()
        resident(MARIA, MARIA_ROOM, at(19, 34))
        resident(KLAUS, DORM_ROOM, at(19, 34))
        text = self.prompt(p)
        self.assertIn("tuvalete gidiyorsun", text)
        self.assertIn("kafede şu an senden başka kimse yok", text)

    def test_in_the_toilet_names_who_is_in_the_cafe(self):
        p = self.isabella(on_the_way=False)
        p.scratch.act_description = needs.TOILET_ACTION
        resident(KLAUS, CAFE, at(19, 36))
        text = self.prompt(p)
        self.assertIn("tuvaletesin", text)
        self.assertIn("kafede şu an Klaus var", text)

    def test_no_line_off_the_toilet(self):
        p = self.isabella(on_the_way=False)
        p.scratch.act_description, p.scratch.act_address = "tezgâhta bardak siliyor", COUNTER
        self.assertNotIn("tuvalete gidiyorsun", self.prompt(p))
        self.assertNotIn("tuvaletesin", self.prompt(p))


class DayVisitorsPastTenseTest(Town):
    """#7: who came today is past, with times, and "şu an kimse yok" when nobody is."""

    def test_past_tense_with_times(self):
        p = cafe_owner()
        p.scratch.curr_time = p.scratch.act_start_time = at(19, 36)
        p._seen_day = T0.date()
        p._seen_people = {KLAUS: {"visits": [[at(11, 3), at(11, 39)]], "first": at(11, 3),
                                  "last": at(11, 39), "activity": None},
                          MARIA: {"first": at(16, 40), "last": at(16, 40), "activity": None}}
        text = cs._day_visitors(p)
        self.assertIn("Klaus 11:03'te geldi, 11:39'da çıktı", text)
        self.assertIn("Maria 16:40'ta uğradı", text)
        self.assertIn("şu an kimse yok", text)

    def test_still_here(self):
        p = cafe_owner()
        p.scratch.curr_time = at(11, 20)
        p._seen_day = T0.date()
        p._seen_people = {KLAUS: {"first": at(11, 3), "last": at(11, 20), "activity": None}}
        text = cs._day_visitors(p)
        self.assertIn("Klaus 11:03'te geldi, hâlâ burada", text)
        self.assertNotIn("kimse yok", text)


# --------------------------------------------------------------------------- 6. scene end

EVENING = [[MARIA, "İlk turu kaybedersen ağlamak yok.", KLAUS],
           [KLAUS, "Tork hesabını yaparım, kaybetmem.", MARIA],
           [MARIA, "Tork mu? Bu bir yarış oyunu Klaus.", KLAUS],
           [KLAUS, "Her şey fizik, Maria. Bak, kazandım.", MARIA],
           [MARIA, "Peki, kadeh senin şerefine o zaman.", KLAUS],
           [KLAUS, "Kabuklar da senin olsun, şerefe.", MARIA]]


class SceneEndFeelingTest(Town):
    """#8: Klaus felt nothing for an hour of games and a toast (19:00-21:00)."""

    def ended(self, lines):
        klaus, maria = make_persona(KLAUS, (1, 1)), make_persona(MARIA, (2, 1))
        for p, other in ((klaus, MARIA), (maria, KLAUS)):
            p.scratch.curr_time = at(20, 50)
            talking(p, other, lines)
            emotions.new_urges(p)  # what was already pending is not the scene
        server = server_with(klaus, maria)
        with mock.patch.object(reverie, "cli"):
            server._end_and_store_conversation(klaus, "it has gone quiet")
            server._end_and_store_conversation(maria, "it has gone quiet")
        for p in (klaus, maria):
            p._notes = []
            p.scratch.curr_time = at(20, 52)
        return klaus, maria

    def test_both_sides_are_asked_once_with_the_scene(self):
        klaus, maria = self.ended(EVENING)
        for p, quote in ((klaus, "Peki, kadeh senin şerefine o zaman."),
                         (maria, "Kabuklar da senin olsun, şerefe.")):
            self.assertTrue(emotions.new_urges(p), p.name)
            self.assertFalse(emotions.new_urges(p), p.name)
            text = cs.build_step_prompt(p, [], [], {})
            self.assertIn("Az önce bir şey oldu", text)
            self.assertIn(quote, text)
            p.scratch.curr_time = at(20, 53)
            self.assertNotIn("Az önce bir şey oldu", cs.build_step_prompt(p, [], [], {}))

    def test_short_exchange_stays_a_plain_moment(self):
        klaus, _maria = self.ended(EVENING[:2])
        self.assertFalse(emotions.new_urges(klaus))
        self.assertIn("Az önce bir şey oldu (Maria ile konuştun)",
                      cs.build_step_prompt(klaus, [], [], {}))

    def test_short_talks_add_up_to_a_scene(self):
        klaus, _maria = self.ended(EVENING[:3])
        self.assertFalse(emotions.new_urges(klaus))
        for p in (klaus, _maria):
            p.scratch.curr_time = at(21, 0)
            talking(p, MARIA if p is klaus else KLAUS, EVENING[3:])
        server = server_with(klaus, _maria)
        with mock.patch.object(reverie, "cli"):
            server._end_and_store_conversation(klaus, "it has gone quiet")
        klaus.scratch.curr_time = at(21, 1)
        self.assertTrue(emotions.new_urges(klaus))
        self.assertIn("Kabuklar da senin olsun", cs.build_step_prompt(klaus, [], [], {}))

    def test_not_while_walking_away(self):
        klaus, _maria = self.ended(EVENING)
        klaus.scratch.planned_path = [(3, 1), (4, 1)]
        self.assertFalse(emotions.new_urges(klaus))
        klaus.scratch.planned_path = []
        self.assertTrue(emotions.new_urges(klaus))


if __name__ == "__main__":
    import unittest
    unittest.main()
