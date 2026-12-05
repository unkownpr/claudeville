"""WP24 night reflection: the one diary call may end with NOT / TARTI lines. They never reach
the diary, a note becomes a poignant thought node, a verdict moves the certainty of the heard
thing it names. FakeLLM only: no real model call."""

import asyncio
import datetime
import unittest

from persona import diary, recall, reflect
from persona.memory_structures.associative_memory import AssociativeMemory
from tests.fakes import FakeLLM, fail
from tests.test_bellek import new_memory
from tests.test_gunluk import ENTRY, DiaryTestCase, kinds, sleeper
from tests.test_yasam_tur20b import ISA, KLAUS
from tests.test_yasam_tur9b import at


def heard(mem, desc, source=KLAUS, certainty=0.4, about=ISA, when=None, poignancy=4):
    return mem.add_thought(
        when or at(15, 0), None, about, "hakkında duyuldu", "söylenti", desc,
        {about.lower()}, poignancy, desc, [], source=source, certainty=certainty)


def night(p, answer, mem=None):
    """Maria's bedtime entry, the model answering `answer`; returns the FakeLLM."""
    with FakeLLM([answer]) as llm:
        asyncio.run(p._write_diary())
    return llm


class Resident(DiaryTestCase):
    def setUp(self):
        super().setUp()
        self.p = sleeper()
        self.mem = self.p.a_mem = new_memory(f"{self.tmp}/m")

    def thoughts(self):
        return [n for n in self.mem.seq_thought if n.source is None]


class SplitTest(unittest.TestCase):
    FULL = (ENTRY + "\nNOT: Klaus akşamları kütüphanede oluyor. (emin)\n"
            "NOT: Isabella bugün keyifsizdi. (emin değil)\n"
            "TARTI 1: yanlış — Isabella'yı kafede gördüm, açıktı.\nTARTI 2: doğru — kendim gördüm.")

    def test_full_format(self):
        text, notes, verdicts = reflect.split(self.FULL)
        self.assertEqual(text, ENTRY)
        self.assertEqual(notes, [("Klaus akşamları kütüphanede oluyor", True),
                                 ("Isabella bugün keyifsizdi", False)])
        self.assertEqual(verdicts, {1: ("yanlis", "Isabella'yı kafede gördüm, açıktı"),
                                    2: ("dogru", "kendim gördüm")})

    def test_sloppy_formats(self):
        raw = (ENTRY + "\nnot 1: Hava soğudu (EMİN).\nNot - Klaus yorgundu (emin değil)\n"
               "NOT: üçüncü not (emin)\nTARTI 2 : dogru – gördüm.\nTartı 1: BİLEMİYORUM - bilmiyorum\n"
               "TARTI 3: Yanlış.\n")
        text, notes, verdicts = reflect.split(raw)
        self.assertEqual(text, ENTRY)
        self.assertEqual(notes, [("Hava soğudu", True), ("Klaus yorgundu", False)])  # at most 2
        self.assertEqual(verdicts, {2: ("dogru", "gördüm"), 1: ("bilemiyorum", "bilmiyorum"),
                                    3: ("yanlis", "")})

    def test_unrecognised_lines_stay_in_the_text(self):
        raw = "Not defterime baktım.\nBugün güzeldi.\nTARTI: doğru\nNOT: bir şey (emin)"
        text, notes, verdicts = reflect.split(raw)
        self.assertEqual(text, "Not defterime baktım.\nBugün güzeldi.")
        self.assertEqual((notes, verdicts), ([("bir şey", True)], {}))  # no number: ignored

    def test_unmarked_answer_comes_back_as_it_is(self):
        self.assertEqual(reflect.split(ENTRY), (ENTRY, [], {}))
        self.assertEqual(reflect.split("TARTI 1: belki — olabilir"), ("TARTI 1: belki — olabilir", [], {}))

    def test_reweigh(self):
        self.assertAlmostEqual(reflect.reweigh(0.4, "yanlis"), 0.2)
        self.assertGreater(reflect.reweigh(0.4, "dogru"), 0.4)
        self.assertLessEqual(reflect.reweigh(0.99, "dogru"), 1.0)
        self.assertEqual(reflect.reweigh(0.4, "bilemiyorum"), 0.4)


class DiaryTextTest(Resident):
    def test_marked_lines_never_reach_the_diary(self):
        heard(self.mem, "Isabella kafeyi satıyormuş")
        night(self.p, ENTRY + "\nNOT: Klaus çalışkan (emin)\nTARTI 1: yanlış — kafe açık.")
        self.assertEqual(self.p.diary_entries[0]["text"], ENTRY)

    def test_text_rules_apply_to_the_clean_text(self):
        long = "Bugün bir gün geçirdim ve yarın da bir gün olacak. " * 60
        night(self.p, long + "\nNOT: kısa (emin)")
        self.assertLessEqual(len(self.p.diary_entries[0]["text"]), diary.MAX_CHARS)
        self.assertNotIn("NOT", self.p.diary_entries[0]["text"])

    def test_only_marked_lines_is_not_a_usable_entry(self):
        night(self.p, "NOT: Klaus çalışkan (emin)")
        self.assertEqual(self.p.diary_entries, [])
        self.assertEqual(self.thoughts(), [])


class NoteTest(Resident):
    def test_note_is_a_poignant_thought_with_certainty_by_mark(self):
        night(self.p, ENTRY + "\nNOT: Klaus akşamları kütüphanede (emin)\n"
                              "NOT: Isabella bugün keyifsizdi (emin değil)")
        mine = {n.description: n for n in self.thoughts()}
        a, b = mine["Klaus akşamları kütüphanede"], mine["Isabella bugün keyifsizdi"]
        self.assertEqual((a.poignancy, a.certainty, a.source, a.type), (8, 1.0, None, "thought"))
        self.assertEqual((b.poignancy, b.certainty), (8, 0.6))

    def test_names_become_keywords_so_recall_finds_it_the_next_day(self):
        heard(self.mem, "Klaus yeni bir kitap aldı", source=ISA, certainty=0.9, about=KLAUS)
        night(self.p, ENTRY + "\nNOT: Klaus'un yüzü bugün asıktı (emin)")
        note = [n for n in self.thoughts() if "asıktı" in n.description][0]
        self.assertIn("klaus", note.keywords)
        self.p.scratch.curr_time = at(9, 0) + datetime.timedelta(days=1)
        got = recall.pick(self.p, ["Klaus"], 2)
        self.assertIn(note, got)

    def test_no_note_lines_no_nodes(self):
        before = len(self.mem.id_to_node)
        night(self.p, ENTRY)
        self.assertEqual(len(self.mem.id_to_node), before)

    def test_fallback_line_opens_no_node(self):
        heard(self.mem, "Isabella kafeyi satıyormuş")
        before = len(self.mem.id_to_node)
        with FakeLLM([fail("timeout"), fail("api"),
                      '{"a": 1}\nNOT: Klaus çalışkan (emin)\nTARTI 1: yanlış — açıktı']):
            for bed in (True, False, False):
                asyncio.run(self.p._write_diary(bedtime=bed))
        self.assertEqual(self.p.diary_entries[0]["text"], diary.FALLBACK)
        self.assertEqual(len(self.mem.id_to_node), before)

    def test_not_applied_twice_the_same_night(self):
        llm = night(self.p, ENTRY + "\nNOT: Klaus çalışkan (emin)")
        count = len(self.mem.id_to_node)
        self.p._store_diary("2023-02-13", ENTRY, [("Klaus çalışkan", True)], {}, [])
        with FakeLLM([ENTRY]) as again:
            asyncio.run(self.p._write_diary())
        self.assertEqual(len(self.mem.id_to_node), count)
        self.assertEqual(again.calls, [])
        self.assertEqual(kinds(llm), ["diary"])


class VerdictTest(Resident):
    def setUp(self):
        super().setUp()
        self.node = heard(self.mem, "Isabella kafeyi satıyormuş")

    def verdict(self, line):
        night(self.p, ENTRY + "\n" + line)
        return self.node.certainty

    def test_dogru_raises(self):
        self.assertGreater(self.verdict("TARTI 1: doğru — kafe kapalıydı"), 0.4)

    def test_yanlis_lowers_and_keeps_the_reason(self):
        self.assertAlmostEqual(self.verdict("TARTI 1: yanlış — kafede çalışıyordu"), 0.2)
        why = [n for n in self.thoughts() if "çalışıyordu" in n.description]
        self.assertEqual(len(why), 1)
        self.assertIn("Klaus", why[0].description)
        self.assertIn("yanlış görünüyor", why[0].description)

    def test_bilemiyorum_keeps(self):
        self.assertEqual(self.verdict("TARTI 1: bilemiyorum — görmedim"), 0.4)

    def test_tarti_without_a_number_or_with_a_wrong_one_is_ignored(self):
        before = len(self.mem.id_to_node)
        self.assertEqual(self.verdict("TARTI: yanlış — nedense\nTARTI 5: yanlış — yok öyle bir şey"), 0.4)
        self.assertEqual(len(self.mem.id_to_node), before)

    def test_it_survives_save_and_load(self):
        night(self.p, ENTRY + "\nNOT: Klaus çalışkan (emin değil)\nTARTI 1: yanlış — açıktı")
        self.mem.save(f"{self.tmp}/m")
        loaded = AssociativeMemory(f"{self.tmp}/m")
        by = {n.description: n for n in loaded.id_to_node.values()}
        self.assertAlmostEqual(by["Isabella kafeyi satıyormuş"].certainty, 0.2)
        note = by["Klaus çalışkan"]
        self.assertEqual((note.poignancy, note.certainty), (8, 0.6))


class PromptTest(Resident):
    def prompt(self):
        return diary.build_diary_prompt(self.p)

    def test_no_unsure_heard_thing_no_section(self):
        heard(self.mem, "Isabella kafeyi satıyormuş", certainty=0.9)
        self.mem.add_event(at(10, 0), None, "Maria Lopez", "is", "x", "çay içti", {"maria"}, 3,
                           "çay içti", [])
        text = self.prompt()
        self.assertNotIn("Emin olmadıkların", text)
        self.assertNotIn("TARTI", text)
        self.assertIn("NOT:", text)

    def test_at_most_three_numbered_newest_first(self):
        for i in range(5):
            heard(self.mem, f"duyum {i}", when=at(8 + i, 0))
        text = self.prompt()
        section = text.split("Emin olmadıkların:\n")[1].split("\n\n")[0].splitlines()
        self.assertEqual(len(section), 3)
        self.assertTrue(section[0].startswith("1. Klaus'tan duydun: duyum 4"), section[0])
        self.assertIn("TARTI <numara>", text)

    def test_the_weather_line_comes_in(self):
        self.p.scratch.day_line = "Hava bugün yağmurlu ve serin."
        self.assertIn("Günün havası: Hava bugün yağmurlu ve serin.", self.prompt())
        self.p.scratch.day_line = ""
        self.assertNotIn("Günün havası", self.prompt())


if __name__ == "__main__":
    unittest.main()
