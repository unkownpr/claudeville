"""Regression tests for run 22 (hakem-kosu22 new top 8 #3, #6, #8) and inceleme-b28 #2, #3,
#5, #7, round B29a: a walk from one shop to another was billed at both, taking one's own bag
out of a shop was a purchase, an own snack told the guest nothing was brought, a soup served
on the arrival step and finished on the way out fed nothing, a schedule lunch in the cafe was
a wait the owner never heard of, a compaction fell on the goodbye's step, and lying in bed
thinking over the day was the night. The sentences are the run's own. No real Claude calls."""

import datetime
import json
from unittest import mock

from persona import money, needs
from persona.prompt_template import claude_structure as cs
from tests.test_yasam_tur9a import COUNTER, ISA, KLAUS, MARIA, OWNERS, wallet
from tests.test_yasam_tur14a import CAFE, at, body, step
from tests.test_yasam_tur14b import Town, client_for, resident
from tests.test_yasam_tur16a import OwnerRegistry
from tests.test_yasam_tur20a import isabella, owner_persona
from tests.test_yasam_tur26a import guest_persona

MARKET = "the Ville:The Willows Market and Pharmacy:store:grocery store shelf"
SUPPLY = "the Ville:Harvey Oak Supply Store:supply store:supply store product shelf"
DORM = "the Ville:Dorm for Oak Hill College:Klaus Mueller's room:desk"


def guest_entry(name):
    return (money._guests.get("Hobbs Cafe") or {}).get(name)


def walking(s, act, address, minutes=1):
    s.planned_path, s.on_site = [(1, 1), (2, 2)], False
    step(s, act, minutes=minutes, address=address)


def arrive(s, act, address, minutes=1):
    s.planned_path, s.on_site = [], True
    step(s, act, minutes=minutes, address=address)


# --------------------------------------------------------------------------- inceleme #2

class AWalkToAnotherShopIsBoughtThereTest(OwnerRegistry):
    """inceleme-b28 #2: "Harvey Oak Supply Store'a gidip balon alıyor" out of the market
    billed 150 TL to the market, and the balloons at Harvey Oak another 150 TL."""

    def in_market(self):
        isa = body(wallet(ISA, "market raflarına bakıyor", MARKET, at=at(9, 0),
                          job={"owns": ["Hobbs Cafe"]}))
        money.update(isa, OWNERS)
        step(isa, "market raflarına bakıyor", minutes=5)
        return isa

    def test_one_trip_one_bill_at_the_shop_it_names(self):
        isa = self.in_market()
        walking(isa, "Harvey Oak Supply Store'a gidip balon alıyor", SUPPLY)
        self.assertEqual(isa.money, 500)
        arrive(isa, "balonları seçip kasada ödemesini yapıyor", SUPPLY, minutes=3)
        self.assertEqual(isa.money, 500 - money.PURCHASE_PRICE)
        self.assertEqual([p[1] for p in isa.purchases], ["Harvey Oak Supply Store"])

    def test_goods_carried_back_to_the_cafe_are_still_the_shops(self):
        isa = self.in_market()
        walking(isa, "aldığı malzemeleri alıp kafeye geri yürüyor", COUNTER)
        self.assertEqual(isa.money, 500 - money.PURCHASE_PRICE)


# --------------------------------------------------------------------------- inceleme #3

class OnesOwnThingsAreNoPurchaseTest(OwnerRegistry):
    """inceleme-b28 #3: "çantasını alıp kafeye geri yürüyor" and "montunu alıp dışarı
    çıkıyor" out of a shop were 150 TL each."""

    def test_own_things_taken_out_are_not_bought(self):
        for act in ("çantasını alıp kafeye geri yürüyor", "montunu alıp dışarı çıkıyor",
                    "ceketini alıp kafeye dönüyor", "şemsiyesini alıp dışarı çıkıyor",
                    "telefonunu ve cüzdanını alıp kafeye yürüyor",
                    "defterini alıp kütüphaneye gidiyor", "kitabını alıp kafeye dönüyor",
                    "laptopunu alıp yurda dönüyor", "anahtarlarını alıp eve dönüyor",
                    "eşyalarını alıp kafeye dönüyor",
                    # run 17, 18:13 (Klaus in the cafe)
                    "kafedeki oturma yerinde telefonu alıp kızkardeşi Lena'yı arıyor"):
            self.assertFalse(money._buying(act), act)

    def test_shop_goods_are_still_bought(self):
        for act in ("balonları ve süsleri alıp kafeye geri yürüyor",
                    "kurdele ve parti malzemesi alıyor", "poşetleri alıp kafeye dönüyor",
                    "yeni bir defter alıyor", "parti eşyaları alıyor",
                    "cüzdanını çıkarıp ödüyor"):
            self.assertTrue(money._buying(act), act)

    def test_the_runs_walk_out_bills_nothing(self):
        isa = body(wallet(ISA, "raflara bakıyor", SUPPLY, at=at(8, 33),
                          job={"owns": ["Hobbs Cafe"]}))
        money.update(isa, OWNERS)
        step(isa, "raflara bakıyor", minutes=10)
        walking(isa, "çantasını alıp kafeye geri yürüyor", COUNTER)
        self.assertEqual(isa.money, 500)


# --------------------------------------------------------------------------- inceleme #5

class AnOwnSnackTellsNothingMissingTest(OwnerRegistry):
    """inceleme-b28 #5: under Maria's own "hafif bir şeyler atıştırıyor" the prompt said
    "Önünde yiyecek ya da içecek yok, sana henüz bir şey getirilmedi"."""

    def test_nothing_waited_for_is_nothing_missing(self):
        money.update(isabella("tezgâhın arkasında bekliyor", at(12, 18)), OWNERS)
        maria = body(wallet(MARIA, "müşteri masasına oturuyor", CAFE, at=at(12, 18)),
                     hunger=44.0)
        money.update(maria, OWNERS)
        step(maria, "müşteri masasında hafif bir şeyler atıştırıyor", minutes=6)
        step(maria, "müşteri masasında hafif bir şeyler atıştırıyor", minutes=1)
        self.assertNotIn("blocked", guest_entry(MARIA))
        self.assertIsNone(money.nothing_brought(maria, OWNERS))

    def test_a_named_meal_nobody_brought_still_tells(self):
        money.update(isabella("tezgâhın arkasında bekliyor", at(12, 18)), OWNERS)
        maria = body(wallet(MARIA, "müşteri masasına oturuyor", CAFE, at=at(12, 18)),
                     hunger=44.0)
        money.update(maria, OWNERS)
        step(maria, "masasında sandviçini yiyor", minutes=6)
        self.assertEqual(money.nothing_brought(maria, OWNERS), "Isabella")


# --------------------------------------------------------------------------- inceleme #7

class FinishedOnTheWayOutFeedsTest(OwnerRegistry):
    """inceleme-b28 #7: the soup served while Klaus was still walking to his table fed
    nothing, and "çorbasını bitirip yurda dönüyor" was a walk: hunger never relieved."""

    def served_walking(self):
        klaus = body(wallet(KLAUS, "kafenin müşteri masasına oturup akşam yemeğini bekliyor",
                            CAFE, at=at(17, 18)), hunger=84.0)
        needs.update(klaus)
        money.update(klaus, OWNERS)
        klaus.planned_path = [(1, 1), (2, 2)]  # still walking to the table
        isa = isabella("çorbayı Klaus'un masasına götürüyor", at(17, 18))
        money.update(isa, OWNERS)
        money.served(isa, "Buyur Klaus, çorba sıcak sıcak.", KLAUS, OWNERS)
        self.assertEqual(klaus.money, 440)
        self.assertEqual(klaus.needs["hunger"], 84.0)
        return klaus

    def test_finishing_it_on_the_way_feeds_once(self):
        klaus = self.served_walking()
        walking(klaus, "çorbasını bitirip yurda dönüyor", DORM)
        fed = klaus.needs["hunger"]
        self.assertLessEqual(fed, 84.0 + 1 - needs.MEAL_FIRST)
        self.assertTrue(klaus.meals_eaten)
        walking(klaus, "çorbasını bitirip yurda dönüyor", DORM)
        self.assertGreaterEqual(klaus.needs["hunger"], fed)  # once
        self.assertEqual(klaus.money, 440)

    def test_a_walk_naming_nothing_served_feeds_nothing(self):
        klaus = self.served_walking()
        walking(klaus, "kahvesini bitirip yurda dönüyor", DORM)
        self.assertGreater(klaus.needs["hunger"], 84.0)

    def test_a_walk_after_a_seated_serve_feeds_no_second_time(self):
        klaus = body(wallet(KLAUS, "kafenin müşteri masasına oturup akşam yemeğini bekliyor",
                            CAFE, at=at(17, 18)), hunger=84.0)
        needs.update(klaus)
        money.update(klaus, OWNERS)
        isa = isabella("çorbayı Klaus'un masasına götürüyor", at(17, 18))
        money.update(isa, OWNERS)
        money.served(isa, "Buyur Klaus, çorba sıcak sıcak.", KLAUS, OWNERS)
        fed = klaus.needs["hunger"]
        walking(klaus, "çorbasını bitirip yurda dönüyor", DORM)
        self.assertGreaterEqual(klaus.needs["hunger"], fed)


# --------------------------------------------------------------------------- hakem #3

LUNCH_SLOT = "Hobbs Cafe'de öğle yemeğini yiyor"  # 11:13:20, Maria's schedule slot


def owner_text(isa, nearby, context=None):
    with mock.patch.object(cs, "_get_recent_memories", return_value=""):
        return cs.build_step_prompt(isa, [], nearby, {}, conversation_context=context)


class AScheduleMealIsAnOrderTest(OwnerRegistry):
    """hakem-kosu22 #3: Maria's slot "Hobbs Cafe'de öğle yemeğini yiyor" (coffee served at
    10:45, no meal ordered) became "yemeğini bekliyor" for 34 minutes; Isabella, never told,
    said "Yemeğin mutfakta değil, tam önünde Maria"."""

    def scene(self, coffee=True):
        maria = guest_persona(MARIA, at(10, 40))
        isa = owner_persona(at(10, 45), guest=MARIA)
        if coffee:
            money.served(isa.scratch, "Buyur Maria, kahven hazır.", MARIA)
        s = maria.scratch
        s.curr_time = at(11, 13)
        s.act_description = LUNCH_SLOT
        money.update(s)
        isa.scratch.curr_time = at(11, 33)
        return maria, isa

    def test_the_slot_is_an_order_the_owner_is_told(self):
        maria, isa = self.scene()
        self.assertEqual(maria.scratch.act_description, "yemeğini bekliyor")
        text = owner_text(isa, [(MARIA, maria.scratch.act_description, 3)],
                          [(MARIA, "Öğle yemeğim hâlâ yolda mı?")])
        self.assertIn("Maria 11:13'te yemek istedi", text)
        self.assertIn("henüz servis etmedin", text)
        self.assertIn("Maria'ya bugün verdiklerin: 10:45'te kahve", text)

    def test_told_without_being_asked(self):
        maria, isa = self.scene()
        text = owner_text(isa, [(MARIA, maria.scratch.act_description, 3)])
        self.assertIn("Maria 11:13'te yemek istedi", text)
        self.assertIn("Maria'ya bugün verdiklerin: 10:45'te kahve", text)

    def test_an_empty_ledger_is_said(self):
        maria, isa = self.scene(coffee=False)
        text = owner_text(isa, [(MARIA, maria.scratch.act_description, 3)])
        self.assertIn("Maria'ya bugün henüz bir şey vermedin", text)
        self.assertIn("henüz servis etmedin", text)

    def test_a_serve_naming_nothing_is_the_lunch(self):
        maria, isa = self.scene()
        money.served(isa.scratch, "Buyur Maria, afiyet olsun.", MARIA)
        self.assertEqual(maria.scratch.money, 500 - money.DRINK_PRICE - money.MEAL_PRICE)
        maria.scratch.curr_time = at(11, 34)
        money.update(maria.scratch)
        self.assertEqual(maria.scratch.act_description, LUNCH_SLOT)


# --------------------------------------------------------------------------- hakem #6

CONTINUING = json.dumps({"continuing": True, "social": None})
ANSWERED = json.dumps({"continuing": True, "social": {
    "conversation_line": "Tamam, annene selam söyle.", "target": MARIA}})


class AGoodbyeDueIsCompanyTest(Town):
    """hakem-kosu22 #6: Isabella's deferred compaction fired at 174K in the step Maria said
    "Ben kaçıyorum, annemi aramam lazım. 20:30'da kurabiyeyi unutma"; she answered from 0K."""

    def isabella(self, farewell=True, spoke=False):
        now = at(17, 47)
        isa = resident(ISA, COUNTER, now)
        s = isa.scratch
        s.act_description = "tezgâhın arkasına geçip kafedeki son müşterileri bekliyor"
        s.chatting_with, s.conversation_group_id, s.chat = None, None, []
        isa._in_room, isa._in_sight, isa._in_building = [MARIA], [MARIA], [MARIA]
        isa._together_since = {MARIA: now - datetime.timedelta(minutes=30)}
        maria = resident(MARIA, "the Ville:Dorm for Oak Hill College:Maria Lopez's room:desk",
                         now)
        maria.scratch.act_description = "yurda dönüp odasında ailesini telefonla arıyor"
        maria._farewell_now = farewell
        if spoke:
            maria._last_spoke_at = now
        client, patcher = client_for(isa, prompt_chars=2_700)
        self.addCleanup(patcher.stop)
        return client

    def test_the_goodbye_step_waits(self):
        self.assertFalse(self.isabella()._compaction_due(174_198, CONTINUING))

    def test_a_line_said_this_step_waits(self):
        self.assertFalse(self.isabella(farewell=False, spoke=True)
                         ._compaction_due(174_198, CONTINUING))

    def test_answered_or_no_line_compacts(self):
        self.assertTrue(self.isabella()._compaction_due(174_198, ANSWERED))
        self.assertTrue(self.isabella(farewell=False)._compaction_due(174_198, CONTINUING))


# --------------------------------------------------------------------------- hakem #8

class LyingInBedThinkingIsNoNightTest(OwnerRegistry):
    """hakem-kosu22 #8: Isabella (sleep 22-06, fatigue 99.7) "yatağına uzanıp gün boyunca
    olanları düşünerek dinleniyor" at 21:57 for 60 min dreamt and was compacted; she went to
    sleep at 22:57 ("yatağına girip uyumaya hazırlanıyor")."""

    THINKS = "yatağına uzanıp gün boyunca olanları düşünerek dinleniyor"

    def isabella(self, when, act=None):
        act = act or self.THINKS
        return wallet(ISA, act, "the Ville:Isabella Rodriguez's apartment:main room:bed",
                      at=when, temperament={"sleep_hours": [22, 6]}, needs_time=when,
                      needs={"hunger": 51.0, "fatigue": 99.7, "bladder": 42.0},
                      needs_alerted=set())

    def test_the_runs_lie_down_is_no_night(self):
        for when in (at(21, 57), at(22, 10)):
            s = self.isabella(when)
            self.assertFalse(needs.is_asleep(s, self.THINKS), when)
            self.assertFalse(needs.is_night_sleep(s, self.THINKS, 60), when)

    def test_resting_in_bed_is_no_night_until_long(self):
        s = self.isabella(at(21, 57), "yatağına uzanıp dinleniyor")
        self.assertTrue(needs.is_asleep(s))  # fatigue still falls (run 18)
        self.assertFalse(needs.is_night_sleep(s, "yatağına uzanıp dinleniyor", 60))
        self.assertFalse(needs.is_night_sleep(self.isabella(at(22, 30)),
                                              "yatağına uzanıp dinleniyor", 60))
        self.assertTrue(needs.is_night_sleep(s, "yatağına uzanıp dinleniyor", 420))

    def test_the_real_sleep_is_the_night(self):
        for when, act in ((at(22, 57), "yatağına girip uyumaya hazırlanıyor"),
                          (at(21, 57), "yatağına uzanıp gözlerini kapatıyor"),
                          (at(21, 57), "yatağına uzanıp uyuyor"),
                          # run 15, 22:01: eyes closing is falling asleep
                          (at(22, 1), "yatakta uzanıp dinleniyor, gözleri yavaş yavaş kapanıyor")):
            self.assertTrue(needs.is_night_sleep(self.isabella(when, act), act, 60), act)
