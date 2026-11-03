"""Regression tests for the run-19 aliveness review (hakem-kosu19, new top 8 #1, #7, #8):
the pasta that was served, billed and eaten by nobody, three balloon purchases for 0 TL
that a compaction forgot, a dinner eaten before it was carried, and the owner who fed
everyone going to bed without dinner. The sentences are the run's own.
No real Claude calls."""

import contextlib
import io
import re
from types import SimpleNamespace as N
from unittest import mock

from persona import money, needs
from persona.prompt_template import claude_structure as cs
from tests.test_yasam_tur9a import ISA, KLAUS, MARIA, MIN, OWNERS, SEC, wallet
from tests.test_yasam_tur14a import CAFE, at, body, step
from tests.test_yasam_tur16a import OwnerRegistry
from tests.test_yasam_tur20a import isabella, seated_klaus

STORE = "the Ville:Harvey Oak Supply Store:supply store:shelf"
HOME = "the Ville:Isabella Rodriguez's apartment:main room"
# Run 19 (conversations.jsonl a6410efc)
HIS_ORDER = "Dürüst olayım, kahveyi azaltmaya çalışıyorum. Bu sefer kahve olsun."
LINE_1640 = "Buyur Klaus, kahven hazır. Pasta da yanında, yarın beşte gelmeyi unutma."
LINE_1704 = "Buyur Klaus, pastan hazır. Bu sefer kahveyi bekletmeden yersin umarım."
EATS_1640 = "kahvesi ve pastasıyla masasında oturup yiyor"
EATS_1704 = "pastasını alıp müşteri koltuğuna oturarak yiyor"


def guest_entry(name=KLAUS):
    return (money._guests.get("Hobbs Cafe") or {}).get(name)


def ordering_klaus(when):
    klaus = seated_klaus(when)
    money.ordered(klaus, HIS_ORDER, ISA)
    return klaus


def quiet(fn, *args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        fn(*args)
    return out.getvalue()


# --------------------------------------------------------------------------- 1. pasta

class OneFoodListTest(OwnerRegistry):
    """#1: "pasta" was in FOOD_THING_RE (served) and not in _things (billed, eaten)."""

    def test_every_food_word_is_a_thing_and_classed(self):
        words = needs.MEAL_WORDS + needs.FOOD_WORDS + needs.SNACK_WORDS + needs.DRINK_WORDS
        for word in words:
            plain = re.sub(r"\(.*?\)|\\b", "", word)
            if plain == "atıştır":
                continue  # a verb, never the thing a caption waits for
            self.assertTrue(money.FOOD_THING_RE.search(plain), plain)
            self.assertTrue(money._things(plain), plain)

    def test_pasta_is_a_snack(self):
        self.assertEqual(money._things("Buyur Klaus, pastan hazır."), ["a snack"])
        self.assertEqual(needs.hunger_kind(EATS_1704), "snack")
        self.assertEqual(needs.hunger_kind(EATS_1640), "snack")
        self.assertIsNone(needs.hunger_kind("pastaneye bakıyor"))

    def test_lookalikes_are_no_food(self):
        for text in ("erkek banyosuna gidiyor", "kekik kokusu", "Buyur, tuvalet boş"):
            self.assertIsNone(money.FOOD_THING_RE.search(text), text)

    def test_coffee_then_the_pasta_is_billed_and_eaten(self):
        # 16:40 the coffee alone was served; 17:04 "pastan hazır" fell back to the paid
        # coffee: no bill, and his eating was held as "pastasını bekliyor"
        isa = isabella("Klaus'un pastasını tezgâhtan alıp masasına servis ediyor", at(17, 4))
        klaus = ordering_klaus(at(16, 35))
        money.served(isa, "Buyur Klaus, kahven hazır.", KLAUS)
        self.assertEqual(klaus.money, 475)
        money.served(isa, LINE_1704, KLAUS)
        self.assertEqual(klaus.money, 455)
        self.assertEqual(guest_entry()["served"]["what"], "a snack")
        hunger = klaus.needs["hunger"]
        step(klaus, EATS_1704)
        self.assertEqual(klaus.act_description, EATS_1704)
        self.assertLess(klaus.needs["hunger"], hunger)

    def test_pasta_beside_the_coffee_is_served_with_it(self):
        isa = isabella("tezgâhın arkasında bekliyor", at(16, 40))
        klaus = ordering_klaus(at(16, 35))
        money.served(isa, LINE_1640, KLAUS)
        self.assertEqual(klaus.money, 455)  # coffee 25 + pasta 20
        step(klaus, EATS_1640)
        self.assertEqual(klaus.act_description, EATS_1640)

    def test_beside_it_alone_is_no_serving(self):
        # Real lines (kosu logs): an invitation and a request, nothing served before
        for line in ("Makale mi? Gel, kafede bir köşeye otur, kahve de yanında.",
                     "Pastayı unutur muyum hiç! Yarın saat beşte kafede parti var, sen de "
                     "gel; ödevlerini de yanında getir, tatlı yersin."):
            self.assertEqual(money._serving(line, None), [], line)

    def test_a_food_not_classed_is_logged_not_the_order(self):
        isa = isabella("tezgâhın arkasında bekliyor", at(17, 4))
        klaus = ordering_klaus(at(16, 35))
        snacks = tuple(w for w in needs.SNACK_WORDS if not w.startswith("pasta"))
        with mock.patch.object(money, "SNACK_WORDS", snacks):
            log = quiet(money.served, isa, "Buyur Klaus, pastan hazır.", KLAUS)
        self.assertEqual(klaus.money, 500)  # not his order's coffee
        self.assertIsNone(guest_entry()["served"])
        self.assertIn("🧾", log)
        self.assertIn("pasta", log)

    def test_ready_and_taken_by_the_guest_is_served(self):
        # "pastan hazır" from behind the counter, and Klaus takes it himself
        isa = isabella("tezgâhta pasta dilimliyor", at(17, 4))
        klaus = ordering_klaus(at(16, 35))
        money.served(isa, "Klaus, pastan hazır.", KLAUS)
        self.assertIsNone(guest_entry()["served"])  # ready is not handed over
        hunger = klaus.needs["hunger"]
        step(klaus, EATS_1704)
        self.assertEqual(klaus.act_description, EATS_1704)
        self.assertLess(klaus.needs["hunger"], hunger)
        self.assertEqual(klaus.money, 480)

    def test_ready_for_someone_else_is_not_taken(self):
        isa = isabella("tezgâhta pasta dilimliyor", at(17, 4))
        klaus = ordering_klaus(at(16, 35))
        money.update(body(wallet(MARIA, "masaya oturuyor", CAFE, at=at(16, 50))), OWNERS)
        money.served(isa, "Maria, pastan hazır.", KLAUS)
        step(klaus, EATS_1704)
        self.assertEqual(klaus.act_description, "pastasını bekliyor")
        self.assertEqual(klaus.money, 500)


# --------------------------------------------------------------------------- 2. purchases

def shopper(act, when=at(8, 48)):
    return wallet(ISA, act, STORE, at=when, money=1500.0, living_area=HOME)


class PurchaseIsPaidTest(OwnerRegistry):
    """#7: three balloon trips to Harvey Oak, "kasada ödemesini yapıyor", 0 TL each."""

    RUN_19 = ("tezgâhta balon ve kalp süslerini alıp kasada ödemesini yapıyor",  # 08:46
              "Harvey Oak Supply Store'da yarınki parti için balon ve kalp süsleri alıyor",
              "parti için balon ve kalp süslerini tezgâhtan alıyor")  # 17:22

    def test_the_runs_purchases_are_paid(self):
        for act in self.RUN_19:
            s = shopper(act)
            money.update(s, OWNERS)
            self.assertEqual(s.money, 1350, act)
            self.assertEqual(len(s.purchases), 1, act)

    def test_not_buying_in_a_shop(self):
        for act in ("Harvey Oak Supply Store'da raflara bakıp balon seçmeyi düşünüyor",
                    "rafların önünde derin bir nefes alıyor",
                    "telefonuna balon fiyatları için not alıyor",
                    "kasada sırasını bekliyor ve balon alıyor"):
            s = shopper(act)
            money.update(s, OWNERS)
            self.assertEqual(s.money, 1500, act)

    def test_the_ledger_names_what_was_bought(self):
        s = shopper(self.RUN_19[0])
        money.update(s, OWNERS)
        persona = N(name=ISA, scratch=s, a_mem=None)
        ledger = cs.day_ledger(persona)
        self.assertIn("08:48", ledger)
        self.assertIn("150 TL", ledger)
        self.assertIn("balon", ledger)

    def test_buying_again_the_same_day_is_told(self):
        s = shopper(self.RUN_19[0])
        money.update(s, OWNERS)
        s.curr_time = at(14, 42)
        s.act_description, s.act_start_time = self.RUN_19[1], at(14, 42)
        s.act_address = "the Ville:Hobbs Cafe:cafe:cafe customer seating"
        money.update(s, OWNERS)  # back at the cafe in between: a new visit
        s.act_address = STORE
        self.assertIn("zaten alışveriş yaptın", cs._shopped_here(s))
        self.assertIn("08:48", cs._shopped_here(s))


# --------------------------------------------------------------------------- 3. dinner

class DinnerIsEatenWhenCarriedTest(OwnerRegistry):
    """#8a: 16:52:30 Maria's dinner was billed and eaten (88 -> 37) while Isabella was
    still walking it over ("götürüp servis ediyor", "yemeğin hazırlanıyor"); the serve
    caption came at 16:54:20."""

    SERVING = "Maria'ya akşam yemeğini masasına götürüp servis ediyor"

    def maria(self):
        m = body(wallet(MARIA, "yemeğini bekliyor", CAFE, at=at(16, 50)), hunger=88.0)
        money.update(m, OWNERS)
        return m

    def test_walking_it_over_is_not_served_yet(self):
        isa = isabella(self.SERVING, at(16, 52))
        isa.planned_path, isa.on_site = [(1, 1), (2, 1)], False
        maria = self.maria()
        money.served(isa, "Tamam Maria, yemeğin hazırlanıyor. Açlıktan ölmeden önce bir "
                          "kurabiye de yanına gelsin.", MARIA)
        isa.curr_time += 10 * SEC
        money.update(isa, OWNERS)
        self.assertIsNone(guest_entry(MARIA)["served"])
        step(maria, "Hobbs Cafe'de akşam yemeğini sipariş edip yemeye başlıyor")
        self.assertEqual(maria.money, 500)
        self.assertGreater(maria.needs["hunger"], 87)
        isa.planned_path, isa.on_site = [], True  # arrived at her table
        isa.curr_time += 2 * MIN
        money.update(isa, OWNERS)
        self.assertEqual(guest_entry(MARIA)["served"]["what"], "a meal")
        self.assertEqual(maria.money, 440)

    def test_being_made_is_no_serving(self):
        isa = isabella("tezgâhın arkasında bekliyor", at(16, 52))
        self.maria()
        for line in ("Buyur Maria, yemeğin hazırlanıyor.", "Maria, yemeğini hazırlıyorum."):
            money.served(isa, line, MARIA)
            self.assertIsNone(guest_entry(MARIA)["served"], line)
        # A real owner action (kosu logs): getting ready to serve is not serving
        self.assertEqual(money._serving("Tezgâhın arkasına geçip kalan müşterilere servis "
                                        "yapmaya hazırlanıyor"), [])
        money.served(isa, "Buyur Maria, yemeğin hazır.", MARIA)
        self.assertEqual(guest_entry(MARIA)["served"]["what"], "a meal")


class OwnersDinnerTest(OwnerRegistry):
    """#8b: Isabella's 18:28 cookie and 20:25 fridge snack were "akşam yemeğini yedin" in
    TODAY SO FAR, "you last ate at 20:33", and she slept at 22:15 at hunger 72."""

    def test_an_evening_snack_is_no_dinner(self):
        self.assertEqual(cs._meal_label(at(18, 28), "kurabiyelerden birini tezgâhta yiyip "
                                                    "kafenin boşluğuna bakıyor"),
                         "bir şeyler atıştırdın")
        self.assertEqual(cs._meal_label(at(20, 25), "buzdolabından bir şeyler çıkarıp "
                                                    "ayakta atıştırıyor"),
                         "bir şeyler atıştırdın")
        self.assertEqual(cs._meal_label(at(19, 0), "mutfakta makarna yiyor"),
                         "akşam yemeğini yedin")

    def test_last_ate_says_only_a_snack(self):
        s = N(curr_time=at(20, 25), needs_time=at(20, 25), act_address=HOME,
              act_description="buzdolabından bir şeyler çıkarıp ayakta atıştırıyor",
              needs={"hunger": 72.0, "fatigue": 80.0, "bladder": 10.0}, needs_alerted=set(),
              planned_path=[], on_site=True, last_meal=at(12, 0), living_area=HOME)
        s.curr_time += 8 * MIN
        needs.update(s)
        s.curr_time += 60 * MIN
        line = needs.last_meal_line(s)
        self.assertIn("20:33", line)
        self.assertIn("snack", line)

    def test_bed_nudge_hungry_says_eat_first(self):
        s = N(living_area=HOME, needs={"hunger": 72.0, "fatigue": 95.0, "bladder": 10.0})
        self.assertIn("Karnın da aç", needs.bed_line(s))
        s.needs["hunger"] = 30.0
        self.assertNotIn("Karnın", needs.bed_line(s))
