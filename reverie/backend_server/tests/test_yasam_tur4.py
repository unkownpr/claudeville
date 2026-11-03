"""Regression tests for the fourth aliveness review (judge, run
base_the_ville_isabella_maria_klaus_20261102_204044, code e83e8a4).
No real Claude calls."""

import asyncio
import contextlib
import datetime
import importlib.util
import io
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from types import SimpleNamespace as N
from unittest import mock

import reverie
from persona import emotions, money, needs
from persona.prompt_template import claude_structure as cs
from persona.prompt_template.claude_structure import StepResponse
from tests.test_emotions_money_needs import FreshMinds
from tests.test_persona import T0, Grid, make_persona
from tests.test_world import MAZE
from tests.test_yasam_davranis import quiet_body
from tests.test_yasam_tur2 import llm_step, server_with, talking
from tests.test_yasam_tur3 import wallet

ISA, MARIA, KLAUS = "Isabella Rodriguez", "Maria Lopez", "Klaus Mueller"
PARTY = ("Isabella Rodriguez is planning on having a Valentine's Day party at Hobbs Cafe. "
         "She is gathering party material, and is telling everyone to join the party at "
         "Hobbs Cafe on February 14th, 2023, from 5pm to 7pm.")


def at(hour, minute=0):
    return datetime.datetime(2023, 2, 13, hour, minute)


class Rooms(Grid):
    """Open grid whose tiles carry the arenas given in `arenas` {tile: arena}."""

    def __init__(self, arenas):
        super().__init__(set())
        self.arenas = arenas

    def access_tile(self, tile):
        info = super().access_tile(tile)
        arena = self.arenas.get(tuple(tile))
        if arena:
            info.update(sector="dorm", arena=arena)
        return info


class CafeThresholdTest(unittest.TestCase):
    """#1: the cafe's doorway tiles are part of the cafe; the owner sees who sits there."""

    def test_owner_sees_customers_on_the_threshold(self):
        for tile in ((77, 27), (76, 27)):
            self.assertTrue(MAZE.has_line_of_sight((77, 19), tile), tile)
            self.assertEqual(MAZE.access_tile(tile)["sector"], "Hobbs Cafe")
            self.assertEqual(MAZE.access_tile(tile)["arena"], "cafe")

    def test_only_wall_gaps_are_claimed(self):
        self.assertEqual(MAZE.access_tile((76, 30))["sector"], "")  # the street outside
        self.assertEqual(MAZE.access_tile((76, 28))["sector"], "")  # deeper in the doorway
        self.assertEqual(MAZE.access_tile((128, 30))["arena"], "")  # street along the dorm garden
        self.assertFalse(MAZE.has_line_of_sight((77, 19), (77, 28)))

    def test_doorway_is_never_a_destination(self):
        guest = make_persona(MARIA, (76, 31))

        def nearest(tiles, k):
            return sorted(tiles, key=lambda t: abs(t[0] - 76) + abs(t[1] - 31))[:k]

        with mock.patch("persona.persona.random.sample", side_effect=nearest):
            guest._resolve_location_to_tile("the Ville:Hobbs Cafe:cafe", MAZE, {MARIA: guest})
        self.assertTrue(guest.scratch.planned_path)
        self.assertNotIn(guest.scratch.planned_path[-1], MAZE.doorways)
        self.assertEqual(MAZE.access_tile(guest.scratch.planned_path[-1])["arena"], "cafe")


class OwnerLooksUpTest(FreshMinds):
    """#2: an owner is asked again now and then while a guest sits there unspoken-to."""

    def setUp(self):
        super().setUp()
        self.maze = Grid({(x, y) for x in range(5, 10) for y in range(10)})
        isa = make_persona(ISA, (8, 2))
        s = isa.scratch
        s.job = {"owns": ["cafe"]}
        s.act_description, s.act_address = "tezgâhı siliyor", "w:cafe:kitchen"
        s.act_start_time, s.act_duration = T0, 60
        klaus = make_persona(KLAUS, (6, 6))
        klaus.scratch.act_description = "öğle yemeği yiyor"
        self.isa, self.klaus = isa, klaus
        self.nearby = [(KLAUS, ("eat", "lunch"), 4)]
        isa._acknowledged_nearby = {(KLAUS, ("eat", "lunch"))}
        isa._last_prompt_at = T0

    def skip(self, minutes):
        self.isa.scratch.curr_time = T0 + datetime.timedelta(minutes=minutes)
        with quiet_body():
            return self.isa._should_skip_llm_call(
                False, [], self.nearby, self.maze, {ISA: self.isa, KLAUS: self.klaus})

    def test_owner_is_asked_again_after_a_while(self):
        self.assertIsNotNone(self.skip(5), "no call storm: five minutes is too soon")
        self.assertIsNone(self.skip(11))
        self.assertTrue(any(KLAUS in n for n in self.isa._notes), self.isa._notes)

    def test_not_for_a_guest_outside_the_room_or_a_place_she_does_not_own(self):
        self.klaus.scratch.curr_tile = (1, 6)  # in sight, but not in the cafe
        self.assertIsNotNone(self.skip(11))
        self.klaus.scratch.curr_tile = (6, 6)
        self.isa.scratch.job = {}
        self.assertIsNotNone(self.skip(11))

    def test_a_call_resets_the_clock(self):
        p = self.isa
        p._should_skip_llm_call = lambda *a: None
        p.scratch.curr_time = T0 + datetime.timedelta(minutes=30)
        llm_step(p, StepResponse(continuing=True))
        self.assertEqual(p._last_prompt_at, p.scratch.curr_time)


class AfterCompactionTest(FreshMinds):
    """#3: the fresh session after a compaction knows who is with the persona now."""

    def test_initial_prompt_lists_people_present(self):
        p = make_persona(ISA, (8, 2))
        client = cs.UnifiedPersonaClient(p)
        client._compaction_summary = "Kafe bütün gün boştu, kendimi yalnız hissediyorum."
        sent = []

        async def fake_send(prompt, timeout=120.0, check_compaction=True):
            sent.append(prompt)
            return '{"continuing": true, "social": {"wants_to_talk": false}}', None

        client._send_prompt = fake_send
        with mock.patch.dict(cs._persona_clients, {ISA: object()}), \
                mock.patch.dict(cs._persona_initialized, {ISA: False}), \
                contextlib.redirect_stdout(io.StringIO()):
            asyncio.run(client.step([], [(KLAUS, ("eat", "lunch"), 5)], {}, [], {}, {}))
        self.assertIn("Kafe bütün gün boştu", sent[0])
        self.assertIn(KLAUS, sent[0])


class SpreadTheWordTest(FreshMinds):
    """#4: a goal about telling people surfaces once per person per day when they are here."""

    def isa(self, currently=PARTY):
        p = make_persona(ISA)
        p.scratch.currently = currently
        p.scratch.act_description = "tezgâhı siliyor"
        p.scratch.curr_time = at(13, 5)
        emotions.mind(p).set_relationship(KLAUS, reachable=True)
        return p

    def lines(self, p, present):
        emotions.new_urges(p, present=present)
        return [u for u in emotions.urge_lines(p, present=present) if KLAUS in u]

    def test_known_person_brings_the_goal_to_mind_once_a_day(self):
        p = self.isa()
        told = self.lines(p, {KLAUS})
        self.assertTrue(any("join the party" in u for u in told), told)
        self.assertFalse(emotions.new_urges(p, present={KLAUS}), "woken again for the same person")
        p.scratch.curr_time = at(15, 30)
        self.assertEqual(self.lines(p, {KLAUS}), [], "once per person per day")
        p.scratch.curr_time += datetime.timedelta(days=1)
        self.assertTrue(self.lines(p, {KLAUS}))

    def test_no_urge_without_the_person_or_a_social_goal(self):
        self.assertEqual(self.lines(self.isa(), set()), [])
        self.assertEqual(self.lines(self.isa(), {"Tom Moreno"}), [])  # never met
        quiet = self.isa("Isabella Rodriguez is learning to bake sourdough bread.")
        self.assertEqual(self.lines(quiet, {KLAUS}), [])


class EncounterTest(FreshMinds):
    """#5: sleepers and people in their own bedroom are not 'encountered'; neutral wording."""

    def pair(self, maze=None):
        klaus, maria = make_persona(KLAUS, (1, 1)), make_persona(MARIA, (3, 1))
        klaus.scratch.act_description = "kütüphanede kitap okuyor"
        maria.scratch.act_description = "kahvaltı yapıyor"
        server = server_with(klaus, maria)
        server.step = 0
        if maze:
            server.maze = maze
        return server, klaus, maria

    def detect(self, server):
        with mock.patch.object(reverie.cli, "print_info"):
            return server._detect_new_encounters()

    def test_sleeping_person_is_not_encountered(self):
        server, klaus, maria = self.pair()
        self.assertEqual(self.detect(server), [(KLAUS, MARIA)])
        maria.scratch.act_description = "yatakta uyuyor"
        self.assertEqual(self.detect(server), [])

    def test_someone_in_a_private_bedroom_is_not_encountered(self):
        server, _, _ = self.pair(Rooms({(3, 1): "Maria Lopez's room", (1, 1): "common room"}))
        self.assertEqual(self.detect(server), [])
        server.maze = Rooms({(3, 1): "Maria Lopez's room", (1, 1): "Maria Lopez's room"})
        self.assertEqual(self.detect(server), [(KLAUS, MARIA)])  # both in the same room

    def test_declined_encounter_is_worded_neutrally(self):
        server, klaus, maria = self.pair()
        seen = {}

        async def klaus_move(*a):
            return (klaus.scratch.curr_tile, "📖", "okuyor", False)

        async def maria_move(*a):
            seen["ctx"] = maria._encounter_context
            return (maria.scratch.curr_tile, "🍳", "kahvaltı", False)

        klaus.move, maria.move = klaus_move, maria_move
        with mock.patch.object(reverie.cli, "print_info"):
            asyncio.run(server._run_sequential_encounters([(KLAUS, MARIA)]))
        self.assertNotIn("noticed you", seen["ctx"])
        self.assertIn(KLAUS, seen["ctx"])
        self.assertIn("kitap okuyor", seen["ctx"])


class ErrandForPartnerTest(FreshMinds):
    """#6: making the partner's toast is not silence."""

    def pair(self, isa_doing, minutes):
        # Maria on her way: side by side (one room, nobody walking, tur9a #5) a
        # silent talk stays 10 min
        isa, maria = make_persona(ISA, (1, 1)), make_persona(MARIA, (7, 1))
        maria.scratch.planned_path = [(8, 1)]
        chat = [[MARIA, "Bir tost alabilir miyim?"], [ISA, "Hemen yapıyorum."]]
        talking(isa, MARIA, chat)
        talking(maria, ISA, chat)
        s = isa.scratch
        s.act_description, s.act_start_time, s.act_duration = isa_doing, T0, minutes
        server = server_with(isa, maria)
        group = reverie.ConversationGroup(participants={ISA, MARIA}, started_at=T0)
        group.merge_lines([tuple(line) for line in chat], T0)
        server.active_conversations[group.id] = group
        isa.scratch.conversation_group_id = maria.scratch.conversation_group_id = group.id
        return server, group

    def run_for(self, server, minutes):
        for _ in range(minutes * 6):
            server.curr_time += datetime.timedelta(seconds=10)
            for p in server.personas.values():
                p.scratch.curr_time = server.curr_time
            with mock.patch.object(reverie.cli, "print_info"), \
                    mock.patch.object(reverie.cli, "print_warning"):
                server._synchronize_conversations()

    def test_errand_for_the_partner_pauses_the_silence_clock(self):
        server, group = self.pair("Maria için tost hazırlıyor", 8)
        self.run_for(server, 6)
        self.assertIn(group.id, server.active_conversations)
        self.run_for(server, 6)  # toast done at 8 min, then 3+ min of silence
        self.assertNotIn(group.id, server.active_conversations)

    def test_talking_about_talking_is_not_an_errand(self):
        server, group = self.pair("Maria ile sohbet ediyor", 30)
        self.run_for(server, 4)
        self.assertNotIn(group.id, server.active_conversations)


class PayOncePerVisitTest(FreshMinds):
    """#7: one charge per visit; paying is told with direction and cause."""

    def setUp(self):
        super().setUp()
        saved = dict(money._pending_income)
        money._pending_income.clear()
        self.addCleanup(lambda: (money._pending_income.clear(),
                                 money._pending_income.update(saved)))
        self.owners = {"Hobbs Cafe": ISA}
        # The visit logic only: as if served (a guest eats only what is served: tur14a)
        patcher = mock.patch.object(money, "may_eat", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        # Eating, not waiting: a meal is paid when served or eaten (tur9a #2)
        self.maria = wallet(MARIA, "Klaus'un yanındaki masaya oturup öğle yemeğini yiyor",
                            money_time=T0)

    def then(self, minutes, act, address=None, **kw):
        m = self.maria
        m.curr_time = m.act_start_time = T0 + datetime.timedelta(minutes=minutes)
        m.act_description = act
        if address:
            m.act_address = address
        for key, value in kw.items():
            setattr(m, key, value)
        money.update(m, self.owners)

    def test_relabelled_lunch_is_paid_once(self):
        self.then(0, self.maria.act_description)
        self.then(4, "tezgâhtaki kasiyerden öğle yemeği siparişi veriyor",
                  "the Ville:Hobbs Cafe:cafe:behind the cafe counter")
        self.assertEqual(self.maria.money, 500 - money.MEAL_PRICE)

    def test_a_new_visit_pays_again(self):
        self.then(0, self.maria.act_description)
        self.then(30, "kütüphaneye dönüyor", "the Ville:Oak Hill College:library",
                  planned_path=[(1, 1)], on_site=False)
        self.then(300, "akşam yemeği yiyor", "the Ville:Hobbs Cafe:cafe:cafe customer seating",
                  planned_path=[], on_site=True)
        self.assertEqual(self.maria.money, 500 - 2 * money.MEAL_PRICE)

    def test_paying_says_what_was_paid_and_what_is_left(self):
        self.then(0, self.maria.act_description)
        text = money.describe(self.maria)
        self.assertIn("paid 60 TL", text)
        self.assertIn("Hobbs Cafe", text)
        self.assertIn("440 TL left", text)
        self.assertNotIn("paid", money.describe(self.maria), "told once")


class LyingAwakeAtNightTest(unittest.TestCase):
    """#8: eyes closed in bed in the sleep hours is sleep."""

    def body(self, act, when):
        return N(curr_time=when, needs_time=when - datetime.timedelta(minutes=60),
                 act_description=act, needs={"hunger": 20.0, "fatigue": 50.0, "bladder": 20.0},
                 needs_alerted=set(), planned_path=[], on_site=True, last_meal=None,
                 temperament={"sleep_hours": [22, 6]})

    def test_eyes_closed_in_bed_at_night_rests_and_dreams(self):
        act = "yatakta gözleri kapalı, sabahı bekleyerek uzanıyor"
        s = self.body(act, at(5))
        needs.update(s)
        self.assertLess(s.needs["fatigue"], 50)
        self.assertTrue(needs.is_night_sleep(s, act, 60))

    def test_same_in_the_afternoon_or_on_the_phone_is_awake(self):
        s = self.body("yatakta gözleri kapalı, sabahı bekleyerek uzanıyor", at(14))
        needs.update(s)
        self.assertGreater(s.needs["fatigue"], 50)
        s = self.body("yatakta uykulu uykulu telefona bakıyor", at(5))
        needs.update(s)
        self.assertGreater(s.needs["fatigue"], 50)


class DayPlanGuardTest(unittest.TestCase):
    """#9: the day plan does not invent last night's work."""

    def test_plan_prompt_warns_against_invented_work(self):
        p = make_persona(KLAUS)
        text = cs.build_day_planning_prompt(p, "Monday February 13").lower()
        self.assertIn("last night", text)


class FarewellCheckInTest(FreshMinds):
    """Addendum: after a goodbye limbic must not create a check_in later, even
    when a feeling about the partner re-opens the thread."""

    def test_no_check_in_after_goodbye_and_a_later_feeling(self):
        isa = make_persona(ISA)
        isa.scratch.curr_time = at(10, 0)
        emotions.hear(isa, [(MARIA, "Tostun çok güzel olmuş!"), (MARIA, "Teşekkürler.")])
        m = emotions.mind(isa)
        m.state.thread["peak"] = 0.9
        lines = [[ISA, "Yarın da gel, sana bir kurabiye ayırırım."], [MARIA, "Görüşürüz!"]]
        emotions.conversation_closed(isa, MARIA, lines)
        isa.scratch.curr_time = at(10, 2)
        warm = {"event": "warmth", "summary": "Maria'nın gülüşü içimi ısıttı", "valence": 0.7,
                "intensity": 0.6, "relevance": 0.7, "agency": "other", "target": MARIA}
        emotions.feel(isa, [warm], present={MARIA})
        isa.scratch.curr_time = at(10, 46)
        emotions.new_urges(isa)
        kinds = [(it["kind"], it["target"]) for it in m.intents()]
        self.assertNotIn(("check_in", MARIA), kinds)

    def test_abrupt_end_still_checks_in(self):
        isa = make_persona(ISA)
        isa.scratch.curr_time = at(10, 0)
        emotions.hear(isa, [(MARIA, "Tostun çok güzel olmuş!"), (MARIA, "Bir şey diyeceğim...")])
        emotions.mind(isa).state.thread["peak"] = 0.9
        emotions.conversation_closed(isa, MARIA, [[MARIA, "Bir şey diyeceğim..."]])
        isa.scratch.curr_time = at(10, 46)
        emotions.new_urges(isa)
        kinds = [(it["kind"], it["target"]) for it in emotions.mind(isa).intents()]
        self.assertIn(("check_in", MARIA), kinds)


class TalkInTheSameRoomTest(FreshMinds):
    """Addendum: talkers share a room and the one who starts walks up next to the other."""

    WALLED = {(1, 1): "woman's bathroom", (3, 1): "Klaus Mueller's room"}

    def test_no_earshot_from_another_room(self):
        klaus, maria = make_persona(KLAUS, (3, 1)), make_persona(MARIA, (1, 1))
        personas = {KLAUS: klaus, MARIA: maria}
        nearby = [(MARIA, ("use", "toilet"), 2)]
        self.assertEqual(klaus._in_earshot(nearby, Rooms(self.WALLED), personas), set())
        self.assertEqual(klaus._in_earshot(nearby, Grid(set()), personas), {MARIA})

    def test_line_is_not_delivered_through_a_wall(self):
        klaus, maria = make_persona(KLAUS, (3, 1)), make_persona(MARIA, (1, 1))
        talking(klaus, MARIA, [[KLAUS, "Maria, orada mısın?"]])
        server = server_with(klaus, maria)
        server.maze = Rooms(self.WALLED)
        with mock.patch.object(reverie.cli, "print_info"):
            server._synchronize_conversations()
        self.assertIsNone(maria.scratch.chatting_with)
        self.assertFalse(maria.scratch.chat)

    def test_starter_walks_up_next_to_the_partner(self):
        maria, klaus = make_persona(MARIA, (1, 1)), make_persona(KLAUS, (6, 1))
        personas = {MARIA: maria, KLAUS: klaus}
        resp = StepResponse(action=cs.ActionDecision("Klaus'un yanına gidip selam veriyor", 5,
                                                     "cafe", "kitchen", "coffee machine", "👋",
                                                     (MARIA, "greet", "Klaus")),
                            social=cs.SocialDecision(True, KLAUS, "Selam Klaus!"))
        with mock.patch("persona.persona.cli"):
            maria._process_step_response(resp, Grid(set()), personas, [(KLAUS, ("is", "x"), 5)])
        self.assertEqual(maria.scratch.chatting_with, KLAUS)
        end = maria.scratch.planned_path[-1]
        self.assertLessEqual(max(abs(end[0] - 6), abs(end[1] - 1)), 1, maria.scratch.planned_path)

    def test_approach_goes_on_until_next_to_them(self):
        maria, klaus = make_persona(MARIA, (1, 1)), make_persona(KLAUS, (5, 1))
        personas = {MARIA: maria, KLAUS: klaus}
        maria._approaching = KLAUS
        maria.scratch.planned_path = [(2, 1), (3, 1), (4, 1)]
        self.assertFalse(maria._approach_is_over(personas, [(KLAUS, ("is", "x"), 4)]))
        maria.scratch.curr_tile, maria.scratch.planned_path = (3, 1), [(4, 1)]
        self.assertTrue(maria._approach_is_over(personas, [(KLAUS, ("is", "x"), 2)]))
        self.assertIn("can hear you now", maria._arrival_context)


class YasamOlcFeelingsTest(unittest.TestCase):
    """#10: heard lines are not feelings in the score or the transcript."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="yasam_tur4_")
        self.addCleanup(shutil.rmtree, self.root, True)

    def test_observe_rows_are_heard_lines_not_feelings(self):
        path = os.path.join(os.path.dirname(__file__), "..", "..", "yasam_olc.py")
        spec = importlib.util.spec_from_file_location("yasam_olc_tur4", path)
        yo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(yo)
        from tests.test_yasam_olc import START, make_run
        run, log, matrix = make_run(self.root)
        db = sqlite3.connect(f"{run}/limbic.db")
        t = yo._ts(START.replace(hour=9, minute=10))
        for k in range(5):
            ap = {"event": "chat", "summary": f"Selam Ali, nasılsın {k}?"}
            db.execute("INSERT INTO events(agent, t, kind, source, speaker, appraisal) "
                       "VALUES (?,?,?,?,?,?)", ("Ali Kaya", t + k, "chat", "observe",
                                                "Ayşe Demir", json.dumps(ap, ensure_ascii=False)))
        db.commit()
        db.close()
        rep, r = yo.measure(run, log, matrix, os.path.join(self.root, "no_dreams.log"))
        ali = next(e for e in rep["dimensions"]["inner"]["evidence"] if e.startswith("Ali Kaya"))
        self.assertIn("8 duygu", ali)
        text = yo.build_excerpt(r, rep)
        self.assertNotIn("hissetti: chat", text)
        self.assertIn("Ayşe Demir", text.split("## 2023-02-13 09:00")[1].split("##")[0])


if __name__ == "__main__":
    unittest.main()
