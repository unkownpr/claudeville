"""Regression tests for run 22 (hakem-kosu22 new top 8 #1, #2, #5) and inceleme-b28 #1,
#4, #6, round B29b: Maria's "Isabella'nın gelmesini bekliyor" outlived the visit and was
filed as "Isabella gelmedi"; her 19:23 walk-up to Klaus stopped in her doorway and his
answer was lost as he walked on; Isabella's 15:00 trip to announce the party waited at an
empty table with Maria three doors away; the low-repeat check took "param yok" for the
empty cafe, dropped the day's third hunger and forgot a low at midnight. The sentences
and the tiles are the run's own (feelings.log, movement/3672-3676, 5179-5183, 5568).
No real Claude calls."""

import asyncio
import datetime
from unittest import mock

import reverie
from maze import Maze
from persona import emotions
from persona.prompt_template.claude_structure import StepResponse
from tests.test_persona import T0, make_persona
from tests.test_yasam_tur2 import server_with, talking
from tests.test_yasam_tur5 import item
from tests.test_yasam_tur9a import ISA, KLAUS, MARIA
from tests.test_yasam_tur9b import at
from tests.test_yasam_tur14b import Town, resident
from tests.test_yasam_tur28b import DAY
from tests.test_yasam_davranis import quiet_body

MAZE = Maze("the_ville")
DORM = "the Ville:Dorm for Oak Hill College"
MARIA_DESK = DORM + ":Maria Lopez's room:desk"
KITCHEN = DORM + ":kitchen:cooking area"
COMMON_TABLE = DORM + ":common room:common room table"
WALKING = ("is", "walking")
SEC = datetime.timedelta(seconds=10)


# --------------------------------------------------------------------------- lows

class Lows(Town):
    def feel_day(self, day, name=ISA):
        p = make_persona(name)
        m = emotions.mind(p)
        with mock.patch.object(m, "feel", wraps=m.feel) as fed, \
                mock.patch.object(emotions, "cli") as cli:
            for when, event, summary in day:
                if isinstance(when, str):
                    h, mi = map(int, when.split(":"))
                    when = T0.replace(hour=h, minute=mi)
                p.scratch.curr_time = when
                emotions.feel(p, [item(event=event, summary=summary, valence=-0.3)])
        felt = [c.args[0]["summary"] for c in fed.call_args_list]
        logged = [str(c.args[0]) for c in cli.print_info.call_args_list]
        return felt, logged


class OtherWorryCountsTest(Lows):
    """inceleme #1: "yok" and "gün"/"günü" are no shared worry."""

    def test_money_after_the_empty_cafe_is_felt(self):
        felt, logged = self.feel_day([
            ("10:00", "worry", "kafe boş, kimse yok, gün boşa geçiyor"),
            ("11:00", "worry", "param yok, kira günü yaklaşıyor")])
        self.assertEqual(len(felt), 2, logged)

    def test_run_21_empty_cafe_repeats_still_drop(self):
        felt, logged = self.feel_day(DAY)
        self.assertNotIn(DAY[3][2], felt, "13:32 boşalınca ~ 11:20 boş")
        self.assertNotIn(DAY[5][2], felt, "19:13 bomboş: felt twice today")
        self.assertEqual(len(felt), 4, felt)


class BodyLowsTest(Lows):
    """inceleme #4: a third hunger of the day is a new body state, not the cafe worry."""

    def test_third_hunger_of_the_day_is_felt(self):
        felt, logged = self.feel_day([
            ("09:00", "worry", "karnım aç, kahvaltı edemedim, yemek yemem lazım"),
            ("13:30", "worry", "karnım çok aç, hâlâ yemek yiyemedim"),
            ("19:30", "worry", "karnım yine aç, akşam yemeği yemem lazım")])
        self.assertEqual(len(felt), 3, logged)

    def test_hunger_within_the_window_still_drops(self):
        felt, _ = self.feel_day([
            ("09:00", "worry", "karnım aç, kahvaltı edemedim, yemek yemem lazım"),
            ("10:00", "worry", "karnım hâlâ aç, yemek yemem lazım")])
        self.assertEqual(len(felt), 1, felt)


class MidnightWindowTest(Lows):
    """inceleme #6: the window is hours, not the date."""

    def test_low_at_2350_is_seen_at_0030(self):
        felt, logged = self.feel_day([
            (T0.replace(hour=23, minute=50), "worry", "Kafe boş, kimse yok, huzursuzum"),
            (T0.replace(hour=0, minute=30) + datetime.timedelta(days=1), "loneliness",
             "Kafe hâlâ boş, kimse yok, huzursuzum")])
        self.assertEqual(len(felt), 1, felt)
        self.assertTrue(any("like a recent low feeling" in x for x in logged), logged)

    def test_twice_today_is_still_today(self):
        day1 = T0 + datetime.timedelta(days=1)
        felt, _ = self.feel_day([
            (T0.replace(hour=18), "worry", "Kafe boş, kimse yok, huzursuzum"),
            (T0.replace(hour=22), "worry", "Kafe boş, kimse yok, huzursuzum yine"),
            (day1.replace(hour=4), "worry", "Kafe boş, kimse yok, huzursuzum hâlâ")])
        self.assertEqual(len(felt), 3, felt)


# --------------------------------------------------------------------------- 1. the wait

class WaitForSomeoneEndsTest(Town):
    """#1: 20:28 Isabella in Maria's room (124,55), Maria at her desk (125,54) still
    "bilgisayarında oyun oynuyor, Isabella'nın gelmesini bekliyor" until 20:33."""

    WAIT = "bilgisayarında oyun oynuyor, Isabella'nın gelmesini bekliyor"

    def pair(self, caption, isa_tile=(124, 55)):
        maria = resident(MARIA, MARIA_DESK, at(20, 28), tile=(125, 54))
        isa = resident(ISA, MARIA_DESK, at(20, 28), tile=isa_tile)
        maria.scratch.act_description = caption
        return maria, isa

    def step(self, maria, isa, when=None):
        """One move() with an LLM call that continues (the run's "(continuing)")."""
        maria.perceive = lambda maze: []
        maria._build_perception_strings = lambda maze, nodes: []
        maria._get_nearby_personas = lambda maze, personas, tiles: [(ISA, ("is", "x"), 1)]
        maria._should_skip_llm_call = lambda *a: None
        maria._build_accessible_locations = lambda maze: ({}, [], {}, {})

        async def step(**kwargs):
            return StepResponse(continuing=True)

        maria.unified_client = mock.Mock(step=step)
        people = {MARIA: maria, ISA: isa}
        tiles = {n: p.scratch.curr_tile for n, p in people.items()}
        with mock.patch("persona.persona.emotions.feel"), mock.patch("persona.persona.cli"):
            asyncio.run(maria.move(MAZE, people, tiles, maria.scratch.curr_tile,
                                   when or at(20, 28)))

    def test_the_wait_ends_when_she_is_in_the_room(self):
        maria, isa = self.pair(self.WAIT)
        self.step(maria, isa)
        self.assertEqual(maria.scratch.act_description, "bilgisayarında oyun oynuyor")

    def test_not_while_she_is_still_on_the_way(self):
        maria, isa = self.pair(self.WAIT, isa_tile=(116, 45))
        self.step(maria, isa)
        self.assertEqual(maria.scratch.act_description, self.WAIT)

    def test_caption_forms(self):
        maria, _ = self.pair("")
        cases = {
            "ortak salona gidip Klaus'u bekliyor, masadaki oyunu hazırlıyor":
                "masadaki oyunu hazırlıyor",
            "Klaus'u beklerken kitap okuyor": "kitap okuyor",
            "Hobbs Cafe'de müşteri masasına oturup Klaus'u bekliyor":
                "Hobbs Cafe'de müşteri masasına oturup Klaus ile vakit geçiriyor",
            # What someone brings is no wait for them (money.py's food waits)
            "Maria'nın karşısındaki masada oturup Klaus'un tabağını bekliyor": None,
            "tezgahın arkasında Klaus'un siparişini bekliyor": None,
            "Klaus'u beklemeyi bırakıp bilgisayarında oyununa dönüyor": None,
        }
        for caption, expected in cases.items():
            maria.scratch.act_description = caption
            maria._in_room = [KLAUS]
            with mock.patch("persona.persona.cli"):
                maria._end_waits_for_present()
            self.assertEqual(maria.scratch.act_description, expected or caption, caption)

    def test_gelmedi_after_she_came_is_dropped_and_a_real_no_show_is_felt(self):
        maria, isa = self.pair(self.WAIT)
        self.step(maria, isa)  # 20:28 she is in the room
        m = emotions.mind(maria)
        sad = item(event="disappointment", summary="Isabella gelmedi, yirmi dakika boşa gitti",
                   target=ISA)
        with mock.patch.object(m, "feel", wraps=m.feel) as fed, \
                mock.patch.object(emotions, "cli") as cli:
            maria.scratch.curr_time = at(20, 41)
            emotions.feel(maria, [sad])
            self.assertEqual(fed.call_count, 0)
            self.assertTrue(any("came" in str(c.args[0]) for c in cli.print_info.call_args_list))
            # Not a no-show: he did not commit (run 23, 12:34)
            emotions.feel(maria, [item(event="worry", target=ISA,
                                       summary="Isabella partiye kesin gelmedi, düşünecek")])
            self.assertEqual(fed.call_count, 1)
        klaus = resident(KLAUS, MARIA_DESK, at(20, 41))
        klaus.scratch.curr_time = at(20, 41)
        mk = emotions.mind(klaus)
        with mock.patch.object(mk, "feel", wraps=mk.feel) as fed, mock.patch.object(emotions, "cli"):
            emotions.feel(klaus, [dict(sad)])
            self.assertEqual(fed.call_count, 1, "nobody came: the no-show is real")


# --------------------------------------------------------------------------- 2. walk-up

def dorm(maria_tile, klaus_tile):
    maria = resident(MARIA, MARIA_DESK, at(19, 23), tile=maria_tile)
    klaus = resident(KLAUS, KITCHEN, at(19, 23), tile=klaus_tile)
    k = klaus.scratch
    k.act_description = "yurt mutfağında kendine basit bir akşam yemeği hazırlıyor"
    k.act_path_set, k.planned_path = True, [(123, 49), (122, 49)]
    klaus.a_mem = mock.Mock()
    server = server_with(maria, klaus)
    server.maze = MAZE
    server.curr_time = at(19, 23)
    return server, maria, klaus


def sync(server):
    with mock.patch.object(reverie.cli, "print_info"), \
            mock.patch.object(reverie.cli, "print_warning") as warn:
        server._synchronize_conversations()
    return [c.args[0] for c in warn.call_args_list]


def tick(server, *people):
    server.curr_time += SEC
    for p in people:
        p.scratch.curr_time = server.curr_time
        server.personas_tile[p.name] = p.scratch.curr_tile


class WalkUpEndsWhereTheyTalkTest(Town):
    """#2: 19:23 Maria walked from her desk to Klaus in the corridor; at her doorway
    (125,52) he was 2 tiles off across the corridor edge and the walk stopped there."""

    def test_the_doorway_is_not_the_end_of_the_walk(self):
        server, maria, klaus = dorm((125, 52), (124, 50))
        maria._approaching = KLAUS
        maria.scratch.planned_path, maria.scratch.act_path_set = [(125, 51)], True
        nearby = [(KLAUS, WALKING, 2)]
        self.assertFalse(maria._approach_is_over(server.personas, nearby, MAZE))
        self.assertEqual(maria._approaching, KLAUS)
        maria.scratch.curr_tile, maria.scratch.planned_path = (125, 51), []
        self.assertTrue(maria._approach_is_over(server.personas, nearby, MAZE))
        self.assertIn("they can hear you now", maria._arrival_context)

    def test_in_his_room_the_walk_can_stop_short(self):
        server, maria, klaus = dorm((125, 51), (123, 50))
        klaus.scratch.curr_tile = (124, 50)  # the corridor, as she is
        maria._approaching = KLAUS
        maria.scratch.planned_path = [(124, 51)]
        self.assertTrue(maria._approach_is_over(server.personas, [(KLAUS, WALKING, 1)], MAZE))

    def test_his_answer_is_not_dropped(self):
        """Her line at 19:23:40, him walking to the kitchen: he stops to hear it out and
        his answer reaches her (run 22: "distance: 2 tiles - ignoring", answered 19:56)."""
        server, maria, klaus = dorm((125, 51), (123, 50))
        line = "Klaus, sana yalnız yüksek sesle konuşmak istemedim."
        talking(maria, KLAUS, [[MARIA, line, KLAUS]])
        self.assertEqual(sync(server), [])
        self.assertEqual(klaus.scratch.chatting_with, MARIA)
        seen = {(MARIA, ("is", "sitting"))}
        for _ in range(2):  # the line is still being said (LINE_TIME): he is hushed
            tick(server, maria, klaus)
            server._give_the_floor()
            self.assertTrue(klaus._hushed)
            klaus._acknowledged_nearby = set(seen)
            with quiet_body():
                result = klaus._should_skip_llm_call(
                    False, [], [(MARIA, ("is", "sitting"), 2)], MAZE, server.personas)
            self.assertIsNotNone(result)
            self.assertEqual(tuple(result[0]), (123, 50), "he walked on mid-line")
            self.assertEqual(klaus.scratch.planned_path, [(123, 49), (122, 49)])
            self.assertEqual(sync(server), [])
        tick(server, maria, klaus)
        server._give_the_floor()
        self.assertFalse(klaus._hushed)
        answer = "Sağ ol Maria, ama bu gece makaleye oturmam lazım."
        klaus.scratch.chat.append([KLAUS, answer, MARIA])
        self.assertEqual(sync(server), [])
        self.assertIn(answer, [e[1] for e in maria.scratch.chat or []])


# --------------------------------------------------------------------------- 5. the trip

class TripToPeopleEndsAtAPersonTest(Town):
    """#5: 15:12:30 Isabella at the common room table (119,48), "partiyi duyurmak amacıyla
    yurda, ortak odaya gidiyor"; Maria streaming at her desk (125,54)."""

    TRIP = "kafe boş olduğu için partiyi duyurmak amacıyla yurda, ortak odaya gidiyor"

    def arrive(self, caption=TRIP, maria_address=MARIA_DESK, maria_caption="yayın yapıyor"):
        isa = resident(ISA, COMMON_TABLE, at(15, 12), tile=(119, 48))
        s = isa.scratch
        s.act_description, s.act_start_time, s.act_duration = caption, at(15, 0), 30
        s.act_path_set, s.planned_path = False, []
        maria = resident(MARIA, maria_address, at(15, 12), tile=(125, 54))
        maria.scratch.act_description = maria_caption
        people = {ISA: isa, MARIA: maria}
        isa._in_room = []
        isa._in_building = [MARIA]
        with quiet_body(), mock.patch("persona.persona.cli"):
            result = isa._should_skip_llm_call(False, [], [], MAZE, people)
        return isa, result

    def test_the_trip_goes_on_to_maria(self):
        isa, result = self.arrive()
        self.assertIsNotNone(result, "asked the LLM at the empty table")
        self.assertEqual(isa._approaching, MARIA)
        end = tuple(isa.scratch.planned_path[-1])
        self.assertEqual(isa._room(MAZE, end)[2], "Maria Lopez's room")

    def test_named_visit(self):
        isa, _ = self.arrive("Maria'ya partiyi haber vermek için yurda gidiyor")
        self.assertEqual(isa._approaching, MARIA)

    def test_no_purpose_no_visit(self):
        isa, result = self.arrive("kitap okumak için yurda, ortak odaya gidiyor")
        self.assertIsNone(getattr(isa, "_approaching", None))
        self.assertIsNone(result)  # the arrival is asked (_walk_is_over)

    def test_not_to_someone_in_the_toilet(self):
        isa, _ = self.arrive(maria_address=DORM + ":woman's bathroom:toilet",
                             maria_caption="tuvaleti kullanıyor")
        self.assertIsNone(getattr(isa, "_approaching", None))

    def test_not_on_her_own_toilet_trip(self):
        isa, _ = self.arrive("partiyi duyurmadan önce yurdun tuvaletine gidiyor")
        self.assertIsNone(getattr(isa, "_approaching", None))
