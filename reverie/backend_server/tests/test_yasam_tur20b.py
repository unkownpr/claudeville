"""Regression tests for the run-17 review (hakem-kosu17, top-8 #5-#8; "reach 90" 2-5;
Maria's missing dream): a seek that says "arıyor", solo compactions that cost a plot, a
slot boundary undoing a goodbye, a confirmed plan that never became an appointment and
its cancellation, a falling-asleep caption at 22:47, and "Hoş geldin" as line 6. The
sentences are the run's own. No real Claude calls."""

import asyncio
from unittest import mock

from persona import money, needs
from persona.persona import _seeks
from persona.prompt_template import claude_structure as cs
from persona.prompt_template.claude_structure import (
    ActionDecision,
    SocialDecision,
    StepResponse,
)
from tests.test_persona import make_persona
from tests.test_yasam_davranis import quiet_body
from tests.test_yasam_tur2 import talking
from tests.test_yasam_tur9a import CAFE, COUNTER, MIN, OWNERS, Ville, wallet
from tests.test_yasam_tur9b import at
from tests.test_yasam_tur14b import MARIA_ROOM, Town, client_for, resident

ISA, MARIA, KLAUS = "Isabella Rodriguez", "Maria Lopez", "Klaus Mueller"
LIMIT = cs.COMPACTION_TOKEN_LIMIT
DORM = "the Ville:Dorm:common room"
PARK = "the Ville:Johnson Park:park:bench"

# Run 17's plans (personas/*/bootstrap_memory/scratch.json)
MARIA_DAY = [["uyuyor", 536], ["yataktan zor kalkıp kendine bir bardak çay demliyor", 75],
             ["Hobbs Cafe'de fizik notlarına bakıp kahve içiyor", 121],
             ["Hobbs Cafe'de öğle yemeği yiyor", 60],
             ["Oak Hill College'da fizik dersine giriyor ve sıkılarak not alıyor", 106],
             ["yurt odasında Twitch yayını açıp oyun oynuyor", 180],
             ["yurt yemekhanesinde akşam yemeği yiyor", 76],
             ["yurdun ortak salonunda Klaus'la birlikte oyun oynuyor", 165],
             ["yurt odasında tek başına oyun oynayıp atıştırmalık yiyor", 121]]
KLAUS_DAY = [["uyuyor", 420], ["kahvaltı yapıyor", 40],
             ["Oak Hill College kütüphanesinde gentrification makalesini yazıyor", 140],
             ["kütüphanede yazmaya devam ediyor, bir fincan kahve içiyor", 120],
             ["Hobbs Cafe'de öğle yemeği yiyor ve kitap okuyor", 60],
             ["kütüphanede yazmaya devam ediyor", 120], ["kaynak notlarını düzenliyor", 60],
             ["sırt ağrısıyla dinleniyor, kampüs bahçesinde kısa bir yürüyüş yapıyor", 60],
             ["Hobbs Cafe'de akşam yemeği yiyor", 75],
             ["kızkardeşi Lena ile telefonda konuşuyor", 30],
             ["odasında makaleyi yazmaya devam ediyor", 195],
             ["yatmadan önce kitap okuyor", 60], ["uyuyor", 60]]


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


def decide(description, sector, arena, obj, line=None, target=None, emoji="📞"):
    return StepResponse(
        continuing=False,
        action=ActionDecision(description=description, duration_minutes=20, sector=sector,
                              arena=arena, game_object=obj, emoji=emoji,
                              event=("x", "is", "x")),
        social=SocialDecision(bool(line), target if line else None, line))


# --------------------------------------------------------------------------- 1. seek (#5)

# 16:38 Klaus, on the dorm sofa (113,51); Maria cooking at (123,49), out of sight
SEEK = "ortak salona geçip Maria'yı arıyor, akşam yemeği için ona soracak"


class SeekVerbTest(Town):
    """#5: "arıyor"/"bulmaya" is a seek; with her in the building it walks to her tile."""

    def klaus_and_maria(self):
        klaus = resident(KLAUS, DORM, at(16, 38), tile=(14, 1))
        klaus.scratch.f_daily_schedule = [list(x) for x in KLAUS_DAY]
        maria = resident(MARIA, DORM + ":kitchen", at(16, 38), tile=(19, 3))
        maria.scratch.act_description = "ortak mutfakta akşam yemeği hazırlıyor"
        klaus._in_building = [MARIA]
        klaus.a_mem = mock.Mock()
        return klaus, {KLAUS: klaus, MARIA: maria}

    def test_the_seek_verbs(self):
        for desc in (SEEK, "Maria'yı bulmaya gidiyor", "Maria'yı bulup soruyor",
                     "Maria'yı aramaya çıkıyor", "Maria'yı, ortak salonda arıyor"):
            self.assertTrue(_seeks(MARIA, desc), desc)

    def test_klaus_finds_maria_in_the_building(self):
        klaus, personas = self.klaus_and_maria()
        self.assertEqual(klaus._named_nearby(SEEK, [], personas), MARIA)

    def test_a_phone_call_is_no_walk(self):
        klaus, personas = self.klaus_and_maria()
        self.assertIsNone(klaus._named_nearby("telefonla Maria'yı arıyor", [], personas))

    def test_the_path_ends_next_to_her_not_in_the_room(self):
        klaus, personas = self.klaus_and_maria()
        with mock.patch("persona.persona.cli"):
            klaus._process_step_response(
                decide(SEEK, "Dorm", "common room", "sofa", emoji="🔍"), Ville(), personas, [])
        path = klaus.scratch.planned_path
        self.assertTrue(path)
        end = tuple(path[-1])
        self.assertLessEqual(max(abs(end[0] - 19), abs(end[1] - 3)), 1, end)


# --------------------------------------------------------------------------- 2. solo (#6)

class SoloCompactionPlotTest(Town):
    """#6: no early (solo) compaction on a walk's arrival, within an hour of an
    appointment or with an unasked evening plan open; the 160K rule is unchanged."""

    def client(self, p):
        client, patcher = client_for(p)
        self.addCleanup(patcher.stop)
        return client

    def isabella_at_the_park(self):
        # 14:07: on the park tile, still captioned as the walk there
        isa = resident(ISA, PARK, at(14, 7))
        isa.scratch.act_description = "biraz hava almak için Johnson Park'a yürüyor"
        isa.scratch.act_start_time = at(13, 47)
        isa.scratch.act_duration = 20
        return isa

    def test_on_the_arrival_no_solo_compaction(self):
        isa = self.isabella_at_the_park()
        self.assertFalse(self.client(isa)._compaction_due(130_222))

    def test_the_step_the_path_emptied_waits(self):
        isa = self.isabella_at_the_park()
        isa.scratch.act_description = "parkta bir banka oturup hava alıyor"
        isa._walked_at = isa.scratch.curr_time
        self.assertFalse(self.client(isa)._compaction_due(130_222))

    def test_on_the_walk_itself_it_still_compacts(self):
        isa = self.isabella_at_the_park()
        isa.scratch.planned_path = [(2, 1), (3, 1)]
        self.assertTrue(self.client(isa)._compaction_due(130_222))

    def isabella_closing(self, when):
        isa = resident(ISA, COUNTER, when)
        isa.scratch.act_description = "tezgahın arkasında kapanış saatini bekliyor"
        isa.scratch.appointments = [{
            "at": at(20, 0), "place": "kapı", "with": MARIA, "made": at(12, 49), "met": False,
            "passed": False, "asked_by": ISA, "part": None}]
        return isa

    def test_twenty_minutes_before_the_door_no_solo_compaction(self):
        self.assertFalse(self.client(self.isabella_closing(at(19, 40)))._compaction_due(130_304))

    def test_the_ceiling_rule_is_unchanged(self):
        self.assertTrue(self.client(self.isabella_closing(at(19, 40)))._compaction_due(LIMIT + 5_000))

    def test_two_hours_ahead_it_compacts(self):
        self.assertTrue(self.client(self.isabella_closing(at(18, 0)))._compaction_due(130_304))

    def test_an_unasked_evening_plan_waits(self):
        maria = resident(MARIA, MARIA_ROOM, at(17, 0))
        maria.scratch.act_description = "odasında Twitch yayını yapıyor"
        maria.scratch.f_daily_schedule = [list(x) for x in MARIA_DAY]
        resident(KLAUS, "the Ville:Oak Hill College:library:library table", at(17, 0))
        client = self.client(maria)
        self.assertFalse(client._compaction_due(131_561))
        maria.scratch.appointments = [{
            "at": at(19, 0), "place": "ortak oda", "with": KLAUS, "made": at(11, 36),
            "met": False, "passed": False, "asked_by": MARIA, "part": "akşam"}]
        maria.scratch.curr_time = at(17, 0)
        self.assertTrue(client._compaction_due(131_561), "asked: nothing open")

    def test_the_first_prompt_after_it_says_where_she_was_walking(self):
        isa = self.isabella_at_the_park()
        text = cs.build_initial_prompt(isa, "Bugün kafede sakin bir gün.")
        right_now = text.split("=== RIGHT NOW ===")[1]
        self.assertIn("Johnson Park'a", right_now)
        self.assertIn("biraz hava almak için", right_now)
        self.assertIn("geldin", right_now)
        isa.scratch.planned_path = [(2, 1)]
        isa.scratch.on_site = False
        text = cs.build_initial_prompt(isa, "Bugün kafede sakin bir gün.")
        self.assertIn("yürüyorsun", text.split("=== RIGHT NOW ===")[1])


# --------------------------------------------------------------------------- 3. goodbye (#7)

WALK_HOME = "yurttaki odasına dönüp masasına oturuyor, kızkardeşi Lena'yı aramaya hazırlanıyor"
GOOD_NIGHT = "Kahve sıcaktı, bu kadarı yeter. İyi akşamlar."
LENA_CALL = "kafedeki oturma yerinde telefonu alıp kızkardeşi Lena'yı arıyor"


class SlotKeepsTheDepartureTest(Town):
    """#7: 18:11 "İyi akşamlar", 18:13 the Lena slot's decision sat him back down."""

    def leaving(self):
        now = at(18, 11)
        klaus = make_persona(KLAUS, (5, 1))
        isa = make_persona(ISA, (0, 0))
        s = klaus.scratch
        s.curr_time = isa.scratch.curr_time = now
        s.act_description, s.act_address, s.act_pronunciatio = WALK_HOME, DORM, "📞"
        s.act_start_time, s.act_duration = now, 2
        s.planned_path, s.act_path_set = [], False  # held one step for the goodbye
        s.chatting_with = ISA
        s.chat = [[ISA, "Kahven sıcak mı, yoksa ısıtayım mı?", KLAUS]]
        s.chatting_with_buffer = {ISA: 4}
        klaus._farewell_due = True
        klaus.a_mem = mock.Mock()
        mover(klaus, [(ISA, "x", 5)])
        personas = {KLAUS: klaus, ISA: isa}
        counting_client(klaus, StepResponse(continuing=True, social=SocialDecision(
            True, ISA, GOOD_NIGHT)))
        tile, *_ = move(klaus, Ville(), personas, now)
        klaus.scratch.curr_tile = tuple(tile)
        # The server ends his part of the talk; he walks two more tiles
        s.chatting_with, s.chat, s.chatting_with_buffer = None, None, {}
        for _ in range(2):
            s.curr_tile, s.planned_path = tuple(s.planned_path[0]), s.planned_path[1:]
        s.curr_time = now + 2 * MIN
        return klaus, personas

    def slot_decision(self, klaus, personas, response):
        with mock.patch("persona.persona.cli"):
            return klaus._process_step_response(response, Ville(), personas, [(ISA, "x", 7)])

    def test_the_slot_starts_where_he_was_going(self):
        klaus, personas = self.leaving()
        x = klaus.scratch.curr_tile[0]
        self.assertLess(x, 12, "still in the cafe")
        tile, _, desc = self.slot_decision(klaus, personas, decide(
            LENA_CALL, "Hobbs Cafe", "cafe", "cafe customer seating"))
        self.assertEqual(klaus.scratch.act_address, DORM)
        # The walk keeps its sentence with its address: "kafedeki oturma yerinde ..." on
        # the way to the dorm was hakem-kosu23 #2 (tests.test_yasam_tur30b)
        self.assertEqual(klaus.scratch.act_description, WALK_HOME)
        path = [tuple(tile)] + [tuple(t) for t in klaus.scratch.planned_path]
        self.assertGreaterEqual(path[-1][0], 14, "on to the dorm, not back to a seat")

    def test_a_new_place_elsewhere_is_his_call(self):
        klaus, personas = self.leaving()
        self.slot_decision(klaus, personas, decide(
            "tuvalete gidiyor", "Hobbs Cafe", "cafe bathroom", "toilet", emoji="🚻"))
        self.assertIn("cafe bathroom", klaus.scratch.act_address)

    def test_once_out_of_the_room_the_decision_stands(self):
        klaus, personas = self.leaving()
        klaus.scratch.curr_tile, klaus.scratch.planned_path = (15, 1), []
        self.slot_decision(klaus, personas, decide(
            "ortak salonda kanepeye oturup Lena'yı arıyor", "Dorm", "common room", "sofa"))
        self.assertEqual(klaus.scratch.act_address, DORM + ":sofa")


# --------------------------------------------------------------------------- 4. evening (#8)

GAME = ("Arabayı düz süremeyen biri fizikte ilginç bir vaka olur. Akşam yedide ortak salonda, "
        "ödevini bırakırsan ben kazanırım, sen de bana bir bahane bulursun.")
GAME_YES = "Yediye kadar ödevden kurtulursam gelirim. Ama ilk turda bana merhamet etmeni istemiyorum."
DOOR = "Sınava hazırlanırken fazla kaybolma. Sekizde Mario Kart için kapıda beni bekle."
DOOR_YES = "Kaybolmam, ben fizik öğrencisiyim, konum belirsizliği ilkesine uyarım. Sekizde kapıdayım."
NO_GAME = "Yutmuş evet. Bu gece oyun yok, belki yarın. Bir paragraf daha çıkarırsam sana haber veririm."


def evening_three():
    maria = resident(MARIA, CAFE, at(11, 36))
    maria.scratch.f_daily_schedule = [list(x) for x in MARIA_DAY]
    klaus = resident(KLAUS, CAFE, at(11, 36))
    klaus.scratch.f_daily_schedule = [list(x) for x in KLAUS_DAY]
    isa = resident(ISA, COUNTER, at(11, 36))
    talking(maria, KLAUS, [[KLAUS, "Mario Kart mı? Hayatımda arabayı düz süremediğim tek oyun o.",
                            MARIA]])
    talking(klaus, MARIA, [[KLAUS, "Mario Kart mı? Hayatımda arabayı düz süremediğim tek oyun o.",
                            MARIA]])
    maria._line(GAME, [KLAUS])
    klaus._hear_social([[MARIA, GAME, KLAUS]])
    klaus._line(GAME_YES, [MARIA])
    maria._hear_social([[KLAUS, GAME_YES, MARIA]])
    for p in (maria, isa):
        p.scratch.curr_time = at(12, 48)
    talking(isa, MARIA, [[MARIA, "Sınav haftası geliyor.", ISA]])
    isa._line(DOOR, [MARIA])
    maria._hear_social([[ISA, DOOR, MARIA]])
    maria.scratch.curr_time = isa.scratch.curr_time = at(12, 49)
    maria._line(DOOR_YES, [ISA])
    isa._hear_social([[MARIA, DOOR_YES, ISA]])
    return maria, klaus, isa


def evening(p, other):
    return [(a["with"], a["at"]) for a in getattr(p.scratch, "appointments", None) or []
            if a["with"] == other and a["at"].hour >= 17]


class ConfirmedPlanIsAnAppointmentTest(Town):
    """#8, reach-90 4: "yedide ortak salonda" + "gelirim" is an appointment on both sides,
    and "sekizde kapıda" + "Sekizde kapıdayım" too; no nag once it is one."""

    def test_the_game_on_both_sides(self):
        maria, klaus, _ = evening_three()
        self.assertEqual(evening(maria, KLAUS), [(KLAUS, at(19, 0))])
        self.assertEqual(evening(klaus, MARIA), [(MARIA, at(19, 0))])

    def test_the_door_on_both_sides(self):
        maria, _, isa = evening_three()
        self.assertEqual(evening(maria, ISA), [(ISA, at(20, 0))])
        self.assertEqual(evening(isa, MARIA), [(MARIA, at(20, 0))])

    def test_no_nag_for_the_agreed_game(self):
        maria, klaus, _ = evening_three()
        maria.scratch.curr_time = at(18, 57)
        maria._in_building = [KLAUS]
        self.assertTrue(cs._asked_for(maria.scratch, KLAUS, at(18, 57), at(19, 14)))
        self.assertFalse([x for x in cs._unasked_plan_lines(maria) if "Klaus" in x])


class CancellationTest(Town):
    """#8, reach-90 4: "Bu gece oyun yok" closes it on both sides and reaches Isabella."""

    def cancelled(self):
        maria, klaus, isa = evening_three()
        for p in (maria, klaus, isa):
            p.scratch.curr_time = at(18, 57)
            p._notes = []
        talking(klaus, MARIA, [[MARIA, "Klaus, akşamki oyun hâlâ geçerli mi?", KLAUS]])
        klaus._line(NO_GAME, [MARIA])
        maria._hear_social([[KLAUS, NO_GAME, MARIA]])
        return maria, klaus, isa

    def test_closed_on_both_sides(self):
        maria, klaus, _ = self.cancelled()
        for p, other in ((maria, KLAUS), (klaus, MARIA)):
            p.scratch.curr_time = at(19, 0)
            self.assertFalse([a for a in cs.appointments_due(p.scratch) if a["with"] == other],
                             p.name)
            self.assertFalse([x for x in cs._agreed_evening(p.scratch, at(19, 0)) if
                              cs._first(other) in x], p.name)
        # Asked is asked: no "henüz sormadın" for the game slot afterwards
        self.assertTrue(cs._asked_for(maria.scratch, KLAUS, at(19, 0), at(19, 14)))

    def test_isabellas_door_stays(self):
        maria, _, isa = self.cancelled()
        maria.scratch.curr_time = at(19, 50)
        self.assertEqual([a["with"] for a in cs.appointments_due(maria.scratch)], [ISA])

    def test_the_third_person_hears_once(self):
        _, klaus, isa = self.cancelled()
        notes = [x for x in isa._notes if "iptal" in x]
        self.assertEqual(len(notes), 1, isa._notes)
        self.assertIn("Maria", notes[0])
        self.assertIn("20:00", notes[0])
        # Said again ("Oyun yok dedim ya"): nothing new for her
        klaus._line("Oyun yok dedim ya. Yine de sorduğun için teşekkürler.", [MARIA])
        self.assertEqual(len([x for x in isa._notes if "iptal" in x]), 1)

    def test_a_question_is_no_cancellation(self):
        maria, klaus, _ = evening_three()
        maria.scratch.curr_time = klaus.scratch.curr_time = at(13, 14)
        ask = "Sınıfta kimse yok, sen dersi gördün mü? Bir de akşamki oyun yok mu artık?"
        maria._line(ask, [KLAUS])
        klaus._hear_social([[MARIA, ask, KLAUS]])
        self.assertEqual(evening(maria, KLAUS), [(KLAUS, at(19, 0))])
        # Nobody here tonight is no cancellation either
        klaus._line("Bu akşam kütüphanede kimse yok, sessiz.", [MARIA])
        maria._hear_social([[KLAUS, "Bu akşam kütüphanede kimse yok, sessiz.", MARIA]])
        maria.scratch.curr_time = at(19, 0)
        self.assertTrue([a for a in cs.appointments_due(maria.scratch) if a["with"] == KLAUS])


# --------------------------------------------------------------------------- 5. sleep

class FallingAsleepTest(Town):
    """Maria (sleep hours 01-09) "uykuya dalıyor" at 22:47 for 120 min: night sleep."""

    def maria(self, when):
        s = make_persona(MARIA).scratch
        s.temperament = {"sleep_hours": [1, 9]}
        s.curr_time = when
        return s

    def test_falling_asleep_late_is_the_night(self):
        for when, desc in ((at(22, 47), "odasına dönüp yatağına uzanıp uykuya dalıyor"),
                           (at(23, 10), "kanepede uyuyakalıyor"),
                           (at(22, 30), "yatağına uzanıp uyuyor")):
            self.assertTrue(needs.is_night_sleep(self.maria(when), desc, 120), desc)

    def test_a_nap_is_still_a_nap(self):
        self.assertFalse(needs.is_night_sleep(self.maria(at(14, 0)),
                                              "kanepede uykuya dalıyor", 30))
        self.assertFalse(needs.is_night_sleep(self.maria(at(22, 47)),
                                              "yatağında telefonuna bakıp dinleniyor", 60))

    def test_the_step_dreams(self):
        p = make_persona(MARIA, (15, 1))
        s = p.scratch
        s.temperament = {"sleep_hours": [1, 9]}
        s.act_description, s.act_address = "mutfakta atıştırmalık alıyor", DORM
        s.act_start_time, s.act_duration = at(22, 37), 5
        p.a_mem = mock.Mock()
        mover(p, [])
        counting_client(p, StepResponse(continuing=False, action=ActionDecision(
            description="odasına dönüp yatağına uzanıp uykuya dalıyor", duration_minutes=120,
            sector="Dorm", arena="common room", game_object="sofa", emoji="😴",
            event=(MARIA, "is", "sleeping")), social=SocialDecision(False, None, None)))
        move(p, Ville(), {MARIA: p}, at(22, 47))
        p.unified_client.compact_for_sleep.assert_awaited_once()


# --------------------------------------------------------------------------- 6. greeting

class GreetingOpensTheSceneTest(Town):
    """reach-90 5: 09:45, five lines into the talk, the order nudge gave "Hoş geldin"."""

    def isabella_with_maria(self, chat):
        patcher = mock.patch.object(money, "OWNERS", OWNERS)
        patcher.start()
        self.addCleanup(patcher.stop)
        isa = resident(ISA, COUNTER, at(9, 45))
        isa.scratch.act_description = "tezgahın arkasında parti listesini yazıyor"
        isa.scratch.job = {"owns": ["Hobbs Cafe"]}
        isa._in_room = [MARIA]
        maria = wallet(MARIA, "Hobbs Cafe'de bir masaya oturup ödevini açıyor", CAFE,
                       at=at(9, 43))
        money.update(maria, OWNERS)
        self.assertTrue(money.unserved(isa.scratch))
        if chat:
            talking(isa, MARIA, chat)
        return cs.build_step_prompt(isa, [], [(MARIA, "ödev yapıyor", 6)], {})

    def test_in_the_talk_the_nudge_says_so(self):
        text = self.isabella_with_maria([
            [MARIA, "Yarınki parti listesi mi? Umarım pastayı unutmamışsındır.", ISA],
            [ISA, "Pastayı unutur muyum hiç! Yarın saat beşte kafede parti var.", MARIA],
            [MARIA, "Beşte oradayım, söz.", ISA],
            [ISA, "Söz verdin, bahane yok!", MARIA],
            [MARIA, "Sessiz köşe mi? Bu bir kütüphane sözleşmesi gibi, bozmam.", ISA]])
        self.assertIn("zaten konuşuyorsunuz", text)
        self.assertNotIn("az önce geldi", text)

    def test_without_a_talk_she_just_came(self):
        text = self.isabella_with_maria(None)
        self.assertIn("az önce geldi", text)
        self.assertNotIn("zaten konuşuyorsunuz", text)

    def test_the_walk_up_says_so_too(self):
        self.isabella_with_maria([[MARIA, "Beşte oradayım, söz.", ISA],
                                  [ISA, "Söz verdin, bahane yok!", MARIA]])
        isa = cs._town[ISA]
        isa._approaching = MARIA
        maria = make_persona(MARIA, (2, 1))
        isa.scratch.curr_tile = (1, 1)
        self.assertTrue(isa._approach_is_over({ISA: isa, MARIA: maria}, [(MARIA, "x", 1)]))
        self.assertIn("zaten konuşuyorsunuz", isa._arrival_context)


if __name__ == "__main__":
    import unittest
    unittest.main()
