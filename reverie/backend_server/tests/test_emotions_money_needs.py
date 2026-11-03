"""Regression tests for emotions (limbic glue), money and needs (no real Claude calls)."""

import asyncio
import datetime
import os
import tempfile
import unittest
from types import SimpleNamespace as N
from unittest import mock

from persona import emotions, money, needs
from persona.prompt_template.claude_structure import StepResponse
from tests.test_persona import make_persona

T0 = datetime.datetime(2023, 2, 13, 14, 0)  # daytime, outside limbic quiet hours


def person(name, t=T0):
    return N(scratch=N(name=name, curr_time=t, innate="kind", learned="a student",
                       temperament=None))


class FreshMinds(unittest.TestCase):
    """Each test gets its own in-memory limbic store."""

    def setUp(self):
        saved = (emotions.DB_PATH, emotions._store, emotions._minds)
        emotions.DB_PATH, emotions._store, emotions._minds = ":memory:", None, {}

        def restore():
            emotions.DB_PATH, emotions._store, emotions._minds = saved
        self.addCleanup(restore)


def praise(target):
    return {"event": "praise", "summary": "bana yardım etti", "valence": 0.9,
            "intensity": 0.9, "relevance": 0.9, "agency": "other", "target": target}


class UrgesTest(FreshMinds):
    """emotions-money-needs-1: missing a townsperson must become an urge."""

    def test_longing_for_someone_met_raises_an_urge(self):
        p = person("Maria")
        for _ in range(8):
            emotions.feel(p, [praise("Klaus")], present={"Klaus"})
        self.assertFalse(emotions.new_urges(p))
        for _ in range(4):  # days apart, checked at the same daytime hour
            p.scratch.curr_time += datetime.timedelta(days=1)
            # a day alone first wakes a general wish for company; wait for Klaus
            if emotions.new_urges(p) and any(
                    "Klaus" in line for line in emotions.urge_lines(p)):
                break
        else:
            self.fail("longing never turned into an urge")
        self.assertTrue(any("Klaus" in line for line in emotions.urge_lines(p)))

    def test_group_talk_closes_urges(self):
        p = person("Maria")
        m = emotions.mind(p)
        emotions.feel(p, [praise("Klaus")], present={"Klaus"})
        m.state.intents.append({"id": 99, "kind": "reach_out", "target": "Klaus",
                                "created": 0, "expires": 1e12, "status": "pending",
                                "urgency": 1})
        emotions.acted_on(p, ["Klaus", "Abigail"])
        self.assertNotEqual(m.intents()[0]["status"], "pending")


class AbsentTargetTest(FreshMinds):
    """emotions-money-needs-2: thinking of someone is not meeting them."""

    def test_missing_someone_is_not_contact(self):
        p = person("Maria")
        emotions.feel(p, [praise("Klaus")], present={"Klaus"})
        rel = emotions.mind(p).state.relationships["Klaus"]
        met, talks = rel["last_seen"], rel["interactions"]
        p.scratch.curr_time += datetime.timedelta(days=2)
        emotions.feel(p, [{"event": "longing", "summary": "Klaus'u özledim", "valence": -0.4,
                           "intensity": 0.6, "agency": "circumstance", "target": "Klaus"}])
        rel = emotions.mind(p).state.relationships["Klaus"]
        self.assertEqual(rel["last_seen"], met)
        self.assertEqual(rel["interactions"], talks)
        self.assertNotIn("reunion", emotions.mind(p).store.events("Maria")[-1]["effects"] or {})

    def test_place_target_is_not_a_person(self):
        """emotions-money-needs-opus-1"""
        p = person("Maria")
        emotions.feel(p, [{"event": "worry", "summary": "kafe kapanacak", "valence": -0.5,
                           "intensity": 0.5, "agency": "circumstance",
                           "target": "Hobbs Cafe"}])
        rel = emotions.mind(p).state.relationships.get("Hobbs Cafe", {})
        self.assertFalse(rel.get("is_person"))
        self.assertFalse(rel.get("reachable"))
        self.assertEqual(rel.get("last_channel", ""), "")

    def test_step_passes_who_is_present(self):
        p = make_persona("Maria")
        p.perceive = lambda maze: []
        p._build_perception_strings = lambda maze, nodes: []
        p._get_nearby_personas = lambda maze, personas, tiles: [("Klaus", ("is", "idle"), 2)]
        p._should_skip_llm_call = lambda *a: None
        p._build_accessible_locations = lambda maze: ({}, [], {}, {})
        p._process_step_response = lambda *a: (None, None, None)

        async def step(**kwargs):
            return StepResponse(continuing=True,
                                feelings=[praise("Klaus"), praise("Abigail"), praise("Ziya")])

        p.scratch.player_inbox = []
        p.scratch.player_heard = [("Ziya", "Merhaba")]
        p.unified_client = N(step=step)
        asyncio.run(p.move(None, {}, {}, p.scratch.curr_tile, p.scratch.curr_time))
        rels = emotions.mind(p).state.relationships
        self.assertTrue(rels["Klaus"]["is_person"] and rels["Klaus"]["reachable"])
        self.assertFalse(rels["Abigail"].get("reachable"))
        self.assertFalse(rels["Abigail"].get("is_person"))
        self.assertTrue(rels["Ziya"]["is_person"])  # the visitor talked to her
        self.assertFalse(rels["Ziya"].get("reachable"))  # but is not in town


class ResumeTest(FreshMinds):
    """emotions-money-needs-4: limbic.db ahead of scratch must not freeze the mood."""

    def test_state_from_the_future_is_clamped(self):
        emotions.DB_PATH = os.path.join(tempfile.mkdtemp(), "limbic.db")
        later = person("Maria", T0 + datetime.timedelta(hours=6))
        emotions.feel(later, [praise("Klaus")], present={"Klaus"})
        emotions.mood(later)
        emotions._store.close()
        emotions._store, emotions._minds = None, {}

        p = person("Maria")  # the run resumes from the last save, 6h earlier
        m = emotions.mind(p)
        self.assertLessEqual(m.state.t, T0.timestamp())
        before = {k: e["i"] for k, e in m.state.emotions.items()}
        p.scratch.curr_time += datetime.timedelta(hours=1)
        emotions.mood(p)
        self.assertTrue(before)
        self.assertTrue(any(m.state.emotions.get(k, {}).get("i", 0) < i
                            for k, i in before.items()), "emotions did not fade")


AFTERNOON = "öğleden sonra kütüphanede ders çalışıyor"
NOT_SLEEPING = ("uyuyamıyor, dönüp duruyor", "uyum sağlamaya çalışıyor")


class TurkishWordsTest(unittest.TestCase):
    """emotions-money-needs-3: stems must not match unrelated Turkish words."""

    def test_needs_ignore_lookalikes(self):
        self.assertFalse(needs._relieving("hunger", AFTERNOON))
        for text in NOT_SLEEPING:
            self.assertFalse(needs._relieving("fatigue", text), text)
        for text in ("öğle yemeği yiyor", "öğlen yemeğini yiyor", "akşam yemeği yiyor"):
            self.assertTrue(needs._relieving("hunger", text), text)
        for text in ("yatakta uyuyor", "uyumaya hazırlanıyor", "uykuya dalıyor", "sleeping"):
            self.assertTrue(needs._relieving("fatigue", text), text)

    def meal(self, description, owners):
        s = N(name="Maria", money=100.0, money_last_paid=None, act_description=description,
              act_address="the Ville:Hobbs Cafe:cafe", act_start_time=T0, living_area="w:home:bed")
        # Word recognition only: as if it was served (self-service gate: tur14a)
        with mock.patch.object(money, "may_eat", return_value=True):
            money._pay(s, description, owners)
        return s.money

    def test_money_ignores_lookalikes(self):
        owners = {"Hobbs Cafe": "Isabella"}
        money._pending_income.pop("Isabella", None)
        self.addCleanup(money._pending_income.pop, "Isabella", None)
        self.assertEqual(self.meal(AFTERNOON, owners), 100)
        self.assertEqual(self.meal("kahverengi deftere not alıyor", owners), 100)
        self.assertNotIn("Isabella", money._pending_income)
        self.assertEqual(self.meal("kahvesini içiyor", owners), 100 - money.DRINK_PRICE)
        self.assertEqual(self.meal("öğle yemeği yiyor", owners), 40)

    def test_insomnia_does_not_compact_context(self):
        p = make_persona("Maria")
        p.perceive = lambda maze: []
        p._build_perception_strings = lambda maze, nodes: []
        p._get_nearby_personas = lambda maze, personas, tiles: []
        p._should_skip_llm_call = lambda *a: None
        p._build_accessible_locations = lambda maze: ({}, [], {}, {})
        p._process_step_response = lambda *a: (None, None, None)
        compact = mock.AsyncMock()

        async def step(**kwargs):
            return StepResponse(action=N(description=NOT_SLEEPING[0]))

        p.unified_client = N(step=step, compact_for_sleep=compact)
        with mock.patch("persona.persona.emotions.feel"):
            asyncio.run(p.move(None, {}, {}, p.scratch.curr_tile, p.scratch.curr_time))
        compact.assert_not_called()


if __name__ == "__main__":
    unittest.main()
