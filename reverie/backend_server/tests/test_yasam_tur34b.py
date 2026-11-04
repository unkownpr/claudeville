"""Regression tests for run 27 (hakem-kosu27 new top 8 #2, #4, #6, #7, #8), round B34b.
Sentences, times and amounts are the run's own (conversations.jsonl, feelings.log 8, 35, 51,
63, limbic.db events 45-213). No real Claude calls.

#2: Isabella's 13:05:20 "Akşam 19:40'ta burada olsun" got Maria's "bir bakarım"; no hour was
agreed, yet she said "bana 19:40'ta geleceğine söz verdin" (17:12:40) and waited 19:38-20:18.
Her slot "Hobbs Cafe'de Maria Lopez'le ..." (full name) was invisible to planned_with.
#4/#8: "Klaus cevap vermedi" ten seconds after Maria's question (18:58:10), a 2.5 min pause at
the pool table (20:58:40), "Davetime Maria cevap vermedi" after two hedged answers (10:05).
#6: Klaus paid 60 TL twice and both talked about his "borç" for five hours.
#7: humor, conflict, need, companionship, obligation, rivalry had no limbic word."""

import datetime
from types import SimpleNamespace as N
from unittest import mock

from persona import emotions, money
from persona.prompt_template import claude_structure as cs
from tests.test_yasam_tur5 import item
from tests.test_yasam_tur9a import ISA, KLAUS, MARIA
from tests.test_yasam_tur14a import at
from tests.test_yasam_tur14b import Town, resident

SEC = datetime.timedelta(seconds=1)
CAFE = "the Ville:Hobbs Cafe:cafe:behind the cafe counter"
SEAT = "the Ville:Hobbs Cafe:cafe:cafe customer seating"
DORM = "the Ville:Dorm for Oak Hill College:common room:pool table"
MARIA_DESK = "the Ville:Dorm for Oak Hill College:Maria Lopez's room:desk"


def t(hour, minute, second=0):
    return at(hour, minute) + second * SEC


def fed(p, summary, target=KLAUS, present=(), event="rejection"):
    """(times limbic was fed, run-log lines) for one feeling."""
    m = emotions.mind(p)
    with mock.patch.object(m, "feel", wraps=m.feel) as feel, \
            mock.patch.object(emotions, "cli") as cli:
        emotions.feel(p, [item(event=event, summary=summary, target=target)], present=present)
    return feel.call_count, [str(c.args[0]) for c in cli.print_info.call_args_list]


# --------------------------------------------------------------------------- #4, #8

NO_ANSWER = "Klaus cevap vermedi, yine reddedilmiş gibi hissediyorum."
POOL_PAUSE = "Klaus'un cevap vermemesi sessiz kalmamıza yol açtı, bu beni rahatsız etti."


class NoSilenceBeforeTheAnswerTest(Town):
    """#4: 18:58:00 Maria "Klaus, bu akşam ortak salonda oyun oynayalım mı?", 18:58:10
    "Klaus cevap vermedi", 18:58:30 his answer; 20:56:00 her line at the pool table,
    20:58:40 "cevap vermemesi", 20:58:50 his "Vurdun mu?"."""

    def maria(self, now, said_at, address=MARIA_DESK):
        maria = resident(MARIA, address, now)
        maria._said_to = (said_at, {KLAUS})
        return maria

    def test_ten_seconds_after_the_question_is_dropped_with_a_log(self):
        maria = self.maria(t(18, 58, 10), t(18, 58))
        count, logged = fed(maria, NO_ANSWER)
        self.assertEqual(count, 0)
        self.assertTrue(any("Klaus" in x and "dropped" in x for x in logged), logged)

    def test_a_minute_after_with_no_answer_is_felt(self):
        maria = self.maria(t(18, 59, 30), t(18, 58))
        self.assertEqual(fed(maria, NO_ANSWER)[0], 1)

    def test_a_pause_at_the_shared_table_is_no_silence(self):
        maria = self.maria(t(20, 58, 40), t(20, 56), DORM)
        self.assertEqual(fed(maria, POOL_PAUSE, present={KLAUS})[0], 0)

    def test_a_long_silence_at_the_table_is_felt(self):
        maria = self.maria(t(21, 1), t(20, 56), DORM)
        self.assertEqual(fed(maria, POOL_PAUSE, present={KLAUS})[0], 1)

    def test_vermemesi_is_silence_and_waits_for_the_talk(self):
        self.assertTrue(emotions.waits_for_talk(item(summary=POOL_PAUSE, target=KLAUS)))

    def test_he_spoke_after_our_line(self):
        maria = self.maria(t(10, 1), t(10, 0))
        emotions.hear(maria, [(KLAUS, "Belki Maria, ama önce bu kitabı bitireyim.")])
        maria.scratch.curr_time = t(10, 10)
        count, logged = fed(maria, NO_ANSWER)
        self.assertEqual(count, 0)
        self.assertTrue(any("dropped" in x for x in logged), logged)

    def test_a_later_line_to_someone_else_keeps_the_time_of_ours(self):
        maria = self.maria(t(18, 58), t(18, 58))
        fed(maria, "kitabım güzel", target=None, event="joy")  # the step of her line
        maria._said_to = (t(18, 58, 5), {ISA})
        maria.scratch.curr_time = t(18, 58, 10)
        self.assertEqual(fed(maria, NO_ANSWER)[0], 0)

    def test_never_spoken_to_is_left_alone(self):
        maria = resident(MARIA, MARIA_DESK, t(18, 58, 10))
        self.assertEqual(fed(maria, NO_ANSWER)[0], 1)

    def test_an_answer_that_did_not_amuse_is_no_silence(self):
        # 13:53:10 "Esprim karşılık bulmadı": she answered, it is felt
        maria = self.maria(t(13, 53, 10), t(13, 53), SEAT)
        self.assertEqual(fed(maria, "Esprim karşılık bulmadı, Isabella güldürmedi.",
                             target=ISA)[0], 1)


class AReInvitationShowsTheEarlierHedgeTest(Town):
    """#8: 10:05 "Davetime Maria cevap vermedi": Maria answered at 09:34:10 and 09:55:30;
    Isabella's 09:56:00 "Gelirsen kekin yarısı hâlâ senin" was stored as a fresh invite
    with no reply, and TODAY SO FAR said "henüz cevap vermedi"."""

    def test_today_shows_her_hedge_not_no_answer(self):
        isa = resident(ISA, CAFE, t(9, 55, 30))
        emotions.hear(isa, [(MARIA, "Notlar ağır, evet. Ama fizik beni bir şeye bağlamayı çok "
                                    "seviyor, parti biraz kafa dağıtır belki.")])
        isa.scratch.invites = {MARIA: {"at": t(9, 56), "answer": None, "heard": 0}}
        isa.scratch.curr_time = t(10, 5)
        today = cs.today_so_far(isa)
        self.assertIn("davet ettin: Maria", today)
        self.assertNotIn("henüz cevap vermedi", today)
        self.assertIn("belki", today)
        self.assertIn("kesin değil", today)

    def test_no_line_from_her_is_still_no_answer(self):
        isa = resident(ISA, CAFE, t(9, 56))
        isa.scratch.invites = {MARIA: {"at": t(9, 56), "answer": None, "heard": 0}}
        isa.scratch.curr_time = t(10, 5)
        self.assertIn("henüz cevap vermedi", cs.today_so_far(isa))


# --------------------------------------------------------------------------- #7

class EveryLabelHasALimbicWordTest(Town):
    """#7: six labels warned "no limbic mapping" (6 of 65 feelings)."""

    LABELS = ("humor", "conflict", "need", "companionship", "obligation", "rivalry",
              "mizah", "çatışma", "ihtiyaç", "arkadaşlık", "yükümlülük", "rekabet")

    def test_each_maps_to_a_known_word(self):
        with mock.patch.object(emotions, "cli") as cli:
            for label in self.LABELS:
                out = emotions._english_event({"event": label})
                self.assertIn(out["event"], emotions.KNOWN_EVENTS, label)
        cli.print_warning.assert_not_called()

    def test_humor_is_funny(self):
        self.assertGreater(emotions._english_event({"event": "humor"}).get("humor", 0), 0)

    def test_obligation_then_rivalry_about_maria_are_two_feelings(self):
        # 20:42 obligation and 21:00 rivalry, both about Maria, both earned
        klaus = resident(KLAUS, DORM, t(20, 42))
        first = fed(klaus, "Maria sözümü hatırlattı, geri çekilemem", target=MARIA,
                    event="obligation")[0]
        klaus.scratch.curr_time = t(21, 0)
        second = fed(klaus, "Maria'nın meydan okuması canımı sıktı, kaybetmek istemiyorum",
                     target=MARIA, event="rivalry")[0]
        self.assertEqual((first, second), (1, 1))


# --------------------------------------------------------------------------- #6

PAID_KLAUS = [(t(11, 57, 30), "you paid 60 TL for sandviç at Hobbs Cafe"),
              (t(17, 10, 20), "you paid 60 TL for sandviç at Hobbs Cafe")]
PAID_ISA = [(t(11, 57, 30), f"{KLAUS} paid you 60 TL at Hobbs Cafe"),
            (t(17, 10, 20), f"{KLAUS} paid you 60 TL at Hobbs Cafe")]
DEBT_LINE = "Sandviç için teşekkürler Isabella, bir dahaki sefere borcumu öderim."


class APaidPlateIsNoDebtTest(Town):
    """#6: 12:56:30 "borcumu öderim" after paying 60 at 11:57:30; 16:59:20 "bu sefer borcunu
    tam ödeyeceksin"; 17:10:20 "Bu son sefer, söz mü?" after the second 60."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(money.OWNERS, {"Hobbs Cafe": ISA})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_today_says_paid_on_both_sides(self):
        klaus = resident(KLAUS, SEAT, t(12, 56))
        klaus.scratch.money_ledger = PAID_KLAUS[:1]
        isa = resident(ISA, CAFE, t(12, 56))
        isa.scratch.money_ledger = PAID_ISA[:1]
        for p in (klaus, isa):
            line = next(x for x in cs.today_so_far(p).splitlines() if "60 TL" in x)
            self.assertIn("ödendi, borç yok", line)

    def test_owner_is_told_in_a_talk_about_debt(self):
        isa = resident(ISA, CAFE, t(17, 11))
        isa.scratch.money_ledger = PAID_ISA
        lines = cs._debt_lines(isa, [(KLAUS, DEBT_LINE)])
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("Klaus bugün sana", lines[0])
        self.assertIn("11:57", lines[0])
        self.assertIn("17:10", lines[0])
        self.assertIn("borcu yok", lines[0])

    def test_guest_is_told_in_a_talk_about_debt(self):
        klaus = resident(KLAUS, SEAT, t(17, 11))
        klaus.scratch.money_ledger = PAID_KLAUS
        lines = cs._debt_lines(klaus, [(ISA, "Bu son sefer, borcunu ödedin mi, söz mü?")])
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("Isabella", lines[0])
        self.assertIn("ödedin", lines[0])
        self.assertIn("borcun yok", lines[0])

    def test_a_new_talk_after_one_about_debt_is_told_too(self):
        # 16:59:20 she brought the debt up herself in a new talk
        isa = resident(ISA, CAFE, t(16, 59))
        isa.scratch.money_ledger = PAID_ISA[:1]
        isa.a_mem = N(seq_chat=[N(created=t(12, 56, 30), object=KLAUS,
                                  filling=[[KLAUS, DEBT_LINE, ISA]])])
        lines = cs._debt_lines(isa, [(KLAUS, "Kahve yok, bugünlük kotam doldu.")])
        self.assertTrue(lines and "borcu yok" in lines[0], lines)

    def test_once_per_talk_and_not_without_debt_talk(self):
        isa = resident(ISA, CAFE, t(17, 11))
        isa.scratch.money_ledger = PAID_ISA
        self.assertEqual(cs._debt_lines(isa, [(KLAUS, "Sandviç çok güzel.")]), [])
        self.assertTrue(cs._debt_lines(isa, [(KLAUS, DEBT_LINE)]))
        self.assertEqual(cs._debt_lines(isa, [(KLAUS, DEBT_LINE)]), [])

    def test_in_the_step_prompt(self):
        from tests.test_yasam_tur26a import prompt

        isa = resident(ISA, CAFE, t(17, 11))
        isa.scratch.money_ledger = PAID_ISA
        self.assertIn("borcu yok", prompt(isa, [(KLAUS, "masada", 1)], [(KLAUS, DEBT_LINE)]))


# --------------------------------------------------------------------------- #2

SLOT = "Hobbs Cafe'de Maria Lopez'le oturup yarınki partinin planını konuşuyor"
SCHEDULE = [["uyuyor", 365], ["kahvaltı yapıp kafeye yürüyor", 112],
            ["Hobbs Cafe'de tezgahta müşterilere kahve yapıyor", 240],
            ["tezgahın arkasında hızlıca bir sandviç atıştırıyor", 19],
            ["Hobbs Cafe'de tezgahta müşterilerle ilgileniyor", 191],
            ["mutfakta kurabiye hamuru yoğuruyor", 56],
            ["Hobbs Cafe'de tezgahta akşam müşterilerine servis yapıyor", 168],
            ["kafeyi kapatmak için bardakları topluyor", 29], [SLOT, 112],
            ["kafeyi son kez kontrol edip ışıkları kapatıyor", 28], ["uyuyor", 120]]
ASK = "Toplanıyorsun demek? Akşam 19:40'ta burada olsun, kek sana ayrı kaldı, kaçamazsın."
HEDGE = "19:40 mi? Akşam Klaus'la oyun var, ama kekin kaçmasın, bir bakarım."
TALK = [N(created=t(13, 5, 20), object=MARIA, filling=[[ISA, ASK, MARIA], [MARIA, HEDGE, ISA]])]


class AHedgedHourIsNoAppointmentTest(Town):
    """#2: the slot at 19:40 with Maria, her "bir bakarım", Isabella waiting 19:38-20:18."""

    def isabella(self, when):
        isa = resident(ISA, CAFE, when)
        isa.scratch.f_daily_schedule = [list(x) for x in SCHEDULE]
        isa.a_mem = N(seq_chat=list(TALK))
        isa._in_sight = isa._in_room = isa._in_building = []
        return isa

    def test_a_full_name_slot_is_planned_with_her(self):
        isa = self.isabella(t(13, 5))
        plans = cs.planned_with(isa.scratch, MARIA, t(13, 5))
        self.assertEqual([(p["task"], p["start"]) for p in plans], [(SLOT, t(19, 40))])

    def test_the_waiting_side_sees_maybe(self):
        isa = self.isabella(t(19, 28))
        lines = cs._hedged_hour_lines(isa)
        self.assertEqual(len(lines), 1, lines)
        for word in ("19:40", "Maria", "bir bakarım", "söz vermedi", "belki gelir"):
            self.assertIn(word, lines[0])
        self.assertEqual(cs._hedged_hour_lines(isa), [], "once")

    def test_said_again_when_she_has_not_come(self):
        isa = self.isabella(t(19, 28))
        cs._hedged_hour_lines(isa)
        isa.scratch.curr_time = t(20, 0)
        lines = cs._hedged_hour_lines(isa)
        self.assertTrue(lines and "söz vermedi" in lines[0], lines)

    def test_not_hours_before_nor_when_she_is_here(self):
        isa = self.isabella(t(17, 12, 30))
        self.assertEqual(cs._hedged_hour_lines(isa), [])
        isa = self.isabella(t(19, 35))
        isa._in_room = [MARIA]
        self.assertEqual(cs._hedged_hour_lines(isa), [])

    def test_when_they_meet_before_it_no_promise_is_said(self):
        # 17:12:40 "bana 19:40'ta geleceğine söz verdin", Maria at her table
        isa = self.isabella(t(17, 12, 30))
        isa._in_room = [MARIA]
        lines = cs._hedged_hour_lines(isa)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("söz vermedi", lines[0])
        self.assertIn("söz gibi anma", lines[0])

    def test_the_hedging_side_gets_the_hour(self):
        maria = resident(MARIA, MARIA_DESK, t(19, 28))
        maria.a_mem = N(seq_chat=list(TALK))
        lines = cs._hedged_hour_lines(maria)
        self.assertEqual(len(lines), 1, lines)
        for word in ("Isabella", "19:40", "bir bakarım", "söz vermedin"):
            self.assertIn(word, lines[0])

    def test_goreceğiz_is_a_maybe(self):
        isa = self.isabella(t(19, 28))
        isa.a_mem = N(seq_chat=[N(created=t(13, 5, 20), object=MARIA, filling=[
            [ISA, ASK, MARIA], [MARIA, "19:40 mi? Göreceğiz.", ISA]])])
        lines = cs._hedged_hour_lines(isa)
        self.assertTrue(lines and "Göreceğiz" in lines[0], lines)

    def test_a_yes_is_an_appointment_not_a_maybe(self):
        isa = self.isabella(t(19, 28))
        isa.a_mem = N(seq_chat=[N(created=t(13, 5, 20), object=MARIA, filling=[
            [ISA, ASK, MARIA], [MARIA, "Tamam, 19:40'ta gelirim.", ISA]])])
        self.assertEqual(cs._hedged_hour_lines(isa), [])

    def test_a_yes_books_the_hour_on_both_sides(self):
        isa = self.isabella(t(13, 5, 20))
        maria = resident(MARIA, SEAT, t(13, 5, 20))
        isa.scratch.chatting_with, maria.scratch.chatting_with = MARIA, ISA
        for when, me, other, line in ((t(13, 5, 20), isa, maria, ASK),
                                      (t(13, 5, 50), maria, isa, "Tamam, 19:40'ta gelirim.")):
            isa.scratch.curr_time = maria.scratch.curr_time = when
            entry = me._line(line, other.name)
            for p in (isa, maria):
                p.scratch.chat = (p.scratch.chat or []) + [entry]
            other._hear_new_lines()
        for p, who in ((isa, MARIA), (maria, ISA)):
            self.assertEqual([(a["at"], a["with"]) for a in p.scratch.appointments],
                             [(t(19, 40), who)])

    def test_in_the_step_prompt(self):
        from tests.test_yasam_tur26a import prompt

        isa = self.isabella(t(19, 28))
        self.assertIn("söz vermedi", prompt(isa, []))

    def test_the_unbooked_nudge_says_no_promise(self):
        isa = self.isabella(t(17, 12, 30))
        isa.scratch.invites = {MARIA: {"at": t(13, 5, 20), "answer": "belki dedi", "heard": 1,
                                       "reply": HEDGE, "replied_at": t(13, 5, 50)}}
        isa.scratch.act_address = "the Ville:Isabella Rodriguez's apartment:main room:kitchen"
        isa._in_sight = isa._in_room = isa._in_building = [MARIA]
        resident(MARIA, isa.scratch.act_address, t(17, 12, 30))
        lines = cs._unbooked_plan_lines(isa)
        self.assertTrue(lines and "söz vermedi" in lines[0], lines)
