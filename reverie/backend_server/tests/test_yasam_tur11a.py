"""Regression tests for the run-11 aliveness review (hakem-kosu11), part a: phantom
meals from need stems, the 05:00 wake-up and exhaustion, a guest who came for a
meal and got only coffee, serving words sentence by sentence, the stream that
was a walk, and arrival / dropped-line feedback. No real Claude calls."""

import asyncio
from types import SimpleNamespace as N
from unittest import mock

from persona import money, needs
from persona.prompt_template import claude_structure as cs
from persona.prompt_template.claude_structure import DayPlanResponse, StepResponse
from tests.test_emotions_money_needs import FreshMinds
from tests.test_persona import T0, make_persona
from tests.test_yasam_davranis import quiet_body
from tests.test_yasam_tur2 import server_with, talking
from tests.test_yasam_tur7 import sync
from tests.test_yasam_tur9a import (
    CAFE,
    COUNTER,
    ISA,
    KLAUS,
    MARIA,
    MIN,
    OWNERS,
    MoneyState,
    Ville,
    owner,
    wallet,
)

DORM_BED = "the Ville:Dorm for Oak Hill College:Klaus Mueller's room:bed"


def body(act, hunger=50.0, fatigue=10.0, at=T0, **kw):
    s = N(curr_time=at, needs_time=at, act_description=act, act_address=CAFE,
          needs={"hunger": hunger, "fatigue": fatigue, "bladder": 10.0},
          needs_alerted=set(), planned_path=[], on_site=True, last_meal=None)
    for key, value in kw.items():
        setattr(s, key, value)
    return s


def after(s, minutes, act=None):
    if act is not None:
        s.act_description = act
    s.curr_time += minutes * MIN
    needs.update(s)
    return s.needs["hunger"]


# --------------------------------------------------------------------------- 1. phantom meals

class PhantomMealTest(FreshMinds):
    """#1: a meal word alone does not feed; a drink or a snack only takes the edge off."""

    def test_the_reviewers_phantom_meals_do_not_feed(self):
        for act, level in (("kahvaltı saatini bekliyor", 41.0),
                           ("yemeğinden sonra dinleniyor", 62.0),
                           ("akşam yemeğini sipariş ediyor", 90.0),
                           ("öğle yemeği için ne yiyeceğini düşünüyor", 60.0),
                           ("Maria için tost hazırlıyor", 60.0)):
            s = body(act, hunger=level)
            self.assertGreaterEqual(after(s, 15), level, act)

    def test_a_meal_being_eaten_feeds(self):
        for act in ("tost ve kahve ile öğle yemeği yiyor", "Isabella'nın getirdiği tostu yiyor",
                    "kahvaltı yapıyor", "eating lunch"):
            self.assertEqual(after(body(act, hunger=60.0), 30), 0.0, act)

    def test_a_drink_alone_takes_at_most_ten_points(self):
        for act in ("kahvesini yudumluyor", "sıcak süt içiyor", "masada çayını içiyor"):
            hunger = after(body(act, hunger=60.0), 30)
            self.assertGreaterEqual(hunger, 50.0, act)
            self.assertLess(hunger, 60.0, act)

    def test_a_snack_takes_at_most_twenty_five_points(self):
        hunger = after(body("kurabiyesini atıştırıyor", hunger=60.0), 30)
        self.assertGreaterEqual(hunger, 35.0)
        self.assertLess(hunger, 50.0)

    def test_the_cap_holds_across_steps_of_one_drink(self):
        s = body("kahvesini içiyor", hunger=60.0)
        for _ in range(10):
            after(s, 3)
        self.assertGreaterEqual(s.needs["hunger"], 50.0)


# --------------------------------------------------------------------------- 2. 05:00 and fatigue

def sleeper(name=KLAUS, act=None, **needs_kw):
    p = make_persona(name, (15, 1))
    s = p.scratch
    s.curr_time = T0.replace(hour=5, minute=0)
    s.living_area = "the Ville:Dorm for Oak Hill College:Klaus Mueller's room"
    s.act_description = act
    s.needs = {"hunger": 20.0, "fatigue": 10.0, "bladder": 10.0, **needs_kw}
    p.perceive = lambda maze: []
    p._build_perception_strings = lambda maze, nodes: []
    p._get_nearby_personas = lambda maze, personas, tiles: []
    p._build_accessible_locations = lambda maze: ({}, [], {}, {})
    p.a_mem = mock.Mock()
    step = mock.AsyncMock(return_value=StepResponse())
    p.unified_client = N(plan_day=mock.AsyncMock(return_value=DayPlanResponse(
        wake_up_hour=7, daily_goals=["tez yazmak"], schedule=[("uyku", 420)])),
        step=step, compact_for_sleep=mock.AsyncMock())
    return p, step


def first_move(p):
    s = p.scratch
    now, s.curr_time = s.curr_time, None  # "First day"
    with mock.patch("persona.persona.emotions.feel"), mock.patch("persona.persona.cli"), \
            mock.patch.object(p, "_resolve_location_to_tile", return_value=(15, 1)):
        return asyncio.run(p.move(Ville(), {p.name: p}, {}, (15, 1), now))


class WakeUpTest(FreshMinds):
    """#3: at 05:00 a sleeper sleeps on until the wake-up hour without being asked."""

    def test_first_step_before_wake_up_sleeps_without_a_step_call(self):
        p, step = sleeper()
        _, _, description, _ = first_move(p)
        step.assert_not_awaited()
        s = p.scratch
        self.assertEqual(s.act_description, "yatakta uyuyor")
        self.assertTrue(needs.is_asleep(s))
        self.assertEqual(s.act_duration, 120)  # until 07:00
        self.assertTrue(description.startswith("yatakta uyuyor @ "), description)
        self.assertTrue(s.act_address.endswith(":bed"), s.act_address)

    def test_a_critical_need_still_asks(self):
        p, step = sleeper(hunger=95.0)  # tur12b: a full bladder alone sleeps on
        first_move(p)
        step.assert_awaited()

    def test_after_wake_up_hour_it_asks(self):
        p, step = sleeper()
        p.scratch.curr_time = T0.replace(hour=8)
        first_move(p)
        step.assert_awaited()


class ExhaustionTest(FreshMinds):
    """#3: at fatigue >= 90 the body asks again every two sim-hours, naming the bed."""

    def scratch(self, at):
        return body("kütüphanede makale okuyor", fatigue=95.0, at=at,
                    living_area="the Ville:Dorm for Oak Hill College:Klaus Mueller's room")

    def test_exhaustion_urges_every_two_hours(self):
        s = self.scratch(T0)
        # Below EXHAUSTED_DEEP: from 95 it is every 30 min (hakem-kosu24 #1)
        s.needs["fatigue"] = 92.0
        s.needs_alerted.add("fatigue")  # the 85 crossing already fired
        self.assertTrue(needs.urgent(s))
        s.curr_time = T0 + 60 * MIN
        self.assertFalse(needs.urgent(s))
        s.curr_time = T0 + 121 * MIN
        self.assertTrue(needs.urgent(s))

    def test_the_urge_names_the_bed(self):
        p = make_persona(KLAUS, (5, 1))
        s = p.scratch
        s.act_description, s.act_address = "kütüphanede makale okuyor", CAFE
        s.living_area = "the Ville:Dorm for Oak Hill College:Klaus Mueller's room"
        s.needs = {"hunger": 20.0, "fatigue": 95.0, "bladder": 10.0}
        s.needs_time = T0
        with mock.patch("persona.persona.money.update"), \
                mock.patch("persona.persona.emotions.new_urges", return_value=False):
            self.assertIsNone(p._should_skip_llm_call(False, [], [], Ville(), {KLAUS: p}))
        notes = " ".join(getattr(p, "_notes", None) or [])
        self.assertIn("Çok yorgunsun", notes)
        self.assertIn("Klaus Mueller's room", notes)

    def test_asleep_is_no_urge(self):
        s = self.scratch(T0)
        s.act_description = "yatakta uyuyor"
        s.needs_alerted.add("fatigue")
        self.assertFalse(needs.urgent(s))


# --------------------------------------------------------------------------- 3. dinner = coffee

def guest_line(p_scratch, text, to=ISA):
    money.ordered(p_scratch, text, to, OWNERS)


class CameForDinnerTest(MoneyState):
    """#3/#7: a guest who came for dinner and got coffee is no served dinner."""

    def owner_prompt(self, after=0):
        isa = owner()
        isa.scratch.curr_time += after * MIN  # tur12b: no offer lines 20 min after a serving
        isa._in_room = [KLAUS]
        with mock.patch.object(money, "OWNERS", OWNERS), \
                mock.patch.object(cs, "_get_recent_memories", return_value=""):
            return cs.build_step_prompt(isa, [], [(KLAUS, ("is", "sitting"), 6)], {})

    def test_coffee_for_a_dinner_guest_is_coffee_and_the_owner_is_told(self):
        klaus = wallet(KLAUS, "Hobbs Cafe'de akşam yemeği için masaya oturuyor")
        money.update(klaus, OWNERS)
        guest_line(klaus, "Bir americano alabilir miyim?")
        money.served(wallet(ISA, "", COUNTER), "Buyur Klaus, americano'n hazır.", KLAUS, OWNERS)
        klaus.curr_time += MIN
        money.update(klaus, OWNERS)
        self.assertEqual(klaus.money, 500 - money.DRINK_PRICE)
        self.assertLess(money.DRINK_PRICE, money.MEAL_PRICE)
        self.assertIn("coffee", klaus.money_spent or money.describe(klaus))
        self.assertNotIn("meal", "; ".join(t for _, t in klaus.money_ledger))
        text = self.owner_prompt(after=21)
        self.assertIn(f"{KLAUS} akşam yemeği için geldi, şimdiye kadar yalnız kahve aldı.", text)

    def test_dinner_after_the_coffee_is_billed_and_ends_the_note(self):
        klaus = wallet(KLAUS, "akşam yemeği için masaya oturuyor")
        money.update(klaus, OWNERS)
        money.served(wallet(ISA, "", COUNTER), "Buyur Klaus, kahven hazır.", KLAUS, OWNERS)
        klaus.curr_time += MIN
        money.update(klaus, OWNERS)
        money.served(wallet(ISA, "", COUNTER), "Klaus, tostun geldi, afiyet olsun!", KLAUS,
                     OWNERS)
        klaus.curr_time += MIN
        money.update(klaus, OWNERS)
        self.assertEqual(klaus.money, 500 - money.DRINK_PRICE - money.MEAL_PRICE)
        self.assertNotIn("yalnız kahve", self.owner_prompt())

    def test_price_comes_from_the_order_line(self):
        maria = wallet(MARIA, "masada oturuyor")
        money.update(maria, OWNERS)
        guest_line(maria, "Tost ve sıcak süt alabilir miyim?")
        money.served(wallet(ISA, "", COUNTER), "Afiyet olsun Maria!", MARIA, OWNERS)
        maria.curr_time += MIN
        money.update(maria, OWNERS)
        self.assertEqual(maria.money, 500 - money.MEAL_PRICE)


# --------------------------------------------------------------------------- 4. service words

class ServiceWordsTest(MoneyState):
    """#7: serving is read sentence by sentence; "geldi" and "hazır" serve."""

    def serve(self, line, guest=MARIA):
        g = wallet(guest, "masada oturuyor")
        money.update(g, OWNERS)
        money.served(wallet(ISA, "", COUNTER), line, guest, OWNERS)
        return money._guests["Hobbs Cafe"][guest]["served"]

    def test_a_question_after_the_serving_does_not_cancel_it(self):
        # "Buyur": a bare "hazır" is ready at the counter, not served (tur16a, run 15 #6)
        served = self.serve("Buyur, az sütlü kahven hazır. Sırtına bir yastık da getireyim mi?")
        self.assertIsNotNone(served)
        self.assertEqual(served["what"], "coffee")
        self.assertIsNotNone(self.serve("Buyur Klaus, kahven hazır, başka bir şey ister misin?",
                                        KLAUS))

    def test_geldi_serves(self):
        served = self.serve("Tost ve sıcak sütün geldi Maria.")
        self.assertIsNotNone(served)
        self.assertEqual(served["what"], "a meal")

    def test_an_offer_alone_still_does_not_serve(self):
        self.assertIsNone(self.serve("Maria, sana bir tost getireyim mi?"))
        self.assertIsNone(self.serve("Kahven hazır mı diye bakayım mı?"))

    def test_a_served_meal_does_not_feed_until_eaten(self):
        self.serve("Tost ve sıcak sütün geldi Maria.")
        s = body("masada oturuyor", hunger=70.0)
        self.assertGreater(after(s, 10), 70.0)
        self.assertLess(after(s, 10, "tostunu yiyor"), 70.0)


# --------------------------------------------------------------------------- 5. stream

class StreamTest(FreshMinds):
    """#5: "bilgisayarının başına geçip yayını açıyor" is the stream, not a walk."""

    def maria(self):
        return wallet(MARIA, "bilgisayarının başına geçip yayını açıyor",
                      "the Ville:Dorm for Oak Hill College:Maria Lopez's room:desk",
                      living_area="", stream_since=None, stream_told=0,
                      job={"words": ["yayın", "stream"], "wage_per_hour": 40,
                           "daily_income": 0, "rent_per_day": 0})

    def test_sitting_down_to_stream_is_not_a_walk(self):
        self.assertFalse(needs.is_travel("bilgisayarının başına geçip yayını açıyor"))
        self.assertTrue(needs.is_travel("Hobbs Cafe'ye gidip öğle yemeği yiyor"))
        self.assertTrue(needs.is_travel("odasına geçiyor"))

    def test_the_stream_pays_and_has_an_event_after_thirty_minutes(self):
        m = self.maria()
        money.update(m, {})
        m.curr_time += 31 * MIN
        money.update(m, {})
        self.assertGreater(m.money, 500)
        self.assertTrue(money.stream_event_due(m))
        self.assertTrue(money.stream_event(m))
        m.curr_time += 60 * MIN
        money.update(m, {})
        self.assertFalse(money.stream_event_due(m), "the second event comes 90 min later")
        m.curr_time += 31 * MIN
        money.update(m, {})
        self.assertTrue(money.stream_event_due(m))


# --------------------------------------------------------------------------- 6. arrival

class ArrivalTest(FreshMinds):
    """#8: on arrival a "(no action)" turns the walk into what it was for."""

    def test_relief_reads_past_a_second_walk_verb(self):
        found = needs.relief_after_walk(
            "Hobbs Cafe'ye gidip oturma yerine geçip tost ve kahve ile öğle yemeği yiyor")
        self.assertEqual(found, ("hunger", "tost ve kahve ile öğle yemeği yiyor"))

    def arrive(self, response):
        p = make_persona(KLAUS, (5, 1))
        s = p.scratch
        s.act_description = "Hobbs Cafe'ye gidip masada makale okuyor"
        s.act_address, s.act_pronunciatio = CAFE, "📖"
        s.act_start_time, s.act_duration = T0 - 5 * MIN, 60
        s.act_path_set, s.planned_path = True, []
        p.perceive = lambda maze: []
        p._build_perception_strings = lambda maze, nodes: []
        p._get_nearby_personas = lambda maze, personas, tiles: []
        p._build_accessible_locations = lambda maze: ({}, [], {}, {})
        p.a_mem = mock.Mock()
        p.unified_client = N(step=mock.AsyncMock(return_value=response),
                             compact_for_sleep=mock.AsyncMock())
        with quiet_body(), mock.patch("persona.persona.emotions.feel"), \
                mock.patch("persona.persona.cli"):
            result = asyncio.run(p.move(Ville(), {KLAUS: p}, {}, (5, 1), T0))
        return p, result

    def test_no_action_on_arrival_takes_the_later_clause(self):
        p, (_, _, description, called) = self.arrive(StepResponse())
        self.assertTrue(called)
        self.assertEqual(p.scratch.act_description, "masada makale okuyor")
        self.assertTrue(p.scratch.on_site)
        self.assertTrue(description.startswith("masada makale okuyor @ "), description)

    def test_continuing_on_arrival_takes_the_later_clause(self):
        p, _ = self.arrive(StepResponse(continuing=True))
        self.assertEqual(p.scratch.act_description, "masada makale okuyor")

    def test_leaving_a_talk_is_labelled_by_the_real_destination(self):
        maze = Ville()
        klaus, maria = make_persona(KLAUS, (5, 1)), make_persona(MARIA, (2, 1))
        talking(klaus, MARIA, [[MARIA, "Selam!", KLAUS]])
        klaus._walk_up(MARIA, maze, {KLAUS: klaus, MARIA: maria})
        s = klaus.scratch
        s.act_description = "odasında ders çalışıyor"
        s.act_address = "the Ville:Dorm:common room"
        s.planned_path = [(x, 1) for x in range(6, 16)]
        _, _, label = klaus._walking_label(
            ((6, 1), "📖", f"{s.act_description} @ {s.act_address}"), (5, 1), maze)
        self.assertNotIn("Maria", label)
        self.assertTrue(label.startswith("Dorm'a yürüyor @ "), label)


class DroppedLineTest(FreshMinds):
    """#8: a line nobody heard is told to the speaker next time."""

    def test_speaker_is_told_the_walker_did_not_hear(self):
        maria, klaus = make_persona(MARIA, (5, 1)), make_persona(KLAUS, (15, 1))
        talking(maria, KLAUS, [[MARIA, "Klaus, bir saniye bekler misin?", KLAUS]])
        klaus.scratch.act_description = "kafeden çıkıp yurda dönüyor"
        klaus.scratch.planned_path = [(16, 1), (17, 1)]
        server = server_with(maria, klaus)
        server.maze = Ville()
        sync(server, T0)
        self.assertIsNone(maria.scratch.chatting_with)
        notes = " ".join(getattr(maria, "_notes", None) or [])
        self.assertIn("Klaus seni duymadı, dışarı çıkıyordu.", notes)
