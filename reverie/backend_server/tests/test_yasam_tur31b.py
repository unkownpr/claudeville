"""Regression tests for run 24 (hakem-kosu24 new top 8 #2, #3, #4, #6) and inceleme-b30
#3, #5, #6, #7, #8, round B31b: a kept walk walked Maria past Klaus she meant to sit with;
the walk over to someone named on the way went into bedrooms, late and through walls;
Isabella's real hurt at a declined party was dropped as "a polite no"; the first midnight
dreamt on an empty session; invited to Maria's room Klaus waited on the common room sofa
(21:43-21:53); Maria felt "davet ettim" 40 s before the invitation (21:25:50); the toilet
detour at 16:32 ("yurda varıp kafenin banyosuna") swallowed Klaus's walk home; the exit
"tuvaletten çıkıp tezgah arkasına dönüyor" lasted 20 minutes; Klaus's "bakarım" was no
answer. Tiles and sentences are the run's own (kosu24.log, movement/4152-4208, feelings.log
32). No real Claude calls."""

import asyncio
import datetime
from unittest import mock

from persona import emotions, needs
from persona import persona as persona_mod
from persona.prompt_template.claude_structure import SocialDecision, StepResponse
from tests.test_persona import make_persona
from tests.test_yasam_davranis import quiet_body
from tests.test_yasam_tur5 import item
from tests.test_yasam_tur9a import CAFE, COUNTER, ISA, KLAUS, MARIA
from tests.test_yasam_tur9b import at
from tests.test_yasam_tur14b import Town, resident
from tests.test_yasam_tur30b import (
    COMMON_TABLE,
    DORM,
    KLAUS_DESK,
    KLAUS_WALK,
    KLAUS_SIT,
    MARIA_BED,
    MARIA_DESK,
    MARIA_PLAN,
    MARIA_WALK,
    MAZE,
    PUB,
    PUB_WALK,
    client,
    decision,
    run_move,
    stub_world,
)

SEC = datetime.timedelta(seconds=10)
MIN = datetime.timedelta(minutes=1)
HALLWAY = "the Ville:Oak Hill College:hallway:None"
CAFE_WC = "the Ville:Hobbs Cafe:cafe bathroom:toilet"
KLAUS_BED = DORM + ":Klaus Mueller's room:bed"
COMMON_SOFA = DORM + ":common room:common room sofa"
# Klaus's spatial memory in run 24 (bootstrap spatial_memory.json), the toilets and the rest
TOWN = {"the Ville": {
    "Hobbs Cafe": {"cafe": ["cafe customer seating", "behind the cafe counter"],
                   "cafe bathroom": ["toilet"]},
    "Dorm for Oak Hill College": {
        "woman's bathroom": ["toilet", "shower", "bathroom sink"],
        "man's bathroom": ["shower", "bathroom sink", "toilet"],
        "east bathroom": ["toilet"], "common room": ["common room sofa", "common room table"],
        "Klaus Mueller's room": ["bed", "desk"], "Maria Lopez's room": ["bed", "desk"]},
    "Oak Hill College": {"library": ["library table"], "hallway": []},
    "Johnson Park": {"park": ["bench"]},
}}


def decide(p, response, people, nearby=()):
    with mock.patch("persona.persona.cli"):
        return p._process_step_response(response, MAZE, people, list(nearby))


# --------------------------------------------------------------------------- inceleme #3, #8

class KeptWalkGivesWayTest(Town):
    """#3: the walk out of the library is not kept over a decision to go to Klaus, in
    sight 6 tiles away: the stop was for him (_appointment_passing_by / _unasked_passing_by)."""

    def scene(self):
        maria = resident(MARIA, CAFE, at(10, 41), tile=(118, 23))
        s = maria.scratch
        s.curr_time = at(10, 41) + 5 * SEC
        s.act_description, s.act_pronunciatio = MARIA_WALK, "🚶‍♀️☕"
        s.act_start_time, s.act_duration = at(10, 36), 15
        s.planned_path, s.act_path_set = [], False
        klaus = resident(KLAUS, "the Ville:Oak Hill College:library:library table",
                         at(10, 41), tile=(124, 22))
        klaus.scratch.act_description = "kütüphane masasında makalesini okuyor"
        return maria, {MARIA: maria, KLAUS: klaus}

    def test_a_decision_to_go_to_him_is_taken(self):
        maria, people = self.scene()
        sit = "Klaus'un masasına gidip yanına oturuyor"
        decide(maria, decision(sit, "Oak Hill College", "library", "library table"), people,
               [(KLAUS, ("is", "reading"), 6)])
        self.assertEqual(maria.scratch.act_description, sit)
        self.assertEqual(maria._approaching, KLAUS)

    def test_without_him_in_sight_the_walk_is_kept(self):
        maria, people = self.scene()
        decide(maria, decision("Klaus'un masasına gidip yanına oturuyor", "Oak Hill College",
                               "library", "library table"), people, [])
        self.assertEqual(maria.scratch.act_description, MARIA_WALK)


class DepartureThatFailedTest(Town):
    """#8: a departure that could not get there is not walked again."""

    def test_failed_departure_takes_the_decision(self):
        klaus = resident(KLAUS, KLAUS_DESK, at(17, 52), tile=(76, 19))
        s = klaus.scratch
        started = at(17, 51) + 3 * SEC
        s.curr_time = at(17, 52) + 3 * SEC
        s.act_description, s.act_pronunciatio = KLAUS_WALK, "🚶"
        s.act_start_time, s.act_duration = started, 10
        s.planned_path, s.act_path_set = [], False
        klaus._departure = (KLAUS_DESK, started, klaus._room(MAZE, (75, 22)), started)
        klaus._walk_failed = started
        decide(klaus, decision(KLAUS_SIT, "Hobbs Cafe", "cafe", "cafe customer seating",
                               minutes=20, emoji="📖"), {KLAUS: klaus})
        self.assertEqual(s.act_description, KLAUS_SIT)
        self.assertNotEqual(s.act_address, KLAUS_DESK)


# --------------------------------------------------------------------------- inceleme #5

class GreetOnTheWayGuardsTest(Town):
    """#5: the walk over to someone named on the way keeps _visit_on_arrival's guards."""

    def scene(self, now=None, tile=(98, 39), klaus_tile=(103, 32), klaus_address=KLAUS_DESK,
              klaus_caption=KLAUS_WALK):
        now = now or at(17, 59)
        maria = resident(MARIA, PUB, now, tile=tile)
        s = maria.scratch
        s.act_description, s.act_pronunciatio = PUB_WALK, "🍺"
        s.act_start_time, s.act_duration = now - 8 * MIN, 15
        s.planned_path, s.act_path_set = [], False
        s.f_daily_schedule = [list(x) for x in MARIA_PLAN]
        klaus = resident(KLAUS, klaus_address, now, tile=klaus_tile)
        klaus.scratch.act_description = klaus_caption
        stub_world(maria, [(KLAUS, ("is", "x"), 7)])
        client(maria, StepResponse(continuing=True))
        return maria, {MARIA: maria, KLAUS: klaus}

    def test_not_late(self):
        maria, people = self.scene(now=at(21, 40))
        run_move(maria, people, at(21, 40))
        self.assertIsNone(getattr(maria, "_approaching", None))

    def test_late_when_he_invited_her(self):
        maria, people = self.scene(now=at(21, 40))
        maria.scratch.invited_by = {KLAUS: {"at": at(21, 0), "line": "Gelir misin?",
                                            "reply": "Gelirim."}}
        run_move(maria, people, at(21, 40))
        self.assertEqual(maria._approaching, KLAUS)

    def test_not_to_him_in_bed(self):
        maria, people = self.scene(klaus_address=KLAUS_BED, klaus_caption="yatakta kitap okuyor")
        run_move(maria, people, at(17, 59))
        self.assertIsNone(getattr(maria, "_approaching", None))

    def test_not_through_the_dorm_wall(self):
        """Maria in the street, Klaus in the common room 3 tiles behind the wall."""
        maria, people = self.scene(tile=(116, 45), klaus_tile=(119, 48),
                                   klaus_address=COMMON_TABLE,
                                   klaus_caption="ortak odada kitap okuyor")
        run_move(maria, people, at(17, 59))
        self.assertIsNone(getattr(maria, "_approaching", None))

    def test_in_the_street_still_walks_over(self):
        maria, people = self.scene()
        run_move(maria, people, at(17, 59))
        self.assertEqual(maria._approaching, KLAUS)


# --------------------------------------------------------------------------- inceleme #6

class PoliteNoOnlyToServiceTest(Town):
    """#6: only a polite no to the owner's own offer in her place is service; a declined
    party or pub, or a no anywhere else, still hurts."""

    def owner(self, address=CAFE):
        isa = make_persona(ISA)
        isa.scratch.job = {"owns": ["Hobbs Cafe"]}
        isa.scratch.act_address = address
        return isa

    def felt(self, p, line, event="disappointment", summary="Klaus teklifimi geri çevirdi"):
        p.scratch.curr_time = at(20, 0)
        emotions.hear(p, [(KLAUS, line)])
        p.scratch.curr_time = at(20, 0) + 3 * SEC
        m = emotions.mind(p)
        with mock.patch.object(m, "feel", wraps=m.feel) as fed, \
                mock.patch.object(emotions, "cli"):
            emotions.feel(p, [item(event=event, summary=summary, target=KLAUS)])
        return fed.call_count

    def test_declined_party_or_plan_still_hurts(self):
        for line in ("Partiye gelemem, bakarım.",
                     "Hayır, teşekkürler, bu akşam başka planım var.",
                     "Isabella, yarın için düşüneceğim dedim, o kadar. Pub'a gelip "
                     "gelmeyeceğime bu akşam bakarım."):
            self.assertEqual(self.felt(self.owner(), line), 1, line)

    def test_a_no_away_from_her_place_still_hurts(self):
        self.assertEqual(self.felt(self.owner(PUB), "Yok, teşekkürler."), 1)

    def test_her_coffee_called_bad_still_hurts(self):
        self.assertEqual(self.felt(self.owner(), "Kahven berbat olmuş, yok teşekkürler."), 1)

    def test_a_declined_coffee_at_the_counter_is_dropped(self):
        self.assertEqual(self.felt(self.owner(), "Kahve yok, teşekkürler."), 0)


# --------------------------------------------------------------------------- inceleme #7

class FirstMidnightDoesNotDreamTest(Town):
    """#7: a fresh run starts at 00:00, everyone sleeps on unasked; nothing was lived."""

    def test_first_day_sleep_on_does_not_compact(self):
        klaus = resident(KLAUS, KLAUS_BED, at(0, 0), tile=(126, 46))
        s = klaus.scratch
        s.curr_time, s.act_description, s.act_address = None, None, None
        s.living_area = DORM + ":Klaus Mueller's room"
        stub_world(klaus)
        klaus._handle_new_day = mock.AsyncMock()
        calls = client(klaus, StepResponse(continuing=True))
        run_move(klaus, {KLAUS: klaus}, at(0, 0), skip=False)
        self.assertEqual(calls, [])
        self.assertEqual(s.act_description, "yatakta uyuyor")
        klaus.unified_client.compact_for_sleep.assert_not_awaited()


# --------------------------------------------------------------------------- hakem #2

WAIT_SOFA = "Ortak odadaki kanepeye oturup Maria'yı bekliyor"
NEXT_TO = "Ortak odaya geçip Maria'nın yanında fizik videosunu izlemeye hazırlanıyor"


class CompanyInTheBuildingTest(Town):
    """#2: 21:40-21:53 Klaus, invited to Maria's room, sat in the common room "Maria'yı
    bekliyor" with her at her desk two doors away."""

    def scene(self, now=None, invited=True, maria_address=MARIA_DESK,
              maria_caption="bilgisayarında fizik videosu açıyor"):
        now = now or at(21, 43)
        klaus = resident(KLAUS, COMMON_TABLE, now, tile=(119, 48))
        klaus.scratch.act_description = "ortak odaya geçiyor"
        maria = resident(MARIA, maria_address, now, tile=(125, 54))
        maria.scratch.act_description = maria_caption
        if invited:
            klaus.scratch.invited_by = {MARIA: {
                "at": at(21, 26), "line": "Klaus, bu gece fizik videosu izleyeceğim. Gelmek "
                "ister misin?", "reply": "Bir lokma yiyip gelirim."}}
        klaus._in_room, klaus._in_building = [], [MARIA]
        return klaus, {KLAUS: klaus, MARIA: maria}

    def test_the_wait_walks_to_her(self):
        klaus, people = self.scene()
        decide(klaus, decision(WAIT_SOFA, "Dorm for Oak Hill College", "common room",
                               "common room sofa", minutes=10), people)
        self.assertEqual(klaus._approaching, MARIA)
        self.assertTrue(klaus.scratch.planned_path)

    def test_next_to_her_walks_to_her(self):
        klaus, people = self.scene(now=at(21, 40))
        decide(klaus, decision(NEXT_TO, "Dorm for Oak Hill College", "common room",
                               "common room sofa"), people)
        self.assertEqual(klaus._approaching, MARIA)

    def test_uninvited_not_late(self):
        klaus, people = self.scene(invited=False)
        decide(klaus, decision(WAIT_SOFA, "Dorm for Oak Hill College", "common room",
                               "common room sofa"), people)
        self.assertIsNone(getattr(klaus, "_approaching", None))

    def test_uninvited_in_the_afternoon_walks(self):
        klaus, people = self.scene(now=at(15, 0), invited=False)
        decide(klaus, decision(WAIT_SOFA, "Dorm for Oak Hill College", "common room",
                               "common room sofa"), people)
        self.assertEqual(klaus._approaching, MARIA)

    def test_uninvited_not_to_her_in_bed(self):
        klaus, people = self.scene(now=at(15, 0), invited=False, maria_address=MARIA_BED,
                                   maria_caption="yatakta kitap okuyor")
        decide(klaus, decision(WAIT_SOFA, "Dorm for Oak Hill College", "common room",
                               "common room sofa"), people)
        self.assertIsNone(getattr(klaus, "_approaching", None))

    def test_arrival_with_her_named_walks_on(self):
        """The same by _visit_on_arrival: the walk to the common room "Maria'nın yanında"
        ends there at 21:41, invited: on to her room."""
        klaus, people = self.scene(now=at(21, 41))
        s = klaus.scratch
        s.act_description, s.act_start_time, s.act_duration = NEXT_TO, at(21, 40), 20
        s.planned_path, s.act_path_set = [], False
        with quiet_body(), mock.patch("persona.persona.cli"):
            klaus._should_skip_llm_call(False, [], [], MAZE, people)
        self.assertEqual(klaus._approaching, MARIA)


# --------------------------------------------------------------------------- hakem #3

INVITE = "Klaus, bu gece fizik videosu izleyeceğim. Gelmek ister misin?"
EARLY = "Klaus'a davet ettim, cevabını bilmiyorum ve bu beni geriyor"


class NoFeelingBeforeTheLineTest(Town):
    """#3: 21:25:50 Maria walks over to Klaus for the invitation; its worry was filed on
    that step, 40 s before the line was said (feelings.log 32)."""

    def test_walk_over_step_passes_the_unsaid_target(self):
        now = at(21, 25) + 5 * SEC
        maria = resident(MARIA, MARIA_DESK, now, tile=(125, 54))
        maria.scratch.act_description = "odasında bilgisayarında oyun oynayıp fizik videoları izliyor"
        klaus = resident(KLAUS, DORM + ":kitchen:refrigerator", now, tile=(123, 46))
        stub_world(maria, [(KLAUS, ("is", "x"), 8)])
        client(maria, StepResponse(
            continuing=True, social=SocialDecision(True, KLAUS, INVITE),
            feelings=[item(event="worry", summary=EARLY, target=KLAUS)]))
        maria._should_skip_llm_call = lambda *a: None
        maria.scratch.curr_time = now
        people = {MARIA: maria, KLAUS: klaus}
        tiles = {n: q.scratch.curr_tile for n, q in people.items()}
        with quiet_body(), mock.patch("persona.persona.emotions.feel") as feel, \
                mock.patch("persona.persona.cli"):
            asyncio.run(maria.move(MAZE, people, tiles, maria.scratch.curr_tile, now))
        self.assertEqual(maria._approaching, KLAUS, "precondition: the walk over")
        self.assertEqual(feel.call_args.kwargs.get("unsaid"), KLAUS)

    def feel(self, summary, unsaid=KLAUS):
        maria = make_persona(MARIA)
        maria.scratch.curr_time = at(21, 25)
        m = emotions.mind(maria)
        with mock.patch.object(m, "feel", wraps=m.feel) as fed, \
                mock.patch.object(emotions, "cli") as cli:
            emotions.feel(maria, [item(event="worry", summary=summary, target=KLAUS)],
                          unsaid=unsaid)
        return fed.call_count, [str(c.args[0]) for c in cli.print_info.call_args_list]

    def test_the_unsaid_invitation_is_dropped_with_a_log(self):
        count, logged = self.feel(EARLY)
        self.assertEqual(count, 0)
        self.assertTrue(any("not said yet" in x for x in logged), logged)

    def test_another_feeling_about_him_counts(self):
        self.assertEqual(self.feel("Klaus çok yorgun görünüyor")[0], 1)

    def test_said_lines_count(self):
        self.assertEqual(self.feel(EARLY, unsaid=None)[0], 1)


# --------------------------------------------------------------------------- hakem #4

class ToiletDetourKeepsTheTripTest(Town):
    """#4: 16:32 Klaus at (115,30) on "kampüsten yurda doğru yürüyor", bladder 69: "yurda
    varıp erkek banyosuna gidiyor" went to the cafe's (51 tiles to the dorm's 54)."""

    def klaus(self, tile, caption, address, when=None):
        when = when or at(16, 32) + SEC
        klaus = resident(KLAUS, address, when, tile=tile)
        klaus.s_mem.tree = TOWN
        s = klaus.scratch
        s.act_description, s.act_pronunciatio = caption, "🚶"
        s.act_start_time, s.act_duration = when - 2 * MIN, 10
        s.planned_path, s.act_path_set = [], False
        return klaus

    def test_arriving_there_first_keeps_the_building(self):
        klaus = self.klaus((115, 30), "koridora çıkıp kampüsten yurda doğru yürüyor", HALLWAY)
        decide(klaus, decision("yurda varıp erkek banyosuna gidiyor",
                               "Dorm for Oak Hill College", "man's bathroom", "toilet",
                               emoji="🚻"), {KLAUS: klaus})
        s = klaus.scratch
        self.assertTrue(s.act_address.startswith(DORM + ":"), s.act_address)
        self.assertNotIn("kafe", s.act_description)

    def test_arriving_is_not_written_for_another_building(self):
        """No toilet known in the dorm: the cafe's, and "yurda varıp" goes."""
        klaus = self.klaus((115, 30), "koridora çıkıp kampüsten yurda doğru yürüyor", HALLWAY)
        klaus.s_mem.tree = {"the Ville": {k: v for k, v in TOWN["the Ville"].items()
                                          if not k.startswith("Dorm")}}
        decide(klaus, decision("yurda varıp erkek banyosuna gidiyor",
                               "Dorm for Oak Hill College", "man's bathroom", "toilet",
                               emoji="🚻"), {KLAUS: klaus})
        s = klaus.scratch
        self.assertEqual(s.act_address, CAFE_WC)
        self.assertNotIn("yurda varıp", s.act_description)

    def test_the_trip_goes_on_after_the_toilet(self):
        klaus = self.klaus((80, 30), "Hobbs Cafe'nin önünden geçip yurda dönüyor", KLAUS_DESK)
        people = {KLAUS: klaus}
        decide(klaus, decision("kafenin tuvaletine uğruyor", "Hobbs Cafe", "cafe bathroom",
                               "toilet", emoji="🚻"), people)
        s = klaus.scratch
        self.assertEqual(s.act_address, CAFE_WC, "precondition: the cafe's toilet")
        # ... walked there, the relief held and over
        s.curr_tile, s.curr_time = (73, 26), at(16, 40)
        s.act_description, s.act_start_time, s.act_duration = "tuvaleti kullanıyor", at(16, 36), 3
        s.planned_path, s.act_path_set, s.relief_hold = [], False, None
        s.needs = {"bladder": 0.0}
        with quiet_body(), mock.patch("persona.persona.cli"):
            result = klaus._should_skip_llm_call(False, [], [], MAZE, people)
        self.assertIsNotNone(result, "the walk goes on unasked")
        self.assertEqual(s.act_address, KLAUS_DESK)
        self.assertTrue(needs.is_travel(s.act_description), s.act_description)
        self.assertTrue(s.planned_path)
        self.assertEqual(klaus._room(MAZE, s.planned_path[-1])[1], "Dorm for Oak Hill College")

    def test_toilet_in_the_trip_building_keeps_no_trip(self):
        klaus = self.klaus((80, 30), "kafeye gidiyor", CAFE)
        decide(klaus, decision("kafenin tuvaletine uğruyor", "Hobbs Cafe", "cafe bathroom",
                               "toilet", emoji="🚻"), {KLAUS: klaus})
        self.assertIsNone(getattr(klaus, "_trip_after_toilet", None))


# --------------------------------------------------------------------------- hakem #6

EXIT = "tuvaletten çıkıp tezgah arkasına dönüyor"


class ExitCaptionIsShortTest(Town):
    """#6: 17:43 Isabella arrived behind the counter; "(continuing)" kept the exit 18 min."""

    def scene(self, caption):
        now = at(17, 43)
        isa = resident(ISA, COUNTER, now, tile=(76, 19))
        s = isa.scratch
        s.act_description, s.act_start_time, s.act_duration = caption, at(17, 41), 20
        s.planned_path, s.act_path_set = [], False
        isa._arrival_context = ("You have arrived; your walk is over. Decide what you do "
                                "here now with a new action instead of continuing to walk.")
        stub_world(isa)
        client(isa, StepResponse(continuing=True))
        run_move(isa, {ISA: isa}, now)
        return s

    def test_the_exit_ends_within_two_minutes(self):
        s = self.scene(EXIT)
        self.assertLessEqual(s.act_start_time + datetime.timedelta(minutes=s.act_duration),
                             at(17, 45))

    def test_a_walk_with_a_purpose_is_left_alone(self):
        s = self.scene("tezgah arkasına dönüp hesapları kontrol ediyor")
        self.assertEqual(s.act_duration, 20)


# --------------------------------------------------------------------------- B30a: maybe

class MaybeAnswerTest(Town):
    """Klaus's "bakarım" to the pub was no answer (answer=None)."""

    def test_maybe_words(self):
        for text in ("Pub'a gelip gelmeyeceğime bu akşam bakarım.", "Düşünürüm, söz yok.",
                     "Tamam, düşüneceğim.", "Bakarım, henüz bilmiyorum."):
            self.assertEqual(persona_mod._answer(text), "belki dedi", text)

    def test_no_and_yes_are_kept(self):
        self.assertEqual(persona_mod._answer("Partiye gelemem, bakarım."), "reddetti")
        self.assertEqual(persona_mod._answer("Tamam, gelirim."), "kabul etti")


# =========================================================================== hakem-kosu25

# --------------------------------------------------------------------------- #2

ISA_BED = "the Ville:Isabella Rodriguez's apartment:main room:bed"
TRYING = "yatağa uzanıp uyumaya çalışıyor"


class DreamtNightLastsTest(Town):
    """#2: 21:47:30 Isabella "yatağa uzanıp uyumaya çalışıyor" (60 min) dreamt and was
    compacted; at 22:47 the action ran out and the fresh session got up to write the list."""

    def night(self):
        isa = resident(ISA, ISA_BED, at(21, 47), tile=(73, 14))
        isa.scratch.living_area = "the Ville:Isabella Rodriguez's apartment:main room"
        stub_world(isa)
        calls = client(isa, decision(TRYING, "Isabella Rodriguez's apartment", "main room",
                                     "bed", minutes=60, emoji="😴"))
        run_move(isa, {ISA: isa}, at(21, 47) + 3 * SEC)
        return isa, calls

    def test_the_night_lasts_till_the_wake_hour(self):
        isa, _ = self.night()
        s = isa.scratch
        isa.unified_client.compact_for_sleep.assert_awaited_once()
        end = s.act_start_time + datetime.timedelta(minutes=s.act_duration)
        self.assertGreaterEqual(end, at(7, 0) + datetime.timedelta(days=1))

    def test_nothing_but_a_critical_need_asks_again(self):
        isa, calls = self.night()
        maria = resident(MARIA, ISA_BED, at(22, 50), tile=(74, 14))
        maria.scratch.act_description = "Isabella'nın evine uğruyor"
        stub_world(isa, [(MARIA, ("is", "visiting"), 1)])
        del isa._should_skip_llm_call  # (run_move's stub of the first step)
        run_move(isa, {ISA: isa, MARIA: maria}, at(22, 50), skip=False)
        self.assertEqual(len(calls), 1, "asleep: no new call for someone coming in")
        with quiet_body(), mock.patch("persona.persona.needs.urgent", return_value=True):
            self.assertIsNone(isa._should_skip_llm_call(False, [], [], MAZE, {ISA: isa}))

    def test_an_evening_nap_is_not_stretched(self):
        """Not a night in the afternoon (hakem-kosu25 #1's 18:12 "uyuyor" 347 min)."""
        isa = resident(ISA, ISA_BED, at(18, 12), tile=(73, 14))
        stub_world(isa)
        client(isa, decision("yatakta uyuyor", "Isabella Rodriguez's apartment", "main room",
                             "bed", minutes=347, emoji="😴"))
        run_move(isa, {ISA: isa}, at(18, 12) + 3 * SEC)
        self.assertEqual(isa.scratch.act_duration, 347)


# --------------------------------------------------------------------------- #5

TOILET_WALK = "tuvalete gidiyor"
BACK = "tuvaletten dönüp masasına oturuyor, fizik sorularına devam ediyor"


class ToiletWalkSurvivesALineTest(Town):
    """#5: 16:48:30 Maria "tuvalete gidiyor" (cafe bathroom) was stopped by Isabella's line at
    (75,26); at 16:52 "tuvaletten dönüp masasına oturuyor" at bladder 66, never there."""

    def scene(self, tile=(75, 26), path=True):
        now = at(16, 52) + 3 * SEC
        maria = resident(MARIA, CAFE_WC, now, tile=tile)
        s = maria.scratch
        s.act_description, s.act_pronunciatio = TOILET_WALK, "🚽"
        s.act_start_time, s.act_duration = at(16, 48) + 2 * SEC, 4
        s.needs = {"bladder": 66.0}
        isa = resident(ISA, COUNTER, now, tile=(76, 19))
        chat = [[MARIA, "Süt iyi olur ama önce tuvalete koşmam lazım, dönünce alırım.", ISA],
                [ISA, "Tamam, tuvaletten dönene kadar sütü ısıtırım.", MARIA]]
        people = {MARIA: maria, ISA: isa}
        if path:  # (as the stepping away walked it: not towards the partner)
            with mock.patch("persona.persona.cli"):
                maria._resolve_location_to_tile(CAFE_WC, MAZE, people)
        else:
            s.planned_path, s.act_path_set = [], False
        s.chatting_with, s.chat = ISA, [list(x) for x in chat]
        isa.scratch.chatting_with, isa.scratch.chat = MARIA, [list(x) for x in chat]
        return maria, people

    def test_a_line_does_not_clear_the_toilet_path(self):
        maria, people = self.scene()
        path = list(maria.scratch.planned_path)
        self.assertTrue(path, "precondition: walking to the toilet")
        with quiet_body(), mock.patch("persona.persona.cli"):
            got = maria._should_skip_llm_call(False, [], [(ISA, ("is", "x"), 7)], MAZE, people)
        self.assertIsNone(got, "asked, to answer")
        self.assertEqual(maria.scratch.planned_path, path, "the walk goes on")

    def test_back_from_the_toilet_before_it_is_the_toilet_still(self):
        maria, people = self.scene(path=False)
        decide(maria, decision(BACK, "Hobbs Cafe", "cafe", "cafe customer seating",
                               line="Döndüm. Süt hâlâ sıcak mı?", target=ISA),
               people, [(ISA, ("is", "x"), 7)])
        s = maria.scratch
        self.assertEqual(s.act_address, CAFE_WC)
        self.assertEqual(s.act_description, TOILET_WALK)
        self.assertTrue(s.planned_path, "walks on to the toilet")
        self.assertEqual(s.chat[-1][1], "Döndüm. Süt hâlâ sıcak mı?", "the line is said")

    def test_back_after_getting_there_is_taken(self):
        maria, people = self.scene(tile=(73, 26), path=False)
        decide(maria, decision(BACK, "Hobbs Cafe", "cafe", "cafe customer seating"), people)
        self.assertEqual(maria.scratch.act_description, BACK)


# --------------------------------------------------------------------------- #6

class JoinerHearsOnceTest(Town):
    """#6: Klaus joined at 11:12 and limbic got the 11:02-11:03 lines; back from the
    toilet at 11:20 he got them again."""

    def test_lines_before_joining_are_not_heard(self):
        import reverie
        from tests.test_yasam_tur2 import server_with, talking
        from tests.test_yasam_tur7 import sync
        t0 = at(11, 2)
        isa, maria = make_persona(ISA, (1, 1)), make_persona(MARIA, (2, 1))
        klaus = make_persona(KLAUS, (3, 1))
        for p in (isa, maria, klaus):
            p.scratch.curr_time = t0
        chat = [[ISA, "Maria, kurabiyeler çıktı.", MARIA], [MARIA, "Koku harika.", ISA]]
        talking(isa, MARIA, chat)
        talking(maria, ISA, chat)
        klaus.a_mem = mock.Mock()
        server = server_with(isa, maria, klaus)
        group = reverie.ConversationGroup(participants={ISA, MARIA}, started_at=t0)
        group.merge_lines([tuple(x) for x in chat], t0)
        server.active_conversations[group.id] = group
        isa.scratch.conversation_group_id = maria.scratch.conversation_group_id = group.id
        joined = at(11, 12)
        group.add_participant(KLAUS)
        group.add_line(ISA, "Klaus, hoş geldin!", joined, KLAUS)
        sync(server, joined)
        self.assertEqual(len(klaus.scratch.chat or []), 3, "precondition: he has the talk")
        with mock.patch.object(emotions, "hear") as hear:
            klaus._hear_new_lines()
        heard = [key for call in hear.call_args_list for key in call.args[1]]
        self.assertEqual(heard, [(ISA, "Klaus, hoş geldin!")])

    def test_back_from_stepping_out_keeps_what_was_heard(self):
        klaus = make_persona(KLAUS)
        s = klaus.scratch
        lines = [[ISA, "Kurabiye tabağı burada.", KLAUS], [MARIA, "Ben de bir tane aldım.", KLAUS]]
        s.conversation_group_id, s.chat = "g1", [list(x) for x in lines]
        with mock.patch.object(emotions, "hear"):
            klaus._hear_new_lines()
        s.conversation_group_id, s.chat = None, []  # stepped out to the toilet
        klaus._hear_new_lines()
        s.conversation_group_id = "g1"  # back: the talk handed back, one line more
        s.chat = [list(x) for x in lines] + [[ISA, "Hoş geldin geri.", KLAUS]]
        with mock.patch.object(emotions, "hear") as hear:
            klaus._hear_new_lines()
        self.assertEqual(hear.call_args.args[1], [(ISA, "Hoş geldin geri.")])


# --------------------------------------------------------------------------- #7

class DeferralIsNoWoundTest(Town):
    """#7: Maria's "tok sayılırım. Yine de bir tane alıp" (a yes) and "bir dahakine kesin"
    were Isabella's rebuffs; Klaus's "Yok, teşekkürler. Kurabiye bugünlük yetti" was Maria's
    embarrassment (rebuff: true), her plate not the owner's."""

    def felt(self, p, line, speaker, event="rebuff", summary="ikramı erteledi", **extra):
        p.scratch.curr_time = at(12, 16)
        emotions.hear(p, [(speaker, line)])
        p.scratch.curr_time = at(12, 16) + 3 * SEC
        m = emotions.mind(p)
        with mock.patch.object(m, "feel", wraps=m.feel) as fed, \
                mock.patch.object(emotions, "cli"):
            emotions.feel(p, [{**item(event=event, summary=summary, target=speaker), **extra}])
        return fed.call_count

    def owner(self):
        isa = make_persona(ISA)
        isa.scratch.job = {"owns": ["Hobbs Cafe"]}
        isa.scratch.act_address = COUNTER
        return isa

    def test_run_25_deferrals_to_the_owner_are_dropped(self):
        for line in ("Koku harika ama az önce kahve yüzünden tok sayılırım. Yine de bir tane "
                     "alıp kuantum sorularını erteleyeyim.",
                     "Sıcak çikolata mı? Tok olmasam hemen kabul ederim ama midem şu an kuantum "
                     "durgunluğunda. Sağ ol Isabella, bir dahakine kesin."):
            self.assertEqual(self.felt(self.owner(), line, MARIA), 0, line)

    def test_a_polite_no_to_anyones_plate_is_dropped(self):
        maria = make_persona(MARIA)
        maria.scratch.act_address = "the Ville:Oak Hill College:library:library table"
        count = self.felt(maria, "Yok, teşekkürler. Kurabiye bugünlük yetti, bir de sen bana "
                          "kuantum anlatma.", KLAUS, event="embarrassment",
                          summary="Klaus'a bir şey önerdim, reddetti", rebuff=True)
        self.assertEqual(count, 0)

    def test_a_rude_no_to_her_plate_still_hurts(self):
        maria = make_persona(MARIA)
        self.assertEqual(self.felt(maria, "Kurabiyeni istemiyorum, rahat bırak beni.", KLAUS),
                         1)

    def test_an_invitation_declined_still_hurts(self):
        maria = make_persona(MARIA)
        self.assertEqual(self.felt(maria, "Partiye gelemem, sağ ol, bir dahakine.", KLAUS), 1)


if __name__ == "__main__":
    import unittest
    unittest.main()
