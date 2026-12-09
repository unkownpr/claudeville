"""WP08: the visitor's talk. The answer comes only from the step JSON's top-level
visitor_reply (never from social.conversation_line), the visitor block is the last block of
the step prompt (<= visitor.MAX_BLOCK chars), an unusable answer puts the line back twice then gives
"(cevap vermedi)", a failed call spends no try, town news is in the prompt and a due town
wake asks the model. FakeLLM only; no real calls."""

import datetime
import json
import unittest
from unittest import mock

from persona import visitor
from persona.prompt_template import claude_structure as cs
from tests.fakes import FakeLLM, fail
from tests.test_adim_dongusu import KEEP, NAME, STEP, Loop
from tests.test_persona import make_persona

VISITOR = ("Ziyaretçi", "Merhaba, ekmek var mı?")


def step(**extra):
    return json.dumps({"continuing": True, **extra})


class ParserTest(unittest.TestCase):
    def parse(self, data):
        return cs.parse_step_response(json.dumps(data), NAME, [], {}, {})

    def test_visitor_reply_is_read(self):
        self.assertEqual(self.parse({"continuing": True, "visitor_reply": " Buyurun "})
                         .visitor_reply, "Buyurun")

    def test_201_chars_is_rejected_not_truncated(self):
        self.assertIsNone(self.parse({"continuing": True, "visitor_reply": "a" * 201})
                          .visitor_reply)
        self.assertEqual(len(self.parse({"continuing": True, "visitor_reply": "a" * 200})
                             .visitor_reply), 200)

    def test_junk_reply_is_none(self):
        for junk in (None, "", "  ", 5, ["x"]):
            self.assertIsNone(self.parse({"continuing": True, "visitor_reply": junk})
                              .visitor_reply)


class TalkTest(Loop):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(cs, "build_step_prompt", self.real_prompt)
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def real_prompt(persona, *a, **k):
        """Not the real builder (it needs a whole world): what matters is the same
        inbox -> heard move and the visitor block it appends."""
        s = persona.scratch
        if s.player_inbox:
            s.player_heard, s.player_inbox = s.player_inbox, []
        return "P" + visitor.block(s)

    def test_visitor_reply_becomes_player_reply(self):
        p = self.resident()
        p.scratch.player_inbox = [VISITOR]
        with FakeLLM([step(visitor_reply="Var, taze çıktı!")]):
            self.move(p)
        s = p.scratch
        self.assertEqual(s.player_reply, "Var, taze çıktı!")
        self.assertEqual((s.player_inbox, s.player_heard, s.player_tries), ([], [], 0))
        self.assertEqual(s.player_talk, [list(VISITOR), [NAME, "Var, taze çıktı!"]])

    def test_social_line_does_not_go_to_the_visitor(self):
        p = self.resident()
        p.scratch.player_inbox = [VISITOR]
        with FakeLLM([step(social={"conversation_line": "Buyurun!"})]):
            self.move(p)
        s = p.scratch
        self.assertIsNone(s.player_reply)
        self.assertEqual(s.player_inbox, [VISITOR], "unusable: the line is put back")
        self.assertEqual(s.player_tries, 1)
        self.assertFalse(s.chat, "nothing leaks into the resident's own talk")

    def test_two_put_backs_then_no_reply_and_one_thought(self):
        p = self.resident()
        p.scratch.player_inbox = [VISITOR]
        with FakeLLM([KEEP, KEEP, KEEP]) as llm:
            for _ in range(3):
                self.move(p)
        s = p.scratch
        self.assertEqual(len(llm.calls), 3)
        self.assertEqual(s.player_reply, "(cevap vermedi)")
        self.assertEqual((s.player_inbox, s.player_tries), ([], 0))
        self.assertEqual(p.a_mem.add_thought.call_count, 1)

    def test_failed_call_spends_no_try(self):
        p = self.resident()
        p.scratch.player_inbox = [VISITOR]
        with FakeLLM([fail("timeout"), fail("api"), step(visitor_reply="Buyurun")]):
            self.move(p)
            self.move(p)
            self.assertEqual(getattr(p.scratch, "player_tries", 0), 0)
            self.assertEqual(p.scratch.player_inbox, [VISITOR])
            self.move(p)
        self.assertEqual(p.scratch.player_reply, "Buyurun")

    def ask(self, p, line, llm_reply):
        p.scratch.player_inbox = [["Ziyaretçi", line]]
        with FakeLLM(respond=llm_reply) as llm:
            self.move(p)
        return llm.calls

    @staticmethod
    def now_heard(prompt):
        return prompt.split("Şimdi duyduğun:")[1]

    def test_two_questions_two_calls_each_answer_from_its_own_prompt(self):
        # run 3 (2026-12-07): two prompts, each with its own question; the reply is bound
        # to the question in the prompt it came from
        p = self.resident()
        answers = {"Burada ne zamandır yaşıyorsun?": "Otuz yıldır buradayım.",
                   "Bugün neler yapmayı düşünüyorsun?": "Fırını açıp ekmek yapacağım."}

        def by_prompt(prompt, kind, schema):
            asked = next(q for q in answers if q in self.now_heard(prompt))
            return step(visitor_reply=answers[asked])

        calls = []
        for q in answers:
            calls += self.ask(p, q, by_prompt)
            self.assertEqual(p.scratch.player_reply, answers[q])
        self.assertEqual(len(calls), 2)
        first, second = (self.now_heard(c[0]) for c in calls)
        self.assertIn("ne zamandır", first)
        self.assertNotIn("neler yapmayı", first)
        self.assertIn("neler yapmayı", second)
        self.assertNotIn("ne zamandır", second)

    def test_the_same_answer_twice_is_not_sent_and_the_next_prompt_names_it(self):
        # run 3: Recep's answer to "ne zamandır" came back word for word to "neler yapmayı"
        p = self.resident()
        same = "Günaydın Deniz, burada babamdan beri otuz yıldır yaşıyorum. Çayımı içerken konuşmak istiyorsan buyur, otur."
        self.ask(p, "Burada ne zamandır yaşıyorsun?", lambda *a: step(visitor_reply=same))
        self.assertEqual(p.scratch.player_reply, same)
        p.scratch.player_reply = None  # the page took it
        calls = self.ask(p, "Bugün neler yapmayı düşünüyorsun?",
                         lambda *a: step(visitor_reply=same + " "))
        self.assertEqual(len(calls), 1, "no extra call")
        s = p.scratch
        self.assertIsNone(s.player_reply, "the same line is not sent twice")
        self.assertEqual(s.player_inbox, [["Ziyaretçi", "Bugün neler yapmayı düşünüyorsun?"]])
        self.assertEqual(s.player_tries, 1)
        calls = self.ask(p, "Bugün neler yapmayı düşünüyorsun?",
                         lambda *a: step(visitor_reply="Fırını açacağım."))
        self.assertIn("Az önce aynen bunu söyledin: 'Günaydın Deniz", calls[0][0])
        self.assertEqual(s.player_reply, "Fırını açacağım.")
        self.assertIsNone(s.player_said_again)
        nxt = visitor.block(s) if s.player_heard else ""
        self.assertNotIn("Az önce aynen", nxt)

    def test_own_earlier_answer_is_short_in_daha_once(self):
        p = self.resident()
        long = "Günaydın Deniz, burada babamdan beri otuz yıldır yaşıyorum. Çayımı içerken konuşmak istiyorsan buyur, otur."
        p.scratch.player_talk = [["Ziyaretçi", "Ne zamandır buradasın?"], [NAME, long]]
        p.scratch.player_heard = [["Ziyaretçi", "Bugün ne yapacaksın?"]]
        block = visitor.block(p.scratch)
        self.assertNotIn(long, block)
        self.assertIn(long[:40], block)

    def test_201_char_reply_is_unusable(self):
        p = self.resident()
        p.scratch.player_inbox = [VISITOR]
        with FakeLLM([step(visitor_reply="a" * 201)]):
            self.move(p)
        self.assertIsNone(p.scratch.player_reply)
        self.assertEqual(p.scratch.player_tries, 1)


class ServiceFormulaTest(unittest.TestCase):
    """Live 2026-12-09: a stranger's text got "Merhabalar, mesajınız için teşekkürler. Sizinle
    daha önce tanışmamız gerekiyor." (a service desk, not a townsperson)."""
    NERMIN = "Merhabalar, mesajınız için teşekkürler. Sizinle daha önce tanışmamız gerekiyor."

    def scratch(self, channel):
        s = make_persona(NAME).scratch
        s.player_channel = channel
        s.player_heard = [list(VISITOR)]
        s.player_inbox = []
        s.player_tries = 0
        return s

    def test_detector_finds_formulas(self):
        for text in (self.NERMIN, "MESAJINIZ İÇİN TEŞEKKÜR EDERİM.",
                     "Merhaba! Size nasıl yardımcı olabilirim?"):
            self.assertTrue(visitor.service_formula(text), text)

    def test_detector_leaves_human_lines(self):
        for text in ("Kim bu?", "Teşekkürler, sağ ol abi", "Numaramı nereden buldun?",
                     "Yardım lazımsa söyle", "Tanıyor muyuz?", "Merhaba, buyur.",
                     "Mesajın geldi, kim olduğunu bilmiyorum.",
                     "Yardımcı olabilirim, nereye gidiyorsun?"):
            self.assertFalse(visitor.service_formula(text), text)

    def test_detector_ignores_junk(self):
        self.assertFalse(visitor.service_formula(None))
        self.assertFalse(visitor.service_formula(""))

    def test_phone_service_reply_is_put_back_and_named_once(self):
        s = self.scratch(visitor.PHONE)
        self.assertEqual(visitor.settle(s, self.NERMIN), [])
        self.assertIsNone(s.player_reply)
        self.assertEqual((s.player_inbox, s.player_tries), ([list(VISITOR)], 1))
        s.player_heard, s.player_inbox = s.player_inbox, []
        self.assertIn("Merhabalar, mesajınız için", visitor.block(s))
        self.assertEqual(visitor.settle(s, "Kim bu?"), [])
        self.assertEqual(s.player_reply, "Kim bu?")
        self.assertIsNone(s.player_service_again)
        s.player_heard = [list(VISITOR)]
        self.assertNotIn("Az önce", visitor.block(s))

    def test_body_service_reply_is_put_back_and_named(self):
        s = self.scratch(visitor.BODY)
        self.assertEqual(visitor.settle(s, "Size nasıl yardımcı olabilirim?"), [])
        self.assertIsNone(s.player_reply)
        self.assertEqual(s.player_tries, 1)
        s.player_heard, s.player_inbox = s.player_inbox, []
        self.assertIn("Size nasıl yardımcı", visitor.block(s))

    def test_tries_are_bounded(self):
        for ch, last in ((visitor.PHONE, None), (visitor.BODY, visitor.NO_REPLY)):
            s = self.scratch(ch)
            for _ in range(visitor.MAX_TRIES):
                visitor.settle(s, self.NERMIN)
                self.assertEqual(s.player_inbox, [list(VISITOR)], ch)
                s.player_heard, s.player_inbox = s.player_inbox, []
            visitor.settle(s, self.NERMIN)
            self.assertEqual((s.player_reply, s.player_tries, s.player_inbox), (last, 0, []), ch)

    def test_phone_without_reply_is_still_not_retried(self):
        s = self.scratch(visitor.PHONE)
        visitor.settle(s, None)
        self.assertEqual((s.player_inbox, s.player_reply), ([], None))

    def test_each_channel_prompt_names_the_wrong_state(self):
        for ch, phrase in ((visitor.PHONE, "mesajınız için teşekkürler"),
                           (visitor.BODY, "size nasıl yardımcı olabilirim"),
                           (visitor.VOICE, "size nasıl yardımcı olabilirim")):
            text = visitor.block(self.scratch(ch))
            self.assertIn(phrase, text.lower(), ch)
            self.assertLessEqual(len(text), visitor.MAX_BLOCK, ch)


class BlockTest(unittest.TestCase):
    def scratch(self):
        s = make_persona(NAME).scratch
        s.player_heard = [list(VISITOR)]
        s.player_talk = [["Ziyaretçi", "x" * 200], [NAME, "y" * 200]] * 2
        return s

    def test_block_is_capped_and_turkish(self):
        text = visitor.block(self.scratch())
        self.assertLessEqual(len(text), visitor.MAX_BLOCK)
        self.assertIn(visitor.MARK, text)
        self.assertIn(VISITOR[1], text)
        self.assertIn("visitor_reply", text)

    def test_no_waiting_line_no_block(self):
        s = self.scratch()
        s.player_heard = []
        self.assertEqual(visitor.block(s), "")

    def test_block_is_the_last_block_of_the_step_prompt(self):
        p = make_persona(NAME)
        p.scratch.player_inbox = [list(VISITOR)]
        p.scratch.act_address = "the Ville:Bakery:kitchen:oven"
        for tight in (False, True):
            # own limbic store: an earlier test may leave DB_PATH in a removed temp dir
            with mock.patch.multiple(cs.emotions, DB_PATH=":memory:", _store=None, _minds={}):
                if tight:
                    cs._persona_usage[NAME] = {"context_tokens": 10 ** 9}
                p.scratch.player_inbox = [list(VISITOR)]
                prompt = cs.build_step_prompt(p, [], [], {"S": {"A": ["o"]}})
            cs._persona_usage.pop(NAME, None)
            head = prompt.rfind("\n=== ")
            self.assertTrue(prompt[head:].startswith("\n" + visitor.MARK), tight)
            self.assertTrue(prompt.rstrip().endswith("Respond with JSON only."))


class TownTest(unittest.TestCase):
    def test_town_news_is_in_on_your_mind_and_the_day_plan(self):
        p = make_persona(NAME)
        p.scratch.town_news = ["Meydanda 18:00'de konser var."]
        p.scratch.act_address = "the Ville:Bakery:kitchen:oven"
        step_prompt = cs.build_step_prompt(p, [], [], {"S": {"A": ["o"]}})
        mind = step_prompt.split("=== ON YOUR MIND ===")[1]
        self.assertIn("Meydanda 18:00'de konser var.", mind.split("\n=== ")[0])
        self.assertIn("Meydanda 18:00'de konser var.",
                      cs.build_day_planning_prompt(p, "Monday"))

    def test_no_town_fields_is_todays_prompt(self):
        p = make_persona(NAME)
        self.assertNotIn("konser", cs.build_day_planning_prompt(p, "Monday"))


class TownDueTest(Loop):
    def test_due_wake_asks_the_model_once_and_clears(self):
        p = self.resident()
        with FakeLLM([KEEP]) as llm:
            self.move(p, skip=False)  # nothing is due: the action goes on, no call
            self.assertEqual(len(llm.calls), 0)
            p.scratch.town_due = self.now + STEP
            self.move(p, skip=False)
            self.assertEqual(len(llm.calls), 1)
            self.assertIsNone(p.scratch.town_due)

    def test_not_yet_due_does_not_ask(self):
        p = self.resident()
        p.scratch.town_due = self.now + datetime.timedelta(minutes=5)
        with FakeLLM([]) as llm:
            self.move(p, skip=False)
        self.assertEqual(len(llm.calls), 0)
        self.assertIsNotNone(p.scratch.town_due)


if __name__ == "__main__":
    unittest.main()
