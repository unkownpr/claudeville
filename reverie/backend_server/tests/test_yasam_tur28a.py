"""Regression tests for run 21 (hakem-kosu21 new top 8 #1, #2, #3, #5, #6 in part), round
B28a: a served dinner fed nothing, the till invented an order for a guest's own snack, a
compaction fell on the step the partner was about to be met, goods taken on the walk out of
a shop went unpaid, and the FEELINGS example word became a label. Plus a served snack let
an unserved drink through. The sentences are the run's own. No real Claude calls."""

import json
from types import SimpleNamespace as N

from persona import money, needs
from persona.prompt_template import claude_structure as cs
from tests.test_yasam_tur9a import CAFE, COUNTER, ISA, KLAUS, MARIA, MIN, OWNERS, wallet
from tests.test_yasam_tur14a import at, body, step
from tests.test_yasam_tur14b import TOILET, Town, client_for, resident
from tests.test_yasam_tur16a import OwnerRegistry
from tests.test_yasam_tur20a import isabella

# Run 21, 17:17:40-17:37:30 (movement/*.json), Klaus's own caption; the serve at 17:31:30
KLAUS_WAITS = "kafenin müşteri masasına oturup akşam yemeğini bekliyor"
ISA_CARRIES = "çorbayı Klaus'un masasına götürüyor"
SOUP_LINE = "Buyur Klaus, çorba sıcak sıcak. Ekmeğini de unutma."
# 12:18:50 and 12:24:50, Maria (hunger 44, nothing ordered this visit)
MARIA_TOILET = "Hobbs Cafe'nin tuvaletinde ihtiyacını gideriyor"
MARIA_SNACK = "müşteri masasında hafif bir şeyler atıştırıyor"
# 08:33:00 and 08:46:20, Isabella
SUPPLY = "the Ville:Harvey Oak Supply Store:supply store:supply store product shelf"
PICKS = "ürün rafına bakıp parti için balon ve kağıt süsleri seçiyor"
TAKES_OUT = "balonları ve süsleri alıp kafeye geri yürüyor"


def guest_entry(name):
    return (money._guests.get("Hobbs Cafe") or {}).get(name)


def seated_klaus(when, hunger=84.0):
    klaus = body(wallet(KLAUS, KLAUS_WAITS, CAFE, at=when), hunger=hunger)
    needs.update(klaus)
    money.update(klaus, OWNERS)
    return klaus


def serve_soup(when):
    isa = isabella(ISA_CARRIES, when)
    money.update(isa, OWNERS)
    money.served(isa, SOUP_LINE, KLAUS, OWNERS)
    return isa


# --------------------------------------------------------------------------- 1. served soup

class AServedMealFeedsTest(OwnerRegistry):
    """#1: 17:31:30 Klaus paid 60 TL for the soup and stayed at hunger 84 -> 98."""

    def test_the_runs_serve_bills_and_feeds(self):
        klaus = seated_klaus(at(17, 18))
        serve_soup(at(17, 18))
        self.assertEqual(klaus.money, 440)
        self.assertLessEqual(klaus.needs["hunger"], 84.0 - needs.MEAL_FIRST)
        self.assertTrue(klaus.meals_eaten)

    def test_served_again_feeds_no_more(self):
        klaus = seated_klaus(at(17, 18))
        serve_soup(at(17, 18))
        after = klaus.needs["hunger"]
        serve_soup(at(17, 18))  # after a compaction
        self.assertEqual(klaus.needs["hunger"], after)
        self.assertEqual(klaus.money, 440)

    def test_eating_it_later_is_the_same_sitting(self):
        klaus = seated_klaus(at(17, 18))
        serve_soup(at(17, 18))
        step(klaus, KLAUS_WAITS, minutes=25)
        before = klaus.needs["hunger"]
        step(klaus, "çorbasını kaşıklayarak yiyor", minutes=1)
        # Per minute, not a second MEAL_FIRST half
        self.assertGreater(klaus.needs["hunger"], before - 2 * needs.RELIEF["hunger"])
        self.assertEqual(klaus.money, 440)

    def test_a_guest_on_the_way_is_not_fed_by_the_serve(self):
        klaus = seated_klaus(at(17, 18))
        klaus.planned_path = [(1, 1), (2, 2)]
        serve_soup(at(17, 18))
        self.assertEqual(klaus.needs["hunger"], 84.0)


# --------------------------------------------------------------------------- 2. own snack

class AnUnorderedSnackIsNoOrderTest(OwnerRegistry):
    """#2: 12:25:00 Maria's own "hafif bir şeyler atıştırıyor" became "siparişini bekliyor";
    the invented order was served and billed. Nothing named and nothing ordered is no wait:
    the caption stays, nothing is fed or billed, and nothing is said to be missing
    (inceleme-b28 #5: "Önünde yiyecek yok" under her own snack, B29a)."""

    def maria(self, hunger=44.0):
        money.update(isabella("tezgâhın arkasında bekliyor", at(12, 18)), OWNERS)
        maria = body(wallet(MARIA, MARIA_TOILET, TOILET, at=at(12, 18)), hunger=hunger)
        needs.update(maria)
        money.update(maria, OWNERS)
        return maria

    def test_the_runs_snack_is_no_wait(self):
        maria = self.maria()
        step(maria, MARIA_SNACK, minutes=6, address=CAFE)
        step(maria, MARIA_SNACK, minutes=1)
        self.assertEqual(maria.act_description, MARIA_SNACK)
        self.assertIsNone(guest_entry(MARIA).get("held_caption"))
        self.assertEqual(maria.money, 500)
        self.assertGreater(maria.needs["hunger"], 44.0)
        self.assertIsNone(money.nothing_brought(maria, OWNERS))

    def test_an_ordered_snack_still_waits(self):
        maria = self.maria()
        step(maria, "müşteri masasına oturuyor", minutes=5, address=CAFE)
        money.ordered(maria, "Isabella, bir kurabiye alabilir miyim?", ISA, OWNERS)
        step(maria, "masasında kurabiyesini yiyor", minutes=1)
        self.assertEqual(maria.act_description, "kurabiyesini bekliyor")
        self.assertEqual(maria.money, 500)

    def test_a_meal_nobody_brought_still_waits(self):
        maria = self.maria()
        step(maria, "masasında sandviçini yiyor", minutes=6, address=CAFE)
        self.assertEqual(maria.act_description, "sandviçini bekliyor")
        self.assertEqual(maria.money, 500)


    def test_a_meal_naming_nothing_ordered_by_nobody_is_no_order(self):
        maria = self.maria()
        step(maria, "masasında bir şeyler yiyor", minutes=6, address=CAFE)
        self.assertEqual(maria.act_description, "masasında bir şeyler yiyor")
        self.assertEqual(maria.money, 500)  # not fed, not billed: nobody brought it
        self.assertGreater(maria.needs["hunger"], 44.0)


class AServedSnackIsNoDrinkTest(OwnerRegistry):
    """B27a's rest: a served counter snack let a drink nobody served through (_RANK)."""

    def test_a_served_snack_does_not_serve_a_coffee(self):
        money.update(isabella("tezgâhın arkasında bekliyor", at(12, 18)), OWNERS)
        maria = body(wallet(MARIA, "müşteri masasına oturuyor", CAFE, at=at(12, 18)),
                     hunger=44.0)
        money.update(maria, OWNERS)
        isa = isabella("kurabiyeyi Maria'nın masasına götürüyor", at(12, 18))
        money.served(isa, "Buyur Maria, kurabiyen.", MARIA, OWNERS)
        self.assertTrue(money.may_eat(maria, "snack", "kurabiyesini yiyor", OWNERS))
        self.assertFalse(money.may_eat(maria, "drink", "kahvesini içiyor", OWNERS))

    def test_a_served_meal_still_comes_with_its_drink(self):
        money.update(isabella("tezgâhın arkasında bekliyor", at(12, 18)), OWNERS)
        maria = body(wallet(MARIA, "müşteri masasına oturuyor", CAFE, at=at(12, 18)),
                     hunger=44.0)
        money.update(maria, OWNERS)
        isa = isabella("sandviçi Maria'nın masasına götürüyor", at(12, 18))
        money.served(isa, "Buyur Maria, sandviçin.", MARIA, OWNERS)
        self.assertTrue(money.may_eat(maria, "drink", "kahvesini içiyor", OWNERS))


# --------------------------------------------------------------------------- 3. compaction

ANSWER_TO_SALON = json.dumps({
    "continuing": False, "social": None,
    "action": {"description": "Kafenin salonuna dönüp müşteri masasında hafif bir şeyler "
                              "atıştırıyor",
               "location": {"sector": "Hobbs Cafe", "arena": "cafe",
                            "object": "cafe customer seating"}}})
CONTINUING = json.dumps({"continuing": True, "social": None})


class ThePartnerAheadIsCompanyTest(Town):
    """#3: 12:23:00 Maria compacted at 107K in the cafe toilet on the answer walking her into
    the salon where Isabella was; Isabella's line came 10 s later on a 0K Maria."""

    def maria(self, isa_address="the Ville:Hobbs Cafe:cafe:cooking area", isa_path=()):
        now = at(12, 23)
        maria = resident(MARIA, TOILET, now, tile=(74, 26))
        s = maria.scratch
        s.act_description = MARIA_TOILET
        s.chatting_with, s.conversation_group_id, s.chat = None, None, []
        maria.a_mem = N(seq_chat=[N(created=now - 51 * MIN, object=ISA,
                                    filling=[[ISA, "Pastayı başarılı yap Isabella.", MARIA]])])
        maria._last_line_at = now - 51 * MIN
        maria._in_room, maria._in_sight, maria._in_building = [], [], [ISA]
        maria._together_since = {}
        isa = resident(ISA, isa_address, now, tile=(77, 19))
        isa.scratch.act_description = "kafenin mutfağında hızlıca öğle yemeği hazırlayıp yiyor"
        isa.scratch.planned_path = list(isa_path)
        client, patcher = client_for(maria)
        self.addCleanup(patcher.stop)
        return client

    def test_the_runs_step_waits(self):
        self.assertFalse(self.maria(isa_address=CAFE)._compaction_due(107_186, ANSWER_TO_SALON))

    def test_a_partner_walking_up_to_me_waits(self):
        client = self.maria(isa_path=[(76, 21), (75, 24), (74, 27)])
        self.assertFalse(client._compaction_due(107_186, CONTINUING))

    def test_alone_in_the_toilet_it_still_compacts(self):
        self.assertTrue(self.maria()._compaction_due(107_186, CONTINUING))
        self.assertTrue(self.maria(isa_address="the Ville:Oak Hill College:library:library "
                                               "table")._compaction_due(107_186,
                                                                        ANSWER_TO_SALON))


# --------------------------------------------------------------------------- 5. walk out

class GoodsTakenOnTheWayOutArePaidTest(OwnerRegistry):
    """#5: 08:46:20 "balonları ve süsleri alıp kafeye geri yürüyor" left the shop unpaid
    (1500 TL unchanged, scratch.purchases empty) and the balloons were bought again."""

    def shop(self):
        isa = body(wallet(ISA, PICKS, SUPPLY, at=at(8, 33), job={"owns": ["Hobbs Cafe"]}))
        money.update(isa, OWNERS)
        step(isa, PICKS, minutes=12)
        self.assertEqual(isa.money, 500)
        return isa

    def walk_out(self, isa, act=TAKES_OUT):
        isa.planned_path = [(1, 1), (2, 2)]
        isa.on_site = False
        step(isa, act, minutes=1, address=COUNTER)

    def test_the_runs_walk_out_bills_the_purchase(self):
        isa = self.shop()
        self.walk_out(isa)
        self.assertEqual(isa.money, 500 - money.PURCHASE_PRICE)
        self.assertEqual(len(isa.purchases), 1)
        self.assertIn("Harvey Oak Supply Store", isa.purchases[0][1])
        step(isa, TAKES_OUT, minutes=1)
        self.assertEqual(isa.money, 500 - money.PURCHASE_PRICE)  # once per visit

    def test_a_walk_out_without_a_take_bills_nothing(self):
        isa = self.shop()
        self.walk_out(isa, "kafeye geri yürüyor")
        self.assertEqual(isa.money, 500)

    def test_a_walk_with_a_take_from_no_shop_bills_nothing(self):
        isa = body(wallet(ISA, "masada not alıyor", "the Ville:Oak Hill College:library:"
                          "library table", at=at(8, 33), job={"owns": ["Hobbs Cafe"]}))
        money.update(isa, OWNERS)
        step(isa, "masada kitap okuyor", minutes=10)
        self.walk_out(isa, "kitaplarını alıp kafeye geri yürüyor")
        self.assertEqual(isa.money, 500)


# --------------------------------------------------------------------------- 6. example word

class TheFeelingsExampleNamesNoLabelTest(Town):
    """#6: "warmth", the FEELINGS example's event, was the label of 17 of 72 feelings."""

    def test_the_example_entry_has_no_label_word(self):
        text = cs.build_initial_prompt(resident(MARIA, CAFE, at(9)))
        block = text[text.index("=== FEELINGS ==="):text.index("=== CONTINUING")]
        example = next(line for line in block.splitlines() if line.startswith('{"event"'))
        self.assertNotIn("warmth", example)
        self.assertIn("warmth", block)  # the list still names it
