"""Regression tests for run 27 (hakem-kosu27 new top 8 #1, #3, #5) and the owner next to an
unserved guest (B33a report), round B34a. Tiles and sentences are the run's own (kosu27.log,
movement/3121, 3187, 2929, 4739; feelings.log 28). No real Claude calls.

#1: Maria's walks out of the cafe "yurda" carried the cafe's own address (the model's sector);
the walk "arrived" where she stood and she was re-asked within a minute, 4 exits in 69 min.
#3: Klaus decided at 13:08:10 in the library with the cafe talk he had left at 12:56 in his
prompt ("NEARBY CONVERSATION ... You can hear this conversation"): _acknowledged_nearby is only
renewed after an LLM call, and _get_nearby_conversations read that stale set.
#5: "odasına girip akşam yemeğine oturuyor" at her desk fed nothing for 25 min (82 -> 88)."""

import asyncio
import datetime
from unittest import mock

from persona import money, needs
from persona.prompt_template.claude_structure import StepResponse
from tests.test_persona import T0, make_persona
from tests.test_yasam_davranis import quiet_body
from tests.test_yasam_tur2 import talking
from tests.test_yasam_tur9a import (COUNTER, ISA, KLAUS, MARIA, MIN, OWNERS, MoneyState, Ville,
                                    owner, seated_guest, wallet)
from tests.test_yasam_tur9b import at
from tests.test_yasam_tur14a import body, step
from tests.test_yasam_tur14b import Town, resident
from tests.test_yasam_tur30b import MAZE, client, decision, stub_world

SEC = datetime.timedelta(seconds=10)
CAFE_SEAT = "the Ville:Hobbs Cafe:cafe:cafe customer seating"
PIANO = "the Ville:Hobbs Cafe:cafe:piano"
MARIA_HOME = "the Ville:Dorm for Oak Hill College:Maria Lopez's room"
LIBRARY_TABLE = "the Ville:Oak Hill College:library:library table"


def decide(p, response, people, nearby=()):
    with mock.patch("persona.persona.cli"):
        return p._process_step_response(response, MAZE, people, list(nearby))


def sector(tile):
    return MAZE.access_tile(tile)["sector"]


# --------------------------------------------------------------------------- hakem #1

class WalkOutGoesWhereItSaysTest(Town):
    """#1: 13:40:10 at the piano (81,26) "kafeden çıkıp yurda doğru yürümeye başlıyor @
    ...Hobbs Cafe:cafe:cafe customer seating"; 13:51:10 at (78,25) "kafeden çıkıp yurda,
    odasına doğru yürüyor" with the same address."""

    def scene(self, tile, doing, address):
        now = at(13, 40) + SEC
        maria = resident(MARIA, address, now, tile=tile)
        s = maria.scratch
        s.act_description, s.act_start_time, s.act_duration = doing, now - 13 * MIN, 15
        s.living_area = MARIA_HOME
        s.planned_path, s.act_path_set = [], False
        self.assertEqual(sector(tile), "Hobbs Cafe", "precondition: in the cafe")
        return maria, {MARIA: maria}

    def test_the_walk_to_the_dorm_goes_to_the_dorm(self):
        for tile, walk in (((81, 26), "kafeden çıkıp yurda doğru yürümeye başlıyor"),
                           ((78, 25), "kafeden çıkıp yurda, odasına doğru yürüyor")):
            maria, people = self.scene(tile, "kafenin piyanosuna oturup birkaç tuşa basıyor",
                                       PIANO)
            result = decide(maria, decision(walk, "Hobbs Cafe", "cafe", "cafe customer seating"),
                            people)
            s = maria.scratch
            self.assertEqual(s.act_description, walk)
            self.assertEqual(s.act_address, MARIA_HOME, walk)
            self.assertNotEqual(tuple(result[0]), tile, "she walks")
            self.assertTrue(s.planned_path)
            self.assertEqual(sector(s.planned_path[-1]), "Dorm for Oak Hill College")

    def test_a_walk_to_the_library_goes_to_the_library(self):
        maria, people = self.scene((78, 25), "masada telefonuna bakıyor", CAFE_SEAT)
        decide(maria, decision("kafeden çıkıp kütüphaneye doğru yürüyor", "Hobbs Cafe", "cafe",
                               "cafe customer seating"), people)
        s = maria.scratch
        self.assertEqual(s.act_address, "the Ville:Oak Hill College:library")
        self.assertEqual(sector(s.planned_path[-1]), "Oak Hill College")

    def test_the_models_own_address_elsewhere_is_kept(self):
        maria, people = self.scene((72, 23), "kitaplarını topluyor", CAFE_SEAT)
        desk = MARIA_HOME + ":desk"
        decide(maria, decision("odasına dönüp akşamki yayın planını yapmak için masasına "
                               "oturuyor", "Dorm for Oak Hill College", "Maria Lopez's room",
                               "desk"), people)
        self.assertEqual(maria.scratch.act_address, desk)

    def test_what_stays_in_the_cafe_is_not_moved(self):
        for caption in ("kafede çantasını toparlıyor, yayın için yurda dönmeye hazırlanıyor",
                        "tezgâha doğru yürüyor, sonra eve gidecek",
                        "kafede oturup eve mesaj atıyor",
                        "Klaus'un odasına gidiyor",
                        "tuvalete gidiyor"):
            maria, people = self.scene((72, 23), "masada telefonuna bakıyor", CAFE_SEAT)
            decide(maria, decision(caption, "Hobbs Cafe", "cafe", "cafe customer seating"),
                   people)
            self.assertTrue(maria.scratch.act_address.startswith("the Ville:Hobbs Cafe"),
                            caption)


# --------------------------------------------------------------------------- hakem #3

CAFE_TALK = [
    [ISA, "Tamam, kızma Maria. Sadece kekin soğumasını istemiyorum, o kadar.", MARIA],
    [MARIA, "Kızmadım, sadece Klaus konusunu bir süre kapatalım, lütfen. Kek de bekleyebilir.",
     ISA],
]


class NoTalkHeardFromAnotherBuildingTest(Town):
    """#3: Klaus's last call was at 12:56 in the cafe, next to Maria; he walked to the library
    without one and at 13:08:10 (122,25) was offered Maria and Isabella's talk (72,23)."""

    def scene(self, klaus_tile):
        now = at(13, 8) + SEC
        klaus = resident(KLAUS, LIBRARY_TABLE, now, tile=klaus_tile)
        maria = resident(MARIA, CAFE_SEAT, now, tile=(72, 23))
        isa = resident(ISA, COUNTER, now, tile=(77, 19))
        talking(maria, ISA, CAFE_TALK)
        talking(isa, MARIA, CAFE_TALK)
        # what his 12:56 call saw (renewed only after a call)
        klaus._acknowledged_nearby = {(MARIA, ("is", "x")), (ISA, ("is", "y"))}
        return klaus, {KLAUS: klaus, MARIA: maria, ISA: isa}, now

    def ask(self, klaus, people, now, nearby):
        stub_world(klaus, nearby)
        calls = client(klaus, StepResponse(continuing=True))
        klaus._should_skip_llm_call = lambda *a: None
        klaus.scratch.curr_time = now
        tiles = {n: q.scratch.curr_tile for n, q in people.items()}
        with quiet_body(), mock.patch("persona.persona.emotions.feel"), \
                mock.patch("persona.persona.cli"):
            asyncio.run(klaus.move(MAZE, people, tiles, klaus.scratch.curr_tile, now))
        return calls[0]["nearby_conversations"]

    def test_the_library_does_not_hear_the_cafe(self):
        klaus, people, now = self.scene((122, 25))
        self.assertEqual(sector((122, 25)), "Oak Hill College", "precondition")
        self.assertEqual(self.ask(klaus, people, now, []), [])

    def test_the_same_room_still_hears_it(self):
        klaus, people, now = self.scene((74, 24))
        convos = self.ask(klaus, people, now, [(MARIA, ("is", "x"), 2), (ISA, ("is", "y"), 5)])
        self.assertEqual(len(convos), 1)
        self.assertIn(MARIA, convos[0]["participants"])
        self.assertIn("Klaus konusunu", convos[0]["chat"][-1][1])


# --------------------------------------------------------------------------- hakem #5

DINNER = "odasına girip akşam yemeğine oturuyor"
HOME_DESK = "the Ville:Dorm:room:desk"  # wallet()'s living_area is "the Ville:Dorm:room"


class SittingDownToDinnerAtHomeTest(MoneyState):
    """#5: 18:09:50 Maria at her desk, hunger 82 -> 88 till 18:35."""

    def maria(self, act=DINNER, address=HOME_DESK, hunger=82.0):
        return body(wallet(MARIA, act, address, at=at(18, 9)), hunger=hunger)

    def test_sitting_down_to_dinner_at_home_feeds(self):
        s = self.maria()
        step(s, DINNER, 1)
        self.assertLess(s.needs["hunger"], 82.0 - needs.MEAL_FIRST + 1)
        first = s.needs["hunger"]
        step(s, DINNER, 1)
        # one sitting: no second "first half" at once (no double feeding)
        self.assertGreater(s.needs["hunger"], first - needs.MEAL_FIRST / 2)
        self.assertEqual(s.money, 500.0, "nothing to pay at home")

    def test_other_words_for_it(self):
        for act in ("yemeğe oturuyor", "mutfakta kahvaltıya oturup telefonuna bakıyor",
                    "sofraya oturuyor"):
            s = self.maria(act)
            step(s, act, 1)
            self.assertLess(s.needs["hunger"], 82.0, act)

    def test_not_eating_yet(self):
        for act in ("akşam yemeğine oturmadan önce ellerini yıkıyor",
                    "akşam yemeğine oturup Klaus'u bekliyor",
                    "yemek masasına oturup ödev yapıyor",
                    "akşam yemeğine kadar masada oturuyor"):
            s = self.maria(act)
            step(s, act, 1)
            self.assertGreater(s.needs["hunger"], 82.0, act)

    def test_at_the_cafe_it_waits_for_the_owner(self):
        """Not served there: no feeding and no bill (money's own way, _hold_caption)."""
        s = self.maria(DINNER.replace("odasına girip", "kafede"), CAFE_SEAT)
        step(s, s.act_description, 1)
        self.assertGreaterEqual(s.needs["hunger"], 82.0)
        self.assertEqual(s.money, 500.0)


# --------------------------------------------------------------------------- B33a: owner near

class OwnerNextToAnUnservedGuestTest(MoneyState):
    """B33a: an owner within WALK_UP_RANGE of a guest unserved SERVE_WALK_UP minutes did
    nothing (_walk_to_unserved_guest: "not far" -> continue) and was never asked."""

    def skip(self, isa, maria):
        # nobody new and just asked (_guest_unattended waits OWNER_LOOKS_UP): only the wait asks
        isa._acknowledged_nearby = {(MARIA, ("is", "x"))}
        isa._last_prompt_at = isa.scratch.curr_time
        with quiet_body(), mock.patch.object(money, "OWNERS", OWNERS), \
                mock.patch("persona.persona.cli"):
            return isa._should_skip_llm_call(False, [], [(MARIA, ("is", "x"), 1)], Ville(),
                                             {ISA: isa, MARIA: maria})

    def test_the_owner_is_asked_where_she_stands(self):
        seated_guest(6)
        isa, maria = owner(), make_persona(MARIA, (1, 1))
        self.assertIsNone(self.skip(isa, maria), "the owner was not asked")
        self.assertFalse(isa.scratch.planned_path, "no walk: she is next to the guest")
        self.assertIsNone(getattr(isa, "_approaching", None))
        self.assertIn("Maria", isa._arrival_context or "")
        self.assertIn("servis etmedin", isa._arrival_context or "")

    def test_once_per_wait(self):
        seated_guest(6)
        isa, maria = owner(), make_persona(MARIA, (1, 1))
        self.skip(isa, maria)
        isa._arrival_context = None
        self.assertIsNotNone(self.skip(isa, maria), "asked again for the same wait")

    def test_with_the_order_taken_it_says_what(self):
        maria_s = seated_guest(6)
        maria_s.curr_time = T0 - 2 * MIN
        money.ordered(maria_s, "Bir sandviç alabilir miyim?", ISA, OWNERS)
        isa, maria = owner(), make_persona(MARIA, (1, 1))
        isa.scratch.curr_time = T0 + 4 * MIN
        self.assertIsNone(self.skip(isa, maria))
        self.assertIn("istedi", isa._arrival_context or "")

    def test_far_still_walks_up(self):
        seated_guest(6)
        isa, maria = owner(), make_persona(MARIA, (9, 3))
        self.assertIsNotNone(self.skip(isa, maria))
        self.assertEqual(getattr(isa, "_approaching", None), MARIA)


if __name__ == "__main__":
    import unittest
    unittest.main()
