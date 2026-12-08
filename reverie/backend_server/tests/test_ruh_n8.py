"""The eight-resident Çınarlı set (cinarli_n8, the start panel's "8"): the most a local model
answering 7-8 calls a minute carries with every resident deciding at least once a minute.
Eight distinct souls: each speaks in a voice of its own, few of them widowed or apart, and a
smaller set's texts name nobody who is not in it (build_town.py drops such sentences).
No model call."""

import json
import re
import unittest
from itertools import combinations
from pathlib import Path

import reverie
from persona.memory_structures.scratch import Scratch
from persona.turkce import fold

REPO = Path(__file__).resolve().parents[3]
BASES = REPO / "environment/frontend_server/storage/base"
TOWN = json.loads((REPO / "reverie/towns/cinarli.json").read_text("utf-8"))
N8 = ["Hasan Yılmaz", "Yusuf Korkmaz", "Recep Şen", "Nermin Şahin", "Fatma Arslan",
      "Zehra Erdem", "Osman Erdem", "Halime Korkmaz"]
APART = re.compile(r"\b(?:widow\w*|divorc\w*|separated)\b|\b(?:wife|husband) (?:died|passed)"
                   r"|\blost (?:his|her) (?:wife|husband)\b", re.I)


def scratches(base):
    for path in sorted((BASES / base / "personas").glob("*/bootstrap_memory/scratch.json")):
        yield json.loads(path.read_text(encoding="utf-8"))


def names_outside(base):
    members = set(TOWN["sets"][base])
    out = set()
    for c in TOWN["cast"]:
        if c["name"] not in members:
            out |= {c["name"], c["name"].split()[0]}
    return out


def texts(data):
    return {"learned": data["learned"], "currently": data["currently"], "soul": data["soul"],
            "soul_parts": json.dumps(data["soul_parts"], ensure_ascii=False)}


class SetTest(unittest.TestCase):
    def test_the_set_has_the_eight_four_men_four_women(self):
        self.assertEqual(TOWN["sets"]["cinarli_n8"], N8)
        cast = {c["name"]: c for c in TOWN["cast"]}
        genders = [cast[n]["gender"] for n in N8]
        self.assertEqual(genders.count("erkek"), 4)
        self.assertEqual(genders.count("kadın"), 4)
        ages = [cast[n]["age"] for n in N8]
        self.assertEqual((min(ages), max(ages)), (17, 72))

    def test_the_base_is_offered_and_loads(self):
        self.assertEqual(reverie.START_BASES["8"], "base_cinarli_n8")
        meta = json.loads((BASES / "cinarli_n8/reverie/meta.json").read_text("utf-8"))
        self.assertEqual(meta["fork_sim_code"], "base_cinarli_n8")
        self.assertEqual(meta["persona_names"], N8)
        for name in N8:
            s = Scratch(str(BASES / f"cinarli_n8/personas/{name}/bootstrap_memory/scratch.json"))
            self.assertEqual(s.name, name)
            self.assertTrue(s.soul and s.learned and s.voice, name)

    def test_the_page_offers_eight(self):
        html = (REPO / "environment/frontend_server/templates/home/home.html").read_text("utf-8")
        self.assertIn('<option value="8"', html)
        self.assertIn("8 kişi", html)


class NoStrangerTest(unittest.TestCase):
    def test_no_text_of_a_smaller_set_names_someone_outside_it(self):
        for base in ("cinarli_n8", "cinarli_n6"):
            outside = names_outside(base)
            for data in scratches(base):
                for field, text in texts(data).items():
                    for name in outside:
                        with self.subTest(base=base, who=data["name"], field=field, name=name):
                            self.assertIsNone(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text),
                                              text)

    def test_ties_inside_the_set_are_kept(self):
        learned = {d["name"]: d["learned"] for d in scratches("cinarli_n8")}
        for a, b in (("Halime Korkmaz", "Yusuf Korkmaz"), ("Yusuf Korkmaz", "Hasan Yılmaz"),
                     ("Osman Erdem", "Zehra Erdem"), ("Zehra Erdem", "Osman Erdem"),
                     ("Recep Şen", "Fatma Arslan"), ("Fatma Arslan", "Recep Şen"),
                     ("Hasan Yılmaz", "Yusuf Korkmaz")):
            self.assertIn(b, learned[a], (a, b))
        for data in scratches("cinarli_n8"):
            people = data["soul_parts"]["insanlar"]
            self.assertGreaterEqual(len(people), 2, data["name"])
            self.assertLessEqual(set(people), set(N8), data["name"])


class DistinctTest(unittest.TestCase):
    def test_no_two_voices_share_a_two_word_phrase(self):
        grams = {}
        for data in scratches("cinarli_n8"):
            own = set()
            for line in data["voice"]:
                words = re.findall(r"\w+", fold(line))
                own |= set(zip(words, words[1:]))
            grams[data["name"]] = own
        for a, b in combinations(grams, 2):
            self.assertFalse(grams[a] & grams[b], (a, b, grams[a] & grams[b]))

    def test_no_voice_doubles_a_word(self):
        for data in scratches("cinarli_n8"):
            for line in data["voice"]:
                words = re.findall(r"\w+", fold(line))
                self.assertFalse(any(x == y for x, y in zip(words, words[1:])), line)

    def test_at_most_two_are_widowed_or_apart(self):
        apart = [d["name"] for d in scratches("cinarli_n8")
                 if APART.search(" ".join(texts(d).values()))]
        self.assertLessEqual(len(apart), 2, apart)

    def test_the_baker_lives_with_his_wife(self):
        hasan = next(d for d in scratches("cinarli_n8") if d["name"] == "Hasan Yılmaz")
        self.assertIsNone(APART.search(" ".join(texts(hasan).values())))
        self.assertRegex(hasan["soul"] + hasan["learned"], r"\bwife\b")

    def test_no_meta_word_in_a_soul(self):
        for data in scratches("cinarli_n8"):
            text = " ".join(texts(data).values()).lower()
            for word in (" ai ", "model", "simulation", "game", "artificial", "player"):
                self.assertNotIn(word, f" {text} ", (data["name"], word))


if __name__ == "__main__":
    unittest.main()
