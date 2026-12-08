"""Speech gate (2026-12-08 live run): no greeting at the start of a line once we already spoke
in the talk or greeted that person today, and no line said again to the same person the same
day (it was only checked inside the current talk). No model call."""

import datetime
import unittest
from types import SimpleNamespace as N
from unittest import mock

from persona.persona import Persona, strip_late_greeting
from persona.prompt_template.claude_structure import SocialDecision

NOW = datetime.datetime(2026, 12, 8, 5, 47)
ME, HER = "Yusuf Korkmaz", "Hasan Yılmaz"
AGO = datetime.timedelta


def node(minutes_ago, who, lines, day_offset=0):
    return N(created=NOW - AGO(minutes=minutes_ago, days=day_offset), object=who, filling=lines)


def resident(chat=(), chats=(), chatting_with=None):
    p = Persona.__new__(Persona)
    p.name = ME
    p.scratch = N(name=ME, curr_time=NOW, chat=[list(e) for e in chat] or None,
                  chatting_with=chatting_with, chatting_end_time=None)
    p.a_mem = N(seq_chat=list(chats))
    return p


def say(p, line, target=HER):
    social = SocialDecision(wants_to_talk=True, target=target, conversation_line=line)
    with mock.patch("persona.persona.cli"):
        verdict = p._speech_gate(social)
    return social.conversation_line, verdict


IN_TALK = [[HER, "Hamur nasıl?", ME], [ME, "Ustam, hamur tam kıvamında olacak.", HER],
           [HER, "Güzel, fırını yak.", ME]]


class LateGreetingTest(unittest.TestCase):
    def test_greeting_and_vocative_go_when_we_already_spoke_in_the_talk(self):
        p = resident(chat=IN_TALK, chatting_with=HER)
        line, _ = say(p, "Günaydın ustam! Bu ayazın içinden çıkıp fırına kavuşmak ne güzel.")
        self.assertEqual(line, "Bu ayazın içinden çıkıp fırına kavuşmak ne güzel.")

    def test_name_and_title_vocative_goes_too(self):
        p = resident(chat=IN_TALK, chatting_with=HER)
        self.assertEqual(say(p, "Selam Hasan Bey, fırın hazır mı?")[0], "Fırın hazır mı?")
        self.assertEqual(say(p, "Merhaba, çay var mı?")[0], "Çay var mı?")

    def test_a_line_that_was_only_a_greeting_is_dropped(self):
        p = resident(chat=IN_TALK, chatting_with=HER)
        social = SocialDecision(True, HER, "Günaydın ustam!")
        with mock.patch("persona.persona.cli"):
            p._speech_gate(social)
        self.assertIsNone(social.conversation_line)
        self.assertFalse(social.wants_to_talk)

    def test_greeted_the_same_person_earlier_today(self):
        old = node(120, HER, [[ME, "Günaydın ustam, nasılsın?", HER], [HER, "İyiyim", ME]])
        p = resident(chats=[old])
        self.assertEqual(say(p, "Günaydın Hasan, fırın ısındı mı?")[0], "Fırın ısındı mı?")

    def test_a_first_greeting_of_the_day_stays(self):
        p = resident(chat=[[HER, "Yusuf, kahvaltı ettin mi?", ME]], chatting_with=HER)
        self.assertEqual(say(p, "Günaydın babaanne, ettim.")[0], "Günaydın babaanne, ettim.")
        yesterday = node(60, HER, [[ME, "Günaydın ustam", HER]], day_offset=1)
        p = resident(chats=[yesterday])
        self.assertEqual(say(p, "Günaydın ustam, hazır mı?")[0], "Günaydın ustam, hazır mı?")

    def test_greeting_to_another_person_does_not_count(self):
        old = node(120, "Halime Korkmaz", [[ME, "Günaydın babaanne", "Halime Korkmaz"]])
        p = resident(chats=[old])
        self.assertEqual(say(p, "Günaydın ustam, hazır mı?")[0], "Günaydın ustam, hazır mı?")

    def test_words_that_only_start_alike_stay(self):
        p = resident(chat=IN_TALK, chatting_with=HER)
        for line in ("Hayırlısı olsun inşallah, ustam.", "Selam söyle Halime'ye.",
                     "Merhametli bir adamsın ustam.", "İyi ki geldin ustam."):
            self.assertEqual(say(p, line)[0], line)


    def test_still_is_no_aunt(self):
        # review nit: "hala" (aunt) folds equal to "hâlâ" (still)
        self.assertEqual(strip_late_greeting("Merhaba, hâlâ burada mısın?"), "Hâlâ burada mısın?")
        self.assertEqual(strip_late_greeting("Günaydın hala, çay koydum."), "Çay koydum.")


class SameLineAgainTest(unittest.TestCase):
    LINE = "Hadi ben kaçtım, fırına yetişmem lazım!"

    def past(self, minutes=40, who=HER, day_offset=0):
        return node(minutes, who, [[ME, self.LINE, who], [HER, "Hadi bakalım", ME]], day_offset)

    def test_a_line_said_to_them_in_an_earlier_talk_today_is_dropped(self):
        p = resident(chat=[[HER, "Selam", ME]], chatting_with=HER, chats=[self.past()])
        self.assertIsNone(say(p, self.LINE)[0])
        self.assertIsNone(say(p, "Hadi ben kaçtım, fırına yetişmem lazım.")[0])

    def test_five_minutes_later_is_dropped_three_hours_later_is_kept(self):
        for minutes, kept in ((5, False), (59, False), (61, True), (180, True)):
            p = resident(chat=[[HER, "Selam", ME]], chatting_with=HER,
                         chats=[self.past(minutes=minutes)])
            self.assertEqual(say(p, self.LINE)[0] == self.LINE, kept, minutes)

    def test_the_window_runs_over_midnight(self):
        # review nit: the same-day filter cut the 60-minute window at midnight
        p = resident(chat=[[HER, "Selam", ME]], chatting_with=HER)
        p.scratch.curr_time = datetime.datetime(2026, 12, 9, 0, 10)
        p.a_mem.seq_chat = [N(created=datetime.datetime(2026, 12, 8, 23, 50), object=HER,
                              filling=[[ME, self.LINE, HER]])]
        self.assertIsNone(say(p, self.LINE)[0])

    def test_a_new_talk_opened_with_it_is_not_started(self):
        p = resident(chats=[self.past(minutes=30)])
        social = SocialDecision(True, HER, self.LINE)
        with mock.patch("persona.persona.cli"):
            p._speech_gate(social)
        self.assertIsNone(social.conversation_line)
        self.assertFalse(social.wants_to_talk)

    def test_the_same_goodbye_step_is_dropped_too(self):
        p = resident(chat=[[HER, "Selam", ME]], chatting_with=HER, chats=[self.past()])
        social = SocialDecision(True, HER, self.LINE)
        with mock.patch("persona.persona.cli"):
            p._speech_gate(social, only_echo=True)
        self.assertIsNone(social.conversation_line)

    def test_another_person_another_day_or_another_line_is_said(self):
        for chats in ([self.past(who="Halime Korkmaz")], [self.past(day_offset=1)]):
            p = resident(chat=[[HER, "Selam", ME]], chatting_with=HER, chats=chats)
            self.assertEqual(say(p, self.LINE)[0], self.LINE)
        p = resident(chat=[[HER, "Selam", ME]], chatting_with=HER, chats=[self.past()])
        self.assertEqual(say(p, "Akşama simit getiririm, bekle beni.")[0],
                         "Akşama simit getiririm, bekle beni.")

    def test_their_line_in_an_old_talk_is_not_ours(self):
        old = node(40, HER, [[HER, self.LINE, ME]])
        p = resident(chat=[[HER, "Selam", ME]], chatting_with=HER, chats=[old])
        self.assertEqual(say(p, self.LINE)[0], self.LINE)

    def test_a_short_line_may_come_again(self):
        old = node(40, HER, [[ME, "Tamam ustam.", HER]])
        p = resident(chat=[[HER, "Selam", ME]], chatting_with=HER, chats=[old])
        self.assertEqual(say(p, "Tamam ustam.")[0], "Tamam ustam.")

    def test_the_lines_of_this_talk_are_left_to_the_loop_check(self):
        line = "Çayı ben koyayım, sen otur."
        p = resident(chat=[[HER, "Selam", ME], [ME, line, HER], [HER, "Olur", ME]], chatting_with=HER,
                     chats=[node(1, HER, [[ME, line, HER]])])
        self.assertEqual(p._speech_gate(SocialDecision(True, HER, line)), "end")


if __name__ == "__main__":
    unittest.main()
