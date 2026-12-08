"""Pure local-provider prompt builders (WP11): rules, identity, memory block, window, schemas."""

import datetime
import unittest
from types import SimpleNamespace as N

from persona.prompt_template import local_prompt as lp

NOW = datetime.datetime(2023, 2, 13, 14, 30)


def node(desc, hour, poignancy=3, day=13):
    return N(description=desc, created=datetime.datetime(2023, 2, day, hour, 0),
             poignancy=poignancy)


def persona(events=(), chats=(), **scratch):
    base = dict(name="Aylin Demir", age=34, innate="sakin", learned="fırıncı kızı",
                lifestyle="erken kalkar", living_area="Çınarlı Mahallesi", soul="yalnızlıktan korkar",
                temperament={"likes": ["simit"], "dislikes": ["gürültü"], "humor": ["kuru"]},
                job={"title": "fırıncı", "owns": ["Çınar Fırın"]}, curr_time=NOW,
                act_address="world:Çınar Fırın:tezgah:kasa", act_description="ekmek diziyor",
                needs={"hunger": 10.0, "energy": 10.0, "bladder": 10.0, "hygiene": 10.0},
                money=1234.4)
    base.update(scratch)
    return N(scratch=N(**base), a_mem=N(seq_event=list(events), seq_thought=[],
                                         seq_chat=list(chats)))


class SystemMessageTest(unittest.TestCase):
    def test_deterministic_short_and_name_free(self):
        for kind in lp.KINDS:
            text = lp.system_message(kind)
            self.assertEqual(text, lp.system_message(kind))
            self.assertLessEqual(len(text), 3000)
            self.assertNotIn("Aylin", text)
        self.assertNotEqual(lp.system_message("step"), lp.system_message("plan"))

    def test_rules_english(self):
        text = lp.system_message("step")
        for word in ("Turkish", "JSON", "exactly", "invent"):
            self.assertIn(word, text)

    def test_unknown_kind(self):
        with self.assertRaises(ValueError):
            lp.system_message("nope")


class IdentityTest(unittest.TestCase):
    def test_fields(self):
        text = lp.identity_block(persona())
        for part in ("Aylin Demir", "34", "fırıncı", "sakin", "yalnızlıktan korkar",
                     "Çınarlı Mahallesi"):
            self.assertIn(part, text)

    def test_no_soul_line_without_soul(self):
        self.assertNotIn("Inner life", lp.identity_block(persona(soul=None)))


class MemoryBlockTest(unittest.TestCase):
    def make(self):
        chat = N(object="Kemal", created=datetime.datetime(2023, 2, 13, 12, 0),
                 filling=[["Aylin", "Selam"], ["Kemal", "Merhaba"]])
        events = [node("sabah ekmek pişirdi", 7), node("müşteri geldi", 13),
                  node("eski bir olay", 9, poignancy=9, day=10)]
        return persona(events, [chat])

    def test_priority_order(self):
        text = lp.memory_block(self.make(), 3000, diary_line="dün çok yoruldum")
        order = [text.index(h) for h in ("ŞU AN", "DÜNKÜ GÜNLÜĞÜN", "SON ANLAR",
                                         "SON KONUŞMALAR", "ESKİ ANILAR")]
        self.assertEqual(order, sorted(order))
        self.assertIn("1234 TL", text)
        self.assertIn("Saat: 14:30", text)
        self.assertIn("Yer: Çınar Fırın", text)
        self.assertLess(text.index("sabah ekmek"), text.index("müşteri geldi"))

    def test_no_diary_header_without_line(self):
        self.assertNotIn("DÜNKÜ GÜNLÜĞÜN", lp.memory_block(self.make()))

    def test_budget_cuts_from_the_end(self):
        full = lp.memory_block(self.make(), 3000)
        for budget in (60, 150, 300):
            cut = lp.memory_block(self.make(), budget)
            self.assertLessEqual(len(cut), budget)
            self.assertTrue(cut.startswith("ŞU AN"))
        self.assertNotIn("ESKİ ANILAR", lp.memory_block(self.make(), len(full) - 20))
        self.assertEqual(lp.memory_block(self.make(), 0), "")

    def test_empty_memory_still_has_now(self):
        text = lp.memory_block(persona())
        self.assertTrue(text.startswith("ŞU AN"))
        self.assertNotIn("SON ANLAR", text)


class BuildMessagesTest(unittest.TestCase):
    def test_shape(self):
        msgs = lp.build_messages(persona(), "plan", "ADIM", 8192, 320)
        self.assertEqual([m["role"] for m in msgs], ["system", "user"])
        self.assertEqual(msgs[1]["content"], "ADIM")
        system = msgs[0]["content"]
        self.assertTrue(system.startswith(lp.system_message("plan")))
        self.assertIn("WHO YOU ARE", system)
        self.assertIn("ŞU AN", system)

    def test_window_arithmetic(self):
        p = persona()
        fixed = len(lp.system_message("step")) + len(lp.identity_block(p)) + 2
        user = "x" * 100
        # exactly fits without memory
        ctx = int((fixed + len(user)) / 2.5) + 320 + 256 + 1
        self.assertIsNotNone(lp.build_messages(p, "step", user, ctx, 320))
        self.assertIsNone(lp.build_messages(p, "step", user, ctx - 20, 320))

    def test_small_ctx_none(self):
        self.assertIsNone(lp.build_messages(persona(), "step", "ADIM", 1000, 320))
        self.assertIsNone(lp.build_messages(persona(), "step", "ADIM", 500, 320))

    def test_memory_shrinks_first(self):
        p = persona([node(f"olay {i} " + "a" * 80, 8 + i % 5) for i in range(8)])
        big = lp.build_messages(p, "step", "ADIM", 16384, 320)[0]["content"]
        small_ctx = int((len(lp.system_message("step")) + len(lp.identity_block(p)) + 400) / 2.5
                        ) + 320 + 256
        small = lp.build_messages(p, "step", "ADIM", small_ctx, 320)[0]["content"]
        self.assertLess(len(small), len(big))
        self.assertIn(lp.identity_block(p), small)
        self.assertLessEqual(len(small) + 4, (small_ctx - 320 - 256) * 2.5)


def walk(schema):
    yield schema
    if isinstance(schema, dict):
        for value in schema.values():
            if isinstance(value, (dict, list)):
                for item in (value if isinstance(value, list) else [value]):
                    yield from walk(item)


class SchemaTest(unittest.TestCase):
    def check_valid(self, schema):
        self.assertEqual(schema["type"], "object")
        for node_ in walk(schema):
            if not isinstance(node_, dict) or "properties" not in node_:
                continue
            self.assertEqual(node_["type"], "object")
            for req in node_.get("required", []):
                self.assertIn(req, node_["properties"])
            for prop in node_["properties"].values():
                self.assertIn("type", prop)
        for node_ in walk(schema):
            if isinstance(node_, dict) and "enum" in node_:
                self.assertTrue(node_["enum"])

    def test_step_schema(self):
        s = lp.step_schema(["Çınar Fırın", "Park"], ["Kemal", "Ayşe"])
        self.check_valid(s)
        props = s["properties"]
        self.assertEqual(set(props), {"continuing", "action", "social", "thoughts", "feelings",
                                      "visitor_reply"})
        loc = props["action"]["properties"]["location"]["properties"]
        self.assertEqual(loc["sector"]["enum"], ["Çınar Fırın", "Park"])
        self.assertEqual(props["social"]["properties"]["target"]["enum"],
                         ["Kemal", "Ayşe", None])
        self.assertNotIn("event", props["action"]["properties"])
        self.assertNotIn("schedule_update", props)
        self.assertEqual(props["visitor_reply"]["maxLength"], 200)

    def test_step_schema_no_names_no_empty_enum(self):
        s = lp.step_schema([], [])
        self.check_valid(s)
        self.assertNotIn("enum", s["properties"]["social"]["properties"]["target"])

    def test_plan_schema(self):
        s = lp.plan_schema()
        self.check_valid(s)
        self.assertEqual(set(s["required"]), {"wake_up_hour", "daily_goals", "schedule"})
        item = s["properties"]["schedule"]["items"]["properties"]
        self.assertEqual(set(item), {"activity", "duration_minutes"})

    def test_no_text_schema(self):
        self.assertFalse(hasattr(lp, "text_schema"))


if __name__ == "__main__":
    unittest.main()
