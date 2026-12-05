"""WP21 resident diaries: one first-person Turkish entry per simulated day, written at
bedtime before the dream, retried a few times, kept across save/load, remembered the next
day. FakeLLM only: no real Claude, network or MLX call."""

import asyncio
import datetime
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from persona import diary
from persona.persona import Persona
from persona.prompt_template import claude_structure as cs
from persona.prompt_template import local_prompt
from persona.prompt_template.claude_structure import (
    ActionDecision,
    SocialDecision,
    StepResponse,
)
from tests.fakes import FakeLLM, fail
from tests.test_emotions_money_needs import FreshMinds
from tests.test_yasam_davranis import quiet_body
from tests.test_persona import make_persona
from tests.test_yasam_tur9a import Ville
from tests.test_yasam_tur9b import at
from tests.test_yasam_tur20b import MARIA, mover, move

ENTRY = ("Bugün sabah kafede Klaus ile karşılaştım ve uzun uzun konuştuk. Biraz yorgundum ama "
         "içimde bir huzur vardı. Yarın kütüphaneye gidip ödevime devam etmeyi planlıyorum.")
BED = "odasına dönüp yatağına uzanıp uykuya dalıyor"
BASE = Path(__file__).resolve().parents[3] / "environment/frontend_server/storage/base/cinarli_n16"


def sleeper(when=None):
    """Maria with a real client (the fake model sits below it), in the evening of 2023-02-13."""
    p = make_persona(MARIA, (15, 1))
    p.scratch.curr_time = when or at(22, 47)
    p.unified_client = cs.UnifiedPersonaClient(p)
    return p


def bed_step(p, when):
    """One move() whose answer is falling asleep for the night (as test_the_step_dreams)."""
    s = p.scratch
    s.temperament = {"sleep_hours": [1, 9]}
    s.act_description, s.act_address = "mutfakta atıştırmalık alıyor", "the Ville:Dorm:common room"
    s.act_start_time, s.act_duration = when - datetime.timedelta(minutes=10), 5
    p.a_mem = mock.Mock()
    mover(p, [])
    p.unified_client.step = mock.AsyncMock(return_value=StepResponse(
        continuing=False, action=ActionDecision(
            description=BED, duration_minutes=120, sector="Dorm", arena="common room",
            game_object="sofa", emoji="😴", event=(MARIA, "is", "sleeping")),
        social=SocialDecision(False, None, None)))
    return move(p, Ville(), {MARIA: p}, when)


def kinds(llm):
    return [k for _, k, _ in llm.calls]


class DiaryTestCase(FreshMinds):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(cs, "_dreams_path", lambda: None)
        patch.start()
        self.addCleanup(patch.stop)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)


class BedtimeTest(DiaryTestCase):
    def test_written_once_when_going_to_bed_and_not_again_that_night(self):
        p = sleeper()
        with FakeLLM(["Bir rüya gördüm.", ENTRY, "Rüya"]) as llm:
            llm.respond = lambda prompt, kind, schema: ENTRY if kind == "diary" else "Rüya."
            llm.replies.clear()
            asyncio.run(p._write_diary())
            asyncio.run(p._write_diary())  # sleep chosen again the same night
            p.scratch.curr_time = at(23, 40)
            asyncio.run(p._write_diary())
        self.assertEqual(kinds(llm), ["diary"])
        self.assertEqual(p.diary_entries, [{"date": "2023-02-13", "time": "22:47", "text": ENTRY}])
        self.assertFalse(p.scratch.diary_pending)

    def test_after_midnight_still_belongs_to_the_night_before(self):
        p = sleeper(at(1, 10))  # 01:10 on 2023-02-13: the night of the 12th
        with FakeLLM([ENTRY]):
            asyncio.run(p._write_diary())
        self.assertEqual(p.diary_entries[0]["date"], "2023-02-12")

    def test_diary_call_comes_before_the_dream_in_the_bedtime_step(self):
        p = sleeper()
        with FakeLLM(respond=lambda prompt, kind, schema: ENTRY if kind == "diary"
                     else "Uçan bir kedi gördüm.") as llm:
            bed_step(p, at(22, 47))
        self.assertEqual(kinds(llm), ["diary", "text"], "diary first, then the dream")
        self.assertEqual(p.diary_entries[0]["text"], ENTRY)
        self.assertEqual(p.scratch.diary_pending, None)

    def test_a_nap_writes_no_diary(self):
        p = sleeper(at(14, 0))
        s = p.scratch
        s.act_description, s.act_address = "kanepede uyuyor", "the Ville:Dorm:common room"
        s.act_start_time, s.act_duration = at(13, 50), 5
        p.a_mem = mock.Mock()
        mover(p, [])
        p.unified_client.step = mock.AsyncMock(return_value=StepResponse(
            continuing=False, action=ActionDecision(
                description="kanepede kısa bir şekerleme yapıyor", duration_minutes=20,
                sector="Dorm", arena="common room", game_object="sofa", emoji="😴",
                event=(MARIA, "is", "napping")), social=SocialDecision(False, None, None)))
        with FakeLLM(respond=lambda prompt, kind, schema: ENTRY) as llm:
            move(p, Ville(), {MARIA: p}, at(14, 0))
        self.assertEqual(llm.calls, [])
        self.assertEqual(p._entries(), [])


class RetryTest(DiaryTestCase):
    def test_failed_call_is_retried_and_three_failures_leave_the_code_built_line(self):
        p = sleeper()
        with FakeLLM([fail("timeout"), fail("api"), "{}"]) as llm:
            asyncio.run(p._write_diary())
            self.assertEqual(p.scratch.diary_pending, {"night": "2023-02-13", "tries": 1})
            self.assertEqual(p.diary_entries, [])
            asyncio.run(p._write_diary(bedtime=False))
            self.assertEqual(p.scratch.diary_pending["tries"], 2)
            asyncio.run(p._write_diary(bedtime=False))  # JSON answer: unusable, third try
        self.assertEqual(kinds(llm), ["diary"] * 3)
        self.assertEqual(p.diary_entries[0]["text"], diary.FALLBACK)
        self.assertFalse(p.scratch.diary_pending)

    def test_a_good_answer_on_the_second_try_ends_it(self):
        p = sleeper()
        with FakeLLM([fail("timeout"), ENTRY]) as llm:
            asyncio.run(p._write_diary())
            asyncio.run(p._write_diary(bedtime=False))
            asyncio.run(p._write_diary(bedtime=False))  # nothing owed any more: no call
        self.assertEqual(len(llm.calls), 2)
        self.assertEqual(p.diary_entries[0]["text"], ENTRY)
        self.assertFalse(p.scratch.diary_pending)

    def test_the_next_step_of_a_move_retries(self):
        p = sleeper(at(23, 0))
        p.scratch.diary_pending = {"night": "2023-02-13", "tries": 1}
        s = p.scratch
        s.act_description, s.act_address = "uyuyor", "the Ville:Dorm:common room"
        s.act_start_time, s.act_duration = at(22, 50), 120
        p.a_mem = mock.Mock()
        mover(p, [])
        p.unified_client.step = mock.AsyncMock(side_effect=AssertionError("step asked"))
        p._should_skip_llm_call = lambda *a: ("uyuyor", "😴", "uyuyor")
        with FakeLLM([ENTRY]) as llm:
            move(p, Ville(), {MARIA: p}, at(23, 0, ))
        self.assertEqual(kinds(llm), ["diary"])
        self.assertEqual(p.diary_entries[0]["text"], ENTRY)
        self.assertFalse(p.scratch.diary_pending)

    def test_a_night_left_owing_gets_its_line_at_the_next_bedtime(self):
        p = sleeper(at(22, 47) + datetime.timedelta(days=1))
        p.scratch.diary_pending = {"night": "2023-02-13", "tries": 2}
        with FakeLLM([ENTRY]) as llm:
            asyncio.run(p._write_diary())
        self.assertEqual([(e["date"], e["text"]) for e in p.diary_entries],
                         [("2023-02-13", diary.FALLBACK), ("2023-02-14", ENTRY)])
        self.assertEqual(len(llm.calls), 1)

    def test_a_retry_past_the_night_asks_nothing(self):
        p = sleeper(at(13, 0) + datetime.timedelta(days=1))
        p.scratch.diary_pending = {"night": "2023-02-13", "tries": 1}
        with FakeLLM([]) as llm:
            asyncio.run(p._write_diary(bedtime=False))
        self.assertEqual(llm.calls, [])
        self.assertEqual(p.diary_entries[0]["text"], diary.FALLBACK)
        self.assertFalse(p.scratch.diary_pending)


class UnusableAnswerTest(unittest.TestCase):
    PROMPT = "Gün bitti, yatmak üzeresin. Bugün için günlüğüne yaz." * 3

    def test_rejected(self):
        for raw in ("", "   ", None, '{"text": "Bugün çok güzeldi"}', '["Bugün", "dün"]',
                    "```\nBugün kafeye gittim ve çok eğlendim.\n```",
                    "Today I went to the cafe and talked with Klaus. I felt good and I was tired.",
                    self.PROMPT, "Gün bitti, yatmak üzeresin. Bugün için günlüğüne yaz."):
            self.assertIsNone(diary.usable(raw, self.PROMPT), repr(raw))

    def test_turkish_prose_is_kept_as_plain_text(self):
        got = diary.usable("**Bugün** <b>kafede</b> çok güzel bir gün geçirdim ve sonra eve döndüm.",
                           self.PROMPT)
        self.assertEqual(got, "Bugün kafede çok güzel bir gün geçirdim ve sonra eve döndüm.")

    def test_text_is_capped_at_900(self):
        got = diary.usable("Bugün bir gün geçirdim ve yarın da bir gün olacak. " * 60, self.PROMPT)
        self.assertLessEqual(len(got), diary.MAX_CHARS)
        self.assertTrue(got.endswith("…"))


class EntriesTest(unittest.TestCase):
    def test_second_write_for_a_date_replaces_the_first(self):
        entries = []
        when = at(22, 0)
        diary.add(entries, "2023-02-13", when, "ilk")
        diary.add(entries, "2023-02-12", when, "önceki gün")
        diary.add(entries, "2023-02-13", at(23, 0), "ikinci")
        self.assertEqual(entries, [{"date": "2023-02-12", "time": "22:00", "text": "önceki gün"},
                                   {"date": "2023-02-13", "time": "23:00", "text": "ikinci"}])

    def test_stored_text_is_capped(self):
        entries = []
        diary.add(entries, "2023-02-13", at(22, 0), "x" * 2000)
        self.assertEqual(len(entries[0]["text"]), diary.MAX_CHARS)

    def test_prompt_is_turkish_first_person_and_from_saved_state(self):
        p = make_persona(MARIA, (15, 1))
        p.scratch.curr_time = at(22, 0)
        p._day_feelings = [(at(10, 0), "Klaus bana yardım etti")]
        p.scratch.player_talk = [["Ziyaretçi", "Merhaba Maria"], [MARIA, "Hoş geldin"]]
        prompt = diary.build_diary_prompt(p)
        for text in ("birinci tekil", "Türkçe", "4-7 cümle", "yarın", "JSON",
                     "Klaus bana yardım etti", "Merhaba Maria"):
            self.assertIn(text, prompt)


class PersistenceTest(DiaryTestCase):
    def folder(self, with_diary=None):
        src = BASE / "personas" / "Burak Yıldırım"
        dst = Path(self.tmp) / "Burak Yıldırım"
        shutil.copytree(src, dst)
        (dst / "bootstrap_memory" / "diary.json").unlink(missing_ok=True)
        if with_diary is not None:
            (dst / "bootstrap_memory" / "diary.json").write_text(json.dumps(with_diary))
        return str(dst)

    def test_save_then_load_keeps_the_entries(self):
        p = Persona("Burak Yıldırım", self.folder())
        diary.add(p.diary_entries, "2023-02-13", at(22, 0), ENTRY)
        out = Path(self.tmp) / "saved"
        (out / "associative_memory").mkdir(parents=True)
        p.save(str(out))
        self.assertEqual(json.loads((out / "diary.json").read_text()),
                         [{"date": "2023-02-13", "time": "22:00", "text": ENTRY}])
        shutil.copytree(out, Path(self.tmp) / "again" / "bootstrap_memory")
        q = Persona("Burak Yıldırım", str(Path(self.tmp) / "again"))
        self.assertEqual(q.diary_entries, p.diary_entries)

    def test_an_old_save_without_diary_json_loads_an_empty_diary(self):
        p = Persona("Burak Yıldırım", self.folder())
        self.assertEqual(p.diary_entries, [])
        self.assertEqual(p.scratch.diary_yesterday, "")

    def test_a_broken_diary_file_is_an_empty_diary(self):
        path = Path(self.tmp) / "diary.json"
        path.write_text("{not json")
        self.assertEqual(diary.load(str(path)), [])
        path.write_text(json.dumps([{"date": 1}, "x"]))
        self.assertEqual(diary.load(str(path)), [])

    def test_loading_derives_yesterday_from_the_saved_clock(self):
        entries = [{"date": "2023-02-12", "time": "22:00", "text": "dün"}]
        p = Persona("Burak Yıldırım", self.folder(entries))
        p.scratch.curr_time = at(9, 0)  # 2023-02-13
        self.assertEqual(diary.yesterday_text(p.diary_entries, p.scratch.curr_time), "dün")


class RecallTest(DiaryTestCase):
    ENTRIES = [
        {"date": "2023-02-12", "time": "22:00", "text": "ESKİ günlük metni"},
        {"date": "2023-02-13", "time": "22:30", "text": "DÜN " + "uzun " * 200},
        {"date": "2023-02-14", "time": "22:40", "text": "BUGÜN günlük metni"},
    ]

    def test_yesterdays_entry_is_remembered_on_the_new_day_only(self):
        p = make_persona(MARIA, (15, 1))
        p.diary_entries = [dict(e) for e in self.ENTRIES]
        p.scratch.curr_time = at(23, 50)
        s = p.scratch
        s.act_description, s.act_address = "okuyor", "the Ville:Dorm:common room"
        s.act_start_time, s.act_duration = at(23, 40), 5
        p.a_mem = mock.Mock()
        mover(p, [])
        p.unified_client = mock.Mock(
            plan_day=mock.AsyncMock(return_value=mock.Mock(parse_errors=["x"], daily_goals=[])),
            step=mock.AsyncMock(return_value=StepResponse(
                continuing=True, action=None, social=SocialDecision(False, None, None))),
            compact_for_sleep=mock.AsyncMock())
        midnight = at(0, 5) + datetime.timedelta(days=1)  # 2023-02-14: a new day
        with quiet_body(), mock.patch("persona.persona.emotions.feel"), \
                mock.patch("persona.persona.cli"):
            asyncio.run(p.move(Ville(), {MARIA: p}, {}, p.scratch.curr_tile, midnight))
        yesterday = p.scratch.diary_yesterday
        self.assertTrue(yesterday.startswith("DÜN "))
        self.assertLessEqual(len(yesterday), diary.YESTERDAY_CHARS)
        block = local_prompt.memory_block(p, diary_line=yesterday)
        self.assertIn("DÜNKÜ GÜNLÜĞÜN\nDÜN ", block)
        self.assertNotIn("BUGÜN günlük", block)
        self.assertNotIn("ESKİ ANILAR", block)
        self.assertIn("Önceki günler", block)  # WP22: older days leave a one-sentence trail

    def test_no_entry_for_yesterday_is_empty(self):
        self.assertEqual(diary.yesterday_text(self.ENTRIES[:1], at(9, 0) + datetime.timedelta(days=5)), "")
        self.assertEqual(diary.yesterday_text([], at(9, 0)), "")
        self.assertEqual(diary.yesterday_text(self.ENTRIES, None), "")


if __name__ == "__main__":
    unittest.main()
