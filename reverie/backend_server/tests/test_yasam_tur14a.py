"""Regression tests for the run-14 aliveness review (hakem-kosu14, items 1, 2, 5, 6):
guests feeding and billing themselves, a promise billed as a handover, meal and chore
slots blind to what was done today, and a toilet walk announced three times.
No real Claude calls."""

from types import SimpleNamespace as N
from unittest import mock

from persona import money, needs
from persona.prompt_template import claude_structure as cs
from tests.test_persona import T0, make_persona
from tests.test_yasam_tur9a import COUNTER, ISA, KLAUS, MARIA, MIN, OWNERS, MoneyState, wallet

CAFE = "the Ville:Hobbs Cafe:cafe:cafe customer seating"
DORM_ROOM = "the Ville:Dorm:room:desk"


def at(hour, minute=0):
    return T0.replace(hour=hour, minute=minute)


def body(s, hunger=100.0, bladder=10.0):
    s.needs = {"hunger": hunger, "fatigue": 10.0, "bladder": bladder}
    s.needs_time, s.needs_alerted = s.curr_time, set()
    return s


def step(s, act, minutes=1, address=None):
    """The persona's next step doing `act`, body then money (as Persona runs it)."""
    s.curr_time += minutes * MIN
    s.act_description = act
    if address:
        s.act_address = address
    needs.update(s)
    money.update(s, OWNERS)


def owner_here():
    isa = wallet(ISA, "tezgâhta bekliyor", COUNTER, job={"owns": ["Hobbs Cafe"]})
    money.update(isa, OWNERS)
    return isa


class Owned(MoneyState):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(money, "OWNERS", OWNERS)
        patcher.start()
        self.addCleanup(patcher.stop)


# --------------------------------------------------------------------------- 1. self-service

class GuestDoesNotFeedThemselvesTest(Owned):
    """#1: in someone else's place eating needs a serving (or the counter)."""

    def test_klaus_dinner_while_isabella_still_asks(self):
        # 17:18 Klaus sits, "akşam yemeğini yiyor"; Isabella: "bir şey ister misin?"
        isa = owner_here()
        klaus = body(wallet(KLAUS, "masaya oturuyor", CAFE, at=at(17, 17)))
        money.update(klaus, OWNERS)
        money.served(isa, "Klaus, hoş geldin! Bir şey ister misin?", KLAUS)
        step(klaus, "akşam yemeğini yiyor")
        step(klaus, "akşam yemeğini yiyor")
        self.assertEqual(klaus.money, 500)
        self.assertGreaterEqual(klaus.needs["hunger"], 99)
        self.assertIsNone(money._guests["Hobbs Cafe"][KLAUS]["served"])
        self.assertFalse(getattr(isa, "servings", None))

    def test_klaus_snack_unserved_is_not_billed(self):
        # 12:19 Klaus 20 TL unserved while Isabella eats her own lunch
        owner_here()
        klaus = body(wallet(KLAUS, "masaya oturuyor", CAFE, at=at(12, 18)), hunger=70)
        money.update(klaus, OWNERS)
        step(klaus, "kurabiyesini atıştırıyor")
        self.assertEqual(klaus.money, 500)
        self.assertGreater(klaus.needs["hunger"], 70)

    def test_maria_dinner_nobody_served(self):
        # 16:56 Maria, hunger 28, back from the toilet: 60 TL for a dinner nobody brought
        owner_here()
        maria = body(wallet(MARIA, "masasına dönüyor", CAFE, at=at(16, 55)), hunger=28)
        money.update(maria, OWNERS)
        step(maria, "Hobbs Cafe'de akşam yemeğini yiyor")
        self.assertEqual(maria.money, 500)
        self.assertGreater(maria.needs["hunger"], 28)

    def test_guest_prompt_says_nothing_was_brought(self):
        owner_here()
        p = make_persona(KLAUS)
        s = p.scratch
        s.curr_time, s.act_address, s.act_description = at(17, 17), CAFE, "masaya oturuyor"
        s.act_start_time, s.act_duration, s.money, s.money_time = s.curr_time, 30, 500.0, s.curr_time
        s.living_area, s.needs = "the Ville:Dorm:room", {"hunger": 100.0, "fatigue": 10.0,
                                                          "bladder": 10.0}
        s.needs_time = s.curr_time
        money.update(s, OWNERS)
        s.curr_time += MIN
        s.act_description = "akşam yemeğini yiyor"
        text = cs.build_step_prompt(p, [], [], {})
        self.assertIn("henüz bir şey getirilmedi", text)

    def test_served_then_eaten_relieves_and_bills_once(self):
        isa = owner_here()
        klaus = body(wallet(KLAUS, "masaya oturuyor", CAFE, at=at(17, 17)))
        money.update(klaus, OWNERS)
        money.served(isa, "Buyur Klaus, akşam yemeğin hazır, afiyet olsun.", KLAUS)
        self.assertEqual(klaus.money, 500 - money.MEAL_PRICE)
        step(klaus, "akşam yemeğini yiyor")
        step(klaus, "akşam yemeğini yiyor")
        self.assertEqual(klaus.money, 500 - money.MEAL_PRICE)
        self.assertLess(klaus.needs["hunger"], 60)

    def test_owner_action_carrying_it_over_serves(self):
        isa = owner_here()
        klaus = body(wallet(KLAUS, "masaya oturuyor", CAFE, at=at(17, 17)))
        money.update(klaus, OWNERS)
        isa.curr_time += MIN
        isa.act_description = "Klaus'a çorbasını götürüyor"
        money.update(isa, OWNERS)
        step(klaus, "çorbasını kaşıklıyor")
        self.assertEqual(klaus.money, 500 - money.MEAL_PRICE)
        self.assertLess(klaus.needs["hunger"], 60)

    def test_taking_it_from_the_counter_is_allowed_and_billed(self):
        owner_here()
        klaus = body(wallet(KLAUS, "masaya oturuyor", CAFE, at=at(12, 18)), hunger=70)
        money.update(klaus, OWNERS)
        step(klaus, "tezgâhtan bir kurabiye alıyor")
        step(klaus, "kurabiyesini yiyor")
        self.assertEqual(klaus.money, 500 - money.SNACK_PRICE)
        self.assertLess(klaus.needs["hunger"], 70)

    def test_owner_eats_her_own_lunch(self):
        isa = body(owner_here(), hunger=60)
        step(isa, "tezgâhın arkasında öğle yemeğini yiyor")
        self.assertEqual(isa.money, 500)
        self.assertLess(isa.needs["hunger"], 60)

    def test_eating_at_home_still_works(self):
        klaus = body(wallet(KLAUS, "odasında akşam yemeğini yiyor", DORM_ROOM, at=at(19)),
                     hunger=80)
        money.update(klaus, OWNERS)
        step(klaus, "odasında akşam yemeğini yiyor")
        self.assertEqual(klaus.money, 500)
        self.assertLess(klaus.needs["hunger"], 80)


# --------------------------------------------------------------------------- 2. promise

class PromiseIsNoHandoverTest(Owned):
    """#2: "Kekten bir dilim ayırabilirim, yarısı senin sonuçta" is a promise."""

    def test_promise_clauses_are_not_serving(self):
        for line in ("Kekten bir dilim ayırabilirim, yarısı senin sonuçta",
                     "Sana bir dilim kek bırakırım, merak etme",
                     "Kurabiyeni yarına saklarım, senin o",
                     # the handover words with a set-aside verb: still a promise
                     "Bu kek senin, yarına saklarım",
                     "Al, kekten bir dilim de sana ayırabilirim",
                     "İşte bu kurabiye senin, sana bir tane bırakabilirim"):
            self.assertEqual(money._serving(line), [], line)

    def test_handover_still_serves(self):
        self.assertTrue(money._serving("Bu kahve senin"))
        self.assertTrue(money._serving("İşte kahven, afiyet olsun."))

    def test_promise_does_not_bill_maria(self):
        isa = owner_here()
        maria = wallet(MARIA, "masada oturuyor", CAFE, at=at(10, 13))
        money.update(maria, OWNERS)
        money.served(isa, "Kekten bir dilim ayırabilirim, yarısı senin sonuçta", MARIA)
        self.assertEqual(maria.money, 500)
        self.assertIsNone(money._guests["Hobbs Cafe"][MARIA]["served"])


# --------------------------------------------------------------------------- 5. slots

SCHEDULE = [["uyuyor", 420], ["kafeyi açıyor ve parti için kafeyi süslüyor", 240],
            ["kek hamurunu hazırlıyor", 60], ["öğle yemeği", 60], ["kafede çalışıyor", 55],
            ["geç bir öğle yemeği", 30], ["kek hamurunu hazırlıyor", 30],
            ["kek hamurunu fırına veriyor", 30], ["parti süslemelerini asıyor", 60],
            ["akşam yemeği", 120]]


def isabella_day():
    s = N(name=ISA, curr_time=at(8, 55), act_address=COUNTER, act_description="",
          act_start_time=None, planned_path=[], on_site=True, f_daily_schedule=SCHEDULE,
          purchases=[], meals_eaten=[], last_meal=None)
    body(s, hunger=30)
    for when, act in ((at(8, 55), "kafeyi parti için süslüyor"),
                      (at(9, 30), "kafede çalışıyor"),
                      (at(11, 31), "kek hamurunu hazırlıyor"),
                      (at(12, 1), "öğle yemeği yiyor")):
        s.curr_time = s.act_start_time = when
        s.act_description = act
        needs.update(s)
        s.curr_time = when + 5 * MIN
        needs.update(s)
    s.curr_time = at(13, 50)
    s.act_description, s.act_start_time = "kafede çalışıyor", at(13, 0)
    needs.update(s)
    return s


def slot(text, task):
    return next(line for line in text.splitlines() if line.endswith(task)
                or f" {task} (" in line)


class SlotsSeeTheDayTest(MoneyState):
    """#5: a meal slot right after a meal, and a chore done today, say so."""

    def test_late_lunch_slot_says_already_eaten(self):
        text = cs._format_remaining_schedule(isabella_day())
        self.assertIn("(zaten 12:01'de yedin)", slot(text, "geç bir öğle yemeği"))
        self.assertNotIn("zaten", slot(text, "akşam yemeği"))

    def test_chore_done_today_is_marked(self):
        text = cs._format_remaining_schedule(isabella_day())
        self.assertIn("(bugün 11:31'de yaptın)", slot(text, "kek hamurunu hazırlıyor"))
        self.assertIn("(bugün 08:55'te yaptın)", slot(text, "parti süslemelerini asıyor"))

    def test_other_step_and_recurring_work_are_not_marked(self):
        text = cs._format_remaining_schedule(isabella_day())
        self.assertNotIn("yaptın", slot(text, "kek hamurunu fırına veriyor"))
        self.assertNotIn("yaptın", slot(text, "kafede çalışıyor"))

    def test_no_mark_two_hours_after_the_meal(self):
        s = isabella_day()
        s.curr_time = at(14, 10)
        text = cs._format_remaining_schedule(s)
        self.assertNotIn("zaten", text)


# --------------------------------------------------------------------------- 6. toilet walk

def walker(act, address, hunger=100.0, bladder=90.0):
    s = N(name=KLAUS, curr_time=at(16, 54), act_description=act, act_address=address,
          planned_path=[(1, 0), (2, 0)], on_site=True, hunger_high_since=at(15, 50),
          relief_hold=None, temperament={})
    body(s, hunger=hunger, bladder=bladder)
    s.needs_alerted = {"bladder"}
    return s


class WalkToReliefIsQuietTest(MoneyState):
    """#6: a walk to where the need goes is no reason to decide again."""

    def test_starving_on_the_way_to_the_cafe_toilet(self):
        s = walker("Hobbs Cafe'nin tuvaletine gidiyor",
                   "the Ville:Hobbs Cafe:cafe bathroom:toilet")
        self.assertFalse(needs.urgent(s))

    def test_starving_on_the_way_to_dinner(self):
        s = walker("Hobbs Cafe'ye akşam yemeği için yürüyor", CAFE, bladder=10)
        self.assertFalse(needs.urgent(s))

    def test_hunger_turning_critical_on_the_way_to_food(self):
        s = walker("Hobbs Cafe'ye akşam yemeği için yürüyor", CAFE, hunger=90, bladder=10)
        s.hunger_high_since = None
        self.assertFalse(needs.urgent(s))

    def test_starving_elsewhere_still_asks(self):
        s = walker("kütüphaneye yürüyor", "the Ville:Oak Hill College:library:desk", bladder=10)
        self.assertTrue(needs.urgent(s))

    def test_starving_asks_after_arrival_not_in_the_toilet(self):
        s = walker("Hobbs Cafe'nin tuvaletine gidiyor",
                   "the Ville:Hobbs Cafe:cafe bathroom:toilet")
        self.assertFalse(needs.urgent(s))
        s.planned_path = []
        s.act_description = needs.TOILET_ACTION
        s.relief_hold = ("bladder", s.curr_time + 5 * MIN, s.act_description, s.act_address)
        self.assertFalse(needs.urgent(s))
        s.curr_time += 6 * MIN
        s.act_description = "masaya oturuyor"
        self.assertTrue(needs.urgent(s))


class Line:
    """1x30 open strip: library (x <= 4), dorm with its east bathroom toilet at
    (7, 0), Hobbs Cafe (x >= 13) with its bathroom toilet at (28, 0)."""

    def __init__(self):
        self.collision_maze = [["0"] * 30]
        self.doorways = set()
        self.address_tiles = {
            "w:library:reading room:desk": {(1, 0)},
            "w:dorm:east bathroom:toilet": {(7, 0)},
            "w:Hobbs Cafe:cafe bathroom:toilet": {(28, 0)},
        }

    def access_tile(self, tile):
        x = tile[0]
        if x <= 4:
            return {"world": "w", "sector": "library", "arena": "reading room"}
        if x <= 12:
            return {"world": "w", "sector": "dorm",
                    "arena": "east bathroom" if 6 <= x <= 8 else "hall"}
        return {"world": "w", "sector": "Hobbs Cafe",
                "arena": "cafe bathroom" if x >= 26 else "cafe"}

    def has_line_of_sight(self, a, b):
        return True


TREE = {"w": {"library": {"reading room": ["desk"]},
              "dorm": {"east bathroom": ["toilet"], "Klaus Mueller's room": ["bed"]},
              "Hobbs Cafe": {"cafe": ["counter"], "cafe bathroom": ["toilet"]},
              "Lin family's house": {"bathroom": ["toilet"]}}}


class NearestToiletByPathTest(MoneyState):
    """#6: from the library the dorm toilet on the way beats the cafe's (18 min)."""

    def klaus(self, schedule=None):
        p = make_persona(KLAUS, (2, 0))
        p.s_mem = N(tree=TREE)
        p.scratch.curr_time = at(16, 54)
        p.scratch.living_area = "w:dorm:Klaus Mueller's room"
        p.scratch.f_daily_schedule = schedule or [["kütüphanede çalışıyor", 17 * 60 + 30],
                                                  ["kütüphanede okuyor", 60]]
        return p

    def test_dorm_toilet_beats_the_chosen_cafe_one(self):
        got = self.klaus()._nearest_toilet("w:Hobbs Cafe:cafe bathroom:toilet", Line())
        self.assertEqual(got, "w:dorm:east bathroom:toilet")

    def test_cafe_kept_when_the_next_slot_is_there(self):
        p = self.klaus([["kütüphanede çalışıyor", 17 * 60], ["Hobbs Cafe'de akşam yemeği", 60]])
        got = p._nearest_toilet("w:Hobbs Cafe:cafe bathroom:toilet", Line())
        self.assertEqual(got, "w:Hobbs Cafe:cafe bathroom:toilet")


if __name__ == "__main__":
    import unittest
    unittest.main()
