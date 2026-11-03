"""Regression tests for the review of the merged B9 code (1a4285e): toilet and
next-day lines are no goodbye, "buyur" alone is no service, every open promise
can be kept, a guest can decline, a short errand leaves a talk only for a while,
the context count of a turn, and an owner's meal is not cut short by a guest.
No real Claude calls."""

import asyncio
from unittest import mock

from claude_agent_sdk.types import AssistantMessage, ResultMessage, TextBlock

from persona import money, needs
from persona.persona import HAND_OVER_RE
from persona.prompt_template import claude_structure as cs
from persona.prompt_template.claude_structure import (
    ActionDecision,
    SocialDecision,
    StepResponse,
)
from tests.test_claude_structure import NAME, SessionTestBase
from tests.test_emotions_money_needs import FreshMinds
from tests.test_persona import T0, make_persona
from tests.test_yasam_davranis import quiet_body
from tests.test_yasam_tur2 import talking
from tests.test_yasam_tur9a import (
    COUNTER,
    ISA,
    KLAUS,
    MARIA,
    MIN,
    OWNERS,
    MoneyState,
    Ville,
    owner,
    seated_guest,
    step,
    wallet,
)


def said(name, text, to=ISA, heard=None):
    """`name` says `text` to `to` in a talk where `to` has already spoken."""
    p = make_persona(name)
    talking(p, to, [[to, heard or "Nasılsın?", name]])
    p._line(text, [to])
    return p


# --------------------------------------------------------------------------- 1. goodbyes

class NotAGoodbyeTest(FreshMinds):
    """#1: a toilet line or a plan for later is no goodbye; leaving idioms still are."""

    def test_toilet_and_later_lines_are_no_goodbye(self):
        for line in ("Ölçüm için beni bekle, şimdi gerçekten tuvalet ölçümüne gidiyorum.",
                     "Yarın İstanbul'a gidiyorum", "Ben sabah 7'de kalkıyorum",
                     "Ben bu akşam yayına çıkıyorum"):
            self.assertFalse(getattr(said(KLAUS, line), "_leaving_talk", False), line)

    def test_leaving_lines_are_goodbyes(self):
        for line in ("Hadi ben gidiyorum, görüşürüz", "Ben kalkıyorum Isabella"):
            self.assertTrue(said(KLAUS, line)._leaving_talk, line)

    def test_toilet_line_with_a_toilet_walk_steps_away(self):
        maze = Ville()
        klaus, isa = make_persona(KLAUS, (8, 2)), make_persona(ISA, (0, 1))
        talking(klaus, ISA, [[ISA, "Ölçümü yapalım mı?", KLAUS]])
        act = ActionDecision("tuvalete gidiyor", 5, "Hobbs Cafe", "cafe bathroom", "",
                             "🚻", (KLAUS, "use", "toilet"))
        line = "Ölçüm için beni bekle, şimdi gerçekten tuvalet ölçümüne gidiyorum."
        response = StepResponse(action=act, social=SocialDecision(True, ISA, line))
        with mock.patch("persona.persona.cli"):
            klaus._process_step_response(response, maze, {KLAUS: klaus, ISA: isa},
                                         [(ISA, ("is", "x"), 8)])
        self.assertTrue(klaus._leaving_talk)
        self.assertTrue(klaus._stepping_away, "a toilet break became a goodbye")


# --------------------------------------------------------------------------- 2. buyur

class BuyurIsNoServiceTest(MoneyState):
    """#2: "buyur" with nothing to eat or drink (a seat, the toilet) charges nothing."""

    def test_buyur_without_food_is_no_service(self):
        for guest, line in ((KLAUS, "Klaus, tuvalet boş artık, buyur"),
                            (MARIA, "Hoş geldin, buyur otur")):
            g = wallet(guest, "masada oturuyor")
            money.update(g, OWNERS)
            money.served(wallet(ISA, "", COUNTER), line, guest, OWNERS)
            step(g, "masada oturuyor")
            self.assertEqual(g.money, 500, line)

    def test_buyur_with_a_drink_is_service(self):
        g = wallet(MARIA, "masada oturuyor")
        money.update(g, OWNERS)
        money.served(wallet(ISA, "", COUNTER), "Buyur Maria, çayın hazır", MARIA, OWNERS)
        step(g, "masada oturuyor")
        self.assertEqual(g.money, 500 - money.DRINK_PRICE)  # a drink alone (tur11a #3)


# --------------------------------------------------------------------------- 3. promises

class TwoPromisesTest(FreshMinds):
    """#3: with two open promises to Maria, handing over the second keeps the second."""

    def promised(self):
        p = make_persona(ISA)
        p.scratch.curr_time = T0 + 40 * MIN  # past PROMISE_KEPT_WITHIN: the thing must match
        p.scratch.promises = [
            {"what": "Sana kahve getireceğim", "to": MARIA, "at": T0, "done": False,
             "reminded": False},
            {"what": "Sana kurabiye getireceğim", "to": MARIA, "at": T0, "done": False,
             "reminded": False},
        ]
        return p

    def test_a_line_keeps_the_second_promise(self):
        p = self.promised()
        p._keep_promises("İşte kurabiyelerin Maria", [MARIA], HAND_OVER_RE)
        self.assertEqual([x["done"] for x in p.scratch.promises], [False, True])

    def test_an_action_keeps_the_second_promise(self):
        p = self.promised()
        p._keep_promises("Maria'ya kurabiyelerini getiriyor")
        self.assertEqual([x["done"] for x in p.scratch.promises], [False, True])


# --------------------------------------------------------------------------- 4. declining

class GuestDeclinesTest(MoneyState):
    """#4: "bir şey istemiyorum" to the owner ends the waiting; the guest's own
    activity stays in the owner's prompt next to the waiting line."""

    def prompt(self, isa):
        with mock.patch.object(money, "OWNERS", OWNERS), \
                mock.patch.object(cs, "_get_recent_memories", return_value=""):
            return cs.build_step_prompt(isa, [], [(MARIA, "kitap okuyor", 8)], {})

    def test_declining_guest_is_not_waiting(self):
        guest = seated_guest(8)
        with mock.patch.object(money, "OWNERS", OWNERS):
            said(MARIA, "Teşekkürler, bir şey istemiyorum, sadece uğradım.",
                 heard="Ne alırsın Maria?")
        self.assertNotIn("servis etmedin", self.prompt(owner()))
        step(guest, "masada kitap okuyor")
        self.assertEqual(guest.money, 500, "a guest who wanted nothing paid")

    def test_waiting_line_does_not_hide_the_activity(self):
        seated_guest(8)
        text = self.prompt(owner())
        self.assertIn(f"- {MARIA}: kitap okuyor", text)
        self.assertIn("ona henüz servis etmedin", text)


# --------------------------------------------------------------------------- 5. errands

class ErrandIsNoGoodbyeTest(FreshMinds):
    """#5: "hemen geliyorum" with a walk to another room steps away, not out."""

    def walk_off(self, line, description):
        maze = Ville()
        maria, isa = make_persona(MARIA, (8, 2)), make_persona(ISA, (0, 1))
        talking(maria, ISA, [[ISA, "Hangi kitaptan bahsediyorsun?", MARIA]])
        act = ActionDecision(description, 10, "Dorm", "common room", "", "🚶",
                             (MARIA, "walk", "dorm"))
        response = StepResponse(action=act, social=SocialDecision(True, ISA, line))
        with mock.patch("persona.persona.cli"):
            maria._process_step_response(response, maze, {MARIA: maria, ISA: isa},
                                         [(ISA, ("is", "x"), 8)])
        return maria

    def test_coming_back_steps_away(self):
        maria = self.walk_off("Odamdan kitabı alıp hemen geliyorum",
                              "kitabı almak için odasına gidiyor")
        self.assertTrue(maria._leaving_talk)
        self.assertTrue(maria._stepping_away, "a short errand ended the talk")

    def test_going_home_is_still_a_goodbye(self):
        maria = self.walk_off("Teşekkürler Isabella!", "kafeden çıkıp yurda dönüyor")
        self.assertTrue(maria._leaving_talk)
        self.assertFalse(maria._stepping_away)


# --------------------------------------------------------------------------- 6. context

class ContextTokensTest(FreshMinds):
    """#6: one call's input, cache read and cache write are disjoint parts of the
    prompt; a turn of several calls sums them, so its last call counts."""

    def test_one_call_counts_the_new_tail(self):
        usage = {"input_tokens": 5, "cache_read_input_tokens": 100_000,
                 "cache_creation_input_tokens": 900}
        self.assertEqual(cs._context_tokens(usage), 100_905)

    def test_several_calls_count_the_last_one(self):
        total = {"input_tokens": 15, "cache_read_input_tokens": 300_000,
                 "cache_creation_input_tokens": 2_000}
        last = {"input_tokens": 5, "cache_read_input_tokens": 101_000,
                "cache_creation_input_tokens": 400}
        self.assertEqual(cs._context_tokens(total, calls=3, last_call=last), 101_405)

    def test_a_sum_over_the_window_is_not_one_call(self):
        usage = {"input_tokens": 3, "cache_read_input_tokens": 118_000,
                 "cache_creation_input_tokens": 119_000}
        self.assertEqual(cs._context_tokens(usage), 119_003)


class TwoCallTurn:
    """An SDK client whose every turn is two API calls (usage summed in the result)."""

    async def connect(self):
        pass

    async def disconnect(self):
        pass

    async def query(self, prompt):
        pass

    async def receive_response(self):
        for read in (60_000, 61_000):
            yield AssistantMessage(content=[TextBlock(text="{}")], model="m",
                                   usage={"input_tokens": 2, "cache_read_input_tokens": read,
                                          "cache_creation_input_tokens": 500})
        yield ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1,
                            is_error=False, num_turns=2, session_id="s",
                            usage={"input_tokens": 4, "cache_read_input_tokens": 121_000,
                                   "cache_creation_input_tokens": 1_000},
                            result='{"continuing": true}')


class ContextTrackingTest(SessionTestBase):
    def test_a_two_call_turn_records_the_last_call(self):
        self.install(TwoCallTurn())
        asyncio.run(self.client._send_prompt("STEP"))
        self.assertEqual(cs._persona_usage[NAME]["context_tokens"], 61_502)


# --------------------------------------------------------------------------- 7. lunch

class OwnerLunchTest(MoneyState):
    """#7: an owner eating lunch (relief hold) does not get up for a waiting guest."""

    def test_no_walk_during_a_meal(self):
        seated_guest(6)
        isa = owner()
        s = isa.scratch
        s.act_description = "öğle yemeğini yiyor"
        s.relief_hold = ("hunger", T0 + 20 * MIN, s.act_description, COUNTER)
        self.assertEqual(needs._held(s), "hunger")
        maria = make_persona(MARIA, (9, 3))
        with quiet_body(), mock.patch.object(money, "OWNERS", OWNERS), \
                mock.patch("persona.persona.cli"):
            isa._should_skip_llm_call(False, [], [], Ville(), {ISA: isa, MARIA: maria})
        self.assertIsNone(getattr(isa, "_approaching", None), "left lunch for a guest")
        self.assertFalse(s.planned_path)
