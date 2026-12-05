"""W8c madde 12: the memory nodes and the lines that reach the UI are Turkish; a step that
gave no action goes on with the action before; the prompt's date and clock are Turkish. An
old run with English nodes still loads. No model calls."""

import datetime
import re
import unittest
from unittest import mock

from persona import recall, turkce
from persona.prompt_template import claude_structure as cs
from tests.fakes import FakeLLM
from tests.test_adim_dongusu import KEEP, PLAN, Loop
from tests.test_bellek import ME, NOW, new_memory, resident

ENGLISH = re.compile(r"\b(plan for|is idle|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday"
                     r"|January|February|March|April|May|June|July|August|September|October"
                     r"|November|December)\b")


class PlanNodeTest(Loop):
    def test_the_plan_node_is_turkish(self):
        p = self.resident()
        self.next_day(p)
        with FakeLLM([PLAN, KEEP]):
            self.move(p, skip=False)
        node = next(c for c in p.a_mem.add_thought.call_args_list if c.args[3] == "plan")
        text, obj = node.args[5], node.args[4]
        self.assertIsNone(ENGLISH.search(text + obj), (text, obj))
        self.assertRegex(text, r"planım")
        self.assertRegex(obj, r"\d{1,2} \w+ \w+")  # "7 Aralık Pazartesi"

    def test_the_date_the_plan_prompt_gets_is_turkish(self):
        p = self.resident()
        self.next_day(p)
        seen = []
        with mock.patch.object(cs, "build_day_planning_prompt",
                               lambda persona, d: seen.append(d) or "PLAN"), \
                FakeLLM([PLAN, KEEP]):
            self.move(p, skip=False)
        self.assertEqual(len(seen), 1)
        self.assertIsNone(ENGLISH.search(seen[0]), seen[0])
        self.assertRegex(seen[0], r"Şubat")


class IdleTest(Loop):
    def test_a_step_without_an_action_goes_on_with_the_action_before(self):
        p = self.resident()
        with FakeLLM(respond=lambda *a: '{"continuing": false}'):
            *_, desc, _ = self.move(p)
        self.assertIn("fırında ekmek yapıyor", desc)
        self.assertNotIn("idle", desc)

    def test_no_action_before_reads_turkish(self):
        p = self.resident()
        p.scratch.act_description = None
        with FakeLLM(respond=lambda *a: '{"continuing": false}'):
            *_, desc, _ = self.move(p)
        self.assertIsNone(ENGLISH.search(desc), desc)
        self.assertIn("düşünceli duruyor", desc)


class IdleNoiseTest(unittest.TestCase):
    def test_both_old_and_new_idle_lines_are_noise(self):
        self.assertTrue(turkce.is_idle("Hasan Yılmaz is idle"))
        self.assertTrue(turkce.is_idle(turkce.idle_text("Hasan Yılmaz")))
        self.assertFalse(turkce.is_idle("Hasan fırında ekmek yapıyor"))
        self.assertFalse(turkce.is_idle("Hasan düşünceli duruyor ama sonra fırına yürüdü"))

    def test_recall_skips_both(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            mem = new_memory(tmp)
            for text in ("Aylin Demir is idle", turkce.idle_text(ME), "Fırın açıldı"):
                mem.add_event(NOW, None, ME, "is", "x", text, {"x"}, 9, text, [])
            got = recall.pick(resident(mem), [], 5)
        self.assertEqual([n.description for n in got], ["Fırın açıldı"])


class PromptClockTest(unittest.TestCase):
    def test_the_step_prompt_has_a_turkish_time_line(self):
        from persona import places
        from tests.test_kasaba_prompt import baker, prompts
        places.set_active(None)
        step = prompts(baker())["step"]
        line = next(x for x in step.splitlines() if x.startswith("TIME:"))
        self.assertIsNone(ENGLISH.search(line), line)
        self.assertRegex(line, r"TIME: \d{1,2} \w+ \w+, \d\d:\d\d")

    def test_tr_clock(self):
        self.assertEqual(turkce.clock_line(datetime.datetime(2026, 12, 7, 6, 41)),
                         "7 Aralık Pazartesi, 06:41")

    def test_old_english_nodes_are_still_read(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            mem = new_memory(tmp)
            text = "This is Hasan's plan for Monday, December 07, 2026: ekmek"
            mem.add_thought(NOW, NOW + datetime.timedelta(days=30), ME, "plan", "Monday December 07",
                            text, {"plan"}, 5, text, None)
            got = recall.pick(resident(mem), ["ekmek"], 3)
        self.assertEqual([n.description for n in got], [text])


if __name__ == "__main__":
    unittest.main()
