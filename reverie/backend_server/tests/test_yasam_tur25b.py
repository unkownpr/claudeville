"""Regression tests for inceleme-b24 #1, round B25b: with a game booked at 19:00 in the
dorm, any hour said between the two became an offer to move it, and the partner's next
"tamam" moved it on both sides ("Beşte işim bitiyor, sonra yemek yerim." + "Tamam, afiyet
olsun." → 17:00 yurt). An hour moves the booked one only when its sentence is about the
plan or a meeting, or when it answers the partner's line about the plan.
No real Claude calls."""

from tests.test_yasam_tur9a import KLAUS, MARIA
from tests.test_yasam_tur9b import at
from tests.test_yasam_tur14b import Town
from tests.test_yasam_tur24b import GAME, NINE, booked, pair, say


class AnHourNextToABookedGameTest(Town):

    def booked_game(self):
        people = pair(GAME[0][0])
        say(people, GAME)
        self.assertEqual(booked(people[MARIA]), [(KLAUS, at(19, 0), "yurt")])
        return people

    def assertBoth(self, people, when):
        self.assertEqual(booked(people[MARIA]), [(KLAUS, when, "yurt")])
        self.assertEqual(booked(people[KLAUS]), [(MARIA, when, "yurt")])

    def test_an_hour_about_something_else_does_not_move_it(self):
        """The review's probe: his day's hour and her "tamam" leave the game at 19:00."""
        people = self.booked_game()
        say(people, [("16:52:40", KLAUS, "Beşte işim bitiyor, sonra yemek yerim."),
                     ("16:53:10", MARIA, "Tamam, afiyet olsun.")])
        self.assertBoth(people, at(19, 0))

    def test_the_plan_in_another_sentence_does_not_move_it(self):
        """"Oyunu unutmadım" is about the game; "beşte işim bitiyor" is not."""
        people = self.booked_game()
        say(people, [("16:52:40", KLAUS, "Oyunu unutmadım. Beşte işim bitiyor, sonra yemek "
                                         "yerim."),
                     ("16:53:10", MARIA, "Tamam, afiyet olsun.")])
        self.assertBoth(people, at(19, 0))

    def test_his_own_earlier_line_is_no_context(self):
        """Only the partner's line about the plan makes a bare hour its answer."""
        people = self.booked_game()
        say(people, [("16:52:10", KLAUS, "Oyun güzel olacak."),
                     ("16:52:40", KLAUS, "Beşte işim bitiyor, sonra yemek yerim."),
                     ("16:53:10", MARIA, "Tamam, afiyet olsun.")])
        self.assertBoth(people, at(19, 0))

    def test_the_runs_nine_still_moves_it(self):
        """Run 19, 16:52-16:53: "Oyun için belki dokuzdan sonra" + "Dokuzdan sonra olur"."""
        people = self.booked_game()
        say(people, NINE)
        self.assertBoth(people, at(21, 0))

    def test_a_bare_hour_answering_the_plan_question_is_an_offer(self):
        """"Dokuzdan sonra olur" answers her question about the game; her "tamam" books it."""
        people = self.booked_game()
        say(people, [("16:51:10", MARIA, "Bu akşam oyun hâlâ var mı?"),
                     ("16:52:40", KLAUS, "Dokuzdan sonra olur."),
                     ("16:53:10", MARIA, "Tamam, kaybetmeye hazır ol.")])
        self.assertBoth(people, at(21, 0))

    def test_his_line_in_between_keeps_her_question(self):
        """Her question is still her last line when he says something else first."""
        people = self.booked_game()
        say(people, [("16:51:10", MARIA, "Bu akşam oyun hâlâ var mı?"),
                     ("16:51:40", KLAUS, "Kütüphaneden hâlâ çıkamadım Maria."),
                     ("16:52:40", KLAUS, "Dokuzdan sonra olur."),
                     ("16:53:10", MARIA, "Tamam, kaybetmeye hazır ol.")])
        self.assertBoth(people, at(21, 0))

    def test_her_unrelated_line_ends_the_context(self):
        """Her last line is about the cookies now: his hour is about his day."""
        people = self.booked_game()
        say(people, [("16:51:10", MARIA, "Bu akşam oyun hâlâ var mı?"),
                     ("16:51:40", MARIA, "Bu arada kurabiyeler çok güzel."),
                     ("16:52:40", KLAUS, "Beşte işim bitiyor, sonra yemek yerim."),
                     ("16:53:10", MARIA, "Tamam, afiyet olsun.")])
        self.assertBoth(people, at(19, 0))

    def test_a_bare_maybe_answering_the_plan_question_is_an_offer(self):
        """Run 19, 17:19 "Belki dokuzdan sonra." after her question about the game."""
        people = self.booked_game()
        say(people, [("17:18:50", MARIA, "Klaus, oyun için hangi saat iyi?"),
                     ("17:19:20", KLAUS, "Belki dokuzdan sonra."),
                     ("17:19:50", MARIA, "Tamam, dokuzdan sonra.")])
        self.assertBoth(people, at(21, 0))

    def test_a_meeting_word_moves_it(self):
        """"Dokuzda görüşelim mi?" names a meeting: an offer; her "olur" books it. So do
        run 14's "orada olurum" and "bekliyorum"."""
        for line in ("Dokuzda görüşelim mi?", "Dokuzda orada olurum.", "Dokuzda bekliyorum."):
            with self.subTest(line):
                people = self.booked_game()
                say(people, [("16:52:40", KLAUS, line), ("16:53:10", MARIA, "Olur.")])
                self.assertBoth(people, at(21, 0))
