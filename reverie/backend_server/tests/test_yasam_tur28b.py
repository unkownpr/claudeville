"""Regression tests for run 21 (hakem-kosu21 #4, #7, #8 and the "yarın bakarız" misread),
round B28b: Klaus's held goodbye at 18:45:20 was lost with the talk stored the same step
and Maria answered silence; he walked out of the only evening scene for his plan's next
slot; Isabella felt the empty cafe five times under different labels; "sen de gel" was
no invitation, so Klaus's "yarın bakarız" never reached her ledger. The sentences are
the run's own. No real Claude calls."""

import datetime
from unittest import mock

import reverie
from persona import emotions, needs
from persona.persona import _invites
from persona.prompt_template.claude_structure import ActionDecision, SocialDecision, StepResponse
from tests.test_emotions_money_needs import FreshMinds
from tests.test_persona import T0, make_persona
from tests.test_yasam_tur2 import server_with, talking
from tests.test_yasam_tur5 import item
from tests.test_yasam_tur7 import sync
from tests.test_yasam_tur9a import ISA, KLAUS, MARIA, Ville

SEC = datetime.timedelta(seconds=10)
SITTING = ("is", "sitting")
GAME = [[MARIA, "Sistemi suçlamadan önce sürtünmeye bak. Tahminin ne?", KLAUS],
        [KLAUS, "Tahminim: top bantta yavaşlar, sonra da tam benim gibi köşeye sıkışır.", MARIA],
        [MARIA, "Gözlemlemek de fiziğin başlangıcı. Ama bu atış benim.", KLAUS]]
BYE = "Bu el senin, ben odama çekiliyorum. Entropi bana kalsın."
BOOK = "Kitap mı okuyorsun? Maç yarıda kaldı, kaçtığını kabul et."


def at(hour, minute=0, second=0):
    return T0.replace(hour=hour, minute=minute, second=second)


# --------------------------------------------------------------------------- 4. goodbye

class HeldGoodbyeTest(FreshMinds):
    """#4: a line held back (spoke over) whose talk ends this step is the talk's last line."""

    def pair(self):
        klaus, maria = make_persona(KLAUS, (1, 1)), make_persona(MARIA, (2, 1))
        talking(klaus, MARIA, GAME)
        talking(maria, KLAUS, GAME)
        server = server_with(klaus, maria)
        group = reverie.ConversationGroup(participants={KLAUS, MARIA}, started_at=T0)
        group.merge_lines(GAME, T0 - 3 * SEC)
        server.active_conversations = {group.id: group}
        for p in (klaus, maria):
            p.scratch.conversation_group_id = group.id
        return server, group, klaus, maria

    def step(self, server, klaus, maria):
        """18:45:20: Maria's line merges first, Klaus's goodbye is said over it."""
        maria.scratch.chat.append([MARIA, BOOK, KLAUS])
        klaus.scratch.chat.append([KLAUS, BYE, MARIA])
        klaus._leaving_talk = True
        klaus._hushed = True  # Maria goes first (the floor order of the run)
        with mock.patch.object(emotions, "cli"):
            sync(server, T0)

    def test_held_goodbye_closes_the_talk_and_is_heard(self):
        server, group, klaus, maria = self.pair()
        self.step(server, klaus, maria)
        said = [e[1] for e in group.chat]
        self.assertEqual(said[-2:], [BOOK, BYE], "the goodbye was lost")
        self.assertIn(BYE, [e[1] for e in maria.scratch.chat or []], "Maria never heard it")
        self.assertIn(group.id, server.active_conversations, "closed before Maria heard it")
        filling = klaus.a_mem.add_chat.call_args.kwargs["filling"]
        self.assertEqual(filling[-1][1], BYE)
        self.assertIsNone(getattr(klaus, "_queued_lines", None))

    def test_silent_listener_is_told_they_said_goodbye(self):
        server, group, klaus, maria = self.pair()
        self.step(server, klaus, maria)
        with mock.patch.object(emotions, "cli"):
            sync(server, T0 + SEC)
        self.assertNotIn(group.id, server.active_conversations)
        self.assertTrue(any("they said goodbye" in n for n in maria._notes), maria._notes)
        self.assertFalse(any("turned to something else" in n for n in maria._notes))

    def test_held_line_of_a_talk_already_gone_is_logged(self):
        server, group, klaus, maria = self.pair()
        klaus._queued_lines = (group.id, [[KLAUS, BYE, MARIA]])
        server.active_conversations = {}
        klaus.scratch.conversation_group_id = None
        with mock.patch.object(reverie, "cli") as cli:
            server._say_queued()
        logged = " ".join(str(c.args[0]) for c in cli.print_info.call_args_list)
        self.assertIn("held line is dropped", logged)


# --------------------------------------------------------------------------- 7. next slot

READ = "odasına çıkıp masasında kitap okumaya başlıyor"
PLAN = [["uyuyor", 420], ["kütüphanede makalesini yazıyor", 645],
        ["yürüyerek yurda dönüyor, bel ağrısıyla biraz esniyor", 75],
        ["odasında kitap okuyor ve yarınki hazırlığını yapıyor", 240], ["uyuyor", 60]]


class NextSlotWaitsForTheTalkTest(FreshMinds):
    """#7: in a live talk the plan's next slot is no reason to walk out; one goodbye after."""

    def guest(self, chat=GAME):
        klaus, maria = make_persona(KLAUS, (5, 1)), make_persona(MARIA, (6, 1))
        for p in (klaus, maria):
            p.scratch.curr_time = at(18, 45, 20)
        talking(klaus, MARIA, chat, end_in_min=1)
        talking(maria, KLAUS, chat)
        s = klaus.scratch
        s.f_daily_schedule = [list(x) for x in PLAN]
        s.act_description, s.act_pronunciatio = "Maria ile bir el oynuyor", "🎱"
        s.act_address = "the Ville:Hobbs Cafe:cafe:pool table"
        s.conversation_group_id = "g"
        return klaus, {KLAUS: klaus, MARIA: maria}

    def decide(self, klaus, personas, description=READ):
        leave = ActionDecision(description, 60, "Dorm", "common room", "", "📖",
                               (KLAUS, "is", "reading"))
        with mock.patch("persona.persona.cli"):
            return klaus._process_step_response(StepResponse(action=leave), Ville(),
                                                personas, [(MARIA, SITTING, 1)])

    def test_guest_stays_in_the_game_for_the_next_slot(self):
        klaus, personas = self.guest()
        tile, _, description = self.decide(klaus, personas)
        self.assertEqual(tuple(tile), (5, 1))
        self.assertEqual(klaus.scratch.chatting_with, MARIA)
        self.assertTrue(description.startswith("Maria ile bir el oynuyor"), description)
        self.assertFalse(getattr(klaus, "_farewell_due", False))
        self.assertTrue(any("cevap ver" in n for n in klaus._notes), klaus._notes)

    def test_walking_out_again_on_the_same_line_says_goodbye(self):
        klaus, personas = self.guest()
        self.decide(klaus, personas)
        klaus._notes = []
        tile, _, _ = self.decide(klaus, personas)
        self.assertEqual(tuple(tile), (5, 1))  # the goodbye step first
        self.assertTrue(klaus._farewell_due)
        self.assertTrue(any("vedalaş" in n for n in klaus._notes))

    def test_not_held_once_the_talk_time_is_up(self):
        klaus, personas = self.guest()
        klaus.scratch.chatting_end_time = at(18, 45)
        self.decide(klaus, personas)
        self.assertTrue(klaus._farewell_due)

    def test_not_held_with_a_critical_need(self):
        klaus, personas = self.guest()
        klaus.scratch.needs = {"fatigue": needs.CRITICAL + 1, "hunger": 10, "bladder": 10}
        self.decide(klaus, personas)
        self.assertTrue(klaus._farewell_due)

    def test_not_held_after_own_line(self):
        klaus, personas = self.guest(GAME[:2])
        self.decide(klaus, personas)
        self.assertTrue(klaus._farewell_due)

    def test_a_walk_not_in_the_plan_is_not_held(self):
        klaus, personas = self.guest()
        self.decide(klaus, personas, "eczaneye gidip ilaç alıyor")
        self.assertTrue(klaus._farewell_due)

    def test_walk_out_with_a_goodbye_is_not_held(self):
        """#7 + #4: a walk-out that says goodbye goes (its line is the talk's last, #4)."""
        klaus, personas = self.guest()
        leave = ActionDecision(READ, 60, "Dorm", "common room", "", "📖", (KLAUS, "is", "x"))
        response = StepResponse(action=leave, social=SocialDecision(True, MARIA, BYE))
        with mock.patch("persona.persona.cli"):
            klaus._process_step_response(response, Ville(), personas, [(MARIA, SITTING, 1)])
        self.assertTrue(klaus._leaving_talk)
        self.assertEqual(klaus.scratch.chat[-1][1], BYE)
        self.assertEqual(klaus.scratch.act_description, READ)


# --------------------------------------------------------------------------- 8. lows

# Isabella's target-less lows of run 21 (feelings.log), in order
DAY = [("08:04", "worry", "Kafe açıldı ama içeride kimse yok, boş kafe beni huzursuz ediyor"),
       ("10:04", "worry", "Yarınki partiye kimin geleceğini bilmiyorum, kimse 'geliyorum' "
                          "demedi"),
       ("11:20", "boredom", "Kafe boş ve sessiz, tezgahta öylece beklemek beni yoruyor, boş "
                            "bir kafe beni huzursuz ediyor"),
       ("13:32", "loneliness", "Kafe boşalınca içim daralıyor; sabah kalabalık olmuştu ama "
                               "şimdi sadece kendi sesim var."),
       ("17:58", "loneliness", "Klaus ve Maria birlikte sohbet ederken ben kafede tek başıma "
                               "yemek yiyorum; bu his biraz içimi burktu."),
       ("19:13", "loneliness", "Kafe bomboş, kimse kalmadı; akşamın bu saatinde boşluk daha "
                               "çok hissettiriyor")]


class EmptyCafeOnceTest(FreshMinds):
    """#8: the repeat check reads the summary, not the label; a third same low drops."""

    def feel_day(self, day):
        p = make_persona(ISA)
        m = emotions.mind(p)
        with mock.patch.object(m, "feel", wraps=m.feel) as fed, \
                mock.patch.object(emotions, "cli") as cli:
            for clock, event, summary in day:
                h, mi = map(int, clock.split(":"))
                p.scratch.curr_time = T0.replace(hour=h, minute=mi)
                emotions.feel(p, [item(event=event, summary=summary, valence=-0.3)])
        felt = [c.args[0]["summary"] for c in fed.call_args_list]
        logged = [str(c.args[0]) for c in cli.print_info.call_args_list]
        return felt, logged

    def test_run_21_empty_cafe_is_felt_twice(self):
        felt, logged = self.feel_day(DAY)
        cafe = [f for f in felt if f.startswith("Kafe")]
        self.assertEqual(len(cafe), 2, felt)
        self.assertTrue(any("parti" in f for f in felt), "a different worry was dropped")
        self.assertTrue(any("Klaus ve Maria" in f for f in felt), "being left out was dropped")
        self.assertEqual(sum("dropped" in x for x in logged), 2, logged)

    def test_other_label_same_words_within_the_hour_is_dropped(self):
        felt, logged = self.feel_day([
            ("09:00", "worry", "Kafe boş, kimse gelmedi, bu beni huzursuz ediyor"),
            ("09:40", "failure", "Kafe boş kaldı, kimse gelmedi, işi beceremiyorum")])
        self.assertEqual(len(felt), 1, felt)
        self.assertTrue(any("like a recent low feeling" in x for x in logged), logged)

    def test_third_same_low_of_the_day_is_dropped_with_a_log_line(self):
        felt, logged = self.feel_day([
            ("08:00", "worry", "Kafe boş, kimse yok, huzursuzum"),
            ("12:00", "boredom", "Kafe yine boş, kimse yok, sıkılıyorum"),
            ("16:00", "loneliness", "Kafe boş ve kimse yok, yalnızım")])
        self.assertEqual(len(felt), 2, felt)
        self.assertTrue(any("twice today" in x for x in logged), logged)

    def test_next_day_starts_again(self):
        p = make_persona(ISA)
        m = emotions.mind(p)
        with mock.patch.object(m, "feel", wraps=m.feel) as fed, mock.patch.object(emotions, "cli"):
            for day, clock in ((0, 8), (0, 12), (1, 8)):
                p.scratch.curr_time = T0.replace(hour=clock) + datetime.timedelta(days=day)
                emotions.feel(p, [item(event="worry", summary="Kafe boş, kimse yok, huzursuzum",
                                       valence=-0.3)])
        self.assertEqual(fed.call_count, 3)


# --------------------------------------------------------------------------- misread

class SenDeGelTest(FreshMinds):
    """11:04:40 "...Sevgililer Günü partisi var, sen de gel." is an invitation: Klaus's
    "yarın bakarız" is filed as a maybe in Isabella's ledger, not lost."""

    LINE = ("Açlıktan kafan bulanıksa hemen bir tost yapayım Klaus, kahve de yanında gelsin. "
            "Bu arada yarın akşam beşten yediye kadar Sevgililer Günü partisi var, sen de gel.")
    ANSWER = ("Tost iyi olur, teşekkürler. Sevgililer Günü partisine gelip gelmeyeceğim, "
              "yarın bakarız. Benim için bu tür şeyler biraz kalabalık.")

    def test_sen_de_gel_invites(self):
        self.assertTrue(_invites(self.LINE, KLAUS))
        self.assertTrue(_invites("Siz de gelin, eğlenceli olacak.", KLAUS))
        self.assertFalse(_invites("Sen de geldin mi sonunda?", KLAUS))
        self.assertFalse(_invites("Kahve de yanında gelsin.", KLAUS))

    def test_yarin_bakariz_is_a_maybe_in_the_ledger(self):
        isa = make_persona(ISA)
        isa.scratch.curr_time = at(11, 4, 40)
        isa._note_own_line(self.LINE, KLAUS)
        isa.scratch.curr_time = at(11, 4, 50)
        isa._hear_social([[MARIA, "Klaus, açlık da bir tür entropi galiba.", KLAUS],
                          [KLAUS, self.ANSWER, ISA]])
        self.assertEqual(isa.scratch.invites[KLAUS]["answer"], "belki dedi")
