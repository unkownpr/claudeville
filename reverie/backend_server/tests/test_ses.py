"""WP26: each Çınarlı resident has a voice card (example lines) that reaches the prompts, and
robotik_olc.py counts robotic phrases, echoes and repeats in a run's talks. No model call."""

import contextlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from persona import turkce
from persona.memory_structures.scratch import Scratch
from persona.prompt_template import claude_structure as cs
from persona.prompt_template import local_prompt as lp
from tests.test_emotions_money_needs import FreshMinds
from tests.test_llm_local_prompt import persona as local_persona
from tests.test_persona import make_persona

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "../../.."))
TOWN = os.path.join(REPO, "reverie/towns/cinarli.json")
BASE_N6 = os.path.join(REPO, "environment/frontend_server/storage/base/cinarli_n6")
BASE_N16 = os.path.join(REPO, "environment/frontend_server/storage/base/cinarli_n16")
BASE_N8 = os.path.join(REPO, "environment/frontend_server/storage/base/cinarli_n8")

_spec = importlib.util.spec_from_file_location(
    "robotik_olc", os.path.join(REPO, "reverie", "robotik_olc.py"))
ro = importlib.util.module_from_spec(_spec)
VOICE = ["Hı hı.", "Gel, bak.", "Sıcak, al."]


def town():
    with open(TOWN, encoding="utf-8") as f:
        return json.load(f)


class VoiceDataTest(unittest.TestCase):
    def test_every_resident_has_a_distinct_short_voice(self):
        cast = town()["cast"]
        self.assertEqual(len(cast), 16)
        seen = set()
        for p in cast:
            v = p.get("voice")
            self.assertIsInstance(v, list, p["name"])
            self.assertIn(len(v), (3, 4), p["name"])
            self.assertTrue(all(isinstance(x, str) and x.strip() for x in v), p["name"])
            self.assertLessEqual(len(" ".join(v)), 240, p["name"])
            self.assertNotIn(tuple(v), seen, p["name"])
            seen.add(tuple(v))

    def test_no_sentence_names_anyone_in_the_cast(self):
        cast = town()["cast"]
        names = set()
        for p in cast:
            names.add(turkce.fold(p["name"]))
            names.update(turkce.fold(part) for part in p["name"].split())
        for p in cast:
            for line in p["voice"]:
                words = set(turkce.fold(line).replace(",", " ").replace(".", " ").split())
                for n in names:
                    if " " in n:
                        self.assertNotIn(n, turkce.fold(line), p["name"])
                    else:
                        self.assertNotIn(n, words, f"{p['name']}: {line}")

    def test_sets_carry_the_voice(self):
        for base in (BASE_N6, BASE_N8, BASE_N16):
            for name in os.listdir(os.path.join(base, "personas")):
                s = Scratch(os.path.join(base, "personas", name, "bootstrap_memory/scratch.json"))
                src = next(p for p in town()["cast"] if p["name"] == name)
                self.assertEqual(s.voice, src["voice"], name)


class PromptTest(FreshMinds):
    def test_local_identity_block_gets_the_line(self):
        text = lp.identity_block(local_persona(voice=VOICE))
        self.assertIn("Your way of speaking (Turkish examples; do not repeat verbatim): ", text)
        self.assertIn("Hı hı. Gel, bak. Sıcak, al.", text)

    def test_local_identity_block_unchanged_without_voice(self):
        without = lp.identity_block(local_persona())
        self.assertNotIn("Your way of speaking", without)
        self.assertEqual(lp.identity_block(local_persona(voice=None)), without)
        self.assertEqual(lp.identity_block(local_persona(voice=[])), without)

    def test_claude_identity_section(self):
        def initial(voice):
            p = make_persona("Hasan Yılmaz")
            p.scratch.soul = "En derin dileği: fırın yansın."
            if voice:
                p.scratch.voice = voice
            with mock.patch.object(cs, "_get_recent_memories", return_value=""):
                return cs.build_initial_prompt(p)

        plain = initial(None)
        self.assertNotIn("Your way of speaking", plain)
        voiced = initial(VOICE)
        self.assertIn("Your way of speaking (Turkish examples; do not repeat verbatim): ", voiced)
        self.assertIn("Hı hı. Gel, bak. Sıcak, al.", voiced)
        self.assertLess(voiced.index("YOUR SOUL"), voiced.index("Your way of speaking"))
        self.assertLess(voiced.index("Your way of speaking"), voiced.index("YOUR LIFE"))
        line = next(x for x in voiced.splitlines() if x.startswith("Your way of speaking"))
        self.assertEqual(voiced.replace(line + "\n", "", 1), plain)

    def test_set_resident_reaches_local_identity(self):
        s = Scratch(os.path.join(BASE_N6, "personas/Hasan Yılmaz/bootstrap_memory/scratch.json"))
        self.assertTrue(s.voice)
        p = local_persona(voice=s.voice, name="Hasan Yılmaz")
        self.assertIn("Your way of speaking", lp.identity_block(p))

    def test_longest_soul_identity_growth_is_small(self):
        cast = town()["cast"]
        longest = max(cast, key=lambda p: len(p["soul"]))
        with_voice = len(lp.identity_block(local_persona(soul=longest["soul"], voice=longest["voice"])))
        without = len(lp.identity_block(local_persona(soul=longest["soul"])))
        growth = with_voice - without
        print(f"\nidentity growth (longest soul {longest['name']}): +{growth} chars")
        self.assertLessEqual(growth, 240 + 80)


class SaveLoadTest(unittest.TestCase):
    def test_voice_survives_save_and_load(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "scratch.json")
            s = Scratch(path)
            s.name = "Hasan Yılmaz"
            s.voice = VOICE
            s.save(path)
            self.assertEqual(Scratch(path).voice, VOICE)

    def test_old_scratch_without_voice_loads(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "scratch.json")
            s = Scratch(path)
            s.name = "Hasan Yılmaz"
            s.save(path)
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            data.pop("voice", None)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f)
            self.assertIsNone(Scratch(path).voice)


# (speaker, line); one talk
KNOWN = [
    ("Hasan", "Günaydın, bugün ekmek taze çıktı."),
    ("Zehra", "Bugün ekmek taze çıktı, günaydın."),            # echo of the line before
    ("Hasan", "Anlıyorum, size nasıl yardımcı olabilirim?"),   # 3 hits, 1 robotic line
    ("Zehra", "Kesinlikle, harika bir fikir."),                # 2 hits, 1 robotic line
    ("Hasan", "Yarın erken gel."),
    ("Zehra", "Yarın erken gel."),                             # 3 words: not an echo
    ("Hasan", "Fırında yeni ekmek var."),
    ("Zehra", "Yarın erken gel."),                             # same speaker, same line again
]
CLEAN = [("Hasan", "Fırında sıcak ekmek var."), ("Zehra", "Bir tane alayım, teşekkürler."),
         ("Hasan", "Buyur, yeni çıktı."), ("Zehra", "Yarın yine gelirim.")]


class RobotikTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _spec.loader.exec_module(ro)

    def test_known_counts(self):
        r = ro.analyze([KNOWN])
        t = r["total"]
        self.assertEqual((t["lines"], t["robotic_lines"], t["hits"], t["echo"], t["repeat"]),
                         (8, 2, 5, 1, 1))
        self.assertEqual(r["per"]["Zehra"]["lines"], 4)
        self.assertEqual(r["per"]["Zehra"]["robotic_lines"], 1)
        self.assertEqual(r["per"]["Zehra"]["echo"], 1)
        self.assertEqual(r["per"]["Zehra"]["repeat"], 1)
        self.assertEqual(r["per"]["Hasan"]["robotic_lines"], 1)
        self.assertEqual(r["per"]["Hasan"]["repeat"], 0)

    def test_clean_is_zero(self):
        t = ro.analyze([CLEAN])["total"]
        self.assertEqual((t["lines"], t["robotic_lines"], t["hits"], t["echo"], t["repeat"]),
                         (4, 0, 0, 0, 0))

    def test_echo_does_not_cross_talks(self):
        t = ro.analyze([KNOWN[:1], KNOWN[1:2]])["total"]
        self.assertEqual(t["echo"], 0)

    def run_main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = ro.main(list(args))
        return rc, out.getvalue()

    def write_run(self, d, talks):
        with open(os.path.join(d, "conversations.jsonl"), "w", encoding="utf-8") as f:
            for i, talk in enumerate(talks):
                lines = [{"t": None, "speaker": s, "to": None, "text": x} for s, x in talk]
                f.write(json.dumps({"id": str(i), "participants": [], "lines": lines}) + "\n")

    def test_main_reads_a_run_dir(self):
        with tempfile.TemporaryDirectory() as d:
            self.write_run(d, [KNOWN])
            rc, text = self.run_main(d)
        self.assertEqual(rc, 0)
        self.assertIn("Zehra", text)
        self.assertEqual(text.strip().splitlines()[-1], "ROBOTIK: 25.0%")

    def test_main_clean_run(self):
        with tempfile.TemporaryDirectory() as d:
            self.write_run(d, [CLEAN])
            rc, text = self.run_main(os.path.join(d, "conversations.jsonl"))
        self.assertEqual(rc, 0)
        self.assertEqual(text.strip().splitlines()[-1], "ROBOTIK: 0.0%")

    def test_open_talk_records_with_one_id_are_joined(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "conversations.jsonl"), "w", encoding="utf-8") as f:
                for s, x in KNOWN[:2]:
                    rec = {"id": "a", "lines": [{"speaker": s, "text": x}]}
                    f.write(json.dumps(rec) + "\n")
            talks = ro.load_talks(d)
        self.assertEqual(len(talks), 1)
        self.assertEqual(ro.analyze(talks)["total"]["echo"], 1)

    def test_missing_data_says_so(self):
        with tempfile.TemporaryDirectory() as d:
            rc, text = self.run_main(d)
        self.assertNotEqual(rc, 0)
        self.assertIn("veri yok", text)


if __name__ == "__main__":
    unittest.main()
