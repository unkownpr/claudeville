"""Tolerant parsers: coerce and count instead of failing or re-asking."""

import json
import unittest

from persona.prompt_template import claude_structure as cs

NAME = "Ayşe Yılmaz"
SECTORS = ["cafe", "library"]
ARENAS = {"cafe": ["kitchen"], "library": ["hall"]}


def step(text, current_sector=None):
    return cs.parse_step_response(text, NAME, SECTORS, ARENAS, {}, current_sector=current_sector)


def action(**extra):
    base = {"description": "kahve içiyor", "duration_minutes": 20,
            "location": {"sector": "cafe", "arena": "kitchen", "object": "x"}}
    base.update(extra)
    return {"continuing": False, "action": base}


class StepCoercionTest(unittest.TestCase):
    def setUp(self):
        cs.llm_reset()

    def test_clean_answer_needs_no_coercion(self):
        r = step(json.dumps(action()))
        self.assertEqual(r.parse_errors, [])
        self.assertEqual(r.coercions, [])
        self.assertEqual(r.action.sector, "cafe")

    def test_null_social_and_location_do_not_crash(self):
        payload = action()
        payload["social"] = None
        payload["action"]["location"] = None
        r = step(json.dumps(payload))
        self.assertFalse(r.social.wants_to_talk)
        self.assertEqual(r.action.sector, "")
        self.assertGreaterEqual(len(r.coercions), 2)

    def test_null_fields_inside_social_and_action(self):
        payload = action(emoji=None, event=None, description=None)
        payload["social"] = {"wants_to_talk": None, "target": None, "conversation_line": None}
        payload["thoughts"] = None
        payload["feelings"] = None
        r = step(json.dumps(payload))
        self.assertEqual(r.parse_errors, [])
        self.assertEqual(r.action.description, "idle")
        self.assertEqual(r.action.event, (NAME, "is", "idle"))
        self.assertEqual(r.thoughts, [])
        self.assertTrue(r.coercions)

    def test_action_as_plain_string(self):
        r = step(json.dumps({"continuing": False, "action": "kahve içiyor"}))
        self.assertEqual(r.parse_errors, [])
        self.assertEqual(r.action.description, "kahve içiyor")
        self.assertIn("action_string", r.coercions)

    def test_unknown_sector_becomes_current_sector(self):
        payload = action()
        payload["action"]["location"]["sector"] = "Mars Base"
        r = step(json.dumps(payload), current_sector="library")
        self.assertEqual(r.parse_errors, [])
        self.assertEqual(r.action.sector, "library")
        self.assertIn("sector_unknown", r.coercions)

    def test_unknown_sector_without_current_sector_stays_an_error(self):
        payload = action()
        payload["action"]["location"]["sector"] = "Mars Base"
        r = step(json.dumps(payload))
        self.assertTrue(any("Invalid sector" in e for e in r.parse_errors))

    def test_think_block_is_dropped(self):
        text = "<think>hmm, ayrıca {kötü} süslü parantez</think>\n" + json.dumps(action())
        r = step(text)
        self.assertEqual(r.parse_errors, [])
        self.assertIn("think", r.coercions)

    def test_code_fence(self):
        r = step("```json\n" + json.dumps(action()) + "\n```")
        self.assertEqual(r.parse_errors, [])
        self.assertIn("fence", r.coercions)

    def test_prose_after_the_object(self):
        r = step(json.dumps(action()) + "\nUmarım işe yarar {böyle}.")
        self.assertEqual(r.parse_errors, [])
        self.assertIn("trailing_text", r.coercions)

    def test_prose_before_the_object(self):
        r = step("Tamam, işte cevap: " + json.dumps(action()))
        self.assertEqual(r.parse_errors, [])

    def test_trailing_comma(self):
        text = ('{"continuing": false, "action": {"description": "kahve, içiyor,", '
                '"duration_minutes": 20, "location": {"sector": "cafe",},},}')
        r = step(text)
        self.assertEqual(r.parse_errors, [])
        self.assertEqual(r.action.description, "kahve, içiyor,")
        self.assertIn("trailing_comma", r.coercions)

    def test_duration_is_clamped_and_counted(self):
        r = step(json.dumps(action(duration_minutes=-5)))
        self.assertEqual(r.action.duration_minutes, 0)
        self.assertIn("duration", r.coercions)

    def test_garbage_is_still_an_error(self):
        self.assertTrue(step("hiç json yok").parse_errors)
        self.assertTrue(step('{"continuing": ').parse_errors)
        self.assertTrue(step("").parse_errors)

    def test_missing_action_when_not_continuing_is_still_an_error(self):
        self.assertTrue(step('{"continuing": false}').parse_errors)
        self.assertEqual(step('{"continuing": true}').parse_errors, [])

    def test_coercions_are_counted_in_the_module_counter(self):
        step("```json\n" + json.dumps(action()) + "\n```")
        step("<think>x</think>" + json.dumps(action()))
        self.assertEqual(cs.parse_coercions["fence"], 1)
        self.assertEqual(cs.parse_coercions["think"], 1)
        cs.llm_reset()
        self.assertEqual(sum(cs.parse_coercions.values()), 0)


def plan(text):
    return cs.parse_day_planning_response(text)


PLAN = {"wake_up_hour": 7, "daily_goals": ["çalış"],
        "schedule": [{"activity": "uyuyor", "duration_minutes": 420},
                     {"activity": "çalışıyor", "duration_minutes": 600}]}


class DayPlanCoercionTest(unittest.TestCase):
    def setUp(self):
        cs.llm_reset()

    def test_clean_plan(self):
        r = plan(json.dumps(PLAN))
        self.assertEqual(r.parse_errors, [])
        self.assertEqual(r.coercions, [])
        self.assertEqual(len(r.schedule), 2)

    def test_nulls_do_not_crash(self):
        r = plan(json.dumps({"wake_up_hour": None, "daily_goals": None,
                             "schedule": [{"activity": None, "duration_minutes": None},
                                          {"activity": "iş", "duration_minutes": "90"},
                                          None]}))
        self.assertEqual(r.wake_up_hour, 7)
        self.assertEqual(r.schedule[0], ("idle", 60))
        self.assertEqual(r.schedule[1], ("iş", 90))
        self.assertTrue(r.coercions)

    def test_bad_pair_duration_does_not_crash(self):
        r = plan(json.dumps({"schedule": [["uyku", "x"], ["iş", 60]]}))
        self.assertEqual(r.schedule, [("uyku", 60), ("iş", 60)])

    def test_think_fence_prose_comma(self):
        body = json.dumps(PLAN)[:-1] + ",}"
        r = plan("<think>düşünüyorum</think>```json\n" + body + "\n```\nBitti.")
        self.assertEqual(r.parse_errors, [])
        self.assertEqual(len(r.schedule), 2)
        for tag in ("think", "fence", "trailing_comma"):
            self.assertIn(tag, r.coercions)

    def test_prose_after_the_object(self):
        r = plan(json.dumps(PLAN) + " umarım olur")
        self.assertEqual(r.parse_errors, [])
        self.assertIn("trailing_text", r.coercions)

    def test_negative_duration_is_clamped(self):
        r = plan(json.dumps({"schedule": [{"activity": "iş", "duration_minutes": -30}]}))
        self.assertEqual(r.schedule, [("iş", 0)])
        self.assertIn("duration", r.coercions)

    def test_garbage_is_still_an_error(self):
        self.assertTrue(plan("yok").parse_errors)
        self.assertTrue(plan('{"schedule": []}').parse_errors)


if __name__ == "__main__":
    unittest.main()
