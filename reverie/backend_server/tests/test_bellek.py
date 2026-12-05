"""WP22: residents remember meaningfully. Memory contract fields (source, certainty) survive
save/load, poignancy comes from the situation, recall.pick weighs closeness in time x poignancy
x relevance to the cues, the local memory block and the Claude step prompt use it, and the
diary trace carries the days before yesterday. No model calls."""

import datetime
import json
import os
import tempfile
import unittest
from types import SimpleNamespace as N

from persona import diary, places, recall
from persona.cognitive_modules import perceive
from persona.memory_structures.associative_memory import AssociativeMemory
from persona.prompt_template import claude_structure as cs
from persona.prompt_template import local_prompt as lp
from tests.test_llm_local_prompt import persona as lp_persona
from tests.test_persona import make_persona

NOW = datetime.datetime(2023, 2, 13, 14, 30)
ME = "Aylin Demir"
HASAN = "Hasan Yıldız"


def ago(days, hour=12):
    return datetime.datetime(2023, 2, 13, hour, 0) - datetime.timedelta(days=days)


def new_memory(tmp):
    os.makedirs(tmp, exist_ok=True)
    with open(f"{tmp}/nodes.json", "w") as f:
        json.dump({}, f)
    with open(f"{tmp}/kw_strength.json", "w") as f:
        json.dump({"kw_strength_event": {}, "kw_strength_thought": {}}, f)
    return AssociativeMemory(tmp)


def event(mem, when, desc, poignancy=5, s=ME, o="x", **kw):
    return mem.add_event(when, None, s, "is", o, desc, {s.lower(), o.lower()}, poignancy, desc,
                         [], **kw)


def chat(mem, when, who, lines, poignancy=6):
    return mem.add_chat(when, None, ME, "chat with", who, f"Conversation with {who} "
                        f"({len(lines)} exchanges)", {who.lower(), "chat"}, poignancy,
                        "d", lines)


def resident(mem, **scratch):
    base = dict(name=ME, curr_time=NOW, act_address="world:Çınar Fırın:tezgah:kasa",
                money_ledger=[], daily_req=[], chatting_with=None, player_talk=[],
                player_heard=[], player_inbox=[], town_news=[])
    base.update(scratch)
    return N(name=ME, scratch=N(**base), a_mem=mem)


class Tmp(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = t.name
        self.mem = new_memory(f"{self.tmp}/m")


class ContractFieldsTest(Tmp):
    def test_fields_survive_save_and_load(self):
        event(self.mem, ago(1), "fırın kapandı", source="Hasan", certainty=0.4)
        event(self.mem, ago(1), "ekmek pişti")
        self.mem.save(f"{self.tmp}/m")
        loaded = AssociativeMemory(f"{self.tmp}/m")
        by = {n.description: n for n in loaded.id_to_node.values()}
        self.assertEqual((by["fırın kapandı"].source, by["fırın kapandı"].certainty),
                         ("Hasan", 0.4))
        self.assertEqual((by["ekmek pişti"].source, by["ekmek pişti"].certainty), (None, 1.0))

    def test_thought_and_chat_take_the_fields_too(self):
        t = self.mem.add_thought(ago(1), None, ME, "is", "x", "bir fikir", {"fikir"}, 4, "d",
                                 [], source="Ziyaretçi", certainty=0.7)
        c = self.mem.add_chat(ago(1), None, ME, "chat with", HASAN, "d", {"d"}, 4, "d", [],
                              source=HASAN)
        self.assertEqual((t.source, t.certainty, c.source, c.certainty),
                         ("Ziyaretçi", 0.7, HASAN, 1.0))

    def test_old_file_without_the_fields_loads(self):
        event(self.mem, ago(1), "eski kayıt")
        self.mem.save(f"{self.tmp}/m")
        path = f"{self.tmp}/m/nodes.json"
        with open(path) as f:
            data = json.load(f)
        for node in data.values():
            del node["source"], node["certainty"]
        with open(path, "w") as f:
            json.dump(data, f)
        node = AssociativeMemory(f"{self.tmp}/m").id_to_node["node_1"]
        self.assertEqual((node.source, node.certainty), (None, 1.0))


class PoignancyTest(unittest.TestCase):
    def score(self, desc, s="the Ville:Bakery:kitchen:oven", o="oven", ledger=(), **scratch):
        p = resident(None, money_ledger=list(ledger), **scratch)
        return perceive.generate_poig_score(p, "event", desc, s=s, p="is", o=o)

    def test_situations_score_differently_and_idle_is_lowest(self):
        idle = self.score("oven is idle")
        thing = self.score("oven is baking")
        other = self.score("Hasan Yıldız is waiting", s=HASAN, o="bench")
        toward_me = self.score("Hasan Yıldız is greeting Aylin Demir", s=HASAN, o=ME)
        paid = self.score("Hasan Yıldız is paying", s=HASAN, o="counter",
                          ledger=[(NOW, "150 TL ödedi")])
        visitor = self.score("Ziyaretçi is knocking", s="Ziyaretçi", o="door",
                             player_heard=[["Ziyaretçi", "Merhaba"]])
        scores = [idle, thing, other, toward_me, paid, visitor]
        self.assertTrue(all(1 <= x <= 10 for x in scores))
        self.assertNotEqual(set(scores), {5})
        self.assertEqual(min(scores), idle)
        self.assertLess(idle, thing)
        self.assertLess(thing, other)
        self.assertLess(other, toward_me)
        self.assertGreater(paid, other)
        self.assertGreater(visitor, other)

    def test_strong_mood_raises_the_score(self):
        calm = resident(None)
        calm._mood_seen = ("neutral", NOW)
        upset = resident(None)
        upset._mood_seen = ("anguished", NOW)
        a = perceive.generate_poig_score(calm, "event", "oven is baking", s="w:oven", p="is", o="oven")
        b = perceive.generate_poig_score(upset, "event", "oven is baking", s="w:oven", p="is", o="oven")
        self.assertGreater(b, a)

    def test_talk_score_is_not_the_line_count(self):
        two = [[ME, "Selam"], [HASAN, "Selam"]]
        monologue = [[ME, "bir"], [ME, "iki"], [ME, "üç"], [ME, "dört"], [ME, "beş"], [ME, "altı"]]
        p = resident(None)
        score = lambda who, lines: perceive.generate_poig_score(  # noqa: E731
            p, "chat", "talk", partner=who, lines=lines)
        visitor = score("Ziyaretçi", two)
        plain = score(HASAN, two)
        self.assertGreater(visitor, plain)
        self.assertGreaterEqual(score(HASAN, two + two + two), plain)
        self.assertLess(score(HASAN, monologue), score(HASAN, two + two + two))
        self.assertTrue(1 <= plain <= 10 and 1 <= visitor <= 10)


class PickTest(Tmp):
    def test_cue_brings_the_old_talk_before_newer_unrelated_events(self):
        talk = chat(self.mem, ago(5), HASAN, [[HASAN, "Fırın için kredi lazım"], [ME, "Bakarız"]])
        for i in range(4):
            event(self.mem, ago(0, 8 + i), f"ekmek {i} tezgaha dizildi", poignancy=5)
        got = recall.pick(resident(self.mem), ["Hasan"], 3)
        self.assertIs(got[0], talk)

    def test_without_cues_poignancy_times_closeness(self):
        far = event(self.mem, ago(30), "uzak ama önemli", poignancy=9)
        mid = event(self.mem, ago(2), "yakın ve önemli", poignancy=9)
        low = event(self.mem, ago(0, 9), "bugünkü ufak şey", poignancy=5)
        self.assertEqual(recall.pick(resident(self.mem), [], 3), [mid, low, far])

    def test_yesterday_counts_almost_like_today(self):
        yesterday = event(self.mem, ago(1), "dünkü olay", poignancy=7)
        today = event(self.mem, ago(0, 9), "bugünkü olay", poignancy=7)
        scores = {n: recall.score(resident(self.mem), n, []) for n in (yesterday, today)}
        self.assertGreater(scores[yesterday] / scores[today], 0.85)

    def test_same_content_is_returned_once(self):
        event(self.mem, ago(3), "ekmek pişti", poignancy=6)
        event(self.mem, ago(2), "ekmek  pişti", poignancy=6)
        event(self.mem, ago(1), "başka bir şey", poignancy=3)
        texts = [" ".join(n.description.split()) for n in recall.pick(resident(self.mem), [], 5)]
        self.assertEqual(sorted(texts), ["başka bir şey", "ekmek pişti"])

    def test_relevant_only_drops_the_unrelated_and_idle(self):
        hit = event(self.mem, ago(4), "Hasan Yıldız sordu", s=HASAN, poignancy=6)
        event(self.mem, ago(1), "başka biri geldi", poignancy=9)
        event(self.mem, ago(1), "Hasan Yıldız is idle", s=HASAN, poignancy=9)
        self.assertEqual(recall.pick(resident(self.mem), ["Hasan Yıldız"], 5, relevant_only=True),
                         [hit])

    def test_no_memory_no_result(self):
        self.assertEqual(recall.pick(resident(self.mem), ["Hasan"], 3), [])
        self.assertEqual(recall.pick(N(a_mem=None, scratch=N(curr_time=NOW)), ["x"], 3), [])

    def test_when_phrase(self):
        self.assertEqual(recall.when_phrase(ago(0, 9), NOW), "bugün")
        self.assertEqual(recall.when_phrase(ago(1), NOW), "dün")
        self.assertEqual(recall.when_phrase(ago(3), NOW), "3 gün önce")
        self.assertEqual(recall.when_phrase(ago(8), NOW), "geçen hafta")


class MemoryBlockTest(Tmp):
    def test_partner_brings_the_old_talk_with_its_time(self):
        chat(self.mem, ago(5), HASAN, [[HASAN, "Fırın için kredi lazım"], [ME, "Bakarız"]])
        for i in range(6):
            event(self.mem, ago(0, 8 + i), f"ekmek {i} tezgaha dizildi", poignancy=5)
        p = lp_persona()
        p.a_mem = self.mem
        p.scratch.chatting_with = HASAN
        block = lp.memory_block(p)
        old = block.split("ESKİ ANILAR")[1]
        self.assertIn("Hasan", old)
        self.assertIn("5 gün önce", old)
        self.assertLessEqual(len(block), lp.MEMORY_MAX_CHARS)

    def test_block_stays_within_budget_with_many_memories(self):
        for i in range(60):
            event(self.mem, ago(i % 9 + 1, 8 + i % 10), f"olay {i} " + "uzun " * 30, poignancy=i % 10 + 1)
        p = lp_persona()
        p.a_mem = self.mem
        self.assertLessEqual(len(lp.memory_block(p)), lp.MEMORY_MAX_CHARS)
        self.assertLessEqual(len(lp.memory_block(p, 700)), 700)

    def test_previous_days_header_only_with_entries(self):
        p = lp_persona()
        p.a_mem = self.mem
        self.assertNotIn("Önceki günler", lp.memory_block(p))
        p.diary_entries = [{"date": "2023-02-10", "time": "23:00",
                            "text": "Fırın doluydu. Yoruldum."}]
        block = lp.memory_block(p)
        self.assertIn("Önceki günler", block)
        self.assertIn("Fırın doluydu.", block)
        self.assertNotIn("Yoruldum", block)


class DiaryTraceTest(unittest.TestCase):
    def entries(self, *days):
        return [{"date": f"2023-02-{d:02d}", "time": "23:00",
                 "text": f"Gün {d} ilk cümle. İkinci cümle."} for d in days]

    def test_three_days_before_yesterday(self):
        text = diary.recent_days(self.entries(7, 8, 9, 10, 11, 12), NOW)
        self.assertIn("11.02", text)
        self.assertIn("10.02", text)
        self.assertIn("Gün 9 ilk cümle.", text)
        self.assertNotIn("12.02", text)  # yesterday comes whole through diary_yesterday
        self.assertNotIn("Gün 8", text)
        self.assertNotIn("İkinci", text)
        self.assertLessEqual(len(text), 300)

    def test_long_sentences_stay_within_300(self):
        long = [{"date": f"2023-02-{d:02d}", "time": "23:00", "text": "uzun " * 200 + "."}
                for d in (9, 10, 11)]
        self.assertLessEqual(len(diary.recent_days(long, NOW)), 300)

    def test_nothing_to_show_is_empty(self):
        self.assertEqual(diary.recent_days([], NOW), "")
        self.assertEqual(diary.recent_days(self.entries(12, 13), NOW), "")
        self.assertEqual(diary.recent_days(self.entries(10), None), "")


class ClaudeStepPromptTest(Tmp):
    def setUp(self):
        super().setUp()
        from tests.test_kasaba_prompt import DATA  # the lines are for a town run (R3)
        self.addCleanup(places.set_active, None)
        places.set_active(places.Registry(DATA))

    def prompt(self, mem):
        p = make_persona(ME)
        p.a_mem = mem
        p.scratch.curr_time = NOW
        return cs.build_step_prompt(p, [], [(HASAN, "bankta oturuyor")], {"S": {"A": ["o"]}})

    def test_no_memory_is_the_old_prompt(self):
        empty = self.prompt(self.mem)
        event(self.mem, ago(3), "ilgisiz bir olay", poignancy=9)
        self.assertEqual(self.prompt(self.mem), empty)
        self.assertNotIn("Aklına geldi", empty)

    def test_old_talk_with_the_one_nearby_comes_to_mind(self):
        chat(self.mem, ago(3), HASAN, [[HASAN, "Kredi lazım"], [ME, "Bakarız"]])
        text = self.prompt(self.mem)
        mind = text.split("=== ON YOUR MIND ===")[1].split("\n=== ")[0]
        self.assertIn("Aklına geldi", mind)
        self.assertLessEqual(mind.count("Aklına geldi"), 3)

    def test_todays_memory_is_not_repeated(self):
        chat(self.mem, ago(0, 9), HASAN, [[HASAN, "Kredi lazım"], [ME, "Bakarız"]])
        self.assertNotIn("Aklına geldi", self.prompt(self.mem))


if __name__ == "__main__":
    unittest.main()
