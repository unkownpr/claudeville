"""An action that targets a resident in sight by a Turkish case ("Yusuf'a paraları
toplamasını söylüyor") walks the actor up to them first. No model call, no real Claude."""

import unittest
from unittest import mock

from persona import heart
from persona.persona import _addressed
from persona.prompt_template.claude_structure import ActionDecision, StepResponse
from tests.test_emotions_money_needs import FreshMinds
from tests.test_persona import Grid, make_persona

HASAN, YUSUF = "Hasan Yılmaz", "Yusuf Demir"


def act(text):
    return ActionDecision(text, 5, "cafe", "kitchen", "", "🗣️", (HASAN, "is", "talking"))


class AddressedPattern(unittest.TestCase):
    def test_a_case_on_the_name_targets_them(self):
        for text in ("Yusuf'a paraları toplamasını söylüyor", "Yusuf'u çağırıyor",
                     "Yusuf’a hamur açmayı gösteriyor", "Yusuf'la konuşuyor",
                     "Yusuf ile konuşuyor", "Yusuf'a hamur açmayı gösteriyor",
                     "Yusuf'a çay veriyor", "Yusuf'a yardım ediyor"):
            self.assertTrue(_addressed(YUSUF, text), text)

    def test_possessive_other_cases_and_converb_clauses_do_not(self):
        for text in ("Yusuf'un fırınında çalışıyor", "Yusuf'un hamurunu yoğuruyor",
                     "Yusufçuk'a bakıyor", "Yusuf'ta kalıyor", "Yusuf'tan söz ediyor",
                     "kendi işine bakıyor", "Yusuf'a el sallayıp kendi masasına oturuyor",
                     "Yusuf'un", "Yusuf'a el sallıyor", "Yusuf'u düşünüyor",
                     "Yusuf ile ilgili haber okuyor", "Yusuf'u özlüyor", "Yusuf'u bekliyor",
                     "Yusuf'a göre fiyatlar yüksek", "Yusuf'a kızgın, sessizce çalışıyor",
                     "Yusuf'la birlikte kütüphaneye gidiyor"):
            self.assertFalse(_addressed(YUSUF, text), text)


class WalksUpToTheOneAddressed(FreshMinds):
    def run_step(self, text, other_tile=(7, 1), seen=True, away=False):
        hasan, yusuf = make_persona(HASAN, (1, 1)), make_persona(YUSUF, other_tile)
        nearby = [(YUSUF, ("is", "baking"), 5)] if seen else []
        with mock.patch("persona.persona.cli"), \
                mock.patch.object(heart, "keeps_away", return_value=away):
            step, _, _ = hasan._process_step_response(
                StepResponse(action=act(text)), Grid(set()), {HASAN: hasan, YUSUF: yusuf}, nearby)
        return hasan, tuple(step)

    def test_six_tiles_away_the_actor_walks_to_within_two(self):
        hasan, step = self.run_step("Yusuf'a paraları toplamasını söylüyor")
        self.assertGreater(step[0], 1)
        end = hasan.scratch.planned_path[-1]
        self.assertLessEqual(max(abs(end[0] - 7), abs(end[1] - 1)), 2)
        self.assertEqual(hasan._approaching, YUSUF)

    def test_other_cases_walk_too(self):
        for text in ("Yusuf'u çağırıyor", "Yusuf'a hamur açmayı gösteriyor",
                     "Yusuf'la konuşuyor"):
            hasan, step = self.run_step(text)
            self.assertNotEqual(step, (1, 1), text)

    def test_a_possessive_or_an_unseen_name_does_not(self):
        for text, seen in (("Yusuf'un fırınının önünü süpürüyor", True),
                           ("Yusuf'a paraları toplamasını söylüyor", False)):
            hasan, step = self.run_step(text, seen=seen)
            self.assertIsNone(getattr(hasan, "_approaching", None), text)

    def test_a_call_or_a_message_is_no_walk(self):
        for text in ("Yusuf'u telefonla arıyor", "Yusuf'a mesaj atıyor",
                     "Yusuf'a telefonda konuşuyor"):
            hasan, step = self.run_step(text)
            self.assertIsNone(getattr(hasan, "_approaching", None), text)

    def test_a_grudge_or_a_near_target_stays_put(self):
        hasan, step = self.run_step("Yusuf'a paraları toplamasını söylüyor", away=True)
        self.assertIsNone(getattr(hasan, "_approaching", None))
        hasan, step = self.run_step("Yusuf'a paraları toplamasını söylüyor", other_tile=(2, 1))
        self.assertIsNone(getattr(hasan, "_approaching", None))


if __name__ == "__main__":
    unittest.main()
