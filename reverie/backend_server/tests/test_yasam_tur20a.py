"""Regression tests for the run-17 aliveness review (hakem-kosu17, new top 8 #1-#4 and the
cafe part of "Daily rhythm"/"Conversation"): watching someone eat fed the owner, a guest's
caption ate a sandwich nobody served, "sandviçin geldi ya" from behind the counter billed
60 TL, the till ignored the spoken "Sandviç 25 lira", and a 28-minute wait for an order
was never named. No real Claude calls."""

from unittest import mock

from persona import money, needs
from persona.prompt_template import claude_structure as cs
from tests.test_persona import make_persona
from tests.test_yasam_tur9a import COUNTER, ISA, KLAUS, MIN, OWNERS, wallet
from tests.test_yasam_tur14a import CAFE, at, body, step
from tests.test_yasam_tur16a import OwnerRegistry

# Run 17, 12:05-12:16 (Klaus's caption, nothing served)
UNSERVED_SANDWICH = ("Isabella'nın hazırladığı sandviçi alıp masasına oturuyor ve yavaş "
                     "yavaş yiyor")


def isabella(act, when):
    return wallet(ISA, act, COUNTER, at=when, job={"owns": ["Hobbs Cafe"]})


def seated_klaus(when, hunger=63.0):
    klaus = body(wallet(KLAUS, "masaya oturuyor", CAFE, at=when), hunger=hunger)
    money.update(klaus, OWNERS)
    return klaus


def owner_persona(when, guest=KLAUS):
    isa = make_persona(ISA, (0, 0))
    s = isa.scratch
    s.curr_time = when
    s.act_description, s.act_address = "tezgahın arkasında bardak siliyor", COUNTER
    s.act_start_time, s.act_duration = when - 30 * MIN, 120
    s.job, s.planned_path = {"owns": ["Hobbs Cafe"]}, []
    isa._in_room = [guest]
    return isa


def owner_prompt(isa, activity="masada oturuyor"):
    with mock.patch.object(cs, "_get_recent_memories", return_value=""):
        return cs.build_step_prompt(isa, [], [(KLAUS, activity, 3)], {})


# --------------------------------------------------------------------------- 1. watching

class WatchingSomeoneEatTest(OwnerRegistry):
    """#1: 17:35 Isabella 49 -> 0 while "Klaus yemeğini yerken ... kafeyi izliyor"."""

    def test_someone_elses_meal_is_not_eating(self):
        for act in ("Klaus yemeğini yerken tezgahın arkasından kafeyi izliyor",
                    "Klaus sandviçini yerken tezgahı siliyor"):
            self.assertIsNone(needs.hunger_kind(act), act)

    def test_own_meal_while_watching_still_eats(self):
        # Only a name before "yerken" makes it someone else's meal, not the main verb
        for act in ("tostunu yerken telefonuna bakıyor",
                    "yemeğini yerken pencereden dışarıyı izliyor"):
            self.assertEqual(needs.hunger_kind(act), "meal", act)

    def test_owner_watching_is_not_fed(self):
        isa = body(isabella("tezgahın arkasında bardak siliyor", at(17, 34)), hunger=49.0)
        step(isa, "Klaus yemeğini yerken tezgahın arkasından kafeyi izliyor")
        step(isa, "Klaus yemeğini yerken tezgahın arkasından kafeyi izliyor")
        self.assertGreater(isa.needs["hunger"], 49.0)

    def test_own_meal_while_thinking_still_eats(self):
        for act in ("yemeğini yerken düşünüyor", "Akşam yemeğini yerken makalesini düşünüyor",
                    "yemeğini yerken makalesini düşünüyor"):
            self.assertEqual(needs.hunger_kind(act), "meal", act)


# --------------------------------------------------------------------------- 2. unserved caption

class UnservedCaptionTest(OwnerRegistry):
    """#2: 12:05-12:16 Klaus "sandviçi alıp ... yavaş yavaş yiyor", nothing served; the
    owner read it off the NEARBY list ("Sandviçi sen aldın ya")."""

    def test_caption_becomes_waiting(self):
        klaus = seated_klaus(at(12, 4))
        step(klaus, UNSERVED_SANDWICH)
        self.assertEqual(klaus.act_description, "sandviçini bekliyor")
        self.assertEqual(klaus.money, 500)
        self.assertGreater(klaus.needs["hunger"], 63.0)

    def test_owner_nearby_does_not_say_he_eats(self):
        klaus = seated_klaus(at(12, 4))
        klaus.curr_time += MIN
        klaus.act_description = UNSERVED_SANDWICH  # decided this step, not updated yet
        text = owner_prompt(owner_persona(at(12, 5)), UNSERVED_SANDWICH)
        nearby = text.split("=== NEARBY PEOPLE (can talk) ===")[1].split("===")[0]
        self.assertNotIn("yiyor", nearby)
        self.assertIn("sandviçini bekliyor", nearby)

    def test_served_after_the_caption_eats(self):
        klaus = seated_klaus(at(12, 4))
        step(klaus, UNSERVED_SANDWICH)
        money.served(isabella("Klaus'un masasına sandviç götürüyor", at(12, 6)),
                     "Buyur Klaus, sandviçin.", KLAUS, OWNERS)
        klaus.curr_time += MIN
        money.update(klaus, OWNERS)
        self.assertEqual(klaus.act_description, UNSERVED_SANDWICH)
        klaus.curr_time += MIN
        needs.update(klaus)
        self.assertLess(klaus.needs["hunger"], 63.0)
        self.assertEqual(klaus.money, 500 - money.MEAL_PRICE)

    def test_watching_another_guest_eat_is_no_waiting(self):
        maria = body(wallet("Maria Lopez", "masada oturuyor", CAFE, at=at(17, 34)))
        money.update(maria, OWNERS)
        act = "Klaus yemeğini yerken masasında ders çalışıyor"
        step(maria, act)
        self.assertEqual(maria.act_description, act)
        self.assertIsNone(money._guests["Hobbs Cafe"]["Maria Lopez"].get("blocked"))

    def test_served_guest_caption_is_kept(self):
        klaus = seated_klaus(at(12, 4))
        money.served(isabella("tezgahta", at(12, 5)), "Buyur Klaus, sandviçin.", KLAUS, OWNERS)
        step(klaus, UNSERVED_SANDWICH)
        self.assertEqual(klaus.act_description, UNSERVED_SANDWICH)


# --------------------------------------------------------------------------- 3. geldi

class AssertionDoesNotServeTest(OwnerRegistry):
    """#3: 12:21 "Tamam, sandviçin geldi ya" from behind the counter billed 60 TL."""

    def test_geldi_from_behind_the_counter(self):
        klaus = seated_klaus(at(12, 20))
        money.served(isabella("tezgahın arkasında bardak siliyor", at(12, 21)),
                     "Tamam, sandviçin geldi ya", KLAUS, OWNERS)
        self.assertIsNone(money._guests["Hobbs Cafe"][KLAUS]["served"])
        self.assertEqual(klaus.money, 500)

    def test_geldi_while_carrying_it_over(self):
        klaus = seated_klaus(at(12, 20))
        money.served(isabella("Klaus'un masasına tost ve sıcak süt götürüyor", at(12, 21)),
                     "Tost ve sıcak sütün geldi Klaus.", KLAUS, OWNERS)
        self.assertIsNotNone(money._guests["Hobbs Cafe"][KLAUS]["served"])
        self.assertEqual(klaus.money, 500 - money.MEAL_PRICE)


# --------------------------------------------------------------------------- 4. spoken price

class SpokenPriceTest(OwnerRegistry):
    """#4: "Sandviç 25 lira" (12:02, 17:15) and the till took 60 twice."""

    def serve(self, *lines):
        klaus = seated_klaus(at(12, 1))
        money.ordered(klaus, "Isabella, bir sandviç alabilir miyim?", ISA, OWNERS)
        isa = isabella("tezgahta sandviç hazırlıyor", at(12, 2))
        for line in lines:
            money.served(isa, line, KLAUS, OWNERS)
        money.served(isabella("Klaus'un masasına sandviç götürüyor", at(12, 5)),
                     "Buyur Klaus, sandviçin.", KLAUS, OWNERS)
        return klaus

    def test_the_spoken_price_is_billed(self):
        klaus = self.serve("Sandviç 25 lira, kuruş yok.")
        self.assertEqual(klaus.money, 475)
        self.assertEqual(money._pending_income[ISA], [(KLAUS, 25, "Hobbs Cafe")])

    def test_price_without_the_thing_is_for_the_order(self):
        klaus = self.serve("Hemen hazırlıyorum, fiyatı da 25 lira, kasada fazla bırakma.")
        self.assertEqual(klaus.money, 475)

    def test_no_price_is_the_default(self):
        self.assertEqual(self.serve("Hemen hazırlıyorum.").money, 500 - money.MEAL_PRICE)

    def test_a_question_or_an_odd_price_is_no_price(self):
        self.assertEqual(self.serve("60 lira mı verdin?").money, 500 - money.MEAL_PRICE)
        money._guests.clear()
        money._pending_income.clear()
        self.assertEqual(self.serve("Sandviç 500 lira!").money, 500 - money.MEAL_PRICE)


# --------------------------------------------------------------------------- 5. long wait

class LongWaitTest(OwnerRegistry):
    """17:14 order -> 17:42 serve: 28 minutes of "servis hazırlıyor", never named."""

    def waiting_line(self, now):
        klaus = seated_klaus(at(17, 10))
        klaus.curr_time = at(17, 14)
        money.ordered(klaus, "Isabella, bir sandviç alabilir miyim?", ISA, OWNERS)
        text = owner_prompt(owner_persona(now))
        return next(x for x in text.splitlines() if "henüz servis etmedin" in x)

    def test_a_long_wait_is_named(self):
        line = self.waiting_line(at(17, 26))
        self.assertIn("Klaus 17:14'te sandviç istedi, hâlâ bekliyor", line)

    def test_a_short_wait_is_the_usual_line(self):
        line = self.waiting_line(at(17, 20))
        self.assertIn("bir süredir masada oturuyor", line)
        self.assertNotIn("istedi", line)
