"""W8d madde 7: a validated stance on the talk line, kept true to the bond and the temper; an
answer far longer than the voice card shares the character gate's one retry; robotik_olc counts
both. FakeLLM only: no real model call."""

import asyncio
import datetime
import importlib.util
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import reverie
from persona import character, stance
from persona.persona import Persona
from persona.prompt_template import claude_structure as cs
from persona.prompt_template import local_prompt as lp
from tests.fakes import FakeLLM, fail
from tests.test_kisi import ASSISTANT

HERE = os.path.dirname(os.path.abspath(__file__))
SPEC = importlib.util.spec_from_file_location(
    "robotik_olc", os.path.join(HERE, "..", "..", "robotik_olc.py"))
ro = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ro)

VOICE = ["Olur.", "Gel, bak.", "Sıcak, al.", "Yarın erken gel."]  # Hasan: 2 words on average
LONG = "Elbette, memnuniyetle size yardımcı olurum ama önce fırının işlerini bitirmem gerekiyor"
SHORT = "Olur, gel."


def step_json(line=None, reply=None, stance_=None):
    social = {"wants_to_talk": bool(line), "target": "Ayşe" if line else None,
              "conversation_line": line}
    if stance_ is not None:
        social["stance"] = stance_
    data = {"continuing": False,
            "action": {"description": "fırında ekmek diziyor", "duration_minutes": 10,
                       "location": {"sector": "Has Fırın", "arena": "ana oda", "object": ""}},
            "social": social, "thoughts": []}
    if reply is not None:
        data["visitor_reply"] = reply
    return json.dumps(data, ensure_ascii=False)


def parse(text):
    return cs.parse_step_response(text, "Hasan Yılmaz", ["Has Fırın"], {"Has Fırın": ["ana oda"]},
                                  {}, current_sector="Has Fırın")


class StanceModule(unittest.TestCase):
    def test_parse_takes_the_five_and_nothing_else(self):
        for word in stance.STANCES:
            self.assertEqual(stance.parse(word), word)
        self.assertEqual(stance.parse(" Hayır "), "hayır")
        self.assertEqual(stance.parse("SOĞUK"), "soğuk")
        for junk in ("belki", "", None, 3, ["kabul"]):
            self.assertIsNone(stance.parse(junk))

    def draws(self, *args):
        return [stance.settle(*args, i / 200) for i in range(200)]

    def test_a_warm_yes_to_someone_one_holds_a_grudge_against_is_rare(self):
        got = self.draws("kabul", 0.5, 0.1, 1.0)
        self.assertLess(got.count("kabul"), 20)
        self.assertEqual(set(got), {"kabul", "soğuk"})
        touchy = self.draws("kabul", 0.25, 0.1, 1.2).count("kabul")
        easy = self.draws("kabul", 0.25, 0.1, 0.6).count("kabul")
        self.assertLess(touchy, easy)  # the touchier one keeps the warm yes less often

    def test_cold_to_someone_dear_turns_to_putting_it_off_mostly(self):
        got = self.draws("soğuk", 0.0, 0.7, 1.0)
        self.assertGreater(got.count("ertele"), got.count("soğuk"))

    def test_everything_else_is_left_alone(self):
        for s in stance.STANCES:
            self.assertEqual(self.draws(s, 0.0, 0.1, 1.0), [s] * 200)
        self.assertEqual(self.draws("hayır", 0.6, 0.0, 1.0), ["hayır"] * 200)
        self.assertEqual(self.draws("soğuk", 0.6, 0.7, 1.0), ["soğuk"] * 200)  # a grudge: cold fits


class StanceParse(unittest.TestCase):
    def test_the_field_is_read_and_validated(self):
        self.assertEqual(parse(step_json("Gel.", stance_="Hayır")).social.stance, "hayır")
        got = parse(step_json("Gel.", stance_="belki"))
        self.assertIsNone(got.social.stance)
        self.assertEqual(got.parse_errors, [])
        self.assertIsNone(parse(step_json("Gel.")).social.stance)

    def test_the_local_schema_and_the_rules_know_the_field(self):
        props = lp.step_schema(["Has Fırın"], ["Ayşe"])["properties"]["social"]["properties"]
        self.assertEqual(props["stance"]["enum"], [*stance.STANCES, None])
        self.assertNotIn("stance", lp.step_schema(["Has Fırın"], [])["properties"]["social"]["required"])
        self.assertIn('"stance"', lp._KIND_RULES["step"])


class SettleOnPersona(unittest.TestCase):
    def persona(self, rel):
        fake = SimpleNamespace(name="Hasan Yılmaz", scratch=SimpleNamespace(
            temperament={"negative_sensitivity": 0.9}, chatting_with=None,
            curr_time=datetime.datetime(2026, 12, 7, 9)))
        patch = mock.patch.object(reverie.emotions, "relation", return_value=rel)
        patch.start()
        self.addCleanup(patch.stop)
        return fake

    def social(self, kind):
        return SimpleNamespace(stance=kind, conversation_line="Tabii gelirim.", target="Ayşe")

    def test_a_grudge_turns_a_warm_yes_cold_on_most_days(self):
        fake = self.persona({"resentment": 0.6, "affection": 0.1})
        kept = 0
        for hour in range(60):
            fake.scratch.curr_time = datetime.datetime(2026, 12, 7) + datetime.timedelta(hours=hour)
            social = self.social("kabul")
            kept += Persona._settle_stance(fake, social) == "kabul"
            self.assertEqual(social.stance, Persona._settle_stance(fake, social))
        self.assertLess(kept, 15)

    def test_no_stance_or_no_line_is_nothing(self):
        fake = self.persona(None)
        self.assertIsNone(Persona._settle_stance(fake, self.social(None)))
        social = self.social("kabul")
        social.conversation_line = None
        self.assertIsNone(Persona._settle_stance(fake, social))
        self.assertEqual(Persona._settle_stance(fake, self.social("şaka")), "şaka")  # no bond: kept


class VoiceLength(unittest.TestCase):
    def setUp(self):
        for d in (cs._persona_clients, cs._persona_locks, cs._persona_usage,
                  cs._persona_initialized, cs._session_cost_seen):
            d.clear()
        cs.parse_coercions.clear()
        for p in (mock.patch.object(cs, "_spent_usd", 0.0),
                  mock.patch.object(cs, "BUDGET_USD", 1000.0),
                  mock.patch.object(cs, "DEBUG_VERBOSITY", 0),
                  mock.patch.object(cs, "_run_dir", None),
                  mock.patch.object(cs.emotions, "DB_PATH", ":memory:"),
                  mock.patch.object(cs.cli, "print_error", lambda *a, **k: None)):
            p.start()
            self.addCleanup(p.stop)
        self.persona = SimpleNamespace(name="Hasan Yılmaz", scratch=SimpleNamespace(voice=VOICE))
        self.client = cs.UnifiedPersonaClient(self.persona)

    def send(self, prompt="P"):
        return asyncio.run(self.client._send_prompt(prompt))

    def line(self, text):
        return json.loads(text)["social"]["conversation_line"]

    def test_too_long_is_measured_against_the_card(self):
        self.assertEqual(character.voice_words(VOICE), 2.0)
        self.assertTrue(character.too_long(LONG, VOICE))
        self.assertFalse(character.too_long(SHORT, VOICE))
        self.assertFalse(character.too_long("Bir iki üç dört beş altı yedi.", VOICE))  # under the floor
        self.assertFalse(character.too_long(LONG, None))
        self.assertFalse(character.too_long(LONG, []))

    def test_a_long_line_is_asked_again_once_and_the_short_one_is_used(self):
        with FakeLLM([step_json(LONG), step_json(SHORT)]) as llm:
            text, _ = self.send()
        self.assertEqual(self.line(text), SHORT)
        self.assertEqual(len(llm.calls), 2)
        self.assertTrue(llm.calls[1][0].endswith(cs.LENGTH_NUDGE))
        self.assertEqual(cs.parse_coercions["voice_long"], 1)
        self.assertEqual(cs.parse_coercions["character_break"], 0)

    def test_still_long_after_the_retry_is_accepted_with_its_speech(self):
        with FakeLLM([step_json(LONG), step_json(LONG), step_json(LONG)]) as llm:
            text, _ = self.send()
        self.assertEqual(len(llm.calls), 2, "one retry, no loop")
        self.assertEqual(self.line(text), LONG)

    def test_a_failed_retry_keeps_the_long_answer_whole(self):
        with FakeLLM([step_json(LONG), fail("timeout")]) as llm:
            text, _ = self.send()
        self.assertEqual(len(llm.calls), 2)
        self.assertEqual(self.line(text), LONG)
        self.assertIsNone(self.client.last_error)

    def test_the_visitor_reply_is_measured_too(self):
        with FakeLLM([step_json(reply=LONG), step_json(reply=SHORT)]) as llm:
            text, _ = self.send()
        self.assertEqual(json.loads(text)["visitor_reply"], SHORT)
        self.assertEqual(len(llm.calls), 2)

    def test_the_retry_is_shared_with_the_character_gate(self):
        bad = step_json(line=ASSISTANT[5] + " " + LONG)  # assistant mode AND long
        with FakeLLM([bad, bad, bad]) as llm:
            self.send()
        self.assertEqual(len(llm.calls), 2, "one shared retry")
        self.assertEqual(cs.parse_coercions["character_break"], 2)
        self.assertEqual(cs.parse_coercions["voice_long"], 0)

    def test_short_answers_and_a_town_without_cards_cost_nothing_extra(self):
        with FakeLLM([step_json(SHORT)]) as llm:
            self.send()
        self.assertEqual(len(llm.calls), 1)
        self.persona.scratch.voice = None
        with FakeLLM([step_json(LONG)]) as llm:
            self.send()
        self.assertEqual(len(llm.calls), 1)


class RobotikCounts(unittest.TestCase):
    TALKS = [[("Hasan Yılmaz", LONG, "kabul"), ("Ayşe Demir", "Tamam.", None),
              ("Hasan Yılmaz", "Olmaz.", "hayır"), ("Hasan Yılmaz", "Bakarız.", "ertele")]]

    def test_long_lines_ratio_and_stance_shares(self):
        voices = {"Hasan Yılmaz": VOICE}
        result = ro.analyze(self.TALKS, voices)
        hasan = result["per"]["Hasan Yılmaz"]
        self.assertEqual((hasan["lines"], hasan["long"]), (3, 1))
        self.assertEqual(hasan["stances"], {"kabul": 1, "hayır": 1, "ertele": 1})
        text = ro.render(result, voices)
        self.assertIn("TAVIR: kabul 1, ertele 1, hayır 1 (kabul dışı 67%)", text)
        self.assertEqual(text.strip().splitlines()[-1].split(":")[0], "ROBOTIK")
        ratio = hasan["words"] / hasan["lines"] / 2.0
        self.assertIn(f"{ratio:.1f}", text)

    def test_two_tuple_talks_still_count_and_no_stance_line_without_stances(self):
        result = ro.analyze([[("A", "Merhaba, nasılsın?"), ("B", "İyiyim.")]])
        self.assertEqual(result["total"]["lines"], 2)
        self.assertNotIn("TAVIR", ro.render(result))

    def test_the_record_carries_stance_and_the_cards_are_read_from_the_run(self):
        with tempfile.TemporaryDirectory() as run:
            with open(os.path.join(run, "conversations.jsonl"), "w", encoding="utf-8") as f:
                f.write(json.dumps({"id": "1", "lines": [
                    {"speaker": "Hasan Yılmaz", "text": "Olmaz.", "stance": "hayır"}]}) + "\n")
            folder = os.path.join(run, "personas", "Hasan Yılmaz", "bootstrap_memory")
            os.makedirs(folder)
            with open(os.path.join(folder, "scratch.json"), "w", encoding="utf-8") as f:
                json.dump({"voice": VOICE}, f)
            talks, voices = ro.load_talks(run), ro.load_voices(run)
        self.assertEqual(talks, [[("Hasan Yılmaz", "Olmaz.", "hayır")]])
        self.assertEqual(voices, {"Hasan Yılmaz": VOICE})


class RecordKeepsStance(unittest.TestCase):
    def test_the_conversation_record_names_the_settled_stance(self):
        server = reverie.ReverieServer.__new__(reverie.ReverieServer)
        server.sim_code = "w8d"
        server.curr_time = datetime.datetime(2026, 12, 7, 9)
        server.personas = {"Hasan Yılmaz": SimpleNamespace(_stances={"Olmaz.": "hayır"}),
                           "Ayşe Demir": SimpleNamespace()}
        group = reverie.ConversationGroup(participants={"Hasan Yılmaz", "Ayşe Demir"})
        group.add_line("Ayşe Demir", "Gelir misin?", server.curr_time)
        group.add_line("Hasan Yılmaz", "Olmaz.", server.curr_time)
        with tempfile.TemporaryDirectory() as run:
            os.makedirs(os.path.join(run, "w8d"))
            with mock.patch.object(reverie, "fs_storage_runs", run):
                server._store_group(group)
            with open(os.path.join(run, "w8d", "conversations.jsonl"), encoding="utf-8") as f:
                rec = json.loads(f.readline())
        self.assertEqual([ln.get("stance") for ln in rec["lines"]], [None, "hayır"])


if __name__ == "__main__":
    unittest.main()
