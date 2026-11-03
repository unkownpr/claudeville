"""Regression tests for run 23 (hakem-kosu23 new top 8 #2, #5, #6) and inceleme-b29 #1, #2,
#4, #5, #6, round B30b: a night in bed without a sleep word was never read (no dream, no
compaction); "X gelmedi" was dropped for anyone seen in the room; "X ile vakit geçiriyor"
outlived X; a notice board trip walked up to a stranger; a late trip walked into a
bedroom; walks re-asked on the way lost their place and sentence (Maria 10:41:50, Klaus
17:52:30); Maria passed Klaus at 17:59 without a word; Isabella was wounded by "Kahve yok".
The sentences and the tiles are the run's own (kosu23.log, movement/2051, 4635, 4680,
feelings.log 25, 26, 39). No real Claude calls."""

import asyncio
import datetime
from unittest import mock

from maze import Maze
from persona import emotions, needs
from persona import persona as persona_mod
from persona.prompt_template.claude_structure import (
    ActionDecision,
    SocialDecision,
    StepResponse,
)
from tests.test_persona import make_persona
from tests.test_yasam_tur5 import item
from tests.test_yasam_tur9a import CAFE, ISA, KLAUS, MARIA
from tests.test_yasam_tur9b import at
from tests.test_yasam_tur14b import Town, resident
from tests.test_yasam_davranis import quiet_body

MAZE = Maze("the_ville")
SEC = datetime.timedelta(seconds=10)
DORM = "the Ville:Dorm for Oak Hill College"
MARIA_DESK = DORM + ":Maria Lopez's room:desk"
MARIA_BED = DORM + ":Maria Lopez's room:bed"
KLAUS_DESK = DORM + ":Klaus Mueller's room:desk"
COMMON_TABLE = DORM + ":common room:common room table"
LIBRARY_TABLE = "the Ville:Oak Hill College:library:library table"
PUB = "the Ville:The Rose and Crown Pub:pub:bar customer seating"
ISA_BED = "the Ville:Isabella Rodriguez's apartment:main room:bed"
# Maria's schedule in run 23 (bootstrap scratch.json): the pub slot is 17:48-19:34
MARIA_PLAN = [
    ["yatakta uyuyor", 536], ["yatakta uyanıp telefondan mesajlara bakıyor", 27],
    ["odasında kahvaltı yapıp fizik notlarını gözden geçiriyor", 26],
    ["Oak Hill College'da fizik dersine girip kuantum notlarını alıyor", 122],
    ["Hobbs Cafe'de öğle yemeği yiyor", 38], ["Hobbs Cafe'de fizik ödevini çözüyor", 106],
    ["odasında yayın hazırlığı yapıp üç saat oyun yayını yapıyor", 160],
    ["odasında akşam yemeği yiyor", 53],
    ["The Rose and Crown Pub'da Klaus'la bira içip fizik şakaları yapıyor", 106],
    ["odasında gece yayını yapıp oyun oynuyor", 160]]


def stub_world(p, nearby=()):
    p.perceive = lambda maze: []
    p._build_perception_strings = lambda maze, nodes: []
    p._get_nearby_personas = lambda maze, personas, tiles: list(nearby)
    p._build_accessible_locations = lambda maze: ({}, [], {}, {})


def client(p, response):
    calls = []

    async def step(**kwargs):
        calls.append(kwargs)
        return response

    p.unified_client = mock.Mock(step=step, compact_for_sleep=mock.AsyncMock())
    return calls


def run_move(p, people, now, skip=True):
    """One move(); skip=True stubs the skip logic out (the LLM is asked)."""
    if skip:
        p._should_skip_llm_call = lambda *a: None
    tiles = {n: q.scratch.curr_tile for n, q in people.items()}
    if skip:
        p.scratch.curr_time = now  # (move() sets it; a new day needs yesterday's)
    with quiet_body(), mock.patch("persona.persona.emotions.feel"), \
            mock.patch("persona.persona.cli"):
        return asyncio.run(p.move(MAZE, people, tiles, p.scratch.curr_tile, now))


def decision(description, sector, arena, obj, minutes=5, emoji="📚", line=None, target=None):
    return StepResponse(
        continuing=False,
        action=ActionDecision(description=description, duration_minutes=minutes,
                              sector=sector, arena=arena, game_object=obj, emoji=emoji,
                              event=("x", "is", "x")),
        social=SocialDecision(bool(line), target, line))


# --------------------------------------------------------------------------- inceleme #1

class NightInBedIsReadTest(Town):
    """#1: run 23 Isabella 21:44 "yatağa uzanıyor, yarın için dinlenmeye çalışıyor": asleep
    (is_asleep) but not the night (is_night_sleep: no sleep word, under 180 min); at
    midnight _sleep_till_wake_up slept her on without a step call and nothing compacted."""

    CAPTION = "yatağa uzanıyor, yarın için dinlenmeye çalışıyor"

    def test_midnight_sleep_on_dreams_and_compacts(self):
        isa = resident(ISA, ISA_BED, at(21, 44), tile=(73, 14))
        s = isa.scratch
        s.act_description, s.act_start_time, s.act_duration = self.CAPTION, at(21, 44), 120
        s.living_area = "the Ville:Isabella Rodriguez's apartment:main room"
        s.curr_time = at(23, 59) + 5 * SEC
        self.assertTrue(needs.is_asleep(s), "precondition: in bed resting = asleep")
        self.assertFalse(needs.is_night_sleep(s, self.CAPTION, 120), "precondition")
        stub_world(isa)
        isa._handle_new_day = mock.AsyncMock()
        calls = client(isa, StepResponse(continuing=True))
        midnight = at(0, 0) + datetime.timedelta(days=1)
        with mock.patch.object(needs, "update"):
            run_move(isa, {ISA: isa}, midnight, skip=False)
        self.assertEqual(calls, [], "sleeping on was not asked")
        self.assertEqual(s.act_description, "yatakta uyuyor")
        isa.unified_client.compact_for_sleep.assert_awaited_once()


# --------------------------------------------------------------------------- inceleme #2, #4

class WaitStepper(Town):
    def pair(self, caption, isa_tile=(124, 55), when=None):
        when = when or at(20, 28)
        maria = resident(MARIA, MARIA_DESK, when, tile=(125, 54))
        isa = resident(ISA, MARIA_DESK, when, tile=isa_tile)
        maria.scratch.act_description = caption
        return maria, isa

    def step(self, maria, isa, when):
        stub_world(maria, [(ISA, ("is", "x"), 1)])
        client(maria, StepResponse(continuing=True))
        run_move(maria, {MARIA: maria, ISA: isa}, when)


class NoShowAfterOtherVisitTest(WaitStepper):
    """#2: someone in the room for another reason is no "came after all": only the end of
    a wait for them is (the 29b case stays dropped)."""

    def feel_no_show(self, maria, when):
        m = emotions.mind(maria)
        sad = item(event="disappointment", target=ISA,
                   summary="Isabella gelmedi, yirmi dakika boşa gitti")
        maria.scratch.curr_time = when
        with mock.patch.object(m, "feel", wraps=m.feel) as fed, \
                mock.patch.object(emotions, "cli"):
            emotions.feel(maria, [sad])
        return fed.call_count

    def test_seen_in_the_room_without_a_wait_is_still_a_no_show(self):
        maria, isa = self.pair("bilgisayarında yayın yapıyor", when=at(14, 40))
        self.step(maria, isa, at(14, 40))  # Isabella in the room at 14:40, no wait
        isa.scratch.curr_tile = (116, 45)  # gone again
        maria.scratch.act_description = "ortak odada Isabella'yı bekliyor"
        self.step(maria, isa, at(15, 0))
        self.assertEqual(self.feel_no_show(maria, at(15, 30)), 1,
                         "a true no-show dropped as 'came, in the room at 14:40'")

    def test_the_wait_that_ended_is_still_dropped(self):
        maria, isa = self.pair("bilgisayarında oyun oynuyor, Isabella'nın gelmesini bekliyor")
        self.step(maria, isa, at(20, 28))
        self.assertEqual(self.feel_no_show(maria, at(20, 41)), 0)


class CompanyCaptionEndsTest(WaitStepper):
    """#4: a wait-only caption became "Isabella ile vakit geçiriyor" and stayed after she
    walked out; it ends when she leaves the room (the next step asks)."""

    def test_company_caption_ends_when_she_leaves(self):
        maria, isa = self.pair("Isabella'yı bekliyor")
        maria.scratch.act_start_time, maria.scratch.act_duration = at(20, 10), 60
        self.step(maria, isa, at(20, 28))
        self.assertEqual(maria.scratch.act_description, "Isabella ile vakit geçiriyor")
        self.step(maria, isa, at(20, 30))
        self.assertTrue(maria._action_still_in_progress(), "she is still here")
        isa.scratch.curr_tile = (116, 45)
        self.step(maria, isa, at(20, 33))
        self.assertFalse(maria._action_still_in_progress(), "kept with nobody there")

    def test_a_caption_with_its_own_verb_is_left_alone(self):
        maria, isa = self.pair("bilgisayarında oyun oynuyor, Isabella'nın gelmesini bekliyor")
        maria.scratch.act_start_time, maria.scratch.act_duration = at(20, 10), 60
        self.step(maria, isa, at(20, 28))
        isa.scratch.curr_tile = (116, 45)
        self.step(maria, isa, at(20, 33))
        self.assertEqual(maria.scratch.act_description, "bilgisayarında oyun oynuyor")
        self.assertTrue(maria._action_still_in_progress())


# --------------------------------------------------------------------------- inceleme #5, #6

class TripArrival(Town):
    def arrive(self, caption, when=None, maria_address=MARIA_DESK,
               maria_caption="yayın yapıyor"):
        when = when or at(15, 12)
        isa = resident(ISA, COMMON_TABLE, when, tile=(119, 48))
        s = isa.scratch
        s.act_description, s.act_start_time, s.act_duration = caption, when - 12 * 6 * SEC, 30
        s.act_path_set, s.planned_path = False, []
        maria = resident(MARIA, maria_address, when, tile=(125, 54))
        maria.scratch.act_description = maria_caption
        people = {ISA: isa, MARIA: maria}
        isa._in_room, isa._in_building = [], [MARIA]
        with quiet_body(), mock.patch("persona.persona.cli"):
            isa._should_skip_llm_call(False, [], [], MAZE, people)
        return isa


class NoticeBoardIsNoPeopleTest(TripArrival):
    """#5: "duyuru panosuna ... ilan asıyor" is a board, not a person."""

    def test_notice_board_trip_does_not_walk_up(self):
        isa = self.arrive("yurda gidip duyuru panosuna parti ilanı asıyor")
        self.assertIsNone(getattr(isa, "_approaching", None))

    def test_poster_for_the_party_does_not_walk_up(self):
        isa = self.arrive("partiyi duyurmak için yurdun panosuna afiş asıyor")
        self.assertIsNone(getattr(isa, "_approaching", None))

    def test_announcing_to_people_still_does(self):
        isa = self.arrive("partiyi duyurmak amacıyla yurda, ortak odaya gidiyor")
        self.assertEqual(isa._approaching, MARIA)

    def test_regex_forms(self):
        people = persona_mod.PEOPLE_PURPOSE_RE
        for text in ("partiyi duyurmak için", "partiyi duyuruyor", "partiyi duyurup",
                     "yarınki partiye davet etmek için", "Maria'ya haber vermek için"):
            self.assertTrue(people.search(text), text)
        for text in ("duyuru panosuna", "kafenin duyurusunu okuyor", "duyuruyu okuyor",
                     "duyurulara bakıyor"):
            self.assertFalse(people.search(text), text)


class LateVisitTest(TripArrival):
    """#6: no walk into someone's bedroom late, or up to someone in bed."""

    TRIP = "Maria'yı partiye davet etmek için yurda gidiyor"

    def test_no_walk_up_late_in_the_evening(self):
        isa = self.arrive(self.TRIP, when=at(22, 30), maria_caption="masasında kitap okuyor")
        self.assertIsNone(getattr(isa, "_approaching", None))

    def test_no_walk_up_to_someone_reading_in_bed(self):
        isa = self.arrive(self.TRIP, when=at(15, 12), maria_address=MARIA_BED,
                          maria_caption="yatakta kitap okuyor")
        self.assertIsNone(getattr(isa, "_approaching", None))

    def test_afternoon_visit_still_walks_up(self):
        isa = self.arrive(self.TRIP, when=at(15, 12))
        self.assertEqual(isa._approaching, MARIA)


# --------------------------------------------------------------------------- hakem #2

MARIA_WALK = ("kütüphaneden çıkıp fizik ödevini Hobbs Cafe'de yapmak için yürüyor, "
              "sessizlik onu rahatsız ediyor")
MARIA_BACK = "kütüphane masasında kitaplarını toplayıp hâlâ oturduğuna kendine kızıyor"
KLAUS_WALK = "kitabını kapatıp yurda dönüyor, annesini aramadan önce odasına gidiyor"
KLAUS_SIT = "kafede masasına dönüp kitabını eline alıyor, annesini aramadan önce bir süre bekliyor"


class WalkKeepsItsSentenceTest(Town):
    """#2: a walk re-asked on the way keeps its destination and its sentence unless the
    new decision goes somewhere else itself."""

    def maria(self):
        """10:41:50, movement/2051: still in the library at (118,23), the 15-min walk to
        the cafe (10:26:50) run out; asked, she answers with the library table."""
        maria = resident(MARIA, CAFE, at(10, 41), tile=(118, 23))
        s = maria.scratch
        s.curr_time = at(10, 41) + 5 * SEC
        s.act_description, s.act_pronunciatio = MARIA_WALK, "🚶‍♀️☕"
        s.act_start_time, s.act_duration = at(10, 26) + 5 * SEC, 15
        s.planned_path, s.act_path_set = [], False
        return maria

    def decide(self, p, response):
        with mock.patch("persona.persona.cli"):
            return p._process_step_response(response, MAZE, {p.name: p}, [])

    def test_maria_walk_out_of_the_library_goes_on(self):
        maria = self.maria()
        tile, _, desc = self.decide(maria, decision(
            MARIA_BACK, "Oak Hill College", "library", "library table"))
        s = maria.scratch
        self.assertEqual(s.act_description, MARIA_WALK)
        self.assertEqual(s.act_address, CAFE)
        self.assertTrue(s.planned_path, "she walks on")
        self.assertEqual(maria._room(MAZE, s.planned_path[-1])[1], "Hobbs Cafe")
        self.assertTrue(desc.startswith(MARIA_WALK), desc)

    def test_a_decision_going_elsewhere_is_taken(self):
        maria = self.maria()
        self.decide(maria, decision("kafeden vazgeçip parka yürüyor", "Johnson Park",
                                    "park", "park garden"))
        self.assertEqual(maria.scratch.act_description, "kafeden vazgeçip parka yürüyor")

    def test_a_decision_in_the_destination_room_is_taken(self):
        maria = self.maria()
        maria.scratch.curr_tile = (76, 25)  # in the cafe already, not yet at the table
        self.decide(maria, decision("tezgâha gidip kahve sipariş ediyor", "Hobbs Cafe",
                                    "cafe", "behind the cafe counter"))
        self.assertEqual(maria.scratch.act_description, "tezgâha gidip kahve sipariş ediyor")

    def test_the_toilet_is_taken(self):
        maria = self.maria()
        self.decide(maria, decision("kütüphanenin tuvaletine gidiyor", "Oak Hill College",
                                    "library", "library table"))
        self.assertNotEqual(maria.scratch.act_description, MARIA_WALK)

    def test_a_line_keeps_the_walk_out_of_the_building(self):
        # Was "a line is taken"; a line on a walk out of the building is said on the way
        # (run 26, 13:24-14:02, hakem-kosu26 #1; tests.test_yasam_tur33b)
        maria = self.maria()
        self.decide(maria, decision(MARIA_BACK, "Oak Hill College", "library", "library table",
                                    line="Klaus, sen de gelsene.", target=KLAUS))
        self.assertEqual(maria.scratch.act_description, MARIA_WALK)

    def test_a_walk_that_could_not_get_there_is_not_kept(self):
        maria = self.maria()
        s = maria.scratch
        s.act_start_time = s.curr_time - 6 * SEC  # still in progress, no path left
        with mock.patch("persona.persona.cli"):
            self.assertTrue(maria._walk_is_over(MAZE))
        self.assertIn("could not get", maria._arrival_context)
        self.decide(maria, decision(MARIA_BACK, "Oak Hill College", "library", "library table"))
        self.assertEqual(s.act_description, MARIA_BACK)

    def test_klaus_departure_keeps_its_sentence(self):
        """17:51:30 "yurda dönüyor" said goodbye at (75,22); Isabella's "Görüşürüz" asked
        again at 17:52:30 at (76,19): "kafede masasına dönüp ..." with the dorm address,
        16 minutes walked home captioned seated in the cafe."""
        klaus = resident(KLAUS, KLAUS_DESK, at(17, 52), tile=(76, 19))
        s = klaus.scratch
        started = at(17, 51) + 3 * SEC
        s.curr_time = at(17, 52) + 3 * SEC
        s.act_description, s.act_pronunciatio = KLAUS_WALK, "🚶"
        s.act_start_time, s.act_duration = started, 10
        s.planned_path, s.act_path_set = [], False
        klaus._departure = (KLAUS_DESK, started, klaus._room(MAZE, (75, 22)), started)
        self.decide(klaus, decision(KLAUS_SIT, "Hobbs Cafe", "cafe", "cafe customer seating",
                                    minutes=20, emoji="📖"))
        self.assertEqual(s.act_address, KLAUS_DESK)
        self.assertEqual(s.act_description, KLAUS_WALK, "address and caption disagree")
        self.assertEqual(s.act_pronunciatio, "🚶")


# --------------------------------------------------------------------------- hakem #5

PUB_WALK = "Rose and Crown Pub'a gidiyor, Klaus gelmezse yalnız oturacak"


class NamedPasserByTest(Town):
    """#5: 17:59 Maria (98,39) walking to the pub slot "Klaus'la", Klaus (103,32) walking
    home: "Maria has initiative", (continuing), not a word."""

    def scene(self, caption=PUB_WALK, plan=MARIA_PLAN, klaus_address=KLAUS_DESK,
              klaus_caption=KLAUS_WALK):
        now = at(17, 59)
        maria = resident(MARIA, PUB, now, tile=(98, 39))
        s = maria.scratch
        s.act_description, s.act_pronunciatio = caption, "🍺"
        s.act_start_time, s.act_duration = at(17, 51) + 6 * SEC, 15
        s.planned_path, s.act_path_set = [], False  # stopped by the encounter
        s.f_daily_schedule = [list(x) for x in plan]
        klaus = resident(KLAUS, klaus_address, now, tile=(103, 32))
        klaus.scratch.act_description = klaus_caption
        stub_world(maria, [(KLAUS, ("is", "walking"), 7)])
        client(maria, StepResponse(continuing=True))
        return maria, {MARIA: maria, KLAUS: klaus}

    def test_she_walks_over_to_him_once(self):
        maria, people = self.scene()
        run_move(maria, people, at(17, 59))
        self.assertEqual(maria._approaching, KLAUS)
        self.assertTrue(maria.scratch.planned_path)
        end = maria.scratch.planned_path[-1]
        self.assertLessEqual(max(abs(end[0] - 103), abs(end[1] - 32)), 1)
        maria._approaching, maria.scratch.planned_path = None, []
        run_move(maria, people, at(17, 59) + SEC)
        self.assertIsNone(maria._approaching, "once per walk")

    def test_the_slot_alone_names_him(self):
        maria, people = self.scene(caption="Rose and Crown Pub'a gidiyor")
        run_move(maria, people, at(17, 59))
        self.assertEqual(maria._approaching, KLAUS)

    def test_nobody_named_no_walk(self):
        maria, people = self.scene(caption="Rose and Crown Pub'a gidiyor",
                                   plan=[["odasında oyun oynuyor", 1440]])
        run_move(maria, people, at(17, 59))
        self.assertIsNone(getattr(maria, "_approaching", None))

    def test_not_to_him_in_the_toilet(self):
        maria, people = self.scene(klaus_address=DORM + ":man's bathroom:toilet",
                                   klaus_caption="tuvalete gidiyor")
        run_move(maria, people, at(17, 59))
        self.assertIsNone(getattr(maria, "_approaching", None))

    def test_not_on_her_own_toilet_trip(self):
        maria, people = self.scene(caption="Klaus'u görmeden önce tuvalete gidiyor")
        maria.scratch.act_address = DORM + ":woman's bathroom:toilet"
        run_move(maria, people, at(17, 59))
        self.assertIsNone(getattr(maria, "_approaching", None))


# --------------------------------------------------------------------------- hakem #6

class PoliteNoIsNoWoundTest(Town):
    """#6: four of Isabella's 19 feelings were Klaus declining coffee, a cookie or the
    party; a polite no to the owner is service. A rude one still hurts."""

    def owner(self):
        isa = make_persona(ISA)
        isa.scratch.job = {"owns": ["Hobbs Cafe"]}
        isa.scratch.act_address = CAFE  # only in her place (inceleme-b30 #6)
        return isa

    def felt(self, p, heard_at, line, felt_at, event, summary, speaker=KLAUS, target=KLAUS):
        p.scratch.curr_time = heard_at
        emotions.hear(p, [(speaker, line)])
        p.scratch.curr_time = felt_at
        m = emotions.mind(p)
        with mock.patch.object(m, "feel", wraps=m.feel) as fed, \
                mock.patch.object(emotions, "cli") as cli:
            emotions.feel(p, [item(event=event, summary=summary, target=target)])
        return fed.call_count, [str(c.args[0]) for c in cli.print_info.call_args_list]

    def test_run_23_declines_are_dropped_with_a_log(self):
        # feelings.log 26, 39 and the lines before them. Feeling 25 (the party, "Pub'a
        # gelip gelmeyeceğime bu akşam bakarım") is no service: it counts now
        # (inceleme-b30 #6, tests/test_yasam_tur31b.PoliteNoOnlyToServiceTest)
        cases = [
            (at(12, 35), "Kahve yok, Isabella. Bugün zaten fazla kafein aldım, sen de bana "
             "öğütleme artık.", at(12, 35) + 5 * SEC, "rebuff",
             "Klaus kahvemi reddetti; yardım etmek istemem karşılıksız kaldı"),
            (at(16, 46), "Kurabiye yok, akşam yemeğine yer bırakayım. Ama suyun için "
             "teşekkürler.", at(16, 50) + 3 * SEC, "disappointment",
             "Klaus kurabiyeyi geri çevirince ikram edip kabul görmemek küçük bir sızı"),
        ]
        for heard_at, line, felt_at, event, summary in cases:
            count, logged = self.felt(self.owner(), heard_at, line, felt_at, event, summary)
            self.assertEqual(count, 0, (event, line))
            self.assertTrue(any("polite no" in x for x in logged), logged)

    def test_a_rude_no_still_hurts(self):
        count, _ = self.felt(self.owner(), at(12, 35), "Kahve yok dedim, rahat bırak beni.",
                             at(12, 35) + 5 * SEC, "rebuff", "Klaus beni tersledi")
        self.assertEqual(count, 1)

    def test_not_the_owner(self):
        maria = make_persona(MARIA)
        count, _ = self.felt(maria, at(12, 34), "Pub'a gelip gelmeyeceğime bu akşam bakarım.",
                             at(12, 39), "rejection", "pub teklifime net bir cevap vermemesi")
        self.assertEqual(count, 1, "Maria's 12:39 rejection is earned")

    def test_long_after_the_no_it_counts(self):
        count, _ = self.felt(self.owner(), at(12, 35), "Kahve yok, Isabella.",
                             at(13, 30), "rejection", "Klaus bugün hiç konuşmadı")
        self.assertEqual(count, 1)

    def test_other_feelings_about_him_count(self):
        count, _ = self.felt(self.owner(), at(12, 35), "Kahve yok, Isabella.",
                             at(12, 35) + 5 * SEC, "worry", "Klaus çok yorgun görünüyor")
        self.assertEqual(count, 1)
