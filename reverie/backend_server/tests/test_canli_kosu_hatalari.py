"""Live run of 2026-12-06 (Qwen 9B local, 6 residents, x5): what it showed, fixed. No real
model calls."""

import datetime
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from types import SimpleNamespace

from persona import needs, soul, visitor
from persona.prompt_template import claude_structure as cs
from tests.test_dunya import WorldCase
from tests.test_yasam_tur9a import MARIA
from tests.test_yasam_tur9b import at
from tests.test_yasam_tur14b import Town, resident
from tests.test_yasam_tur30b import MARIA_BED, client, run_move, stub_world
from persona.prompt_template.claude_structure import StepResponse


class FirstNightIsSleepTest(Town):
    """#3: at 05:01 of a new run Cemal stood "düşünceli duruyor" (no action yet) while his day
    plan was asked: is_asleep said no, a phone message was "görüldü" at once and the lights
    and the voice read him awake. In bed at night he is asleep from the first step on."""

    def test_asleep_while_the_first_plan_call_is_out(self):
        maria = resident(MARIA, MARIA_BED, at(5, 0), tile=(125, 54))
        s = maria.scratch
        s.curr_time = None  # a new run: the first day
        s.act_description = s.act_address = s.act_start_time = s.act_duration = None
        s.living_area = "the Ville:Dorm for Oak Hill College:Maria Lopez's room"
        seen = []

        async def plan(new_day, first_try=True):
            seen.append((s.act_description, needs.is_asleep(s)))
        maria._handle_new_day = plan
        stub_world(maria)
        calls = client(maria, StepResponse(continuing=True))
        with mock.patch.object(needs, "update"):
            run_move(maria, {MARIA: maria}, at(5, 0) + datetime.timedelta(seconds=10), skip=False)
        self.assertEqual(seen, [("yatakta uyuyor", True)])
        self.assertEqual(calls, [])
        self.assertTrue(needs.is_asleep(s))


# Halime's replies to the stranger in the live run (c2.jsonl), in order
HALIME = "Halime Korkmaz"
HALIME_REPLIES = [
    "Yahşı geldiniz, yeni olduğun için şaşırmıyorum. Kader sizi buraya getirmiş, siz de buraya "
    "yeni bir nefes getirmişsiniz.",
    "Adınız Deniz ise, bu da sizin için bir kaderdir. Kasabanın bir parçası olursunuz, huzurla "
    "karşılayın.",
    "Evet, hatırlıyorum. Deniz... Siz, bu soğuk hava ve bu yeni hayatınızla, benim için bir rüya "
    "gibi göründünüz.",
]


def stranger_scratch(age=72, temper="kaderci", **kw):
    base = dict(name=HALIME, age=age, soul_parts={"bilinmeyene": temper}, player_channel=visitor.BODY,
                player_heard=[[visitor.VISITOR, "Merhaba"]], player_talk=[], visitor_name="Deniz",
                visitor_name_from=None, voice_count=0)
    return SimpleNamespace(**{**base, **kw})


class StrangerWordsTest(unittest.TestCase):
    """#5: the phone's state, one address, a repeated word named, a concrete unseen voice."""

    def test_a_read_message_is_named_read(self):
        s = stranger_scratch(player_channel=visitor.PHONE)
        self.assertIn("telefonunu açıp mesajı okudun, gönderen de okuduğunu görüyor",
                      visitor.situation(s))

    def test_one_address_by_age_and_temper_warmed_by_a_whole_talk(self):
        self.assertEqual(soul.stranger_form(stranger_scratch(72, "kaderci")), "siz")
        self.assertEqual(soul.stranger_form(stranger_scratch(34, "şüpheci")), "siz")
        self.assertEqual(soul.stranger_form(stranger_scratch(20, "meraklı")), "sen")
        self.assertEqual(soul.stranger_form(stranger_scratch(None, "meraklı")), "siz")
        self.assertIn('You address someone you do not know as "siz"', soul.core_line(stranger_scratch()))
        s = stranger_scratch()
        self.assertIn('Ona "siz" diye hitap ediyorsun.', visitor.situation(s))
        s.visitor_name = "Deniz"
        s.player_talk = [[visitor.VISITOR, "a"], [HALIME, "b"], [visitor.VISITOR, "c"], [HALIME, "d"]]
        self.assertEqual(visitor.address_form(s), "sen")  # name told, a whole talk: warmed
        self.assertEqual(visitor.address_form(stranger_scratch(34, "şüpheci", visitor_name="Deniz",
                                                                player_talk=s.player_talk)), "siz")

    def test_a_word_in_two_of_her_last_three_replies_is_named(self):
        s = stranger_scratch(player_talk=[[visitor.VISITOR, "x"], [HALIME, HALIME_REPLIES[0]],
                                          [visitor.VISITOR, "y"], [HALIME, HALIME_REPLIES[1]]])
        with mock.patch.dict(cs._town, {}, clear=True):
            note = cs._visitor_repeat_note(s)
        self.assertEqual(note, '(Ona son 2 sözünde "kader" sözünü 2 kez kullandın.)')
        self.assertIn(note, visitor.block(s, note))
        s.player_talk = [[HALIME, HALIME_REPLIES[2]], [visitor.VISITOR, "y"], [HALIME, HALIME_REPLIES[1]]]
        with mock.patch.dict(cs._town, {}, clear=True):
            self.assertEqual(cs._visitor_repeat_note(s), "")

    def test_the_unseen_voice_says_where_who_is_near_and_how_often(self):
        s = stranger_scratch(player_channel=visitor.VOICE, voice_count=1,
                             voice_scene={"where": "Kıraathane", "near": []})
        text = visitor.situation(s)
        self.assertIn("Şu an Kıraathane'de bulunuyorsun. Etrafında kimse yok.", text)
        self.assertIn("kaynağını göremediğin bir ses duydun", text)
        self.assertIn("Bu sesi ilk kez duyuyorsun.", text)
        s.voice_count, s.voice_scene = 3, {"where": None, "near": ["Hasan"]}
        text = visitor.situation(s)
        self.assertIn("Yanında Hasan var ama onlar bir şey duymuş gibi değil.", text)
        self.assertIn("Bu sesi daha önce de duydun; bu 3. kez.", text)


class MoveFeedLineTest(unittest.TestCase):
    """#6: the server sends a "move" feed item; the page had no line for it (FEED_LINES), so
    the owner's carrying a resident never showed in Akış. outside_script run by node."""

    def test_a_move_shows_as_carried_to_the_place(self):
        from tests.test_outside_page import ShowScriptRunTest, render
        node = shutil.which("node")
        if not node:
            self.skipTest("node yok")
        driver = ShowScriptRunTest.DRIVER.replace(
            "createTextNode: () => new El(\"text\"),",
            "createTextNode: t => { const e = new El(\"text\"); e.textContent = t; return e; },")
        driver = driver.replace("let feed = { run: \"r\", items: [],", "let feed = { run: \"r\", items: ["
                                "{ n: 1, type: \"move\", name: \"Buse Yıldırım\", x: 124, y: 45, place_to: \"Öğrenci Yurdu'na\", t: \"2026-12-07T07:35:00\" },"
                                "{ n: 2, type: \"move\", name: \"Recep Şen\", x: 3, y: 4, t: \"2026-12-07T07:36:00\" }],")
        driver = driver.replace("console.log(JSON.stringify(out));", "out.rows = byId(\"player-log\").children.map("
                                "r => r.children.map(c => c.children.length ? c.children.map(x => x.textContent).join(\"\") : c.textContent));"
                                " out.names = byId(\"player-log\").children.map(r => r.dataset.name);"
                                " console.log(JSON.stringify(out));")
        self.assertIn("Öğrenci Yurdu'na", driver)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "page.html").write_text(render("outside_script.html"), encoding="utf-8")
            (Path(tmp) / "driver.js").write_text(driver, encoding="utf-8")
            done = subprocess.run([node, "driver.js", "page.html"], cwd=tmp, capture_output=True,
                                  text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(got["rows"], [["🧑", "07:35", "Ziyaretçi: Buse Yıldırım, Öğrenci Yurdu'na taşındı"],
                                       ["🧑", "07:36", "Ziyaretçi: Recep Şen taşındı (3, 4)"]])
        self.assertEqual(got["names"], ["Buse Yıldırım", "Recep Şen"])  # a click selects them


class PowerCutInTheWorldTest(WorldCase):
    """#6: a power cut could not be sampled live; world.power is False in the step's world and
    in the steps already made and not yet shown (reverie._apply_owner)."""

    def test_a_power_cut_is_false_in_the_world_and_the_queued_steps(self):
        self.server._get_desk = lambda: self.desk
        self.server._pending_movements = [{"persona": {}, "meta": {"world": self.desk.public_world()}}]
        self.assertIs(self.server._pending_movements[0]["meta"]["world"]["power"], True)
        self.assertTrue(self.desk.submit({"type": "power", "on": False})[0])
        self.server._apply_owner(self.desk)
        self.assertIs(self.desk.public_world()["power"], False)
        self.assertIs(self.server._pending_movements[0]["meta"]["world"]["power"], False)
        self.assertEqual(json.loads(json.dumps(self.desk.public_world()))["power"], False)


if __name__ == "__main__":
    unittest.main()
