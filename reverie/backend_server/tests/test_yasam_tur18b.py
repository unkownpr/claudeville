"""Regression tests for the run-16 review (hakem-kosu16, top-8 #5, #6; "reach 90" 2, 3, 4
and the party of 5): compactions on an arrival, an exit decision, the goodbye step and a
walk back into a waiting guest; the goodbye step and the reply to it re-deciding the
departure; a stale path that pinned Maria to one tile for 21 minutes; the empty evening;
the party announced six times. The sentences are the run's own. No real Claude calls."""

import asyncio
import json
from unittest import mock

from persona.prompt_template import claude_structure as cs
from persona.prompt_template.claude_structure import (
    ActionDecision,
    SocialDecision,
    StepResponse,
)
from tests.test_persona import make_persona
from tests.test_yasam_davranis import quiet_body
from tests.test_yasam_tur2 import talking
from tests.test_yasam_tur9a import CAFE, COUNTER, MIN, SEC, Ville
from tests.test_yasam_tur9b import at
from tests.test_yasam_tur14b import (
    DORM_ROOM,
    LIBRARY,
    MARIA_ROOM,
    Town,
    client_for,
    resident,
)

ISA, MARIA, KLAUS = "Isabella Rodriguez", "Maria Lopez", "Klaus Mueller"
LIMIT = cs.COMPACTION_TOKEN_LIMIT
DORM = "the Ville:Dorm:common room"


def counting_client(p, response):
    calls = []

    async def step(**kwargs):
        calls.append(kwargs)
        return response

    p.unified_client = mock.Mock(step=step, compact_for_sleep=mock.AsyncMock())
    return calls


def mover(p, nearby):
    p.perceive = lambda maze: []
    p._build_perception_strings = lambda maze, nodes: []
    p._get_nearby_personas = lambda maze, personas, tiles: list(nearby)
    p._build_accessible_locations = lambda maze: ({}, [], {}, {})
    p._acknowledged_nearby = {(n, a) for n, a, *_ in nearby}


def move(p, maze, personas, now):
    p.scratch.curr_time = now
    with quiet_body(), mock.patch("persona.persona.emotions.feel"), \
            mock.patch("persona.persona.cli"):
        return asyncio.run(p.move(maze, personas, {}, p.scratch.curr_tile, now))


# --------------------------------------------------------------------------- 1. compaction

# Run 16, 17:03: Klaus's answer that walked him out of the cafe, compacted before its goodbye
EXIT_ANSWER = json.dumps({
    "continuing": False,
    "action": {"description": "Hobbs Cafe'den ayrılıp kütüphaneye yürüyor",
               "duration_minutes": 10, "emoji": "🚶",
               "location": {"sector": "Oak Hill College", "arena": "library",
                            "object": "library table"}},
    "social": {"wants_to_talk": False, "target": None, "conversation_line": None}},
    ensure_ascii=False)
STAY_ANSWER = json.dumps({"continuing": True, "social": {
    "wants_to_talk": True, "target": MARIA,
    "conversation_line": "Al bir ısırık, ama sadece bir. Termodinamik cezasını da sen öde."}},
    ensure_ascii=False)


class CompactionOnSocialBeatsTest(Town):
    """#5: not on an arrival, an exit decision, the goodbye step or a walk into a waiting
    guest; past the ceiling it still compacts."""

    def client(self, p):
        client, patcher = client_for(p)
        self.addCleanup(patcher.stop)
        return client

    def test_not_on_the_step_klaus_arrives(self):
        # 16:07: Isabella compacted at 160,518 as Klaus walked in for the 16:00 meeting
        now = at(16, 7)
        isa = resident(ISA, COUNTER, now)
        isa.scratch.act_description = "Klaus ve Maria için müşteri masasını hazırlıyor"
        isa._in_room = isa._in_sight = [KLAUS]
        isa._together_since = {KLAUS: now - 20 * SEC}
        client = self.client(isa)
        self.assertFalse(client._compaction_due(LIMIT + 1000))
        isa.scratch.curr_time = now + 3 * MIN
        self.assertTrue(client._compaction_due(LIMIT + 1000), "he has sat for three minutes")

    def test_move_notes_when_they_came_together(self):
        now = at(16, 7)
        isa = resident(ISA, COUNTER, now)
        klaus = resident(KLAUS, CAFE, now, tile=(3, 1))
        mover(isa, [(KLAUS, "x", 2)])
        counting_client(isa, StepResponse(continuing=True))
        personas = {ISA: isa, KLAUS: klaus}
        move(isa, Ville(), personas, now)
        self.assertEqual(isa._together_since, {KLAUS: now})
        move(isa, Ville(), personas, now + 10 * SEC)
        self.assertEqual(isa._together_since, {KLAUS: now}, "still the same arrival")

    def klaus_at_the_table(self):
        now = at(17, 3)
        klaus = resident(KLAUS, CAFE, now)
        klaus.scratch.act_description = ("Hobbs Cafe'de bir masaya oturup açlığını gidermek "
                                         "için hafif bir şeyler yiyor")
        klaus._in_room = [ISA, MARIA]
        return klaus

    def test_not_on_his_own_exit_decision(self):
        klaus = self.klaus_at_the_table()
        client = self.client(klaus)
        self.assertFalse(client._compaction_due(LIMIT + 1000, EXIT_ANSWER))
        self.assertTrue(client._compaction_due(LIMIT + 1000, STAY_ANSWER), "staying is quiet")
        klaus._in_room = []
        self.assertTrue(client._compaction_due(LIMIT + 1000, EXIT_ANSWER), "leaving alone")

    def test_not_on_the_goodbye_step(self):
        klaus = self.klaus_at_the_table()
        klaus.scratch.act_description = "Hobbs Cafe'den ayrılıp kütüphaneye yürüyor"
        klaus.scratch.act_address = LIBRARY
        klaus._farewell_now = True
        client = self.client(klaus)
        self.assertFalse(client._compaction_due(LIMIT + 1000))

    def test_near_the_ceiling_the_exit_waits_past_it_compacts(self):
        klaus = self.klaus_at_the_table()
        client = self.client(klaus)
        ceiling = client._defer_ceiling()
        self.assertFalse(client._compaction_due(ceiling - 3000, EXIT_ANSWER))
        self.assertTrue(client._compaction_due(ceiling, EXIT_ANSWER))

    def isabella_walking_back(self, klaus_address):
        # 18:48: compacted at 160,599 on the walk back from the park, Klaus waiting
        now = at(18, 48)
        isa = resident(ISA, COUNTER, now)
        isa.scratch.act_description = "Parktan kafeye geri yürüyor"
        isa.scratch.planned_path, isa.scratch.act_path_set = [(5, 5), (5, 6)], True
        isa.scratch.on_site = False
        klaus = resident(KLAUS, klaus_address, now)
        klaus.scratch.act_description = ("masada yemek gelmeyince kasaya doğru yürüyüp "
                                         "sipariş vermeye çalışıyor")
        return isa

    def test_not_on_the_walk_back_to_a_waiting_guest(self):
        client = self.client(self.isabella_walking_back(CAFE))
        self.assertFalse(client._compaction_due(LIMIT + 1000))
        self.assertTrue(client._compaction_due(client._defer_ceiling()))

    def test_walk_back_to_an_empty_cafe_compacts(self):
        client = self.client(self.isabella_walking_back(LIBRARY))
        self.assertTrue(client._compaction_due(LIMIT + 1000))


LOCATIONS = {
    "Hobbs Cafe": {"cafe": ["cafe customer seating", "behind the cafe counter", "piano"],
                   "cafe bathroom": ["toilet", "sink"]},
    "Dorm for Oak Hill College": {"Maria Lopez's room": ["bed", "desk", "closet"],
                                  "common room": ["sofa", "kitchen"]},
    "Oak Hill College": {"library": ["library table", "bookshelf"]},
}
# 16:58, the line Maria answered at 171.9K, one call before the ceiling
CHAT = [[KLAUS, "Al bir ısırık, ama sadece bir. Termodinamik cezasını da sen öde.", MARIA]]


class TightPromptTest(Town):
    """#5: while a compaction waits, the step prompt drops what is already in the session."""

    def prompt(self, maria, tokens):
        with mock.patch.dict(cs._persona_usage, {MARIA: {"context_tokens": tokens}}):
            return cs.build_step_prompt(maria, [], [(KLAUS, "x", 1)], LOCATIONS,
                                        conversation_context=CHAT)

    def test_waiting_prompt_is_shorter(self):
        maria = resident(MARIA, CAFE, at(16, 58))
        full = self.prompt(maria, 150_000)
        slim = self.prompt(maria, LIMIT + 8_000)
        self.assertLess(len(slim), len(full) - 1500, (len(full), len(slim)))
        self.assertIn("Al bir ısırık", slim)
        self.assertIn("Hobbs Cafe > cafe", slim)
        self.assertNotIn("CONVERSATION POSITIONING", slim)
        self.assertIn("(unchanged since your last step)", slim)
        self.assertTrue(slim.rstrip().endswith("Respond with JSON only."))

    def test_changed_locations_are_listed(self):
        maria = resident(MARIA, CAFE, at(16, 58))
        self.prompt(maria, 150_000)
        moved = dict(LOCATIONS, Park={"park": ["bench"]})
        with mock.patch.dict(cs._persona_usage, {MARIA: {"context_tokens": LIMIT + 8_000}}):
            slim = cs.build_step_prompt(maria, [], [], moved)
        self.assertIn("bench", slim)

    def test_full_prompt_far_from_the_limit(self):
        maria = resident(MARIA, CAFE, at(16, 58))
        self.prompt(maria, 150_000)
        again = self.prompt(maria, 150_000)
        self.assertIn("CONVERSATION POSITIONING", again)
        self.assertIn("library table", again)


# --------------------------------------------------------------------------- 2. goodbye

WALK_OUT = "çantasını omzuna alıp kütüphaneden çıkarak yurda doğru yürüyor"
BYE = "Tamam Klaus, makaleni bitir. Ben yurda gidiyorum, yayın bekliyor."
REPLY = "Tamam, yayın için kolay gelsin. Benim cümlelerim henüz yayına hazır değil."
SIT = "kütüphane koltuğuna oturup biraz dinleniyor"


def sit_down(line=None):
    return StepResponse(
        continuing=False,
        action=ActionDecision(description=SIT, duration_minutes=5, sector="Hobbs Cafe",
                              arena="cafe", game_object="", emoji="😴",
                              event=(MARIA, "is", "resting")),
        social=SocialDecision(bool(line), KLAUS if line else None, line))


class GoodbyeKeepsTheDepartureTest(Town):
    """#6: the goodbye step and the reply to it only add a line; the walk out stays."""

    def leaving(self):
        now = at(13, 36)
        maria = make_persona(MARIA, (5, 1))
        klaus = make_persona(KLAUS, (3, 1))
        s = maria.scratch
        s.curr_time = klaus.scratch.curr_time = now
        s.act_description, s.act_address, s.act_pronunciatio = WALK_OUT, DORM, "🚶"
        s.act_start_time, s.act_duration = now, 10
        s.planned_path, s.act_path_set = [], False  # held one step for the goodbye
        s.chatting_with, s.chat = KLAUS, [[KLAUS, "Ben de bu girişe bir daha bakayım.", MARIA]]
        s.chatting_with_buffer = {KLAUS: 4}
        maria._farewell_due = True
        maria.a_mem = mock.Mock()
        mover(maria, [(KLAUS, "x", 2)])
        return maria, {MARIA: maria, KLAUS: klaus}

    def test_goodbye_line_then_the_walk_goes_on(self):
        maria, personas = self.leaving()
        counting_client(maria, StepResponse(continuing=True, social=SocialDecision(
            True, KLAUS, BYE)))
        tile, *_ = move(maria, Ville(), personas, maria.scratch.curr_time)
        self.assertEqual(maria.scratch.act_description, WALK_OUT)
        self.assertNotEqual(tuple(tile), (5, 1), "she sets off on the goodbye step")
        self.assertTrue(maria.scratch.planned_path)
        self.assertEqual(maria.scratch.chat[-1][:2], [MARIA, BYE])

    def test_a_seated_action_does_not_replace_the_departure(self):
        maria, personas = self.leaving()
        counting_client(maria, sit_down(BYE))
        tile, *_ = move(maria, Ville(), personas, maria.scratch.curr_time)
        self.assertEqual(maria.scratch.act_description, WALK_OUT)
        self.assertEqual(maria.scratch.act_address, DORM)
        self.assertNotEqual(tuple(tile), (5, 1))
        self.assertEqual(maria.scratch.chat[-1][:2], [MARIA, BYE])

    def test_the_reply_to_the_goodbye_does_not_sit_her_down(self):
        # 13:36: Klaus answered the goodbye, Maria "kütüphane koltuğuna oturup ..."
        maria, personas = self.leaving()
        klaus = personas[KLAUS]
        s = maria.scratch
        maria._farewell_due = False
        s.chatting_with, s.chat, s.chatting_with_buffer = None, None, {}
        s.planned_path, s.act_path_set = [(6, 1), (7, 1), (8, 1)], True
        maria._left_talk = ("g1", {(MARIA, BYE)})
        k = klaus.scratch
        k.chatting_with, k.conversation_group_id = MARIA, "g1"
        k.chat = [[MARIA, BYE, KLAUS], [KLAUS, REPLY, MARIA]]
        calls = counting_client(maria, sit_down())
        tile, *_ = move(maria, Ville(), personas, s.curr_time + 10 * SEC)
        self.assertEqual(len(calls), 1, "the reply is heard")
        self.assertEqual(s.act_description, WALK_OUT)
        self.assertEqual(tuple(tile), (6, 1))


# --------------------------------------------------------------------------- 3. stuck path

EAT = "Hobbs Cafe'de masasına dönüp Isabella'nın hazırladığı sandviçi yiyor"


class StalePathTest(Town):
    """reach-90 3: a new action never keeps the path of the old one; a path that does not
    move for three steps is planned again or dropped (Maria, [76,26], 17:00-17:21)."""

    def test_new_action_in_place_drops_the_old_path(self):
        maria = make_persona(MARIA, (5, 1))
        s = maria.scratch
        s.curr_time = at(17, 6)
        s.planned_path, s.act_path_set = [(6, 1), (7, 1)], True  # the old walk's path
        response = StepResponse(continuing=False, action=ActionDecision(
            description=EAT, duration_minutes=15, sector="Hobbs Cafe", arena="cafe",
            game_object="cafe customer seating", emoji="🥪", event=(MARIA, "is", "eating")))
        with mock.patch("persona.persona.cli"):
            tile, *_ = maria._process_step_response(response, Ville(), {MARIA: maria}, [])
        self.assertEqual(tuple(tile), (5, 1))
        self.assertEqual(s.planned_path, [])

    def test_a_path_that_does_not_move_is_dropped(self):
        maria = make_persona(MARIA, (5, 1))
        s = maria.scratch
        s.act_description, s.act_address, s.act_pronunciatio = EAT, CAFE, "🥪"
        s.act_start_time, s.act_duration = at(17, 6), 15
        s.planned_path, s.act_path_set = [(6, 1), (7, 1)], False  # left by an old action
        mover(maria, [])
        calls = counting_client(maria, StepResponse(continuing=True))
        for i in range(4):
            move(maria, Ville(), {MARIA: maria}, at(17, 6) + i * 10 * SEC)
        self.assertEqual(calls, [])
        self.assertEqual(s.planned_path, [], "pinned to [76,26] for 15 minutes")
        self.assertTrue(s.on_site)

    def test_a_blocked_walk_is_planned_again(self):
        maria = make_persona(MARIA, (5, 1))
        s = maria.scratch
        s.act_description, s.act_address, s.act_pronunciatio = (
            "Hobbs Cafe tuvaletine gidiyor", "the Ville:Hobbs Cafe:cafe bathroom", "🚻")
        s.act_start_time, s.act_duration = at(17, 0), 5
        s.planned_path, s.act_path_set = [(6, 1), (7, 1)], False
        mover(maria, [])
        counting_client(maria, StepResponse(continuing=True))
        for i in range(4):
            tile, *_ = move(maria, Ville(), {MARIA: maria}, at(17, 0) + i * 10 * SEC)
        self.assertNotEqual(tuple(tile), (5, 1))
        self.assertTrue(s.act_path_set)


# --------------------------------------------------------------------------- 4. evening

# Run 16, Maria's day as planned (personas/Maria Lopez/bootstrap_memory/scratch.json)
MARIA_DAY = [
    ["uyuyor", 536], ["yurtta uyanıp kahvaltı yapıyor, telefonda mesajlara bakıyor", 60],
    ["Hobbs Cafe'de termodinamik notlarına çalışıyor", 136],
    ["Hobbs Cafe'de öğle yemeği yiyor", 45], ["Oak Hill College'da fizik dersine giriyor", 75],
    ["yurtta yayın ekipmanlarını ayarlıyor", 31], ["odasında oyun yayını yapıyor", 120],
    ["Hobbs Cafe'de Klaus ile kahve içip sohbet ediyor", 60],
    ["yurtta erken akşam atıştırmalığı yiyor", 46],
    ["odasında yayının ikinci bölümünü yapıyor", 120],
    ["yurtta oyun oynayıp chat ile şakalaşıyor", 90],
    ["yatağında kuantum mekaniği kitabını karıştırıyor", 91],
    ["yatağa girmeden önce gece atıştırması yapıp telefonuna bakıyor", 30]]
COFFEE_AT_FOUR = {"with": KLAUS, "at": at(16, 0), "place": "Hobbs Cafe", "made": at(11, 14),
                  "met": True, "passed": False}


def maria_evening(when):
    maria = resident(MARIA, MARIA_ROOM, when)
    s = maria.scratch
    s.act_description = "odasında yayının ikinci bölümünü yapıyor"
    s.f_daily_schedule = [list(x) for x in MARIA_DAY]
    s.appointments = [dict(COFFEE_AT_FOUR)]
    klaus = resident(KLAUS, DORM_ROOM, when, tile=(19, 3))
    klaus.scratch.act_description = "dorm odasında Lena'yı arayıp kardeşiyle konuşuyor"
    maria._in_building = [KLAUS]
    return maria, klaus


class EveningSeekTest(Town):
    """reach-90 4: the unasked-plan seek also works for the evening (19:10-23:00 alone)."""

    def test_her_game_evening_is_one_to_ask_klaus_about(self):
        maria, _ = maria_evening(at(19, 10))
        lines = cs._unasked_plan_lines(maria)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("oyun oynayıp", lines[0])
        self.assertIn("20:29", lines[0])
        self.assertIn("Klaus şu an yurtta, odasında", lines[0])
        self.assertIn("önce sor", lines[0])

    def test_the_afternoon_coffee_does_not_count_as_asked_for_the_evening(self):
        maria, _ = maria_evening(at(19, 10))
        maria.scratch.f_daily_schedule[10][0] = "Klaus ve arkadaşlarıyla oyun gecesi"
        lines = cs._unasked_plan_lines(maria)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("Klaus'a henüz sormadın", lines[0])

    def test_asked_this_evening_is_asked(self):
        maria, _ = maria_evening(at(19, 10))
        maria.scratch.invites = {KLAUS: {"at": at(19, 5), "answer": None, "heard": 0}}
        self.assertEqual(cs._unasked_plan_lines(maria), [])

    def test_not_while_he_sleeps_or_is_elsewhere(self):
        maria, klaus = maria_evening(at(19, 10))
        klaus.scratch.act_description = "yatakta uyuyor"
        self.assertEqual(cs._unasked_plan_lines(maria), [])
        klaus.scratch.act_description = "kütüphanede okuyor"
        maria._in_building = []
        self.assertEqual(cs._unasked_plan_lines(maria), [])

    def test_alone_slots_are_no_plan_to_share(self):
        maria, klaus = maria_evening(at(19, 10))
        klaus.scratch.f_daily_schedule = [["yatakta uyuyor", 1170],
                                          ["dorm odasında Lena'yı arayıp kardeşiyle konuşuyor", 47],
                                          ["yatakta yarım kalan kitabını okuyor", 118],
                                          ["yatakta uyuyor", 105]]
        klaus._in_building = [MARIA]
        self.assertEqual(cs._unasked_plan_lines(klaus), [])

    def test_walk_to_his_door_is_to_ask(self):
        maria, klaus = maria_evening(at(19, 10))
        maria.scratch.curr_tile = (14, 0)
        personas = {MARIA: maria, KLAUS: klaus}
        desc = "Klaus'un odasına gidip oyun oynamak isteyip istemediğini soruyor"
        self.assertEqual(maria._named_nearby(desc, [], personas), KLAUS)
        self.assertIn("oyun oynayıp", maria._seek_question[1])

    def test_asking_makes_the_evening_an_appointment(self):
        maria, klaus = maria_evening(at(19, 10))
        talking(maria, KLAUS, [[KLAUS, "Selam Maria.", MARIA]])
        talking(klaus, MARIA, [[KLAUS, "Selam Maria.", MARIA]])
        ask = "Klaus, bu akşam yurtta oyun oynamaya gelir misin?"
        maria._line(ask, [KLAUS])
        klaus._hear_social([[MARIA, ask, KLAUS]])
        klaus._line("Olur, gelirim!", [MARIA])
        maria._hear_social([[KLAUS, "Olur, gelirim!", MARIA]])
        for p, other in ((maria, KLAUS), (klaus, MARIA)):
            evening = [a for a in p.scratch.appointments or [] if a["at"].hour >= 17]
            self.assertEqual([(a["with"], a["at"]) for a in evening], [(other, at(20, 29))],
                             p.name)
        self.assertEqual(cs._unasked_plan_lines(maria), [])

    def test_a_call_to_a_neighbour_can_be_a_visit(self):
        maria, klaus = maria_evening(at(19, 10))
        klaus.scratch.f_daily_schedule = [["yatakta uyuyor", 1170],
                                          ["odasında Maria'yı arayıp akşamı konuşuyor", 47],
                                          ["yatakta uyuyor", 223]]
        klaus._in_building = [MARIA]
        lines = cs._unasked_plan_lines(klaus)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("Aramak yerine yanına", lines[0])


# --------------------------------------------------------------------------- 5. the party

PARTY_GOALS = [
    "Yarınki Sevgililer Günü partisi için Hobbs Cafe'nin duvarlarına kırmızı kalp süsleri asmak",
    "Partiye davet ettiğim müdavimlere yarın 17:00'de kafede olacağını hatırlatmak"]
PARTY_0923 = ("Maria, yarın 14 Şubat'ta saat 17:00'den 19:00'a kadar burada Sevgililer Günü "
              "partisi var. Gelmezsen seni yakalarım, tamam mı?")
TOLD = "Maria'ya bugün söyledin, o biliyor:"


class ToldTodayTest(Town):
    """reach-90 5: what one already told someone today is named, once per person and day."""

    def isabella(self):
        isa = resident(ISA, COUNTER, at(9, 23))
        isa.scratch.daily_req = list(PARTY_GOALS)
        isa.a_mem = mock.Mock()
        with mock.patch("persona.persona.cli"):
            isa._line(PARTY_0923, [MARIA])
        return isa

    def test_party_told_to_maria_is_named_when_she_is_here(self):
        isa = self.isabella()
        isa.scratch.curr_time = at(11, 20)
        resident(MARIA, CAFE, at(11, 20))
        text = cs.build_step_prompt(isa, [], [(MARIA, "x", 2)], {})
        self.assertIn(TOLD, text)
        self.assertIn('"partisi" (09:23)', text)

    def test_not_for_klaus_who_was_not_told(self):
        isa = self.isabella()
        isa.scratch.curr_time = at(11, 20)
        text = cs.build_step_prompt(isa, [], [(KLAUS, "x", 2)], {})
        self.assertNotIn("bugün söyledin", text)

    def test_not_for_maria_when_she_is_not_here(self):
        isa = self.isabella()
        isa.scratch.curr_time = at(11, 20)
        self.assertNotIn(TOLD, cs.build_step_prompt(isa, [], [], {}))

    def test_a_new_day_forgets(self):
        isa = self.isabella()
        isa.scratch.curr_time = at(11, 20) + 24 * 60 * MIN
        self.assertNotIn(TOLD, cs.build_step_prompt(isa, [], [(MARIA, "x", 2)], {}))

    def test_words_not_in_her_goals_are_not_topics(self):
        isa = self.isabella()
        isa.scratch.curr_time = at(11, 20)
        text = cs.build_step_prompt(isa, [], [(MARIA, "x", 2)], {})
        self.assertNotIn('"yakalarım"', text)
        self.assertNotIn('"gelmezsen"', text)
