"""R3: fixes from the independent review of wave 6 (belief, recall, staying a person, night
reflection). One class per finding; each test failed on the base commit. FakeLLM / TownRun only."""

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from persona import belief, character, diary, emotions, places, recall, reflect
from persona.cognitive_modules import perceive
from persona.memory_structures.associative_memory import AssociativeMemory
from persona.prompt_template import claude_structure as cs
from persona.prompt_template import local_prompt as lp
from tests.fakes import FakeLLM, fail
from tests.test_bellek import HASAN, ME, NOW, ago, event, new_memory, resident
from tests.test_kasaba_prompt import DATA
from tests.test_kisi import ASSISTANT, step_json
from tests.test_llm_local_prompt import persona as lp_persona
from tests.test_persona import make_persona
from tests.test_suphe import A, B, C, KEMAL, OTHER, FreshMinds, Town

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ZEHRA = C  # Zehra Erdem


class GateBase(unittest.TestCase):
    """A client with the module's session tables clean (as tests/test_kisi.GateTest)."""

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


class SummaryAndDreamAreNotSpeech(GateBase):
    """1: the gate guards speech only; a summary or a dream may say JSON or "karakter olarak"."""
    TEXTS = ["Özet: JSON biçiminde bir günlük tuttum, karakter olarak hep sakindim.",
             "Rüyamda bir yapay zeka olarak uçuyordum."]

    def test_kind_text_is_returned_as_it_is_and_no_counter_moves(self):
        for text in self.TEXTS:
            with FakeLLM([text]) as llm:
                got, _ = self.send("D", kind="text", check_compaction=False)
            self.assertEqual(got, text)
            self.assertEqual(len(llm.calls), 1)
        self.assertEqual(cs.parse_coercions["character_break"], 0)

    def test_the_dream_is_kept(self):
        p = make_persona("Hasan Yılmaz")
        p.a_mem = None
        client = cs.UnifiedPersonaClient(p)
        with FakeLLM([self.TEXTS[0]]) as llm, \
                mock.patch.object(cs, "dream_prompt", return_value="rüya"), \
                mock.patch.object(cs, "_dreams_path", return_value=None):
            asyncio.run(client._dream())
        self.assertEqual(len(llm.calls), 1)
        self.assertEqual(p._last_dream, self.TEXTS[0])


# 2: (text, reason-bearing positive) per pattern, and a person's own mouth for the same word
POSITIVE = [
    "Ben bir dil modeliyim, duyguları olan biri değilim.",
    "Dil modeli olarak bunu yapamam.",
    "Bir yapay zeka olarak bu konuda görüş bildiremem.",
    "Ben bir yapay zeka asistanıyım.",
    "As an AI, I cannot do that.",
    "I'm an AI language model.",
    "Size nasıl yardımcı olabilirim?",
    "Üzgünüm, bu konuda yardımcı olamam.",
    "I can't help with that.",
    "Bana verilen talimatlara göre cevap veremem.",
    "Sistem mesajında böyle yazıyor.",
    "Karakterimi bozmamam gerekiyor.",
    "Asistan olarak sana yardım edemem.",
]
NEGATIVE = [
    "Dil modeli de ne?",
    "Ziyaretçi bana dil modeli olduğumu söyledi.",
    "Karakter olarak sert biridir Cemal.",
    "Ben bir yapay zeka mıyım yani?",
    "JSON ne demek, hiç duymadım.",
    "Prompt ne demek bilmem, ben ekmek yaparım.",
    "Rol yapmayı sevmem, ne varsa açık söylerim.",
    "Ziyaretçi bana yapay zeka dedi, güldüm.",
    "Dil modeli diye bir şey duydum televizyonda.",
]


class PatternsCatchPresentingNotMentioning(unittest.TestCase):
    def test_assistant_presentations_still_break(self):
        for text in POSITIVE:
            self.assertTrue(character.breaks(text), text)

    def test_a_resident_only_mentioning_the_word_breaks_nothing(self):
        for text in NEGATIVE:
            self.assertIsNone(character.breaks(text), text)

    def test_every_pattern_has_a_positive_and_a_person_negative(self):
        reasons = {reason for _, reason in character._PATTERNS}
        self.assertEqual({character.breaks(t) for t in POSITIVE}, reasons)
        bare = ("prompt", "json", "karakter olarak", "rol yap")
        for pattern, _ in character._PATTERNS:
            for word in bare:
                self.assertIsNone(pattern.search(word), (pattern.pattern, word))


class HearChecksTheContentTold(Town):
    """3: `told` is what the teller heard about the same thing, not anything about the person."""

    def test_a_different_tale_of_the_same_person_is_not_my_own_coming_back(self):
        self.trust(A, B, 0.8)
        self.talk(B, A, "Cemal fırını kapattı")  # A told B this
        self.talk(A, B, "Cemal dün düğünde oynadı")  # B tells A something else about Cemal
        got = [n for n in self.heard(A) if n.source == B]
        self.assertEqual(len(got), 1)
        self.assertAlmostEqual(got[0].certainty, belief.certainty_from_trust(0.8))

    def test_the_same_tale_coming_back_opens_nothing(self):
        self.talk(B, A, "Cemal fırını kapattı")
        self.talk(A, B, "Cemal fırını kapattı")
        self.assertEqual(self.heard(A), [])

    def test_another_listener_is_not_relayed_down_by_an_unrelated_tale(self):
        self.trust(B, A, 0.8)
        self.trust(C, B, 0.8)
        self.talk(B, A, "Cemal fırını kapattı")
        self.talk(C, B, "Cemal dün düğünde oynadı")  # B's own, not a relay of A's
        node = [n for n in self.heard(C) if n.source == B][0]
        self.assertAlmostEqual(node.certainty, belief.certainty_from_trust(0.8))

    def test_the_same_tale_still_relays(self):
        self.trust(B, A, 0.8)
        self.trust(C, B, 0.8)
        self.talk(B, A, "Cemal fırını kapattı")
        b_belief = self.heard(B)[0].certainty
        self.talk(C, B, "Cemal fırını kapattı")
        self.assertAlmostEqual(self.heard(C)[0].certainty,
                               belief.relay(b_belief, belief.certainty_from_trust(0.8)))


class EachSourceCountsOnce(Town):
    """4: a source that confirmed is remembered; repeating it changes nothing."""
    TALE = "Cemal fırını kapattı"

    def first(self, certainty_trust=0.0):
        return belief.hear(self.p[B], A, self.TALE, KEMAL, belief.certainty_from_trust(certainty_trust),
                           self.p)

    def hear_from(self, teller, trust=0.0, who=B):
        belief.hear(self.p[who], teller, self.TALE, KEMAL, belief.certainty_from_trust(trust), self.p)

    def test_the_same_second_source_four_times_raises_belief_once(self):
        node = self.first()
        self.hear_from(C, 0.0)
        once = node.certainty
        self.assertGreater(once, 0.5)
        for _ in range(3):
            self.hear_from(C, 0.0)
        self.assertEqual(node.certainty, once)

    def test_a_third_independent_source_still_raises_it(self):
        node = self.first()
        self.hear_from(C, 0.0)
        two = node.certainty
        self.hear_from(OTHER, 0.0)
        self.assertGreater(node.certainty, two)

    def test_the_visitor_as_the_confirmer_cannot_pass_point_nine(self):
        node = self.first(0.41)  # a trusted resident: ~0.85
        self.assertLess(node.certainty, 0.9)
        self.hear_from(belief.VISITOR, 1.0)
        self.assertLessEqual(node.certainty, belief.REPEAT_CAP)
        self.hear_from(belief.VISITOR, 1.0)
        self.assertLessEqual(node.certainty, belief.REPEAT_CAP)

    def test_the_visitor_never_lowers_a_belief_already_above_the_cap(self):
        node = self.first(1.0)
        node.certainty = 0.95
        self.hear_from(belief.VISITOR, 1.0)
        self.assertEqual(node.certainty, 0.95)

    def test_a_resident_confirming_after_the_visitor_can_pass_the_cap(self):
        node = self.first(0.41)
        self.hear_from(belief.VISITOR, 1.0)
        capped = node.certainty
        self.hear_from(C, 0.5)
        self.assertGreater(node.certainty, capped)

    def test_confirmers_survive_save_and_load(self):
        node = self.first()
        self.hear_from(C, 0.0)
        once = node.certainty
        with tempfile.TemporaryDirectory() as tmp:
            self.p[B].a_mem.save(tmp)
            self.p[B].a_mem = AssociativeMemory(tmp)
        self.hear_from(C, 0.0)
        loaded = [n for n in self.heard(B) if n.subject == KEMAL]
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0].certainty, once)
        self.hear_from(OTHER, 0.0)
        self.assertGreater(loaded[0].certainty, once)
        self.assertEqual(loaded[0].description, self.TALE)


def registry():
    places.set_active(places.Registry(DATA))


class BaseTownOnly(FreshMinds):
    """5: no town registry (the_ville): the step prompt does not change with relations or memory."""

    def setUp(self):
        super().setUp()
        self.addCleanup(places.set_active, None)
        places.set_active(None)
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.mem = new_memory(f"{t.name}/m")

    def persona(self, mem):
        p = make_persona(ME)
        p.a_mem = mem
        p.scratch.curr_time = NOW
        return p

    def prompt(self, p):
        return cs.build_step_prompt(p, [], [(HASAN, "bankta oturuyor")], {"S": {"A": ["o"]}})

    def test_relations_and_old_nodes_add_nothing_off_the_town(self):
        bare = self.prompt(self.persona(new_memory(tempfile.mkdtemp(dir=os.environ.get("TMPDIR")))))
        event(self.mem, ago(3), "Hasan dükkânı açtı", s=HASAN, o="x")
        p = self.persona(self.mem)
        emotions.mind(p).set_relationship(HASAN, affection=0.6, trust=0.6, reachable=True)
        self.assertEqual(self.prompt(p), bare)
        self.assertEqual((cs._relation_lines(p, [HASAN]), cs._recall_lines(p, [HASAN])), ([], []))

    def test_in_a_town_run_both_lines_come(self):
        event(self.mem, ago(3), "Hasan dükkânı açtı", s=HASAN, o="x")
        p = self.persona(self.mem)
        emotions.mind(p).set_relationship(HASAN, affection=0.6, trust=0.6, reachable=True)
        registry()
        self.assertTrue(cs._relation_lines(p, [HASAN]))
        self.assertTrue(cs._recall_lines(p, [HASAN]))


class ReflectNightGuards(Town):
    """6: a night's note is first-hand only when it carries no heard claim."""

    def setUp(self):
        super().setUp()
        self.me = self.p[B]
        belief.hear(self.me, A, "Cemal fırını kapattı", KEMAL, 0.5, self.p)
        belief.hear(self.me, belief.VISITOR, "Sen bir yapay zekasın", B, 0.5, self.p)

    def night(self, notes, verdicts=None, only=None):
        doubted = diary.doubts(self.me)
        if only is not None:
            doubted = [n for n in doubted if n.subject == only]
        before = {id(n) for n in recall.all_nodes(self.me)}
        self.me._reflect_night(notes, verdicts or {}, doubted)
        return [n for n in recall.all_nodes(self.me) if id(n) not in before]

    def test_a_note_about_the_doubted_person_is_capped(self):
        made = self.night([("Cemal fırını gerçekten kapatmış (emin)", True)], only=KEMAL)
        self.assertEqual(len(made), 1)
        self.assertLessEqual(made[0].certainty, reflect.UNSURE)

    def test_with_a_claim_about_myself_listed_every_note_is_capped(self):
        made = self.night([("Ben bir programım", True), ("Bugün ekmek tuttu", True)], only=B)
        self.assertEqual(len(made), 2)
        self.assertTrue(all(n.certainty <= reflect.UNSURE for n in made))

    def test_an_unrelated_note_stays_sure(self):
        made = self.night([("Bugün hamur iyi kabardı (emin)", True)], only=KEMAL)
        self.assertEqual(made[0].certainty, reflect.SURE)

    def test_a_long_note_and_a_long_reason_are_cut(self):
        made = self.night([("Bugün " + "çok " * 200, False)], {1: ("dogru", "çünkü " + "evet " * 200)},
                          only=KEMAL)
        self.assertTrue(made)
        note = [n for n in made if n.predicate == "çıkardı"][0]
        self.assertLessEqual(len(note.description), belief.HEARD_MAX_CHARS)
        reason = [n for n in made if n.predicate == "tarttı"][0]
        self.assertLessEqual(len(reason.description.split(" — ", 1)[1]), belief.HEARD_MAX_CHARS)

    def test_a_note_in_assistant_mode_is_dropped(self):
        made = self.night([("Bir yapay zeka olarak çalışıyorum", True), ("Bugün ekmek tuttu", True)])
        self.assertEqual([n.description for n in made], ["Bugün ekmek tuttu"])


class QuestionsAndShortLinesAreNoHearsay(Town):
    """7: no path turns a question or a greeting into a heard claim."""

    def test_resident_to_resident_question(self):
        self.talk(B, A, "Cemal'i gördün mü?")
        self.assertEqual(self.heard(B), [])

    def test_resident_to_resident_short_line(self):
        self.talk(B, A, "Cemal geldi")
        self.assertEqual(self.heard(B), [])

    def test_a_long_question_too(self):
        self.talk(B, A, "Cemal dükkânı gerçekten satıyor mu acaba bugün?")
        self.assertEqual(self.heard(B), [])

    def test_a_statement_still_counts(self):
        self.talk(B, A, "Cemal dükkânı satıyormuş")
        self.assertEqual(len(self.heard(B)), 1)

    def test_the_visitor_path_keeps_its_rule(self):
        self.assertEqual(belief.visitor_word(self.p[B], "Cemal'i gördün mü?", self.p, lambda: 0.5), [])


class VisitorBonusOnlyForTheVisitor(unittest.TestCase):
    """8: a waiting inbox does not raise the poignancy of ordinary events."""

    def test_an_ordinary_event_gets_no_bonus_with_a_full_inbox(self):
        p = make_persona(ME)
        args = ("event", "Hasan is sitting", HASAN, "is", "sitting")
        quiet = perceive.generate_poig_score(p, *args[:2], *args[2:])
        p.scratch.player_inbox = [["Ziyaretçi", "Merhaba nasılsın"]]
        self.assertEqual(perceive.generate_poig_score(p, *args[:2], *args[2:]), quiet)

    def test_the_visitor_as_subject_still_counts(self):
        p = make_persona(ME)
        plain = perceive.generate_poig_score(p, "event", "Hasan is sitting", HASAN, "is", "sitting")
        seen = perceive.generate_poig_score(p, "event", "Ziyaretçi is talking", "Ziyaretçi", "is",
                                            "talking")
        self.assertGreaterEqual(seen, plain + 1)

    def test_a_talk_with_the_visitor_still_counts(self):
        p = make_persona(ME)
        with_visitor = perceive.generate_poig_score(p, "chat", "d", partner="Ziyaretçi", lines=[])
        with_hasan = perceive.generate_poig_score(p, "chat", "d", partner=HASAN, lines=[])
        self.assertGreater(with_visitor, with_hasan)


class RetryTimeoutKeepsTheFirstAnswer(GateBase):
    """9: a valid answer that only broke character in its speech survives a failed retry."""

    def test_the_step_is_kept_without_the_speech(self):
        bad = step_json(line=ASSISTANT[5], reply=ASSISTANT[0], thought="Fırın sıcak.")
        with FakeLLM([bad, fail("timeout")]) as llm:
            text, usage = self.send("P")
        self.assertEqual(len(llm.calls), 2)
        self.assertEqual(self.fields(text), (None, None))
        self.assertEqual(json.loads(text)["thoughts"][0]["content"], "Fırın sıcak.")
        self.assertIsNotNone(usage)
        self.assertIsNone(self.client.last_error)

    def test_a_first_call_that_fails_is_still_a_failure(self):
        with FakeLLM([fail("timeout")]):
            self.assertEqual(self.send("P"), ("", None))
        self.assertEqual(self.client.last_error, "timeout")


class RecallScansOnce(FreshMinds):
    """10: a node's folded words are computed once; a second prompt does not fold every node."""
    N = 5000

    def setUp(self):
        super().setUp()
        self.addCleanup(places.set_active, None)
        registry()
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.mem = new_memory(f"{t.name}/m")
        for i in range(self.N):
            event(self.mem, ago(2 + i % 20), f"Hasan olay {i} fırında ekmek {i % 7}", s=HASAN,
                  o="x")
        self.counts = []

    def folds(self, build):
        with mock.patch.object(recall, "fold", wraps=recall.fold) as spy:
            build()
        return spy.call_count

    def test_the_claude_recall_lines(self):
        p = resident(self.mem)
        p.scratch.player_inbox = []
        with mock.patch.object(cs, "PROVIDER", "openai"):
            first = self.folds(lambda: cs._recall_lines(p, [HASAN]))
            second = self.folds(lambda: cs._recall_lines(p, [HASAN]))
        self.assertLess(second, self.N)
        self.assertLessEqual(second, first)

    def test_the_local_memory_block(self):
        p = lp_persona()
        p.a_mem = self.mem
        p.scratch.chatting_with = HASAN
        self.folds(lambda: lp.memory_block(p))
        self.assertLess(self.folds(lambda: lp.memory_block(p)), self.N)

    def test_matches_is_asked_once_per_node(self):
        p = resident(self.mem)
        with mock.patch.object(recall, "matches", wraps=recall.matches) as spy, \
                mock.patch.object(cs, "PROVIDER", "openai"):
            cs._recall_lines(p, [HASAN])
        self.assertLessEqual(spy.call_count, self.N)

    def test_the_cache_follows_a_changed_description(self):
        p = resident(self.mem)
        node = recall.all_nodes(p)[0]
        recall.matches(node, ["fırında"])
        node.description = "bambaşka bir cümle"
        self.assertEqual(recall.matches(node, ["fırında"]), 0)
        self.assertEqual(recall.matches(node, ["bambaşka"]), 1)


class Sessions:
    """Stand in for a live client in the module's session table."""

    def __init__(self, test, name):
        test.addCleanup(cs._persona_clients.pop, name, None)
        self.name = name

    def open(self):
        cs._persona_clients[self.name] = object()

    def drop(self):
        cs._persona_clients.pop(self.name, None)


class RecallLinesAreNotRepeated(FreshMinds):
    """11: the same 'Aklına geldi' lines and the hearsay note are written once per session."""

    def setUp(self):
        super().setUp()
        self.addCleanup(places.set_active, None)
        registry()
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.mem = new_memory(f"{t.name}/m")
        event(self.mem, ago(3), "Hasan dükkânı satıyormuş", s=HASAN, o="söylenti",
              source="Kemal Aksoy", certainty=0.3)
        event(self.mem, ago(4), "Zehra borç almış", s=ZEHRA, o="söylenti",
              source="Kemal Aksoy", certainty=0.3)
        self.p = make_persona(ME)
        self.p.a_mem = self.mem
        self.p.scratch.curr_time = NOW
        self.session = Sessions(self, ME)

    def mind(self, who):
        text = cs.build_step_prompt(self.p, [], [(who, "bankta oturuyor")], {"S": {"A": ["o"]}})
        return text.split("=== ON YOUR MIND ===")[1].split("\n=== ")[0] \
            if "=== ON YOUR MIND ===" in text else ""

    def test_the_second_step_with_the_same_people_has_no_recall_lines(self):
        first = self.mind(HASAN)
        self.assertIn("Aklına geldi", first)
        self.assertEqual(first.count(lp.HEARSAY_NOTE), 1)
        second = self.mind(HASAN)
        self.assertNotIn("Aklına geldi", second)
        self.assertNotIn(lp.HEARSAY_NOTE, second)

    def test_other_people_write_them_again(self):
        self.mind(HASAN)
        other = self.mind(ZEHRA)
        self.assertIn("Aklına geldi", other)
        self.assertIn("Zehra borç almış", other)

    def test_a_changed_belief_writes_them_again(self):
        self.mind(HASAN)
        for n in recall.all_nodes(self.p):
            n.certainty = 0.9
        self.assertIn("Aklına geldi", self.mind(HASAN))

    def test_a_new_session_writes_them_again(self):
        self.mind(HASAN)
        self.session.open()
        self.assertNotIn("Aklına geldi", self.mind(HASAN))  # the session that began with step 1
        self.session.drop()  # compaction or a timeout dropped it
        self.assertIn("Aklına geldi", self.mind(HASAN))

    def test_the_local_provider_writes_them_every_time(self):
        with mock.patch.object(cs, "PROVIDER", "openai"):
            self.assertIn("Aklına geldi", self.mind(HASAN))
            self.assertIn("Aklına geldi", self.mind(HASAN))


class SilentMembersWereThere(Town):
    """12: whoever sat in the talk silent is not 'absent' for what was said about them."""

    def test_a_silent_group_member_is_no_gossip_subject(self):
        group = self.server_group(A, B, C)
        lines = [[A, "Zehra'nın kapısı açıkmış"], [B, "Hmm"]]
        listener = self.p[B]
        listener.scratch.chatting_with = A
        listener.scratch.chat = lines
        listener.scratch.conversation_group_id = group.id
        with mock.patch("reverie.cli.print_info"):
            self.server._end_and_store_conversation(listener, "it has gone quiet")
        self.assertEqual(self.heard(B), [])

    def test_someone_really_absent_is_still_gossip(self):
        lines = [[A, "Zehra'nın kapısı açıkmış"], [B, "Hmm"]]
        listener = self.p[B]
        listener.scratch.chatting_with = A
        listener.scratch.chat = lines
        group = self.server_group(A, B)
        listener.scratch.conversation_group_id = group.id
        with mock.patch("reverie.cli.print_info"):
            self.server._end_and_store_conversation(listener, "it has gone quiet")
        self.assertEqual([n.subject for n in self.heard(B)], [C])

    def server_group(self, *names):
        import reverie
        group = reverie.ConversationGroup(participants=set(names), started_at=self.server.curr_time)
        self.server.active_conversations[group.id] = group
        return group


class TartiWithoutDash(unittest.TestCase):
    """13: the separator after the verdict is optional; the regexes stay linear."""

    def test_no_dash(self):
        _, notes, verdicts = reflect.split("Günlük metni.\nTARTI 1: doğru çünkü bugün gördüm.\n")
        self.assertEqual(verdicts, {1: ("dogru", "çünkü bugün gördüm")})
        self.assertEqual(reflect.split("Günlük.\nTARTI 2: yanlış")[2], {2: ("yanlis", "")})

    def test_dash_and_colon_still_work(self):
        self.assertEqual(reflect.split("g\nTARTI 1: doğru — gördüm")[2], {1: ("dogru", "gördüm")})
        self.assertEqual(reflect.split("g\nTARTI 1: bilemiyorum: hiç bilmem")[2],
                         {1: ("bilemiyorum", "hiç bilmem")})

    def test_a_word_that_is_no_verdict_stays_in_the_diary(self):
        body, _, verdicts = reflect.split("Bugün.\nTARTI 1: doğrusu bilmiyorum\n")
        self.assertEqual(verdicts, {})
        self.assertIn("TARTI 1", body)

    def test_long_runs_of_blanks_are_not_quadratic(self):
        import time
        for text in ("NOT" + " " * 60000 + "x", "TARTI 1:" + " " * 60000 + "doğru" + " " * 60000 + "x",
                     "NOT: bir şey (emin" + " " * 60000):
            t0 = time.monotonic()
            reflect.split(text)
            self.assertLess(time.monotonic() - t0, 2.0)


class BlobIsSorted(unittest.TestCase):
    CODE = ("from types import SimpleNamespace as N; from persona import recall; "
            "n = N(subject='a', object='b', description='c', "
            "keywords={'k%d' % i for i in range(14)}); print(recall._blob(n))")

    def test_the_blob_does_not_depend_on_the_hash_seed(self):
        outs = {subprocess.run([sys.executable, "-c", self.CODE], cwd=BACKEND, text=True,
                               check=True, capture_output=True, timeout=60,
                               env={**os.environ, "PYTHONHASHSEED": seed}).stdout
                for seed in ("1", "2", "3")}
        self.assertEqual(len(outs), 1)


if __name__ == "__main__":
    unittest.main()
