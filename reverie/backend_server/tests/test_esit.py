"""Cinarli has as many women as men: in the whole cast and in every ready set.

Each resident of reverie/towns/cinarli.json carries "gender" ("kadın" | "erkek"). Code never
reads the field (older records have none); it exists so this test can keep the town balanced.
The sprite must look like the resident: SPRITE_LOOKS was judged by opening the sheets.
"""
import json
import unittest
from pathlib import Path

TOWN = Path(__file__).resolve().parents[2] / "towns" / "cinarli.json"

# Sprite sheets that read as a woman / a man (the unused ones are left out on purpose).
WOMAN_SPRITES = {"Abigail_Chen", "Ayesha_Khan", "Hailey_Johnson", "Isabella_Rodriguez", "Jane_Moreno",
                 "Jennifer_Moore", "Latoya_Williams", "Maria_Lopez", "Mei_Lin", "Tamara_Taylor"}
MAN_SPRITES = {"Arthur_Burton", "Carlos_Gomez", "Francisco_Lopez", "Giorgio_Rossi", "John_Lin",
               "Rajiv_Patel", "Ryan_Park", "Sam_Moore", "Tom_Moreno"}


class GenderBalanceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = json.loads(TOWN.read_text("utf-8"))
        cls.gender = {c["name"]: c.get("gender") for c in cls.src["cast"]}

    def test_every_resident_has_a_gender(self):
        for name, gender in self.gender.items():
            self.assertIn(gender, ("kadın", "erkek"), name)

    def test_the_cast_is_half_women_half_men(self):
        women = [n for n, g in self.gender.items() if g == "kadın"]
        self.assertEqual(len(self.gender), 16)
        self.assertEqual(len(women), 8, women)

    def test_every_set_is_balanced(self):
        self.assertTrue(self.src["sets"])
        for base, members in self.src["sets"].items():
            women = sum(1 for n in members if self.gender[n] == "kadın")
            men = len(members) - women
            self.assertLessEqual(abs(women - men), len(members) % 2, f"{base}: {women} women, {men} men")

    def test_the_sprite_looks_like_the_resident(self):
        for person in self.src["cast"]:
            sprite = person["sprite"]
            if person["gender"] == "kadın":
                self.assertIn(sprite, WOMAN_SPRITES, f"{person['name']} is a woman but wears {sprite}")
            else:
                self.assertIn(sprite, MAN_SPRITES, f"{person['name']} is a man but wears {sprite}")

    def test_no_two_residents_share_a_sprite(self):
        sprites = [c["sprite"] for c in self.src["cast"]]
        self.assertEqual(len(sprites), len(set(sprites)))


if __name__ == "__main__":
    unittest.main()
