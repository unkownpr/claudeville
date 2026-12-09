"""kisa: a cheaper local step call. The place list is one line per place, the nearby note is
one line, the resident's own name leaves its recent moments, and thoughts and feeling
summaries are asked shorter. The Claude path keeps its prompt."""

import datetime
import json
import unittest
from unittest import mock

from persona.prompt_template import claude_structure as cs
from persona.prompt_template import local_prompt as lp
from tests.test_emotions_money_needs import FreshMinds
from tests.test_llm_local_prompt import node, persona
from tests.test_persona import T0, make_persona

MIN = datetime.timedelta(minutes=1)
ISA, MARIA = "Isabella Rodriguez", "Maria Lopez"
PLACES = {"Okul": {"sınıf": ["kara tahta", "kürsü"], "koridor": []},
          "Fırın": {"fırın salonu": ["fırın"]}}


class LocalStepPromptTest(FreshMinds):
    def prompt(self, local: bool) -> str:
        p = make_persona(ISA)
        s = p.scratch
        s.act_description, s.act_address = "tezgâhın arkasında bekliyor", "w:cafe:kitchen"
        s.act_start_time, s.act_duration = T0, 60
        s.curr_time = T0 + 5 * MIN
        with mock.patch.object(cs, "_is_local", lambda *a: local):
            return cs.build_step_prompt(p, [], [(MARIA, ("is", "entering"), 2)], PLACES)

    def test_local_place_list_is_one_line_per_place(self):
        text = self.prompt(local=True)
        self.assertIn("Okul: sınıf (kara tahta, kürsü); koridor\n", text)
        self.assertIn("Fırın: fırın salonu (fırın)", text)
        self.assertNotIn("    - ", text)
        self.assertNotIn("no objects", text)

    def test_local_nearby_note_is_one_line(self):
        text = self.prompt(local=True)
        self.assertIn("Someone is nearby: carry on, talk to them", text)
        self.assertNotIn("You may:", text)

    def test_claude_prompt_keeps_its_list_and_note(self):
        text = self.prompt(local=False)
        self.assertIn("  Okul:\n    - sınıf (kara tahta, kürsü)\n    - koridor (no objects)", text)
        self.assertIn("Someone is nearby! You may:", text)


class RecentMomentsTest(unittest.TestCase):
    def test_own_name_leaves_the_recent_moments_others_keep_theirs(self):
        p = persona([node("Aylin Demir is ekmek diziyor", 8), node("Kemal Ak is kapıdan giriyor", 9)])
        p.diary_entries = []
        text = lp.memory_block(p, now_section=False)
        self.assertIn("] ekmek diziyor", text)
        self.assertNotIn("Aylin Demir is", text)
        self.assertIn("] Kemal Ak is kapıdan giriyor", text)


class ShorterAnswerTest(unittest.TestCase):
    def test_step_rules_ask_for_a_thought_only_when_new_and_short_text(self):
        rules = lp.system_message("step")
        self.assertIn("a routine moment needs none", rules)
        self.assertIn("at most 12 words", rules)
        self.assertIn('"summary" of at most 8 words', rules)
        example = json.loads(rules.split("- Example: ", 1)[1].split("\n", 1)[0])
        self.assertNotIn("thoughts", example)  # the example no longer shows a thought each step

    def test_schema_caps_thought_and_summary(self):
        props = lp.step_schema(["Okul"], [])["properties"]
        self.assertEqual(props["thoughts"]["items"]["properties"]["content"]["maxLength"], 100)
        self.assertEqual(props["feelings"]["items"]["properties"]["summary"]["maxLength"], 80)


class StayHereTest(unittest.TestCase):
    ADDRESS = "Çınarlı:Has Fırın:fırın salonu:fırın"

    def test_a_new_action_without_location_stays_at_the_current_address(self):
        reply = '{"continuing":false,"action":{"description":"hamur yoğuruyor","duration_minutes":20,"emoji":"🍞"}}'
        result = cs.parse_step_response(cs._stay_here(reply, self.ADDRESS), "Hasan",
                                        ["Has Fırın"], {"Has Fırın": ["fırın salonu"]},
                                        {"Has Fırın": {"fırın salonu": ["fırın"]}})
        self.assertEqual(result.parse_errors, [])
        a = result.action
        self.assertEqual((a.sector, a.arena, a.game_object), ("Has Fırın", "fırın salonu", "fırın"))
        self.assertEqual(a.description, "hamur yoğuruyor")

    def test_a_given_location_continuing_or_bad_json_is_unchanged(self):
        moved = '{"continuing":false,"action":{"description":"x","location":{"sector":"Okul"}}}'
        for text in (moved, '{"continuing":true}', "not json", "[1]"):
            self.assertEqual(cs._stay_here(text, self.ADDRESS), text)
        bare = '{"continuing":false,"action":{"description":"x"}}'
        self.assertEqual(cs._stay_here(bare, "<waiting> 3 4"), bare)

    def test_schema_lets_the_location_out_and_the_rules_say_when(self):
        action = lp.step_schema(["Okul"], [])["properties"]["action"]
        self.assertNotIn("location", action["required"])
        self.assertIn("location", action["properties"])
        self.assertIn('No "location" if you stay at the same object', lp.system_message("step"))


if __name__ == "__main__":
    unittest.main()
