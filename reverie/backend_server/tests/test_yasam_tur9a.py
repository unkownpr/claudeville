"""Regression tests for the run-9 aliveness review (hakem-kosu9), part a: the cafe's
service model (one charge per visit, paid when served or eaten, the owner told who
waits unserved), Turkish goodbyes and leaving a talk, the talk's clock, the
compaction count and walking labels. No real Claude calls."""

import datetime
from types import SimpleNamespace as N
from unittest import mock

import reverie
from persona import emotions, money, needs
from persona.prompt_template import claude_structure as cs
from persona.prompt_template.claude_structure import (
    ActionDecision,
    SocialDecision,
    StepResponse,
)
from tests.test_emotions_money_needs import FreshMinds
from tests.test_persona import T0, make_persona
from tests.test_yasam_davranis import quiet_body
from tests.test_yasam_tur2 import server_with, talking
from tests.test_yasam_tur7 import sync

ISA, MARIA, KLAUS = "Isabella Rodriguez", "Maria Lopez", "Klaus Mueller"
MIN = datetime.timedelta(minutes=1)
SEC = datetime.timedelta(seconds=1)
CAFE = "the Ville:Hobbs Cafe:cafe:cafe customer seating"
COUNTER = "the Ville:Hobbs Cafe:cafe:behind the cafe counter"
OWNERS = {"Hobbs Cafe": ISA}


class Ville:
    """20x4 open floor: Hobbs Cafe's cafe (x <= 11, the counter at (0, 0)), its
    bathroom (x 12-13) and the dorm's common room (x >= 14)."""

    def __init__(self):
        self.collision_maze = [["0"] * 20 for _ in range(4)]
        self.doorways = set()
        cafe = {(x, y) for x in range(12) for y in range(4)}
        bathroom = {(x, y) for x in (12, 13) for y in range(4)}
        dorm = {(x, y) for x in range(14, 20) for y in range(4)}
        self.address_tiles = {
            "the Ville:Hobbs Cafe": cafe | bathroom,
            "the Ville:Hobbs Cafe:cafe": cafe,
            "the Ville:Hobbs Cafe:cafe bathroom": bathroom,
            "the Ville:Hobbs Cafe:cafe:behind the cafe counter": {(0, 0)},
            "the Ville:Dorm": dorm,
            "the Ville:Dorm:common room": dorm,
        }

    def access_tile(self, tile):
        x = tile[0]
        if x <= 11:
            return {"world": "the Ville", "sector": "Hobbs Cafe", "arena": "cafe",
                    "game_object": ""}
        if x <= 13:
            return {"world": "the Ville", "sector": "Hobbs Cafe", "arena": "cafe bathroom",
                    "game_object": ""}
        return {"world": "the Ville", "sector": "Dorm", "arena": "common room", "game_object": ""}

    def has_line_of_sight(self, a, b):
        return True


def wallet(name, act, address=CAFE, at=T0, **kw):
    s = N(name=name, money=500.0, money_time=at, money_last_paid=None, act_description=act,
          act_address=address, act_start_time=at, living_area="the Ville:Dorm:room",
          planned_path=[], on_site=True, curr_time=at, job={})
    for key, value in kw.items():
        setattr(s, key, value)
    return s


def step(s, act, minutes=1, address=None):
    """The persona's next step doing `act` (money.update as the server runs it)."""
    s.curr_time += minutes * MIN
    s.act_description = act
    if address:
        s.act_address = address
    money.update(s, OWNERS)


class MoneyState(FreshMinds):
    def setUp(self):
        super().setUp()
        saved = (dict(money._pending_income), dict(money._guests))
        money._pending_income.clear()
        money._guests.clear()

        def restore():
            money._pending_income.clear()
            money._pending_income.update(saved[0])
            money._guests.clear()
            money._guests.update(saved[1])
        self.addCleanup(restore)


# --------------------------------------------------------------------------- 1. double charge

class OneChargePerVisitTest(MoneyState):
    """#1: moving to a table inside the cafe is the same visit; one sandwich, one charge."""

    def test_moving_to_the_seating_area_is_not_a_new_visit(self):
        klaus = wallet(KLAUS, "tezgâhta sandviçini yiyor")
        money.update(klaus, OWNERS)
        step(klaus, "oturma alanına geçiyor, sandviçini bekliyor")
        step(klaus, "masada sandviçini yiyor")
        step(klaus, "sandviçini yiyip kahvesini bitiriyor", 5)
        self.assertEqual(klaus.money, 500 - money.MEAL_PRICE)

    def test_leaving_the_building_ends_the_visit(self):
        klaus = wallet(KLAUS, "öğle yemeği yiyor")
        with mock.patch.object(money, "may_eat", return_value=True):  # served (tur14a gate)
            money.update(klaus, OWNERS)
            step(klaus, "yurttaki odasında makale yazıyor", 60, "the Ville:Dorm:room:desk")
            step(klaus, "akşam yemeği yiyor", 300, CAFE)
        self.assertEqual(klaus.money, 500 - 2 * money.MEAL_PRICE)

    def test_a_second_payment_is_credited_silently(self):
        isa = wallet(ISA, "tezgâhta bardak siliyor", COUNTER, job={"owns": ["Hobbs Cafe"]})
        money._pending_income[ISA] = [(KLAUS, 60, "Hobbs Cafe")]
        money.update(isa, OWNERS)
        self.assertIn(KLAUS, money.describe(isa))
        money._pending_income[ISA] = [(KLAUS, 60, "Hobbs Cafe")]
        isa.curr_time += 30 * MIN
        money.update(isa, OWNERS)
        told = money.describe(isa)
        self.assertEqual(isa.money, 620)
        self.assertNotIn("till", told)
        self.assertNotIn(KLAUS, told)
        self.assertNotIn("620", told, "a silent credit was announced")


# --------------------------------------------------------------------------- 2. paid when served

class PaidWhenServedTest(MoneyState):
    """#2: a guest pays when the owner serves them or they start eating, once."""

    def test_finding_a_seat_or_waiting_for_dinner_costs_nothing(self):
        maria = wallet(MARIA, "akşam yemeği için yer buluyor")
        money.update(maria, OWNERS)
        step(maria, "akşam yemeğini bekliyor")
        step(maria, "akşam yemeği siparişini veriyor")
        self.assertEqual(maria.money, 500)

    def test_owner_serving_by_action_charges_the_guest_once(self):
        maria = wallet(MARIA, "masada oturup telefonuna bakıyor")
        money.update(maria, OWNERS)
        isa = wallet(ISA, "Maria'ya sandviçini getiriyor", COUNTER, job={"owns": ["Hobbs Cafe"]})
        money.update(isa, OWNERS)
        step(maria, "masada oturup telefonuna bakıyor")
        step(maria, "sandviçini yiyor")
        step(maria, "sandviçini yiyor", 5)
        self.assertEqual(maria.money, 500 - money.MEAL_PRICE)

    def test_owner_serving_by_a_line_charges_the_guest(self):
        maria = wallet(MARIA, "masada oturuyor")
        money.update(maria, OWNERS)
        isa = make_persona(ISA)
        isa.scratch.act_address = COUNTER
        isa.scratch.job = {"owns": ["Hobbs Cafe"]}
        with mock.patch.object(money, "OWNERS", OWNERS):
            isa._line("Buyur Maria, sandviçin hazır!", [MARIA])
        step(maria, "masada oturuyor")
        self.assertEqual(maria.money, 500 - money.MEAL_PRICE)

    def test_an_offer_is_not_serving(self):
        maria = wallet(MARIA, "masada oturuyor")
        money.update(maria, OWNERS)
        for offer in ("Maria'ya ne istediğini soruyor", "Maria'nın siparişini alıyor"):
            isa = wallet(ISA, offer, COUNTER, job={"owns": ["Hobbs Cafe"]})
            money.update(isa, OWNERS)
        money.served(wallet(ISA, "", COUNTER), "Maria, sana bir tost getireyim mi?", MARIA,
                     OWNERS)
        step(maria, "masada oturuyor")
        self.assertEqual(maria.money, 500)

    def test_a_treat_from_the_owner_is_free_and_stays_free(self):
        maria = wallet(MARIA, "masada oturuyor")
        money.update(maria, OWNERS)
        money.served(wallet(ISA, "", COUNTER), "Bu benden ikram Maria, afiyet olsun!", MARIA,
                     OWNERS)
        step(maria, "kurabiyesini yiyor")
        self.assertEqual(maria.money, 500)

    def test_eating_without_the_owner_still_pays(self):
        klaus = wallet(KLAUS, "dolaptan bir sandviç alıp yiyor")
        money.update(klaus, OWNERS)
        self.assertEqual(klaus.money, 500 - money.MEAL_PRICE)


# --------------------------------------------------------------------------- 3. unserved guest

def owner(tile=(0, 0)):
    isa = make_persona(ISA, tile)
    s = isa.scratch
    s.act_description, s.act_address = "tezgâhta bardak siliyor", COUNTER
    s.act_start_time, s.act_duration = T0 - 30 * MIN, 120
    s.job = {"owns": ["Hobbs Cafe"]}
    s.planned_path = []
    isa._in_room = [MARIA]
    return isa


def seated_guest(minutes_ago):
    maria = wallet(MARIA, "masada oturuyor", at=T0 - minutes_ago * MIN)
    money.update(maria, OWNERS)
    return maria


class UnservedGuestTest(MoneyState):
    """#3: the owner reads "Maria 8 dakikadır masada oturuyor" and walks up after 5 min."""

    def prompt(self, isa):
        with mock.patch.object(money, "OWNERS", OWNERS), \
                mock.patch.object(cs, "_get_recent_memories", return_value=""):
            return cs.build_step_prompt(isa, [], [(MARIA, ("is", "sitting"), 8)], {})

    def test_owner_is_told_who_waits_unserved(self):
        seated_guest(8)
        text = self.prompt(owner())
        # tur18a: a rough wait, not a minute counter ("Dört dakikadır oturuyorsun", run 16)
        self.assertIn(f"{MARIA} bir süredir masada oturuyor, ona henüz servis etmedin.", text)
        self.assertNotIn("tiles away", text)
        self.assertIn("already here", text)

    def test_served_guest_is_not_listed(self):
        seated_guest(8)
        money.served(wallet(ISA, "", COUNTER), "Buyur Maria, kahven!", MARIA, OWNERS)
        self.assertNotIn("servis etmedin", self.prompt(owner()))

    def test_owner_walks_up_after_five_minutes(self):
        seated_guest(6)
        isa = owner()
        maria = make_persona(MARIA, (9, 3))
        maze = Ville()
        with quiet_body(), mock.patch.object(money, "OWNERS", OWNERS), \
                mock.patch("persona.persona.cli"):
            result = isa._should_skip_llm_call(False, [], [], maze, {ISA: isa, MARIA: maria})
        self.assertIsNotNone(result, "the LLM was asked instead of walking up")
        self.assertEqual(getattr(isa, "_approaching", None), MARIA)
        self.assertTrue(isa.scratch.planned_path)

    def test_not_before_five_minutes(self):
        seated_guest(3)
        isa = owner()
        maria = make_persona(MARIA, (9, 3))
        with quiet_body(), mock.patch.object(money, "OWNERS", OWNERS), \
                mock.patch("persona.persona.cli"):
            isa._should_skip_llm_call(False, [], [], Ville(), {ISA: isa, MARIA: maria})
        self.assertIsNone(getattr(isa, "_approaching", None))


# --------------------------------------------------------------------------- 4. goodbyes

class GoodbyeTest(FreshMinds):
    """#4: Turkish leaving idioms are goodbyes; a walk away with a line leaves the talk."""

    def test_leaving_idioms(self):
        for line in ("Ben gidiyorum Isabella", "Ben kalkıyorum artık", "Ben çıkıyorum, sağ ol",
                     "Ben kaçtım!", "Ben kaçayım", "Hadi bana müsaade", "Görüşmek üzere!"):
            self.assertTrue(emotions.is_farewell(line), line)
        for line in ("Merhaba Maria, hoş geldin!", "Selam, nasılsın?"):
            self.assertFalse(emotions.is_farewell(line), line)

    def test_ben_gidiyorum_releases_the_speaker(self):
        maria = make_persona(MARIA)
        talking(maria, ISA, [[ISA, "Yemeğin nasıldı?", MARIA]])
        maria._line("Ben gidiyorum Isabella, eline sağlık.", [ISA])
        self.assertTrue(maria._leaving_talk)

    def test_opening_line_is_still_no_goodbye(self):
        maria = make_persona(MARIA)
        talking(maria, ISA, [])
        maria._line("Ben çıkıyorum, Isabella! Kahve var mı?", [ISA])
        self.assertFalse(getattr(maria, "_leaving_talk", False))

    def test_walking_out_with_a_line_leaves_the_talk(self):
        maze = Ville()
        maria, isa = make_persona(MARIA, (8, 2)), make_persona(ISA, (0, 1))
        talking(maria, ISA, [[ISA, "Tatlı ister misin?", MARIA]])
        act = ActionDecision("kafeden çıkıp yurda dönüyor", 10, "Dorm", "common room", "",
                             "🚶", (MARIA, "walk", "dorm"))
        response = StepResponse(action=act,
                                social=SocialDecision(True, ISA, "Teşekkürler Isabella!"))
        with mock.patch("persona.persona.cli"):
            next_tile, *_ = maria._process_step_response(
                response, maze, {MARIA: maria, ISA: isa}, [(ISA, ("is", "x"), 8)])
        self.assertTrue(maria._leaving_talk)
        self.assertNotEqual(tuple(next_tile), (8, 2), "pinned to the table by the talk")
        self.assertTrue(maria.scratch.planned_path)


# --------------------------------------------------------------------------- 5. talk clock

def trio(chat, tiles=None):
    tiles = tiles or {ISA: (0, 0), MARIA: (8, 3), KLAUS: (9, 3)}
    people = {n: make_persona(n, tiles[n]) for n in (ISA, MARIA, KLAUS)}
    for p in people.values():
        talking(p, ISA if p.name != ISA else MARIA, chat)
    server = server_with(*people.values())
    server.maze = Ville()
    group = reverie.ConversationGroup(participants=set(people), started_at=T0)
    for k, line in enumerate(chat):
        group.add_line(line[0], line[1], T0 + 30 * k * SEC, line[2] if len(line) > 2 else None)
    server.active_conversations = {group.id: group}
    for p in people.values():
        p.scratch.conversation_group_id = group.id
    return server, group, people


class TalkClockTest(FreshMinds):
    """#5: a line takes ~3 steps of the group's time; delivery is by room, not tiles."""

    def test_the_next_line_waits_for_the_last_one(self):
        server, group, people = trio([[ISA, "Kahven nasıl Maria?", MARIA]])
        server.curr_time = T0 + 10 * SEC
        server._give_the_floor()
        self.assertTrue(all(p._hushed for p in people.values()), "answered 10 s later")
        server.curr_time = T0 + 30 * SEC
        server._give_the_floor()
        self.assertFalse(people[MARIA]._hushed)

    def test_seven_lines_take_minutes(self):
        """Seven lines alternate between two people: at least three minutes."""
        isa, maria = make_persona(ISA, (0, 0)), make_persona(MARIA, (8, 3))
        talking(isa, MARIA, [])
        talking(maria, ISA, [])
        server = server_with(isa, maria)
        server.maze = Ville()
        group = reverie.ConversationGroup(participants={ISA, MARIA}, started_at=T0)
        server.active_conversations = {group.id: group}
        isa.scratch.conversation_group_id = maria.scratch.conversation_group_id = group.id
        group.add_line(ISA, "satır 0", T0, MARIA)
        now, said = T0, 1
        while said < 7 and now < T0 + 10 * MIN:
            now += 10 * SEC
            server.curr_time = now
            server._give_the_floor()
            speaker = maria if group.chat[-1][0] == ISA else isa
            if not speaker._hushed:
                group.add_line(speaker.name, f"satır {said}", now)
                said += 1
        self.assertEqual(said, 7)
        self.assertGreaterEqual(now - T0, 3 * MIN)

    def test_line_reaches_eight_tiles_across_the_room(self):
        isa, maria = make_persona(ISA, (0, 0)), make_persona(MARIA, (8, 3))
        talking(isa, MARIA, [[ISA, "Maria, yemeğin hazır!", MARIA]])
        server = server_with(isa, maria)
        server.maze = Ville()
        sync(server, T0 + 10 * SEC)
        self.assertEqual(maria.scratch.chatting_with, ISA)
        self.assertIn(MARIA, isa._in_earshot([(MARIA, ("is", "x"), 8)], Ville(),
                                             {ISA: isa, MARIA: maria}))

    def test_side_by_side_is_the_room_not_tiles(self):
        server, group, people = trio([[ISA, "Selam", MARIA]],
                                     tiles={ISA: (0, 0), MARIA: (8, 3), KLAUS: (11, 3)})
        self.assertTrue(server._side_by_side(group))
        people[KLAUS].scratch.curr_tile = server.personas_tile[KLAUS] = (12, 0)  # bathroom
        self.assertFalse(server._side_by_side(group))

    def test_floor_passes_to_the_quietest_after_two_exchanges(self):
        chat = [[ISA, "Kahven nasıl?", MARIA], [MARIA, "Harika!", ISA],
                [ISA, "Bir tane daha?", MARIA], [MARIA, "Olur!", ISA]]
        server, group, people = trio(chat)
        server.curr_time = T0 + 10 * MIN
        server._give_the_floor()
        self.assertFalse(people[KLAUS]._hushed, "Klaus never got a word in")
        self.assertTrue(people[ISA]._hushed)


# --------------------------------------------------------------------------- 6. compaction, labels

class CompactionCountTest(FreshMinds):
    """#7: context = input + the cached prefix once; no compaction within 5 min of a line."""

    def test_cache_rebuild_is_not_counted_twice(self):
        usage = {"input_tokens": 3, "cache_read_input_tokens": 118_000,
                 "cache_creation_input_tokens": 119_000, "output_tokens": 300}
        self.assertEqual(cs._context_tokens(usage), 119_003)
        self.assertEqual(cs._context_tokens({"input_tokens": 5,
                                             "cache_read_input_tokens": 100_000,
                                             "cache_creation_input_tokens": 900}), 100_905)

    def test_no_compaction_within_five_minutes_of_a_line(self):
        p = make_persona(ISA)
        client = cs.UnifiedPersonaClient(p)
        over = cs.COMPACTION_TOKEN_LIMIT + 1000
        p.scratch.conversation_group_id = "g1"
        p._last_line_at = T0
        p.scratch.curr_time = T0 + 4 * MIN
        self.assertFalse(client._compaction_due(over))
        p._last_line_at = T0 + 3 * MIN  # the talk goes on: still no compaction
        p.scratch.curr_time = T0 + 7 * MIN
        self.assertFalse(client._compaction_due(over))
        p.scratch.curr_time = T0 + 9 * MIN
        self.assertTrue(client._compaction_due(over))

    def test_lines_heard_and_said_are_timed(self):
        p = make_persona(ISA)
        talking(p, MARIA, [[MARIA, "Selam!", ISA]])
        p._hear_new_lines()
        self.assertEqual(p._last_line_at, T0)
        p.scratch.curr_time = T0 + MIN
        p._line("Hoş geldin!", [MARIA])
        self.assertEqual(p._last_line_at, T0 + MIN)


def walking(p, act, address, path):
    s = p.scratch
    s.act_description, s.act_address = act, address
    s.act_start_time, s.act_duration = T0, 60
    s.act_path_set, s.planned_path = True, list(path)
    s.act_pronunciatio = "📖"
    p.perceive = lambda maze: []
    p._build_perception_strings = lambda maze, nodes: []
    p._get_nearby_personas = lambda maze, personas, tiles: []


class WalkingLabelTest(FreshMinds):
    """#8: on the way, what is seen is the walk, not the activity at the destination."""

    def move(self, p, maze, personas):
        with quiet_body():
            return cs._run_async(p.move(maze, personas, {n: x.scratch.curr_tile
                                                         for n, x in personas.items()},
                                        p.scratch.curr_tile, T0))

    def test_walk_to_another_building_is_labelled_as_a_walk(self):
        klaus = make_persona(KLAUS, (14, 1))
        walking(klaus, "kafedeki masada makale okuyor", CAFE, [(13, 1), (12, 1), (11, 1)])
        _, _, description, _ = self.move(klaus, Ville(), {KLAUS: klaus})
        label, address = description.split(" @ ")
        self.assertEqual(label, "Hobbs Cafe'ye yürüyor")
        self.assertEqual(address, CAFE)

    def test_walk_inside_the_building_names_the_room(self):
        klaus = make_persona(KLAUS, (11, 1))
        walking(klaus, "tuvalette ihtiyacını gideriyor", "the Ville:Hobbs Cafe:cafe bathroom",
                [(12, 1)])
        _, _, description, _ = self.move(klaus, Ville(), {KLAUS: klaus})
        self.assertTrue(description.startswith("cafe bathroom'a yürüyor @ "), description)

    def test_a_walk_label_stays_as_it_is(self):
        klaus = make_persona(KLAUS, (14, 1))
        walking(klaus, "Hobbs Cafe'ye yürüyor", CAFE, [(13, 1), (12, 1)])
        _, _, description, _ = self.move(klaus, Ville(), {KLAUS: klaus})
        self.assertTrue(description.startswith("Hobbs Cafe'ye yürüyor @ "), description)

    def test_arrived_shows_the_activity(self):
        klaus = make_persona(KLAUS, (5, 1))
        walking(klaus, "kafedeki masada makale okuyor", CAFE, [])
        klaus.scratch.act_path_set = False
        _, _, description, _ = self.move(klaus, Ville(), {KLAUS: klaus})
        self.assertTrue(description.startswith("kafedeki masada makale okuyor @ "), description)


class ReliefHoldTest(FreshMinds):
    """#8: the toilet takes as long as the bladder needs, whatever act_duration said."""

    def arrived(self):
        maria = make_persona(MARIA, (12, 0))
        s = maria.scratch
        s.act_description, s.act_address = "tuvalete gidip ihtiyacını gideriyor", \
            "the Ville:Hobbs Cafe:cafe bathroom"
        s.act_start_time, s.act_duration, s.act_path_set, s.planned_path = T0 - MIN, 2, True, []
        s.needs = {"hunger": 10.0, "fatigue": 10.0, "bladder": 80.0}
        return maria

    def test_hold_is_not_cut_by_act_duration(self):
        maria = self.arrived()
        self.assertTrue(maria._hold_relief_on_arrival(Ville()))
        self.assertEqual(maria.scratch.act_duration, 4)  # ceil(80 / 20)
        self.assertEqual(maria.scratch.relief_hold[1], T0 + 4 * MIN)

    def test_someone_new_does_not_end_the_hold(self):
        maria = self.arrived()
        maria._hold_relief_on_arrival(Ville())
        maria.scratch.curr_time = T0 + 2 * MIN
        nearby = [(ISA, ("is", "cleaning"), 2)]
        with quiet_body():
            result = maria._should_skip_llm_call(False, [], nearby, Ville(), {MARIA: maria})
        self.assertIsNotNone(result, "a new LLM action would cut the relief")

    def test_a_new_action_in_the_same_place_keeps_draining(self):
        s = N(curr_time=T0, needs_time=T0, act_description="yemeğini yiyor",
              act_address=CAFE, needs={"hunger": 60.0, "fatigue": 10.0, "bladder": 10.0},
              needs_alerted=set(), planned_path=[], on_site=True, last_meal=None,
              relief_hold=("hunger", T0 + 18 * MIN, "yemeğini yiyor", CAFE))
        s.act_description = "Klaus'la sohbet ediyor"
        s.curr_time = T0 + 6 * MIN
        needs.update(s)
        self.assertLess(s.needs["hunger"], 60.0)
