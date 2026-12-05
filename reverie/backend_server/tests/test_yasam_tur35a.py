"""Regression tests for run 28 (hakem-kosu28 new top 8 #1 persona side, #7, #8 and the scorer
flag on missed breakfasts), round B35a. Sentences are the run's own (kosu28.log, movement/,
feelings.log 9). No real Claude calls.

#1: Klaus's 18:01 "Cevabı kahveden sonra yurtta söylerim" was no promise (PROMISE_RE), so
nothing reminded him and the evening stayed empty. "Göreceğiz, gelirim" read as a yes.
Run 27 10:05: a second invitation the same day wiped the first one's answer.
#7: 21:25 "Kitabını bırakıp yatağına uzanıyor ve uyuyor" (fatigue 90, 120 min) was a nap:
putting the book down counted as reading in bed, "uzanıyor ve uyuyor" as no falling asleep.
Breakfast: Klaus's morning slot was "kahvesini içip kütüphaneye yürüyor"; nothing asked for
food before hunger 85 (10:43).
#8: 11:03 Maria's held lines were dropped unknown to her, and at 11:03:50 she felt Klaus
"duymazdan geldi" about a question his only line since was said in the same step as.
Run 29 (hakem-kosu29 #1, #6): 11:26:00 Isabella's "Klaus kütüphaneye giderken tezgâhın
arkasına geçip kafeyi toparlıyor" walked her to the library (B34a, _said_destination); 15:32
Klaus's "tostu bitirince uzatırım" was no promise."""

import datetime
from types import SimpleNamespace as N
from unittest import mock

from persona import emotions, needs
from persona.persona import _answer
from persona.prompt_template import claude_structure as cs
from tests.test_yasam_tur5 import item
from tests.test_yasam_tur9a import COUNTER, ISA, KLAUS, MARIA
from tests.test_yasam_tur9b import at
from tests.test_yasam_tur14b import Town, resident
from tests.test_yasam_tur30b import MAZE, decision

SEC = datetime.timedelta(seconds=10)
MIN = datetime.timedelta(minutes=1)
CAFE_SEAT = "the Ville:Hobbs Cafe:cafe:cafe customer seating"
KLAUS_BED = "the Ville:Dorm for Oak Hill College:Klaus Mueller's room:bed"
LIBRARY = "the Ville:Oak Hill College:library:library table"


def say(p, text, to, when):
    p.scratch.curr_time = when
    with mock.patch("persona.persona.cli"):
        p._line(text, to)


# --------------------------------------------------------------------------- hakem #1

YURTTA = ("Yolun açık olsun Maria. Cevabı kahveden sonra yurtta söylerim, bu kadar hızlı "
          "kaçmana izin verecek değilim.")


class TellingAndVisitingArePromisesTest(Town):
    """#1: 18:01 Klaus to Maria, then 4 h 43 min without a line."""

    def klaus(self):
        return resident(KLAUS, CAFE_SEAT, at(18, 1))

    def promises(self, text, to=MARIA, klaus=None):
        klaus = klaus or self.klaus()
        say(klaus, text, to, at(18, 1))
        return [p for p in getattr(klaus.scratch, "promises", None) or [] if p["to"] == to]

    def test_klaus_tells_her_later_is_a_promise(self):
        self.assertEqual(len(self.promises(YURTTA)), 1)

    def test_it_is_recalled_after_half_an_hour(self):
        klaus = self.klaus()
        self.promises(YURTTA, klaus=klaus)
        klaus.scratch.curr_time = at(18, 31)
        with mock.patch.object(cs.forgetting, "forgets", return_value=False):  # a kept promise
            lines = cs._promise_lines(klaus.scratch)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("Maria, 18:01", lines[0])

    def test_other_ways_to_say_it(self):
        for text in ("Sonucu sana haber veririm.", "Akşam yanına gelirim.",
                     "Çıkışta kafeye uğrarım.", "Cevabını sonra söyleyeceğim.",
                     "Notları bitirince sana haber vereceğim."):
            self.assertEqual(len(self.promises(text)), 1, text)

    def test_not_promises(self):
        for text in ("Sana bir şey söyleyeyim mi?", "Yarın haber veririm.",
                     "Belki uğrarım.", "Göreceğiz, uğrarım.", "Görürüz, haber veririm.",
                     "Ne söyleyeceğimi bilemedim."):
            self.assertEqual(self.promises(text), [], text)

    def test_a_yes_to_an_invitation_is_no_errand(self):
        klaus = self.klaus()
        klaus.scratch.invited_by = {ISA: {"at": at(17, 59), "line": "Akşam partiye gelir misin?",
                                          "reply": None}}
        self.assertEqual(self.promises("Tamam, uğrarım.", to=ISA, klaus=klaus), [])
        self.assertEqual(klaus.scratch.invited_by[ISA]["reply"], "Tamam, uğrarım.")

    def test_a_bring_promise_in_a_yes_still_counts(self):
        klaus = self.klaus()
        klaus.scratch.invited_by = {ISA: {"at": at(17, 59), "line": "Akşam partiye gelir misin?",
                                          "reply": None}}
        self.assertEqual(len(self.promises("Tamam, sana kurabiye getiririm.", to=ISA,
                                           klaus=klaus)), 1)


class HandingOverLaterIsAPromiseTest(Town):
    """Run 29 #6: 15:32 "Kaynaklar çantada, tostu bitirince uzatırım"; the sources stayed in
    the bag until 20:51."""

    klaus = TellingAndVisitingArePromisesTest.klaus
    promises = TellingAndVisitingArePromisesTest.promises

    def test_handing_over_later(self):
        for text in ("Kaynaklar çantada, tostu bitirince uzatırım.",
                     "Notları sana birazdan uzatacağım.", "Kahveni masana götürürüm.",
                     "Kitabı çıkışta masana götüreceğim."):
            self.assertEqual(len(self.promises(text)), 1, text)

    def test_kept_by_handing_it_over(self):
        klaus = self.klaus()
        self.promises("Kaynaklar çantada, tostu bitirince uzatırım.", klaus=klaus)
        klaus.scratch.curr_time = at(18, 10)
        klaus._keep_promises("Maria'ya kaynakları uzatıyor", [MARIA])
        self.assertTrue(klaus.scratch.promises[-1]["done"])


class WeWillSeeIsAMaybeTest(Town):
    """#1: "Göreceğiz, gelirim" is no yes."""

    def test_answer(self):
        self.assertEqual(_answer("Göreceğiz, gelirim."), "belki dedi")
        self.assertEqual(_answer("Görürüz, belki uğrarım."), "belki dedi")
        self.assertEqual(_answer("Tamam, gelirim."), "kabul etti")

    def offer_and_answer(self, reply):
        klaus = resident(KLAUS, CAFE_SEAT, at(15, 50))
        klaus.scratch.curr_time = at(15, 50)
        klaus._hear_social([[ISA, "Klaus, beşte Hobbs Cafe'de buluşalım mı?", KLAUS]])
        self.assertIn(ISA, klaus.scratch.appointment_offers, "precondition: an offer")
        say(klaus, reply, ISA, at(15, 51))
        return getattr(klaus.scratch, "appointments", None) or []

    def test_we_will_see_books_nothing(self):
        self.assertEqual(self.offer_and_answer("Göreceğiz, gelirim."), [])

    def test_a_yes_books_it(self):
        self.assertEqual(len(self.offer_and_answer("Tamam, gelirim.")), 1)


class SecondInvitationKeepsTheAnswerTest(Town):
    """Run 27, 10:05: Maria answered at 09:34 and 09:55:30; Isabella's 09:56 "Gelirsen kekin
    yarısı hâlâ senin" wiped it and TODAY said "henüz cevap vermedi"."""

    def scene(self):
        isa = resident(ISA, CAFE_SEAT, at(9, 30))
        say(isa, "Maria, bu akşam partiye gelir misin?", MARIA, at(9, 30))
        isa.scratch.curr_time = at(9, 55)
        isa._hear_social([[MARIA, "Ödevim çökerse gelirim.", ISA]])
        self.assertEqual(isa.scratch.invites[MARIA]["answer"], "kabul etti", "precondition")
        say(isa, "Gelirsen kekin yarısı hâlâ senin.", MARIA, at(9, 56))
        return isa

    def test_the_answer_survives_the_second_invitation(self):
        inv = self.scene().scratch.invites[MARIA]
        self.assertEqual(inv["at"], at(9, 56))
        self.assertEqual(inv["answer"], "kabul etti")
        self.assertEqual(inv["reply"], "Ödevim çökerse gelirim.")

    def test_todays_ledger_has_no_silence(self):
        isa = self.scene()
        isa.scratch.curr_time = at(10, 5)
        self.assertNotIn("henüz cevap vermedi", cs.today_so_far(isa))

    def test_a_reply_to_the_second_one_is_read(self):
        isa = self.scene()
        isa.scratch.curr_time = at(9, 57)
        isa._hear_social([[MARIA, "Hayır, gelemem.", ISA]])
        inv = isa.scratch.invites[MARIA]
        self.assertEqual(inv["answer"], "reddetti")
        self.assertEqual(inv["reply"], "Hayır, gelemem.")

    def test_hours_later_it_is_a_new_invitation(self):
        isa = self.scene()
        say(isa, "Maria, akşam oyun gecesine de gelir misin?", MARIA, at(17, 0))
        self.assertIsNone(isa.scratch.invites[MARIA]["answer"])
        self.assertIsNone(isa.scratch.invites[MARIA].get("reply"))

    def test_a_new_day_starts_fresh(self):
        isa = self.scene()
        say(isa, "Maria, bu akşam da gelir misin?", MARIA, at(9, 30) + datetime.timedelta(days=1))
        self.assertIsNone(isa.scratch.invites[MARIA]["answer"])
        self.assertIsNone(isa.scratch.invites[MARIA].get("reply"))


# --------------------------------------------------------------------------- run 29 #1

def sector(tile):
    return MAZE.access_tile(tile)["sector"]


class OnlyOnesOwnWalkGoesTest(Town):
    """hakem-kosu29 #1: 11:26:00 at (75,21) behind the counter; she walked to (118,30), Maria
    waited 13 min for her order."""

    def isabella(self):
        now = at(11, 26)
        isa = resident(ISA, COUNTER, now, tile=(75, 21))
        resident(KLAUS, "the Ville:Hobbs Cafe:cafe:cafe customer seating", now, tile=(77, 22))
        resident(MARIA, "the Ville:Hobbs Cafe:cafe:cafe customer seating", now, tile=(78, 22))
        s = isa.scratch
        s.act_description = "tezgâhın arkasında Klaus'un siparişini hazırlıyor"
        s.planned_path, s.act_path_set = [], False
        self.assertEqual(sector((75, 21)), "Hobbs Cafe", "precondition: in the cafe")
        return isa

    def walk(self, text):
        isa = self.isabella()
        with mock.patch("persona.persona.cli"):
            isa._process_step_response(
                decision(text, "Hobbs Cafe", "cafe", "behind the cafe counter"), MAZE,
                dict(cs._town), [])
        return isa.scratch

    def test_his_walk_is_not_hers(self):
        for text in ("Klaus kütüphaneye giderken tezgâhın arkasına geçip kafeyi toparlıyor",
                     "Klaus kütüphaneye dönünce tezgâhın arkasına geçip bardakları yıkıyor",
                     "Maria'nın yurda dönüşünü izleyip tezgâhın arkasına geçiyor"):
            s = self.walk(text)
            self.assertEqual(s.act_address, COUNTER, text)
            self.assertFalse(any(sector(t) != "Hobbs Cafe" for t in s.planned_path or []), text)

    def test_her_own_walk_still_goes(self):
        for text in ("Klaus'la birlikte kütüphaneye yürüyor",
                     "Klaus'a el sallayıp kütüphaneye doğru yürüyor",
                     "Klaus ile kütüphaneye gidiyor",
                     "kafeden çıkıp kütüphaneye yürüyor"):
            s = self.walk(text)
            self.assertEqual(s.act_address, "the Ville:Oak Hill College:library", text)


# --------------------------------------------------------------------------- hakem #7

BOOK_DOWN = "Kitabını bırakıp yatağına uzanıyor ve uyuyor"


def klaus_in_bed(when, act, fatigue):
    return N(name=KLAUS, curr_time=when, needs_time=when, act_description=act,
             act_address=KLAUS_BED, temperament={"sleep_hours": [23, 7]}, planned_path=[],
             on_site=True, needs={"hunger": 30.0, "fatigue": fatigue, "bladder": 10.0},
             needs_alerted=set())


class PuttingTheBookDownIsSleepTest(Town):
    """#7: 21:25:10 at fatigue 90, act_duration 120: no dream, no compaction."""

    def test_the_runs_night(self):
        s = klaus_in_bed(at(21, 25), BOOK_DOWN, 90.0)
        self.assertTrue(needs.is_night_sleep(s, BOOK_DOWN, 120))

    def test_lying_down_and_sleeping_late_is_the_night_not_worn_out(self):
        for act in ("yatağına uzanıyor ve uyuyor", "yatağına giriyor ve uyuyor"):
            s = klaus_in_bed(at(21, 30), act, 50.0)
            self.assertTrue(needs.is_night_sleep(s, act, 120), act)
        s = klaus_in_bed(at(21, 30), "yatağına uzanıyor ve uyuyamıyor", 50.0)
        self.assertFalse(needs.is_night_sleep(s, "yatağına uzanıyor ve uyuyamıyor", 120))

    def test_put_down_closes_the_book(self):
        for act in ("kitabını bırakıp yatağına uzanıyor", "kitabını kapatıp yatağına uzanıyor",
                    "kitabını komodine bırakıp yatağına uzanıyor",
                    "telefonunu bırakıp yatağına uzanıyor, gözlerini kapatıyor"):
            self.assertTrue(needs.is_asleep(klaus_in_bed(at(23, 30), act, 50.0), act), act)

    def test_reading_in_bed_is_still_awake(self):
        for act in ("yatağına uzanıp kitabını okuyor", "kitabını alıp yatağına uzanıyor",
                    "yatağına uzanıp telefonuna bakıyor",
                    "kitap okurken telefonunu bırakıp yatağına uzanıyor"):
            self.assertFalse(needs.is_asleep(klaus_in_bed(at(23, 30), act, 50.0), act), act)


# --------------------------------------------------------------------------- breakfast

class BreakfastIsAskedForTest(Town):
    """Scorer flag: Klaus woke at 07:00 (hunger 30), made a coffee and wrote in the library
    until hunger 83 walked him out at 10:43; Maria's first food was at 11:11."""

    def klaus(self):
        klaus = resident(KLAUS, KLAUS_BED, at(6, 59))
        s = klaus.scratch
        s.act_description, s.act_start_time, s.act_duration = "yatakta uyuyor", at(5, 0), 120
        s.temperament = {"sleep_hours": [23, 7]}
        s.needs, s.needs_time, s.needs_alerted = ({"hunger": 30.0, "fatigue": 10.0,
                                                  "bladder": 10.0}, at(6, 59), set())
        needs.update(s)
        return klaus

    def go(self, klaus, when, act, address=LIBRARY):
        s = klaus.scratch
        s.curr_time, s.act_description, s.act_address = when, act, address
        s.act_start_time, s.planned_path = when, []
        needs.update(s)
        return needs.urgent(s)

    def test_an_hour_after_waking_without_food(self):
        klaus = self.klaus()
        self.assertFalse(self.go(klaus, at(7, 5), "kahvesiyle kütüphaneye yürüyor"))
        self.assertFalse(self.go(klaus, at(7, 30), "kütüphane masasında makalesini yazıyor"))
        self.assertTrue(self.go(klaus, at(8, 1), "kütüphane masasında makalesini yazıyor"))
        self.assertIn("kahvaltı", needs.breakfast_line(klaus.scratch))
        self.assertFalse(self.go(klaus, at(8, 30), "kütüphane masasında makalesini yazıyor"),
                         "once a morning")

    def test_said_to_him(self):
        klaus = self.klaus()
        self.go(klaus, at(7, 30), "kütüphane masasında makalesini yazıyor")
        s = klaus.scratch
        s.curr_time = at(8, 1)
        with mock.patch("persona.persona.cli"):
            self.assertIsNone(klaus._should_skip_llm_call(False, [], [], MAZE, {KLAUS: klaus}))
        self.assertIn(needs.breakfast_line(s), klaus._notes)

    def test_not_after_breakfast(self):
        klaus = self.klaus()
        self.go(klaus, at(7, 10), "mutfakta kahvaltı yapıyor",
                "the Ville:Dorm for Oak Hill College:kitchen:refrigerator")
        self.go(klaus, at(7, 25), "mutfakta kahvaltı yapıyor",
                "the Ville:Dorm for Oak Hill College:kitchen:refrigerator")
        self.assertFalse(self.go(klaus, at(8, 30), "kütüphane masasında makalesini yazıyor"))

    def test_not_while_still_full(self):
        klaus = self.klaus()
        klaus.scratch.needs["hunger"] = 5.0
        self.assertFalse(self.go(klaus, at(8, 1), "kütüphane masasında makalesini yazıyor"))

    def test_not_at_noon(self):
        klaus = self.klaus()
        klaus.scratch.needs["hunger"] = 0.0
        self.go(klaus, at(7, 5), "kütüphane masasında makalesini yazıyor")
        self.assertFalse(self.go(klaus, at(12, 10), "kütüphane masasında makalesini yazıyor"))


# --------------------------------------------------------------------------- hakem #8

QUESTION = ("Klaus, kurabiye beklemesi kuantum gibi, ölçene kadar belli değil. Bir de ödevde "
            "takıldığım bir soru var: ölçüm yapınca sistem neden tek bir duruma çöküyor?")
HIS = ("Maria, sen de mi buraya geldin? Isabella'nın kurabiyesinin ne zaman çıkacağını bilen "
       "var mı?")
HELD = ("Sabahtan beri sadece kahve mi? Fiziksel olarak sürdürülemez, enerji lazım. Bu arada "
        "ölçüm sorumu unutma, cevabı kurabiyeyle birlikte bekliyorum.")
REBUFF = "Klaus sorumu duymazdan gelip kurabiyeye döndü, biraz küçüldüm"
GROUP = "560e6f42"


def after_talk(p, people):
    m = emotions.mind(p)
    with mock.patch.object(m, "feel", wraps=m.feel) as fed, \
            mock.patch.object(emotions, "cli") as cli:
        p.feel_after_talk(people)
    return fed.call_count, [str(c.args[0]) for c in cli.print_info.call_args_list]


class DroppedHeldLineIsKnownTest(Town):
    """#8: step 2182 Maria's HELD waited a step, 2183 "answered afresh; the held line is
    dropped"; she was never told, and the line still counted as said to Klaus."""

    def scene(self):
        t0 = at(11, 3) + 3 * SEC
        maria = resident(MARIA, CAFE_SEAT, t0, tile=(76, 22))
        klaus = resident(KLAUS, CAFE_SEAT, t0, tile=(77, 22))
        people = {MARIA: maria, KLAUS: klaus}
        say(maria, QUESTION, KLAUS, t0)  # said, heard (step 2181)
        emotions._note_said(maria)
        klaus.scratch.curr_time = t0 + SEC
        emotions.hear(maria, [(KLAUS, HIS)])
        maria.scratch.chat = [[MARIA, QUESTION, KLAUS], [KLAUS, HIS, MARIA]]
        say(maria, HELD, KLAUS, t0 + SEC)  # step 2182: held (_talked_over)
        emotions._note_said(maria)
        maria.scratch.chat = maria.scratch.chat[:-1]
        maria._queued_lines = (GROUP, [[MARIA, HELD, KLAUS]])
        after_talk(maria, people)  # end of step 2182
        maria.scratch.curr_time = t0 + 2 * SEC
        return maria, klaus, people, t0

    def test_dropped_she_is_told(self):
        maria, _, people, _ = self.scene()
        maria._queued_lines = None  # _say_queued dropped it (step 2183)
        after_talk(maria, people)
        notes = getattr(maria, "_notes", None) or []
        self.assertEqual(len(notes), 1, notes)
        self.assertIn("Klaus", notes[0])
        self.assertIn("ölçüm sorumu unutma", notes[0])

    def test_dropped_it_is_not_her_last_line_to_him(self):
        maria, _, people, t0 = self.scene()
        maria._queued_lines = None
        after_talk(maria, people)
        self.assertEqual(emotions._note_said(maria)[KLAUS], t0)

    def test_no_silence_about_it(self):
        maria, _, people, _ = self.scene()
        maria._queued_lines = None
        maria._feel_later = ([item(event="disappointment", target=KLAUS,
                                   summary="Klaus'a sorumu hatırlattım, cevap vermedi")],
                             {KLAUS}, set())
        count, logged = after_talk(maria, people)
        self.assertEqual(count, 0, logged)

    def test_said_next_step_nothing_is_told(self):
        maria, _, people, t0 = self.scene()
        maria._queued_lines = None
        maria.scratch.chat = maria.scratch.chat + [[MARIA, HELD, KLAUS]]  # _say_queued said it
        after_talk(maria, people)
        self.assertFalse(getattr(maria, "_notes", None))
        self.assertEqual(emotions._note_said(maria)[KLAUS], t0 + SEC)

    def test_said_as_she_left_nothing_is_told(self):
        maria, _, people, _ = self.scene()
        maria._queued_lines = None
        maria.scratch.chat = None  # the talk ended (_say_held, end_conversation)
        maria.left_talk(GROUP, [[MARIA, QUESTION, KLAUS], [KLAUS, HIS, MARIA],
                                [MARIA, HELD, KLAUS]])
        after_talk(maria, people)
        self.assertFalse(getattr(maria, "_notes", None))


class NotIgnoredBeforeHeCouldAnswerTest(Town):
    """#8: 11:03:50 rebuff (feelings.log 9): Klaus's only line after her question (11:03:30)
    was said in the same step; his next line came at 11:04."""

    def scene(self, his_line_at, now):
        t0 = at(11, 3) + 3 * SEC
        maria = resident(MARIA, CAFE_SEAT, t0, tile=(76, 22))
        klaus = resident(KLAUS, CAFE_SEAT, t0, tile=(77, 22))
        people = {MARIA: maria, KLAUS: klaus}
        say(maria, QUESTION, KLAUS, t0)
        say(klaus, HIS, MARIA, his_line_at)
        maria.scratch.curr_time = now
        maria._feel_later = ([item(event="rebuff", summary=REBUFF, target=KLAUS)],
                             {KLAUS}, set())
        return maria, people, t0

    def test_his_line_of_the_same_step_is_no_dodge(self):
        t0 = at(11, 3) + 3 * SEC
        maria, people, _ = self.scene(t0, t0 + 2 * SEC)
        count, logged = after_talk(maria, people)
        self.assertEqual(count, 0, logged)
        self.assertTrue(any("not spoken since" in x for x in logged), logged)

    def test_a_dodge_after_hearing_it_is_felt(self):
        t0 = at(11, 3) + 3 * SEC
        maria, people, _ = self.scene(t0 + 3 * SEC, t0 + 8 * SEC)
        self.assertEqual(after_talk(maria, people)[0], 1)

    def test_minutes_of_silence_are_felt(self):
        t0 = at(11, 3) + 3 * SEC
        maria, people, _ = self.scene(t0, t0 + 4 * MIN)
        self.assertEqual(after_talk(maria, people)[0], 1)

    def test_other_feelings_about_him_count(self):
        t0 = at(11, 3) + 3 * SEC
        maria, people, _ = self.scene(t0, t0 + 2 * SEC)
        maria._feel_later = ([item(event="joy", summary="Klaus da kafeye gelmiş", target=KLAUS,
                                   valence=0.4)], {KLAUS}, set())
        self.assertEqual(after_talk(maria, people)[0], 1)

    def test_laughed_off_and_relieved_counts(self):
        t0 = at(11, 3) + 3 * SEC
        maria, people, _ = self.scene(t0, t0 + 2 * SEC)
        maria._feel_later = ([item(event="relief", target=KLAUS, valence=0.3,
                                   summary="Klaus sabahki unutkanlığımı şakayla geçiştirdi; "
                                           "biraz gönlüm ferahladı.")], {KLAUS}, set())
        self.assertEqual(after_talk(maria, people)[0], 1)

    def test_in_the_step_itself(self):
        t0 = at(11, 3) + 3 * SEC
        maria, people, _ = self.scene(t0, t0 + 2 * SEC)
        maria._feel_later = None
        kept = maria._early_ignored([item(event="rebuff", summary=REBUFF, target=KLAUS)],
                                    people)
        self.assertEqual(kept, [])

