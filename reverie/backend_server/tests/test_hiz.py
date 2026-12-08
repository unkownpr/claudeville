"""Fluency on the local model (hiz): shorter step answers, no retry for a long line, a stable
and smaller local prompt, and a talk loop that ends. FakeLLM / faked HTTP only: no real call."""

import asyncio
import datetime
import json
import os
import tempfile
import unittest
from types import SimpleNamespace as N
from unittest import mock

import reverie
from persona import character, emotions, visitor
from persona.persona import Persona
from persona.prompt_template import claude_structure as cs
from persona.prompt_template import local_prompt as lp
from persona.prompt_template.claude_structure import SocialDecision
from tests.fakes import FakeLLM, TownRun
from tests.test_llm_local_prompt import persona as make_persona

NOW = datetime.datetime(2026, 12, 8, 10, 0)
LONG = ("Elbette, memnuniyetle size yardımcı olurum ama önce fırının işlerini bitirmem gerekiyor. "
        "Sonra bir çay içeriz, belki biraz da sohbet ederiz.")
VOICE = ["Olur.", "Gel, bak.", "Sıcak, al.", "Yarın erken gel."]


def worst_case(schema) -> int:
    """Most characters of free text a schema lets the model write (strings by maxLength, arrays by
    maxItems); a string with no maxLength counts as 10**6 (unbounded)."""
    kind = schema.get("type")
    kinds = kind if isinstance(kind, list) else [kind]
    if "enum" in schema:
        return max(len(str(v)) for v in schema["enum"])
    if "object" in kinds:
        return sum(worst_case(v) for v in schema.get("properties", {}).values())
    if "array" in kinds:
        return schema.get("maxItems", 10**6) * worst_case(schema["items"])
    if "string" in kinds:
        return schema.get("maxLength", 10**6)
    return 0


def step_social(line, wants=True, target="Halime Korkmaz"):
    return SocialDecision(wants_to_talk=wants, target=target, conversation_line=line)


def fake_resident(chat=(), chats=(), chatting_with=None, name="Hasan Yılmaz"):
    p = Persona.__new__(Persona)
    p.name = name
    p.scratch = N(name=name, curr_time=NOW, chat=[list(e) for e in chat] or None,
                  chatting_with=chatting_with, chatting_end_time=None)
    p.a_mem = N(seq_chat=[N(created=t, object=who) for t, who in chats])
    return p


class StepSchemaTest(unittest.TestCase):
    """Madde 1 and 5."""

    def test_free_text_is_bounded(self):
        schema = lp.step_schema(["Çınar Fırın"], ["Ali Usta"])
        self.assertLessEqual(worst_case(schema), 1100, "unbounded or long fields are back")

    def test_each_text_field_has_a_limit(self):
        props = lp.step_schema(["Çınar Fırın"], ["Ali Usta"])["properties"]
        action = props["action"]["properties"]
        for field in (action["description"], action["emoji"],
                      action["location"]["properties"]["arena"],
                      action["location"]["properties"]["object"],
                      props["social"]["properties"]["conversation_line"],
                      props["thoughts"]["items"]["properties"]["content"],
                      props["feelings"]["items"]["properties"]["summary"]):
            self.assertIn("maxLength", field)
        self.assertIn("maxItems", props["thoughts"])
        self.assertEqual(props["feelings"]["maxItems"], 1)

    def test_feeling_label_is_one_of_limbics_words(self):
        event = lp.step_schema([], [])["properties"]["feelings"]["items"]["properties"]["event"]
        self.assertEqual(set(event["enum"]), emotions.KNOWN_EVENTS)
        with mock.patch.object(emotions.cli, "print_warning") as warn, \
                mock.patch.object(emotions, "_warned_events", set()):
            for label in event["enum"]:
                emotions._english_event({"event": label})
        warn.assert_not_called()

    def test_numbers_are_bounded(self):
        item = lp.step_schema([], [])["properties"]["feelings"]["items"]["properties"]
        self.assertEqual((item["valence"]["minimum"], item["valence"]["maximum"]), (-1, 1))
        self.assertEqual((item["intensity"]["minimum"], item["intensity"]["maximum"]), (0, 1))

    def test_what_the_parser_reads_is_still_there(self):
        schema = lp.step_schema(["Çınar Fırın"], ["Ali Usta"])
        social = schema["properties"]["social"]["properties"]
        self.assertEqual(set(social), {"wants_to_talk", "target", "conversation_line", "stance"})
        self.assertIn("visitor_reply", schema["properties"])


class CompactAnswerTest(unittest.TestCase):
    """hiz 2: a step answer is one line with only the fields it fills (a measured answer was ~300
    tokens: pretty-printed, two thoughts, empty feelings/visitor_reply, seven feeling fields)."""

    def test_only_continuing_is_required(self):
        schema = lp.step_schema(["Çınar Fırın"], ["Ali Usta"])
        self.assertEqual(schema["required"], ["continuing"])

    def test_one_thought_and_a_short_feeling(self):
        props = lp.step_schema([], [])["properties"]
        self.assertEqual(props["thoughts"]["maxItems"], 1)
        self.assertEqual(set(props["feelings"]["items"]["properties"]),
                         {"event", "summary", "valence", "intensity", "target"})

    def test_rules_ask_for_one_line_without_empty_fields(self):
        rules = lp.system_message("step")
        self.assertIn("one-line", rules)
        self.assertIn('{"continuing":true}', rules)
        self.assertLessEqual(len(rules), lp.RULES_MAX_CHARS)

    def test_the_rules_example_is_one_line_json_of_schema_fields(self):
        rules = lp.system_message("step")
        line = next(x for x in rules.splitlines() if "- Example: " in x)
        example = json.loads(line.split(": ", 1)[1])
        self.assertLessEqual(set(example), set(lp.step_schema([], [])["properties"]))
        self.assertLessEqual(len(line.split(": ", 1)[1]), 220)

    def test_no_visitor_no_visitor_reply_field(self):
        """A measured answer put a line to Recep into visitor_reply with no visitor around."""
        self.assertNotIn("visitor_reply", lp.step_schema([], [], visitor=False)["properties"])
        self.assertIn("visitor_reply", lp.step_schema([], [], visitor=True)["properties"])
        with TownRun(http=True, start="December 8, 2026, 08:00:00") as town:
            town.step(40)
            schemas = [b["response_format"]["json_schema"]["schema"] for b in town.requests
                       if "continuing" in (((b.get("response_format") or {}).get("json_schema")
                                            or {}).get("schema") or {}).get("properties", {})
                       and visitor.MARK not in b["messages"][-1]["content"]]
        self.assertTrue(schemas)
        for schema in schemas:
            self.assertNotIn("visitor_reply", schema["properties"])

    def test_bare_answers_parse_without_repairs(self):
        for text in ('{"continuing":true}',
                     '{"continuing":false,"action":{"description":"tezgâhı siliyor",'
                     '"duration_minutes":10,"location":{"sector":"Çınar Fırın","arena":"salon",'
                     '"object":"tezgâh"},"emoji":"🧽"}}'):
            got = cs.parse_step_response(text, "Hasan Yılmaz", ["Çınar Fırın"],
                                         {"Çınar Fırın": ["salon"]}, {})
            self.assertEqual((got.parse_errors, got.coercions), ([], []), text)
            self.assertFalse(got.social.wants_to_talk)
            self.assertEqual((got.thoughts, got.feelings), ([], []))
        self.assertTrue(cs._answer_usable("step", '{"continuing":true}'))


class ShortenTest(unittest.TestCase):
    """Madde 2: a long line is cut in code, not asked for again."""

    def test_cut_at_a_sentence(self):
        text = "Olur, gel. Bakarım ona. Önce fırının işlerini bitirmem gerekiyor ama sonra çay içeriz."
        out = character.shorten(text, VOICE)
        self.assertEqual(out, "Olur, gel. Bakarım ona.")
        self.assertFalse(character.too_long(out, VOICE))

    def test_one_long_sentence_without_a_clause_stays_whole(self):
        text = "Elbette memnuniyetle size yardımcı olurum ama önce fırının işlerini bitirmem gerekiyor."
        self.assertEqual(character.shorten(text, VOICE), text)

    def test_one_long_sentence_is_cut_at_the_last_clause_that_fits(self):
        text = ("Aşk olsun Deniz, ben senin her sabah yediğin bu ekmeğin ustasıyım, "
                "nasıl gerçek olmam.")
        out = character.shorten(text, ["Gel.", "Olur.", "Tamam abi."])
        self.assertEqual(out, "Aşk olsun Deniz.")
        self.assertFalse(character.too_long(out, VOICE))

    def test_long_clause_sentence_gets_shorter_and_ends_with_a_period(self):
        text = "Önce fırının işlerini bitirmem gerekiyor, sonra çay içeriz ve biraz sohbet ederiz bugün."
        self.assertTrue(character.too_long(text, VOICE))
        out = character.shorten(text, VOICE)
        self.assertEqual(out, "Önce fırının işlerini bitirmem gerekiyor.")
        self.assertFalse(character.too_long(out, VOICE))
        self.assertTrue(out.endswith("."))
        self.assertGreaterEqual(len(out.split()), 3)
        self.assertTrue(text.startswith(out[:-1]))

    def test_unpunctuated_sentence_without_a_clause_gets_a_period(self):
        text = "Elbette memnuniyetle size yardımcı olurum ama önce fırının işlerini bitirmem gerekiyor"
        self.assertEqual(character.shorten(text, VOICE), text + ".")

    def test_short_text_and_no_card_are_untouched(self):
        self.assertEqual(character.shorten("Olur, gel.", VOICE), "Olur, gel.")
        self.assertEqual(character.shorten(LONG, None), LONG)


class OneCallTest(unittest.TestCase):
    def setUp(self):
        for d in (cs._persona_clients, cs._persona_locks, cs._persona_usage,
                  cs._persona_initialized, cs._session_cost_seen):
            d.clear()
        cs.parse_coercions.clear()
        for p in (mock.patch.object(cs, "_spent_usd", 0.0),
                  mock.patch.object(cs, "BUDGET_USD", 1000.0),
                  mock.patch.object(cs, "DEBUG_VERBOSITY", 0),
                  mock.patch.object(cs, "_run_dir", None),
                  mock.patch.object(cs.emotions, "DB_PATH", ":memory:")):
            p.start()
            self.addCleanup(p.stop)
        self.persona = N(name="Hasan Yılmaz", scratch=N(voice=VOICE))
        self.client = cs.UnifiedPersonaClient(self.persona)

    @staticmethod
    def answer(line=None, reply=None):
        data = {"continuing": True, "social": {"wants_to_talk": bool(line), "target": "Ayşe",
                                               "conversation_line": line}}
        if reply:
            data["visitor_reply"] = reply
        return json.dumps(data, ensure_ascii=False)

    def send(self):
        return asyncio.run(self.client._send_prompt("P"))

    def test_long_line_costs_one_call_and_is_shortened(self):
        with FakeLLM([self.answer(LONG)]) as llm:
            text, _ = self.send()
        self.assertEqual(len(llm.calls), 1)
        line = json.loads(text)["social"]["conversation_line"]
        self.assertEqual(line, LONG.split(". ")[0] + ".")  # whole first sentence, no word cut
        self.assertEqual(cs.parse_coercions["voice_long"], 1)

    def test_long_visitor_reply_is_shortened_too(self):
        with FakeLLM([self.answer(reply=LONG)]) as llm:
            text, _ = self.send()
        self.assertEqual(len(llm.calls), 1)
        self.assertEqual(json.loads(text)["visitor_reply"], LONG.split(". ")[0] + ".")

    def test_assistant_mode_still_gets_its_one_retry(self):
        from tests.test_kisi import ASSISTANT
        bad = self.answer(ASSISTANT[5])
        with FakeLLM([bad, self.answer("Olur.")]) as llm:
            text, _ = self.send()
        self.assertEqual(len(llm.calls), 2)
        self.assertEqual(json.loads(text)["social"]["conversation_line"], "Olur.")


class LocalPromptTest(unittest.TestCase):
    """Madde 3: static rules first, the volatile part after; no duplicate of the user prompt."""

    def test_step_rules_carry_the_static_reality_block(self):
        rules = lp.system_message("step")
        for word in ("REALITY CONSTRAINTS", "one action = one location", "sleep 360-480"):
            self.assertIn(word.lower(), rules.lower())
        self.assertLessEqual(len(rules), lp.RULES_MAX_CHARS)
        self.assertNotIn("REALITY CONSTRAINTS", lp.system_message("plan"))

    def test_step_memory_has_no_now_section(self):
        """TIME / LOCATION / ACTIVITY / BODY / MONEY are in the step prompt itself."""
        p = make_persona()
        self.assertIn("ŞU AN", lp.memory_block(p))
        self.assertNotIn("ŞU AN", lp.memory_block(p, now_section=False))
        messages = lp.build_messages(p, "step", "U", 16384, 320)
        self.assertNotIn("ŞU AN\n", messages[0]["content"].split("WHO YOU ARE", 1)[1])
        plan = lp.build_messages(p, "plan", "U", 16384, 1600)
        self.assertIn("ŞU AN\n", plan[0]["content"])

    def test_prefix_is_the_same_whatever_the_moment(self):
        p, q = make_persona(), make_persona()
        q.scratch.curr_time = q.scratch.curr_time + datetime.timedelta(minutes=10)
        q.scratch.money = 99.0
        a = lp.build_messages(p, "step", "U1", 16384, 320)[0]["content"]
        b = lp.build_messages(q, "step", "U2", 16384, 320)[0]["content"]
        fixed = lp.system_message("step") + "\n\n" + lp.identity_block(p)
        self.assertTrue(a.startswith(fixed) and b.startswith(fixed))

    def test_town_step_request_has_no_reality_block_in_the_user_message(self):
        with TownRun(http=True, start="December 8, 2026, 08:00:00") as town:
            town.step(40)
            steps = [b for b in town.requests
                     if "continuing" in (((b.get("response_format") or {}).get("json_schema")
                                          or {}).get("schema") or {}).get("properties", {})]
        self.assertTrue(steps)
        for body in steps:
            system, user = body["messages"][0]["content"], body["messages"][1]["content"]
            self.assertNotIn("=== REALITY CONSTRAINTS ===", user)
            self.assertIn("REALITY CONSTRAINTS", system)
            self.assertTrue(user.rstrip().endswith("Respond with JSON only."))


class TalkGateTest(unittest.TestCase):
    """Madde 4 a-c."""

    def gate(self, p, social):
        return Persona._speech_gate(p, social)

    def test_same_pair_does_not_greet_again_within_the_gap(self):
        p = fake_resident(chats=[(NOW - datetime.timedelta(minutes=5), "Halime Korkmaz")])
        social = step_social("Merhaba Halime!")
        self.assertIsNone(self.gate(p, social))
        self.assertIsNone(social.conversation_line)
        self.assertFalse(social.wants_to_talk)

    def test_after_the_gap_or_with_another_person_the_talk_may_start(self):
        old = fake_resident(chats=[(NOW - datetime.timedelta(minutes=30), "Halime Korkmaz")])
        social = step_social("Merhaba Halime!")
        self.gate(old, social)
        self.assertEqual(social.conversation_line, "Merhaba Halime!")
        other = fake_resident(chats=[(NOW - datetime.timedelta(minutes=5), "Cemal Aydın")])
        social = step_social("Merhaba Halime!")
        self.gate(other, social)
        self.assertEqual(social.conversation_line, "Merhaba Halime!")

    def test_a_resident_without_memory_attributes_is_not_gated(self):
        p = fake_resident()
        del p.a_mem
        social = step_social("Merhaba Halime!")
        self.assertIsNone(self.gate(p, social))
        self.assertEqual(social.conversation_line, "Merhaba Halime!")

    def test_a_talk_under_way_is_not_a_new_greeting(self):
        p = fake_resident(chat=[("Halime Korkmaz", "Selam")], chatting_with="Halime Korkmaz",
                          chats=[(NOW - datetime.timedelta(minutes=5), "Halime Korkmaz")])
        social = step_social("Buyur, ne lazım?")
        self.gate(p, social)
        self.assertEqual(social.conversation_line, "Buyur, ne lazım?")

    def test_near_copy_of_own_last_lines_ends_the_talk(self):
        chat = [("Hasan Yılmaz", "İçine girelim, sonra öteyine geçelim"),
                ("Halime Korkmaz", "Olur"),
                ("Hasan Yılmaz", "Sıcak ekmek hazır")]
        p = fake_resident(chat=chat, chatting_with="Halime Korkmaz")
        social = step_social("İçine girelim, sonra öteyine geçelim!")
        self.assertEqual(self.gate(p, social), "end")
        self.assertIsNone(social.conversation_line)

    def test_a_new_thing_is_said(self):
        chat = [("Hasan Yılmaz", "İçine girelim"), ("Halime Korkmaz", "Olur")]
        p = fake_resident(chat=chat, chatting_with="Halime Korkmaz")
        social = step_social("Çayı ben koyayım, sen otur.")
        self.assertIsNone(self.gate(p, social))
        self.assertEqual(social.conversation_line, "Çayı ben koyayım, sen otur.")

    def test_no_second_line_in_a_row(self):
        chat = [("Halime Korkmaz", "Selam"), ("Hasan Yılmaz", "Buyur")]
        p = fake_resident(chat=chat, chatting_with="Halime Korkmaz")
        social = step_social("Bir şey mi lazım acaba?")
        self.assertIsNone(self.gate(p, social))
        self.assertIsNone(social.conversation_line)

    def test_a_goodbye_is_always_let_through(self):
        chat = [("Halime Korkmaz", "Selam"), ("Hasan Yılmaz", "Buyur")]
        p = fake_resident(chat=chat, chatting_with="Halime Korkmaz")
        social = step_social("Hadi görüşürüz, iyi günler.")
        self.gate(p, social)
        self.assertEqual(social.conversation_line, "Hadi görüşürüz, iyi günler.")


class ResumeTest(unittest.TestCase):
    """Madde 4 d: a talk saved mid-way continues under its own id; its lines are not rewritten."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="hiz-")
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        os.makedirs(os.path.join(self.tmp, "run"))
        p = mock.patch.object(reverie, "fs_storage_runs", self.tmp)
        p.start()
        self.addCleanup(p.stop)
        rec = {"id": "201d143c", "participants": ["Halime Korkmaz", "Hasan Yılmaz"],
               "started": "2026-12-07 07:25:50", "ended": None,
               "lines": [{"t": "2026-12-07 07:25:50", "speaker": "Halime Korkmaz", "to": None, "text": "a"},
                         {"t": "2026-12-07 07:26:20", "speaker": "Hasan Yılmaz", "to": None, "text": "b"}]}
        with open(os.path.join(self.tmp, "run", "conversations.jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n" + json.dumps({**rec, "lines": rec["lines"][:1]}) + "\n")
        self.server = N(sim_code="run", active_conversations={},
                        curr_time=datetime.datetime(2026, 12, 7, 7, 30),
                        personas_tile={"Hasan Yılmaz": (1, 1)},
                        personas={"Hasan Yılmaz": N(scratch=N(conversation_group_id="201d143c"))})
        self.server._stored_talks = lambda: reverie.ReverieServer._stored_talks(self.server)

    def test_stored_lines_are_counted_per_id(self):
        self.assertEqual(reverie.ReverieServer._stored_talks(self.server)["201d143c"][0], 3)

    def test_group_resumes_under_the_saved_id_with_its_lines_written(self):
        group = reverie.ReverieServer._open_group(self.server, "Hasan Yılmaz")
        self.assertEqual(group.id, "201d143c")
        self.assertEqual(group.stored, 3)
        self.assertEqual(str(group.started_at), "2026-12-07 07:25:50")

    def test_resumed_group_writes_nothing_until_a_new_line(self):
        path = os.path.join(self.tmp, "run", "conversations.jsonl")
        group = reverie.ReverieServer._open_group(self.server, "Hasan Yılmaz")
        group.merge_lines([["Halime Korkmaz", "a"], ["Hasan Yılmaz", "b"], ["Halime Korkmaz", "c"]],
                          self.server.curr_time)
        size = os.path.getsize(path)
        reverie.ReverieServer._store_group(self.server, group)
        self.assertEqual(os.path.getsize(path), size, "the restored lines were written again")
        group.merge_lines([["Hasan Yılmaz", "d"]], self.server.curr_time)
        reverie.ReverieServer._store_group(self.server, group)
        with open(path, encoding="utf-8") as f:
            last = json.loads(f.read().splitlines()[-1])
        self.assertEqual((last["id"], [ln["text"] for ln in last["lines"]]), ("201d143c", ["d"]))

    def test_an_unknown_or_missing_id_opens_a_new_group(self):
        self.server.personas["Hasan Yılmaz"].scratch.conversation_group_id = "zzzz"
        self.assertNotEqual(reverie.ReverieServer._open_group(self.server, "Hasan Yılmaz").id, "zzzz")
        self.server.personas["Hasan Yılmaz"].scratch.conversation_group_id = None
        self.assertEqual(reverie.ReverieServer._open_group(self.server, "Hasan Yılmaz").stored, 0)

    def test_an_id_already_active_is_not_taken_twice(self):
        self.server.active_conversations["201d143c"] = object()
        self.assertNotEqual(reverie.ReverieServer._open_group(self.server, "Hasan Yılmaz").id, "201d143c")


if __name__ == "__main__":
    unittest.main()


class ArrivalLoopTest(unittest.TestCase):
    """hiz 2 madde 4: asked on arrival, the model wrote the same walk again with a new start; the
    next step asked again (run n6 09:22, Hasan 177-179 and 91-93: three calls a step apart)."""

    def walker(self, start):
        from tests.test_persona import make_persona as mp
        from tests.test_yasam_tur3 import MARIA
        p = mp(MARIA, (7, 1))
        s = p.scratch
        s.act_description, s.act_start_time = "kafeye yürüyor", start
        s.act_address, s.planned_path = "w:cafe:kitchen:coffee machine", []
        s.curr_time = start
        return p

    def test_same_walk_answered_on_arrival_is_not_asked_again(self):
        from tests.test_persona import T0, Grid
        maze = Grid({(7, 1), (8, 1)})
        p = self.walker(T0)
        self.assertTrue(p._walk_is_over(maze))
        p.scratch.act_start_time = p.scratch.curr_time = T0 + datetime.timedelta(seconds=10)
        self.assertFalse(p._walk_is_over(maze))

    def test_another_walk_or_a_later_one_is_asked(self):
        from tests.test_persona import T0, Grid
        maze = Grid({(7, 1), (8, 1)})
        p = self.walker(T0)
        self.assertTrue(p._walk_is_over(maze))
        p.scratch.act_start_time = p.scratch.curr_time = T0 + datetime.timedelta(hours=3)
        self.assertTrue(p._walk_is_over(maze))  # the same walk hours later is a new walk
        p.scratch.act_description = "eve yürüyor"
        p.scratch.act_start_time = p.scratch.curr_time = T0 + datetime.timedelta(hours=3, seconds=10)
        self.assertTrue(p._walk_is_over(maze))
