"""The address the model spells is snapped to the world's own name for it."""

import json
import unittest

from persona.prompt_template import claude_structure as cs

NAME = "Hasan Yılmaz"
SECTORS = ["Has Fırın"]
ARENAS = {"Has Fırın": ["fırın salonu"]}
OBJECTS = {"Has Fırın": {"fırın salonu": ["fırın tezgâhının arkası", "fırın", "masa"]}}


def parse(sector, arena, obj):
    text = json.dumps({"continuing": False, "action": {
        "description": "hamuru yoğuruyor", "duration_minutes": 20,
        "location": {"sector": sector, "arena": arena, "object": obj}}})
    return cs.parse_step_response(text, NAME, SECTORS, ARENAS, OBJECTS).action


class AddressSpellingTest(unittest.TestCase):
    def setUp(self):
        cs.llm_reset()

    def test_object_spelled_with_wrong_vowel_takes_the_world_name(self):
        # run base_cinarli_n8_20261208_170807: "tezgâhinin" stood in the stored description
        a = parse("Has Fırın", "fırın salonu", "fırın tezgâhinin arkası")
        self.assertEqual(a.game_object, "fırın tezgâhının arkası")

    def test_object_without_diacritics_and_case(self):
        a = parse("Has Fırın", "fırın salonu", "Firin Tezgahinin Arkasi")
        self.assertEqual(a.game_object, "fırın tezgâhının arkası")

    def test_arena_spelling_is_snapped_too(self):
        a = parse("Has Fırın", "firin salonu", "masa")
        self.assertEqual(a.arena, "fırın salonu")

    def test_exact_object_is_kept(self):
        self.assertEqual(parse("Has Fırın", "fırın salonu", "fırın").game_object, "fırın")

    def test_unknown_object_is_left_alone(self):
        # "somewhere in the room": the path code drops an object it does not know
        self.assertEqual(parse("Has Fırın", "fırın salonu", "uçan halı").game_object, "uçan halı")


if __name__ == "__main__":
    unittest.main()
