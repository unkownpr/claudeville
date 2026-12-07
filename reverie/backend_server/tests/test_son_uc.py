"""Last three small fixes: a shortened copy of the last answer is a copy; one's own earlier
answers are summarised (not quoted) in "Daha önce"; the name the stranger gave stands plainly in
the next prompt."""
import unittest

from persona import visitor
from tests.test_canli_kosu_hatalari import HALIME, stranger_scratch

FULL = "Yirmi sene bu kasabada oturuyorum. Gelişin bir rahmet, bir işarettir; acele etmeyin, sabah vaktidir."
CUT = "Yirmi sene bu kasabada oturuyorum. Gelişin bir rahmet, bir ..."


class ShortenedCopyTest(unittest.TestCase):
    def test_a_cut_off_copy_either_way_is_the_same_answer(self):
        # run 4: the "Daha önce" line was cut at 60 chars with "…" and the model copied the cut line
        self.assertTrue(visitor._same(CUT, FULL))
        self.assertTrue(visitor._same(FULL, CUT))
        self.assertTrue(visitor._same(CUT.replace("...", "…"), FULL))
        self.assertTrue(visitor._same("Aynı cevap.", "aynı cevap"))

    def test_different_answers_and_short_openers_are_not(self):
        self.assertFalse(visitor._same("Yirmi sene bu kasabada oturuyorum. Bugün hava güzel.", FULL))  # 35 of 52: under 80%
        self.assertFalse(visitor._same("Evet.", "Evet, buyurun."))  # short: under 20 chars
        self.assertFalse(visitor._same("Bugün çarşıya inip ekmek alacağım, sonra eve dönerim.", FULL))
        self.assertFalse(visitor._same(None, FULL))

    def test_settle_holds_back_the_cut_off_copy(self):
        s = stranger_scratch(player_talk=[[visitor.VISITOR, "Ne zamandır buradasın?"], [HALIME, FULL]],
                             player_heard=[[visitor.VISITOR, "Nerelisin?"]], player_inbox=[], player_tries=0)
        visitor.settle(s, CUT)
        self.assertEqual(s.player_said_again, CUT)


class OwnLinesTest(unittest.TestCase):
    def test_an_earlier_answer_is_a_gist_not_a_quote(self):
        s = stranger_scratch(player_talk=[[visitor.VISITOR, "Ne zamandır buradasın?"], [HALIME, FULL]],
                             player_heard=[[visitor.VISITOR, "Nerelisin?"]])
        b = visitor.block(s)
        self.assertIn("Sen: Yirmi sene bu kasabada oturuyorum. Gelişin… (bunu söyledin, yineleme)", b)
        self.assertNotIn('Sen: "', b)
        self.assertNotIn("rahmet", b)
        self.assertIn('Deniz: "Nerelisin?"', b)  # what the stranger said stays quoted


class NameInPromptTest(unittest.TestCase):
    def test_the_given_name_is_plain_in_the_next_prompt(self):
        s = stranger_scratch(visitor_name=None, player_heard=[[visitor.VISITOR, "Peki."]])
        visitor.learn(s, "Merhaba, ben Deniz, buraya yeni geldim.")
        b = visitor.block(s)
        self.assertIn("Karşındaki kişinin adı Deniz; kendisi söyledi.", b)
        self.assertIn('Deniz: "Peki."', b)

    def test_a_name_heard_from_others_is_named_as_such(self):
        s = stranger_scratch(visitor_name="Deniz", visitor_name_from="Recep Şen")
        self.assertIn("Başkalarından duyduğun kadarıyla adı Deniz", visitor.situation(s))


if __name__ == "__main__":
    unittest.main()
