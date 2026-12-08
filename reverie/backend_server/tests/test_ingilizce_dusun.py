"""Local provider: residents think in English, everything visible or regex-read stays Turkish."""

import json
import re
import unittest
from pathlib import Path
from types import SimpleNamespace as N

from persona import soul
from persona.prompt_template import local_prompt as lp
from tests.test_llm_local_prompt import persona

REPO = Path(__file__).resolve().parents[3]
BASES = REPO / "environment/frontend_server/storage/base"
TURKISH_LETTERS = re.compile(r"[çğıöşüÇĞİÖŞÜ]")
# Words that only a Turkish sentence carries (a plain-ASCII Turkish line has no letters above)
TURKISH_WORDS = re.compile(r"\b(?:ve|bir|için|olarak|gibi|çok|ama|kendi|daha|değil)\b")


def narrative(text):
    """The English narration: Turkish quotes (catchphrases kept as spoken) cut out."""
    return re.sub(r'"[^"]*"', "", text)


def scratches(base):
    for path in sorted((BASES / base / "personas").glob("*/bootstrap_memory/scratch.json")):
        yield json.loads(path.read_text(encoding="utf-8"))


class RulesTest(unittest.TestCase):
    def test_step_rules_think_in_english_and_show_turkish(self):
        text = lp.system_message("step")
        self.assertIn("Think in English", text)
        self.assertIn("natural, everyday Turkish", text)
        self.assertIn("Write only `thoughts` in English", text)
        self.assertIn("feelings[].summary", text)
        self.assertNotIn("`feelings[].summary` in English", text)
        for field in ("action.description", "conversation_line", "visitor_reply", "diary"):
            self.assertIn(field, text)
        self.assertIn("Copy place and person names exactly", text)
        self.assertNotIn("Yalnızca Türkçe yaz ve düşün", text)

    def test_every_kind_has_the_language_rule(self):
        for kind in lp.KINDS:
            text = lp.system_message(kind)
            self.assertIn("Think in English", text, kind)
            self.assertLessEqual(len(text), lp.RULES_MAX_CHARS, kind)

    def test_residents_are_real_people(self):
        text = lp.system_message("step").lower()
        for word in ("real person", "not real", "never talk like a helper or a service"):
            self.assertIn(word, text)

    def test_diary_and_plan_and_dream_are_written_in_turkish(self):
        for kind in ("diary", "plan", "text"):
            self.assertIn("Turkish", lp.system_message(kind), kind)
        self.assertIn("NOT", lp.system_message("diary"))
        self.assertIn("TARTI", lp.system_message("diary"))
        self.assertIn("YARIN", lp.system_message("diary"))

    def test_stances_stay_turkish(self):
        text = lp.system_message("step")
        for word in ("kabul", "ertele", "hayır", "şaka", "soğuk"):
            self.assertIn(word, text)


class IdentityTest(unittest.TestCase):
    def test_english_labels_turkish_names(self):
        p = persona(voice=["Olur.", "Gel, bak."], soul_parts={"bilinmeyene": "kaderci"})
        text = lp.identity_block(p)
        for label in ("Name: Aylin Demir", "Age: 34", "Job: fırıncı", "Background:", "Home:",
                      "Likes:", "Dislikes:", "Humor:", "Inner life (private, never say aloud):"):
            self.assertIn(label, text)
        self.assertIn("Çınarlı Mahallesi", text)
        self.assertIn("Çınar Fırın", text)
        self.assertIn("Your way of speaking (Turkish examples; do not repeat verbatim): "
                      "Olur. Gel, bak.", text)
        for old in ("Adın", "Mesleğin", "Konuşma tarzın", "İç dünyan"):
            self.assertNotIn(old, text)

    def test_temper_line_is_english_but_keeps_the_address_form(self):
        sc = N(soul_parts={"bilinmeyene": "ürkek"}, age=60)
        line = soul.core_line(sc)
        self.assertIn("ürkek", line)
        self.assertIn('"siz"', line)
        self.assertIn("Turkish", line)
        self.assertFalse(TURKISH_LETTERS.search(line.replace("ürkek", "")), line)

    def test_picked_parts_are_english_labelled(self):
        sc = N(soul_parts={"gecmis": "Born in town.", "inanc": "Quietly devout.",
                           "insanlar": {"Halime Korkmaz": "Respects her."}})
        lines = soul.pick(sc, ["Halime Korkmaz"], unknown=True, now=N(hour=12))
        self.assertTrue(lines[0].startswith("Your belief:"), lines)
        self.assertTrue(lines[1].startswith("You and Halime:"), lines)


class TownFilesTest(unittest.TestCase):
    def test_souls_are_english_goals_and_lifestyle_stay_turkish(self):
        for base in ("cinarli_n6", "cinarli_n8", "cinarli_n16"):
            for data in scratches(base):
                name = data["name"]
                self.assertFalse(TURKISH_WORDS.search(narrative(data["soul"])), (name, data["soul"]))
                for key in soul.PARTS:
                    self.assertFalse(TURKISH_WORDS.search(narrative(data["soul_parts"][key])),
                                     (name, key, data["soul_parts"][key]))
                self.assertIn(data["soul_parts"]["bilinmeyene"], soul.TEMPERS)
                self.assertTrue(TURKISH_WORDS.search(data["lifestyle"]) or
                                TURKISH_LETTERS.search(data["lifestyle"]), name)
                for g in data["goals"]:
                    self.assertTrue(TURKISH_LETTERS.search(g["text"]) or
                                    TURKISH_WORDS.search(g["text"]), (name, g["text"]))

    def test_innate_stays_turkish_for_the_forgetting_words(self):
        for data in scratches("cinarli_n16"):
            self.assertTrue(TURKISH_LETTERS.search(data["innate"]) or
                            re.search(r"sabırlı|sakin|neşeli|konuşkan|çalışkan|meraklı|otoriter",
                                      data["innate"]), data["name"])

    def test_learned_keeps_full_names(self):
        for data in scratches("cinarli_n6"):
            self.assertFalse(TURKISH_WORDS.search(narrative(data["learned"])), data["name"])
            self.assertIn(data["name"].split()[0], data["learned"])


class DiaryTurkishInDiaryKindTest(unittest.TestCase):
    def test_diary_rules_ask_for_turkish_text(self):
        text = lp.system_message("diary")
        self.assertIn("Turkish", text)
        self.assertIn("first person", text)


class EnglishThoughtNegationTest(unittest.TestCase):
    def test_english_negation_is_not_a_copy(self):
        from persona import recall
        self.assertFalse(recall.near_copy("Halime is at the bakery today", "Halime is not at the bakery today"))
        self.assertTrue(recall.near_copy("Halime is at the bakery today", "Halime is at the bakery today."))

    def test_contracted_english_negation_is_not_a_copy(self):
        from persona import recall
        for neg in ("can't", "couldn't", "wouldn't", "shouldn't", "haven't", "hasn't", "weren't", "won't"):
            self.assertFalse(recall.near_copy("I can go to the bakery today",
                                              f"I {neg} go to the bakery today"), neg)
        self.assertTrue(recall.near_copy("I can't go to the bakery today", "I can't go to the bakery today."))


if __name__ == "__main__":
    unittest.main()
