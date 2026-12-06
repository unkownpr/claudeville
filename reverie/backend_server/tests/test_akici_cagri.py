"""Fewer calls: an answer that keeps the current action ("continuing") after its time ran out
gives it more time, so the next step does not ask the model again about nothing new.
Run of 6 Dec 2026 (local model): 25 of 58 same-action answers came within a minute of the
resident's previous call. Counted in calls and steps. Shorter calls: the local prompt's order
lets the server's prefix cache hold more of each call."""

import datetime
import json
import unittest

from persona import persona as persona_mod
from persona.prompt_template import claude_structure as cs
from persona.prompt_template import local_prompt as lp
from tests.fakes import FakeLLM
from tests.test_adim_dongusu import KEEP, Loop
from tests.test_llm_local_prompt import node, persona


class ContinuingKeepsTheActionTest(Loop):
    def calls_over(self, reply, steps, minutes=1):
        p = self.resident()
        p.scratch.act_duration = minutes  # runs out after 6 steps
        with FakeLLM(respond=lambda *a: reply) as llm:
            for _ in range(steps):
                self.move(p, skip=False)
        return len(llm.calls), p

    def test_continuing_after_the_time_ran_out_is_not_asked_every_step(self):
        calls, p = self.calls_over(KEEP, 60)  # ten simulated minutes
        # asked when the minute ran out, then again only after CONTINUE_MIN more minutes
        self.assertEqual(calls, 10 // persona_mod.CONTINUE_MIN)
        self.assertIn("fırında ekmek yapıyor", p.scratch.act_description)

    def test_the_answer_s_own_duration_is_used_within_bounds(self):
        reply = json.dumps({"continuing": True, "action": {
            "description": "fırında ekmek yapıyor", "duration_minutes": 20, "sector": "Bakery",
            "arena": "kitchen", "game_object": "oven", "emoji": "🍞"}})
        calls, p = self.calls_over(reply, 120)  # twenty minutes
        self.assertEqual(calls, 1)
        elapsed = (p.scratch.curr_time - p.scratch.act_start_time) // datetime.timedelta(minutes=1)
        self.assertGreater(p.scratch.act_duration, elapsed)


class PrefixOrderTest(unittest.TestCase):
    """Local model: what stays the same between two calls of a resident comes first (the
    server's prefix cache), the moment's memory and the clock last. Same text, other order."""

    STEP = ("TIME: 8 Aralık Salı, 09:21\nDATE: Bugün 8 Aralık\nCURRENT LOCATION: Okul > sınıf\n"
            "YOUR MONEY (keep the figures to yourself): yeter\nKASABA VE İŞİN: Çınarlı'da öğrenci.\n\n"
            "=== PERCEPTIONS ===\n- sınıftasın\n\n=== ACCESSIBLE LOCATIONS ===\n  Okul:\n    - sınıf\n"
            "Listedeki gibi yaz.\n\n=== YOUR SCHEDULE FOR TODAY ===\n- 09:00-15:00 okulda\n"
            "Your goals for today:\n- ders\n\n=== ACTIVE CONVERSATION ===\nZehra: Merhaba\n\n"
            "=== REALITY CONSTRAINTS ===\nPHYSICAL: ...\n\nRespond with JSON only.")

    def test_step_prompt_puts_the_day_s_parts_before_the_clock(self):
        slim = cs._local_slim(self.STEP)
        self.assertTrue(slim.startswith("KASABA VE İŞİN: Çınarlı'da öğrenci.\n\n"
                                        "=== ACCESSIBLE LOCATIONS ==="))
        self.assertLess(slim.index("=== YOUR SCHEDULE FOR TODAY ==="), slim.index("TIME: "))
        self.assertLess(slim.index("TIME: "), slim.index("=== PERCEPTIONS ==="))
        self.assertLess(slim.index("=== PERCEPTIONS ==="), slim.index("=== ACTIVE CONVERSATION ==="))
        self.assertNotIn("REALITY CONSTRAINTS", slim)
        self.assertTrue(slim.endswith("Respond with JSON only."))
        self.assertEqual(slim.count("KASABA VE İŞİN"), 1)
        # nothing lost: every line of the kept part is still there
        kept = self.STEP.split("\n=== REALITY CONSTRAINTS ===")[0]
        self.assertEqual(sorted(x for x in kept.split("\n") if x),
                         sorted(x for x in slim.split("\n") if x and x != "Respond with JSON only."))

    def test_moment_memory_goes_between_the_day_s_parts_and_the_clock(self):
        p = persona([node(f"olay {i}", 8 + i) for i in range(3)])
        p.diary_entries = []
        user = cs._local_slim(self.STEP)
        system, prompt = (m["content"] for m in lp.build_messages(p, "step", user, 16384, 320,
                                                                    diary_line="Dün iyiydi."))
        self.assertIn("DÜNKÜ GÜNLÜĞÜN\nDün iyiydi.", system)
        self.assertNotIn("SON ANLAR", system)
        self.assertLess(prompt.index("=== YOUR SCHEDULE FOR TODAY ==="), prompt.index("SON ANLAR"))
        self.assertLess(prompt.index("SON ANLAR"), prompt.index("\n\nTIME: "))

    def test_two_calls_share_everything_up_to_the_new_moment(self):
        p = persona([node(f"olay {i}", 8 + i) for i in range(3)])
        first = "".join(m["content"] for m in lp.build_messages(p, "step", cs._local_slim(self.STEP),
                                                                16384, 320))
        p2 = persona([node(f"olay {i}", 8 + i) for i in range(4)])
        later = self.STEP.replace("09:21", "09:40")
        second = "".join(m["content"] for m in lp.build_messages(p2, "step", cs._local_slim(later),
                                                                 16384, 320))
        shared = next(i for i, (a, b) in enumerate(zip(first, second)) if a != b)
        self.assertGreater(shared, second.index("=== YOUR SCHEDULE FOR TODAY ==="))
