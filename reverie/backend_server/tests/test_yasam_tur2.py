"""Regression tests for the second aliveness review (judge items #2-#6, #8) of the
8-sim-hour run base_the_ville_isabella_maria_klaus_20261102_195923.
No real Claude calls."""

import asyncio
import datetime
import threading
import unittest
from types import SimpleNamespace as N
from unittest import mock

import reverie
from persona import emotions, money, needs
from persona.persona import LINE_KEEPS_TALK
from persona.prompt_template import claude_structure as cs
from persona.prompt_template.claude_structure import SocialDecision, StepResponse
from tests.test_emotions_money_needs import FreshMinds
from tests.test_persona import T0, Grid, action, make_persona
from tests.test_yasam_davranis import quiet_body

ISA, MARIA, KLAUS = "Isabella Rodriguez", "Maria Lopez", "Klaus Mueller"
INVITE = "Bugün kafeye bir uğra, 14 Şubat'ta parti var. Gelirsen çok sevinirim!"


def talking(p, partner, chat, end_in_min=30):
    s = p.scratch
    s.chatting_with = partner
    s.chat = [list(line) for line in chat]
    s.chatting_with_buffer = {partner: s.vision_r}
    s.chatting_end_time = s.curr_time + datetime.timedelta(minutes=end_in_min)
    p.a_mem = mock.Mock()


def server_with(*personas):
    server = reverie.ReverieServer.__new__(reverie.ReverieServer)
    server.personas = {p.name: p for p in personas}
    server.personas_tile = {p.name: p.scratch.curr_tile for p in personas}
    server.maze = Grid(set())
    server.curr_time = T0
    server.active_conversations = {}
    server._step_lock = threading.Lock()
    return server


def llm_step(p, response, nearby=(), maze=None, personas=None):
    """Run one move() that reaches the LLM; returns what the LLM was given."""
    p.perceive = lambda maze: []
    p._build_perception_strings = lambda maze, nodes: []
    p._get_nearby_personas = lambda maze, personas, tiles: list(nearby)
    p._build_accessible_locations = lambda maze: ({}, [], {}, {})
    seen = {}

    async def step(**kwargs):
        seen.update(kwargs)
        return response

    p.unified_client = N(step=step, compact_for_sleep=mock.AsyncMock())
    with quiet_body(), mock.patch("persona.persona.emotions.feel"):
        asyncio.run(p.move(maze or Grid(set()), personas or {p.name: p}, {},
                           p.scratch.curr_tile, p.scratch.curr_time))
    return seen


class ConversationLifecycleTest(FreshMinds):
    """#2: talk lives as long as people talk, ends visibly and moves bodies."""

    def pair(self):
        isa, maria = make_persona(ISA, (1, 1)), make_persona(MARIA, (2, 1))
        chat = [[MARIA, "Selam! Ödevime yardım eder misin?"], [ISA, INVITE]]
        talking(isa, MARIA, chat)
        talking(maria, ISA, chat)
        server = server_with(isa, maria)
        group = reverie.ConversationGroup(participants={ISA, MARIA}, started_at=T0)
        group.merge_lines([tuple(line) for line in chat], T0)
        server.active_conversations[group.id] = group
        isa.scratch.conversation_group_id = maria.scratch.conversation_group_id = group.id
        return server, isa, maria, group

    def tick(self, server, seconds=10):
        server.curr_time += datetime.timedelta(seconds=seconds)
        for p in server.personas.values():
            p.scratch.curr_time = server.curr_time
        with mock.patch.object(reverie.cli, "print_info"), \
                mock.patch.object(reverie.cli, "print_warning"):
            server._synchronize_conversations()

    def test_a_pause_of_a_minute_does_not_end_the_talk(self):
        server, isa, maria, group = self.pair()
        # Not side by side (that keeps a silent talk 10 min, see test_yasam_tur5 #14;
        # since tur9a #5 side by side is one room in sight, nobody walking)
        maria.scratch.curr_tile = server.personas_tile[MARIA] = (7, 1)
        maria.scratch.planned_path = [(8, 1)]
        for _ in range(6):  # 60 sim-seconds of nobody speaking
            self.tick(server)
        self.assertIn(group.id, server.active_conversations)
        self.assertEqual(isa.scratch.chatting_with, MARIA)
        for _ in range(18):  # minutes of silence: now it is over
            self.tick(server)
        self.assertNotIn(group.id, server.active_conversations)
        self.assertIsNone(isa.scratch.chatting_with)

    def test_declining_once_is_not_asked_again_every_step(self):
        maria = make_persona(MARIA, (2, 1))
        talking(maria, ISA, [[ISA, INVITE]])
        nearby = [(ISA, ("is", "talking"), 1)]
        maria._should_skip_llm_call = lambda *a: None
        llm_step(maria, StepResponse(continuing=True), nearby=nearby)
        isa = make_persona(ISA, (1, 1))
        isa.scratch.chat = maria.scratch.chat
        self.assertFalse(maria._has_unheard_dialogue(nearby, {ISA: isa, MARIA: maria}))
        maria.scratch.chat.append([ISA, "Duydun mu beni?"])
        self.assertTrue(maria._has_unheard_dialogue(nearby, {ISA: isa, MARIA: maria}))

    def test_end_is_told_and_the_talking_label_goes(self):
        isa = make_persona(ISA, (1, 1))
        isa.a_mem = mock.Mock()
        nearby = [(MARIA, ("is", "eating"), 2)]
        resp = StepResponse(action=action("Maria ile konuşuyor ve partiye davet ediyor"),
                            social=SocialDecision(True, MARIA, INVITE))
        isa._process_step_response(resp, Grid(set()), {ISA: isa}, nearby)
        self.assertEqual(isa.scratch.chatting_with, MARIA)
        isa.scratch.curr_time += datetime.timedelta(minutes=2)
        with mock.patch.object(reverie.cli, "print_info"):
            server_with(isa)._end_and_store_conversation(isa, "nobody said anything for a while")
        self.assertFalse(isa._action_still_in_progress(), "still 'talking' with nobody")
        with quiet_body():
            self.assertIsNone(isa._should_skip_llm_call(False, [], [], Grid(set()), {ISA: isa}))
        seen = llm_step(isa, StepResponse(continuing=True))
        told = [p for p in seen["perceptions"] if MARIA in p and "over" in p]
        self.assertTrue(told, seen["perceptions"])

    def test_walking_off_still_remembers_the_talk(self):
        maria = make_persona(MARIA, (2, 1))
        talking(maria, ISA, [[ISA, INVITE]])
        resp = StepResponse(action=action("kütüphaneye gidiyor", obj="coffee machine"))
        maria._process_step_response(resp, Grid({(8, 1)}), {MARIA: maria}, [])
        with mock.patch.object(reverie.cli, "print_info"):
            server_with(maria)._end_and_store_conversation(maria)
        maria.a_mem.add_chat.assert_called_once()
        self.assertEqual(maria.a_mem.add_chat.call_args.kwargs["filling"], [[ISA, INVITE]])

    def test_talking_to_someone_far_walks_to_them(self):
        maria, klaus = make_persona(MARIA, (1, 1)), make_persona(KLAUS, (9, 9))
        personas = {MARIA: maria, KLAUS: klaus}
        # Klaus in another room: a line reaches anyone in the same room (tur9a #5)
        maze = Grid({(8, 1), (9, 9), (7, 7), (8, 8)})
        resp = StepResponse(action=action("Klaus'un yanına gidiyor"),
                            social=SocialDecision(True, KLAUS, "Klaus! Bir saniye gel."))
        with mock.patch("persona.persona.cli"):
            maria._process_step_response(resp, maze, personas, [(KLAUS, ("is", "reading"), 8)])
        path = maria.scratch.planned_path
        self.assertTrue(path, "no path towards Klaus")
        end = path[-1]
        self.assertLessEqual(max(abs(end[0] - 9), abs(end[1] - 9)), 1, end)
        # Once in earshot the walk stops and she gets to speak
        maria.scratch.curr_tile = (7, 7)
        maria.scratch.act_path_set, maria.scratch.planned_path = True, [(8, 8)]
        nearby = [(KLAUS, ("is", "reading"), 2)]
        maria._acknowledged_nearby = {(KLAUS, ("is", "reading"))}
        with quiet_body():
            self.assertIsNone(maria._should_skip_llm_call(False, [], nearby, maze, personas))
        self.assertIn(KLAUS, maria._arrival_context)

    def test_each_line_keeps_the_talk_going(self):
        isa = make_persona(ISA, (1, 1))
        talking(isa, MARIA, [[MARIA, "Selam!"]], end_in_min=0)
        resp = StepResponse(continuing=True, social=SocialDecision(True, MARIA, "Selam canım!"))
        with mock.patch("persona.persona.cli"):
            isa._process_step_response(resp, Grid(set()), {ISA: isa}, [(MARIA, ("is", "x"), 1)])
        self.assertGreaterEqual(isa.scratch.chatting_end_time - T0, LINE_KEEPS_TALK)


class BodyPaceTest(FreshMinds):
    """#3: bladder and hunger set a human pace, and a mild need is not a task."""

    def minutes_until(self, need, level):
        s = N(curr_time=T0, needs_time=None, act_description="kitap okuyor",
              needs={"hunger": 0.0, "fatigue": 0.0, "bladder": 0.0})
        needs.update(s)
        for minute in range(1, 24 * 60):
            s.curr_time = T0 + datetime.timedelta(minutes=minute)
            needs.update(s)
            if s.needs[need] >= level:
                return minute
        return None

    def test_relief_lasts_like_a_real_body(self):
        self.assertGreaterEqual(self.minutes_until("bladder", needs.LEVELS[0]), 180)
        self.assertGreaterEqual(self.minutes_until("hunger", needs.LEVELS[0]), 160)

    def body_line(self, minutes_ago, duration):
        p = make_persona("A")
        p.scratch.needs = {"hunger": 45.0, "fatigue": 0.0, "bladder": 45.0}
        p.scratch.act_description = "kitap okuyor"
        p.scratch.act_start_time = T0 - datetime.timedelta(minutes=minutes_ago)
        p.scratch.act_duration = duration
        with mock.patch.object(cs.needs, "update"):
            text = cs.build_step_prompt(p, [], [], {})
        return next(line for line in text.splitlines() if line.startswith("YOUR BODY"))

    def test_mild_need_is_not_mentioned_mid_activity(self):
        self.assertNotIn("bathroom", self.body_line(5, 60))
        self.assertNotIn("peckish", self.body_line(5, 60))
        # Between activities the body is felt, gently
        self.assertIn("bathroom", self.body_line(70, 60))

    def test_strong_need_is_felt_mid_activity(self):
        p = make_persona("A")
        p.scratch.needs = {"hunger": 0.0, "fatigue": 0.0, "bladder": 70.0}
        p.scratch.act_start_time, p.scratch.act_duration = T0, 60
        with mock.patch.object(cs.needs, "update"):
            self.assertIn("really need the bathroom", cs.build_step_prompt(p, [], [], {}))


class NapTest(FreshMinds):
    """#4: a nap is not a night: no dream, no compaction, no voice drift."""

    def lie_down(self, description, minutes, when):
        p = make_persona("Isabella Rodriguez")
        p.scratch.curr_time = when
        p.scratch.temperament = {"sleep_hours": [22, 6]}
        p._should_skip_llm_call = lambda *a: None
        p._process_step_response = lambda *a: (None, None, None)
        p.perceive = lambda maze: []
        p._build_perception_strings = lambda maze, nodes: []
        p._get_nearby_personas = lambda maze, personas, tiles: []
        p._build_accessible_locations = lambda maze: ({}, [], {}, {})
        compact = mock.AsyncMock()

        async def step(**kwargs):
            return StepResponse(action=N(description=description, duration_minutes=minutes))

        p.unified_client = N(step=step, compact_for_sleep=compact)
        with mock.patch("persona.persona.emotions.feel"):
            asyncio.run(p.move(None, {}, {}, p.scratch.curr_tile, when))
        return compact

    def test_short_rest_after_lunch_does_not_compact(self):
        noon = datetime.datetime(2023, 2, 13, 13, 6)
        self.lie_down("yatağa uzanıp birkaç dakika dinleniyor", 15, noon).assert_not_called()

    def test_going_to_bed_at_night_still_compacts(self):
        night = datetime.datetime(2023, 2, 13, 22, 10)
        self.lie_down("yatakta uyuyor", 480, night).assert_called_once()
        # a long sleep outside the usual hours (after a night shift) is sleep too
        day = datetime.datetime(2023, 2, 13, 9, 0)
        self.lie_down("yatakta uyuyor", 300, day).assert_called_once()

    def test_money_number_only_when_it_changes(self):
        s = N(money=1620.0, job={"rent_per_day": 300})
        first, again = money.describe(s), money.describe(s)
        self.assertIn("1620", first)
        self.assertNotIn("1620", again)
        s.money = 1560.0
        self.assertIn("1560", money.describe(s))
        s.money = -10.0
        self.assertIn("debt", money.describe(s))

    def test_description_rule_is_restated_after_compaction(self):
        p = make_persona("A")
        text = cs.build_initial_prompt(p, compaction_summary="Bugün çok yoruldum.")
        rules = text.split("=== LANGUAGE ===")[1].split("===")[0]
        self.assertIn("third person", rules)


class OwnLifeTest(FreshMinds):
    """#5: who they are and what they do every day reaches every prompt."""

    def maria(self):
        p = make_persona(MARIA)
        s = p.scratch
        s.daily_plan_req = "Maria Lopez spends at least 3 hours a day Twitch streaming or gaming."
        s.temperament = {"likes": ["physics", "puns"], "dislikes": ["mornings"],
                         "humor": ["nerdy puns", "self-mockery"]}
        s.job = {"words": ["stream", "yayın"], "wage_per_hour": 40, "rent_per_day": 100}
        return p

    def test_identity_carries_routine_job_tastes_and_humour(self):
        with mock.patch.object(cs, "_get_recent_memories", return_value=""):
            text = cs.build_initial_prompt(self.maria())
        for bit in ("3 hours a day Twitch", "40 TL", "physics", "mornings", "nerdy puns"):
            self.assertIn(bit, text)

    def test_day_plan_is_personal_and_turkish(self):
        text = cs.build_day_planning_prompt(self.maria(), "Monday, February 13, 2023")
        self.assertIn("3 hours a day Twitch", text)
        self.assertIn("Turkish", text)
        self.assertNotIn("work on main task", text)

    def test_goals_are_shown_and_resurface_in_the_afternoon(self):
        p = self.maria()
        p.scratch.daily_req = ["Sofia'ya mesaj atmak", "3 saat yayın yapmak"]
        self.assertIn("Sofia'ya mesaj atmak", cs.build_step_prompt(p, [], [], {}))
        p.scratch.curr_time = datetime.datetime(2023, 2, 13, 9, 30)  # before the morning look
        self.assertFalse(emotions.new_urges(p))
        p.scratch.curr_time = datetime.datetime(2023, 2, 13, 15, 10)
        self.assertTrue(emotions.new_urges(p))
        self.assertFalse(emotions.new_urges(p), "nudged again the same afternoon")
        self.assertTrue(any("goals" in u for u in emotions.urge_lines(p)))

    def test_walking_in_with_a_coffee_is_not_a_meal(self):
        s = N(name=MARIA, money=100.0, money_last_paid=None, act_start_time=T0,
              act_description="Kahvesini alıp Hobbs Cafe'ye yürüyor",
              act_address="the Ville:Hobbs Cafe:cafe", living_area="w:dorm:room",
              planned_path=[])
        money._pay(s, s.act_description.lower(), {})
        self.assertEqual(s.money, 100.0)
        s.act_description, s.planned_path = "kahvaltı yapıyor", [(3, 3)]  # still on the way
        money._pay(s, s.act_description, {})
        self.assertEqual(s.money, 100.0)
        s.planned_path = []  # sat down at the cafe
        money._pay(s, s.act_description, {})
        self.assertEqual(s.money, 100.0 - money.MEAL_PRICE)


class SpokenDialogueTest(FreshMinds):
    """#6: lines are speech: short, in their own humour, no assistant sign-offs."""

    def test_rules_for_speech(self):
        p = make_persona("A")
        p.scratch.temperament = {"humor": ["dry irony"]}
        with mock.patch.object(cs, "_get_recent_memories", return_value=""):
            text = cs.build_initial_prompt(p)
        convo = text.split("=== CONVERSATIONS ===")[1].split("=== REALITY RULES ===")[0]
        for bit in ("short", "dry irony", "awkward", "sign-off"):
            self.assertIn(bit, convo)


class FeelingsFeedBackTest(FreshMinds):
    """#8: feelings are calibrated, drives become urges, silence is noticed."""

    def test_intensity_scale_is_anchored(self):
        p = make_persona("A")
        with mock.patch.object(cs, "_get_recent_memories", return_value=""):
            text = cs.build_initial_prompt(p)
        feel = text.split("=== FEELINGS ===")[1].split("=== CONTINUING")[0]
        self.assertIn("clearly felt", feel)
        # A worry reported at the "clearly felt" anchor is felt in the next prompt
        isa = make_persona(ISA)
        isa.scratch.curr_time = datetime.datetime(2023, 2, 13, 14)
        isa.scratch.temperament = {"negative_sensitivity": 0.8, "positive_sensitivity": 1.3}
        emotions.feel(isa, [{"event": "worry", "summary": "kafe bomboş", "valence": -0.4,
                             "intensity": 0.5, "relevance": 0.6, "agency": "circumstance",
                             "prospective": True}])
        self.assertIn("kafe bomboş", emotions.describe(isa))

    def awake(self, name, hours_alone=0):
        p = make_persona(name)
        p.scratch.curr_time = datetime.datetime(2023, 2, 13, 14)
        p.scratch.act_description = "kitap okuyor"
        p.scratch.act_start_time = p.scratch.curr_time - datetime.timedelta(minutes=20)
        p.scratch.act_duration = 60
        return p

    def test_hours_alone_become_a_wish_for_company(self):
        p = self.awake(KLAUS)
        emotions.mind(p).state.drives["social"] = 0.3
        self.assertTrue(emotions.new_urges(p))
        self.assertFalse(emotions.new_urges(p), "the same wish woke him twice")
        self.assertTrue(any("company" in u for u in emotions.urge_lines(p)))

    def test_hours_on_one_thing_let_the_mind_drift(self):
        p = self.awake(KLAUS)
        p.scratch.act_start_time = p.scratch.curr_time - datetime.timedelta(minutes=130)
        p.scratch.act_duration = 180
        self.assertTrue(emotions.new_urges(p))
        self.assertTrue(any("kitap okuyor" in u for u in emotions.urge_lines(p)))

    def test_nothing_is_felt_for_a_sleeper(self):
        p = self.awake(KLAUS)
        p.scratch.act_description = "yatakta uyuyor"
        p.scratch.act_start_time = p.scratch.curr_time - datetime.timedelta(hours=5)
        p.scratch.act_duration = 480
        emotions.mind(p).state.drives["social"] = 0.5
        self.assertFalse(emotions.new_urges(p))
        self.assertEqual(emotions.urge_lines(p), [])

    def test_unanswered_invitation_stays_on_her_mind(self):
        isa = make_persona(ISA)
        isa.scratch.curr_time = datetime.datetime(2023, 2, 13, 10, 6)
        talking(isa, MARIA, [[MARIA, "Selam!"], [ISA, INVITE]])
        with mock.patch.object(reverie.cli, "print_info"):
            server_with(isa)._end_and_store_conversation(isa, "nobody said anything for a while")
        lines = emotions.urge_lines(isa)
        self.assertTrue(any(MARIA in u and "answer" in u for u in lines), lines)
        # A goodbye needs no answer
        klaus = make_persona(KLAUS)
        klaus.scratch.curr_time = isa.scratch.curr_time
        talking(klaus, MARIA, [[MARIA, "Selam!"], [KLAUS, "Görüşürüz."]])
        with mock.patch.object(reverie.cli, "print_info"):
            server_with(klaus)._end_and_store_conversation(klaus, "nobody said anything for a while")
        self.assertEqual(emotions.urge_lines(klaus), [])


if __name__ == "__main__":
    unittest.main()
