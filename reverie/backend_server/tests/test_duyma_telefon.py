"""Hearing range: the owner's spoken line reaches only a resident their body stands beside
(no more unseen voice), and a resident speaking to someone out of earshot walks over or, by
what they are doing (on shift) or how far the other is, phones them. No model call."""

import datetime
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import reverie
from persona import emotions
from persona import persona as persona_mod
from persona.prompt_template import claude_structure as cs
from persona.prompt_template import local_prompt
from persona.prompt_template.claude_structure import StepResponse
from tests.test_emotions_money_needs import FreshMinds
from tests.test_persona import T0, Grid, make_persona
from tests.test_ruh_ziyaretci import StrangerCase
from tests.test_yasam_tur2 import server_with
from tests.test_yasam_tur4 import Rooms

MARIA, KLAUS = "Maria Lopez", "Klaus Mueller"
WALLED = {(1, 1): "woman's bathroom", (3, 1): "Klaus Mueller's room"}


class BigGrid(Grid):
    """An open 40x40 grid: far enough for a call."""

    def __init__(self):
        super().__init__(set())
        self.collision_maze = [["0"] * 40 for _ in range(40)]


def greet(target, line="Selam, müsait misin?"):
    return StepResponse(action=cs.ActionDecision("tezgâhı siliyor", 10, "cafe", "kitchen",
                                                 "coffee machine", "🧽", (MARIA, "is", "x")),
                        social=cs.SocialDecision(True, target, line))


def on_shift(yes=True):
    window = [(T0 - datetime.timedelta(hours=1), T0 + datetime.timedelta(hours=1), "cafe")]
    return mock.patch.object(persona_mod.heart, "shifts_today", return_value=window if yes else [])


class VisitorHearingTest(StrangerCase):
    def test_no_body_no_word(self):
        reply = self.do(type="say", name="A", text="Merhaba")
        self.assertFalse(reply[0])
        self.assertEqual(reply[1], "Kasabada değilsin; seni duymaz. Kasabaya gir ya da Telefon'dan yaz.")
        self.assertEqual(self.desk.queued("say", "A"), 0)
        self.assertEqual(self.a.scratch.player_inbox, [])

    def test_far_body_no_word(self):
        self.do(type="enter")  # at the town's edge, far from A
        self.assertNotIn("A", self.desk.visitor["near"])
        reply = self.do(type="say", name="A", text="Merhaba")
        self.assertFalse(reply[0])
        self.assertEqual(reply[1], "A uzakta; seni duymaz. Yanına yürü ya da Telefon'dan yaz.")
        self.assertEqual(self.a.scratch.player_inbox, [])
        self.assertFalse([i for i in self.desk.feed_after(0) if i["type"] == "say"])

    def test_walked_off_before_the_line_lands(self):
        self.do(type="enter")
        self.do(type="walk", x=self.here[0], y=self.here[1] - 1)
        reply = self.desk.submit({"type": "say", "name": "A", "text": "Bir dakika!"})
        self.assertTrue(reply[0], reply[1])
        self.server.personas_tile["A"] = (self.here[0] + 30, self.here[1])  # walked away
        self.step()
        self.assertEqual(self.a.scratch.player_inbox, [])
        self.assertFalse(self.feed("say"))
        gone = self.feed("say_unheard")
        self.assertEqual([(i["name"], i["text"]) for i in gone], [("A", "Bir dakika!")])


class ResidentCallTest(FreshMinds):
    def test_on_shift_calls_the_one_in_another_room_and_the_line_lands(self):
        maria, klaus = make_persona(MARIA, (1, 1)), make_persona(KLAUS, (3, 1))
        personas = {MARIA: maria, KLAUS: klaus}
        maria.a_mem = klaus.a_mem = mock.Mock()
        with on_shift(), mock.patch("persona.persona.cli"):
            maria._process_step_response(greet(KLAUS), Rooms(WALLED), personas,
                                         [(KLAUS, ("is", "x"), 2)])
        s = maria.scratch
        self.assertEqual(s.chatting_with, KLAUS)
        self.assertEqual(s.chat[-1][:2], [MARIA, "Selam, müsait misin?"])
        self.assertEqual(maria._phone_with, KLAUS)
        self.assertEqual(s.act_description, "Klaus'u telefonla arıyor")
        self.assertEqual(s.act_pronunciatio, "📱")
        self.assertEqual(s.planned_path, [])  # no walk
        server = server_with(maria, klaus)
        server.maze = Rooms(WALLED)
        with mock.patch.object(reverie.cli, "print_info"), \
                mock.patch.object(reverie.cli, "print_warning"):
            server._synchronize_conversations()
        self.assertEqual(klaus.scratch.chatting_with, MARIA)
        self.assertIn([MARIA, "Selam, müsait misin?"], [list(line[:2]) for line in klaus.scratch.chat])
        self.assertEqual(klaus._phone_with, MARIA)
        self.assertNotIn("seni duymadı", " ".join(getattr(maria, "_notes", None) or []))

    def test_the_answer_goes_back_by_phone(self):
        maria, klaus = make_persona(MARIA, (1, 1)), make_persona(KLAUS, (3, 1))
        personas = {MARIA: maria, KLAUS: klaus}
        klaus.a_mem = mock.Mock()
        klaus.scratch.chatting_with, klaus.scratch.chat = MARIA, [[MARIA, "Selam", KLAUS]]
        klaus._phone_with = MARIA
        reply = StepResponse(action=cs.ActionDecision("odada oturuyor", 10, "dorm", "x", "y",
                                                      "🪑", (KLAUS, "is", "x")),
                             social=cs.SocialDecision(True, MARIA, "Buyur Maria."))
        with on_shift(False), mock.patch("persona.persona.cli"):
            klaus._process_step_response(reply, Rooms(WALLED), personas, [])
        self.assertEqual(klaus.scratch.chatting_with, MARIA)
        self.assertEqual(klaus.scratch.chat[-1][:2], [KLAUS, "Buyur Maria."])
        self.assertEqual(klaus.scratch.act_description, "Maria ile telefonda konuşuyor")
        self.assertIsNone(getattr(klaus, "_approaching", None))

    def test_far_away_is_called_off_shift_too(self):
        maria, klaus = make_persona(MARIA, (1, 1)), make_persona(KLAUS, (35, 30))
        personas = {MARIA: maria, KLAUS: klaus}
        maria.a_mem = mock.Mock()
        with on_shift(False), mock.patch("persona.persona.cli"):
            maria._process_step_response(greet(KLAUS), BigGrid(), personas, [])
        self.assertEqual(maria._phone_with, KLAUS)
        self.assertEqual(maria.scratch.chatting_with, KLAUS)

    def test_off_shift_walks_over_to_the_one_nearby(self):
        maria, klaus = make_persona(MARIA, (1, 1)), make_persona(KLAUS, (3, 1))
        personas = {MARIA: maria, KLAUS: klaus}
        maria.a_mem = mock.Mock()
        with on_shift(False), mock.patch("persona.persona.cli"):
            maria._process_step_response(greet(KLAUS), Rooms(WALLED), personas,
                                         [(KLAUS, ("is", "x"), 2)])
        self.assertIsNone(getattr(maria, "_phone_with", None))
        self.assertIsNone(maria.scratch.chatting_with)
        self.assertEqual(maria._approaching, KLAUS)
        self.assertTrue(maria.scratch.planned_path)

    def test_a_sleeper_does_not_pick_up(self):
        maria, klaus = make_persona(MARIA, (1, 1)), make_persona(KLAUS, (3, 1))
        klaus.scratch.act_description = "yatakta uyuyor"
        personas = {MARIA: maria, KLAUS: klaus}
        maria.a_mem = mock.Mock()
        with on_shift(), mock.patch("persona.persona.cli"):
            maria._process_step_response(greet(KLAUS), Rooms(WALLED), personas,
                                         [(KLAUS, ("is", "x"), 2)])
        self.assertIsNone(maria.scratch.chatting_with)
        self.assertIsNone(getattr(maria, "_phone_with", None))
        self.assertIn("Klaus telefonu açmadı.", maria._notes)
        self.assertIsNone(getattr(maria, "_approaching", None))  # no walk over either

    def test_one_in_another_talk_does_not_pick_up(self):
        maria, klaus = make_persona(MARIA, (1, 1)), make_persona(KLAUS, (3, 1))
        klaus.scratch.chatting_with = "Isabella Rodriguez"
        personas = {MARIA: maria, KLAUS: klaus}
        maria.a_mem = mock.Mock()
        with on_shift(), mock.patch("persona.persona.cli"):
            maria._process_step_response(greet(KLAUS), Rooms(WALLED), personas,
                                         [(KLAUS, ("is", "x"), 2)])
        self.assertIsNone(maria.scratch.chatting_with)
        self.assertIn("Klaus telefonu açmadı.", maria._notes)


def enum_of_target(schema):
    """The target enum of a local step schema's social field."""
    return schema["properties"]["social"]["properties"]["target"].get("enum")


def sync(server):
    with mock.patch.object(reverie.cli, "print_info"), \
            mock.patch.object(reverie.cli, "print_warning"):
        server._synchronize_conversations()


class CallEndsTest(FreshMinds):
    """Review: a callee who fell asleep mid-call still got the next line (the call could not
    be hung up), and a call's flag outlived the talk (a later face-to-face talk was a call)."""

    def call(self):
        maria, klaus = make_persona(MARIA, (1, 1)), make_persona(KLAUS, (3, 1))
        personas = {MARIA: maria, KLAUS: klaus}
        maria.a_mem = mock.Mock()
        klaus.a_mem = mock.Mock()
        with on_shift(), mock.patch("persona.persona.cli"):
            maria._process_step_response(greet(KLAUS), Rooms(WALLED), personas,
                                         [(KLAUS, ("is", "x"), 2)])
        server = server_with(maria, klaus)
        server.maze = Rooms(WALLED)
        sync(server)
        self.assertEqual((maria._phoning(), klaus._phoning()), (KLAUS, MARIA))
        return maria, klaus, personas, server

    def test_a_callee_asleep_mid_call_hears_no_more(self):
        maria, klaus, personas, server = self.call()
        klaus.scratch.act_description = "yatakta uyuyor"
        with on_shift(), mock.patch("persona.persona.cli"):
            maria._process_step_response(greet(KLAUS, "Orada mısın?"), Rooms(WALLED), personas,
                                         [(KLAUS, ("is", "x"), 2)])
        self.assertIn("Klaus telefonu açmadı.", maria._notes)
        sync(server)
        self.assertNotIn("Orada mısın?", [e[1] for e in klaus.scratch.chat or []])
        self.assertIsNone(maria.scratch.chatting_with)
        self.assertIsNone(klaus.scratch.chatting_with)
        self.assertEqual((maria._phoning(), klaus._phoning()), (None, None))

    def test_after_a_call_a_face_to_face_talk_is_no_call(self):
        maria, klaus, personas, server = self.call()
        for p in (maria, klaus):
            with mock.patch.object(reverie.cli, "print_info"):
                server._end_and_store_conversation(p, "it has gone quiet")
        self.assertEqual((getattr(maria, "_phone_with", None), getattr(klaus, "_phone_with", None)),
                         (None, None))
        maria.scratch.chatting_with, klaus.scratch.chatting_with = KLAUS, MARIA  # face to face
        self.assertEqual((maria._phoning(), klaus._phoning()), (None, None))


class FarAcquaintanceTest(FreshMinds):
    """A resident at work names someone they know who is far and out of sight: the local
    schema offers that name, and the line goes out by phone. Invented names stay out."""

    def test_at_work_calls_a_far_acquaintance(self):
        maria, klaus = make_persona(MARIA, (1, 1)), make_persona(KLAUS, (35, 30))
        maria.scratch.soul_parts = {"insanlar": {KLAUS: "Eski komşum.", "Hayali Kişi": "Yok."}}
        maria.a_mem = mock.Mock()
        personas = {MARIA: maria, KLAUS: klaus}
        with mock.patch.dict(cs._town, personas, clear=True):
            names = cs._talk_names(maria, [])
            self.assertEqual(names, [KLAUS])  # not "Hayali Kişi": nobody of that name lives here
            self.assertIn(KLAUS, enum_of_target(local_prompt.step_schema([], names)))
        with on_shift(), mock.patch("persona.persona.cli"):
            maria._process_step_response(greet(KLAUS), BigGrid(), personas, [])
        self.assertEqual((maria._phone_with, maria.scratch.chatting_with), (KLAUS, KLAUS))
        self.assertEqual(maria.scratch.act_description, "Klaus'u telefonla arıyor")

    def test_the_nearby_come_first_and_the_list_is_short(self):
        me = make_persona(MARIA, (0, 0))
        town = {MARIA: me}
        people = {}
        for i in range(12):
            name = f"Kişi {i}"
            town[name] = make_persona(name, (20 - i, 0))
            people[name] = "tanıdık"
        me.scratch.soul_parts = {"insanlar": people}
        with mock.patch.dict(cs._town, town, clear=True):
            names = cs._talk_names(me, [("Kişi 11", ("is", "x"), 9)])
        self.assertEqual(names[0], "Kişi 11")  # the one in sight first
        self.assertEqual(len(names), 1 + cs.KNOWN_CALL_MAX)
        self.assertEqual(names[1:3], ["Kişi 10", "Kişi 9"])  # nearest first

    def test_the_claude_prompt_allows_a_call(self):
        p = make_persona(MARIA)
        p.scratch.act_address = "the Ville:Bakery:kitchen:oven"
        with mock.patch.multiple(cs.emotions, DB_PATH=":memory:", _store=None, _minds={}):
            text = cs.build_initial_prompt(p)
        self.assertNotIn("You can only start conversations", text)
        self.assertNotIn("you CANNOT start a conversation", text)
        self.assertIn("phone", text)


class LocalRuleTest(unittest.TestCase):
    def test_the_step_rules_name_the_phone(self):
        text = local_prompt.system_message("step")
        self.assertIn("phone", text)
        self.assertNotIn("first walk up", text)  # the town phones or walks
        self.assertLessEqual(len(text), local_prompt.RULES_MAX_CHARS)


    def test_no_customer_is_made_up(self):
        # live: "Yeni gelen peynirleri raflara dizip müşterilere tanıtır" with nobody in the shop
        for kind in local_prompt.KINDS:
            text = local_prompt.system_message(kind)
            self.assertIn("Customers and guests exist only if listed as here", text, kind)
            self.assertIn("an empty shop means you work alone", text, kind)
            self.assertLessEqual(len(text), local_prompt.RULES_MAX_CHARS, kind)


class PromptPartnerTest(unittest.TestCase):
    def test_the_caller_is_listed_as_on_the_phone(self):
        klaus = make_persona(KLAUS, (3, 1))
        klaus.scratch.chatting_with, klaus._phone_with = MARIA, MARIA
        listed = klaus._with_phone_partner([])
        self.assertEqual([n for n, *_ in listed], [MARIA])
        self.assertIn("(telefonda)", listed[0][1])
        klaus.scratch.chatting_with = None
        self.assertEqual(klaus._with_phone_partner([]), [])


ZEHRA, CEMAL = "Zehra Aydın", "Cemal Korkmaz"
CEMAL_LINE = "İyi çalışmalar Zehra Hanım, kütüphanede başarılar dilerim."


class EchoLineTest(unittest.TestCase):
    """Live run: Cemal's goodbye came back word for word from Zehra, who seemed to talk to
    herself. A copy of the other's newest line, or one's own name with a title, is not said."""

    def zehra(self):
        z = make_persona(ZEHRA)
        z.scratch.chatting_with = CEMAL
        z.scratch.chat = [[ZEHRA, "Ben kütüphaneye gidiyorum.", CEMAL], [CEMAL, CEMAL_LINE, ZEHRA]]
        return z

    def gate(self, z, line, **kw):
        social = cs.SocialDecision(True, CEMAL, line)
        with mock.patch("persona.persona.cli"):
            z._speech_gate(social, **kw)
        return social.conversation_line

    def test_the_echo_of_cemal_is_not_said(self):
        self.assertTrue(emotions.is_farewell(CEMAL_LINE))  # why the gate let it through
        self.assertIsNone(self.gate(self.zehra(), CEMAL_LINE))

    def test_on_the_goodbye_step_too(self):
        self.assertIsNone(self.gate(self.zehra(), CEMAL_LINE, only_echo=True))
        self.assertIsNone(self.gate(self.zehra(), "Zehra Hanım, size de iyi akşamlar.", only_echo=True))

    def test_her_own_name_with_a_title_is_not_said(self):
        self.assertIsNone(self.gate(self.zehra(), "Teşekkürler Zehra Hanım, sağ olun."))

    def test_a_short_greeting_may_be_answered_in_kind(self):
        z = self.zehra()
        z.scratch.chat = [[CEMAL, "Günaydın!", ZEHRA]]
        self.assertEqual(self.gate(z, "Günaydın!"), "Günaydın!")
        z.scratch.chat = [[CEMAL, "Hoşça kal", ZEHRA]]
        self.assertEqual(self.gate(z, "Hoşça kal", only_echo=True), "Hoşça kal")

    def test_a_goodbye_of_her_own_goes_through(self):
        line = "Sağ olun Cemal Bey, size de iyi çalışmalar."
        self.assertEqual(self.gate(self.zehra(), line), line)
        self.assertEqual(self.gate(self.zehra(), line, only_echo=True), line)


TEMPLATES = Path(__file__).resolve().parents[3] / "environment/frontend_server/templates/home"
SPEED_DRIVER = r"""
const vm = require("vm"), fs = require("fs");
const label = { textContent: "50x" }, note = { hidden: true, textContent: "" };
const sb = { Math, playbackSpeed: 50, tempo: 0.03, isSkipping: false, isPaused: false,
  document: { getElementById: id => (id === "speed_label" ? label : id === "tempo-note" ? note : null) } };
vm.runInNewContext(fs.readFileSync(process.argv[2], "utf8"), sb);
const out = {};
sb.showSpeed(); out.slow = label.textContent;
sb.tempo = 1; sb.showSpeed(); out.full = label.textContent;
sb.tempo = 0.03; sb.isPaused = true; sb.showSpeed(); out.paused = label.textContent;
out.labels = [sb.speedLabel(50, 0.03), sb.speedLabel(5, 0.96), sb.speedLabel(5, 0.9)];
console.log(JSON.stringify(out));
"""


class SpeedLabelTest(unittest.TestCase):
    """The speed label says the real speed while the model holds it below the chosen one."""

    def test_the_label_shows_the_real_speed(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node yok")
        js = (TEMPLATES / "main_script.html").read_text(encoding="utf-8")
        parts = []
        for name in ("speedText", "speedLabel", "showSpeed"):
            start = re.search(rf"^\tfunction {name}\(", js, re.M)
            self.assertTrue(start, name)
            parts.append(js[start.start():js.index("\n\t}\n", start.start()) + 3])
        with tempfile.TemporaryDirectory() as tmp:
            code, driver = Path(tmp) / "code.js", Path(tmp) / "driver.js"
            code.write_text("\n".join(parts), encoding="utf-8")
            driver.write_text(SPEED_DRIVER, encoding="utf-8")
            run = subprocess.run([node, str(driver), str(code)], capture_output=True, text=True,
                                 timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        got = json.loads(run.stdout)
        self.assertEqual(got["slow"], "50x (≈1,5x)")
        self.assertEqual(got["full"], "50x")
        self.assertEqual(got["paused"], "50x")
        self.assertEqual(got["labels"], ["50x (≈1,5x)", "5x", "5x (≈4,5x)"])
        self.assertIn("showSpeed();", js[js.index('getElementById("speed_slider")'):][:300])


if __name__ == "__main__":
    unittest.main()
