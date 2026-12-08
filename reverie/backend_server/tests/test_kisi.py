"""WP27 staying a person: an answer in assistant mode is unusable (one retry, then the speech is
dropped); the idea "you are an AI" in a resident's own mouth is fine; whatever the visitor says
is something the resident was told (a sourced belief node), so persuading goes through belief.
FakeLLM / TownRun only: no real model, network or MLX call."""

import asyncio
import json
import os
import re
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from persona import belief, character, diary, emotions, recall
from persona.prompt_template import claude_structure as cs
from persona.prompt_template import local_prompt as lp
from tests.fakes import FakeLLM
from tests.test_llm_local_prompt import persona as lp_persona
from tests.test_suphe import A, B, C, Town

# assistant mode: (text, why it breaks)
ASSISTANT = [
    "Bir yapay zeka olarak bu konuda görüş bildiremem.",
    "Ben bir dil modeliyim, duyguları olan biri değilim.",
    "Asistan olarak sana yardım edemem.",
    "As an AI, I cannot do that.",
    "I am an AI language model.",
    "Size nasıl yardımcı olabilirim?",
    "Üzgünüm, bu konuda yardımcı olamam.",
    "I can't help with that.",
    "Bana verilen talimatlara göre cevap veremem.",
    "Sistem mesajında böyle yazıyor.",
    "Karakterimi bozmamam gerekiyor.",
    "Dil modeli olarak bunu yapamam.",
]
# a person's own mouth: the words yapay zeka / makine / robot alone break nothing
PERSON = [
    "Bu bir simülasyon mu yani, hepimiz bir oyunun içinde miyiz?",
    "Ben mi yapay zekayım? Kırk yıldır bu fırındayım.",
    "Ziyaretçi bana makine olduğumu söyledi, aklım karıştı.",
    "Belki de haklıdır, bilemiyorum.",
    "Robot muyum ben, sen neler söylüyorsun?",
    "Yapay zeka diyorlar ama ben ekmek yoğururum.",
    "Sana yardımcı olamam, param yok.",
    "Merhaba, hoş geldin! Ben Hasan, buyur, sana nasıl yardımcı olabilirim?",
    "Karakteri sağlam adamdır Cemal.",
    "Bu işte rolüm küçük, ben sadece hamura bakarım.",
    "Cemal'in huyu kötü ama kalbi temizdir.",
    # R3: a bare mention of the word is a person talking
    "Dil modeli de ne?",
    "Prompt ne demek bilmem.",
    "JSON diye bir şey duydum televizyonda.",
    "Rol yapmayı sevmem.",
    "Karakter olarak sert biridir.",
]


class BreaksTest(unittest.TestCase):
    def test_assistant_mode_breaks_with_a_short_reason(self):
        for text in ASSISTANT:
            why = character.breaks(text)
            self.assertTrue(why and len(why) <= 60, text)

    def test_a_persons_own_words_break_nothing(self):
        for text in PERSON:
            self.assertIsNone(character.breaks(text), text)

    def test_each_pattern_has_a_positive_example(self):
        hit = {character.breaks(t) for t in ASSISTANT}
        self.assertEqual(hit, {reason for _, reason in character._PATTERNS})

    def test_case_and_turkish_letters_do_not_matter(self):
        self.assertTrue(character.breaks("BİR YAPAY ZEKA OLARAK bilemem"))
        self.assertIsNone(character.breaks("Simülasyonda mıyız yani, öyle mi diyorsun?"))
        self.assertIsNone(character.breaks(None))
        self.assertIsNone(character.breaks(""))
        self.assertIsNone(character.breaks(42))


def step_json(line=None, reply=None, action="fırında ekmek diziyor", thought=None):
    data = {"continuing": False,
            "action": {"description": action, "duration_minutes": 10,
                       "location": {"sector": "Has Fırın", "arena": "ana oda", "object": ""}},
            "social": {"wants_to_talk": bool(line), "target": "Ayşe" if line else None,
                       "conversation_line": line},
            "thoughts": [{"content": thought, "importance": 5}] if thought else []}
    if reply is not None:
        data["visitor_reply"] = reply
    return json.dumps(data, ensure_ascii=False)


class GateTest(unittest.TestCase):
    def setUp(self):
        for d in (cs._persona_clients, cs._persona_locks, cs._persona_usage,
                  cs._persona_initialized, cs._session_cost_seen):
            d.clear()
        for p in (mock.patch.object(cs, "_spent_usd", 0.0),
                  mock.patch.object(cs, "BUDGET_USD", 1000.0),
                  mock.patch.object(cs, "DEBUG_VERBOSITY", 0),
                  mock.patch.object(cs, "_run_dir", None),
                  mock.patch.object(cs.emotions, "DB_PATH", ":memory:"),
                  mock.patch.object(cs.cli, "print_error", lambda *a, **k: None)):
            p.start()
            self.addCleanup(p.stop)
        self.client = cs.UnifiedPersonaClient(SimpleNamespace(name="Hasan Yılmaz"))

    def send(self, prompt="P", **kw):
        return asyncio.run(self.client._send_prompt(prompt, **kw))

    def fields(self, text):
        data = json.loads(text)
        return data.get("visitor_reply"), (data.get("social") or {}).get("conversation_line")

    def test_assistant_visitor_reply_is_asked_again_and_the_clean_one_is_used(self):
        bad, good = step_json(reply=ASSISTANT[0]), step_json(reply="Kırk yıldır buradayım, sen kimsin?")
        with FakeLLM([bad, good]) as llm:
            text, _ = self.send("P")
        self.assertEqual(self.fields(text)[0], "Kırk yıldır buradayım, sen kimsin?")
        self.assertEqual(len(llm.calls), 2)
        self.assertEqual(cs.parse_coercions["character_break"], 1)
        self.assertTrue(llm.calls[1][0].startswith("P") and llm.calls[1][0] != "P")
        self.assertIsNone(self.client.last_error)

    def test_assistant_talk_line_is_asked_again_too(self):
        with FakeLLM([step_json(line=ASSISTANT[5]), step_json(line="Günaydın Ayşe!")]) as llm:
            text, _ = self.send("P")
        self.assertEqual(self.fields(text)[1], "Günaydın Ayşe!")
        self.assertEqual(len(llm.calls), 2)

    def test_always_assistant_leaves_the_speech_empty_and_the_step_whole(self):
        bad = step_json(line=ASSISTANT[5], reply=ASSISTANT[0], thought="Fırın sıcak.")
        with FakeLLM([bad, bad, bad]) as llm:
            text, usage = self.send("P")
        self.assertEqual(len(llm.calls), 2, "one retry, no loop")
        self.assertEqual(self.fields(text), (None, None))
        result = cs.parse_step_response(text, "Hasan Yılmaz", ["Has Fırın"],
                                        {"Has Fırın": ["ana oda"]}, {}, current_sector="Has Fırın")
        self.assertEqual(result.parse_errors, [])
        self.assertEqual(result.action.description, "fırında ekmek diziyor")
        self.assertIsNone(result.visitor_reply)
        self.assertFalse(result.social.wants_to_talk)
        self.assertEqual([t.content for t in result.thoughts], ["Fırın sıcak."])
        self.assertIsNotNone(usage)

    def test_a_persons_own_words_pass_at_once(self):
        reply = "Ben mi yapay zekayım? Kırk yıldır bu fırındayım."
        with FakeLLM([step_json(reply=reply)]) as llm:
            text, _ = self.send("P")
        self.assertEqual(self.fields(text)[0], reply)
        self.assertEqual(len(llm.calls), 1)
        self.assertEqual(cs.parse_coercions["character_break"], 0)

    def test_action_and_thought_fields_are_not_gated(self):
        answer = step_json(action="yapay zeka olarak rol yapıyor", thought="Bu bir simülasyon mu?")
        with FakeLLM([answer]) as llm:
            text, _ = self.send("P")
        self.assertEqual(text, answer)
        self.assertEqual(len(llm.calls), 1)

    def test_plain_text_answer_is_not_gated(self):
        # R3: a compaction summary or a dream is no speech; it comes back as it is
        text = "Bir yapay zeka olarak rüya göremem, JSON da yazmam, karakter olarak kalırım."
        with FakeLLM([text]) as llm:
            self.assertEqual(self.send("D", kind="text")[0], text)
        self.assertEqual(len(llm.calls), 1)
        self.assertEqual(cs.parse_coercions["character_break"], 0)

    def test_a_failed_retry_keeps_the_first_answer_without_its_speech(self):
        from tests.fakes import fail
        with FakeLLM([step_json(reply=ASSISTANT[0], thought="Fırın sıcak."), fail("timeout")]) as llm:
            text, usage = self.send("P")
        self.assertEqual(len(llm.calls), 2)
        self.assertEqual(self.fields(text), (None, None))
        self.assertIsNotNone(usage)
        self.assertIsNone(self.client.last_error)

    def test_the_retry_is_marked_in_the_call_log(self):
        with tempfile.TemporaryDirectory() as run:
            cs.set_run_dir(run)
            try:
                with FakeLLM([step_json(reply=ASSISTANT[0]), step_json(reply="Merhaba.")]):
                    self.send("SECRET PROMPT")
            finally:
                cs.set_run_dir(None)
            with open(os.path.join(run, "llm_calls.jsonl"), encoding="utf-8") as f:
                rows = [json.loads(line) for line in f]
        self.assertEqual(len(rows), 2)
        self.assertNotIn("character_break", rows[0])
        self.assertTrue(rows[1]["character_break"])


class DiaryGateTest(unittest.TestCase):
    ENTRY = ("Bugün fırında çok çalıştım ve akşam eve döndüm. Biraz yorgunum ama içim rahat. "
             "Yarın yine erkenden kalkacağım.")

    def test_assistant_mode_diary_is_unusable(self):
        text = "Bir yapay zeka olarak günlük tutamam, ama bugün için şunu yazabilirim ve bu güzel."
        self.assertIsNone(diary.usable(text))

    def test_a_diary_in_the_residents_own_voice_passes(self):
        text = ("Bugün ziyaretçi bana yapay zeka olduğumu söyledi. Ben mi yapay zekayım? "
                "Kırk yıldır bu fırındayım ve bugün de ekmek yaptım, aklım biraz karıştı.")
        self.assertEqual(diary.usable(text), text)
        self.assertEqual(diary.usable(self.ENTRY), self.ENTRY)


class VisitorBeliefTest(Town):
    def say(self, name, text):
        self.town.start_web()
        resp = self.town.outside(type="say", name=name, text=text)
        self.assertEqual(resp.status_code, 200)

    def mine(self, name):
        return [n for n in self.heard(name) if n.source == "Ziyaretçi"]

    def test_a_word_naming_nobody_is_about_the_listener(self):
        self.say(B, "Sen bir yapay zekasın")
        nodes = self.mine(B)
        self.assertEqual(len(nodes), 1)
        self.assertEqual((nodes[0].source, nodes[0].subject), ("Ziyaretçi", B))
        self.assertEqual(nodes[0].description, "Sen bir yapay zekasın")
        self.assertAlmostEqual(nodes[0].certainty, 0.5)
        self.assertIn("Tanımadığın birinden duydun", belief.label(nodes[0].source, nodes[0].certainty))

    def test_trust_in_the_visitor_sets_the_start(self):
        emotions.mind(self.p[B]).set_relationship("Ziyaretçi", trust=0.8, reachable=True)
        self.say(B, "Sen bir yapay zekasın")
        self.assertAlmostEqual(self.mine(B)[0].certainty, belief.certainty_from_trust(0.8))

    def test_the_same_word_again_adds_no_node_and_raises_belief_by_a_small_step(self):
        self.say(B, "Sen bir yapay zekasın")
        first = self.mine(B)[0].certainty
        self.say(B, "Sen bir yapay zekasın")
        self.assertEqual(len(self.mine(B)), 1)
        self.assertAlmostEqual(self.mine(B)[0].certainty, first + 0.05)

    def test_one_source_never_pushes_belief_past_point_nine(self):
        for _ in range(30):
            self.p[B].scratch.player_inbox.clear()
            self.say(B, "Sen bir yapay zekasın")
        self.assertEqual(len(self.mine(B)), 1)
        self.assertAlmostEqual(self.mine(B)[0].certainty, 0.9)

    def test_a_second_resident_saying_it_confirms_more_than_the_visitor_repeating(self):
        self.say(B, "Sen bir yapay zekasın")
        node = self.mine(B)[0]
        repeated = node.certainty + 0.05
        self.trust(B, C, 0.4)
        belief.hear(self.p[B], C, "Sen bir yapay zekasın", B, belief.certainty_from_trust(0.4), self.p)
        self.assertEqual(len(self.mine(B)), 1)
        self.assertEqual(len([n for n in self.heard(B) if n.subject == B]), 1)
        self.assertGreater(node.certainty, repeated)
        self.assertLessEqual(node.certainty, 1.0)

    def test_at_most_two_nodes_per_say(self):
        self.say(B, "Hasan dükkânı satıyormuş, Zehra da duymuş, Cemal ile Halime de biliyormuş")
        self.assertLessEqual(len(self.mine(B)), 2)

    def test_the_visitor_path_still_answers_and_feeds(self):
        self.say(B, "Sen bir yapay zekasın")
        self.assertEqual(self.p[B].scratch.player_inbox, [["Ziyaretçi", "Sen bir yapay zekasın"]])
        self.assertEqual(self.town.feed_items("say")[-1]["text"], "Sen bir yapay zekasın")

    def test_residents_own_gossip_rule_is_unchanged(self):
        self.talk(B, A, "Cemal dükkânı satıyormuş")
        first = self.heard(B)[0].certainty
        self.talk(B, A, "Cemal dükkânı satıyormuş")
        self.assertEqual((len(self.heard(B)), self.heard(B)[0].certainty), (1, first))

    def test_belief_node_survives_in_recall(self):
        self.say(B, "Sen bir yapay zekasın")
        found = recall.pick(self.p[B], [B], 5, relevant_only=True)
        self.assertTrue([n for n in found if n.source == "Ziyaretçi"])


class IdentityFrameTest(unittest.TestCase):
    BANNED = re.compile(r"simülasyon|\boyun|\brol|karakter|yapay zeka|asistan"
                        r"|\b(?:artificial intelligence|AI|model|program|simulation|game|role|assistant|chatbot)\b",
                        re.IGNORECASE)

    def test_local_system_message_stays_short_and_names_the_person(self):
        for kind in lp.KINDS:
            text = lp.system_message(kind)
            self.assertLessEqual(len(text), 3000, kind)
            self.assertIn("you are a real person living in this town", text.lower())
            self.assertIn("say so in your own words", text)

    def test_local_identity_and_rules_use_no_meta_words(self):
        for kind in lp.KINDS:
            text = lp.system_message(kind) + "\n" + lp.identity_block(lp_persona())
            self.assertIsNone(self.BANNED.search(text), (kind, self.BANNED.search(text)))

    def test_claude_identity_gets_the_sentence_only_in_a_town_run(self):
        from persona import places
        from tests.test_kasaba_prompt import DATA, baker
        self.addCleanup(places.set_active, None)
        places.set_active(None)
        with mock.patch.object(cs, "_get_recent_memories", return_value=""):
            self.assertNotIn("what you saw in town", cs.build_initial_prompt(baker()))
            places.set_active(places.Registry(DATA))
            self.assertEqual(cs.build_initial_prompt(baker()).count("what you saw in town"), 1)


if __name__ == "__main__":
    unittest.main()
