"""Regression tests for inceleme-b31 #3-#6 (code a21ef7a), round B32b: "kahve iyi gelir"
read as an invitation made Maria's polite no Isabella's wound; a line to someone out of
earshot that was never said ("davet ettim") was felt when no walk over carried it; a null
wake_up_hour stretched a 01:30 bed to the next midnight (22.5 h); a visitor's message waited
in the inbox the whole night. Sentences are the runs' own (olcum/kosu*.log). No real Claude
calls."""

import asyncio
import datetime
from unittest import mock

from persona import emotions
from tests.test_persona import make_persona
from tests.test_yasam_davranis import quiet_body
from tests.test_yasam_tur5 import item
from tests.test_yasam_tur9a import COUNTER, ISA, KLAUS, MARIA
from tests.test_yasam_tur9b import at
from tests.test_yasam_tur14b import Town, resident
from tests.test_yasam_tur30b import MARIA_DESK, DORM, MAZE, client, decision, run_move, stub_world
from tests.test_yasam_tur31b import ISA_BED, TRYING

SEC = datetime.timedelta(seconds=10)
MIN = datetime.timedelta(minutes=1)
HOUR = datetime.timedelta(hours=1)
INVITE = "Klaus, bu akşam pub'a gelir misin?"
EARLY = "Klaus'u pub'a davet ettim, ne diyecek merak ediyorum"
MARIA_LIFESTYLE = ("Maria Lopez goes to bed around 2am, awakes up around 9am, eats dinner "
                   "around 6pm.")


# --------------------------------------------------------------------------- #3

class GelirIsNoInvitationTest(Town):
    """#3: NOT_SERVICE_RE's bare `gel` took "iyi gelir", "hoş geldin", "gelsin" for a plan."""

    def felt(self, p, line, speaker):
        """(as tests.test_yasam_tur31b.DeferralIsNoWoundTest)"""
        p.scratch.curr_time = at(12, 16)
        emotions.hear(p, [(speaker, line)])
        p.scratch.curr_time = at(12, 16) + 3 * SEC
        m = emotions.mind(p)
        with mock.patch.object(m, "feel", wraps=m.feel) as fed, \
                mock.patch.object(emotions, "cli"):
            emotions.feel(p, [item(event="rebuff", summary="ikramı erteledi", target=speaker)])
        return fed.call_count

    def owner(self):
        isa = make_persona(ISA)
        isa.scratch.job = {"owns": ["Hobbs Cafe"]}
        isa.scratch.act_address = COUNTER
        return isa

    def test_iyi_gelir_is_still_a_polite_no(self):
        for line in ("Yok teşekkürler, kahve iyi gelir ama tokum.",
                     "Hoş geldin demek istedim; yok teşekkürler, tokum.",
                     "Yok, sağ ol; kurabiye sonra gelsin, şimdilik kalsın."):
            self.assertEqual(self.felt(self.owner(), line, MARIA), 0, line)

    def test_invitation_noes_still_hurt(self):
        for line in ("Partiye gelemem, sağ ol, bir dahakine.",
                     "Bu akşam gelemiyorum, teşekkürler.",
                     "Gelmeyeceğim, sağ ol, bir dahakine.",
                     "Kaynakçayı bitirmezsem hiç gelemem, teşekkürler."):
            self.assertEqual(self.felt(self.owner(), line, MARIA), 1, line)

    def test_the_pattern(self):
        hits = ("gel", "Gel otur", "gelemem", "gelemiyorum", "gelmem", "gelmeyeceğim",
                "gelemeyeceğim", "gelmek isterdim", "gelirim", "geleceğim",
                "Yarın geliyorum", "gelirsin değil mi", "gelir misin", "gelebilir misin")
        misses = ("iyi gelir", "hoş geldin", "gelsin", "geldi", "gelen", "gelecek hafta", "çayın geliyor",
                  "Maria gelirse", "gelince")
        for text in hits:
            self.assertTrue(emotions.NOT_SERVICE_RE.search(text), text)
        for text in misses:
            self.assertFalse(emotions.NOT_SERVICE_RE.search(text), text)


# --------------------------------------------------------------------------- #4

class UnsaidLineTest(Town):
    """#4: the line to Klaus out of earshot not said this step is not felt as said, whether
    the step starts a walk over, the walk over was spent, or the tries ran out."""

    def maria(self, now):
        maria = resident(MARIA, MARIA_DESK, now, tile=(125, 54))
        maria.scratch.act_description = "odasında bilgisayarında oyun oynayıp fizik videoları izliyor"
        klaus = resident(KLAUS, DORM + ":kitchen:refrigerator", now, tile=(123, 46))
        stub_world(maria, [(KLAUS, ("is", "x"), 8)])
        return maria, {MARIA: maria, KLAUS: klaus}

    def unsaid(self, maria, people, now, response):
        client(maria, response)
        maria._should_skip_llm_call = lambda *a: None
        maria.scratch.curr_time = now
        tiles = {n: q.scratch.curr_tile for n, q in people.items()}
        with quiet_body(), mock.patch("persona.persona.emotions.feel") as feel, \
                mock.patch("persona.persona.cli"):
            asyncio.run(maria.move(MAZE, people, tiles, maria.scratch.curr_tile, now))
        return feel.call_args.kwargs.get("unsaid")

    def response(self):
        response = decision("odasından çıkıp Klaus'un yanına gidiyor", "Dorm for Oak Hill College",
                            "Maria Lopez's room", "desk", line=INVITE, target=KLAUS)
        response.feelings = [item(event="worry", summary=EARLY, target=KLAUS)]
        return response

    def test_the_first_step_of_a_walk_over(self):
        now = at(21, 25) + 5 * SEC
        maria, people = self.maria(now)
        self.assertEqual(self.unsaid(maria, people, now, self.response()), KLAUS)

    def test_out_of_tries_the_line_is_unsaid(self):
        now = at(21, 25) + 5 * SEC
        maria, people = self.maria(now)
        maria._approach_tries = {KLAUS: (2, now - MIN)}
        self.assertEqual(self.unsaid(maria, people, now, self.response()), KLAUS)

    def test_a_spent_walk_over_leaves_it_unsaid(self):
        from persona.prompt_template.claude_structure import SocialDecision, StepResponse
        now = at(21, 25) + 5 * SEC
        maria, people = self.maria(now)
        maria._line_walks = {KLAUS: (maria.scratch.act_start_time, now - MIN)}
        response = StepResponse(continuing=True, social=SocialDecision(True, KLAUS, INVITE),
                                feelings=[item(event="worry", summary=EARLY, target=KLAUS)])
        self.assertEqual(self.unsaid(maria, people, now, response), KLAUS)

    def test_a_line_said_in_earshot_is_said(self):
        now = at(21, 25) + 5 * SEC
        maria, people = self.maria(now)
        people[KLAUS].scratch.curr_tile = (126, 54)
        people[KLAUS].scratch.act_address = MARIA_DESK
        maria._same_room = lambda *a: True
        self.assertIsNone(self.unsaid(maria, people, now, self.response()))
        self.assertEqual(maria.scratch.chat[-1][1], INVITE, "precondition: the line is said")


# --------------------------------------------------------------------------- #5

class WakeHourTest(Town):
    """#5: bootstrap scratch's null wake_up_hour made _wake_time midnight."""

    def sleeper(self, start, wake_up_hour=None, temperament=None, lifestyle=None):
        maria = resident(MARIA, DORM + ":Maria Lopez's room:bed", start)
        s = maria.scratch
        s.wake_up_hour, s.lifestyle = wake_up_hour, lifestyle
        s.temperament = temperament
        s.act_description, s.act_start_time, s.act_duration = "yatakta uyuyor", start, 30
        return maria

    def test_the_wake_hour_comes_from_the_temperament(self):
        maria = self.sleeper(at(1, 30), temperament={"sleep_hours": [1, 9]})
        self.assertEqual(maria._wake_time(), at(9, 0))

    def test_else_from_the_lifestyle(self):
        maria = self.sleeper(at(1, 30), lifestyle=MARIA_LIFESTYLE)
        self.assertEqual(maria._wake_time(), at(9, 0))

    def test_else_seven(self):
        maria = self.sleeper(at(1, 30))
        self.assertEqual(maria._wake_time(), at(7, 0))

    def test_a_planned_hour_is_kept(self):
        maria = self.sleeper(at(1, 30), wake_up_hour=8, temperament={"sleep_hours": [1, 9]})
        self.assertEqual(maria._wake_time(), at(8, 0))

    def test_a_01_30_bed_ends_in_the_morning(self):
        maria = self.sleeper(at(1, 30), temperament={"sleep_hours": [1, 9]})
        maria._sleep_the_night()
        self.assertEqual(maria.scratch.act_duration, 450)

    def test_the_night_is_ten_hours_at_most(self):
        maria = self.sleeper(at(21, 0), wake_up_hour=9)
        maria._sleep_the_night()
        self.assertEqual(maria.scratch.act_duration, 600)

    def test_sleep_till_wake_up_reads_the_hour_too(self):
        maria = self.sleeper(at(0, 0), temperament={"sleep_hours": [1, 9]})
        maria.scratch.curr_time = at(5, 0)
        maria.scratch.needs = {}
        with mock.patch("persona.persona.cli"):
            got = maria._sleep_till_wake_up(MAZE, {MARIA: maria})
        self.assertIsNotNone(got)
        self.assertEqual(maria.scratch.act_duration, 240)


# --------------------------------------------------------------------------- #6

class VisitorWakesTest(Town):
    """#6: asleep in the night, the visitor's message waited till the morning."""

    def night(self):
        """(as tests.test_yasam_tur31b.DreamtNightLastsTest)"""
        isa = resident(ISA, ISA_BED, at(21, 47), tile=(73, 14))
        isa.scratch.living_area = "the Ville:Isabella Rodriguez's apartment:main room"
        stub_world(isa)
        calls = client(isa, decision(TRYING, "Isabella Rodriguez's apartment", "main room",
                                     "bed", minutes=60, emoji="😴"))
        run_move(isa, {ISA: isa}, at(21, 47) + 3 * SEC)
        return isa, calls

    def test_a_visitor_message_asks(self):
        isa, calls = self.night()
        isa.scratch.player_inbox = [("Ziyaretçi", "Uyuyor musun Isabella?")]
        del isa._should_skip_llm_call  # (run_move's stub of the first step)
        run_move(isa, {ISA: isa}, at(23, 0), skip=False)
        self.assertEqual(len(calls), 2, "the visitor's message is answered")

    def test_without_one_the_night_goes_on(self):
        isa, calls = self.night()
        del isa._should_skip_llm_call
        run_move(isa, {ISA: isa}, at(23, 0), skip=False)
        self.assertEqual(len(calls), 1)

    def test_at_midnight_too(self):
        isa = resident(ISA, ISA_BED, at(0, 0), tile=(73, 14))
        s = isa.scratch
        s.act_description, s.act_start_time, s.act_duration = "yatakta uyuyor", at(0, 0), 30
        s.needs = {}
        s.player_inbox = [("Ziyaretçi", "Merhaba")]
        with mock.patch("persona.persona.cli"):
            self.assertIsNone(isa._sleep_till_wake_up(MAZE, {ISA: isa}))


if __name__ == "__main__":
    import unittest
    unittest.main()
