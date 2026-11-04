"""Regression tests for run 26 (hakem-kosu26 new top 8 #1, #3, #4, #5), round B33b: Maria's
walk out of the cafe was undone by every goodbye (13:24-14:02, three departures in 38 min);
a line said to Klaus 4 tiles away in the dorm kitchen was dropped after her own first step
and grieved (18:38:50); courage about a line that was held and dropped (11:28:20); Klaus's
"Isabella hâlâ cevap vermedi" in the step she answered (18:25:40). Tiles and sentences are
the run's own (kosu26.log, movement/3026-3172, 4913, feelings.log 14, 47, 51). No real
Claude calls."""

import asyncio
import datetime
from unittest import mock

import reverie
from persona import emotions
from persona.prompt_template.claude_structure import SocialDecision, StepResponse
from tests.test_yasam_davranis import quiet_body
from tests.test_yasam_tur2 import server_with, talking
from tests.test_yasam_tur5 import item
from tests.test_yasam_tur9a import COUNTER, ISA, KLAUS, MARIA
from tests.test_yasam_tur9b import at
from tests.test_yasam_tur14b import Town, resident
from tests.test_yasam_tur30b import MAZE, client, decision, stub_world

SEC = datetime.timedelta(seconds=10)
LIBRARY_TABLE = "the Ville:Oak Hill College:library:library table"
DORM_KITCHEN = "the Ville:Dorm for Oak Hill College:kitchen:refrigerator"


def decide(p, response, people, nearby=()):
    with mock.patch("persona.persona.cli"):
        return p._process_step_response(response, MAZE, people, list(nearby))


def sector(p, tile):
    return p._room(MAZE, tile)[1]


# --------------------------------------------------------------------------- hakem #1

LAB_WALK = "Oak Hill kütüphanesine geçip fizik çalışıyor"
LAB_BYE = "Kurabiyeler fırından çıkınca bana bir tane sakla, ben laboratuvara kaçıyorum."
LIB_WALK = "fizik notlarını taşıyarak Oak Hill College kütüphanesine doğru yürüyor"
LAST_LOOK = "Hobbs Cafe'de fizik notlarını masaya açıp son kez gözden geçiriyor"
RUN_BYE = "Tamam Isabella, bu sefer gerçekten kaçıyorum. Müşterilerine bak."


class DepartureSurvivesAGoodbyeTest(Town):
    """#1: 13:24:20 Maria decided the library (movement/3026, (74,21)); her goodbye on the
    next step walked her up to Isabella at the counter (77,19) instead (3027-3031, north,
    the library path goes south); next to her the walk "could not get there" and 13:25
    "kurabiyelerin fırından çıkmasını bekliyor" kept her in the cafe. Again 13:47-13:48
    ("son kez gözden geçiriyor") and 14:00-14:02."""

    def scene(self, walk, tile, started, path=True):
        now = started + SEC
        maria = resident(MARIA, LIBRARY_TABLE, now, tile=tile)
        s = maria.scratch
        s.act_description, s.act_pronunciatio = walk, "🚶‍♀️📚"
        s.act_start_time, s.act_duration = started, 15
        isa = resident(ISA, COUNTER, now, tile=(77, 19))
        people = {MARIA: maria, ISA: isa}
        s.planned_path, s.act_path_set = [], False
        if path:
            with mock.patch("persona.persona.cli"):
                maria._resolve_location_to_tile(LIBRARY_TABLE, MAZE, people)
        return maria, people

    def test_the_goodbye_step_walks_on_to_the_library(self):
        maria, people = self.scene(LAB_WALK, (74, 21), at(13, 24) + 2 * SEC)
        self.assertEqual(sector(maria, maria.scratch.planned_path[-1]), "Oak Hill College",
                         "precondition: on the way to the library")
        maria._farewell_now = True
        response = StepResponse(continuing=True, social=SocialDecision(True, ISA, LAB_BYE))
        with mock.patch("persona.persona.cli"):
            maria._say_goodbye(response, MAZE, people, [(ISA, ("is", "x"), 3)])
        s = maria.scratch
        self.assertEqual(s.chat[-1][1], LAB_BYE, "the goodbye is said")
        self.assertTrue(s.planned_path, "she walks on")
        self.assertEqual(sector(maria, s.planned_path[-1]), "Oak Hill College",
                         "not up to Isabella at the counter")
        self.assertFalse(getattr(maria, "_walking_up", None))

    def test_a_decision_with_a_line_keeps_the_walk(self):
        maria, people = self.scene(LIB_WALK, (75, 22), at(13, 47) + 3 * SEC, path=False)
        decide(maria, decision(LAST_LOOK, "Hobbs Cafe", "cafe", "cafe customer seating",
                               line=RUN_BYE, target=ISA), people, [(ISA, ("is", "x"), 3)])
        s = maria.scratch
        self.assertEqual(s.act_description, LIB_WALK)
        self.assertEqual(s.act_address, LIBRARY_TABLE)
        self.assertIn(RUN_BYE, [e[1] for e in s.chat or []], "the line is said")
        self.assertTrue(s.planned_path, "she walks on")
        self.assertEqual(sector(maria, s.planned_path[-1]), "Oak Hill College")

    def test_without_a_line_a_plain_decision_keeps_the_walk(self):
        maria, people = self.scene(LAB_WALK, (74, 20), at(13, 24) + 2 * SEC, path=False)
        decide(maria, decision("kurabiyelerin fırından çıkmasını bekliyor", "Hobbs Cafe",
                               "cafe", "cafe customer seating"), people)
        self.assertEqual(maria.scratch.act_description, LAB_WALK)

    def test_without_a_line_sitting_down_is_taken(self):
        maria, people = self.scene(LIB_WALK, (75, 22), at(13, 47) + 3 * SEC, path=False)
        sit = "kafede masaya oturup fizik notlarını son kez gözden geçiriyor"
        decide(maria, decision(sit, "Hobbs Cafe", "cafe", "cafe customer seating"), people)
        self.assertEqual(maria.scratch.act_description, sit)
        self.assertEqual(maria.scratch.act_address,
                         "the Ville:Hobbs Cafe:cafe:cafe customer seating")

    def test_staying_on_says_so(self):
        maria, people = self.scene(LIB_WALK, (75, 22), at(13, 47) + 3 * SEC, path=False)
        stay = "kütüphaneden vazgeçip kafede biraz daha kalıyor"
        decide(maria, decision(stay, "Hobbs Cafe", "cafe", "cafe customer seating"), people)
        self.assertEqual(maria.scratch.act_description, stay)

    def test_a_line_on_a_walk_within_the_building_is_taken(self):
        """Not a departure: a walk to the cafe's counter is not kept over a line."""
        maria, people = self.scene(LIB_WALK, (75, 22), at(13, 47) + 3 * SEC, path=False)
        maria.scratch.act_description = "tezgâha doğru yürüyor"
        maria.scratch.act_address = COUNTER
        decide(maria, decision(LAST_LOOK, "Hobbs Cafe", "cafe", "cafe customer seating",
                               line=RUN_BYE, target=ISA), people, [(ISA, ("is", "x"), 3)])
        self.assertEqual(maria.scratch.act_description, LAST_LOOK)


# --------------------------------------------------------------------------- hakem #3

DINNER_LINE = "Klaus, ben akşam yemeğimi yaptım, sen de tostundan sonra bir şey yiyor musun?"


def sync(server):
    with mock.patch.object(reverie.cli, "print_info"), \
            mock.patch.object(reverie.cli, "print_warning") as warn:
        server._synchronize_conversations()
    return [c.args[0] for c in warn.call_args_list]


class LineReachesWhereItWasSaidTest(Town):
    """#3: 18:38:50 Maria at (123,49) in the dorm kitchen spoke to Klaus at (121,45), same
    room, in sight; her walk-up's first step (122,49) is a common-room tile without sight
    of him and the line was dropped ("distance: 4 tiles - ignoring"), stored as a talk of
    one, and grieved at 18:39:30."""

    def pair(self, said_from=(123, 49), now_at=(122, 49)):
        now = at(18, 38) + 5 * SEC
        maria = resident(MARIA, DORM_KITCHEN, now, tile=said_from)
        klaus = resident(KLAUS, DORM_KITCHEN, now, tile=(121, 45))
        server = server_with(maria, klaus)
        server.maze, server.curr_time = MAZE, now
        server.personas_tile[MARIA] = now_at  # (after her move)
        talking(maria, KLAUS, [[MARIA, DINNER_LINE, KLAUS]])
        return server, maria, klaus

    def test_the_line_said_in_the_kitchen_reaches_him(self):
        server, maria, klaus = self.pair()
        self.assertEqual(sync(server), [])
        self.assertEqual(klaus.scratch.chatting_with, MARIA)
        self.assertIn(DINNER_LINE, [e[1] for e in klaus.scratch.chat])
        self.assertFalse(any("duymadı" in n for n in getattr(maria, "_notes", None) or []))
        group = server.active_conversations[maria.scratch.conversation_group_id]
        self.assertEqual(group.participants, {MARIA, KLAUS})

    def test_out_of_earshot_before_and_after_is_still_dropped(self):
        server, maria, klaus = self.pair(said_from=(122, 49))
        self.assertTrue(any("ignoring" in w for w in sync(server)))
        self.assertIsNone(klaus.scratch.chatting_with)


# --------------------------------------------------------------------------- hakem #4, #5

HEY = "Hey Klaus! Bugün fizik notlarıyla boğuştum, sen de mi kafede bir şeyler arıyorsun?"
COURAGE = ("Klaus'a ilk kez gerçekten konuşmaya cesaret edebildiğim için hem heyecanlıyım "
           "hem de biraz korkuyorum")
SILENCE = "Isabella hâlâ cevap vermedi; bu sessizlik beni biraz huzursuz ediyor."


def step(p, people, response, now):
    stub_world(p, [(n, ("is", "x"), 2) for n in people if n != p.name])
    client(p, response)
    p._should_skip_llm_call = lambda *a: None
    p.scratch.curr_time = now
    tiles = {n: q.scratch.curr_tile for n, q in people.items()}
    with quiet_body(), mock.patch("persona.persona.emotions.feel") as feel, \
            mock.patch("persona.persona.cli"):
        asyncio.run(p.move(MAZE, people, tiles, p.scratch.curr_tile, now))
    return [f for c in feel.call_args_list for f in (c.args[1] if len(c.args) > 1 else [])]


def after_talk(p, people):
    m = emotions.mind(p)
    with mock.patch.object(m, "feel", wraps=m.feel) as fed, \
            mock.patch.object(emotions, "cli") as cli:
        p.feel_after_talk(people)
    return fed.call_count, [str(c.args[0]) for c in cli.print_info.call_args_list]


class HeldLineIsUnsaidTest(Town):
    """#4: 11:28:20 Maria's "Hey Klaus!" was held (spoke over Isabella) and dropped the
    next step; the courage about it was filed in the step it was held."""

    def scene(self):
        now = at(11, 28) + 2 * SEC
        maria = resident(MARIA, "the Ville:Hobbs Cafe:cafe:cafe customer seating", now,
                         tile=(76, 22))
        maria.scratch.act_description = "notlarını toplayıp masasında Klaus'u bekliyor"
        klaus = resident(KLAUS, "the Ville:Hobbs Cafe:cafe:cafe customer seating", now,
                         tile=(77, 22))
        people = {MARIA: maria, KLAUS: klaus}
        fed = step(maria, people, StepResponse(
            continuing=True, social=SocialDecision(True, KLAUS, HEY),
            feelings=[item(event="courage", summary=COURAGE, target=KLAUS, valence=0.3)]), now)
        return maria, people, fed

    def test_a_feeling_about_the_line_waits_for_the_talk(self):
        maria, _, fed = self.scene()
        self.assertEqual(maria.scratch.chat[-1][1], HEY, "precondition: the line is said")
        self.assertEqual(fed, [], "not felt before the talk is synced")

    def test_held_line_courage_is_dropped(self):
        maria, people, _ = self.scene()
        maria._queued_lines = ("402b03e2", [[MARIA, HEY, KLAUS]])  # (_talked_over)
        count, logged = after_talk(maria, people)
        self.assertEqual(count, 0)
        self.assertTrue(any("not said yet" in x for x in logged), logged)

    def test_a_line_that_lands_is_felt(self):
        maria, people, _ = self.scene()
        self.assertEqual(after_talk(maria, people)[0], 1)
        self.assertEqual(after_talk(maria, people)[0], 0, "once")


class NoSilenceInTheStepOfTheAnswerTest(Town):
    """#5: 18:25:40 Klaus filed "Isabella hâlâ cevap vermedi" in the step her answer came
    (18:24:40 and 18:25:40 she answered); his feelings were read before her line."""

    def scene(self):
        now = at(18, 25) + 4 * SEC
        klaus = resident(KLAUS, "the Ville:Hobbs Cafe:cafe:cafe customer seating", now,
                         tile=(76, 22))
        klaus.scratch.act_description = "yemeğini bitirip kafede kahvesinin son yudumlarını içiyor"
        isa = resident(ISA, COUNTER, now, tile=(77, 20))
        people = {KLAUS: klaus, ISA: isa}
        fed = step(klaus, people, StepResponse(
            continuing=True, social=SocialDecision(False, None, None),
            feelings=[item(event="loneliness", summary=SILENCE, target=ISA, valence=-0.3)]), now)
        return klaus, isa, people, fed, now

    def test_her_answer_this_step_drops_it(self):
        klaus, isa, people, fed, now = self.scene()
        self.assertEqual(fed, [], "waits for the talk")
        isa._said_to = (now, {KLAUS})  # her line of the same step (_line)
        count, logged = after_talk(klaus, people)
        self.assertEqual(count, 0)
        self.assertTrue(any("answered" in x for x in logged), logged)

    def test_her_answer_30_s_ago_drops_it(self):
        klaus, isa, people, _, now = self.scene()
        isa._said_to = (now - 3 * SEC, {KLAUS})
        self.assertEqual(after_talk(klaus, people)[0], 0)

    def test_a_minute_of_silence_is_felt(self):
        klaus, isa, people, _, now = self.scene()
        isa._said_to = (now - 6 * SEC, {KLAUS})
        self.assertEqual(after_talk(klaus, people)[0], 1)

    def test_her_line_to_someone_else_is_no_answer(self):
        klaus, isa, people, _, now = self.scene()
        isa._said_to = (now, {MARIA})
        self.assertEqual(after_talk(klaus, people)[0], 1)

    def feel(self, summary, answered):
        klaus = resident(KLAUS, COUNTER, at(18, 25), tile=(76, 22))
        m = emotions.mind(klaus)
        with mock.patch.object(m, "feel", wraps=m.feel) as fed, \
                mock.patch.object(emotions, "cli"):
            emotions.feel(klaus, [item(event="loneliness", summary=summary, target=ISA)],
                          answered=answered)
        return fed.call_count

    def test_a_vague_answer_is_an_answer_felt(self):
        self.assertEqual(self.feel("Isabella partiye net bir cevap vermedi, boşa düştüm",
                                   {ISA}), 1)

    def test_other_feelings_about_her_count(self):
        self.assertEqual(self.feel("Isabella çok yorgun görünüyor", {ISA}), 1)

    def test_server_feels_after_the_sync(self):
        klaus, isa, people, _, now = self.scene()
        isa._said_to = (now, {KLAUS})
        server = server_with(klaus, isa)
        server.maze, server.curr_time = MAZE, now
        with mock.patch.object(emotions, "cli"):
            server._feel_after_talk()
        self.assertIsNone(getattr(klaus, "_feel_later", None))
