"""A word the local model broke off ("yoğS") never reaches the screen."""

import json
import unittest

from persona.prompt_template import claude_structure as cs

NAME = "Yusuf Demir"


def step(description="kahve içiyor", line=None, reply=None):
    data = {"continuing": False,
            "action": {"description": description, "duration_minutes": 20,
                       "location": {"sector": "cafe", "arena": "", "object": ""}},
            "social": {"wants_to_talk": bool(line), "target": "Hasan", "conversation_line": line}}
    if reply is not None:
        data["visitor_reply"] = reply
    return cs.parse_step_response(json.dumps(data), NAME, ["cafe"], {"cafe": []}, {})


class GarbledWordTest(unittest.TestCase):
    def setUp(self):
        cs.llm_reset()

    def test_description_loses_the_garbled_word(self):
        r = step("Hasan Usta'nın yanında büyük bir gayretle hamuru yoğS")
        self.assertEqual(r.action.description, "Hasan Usta'nın yanında büyük bir gayretle hamuru")
        self.assertIn("garbled_word:description", r.coercions)

    def test_garbled_word_in_the_middle(self):
        r = step("hamuru yoğS ve sonra dinleniyor")
        self.assertEqual(r.action.description, "hamuru ve sonra dinleniyor")

    def test_only_garbled_word_falls_back_to_idle(self):
        self.assertEqual(step("geliyoRum").action.description, "idle")

    def test_speech_line_loses_the_word_or_is_dropped(self):
        self.assertEqual(step(line="Sana ekmek getiriRm hemen.").social.conversation_line,
                         "Sana ekmek hemen.")
        self.assertIsNone(step(line="geliyoRum").social.conversation_line)

    def test_visitor_reply_loses_the_word(self):
        self.assertEqual(step(reply="Merhaba gelsinE dostum").visitor_reply, "Merhaba dostum")

    def test_clean_text_is_untouched(self):
        for text in ("Hasan'ın fırınında TDK'lı biri iPhone'a bakıyor", "Çınarlı Meydanı'nda ÇAY içiyor",
                     "Ağaçlı Köy'e gidiyor, Ankara'dan geldi"):
            r = step(text, line=text)
            self.assertEqual(r.action.description, text)
            self.assertEqual(r.social.conversation_line, text)
            self.assertEqual(r.coercions, [])


if __name__ == "__main__":
    unittest.main()
