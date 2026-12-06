"""Wave 7a long-term goals: progress is measured by code, kept across save/load, enters a
prompt only when it matters, and a stuck goal is questioned and rarely given up. No model call."""

import datetime
import json
import os
import tempfile
import sys
import unittest
from pathlib import Path
from unittest import mock
from persona import diary, goals, persist, places
from persona.memory_structures.scratch import Scratch
from persona.prompt_template import claude_structure as cs
from tests.fakes import TownRun
from tests.test_emotions_money_needs import FreshMinds
from tests.test_kasaba_prompt import BASELINE, LOCS, baker, digest, prompts
from tests.test_persona import make_persona

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # reverie/: build_town
import build_town  # noqa: E402

BAKER, APPRENTICE = "Hasan Yılmaz", "Yusuf Korkmaz"
T0 = datetime.datetime(2026, 12, 8, 9, 0)
MONEY = {"text": "Fırın ocağını yenilemek", "kind": "money", "target": 2000}
TALK = {"text": "Yusuf'a ustalığı öğretmek", "kind": "talk", "who": APPRENTICE, "target": 3}
STAY = {"text": "Fırında ustalaşmak", "kind": "stay", "place": "Has Fırın", "target": 2}
AT_OVEN = "Çınarlı:Has Fırın:ana oda:tezgâh"


def resident(*aims, money=500, when=T0):
    p = baker()
    s = p.scratch
    s.goals, s.money, s.curr_time = list(aims), money, when
    s.on_site, s.chatting_with = True, None
    p.a_mem = mock.Mock()
    return p


def later(p, minutes=10, **fields):
    """Step the clock by `minutes`, set what the step finds, and observe."""
    s = p.scratch
    s.curr_time += datetime.timedelta(minutes=minutes)
    for k, v in fields.items():
        setattr(s, k, v)
    goals.observe(p)


def days_without_gain(p, days):
    for _ in range(days):
        later(p, minutes=24 * 60)


class SchemaTest(unittest.TestCase):
    def test_valid_keeps_only_well_formed_goals(self):
        bad = [None, "x", {}, {**MONEY, "kind": "magic"}, {**MONEY, "target": 0},
               {**MONEY, "target": True}, {**MONEY, "text": ""}, {**MONEY, "text": "x" * 200},
               {"text": "t", "kind": "talk", "target": 3}, {"text": "t", "kind": "stay", "target": 3}]
        self.assertEqual(goals.valid(bad + [MONEY, TALK, STAY]), [MONEY, TALK, STAY])
        self.assertEqual(goals.valid(None), [])
        self.assertEqual(goals.valid("goal"), [])

    def test_the_town_file_gives_every_resident_one_or_two_valid_goals(self):
        src = json.loads((Path(build_town.__file__).parent / "towns" / "cinarli.json").read_text("utf-8"))
        names = {c["name"] for c in src["cast"]}
        sectors = set(src["places"])
        for person in src["cast"]:
            given = person["goals"]
            self.assertIn(len(given), (1, 2), person["name"])
            self.assertEqual(goals.valid(given), given, person["name"])
            for g in given:
                if g["kind"] == "talk":
                    self.assertIn(g["who"], names - {person["name"]})
                if g["kind"] == "stay":
                    self.assertIn(g["place"], sectors)

    def test_smaller_sets_keep_only_goals_about_people_in_the_set(self):
        base = Path(build_town.__file__).resolve().parents[1] / "environment/frontend_server/storage/base"
        src = json.loads((Path(build_town.__file__).parent / "towns" / "cinarli.json").read_text("utf-8"))
        for base_name, members in src["sets"].items():
            for name in members:
                scratch = json.loads((base / base_name / "personas" / name / "bootstrap_memory"
                                      / "scratch.json").read_text("utf-8"))
                given = scratch.get("goals", [])
                self.assertTrue(given, f"{base_name}/{name} has no goal")
                self.assertTrue({g["who"] for g in given if "who" in g} <= set(members), name)
        rendered = build_town.render_bases("cinarli")
        for rel, text in rendered.items():
            if rel.endswith("scratch.json"):
                self.assertEqual((base / rel).read_text("utf-8"), text, rel)  # bases are regenerated

    def test_a_town_without_goals_writes_none(self):
        person = {"name": "A B", "age": 3, "innate": "", "learned": "", "learned_more": "",
                  "currently": "", "lifestyle": "", "home": "x:y", "soul": "", "temperament":
                  {"sleep_hours": [22, 6]}, "job": {}, "money": 1, "plan": "p", "errand": "e"}
        scratch = build_town._scratch(person, True, {"world": "W"})
        self.assertNotIn("goals", scratch)


class ProgressTest(unittest.TestCase):
    def test_money_progress_is_the_purse_against_the_target(self):
        p = resident(MONEY, money=500)
        goals.observe(p)
        self.assertEqual(goals.card(p), {"line": "Fırın ocağını yenilemek (500 / 2000 TL)", "percent": 25})
        later(p, money=1500)
        self.assertEqual(goals.card(p)["percent"], 75)

    def test_a_conversation_counts_once_when_it_begins(self):
        p = resident(TALK)
        goals.observe(p)
        for who in (None, APPRENTICE, APPRENTICE, APPRENTICE, "Recep Şen", None, APPRENTICE):
            later(p, chatting_with=who)
        self.assertEqual(p.scratch.goals_state["n"], 2)
        self.assertIn("Yusuf Korkmaz ile görüşme: 2/3", goals.card(p)["line"])

    def test_stay_counts_minutes_on_site_at_the_place_only(self):
        p = resident(STAY)
        goals.observe(p)
        later(p, 30, act_address=AT_OVEN, on_site=True)
        later(p, 30, act_address=AT_OVEN, on_site=False)             # still walking there
        later(p, 30, act_address="Çınarlı:Şen Bakkal:ana oda:raf", on_site=True)  # another place
        later(p, 30, act_address=AT_OVEN, on_site=True)
        self.assertEqual(p.scratch.goals_state["n"], 60)
        self.assertEqual(goals.card(p)["line"], "Fırında ustalaşmak (Has Fırın: 1/2 saat)")

    def test_a_long_gap_adds_at_most_an_hour(self):
        p = resident(STAY)
        goals.observe(p)
        later(p, 600, act_address=AT_OVEN, on_site=True)  # a skipped night or a slow model
        self.assertEqual(p.scratch.goals_state["n"], goals.MAX_ELAPSED)

    def test_reaching_a_goal_starts_the_next_and_the_resident_remembers_it(self):
        p = resident(MONEY, TALK, money=500)
        goals.observe(p)
        later(p, money=2100)
        st = p.scratch.goals_state
        self.assertEqual((st["cur"], st["n"]), (1, 0))
        self.assertEqual(st["events"][0][1:], ["done", MONEY["text"]])
        thought = p.a_mem.add_thought.call_args.kwargs
        self.assertIn(MONEY["text"], thought["description"])
        self.assertEqual(goals.card(p)["line"], "Yusuf'a ustalığı öğretmek (Yusuf Korkmaz ile görüşme: 0/3)")

    def test_the_last_goal_reached_leaves_the_resident_without_one(self):
        p = resident(MONEY, money=500)
        goals.observe(p)
        later(p, money=2500)
        self.assertIsNone(goals.card(p))
        self.assertEqual(goals.step_lines(p, {APPRENTICE}), [])
        self.assertEqual(goals.plan_line(p), "")
        later(p, 60)  # keeps working without a goal
        self.assertIn("ulaştın", goals.night_line(p))


class SaveLoadTest(unittest.TestCase):
    def test_goals_and_progress_survive_save_and_load(self):
        p = resident(TALK, MONEY)
        goals.observe(p)
        for who in (None, APPRENTICE, None, APPRENTICE):
            later(p, chatting_with=who)
        before = json.dumps(p.scratch.goals_state, default=str, sort_keys=True)
        self.assertIn("goals_state", persist.dump_state(p.scratch))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "scratch.json")
            p.scratch.save(path)
            again = Scratch(path)
        self.assertEqual(again.goals, [TALK, MONEY])
        self.assertEqual(again.goals_state["n"], 2)
        self.assertEqual(again.goals_state["seen"], p.scratch.goals_state["seen"])
        self.assertEqual(json.dumps(again.goals_state, default=str, sort_keys=True), before)
        q = make_persona(BAKER)
        q.scratch = again
        later(q, chatting_with=None)
        later(q, chatting_with=APPRENTICE)  # the count goes on from the saved one: 3 of 3
        self.assertEqual(again.goals_state["cur"], 1)
        self.assertEqual(again.goals_state["events"][-1][1:], ["done", TALK["text"]])

    def test_an_old_save_without_goals_loads_without_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "scratch.json")
            Scratch("/nonexistent").save(path)
            self.assertNotIn("goals", json.loads(Path(path).read_text()))
            old = Scratch(path)
        self.assertEqual(old.goals, [])
        self.assertIsNone(getattr(old, "goals_state", None))


class RelevanceTest(unittest.TestCase):
    def test_a_talk_goal_enters_only_when_its_person_is_here_and_not_again_soon(self):
        p = resident(TALK)
        goals.observe(p)
        self.assertEqual(goals.step_lines(p, {"Recep Şen"}), [])
        self.assertEqual(goals.step_lines(p, set()), [])
        first = goals.step_lines(p, {APPRENTICE})
        self.assertEqual(len(first), 1)
        self.assertIn(TALK["text"], first[0])
        shown = 0
        for _ in range(24):  # four hours of steps with the apprentice around
            later(p, 10)
            shown += len(goals.step_lines(p, {APPRENTICE}))
        self.assertEqual(shown, 0)
        later(p, 12 * 60)  # next day: relevant again
        self.assertEqual(len(goals.step_lines(p, {APPRENTICE})), 1)

    def test_a_stay_goal_enters_at_the_place_not_elsewhere(self):
        p = resident(STAY)
        goals.observe(p)
        later(p, act_address="Çınarlı:Şen Bakkal:ana oda:raf", on_site=True)
        self.assertEqual(goals.step_lines(p, set()), [])
        later(p, act_address=AT_OVEN, on_site=False)
        self.assertEqual(goals.step_lines(p, set()), [])
        later(p, act_address=AT_OVEN, on_site=True)
        self.assertEqual(len(goals.step_lines(p, set())), 1)
        self.assertEqual(goals.step_lines(p, set()), [])

    def test_a_money_goal_enters_after_money_moved_not_on_a_quiet_day(self):
        p = resident(MONEY, money=500)
        goals.observe(p)
        later(p, 10)
        self.assertEqual(goals.step_lines(p, set()), [])
        later(p, 10, money=520)  # small change, no event
        self.assertEqual(goals.step_lines(p, set()), [])
        later(p, 10, money=620)  # a sale
        self.assertEqual(len(goals.step_lines(p, set())), 1)
        later(p, 180)            # long after the event
        later(p, 10, money=640)
        self.assertEqual(goals.step_lines(p, set()), [])

    def test_the_step_prompt_carries_the_line_only_with_the_trigger(self):
        places.set_active(None)
        p = resident(TALK)
        goals.observe(p)
        with mock.patch.object(cs, "_get_recent_memories", return_value=""):
            alone = cs.build_step_prompt(p, [], [], LOCS)
            met = cs.build_step_prompt(p, [], [(APPRENTICE, "hamur yoğuruyor")], LOCS)
        self.assertNotIn("Uzun vadeli derdin", alone)
        self.assertIn(f"- Uzun vadeli derdin: {TALK['text']}", met)

    def test_the_day_plan_and_the_night_always_carry_it(self):
        p = resident(MONEY)
        goals.observe(p)
        plan = cs.build_day_planning_prompt(p, "Monday")
        self.assertIn("Uzun vadeli derdin: Fırın ocağını yenilemek (500 / 2000 TL).", plan)
        night = diary.build_diary_prompt(p, [])
        self.assertIn("Uzun vadeli derdin: Fırın ocağını yenilemek", night)
        self.assertIn(diary._FORMAT, night)  # the NOT / TARTI format is untouched

    def test_the_night_says_when_the_day_brought_a_gain(self):
        p = resident(MONEY, money=500)
        goals.observe(p)
        later(p, 60, money=700)
        self.assertIn("Bugün ona biraz yaklaştın.", goals.night_line(p))
        p = resident(MONEY, money=500)
        goals.observe(p)
        later(p, 60)
        self.assertNotIn("yaklaştın", goals.night_line(p))


class StandstillTest(unittest.TestCase):
    def test_a_week_without_gain_is_put_to_the_resident_at_night(self):
        p = resident(MONEY, TALK)
        goals.observe(p)
        days_without_gain(p, goals.QUESTION_DAYS - 1)
        self.assertNotIn("hâlâ istiyor musun", goals.night_line(p))
        self.assertNotIn("ilerlemiyor", goals.plan_line(p))
        days_without_gain(p, 1)
        self.assertIn(f"{goals.QUESTION_DAYS} gündür hiç ilerlemedi; hâlâ istiyor musun?",
                      goals.night_line(p))
        self.assertIn("Uzun zamandır ilerlemiyor.", goals.plan_line(p))
        self.assertEqual(p.scratch.goals_state["cur"], 0)  # asked, not dropped

    def test_a_gain_resets_the_standstill(self):
        p = resident(MONEY, money=500)
        goals.observe(p)
        days_without_gain(p, goals.QUESTION_DAYS)
        later(p, 24 * 60, money=900)   # this rollover sees the gain
        self.assertEqual(p.scratch.goals_state["stalled"], 0)

    def test_a_goal_without_gain_for_two_weeks_is_given_up_and_the_next_takes_over(self):
        p = resident(MONEY, TALK)
        goals.observe(p)
        days_without_gain(p, goals.GIVE_UP_DAYS)
        st = p.scratch.goals_state
        self.assertEqual((st["cur"], st["stalled"]), (1, 0))
        self.assertEqual(st["events"][-1][1:], ["gave_up", MONEY["text"]])
        self.assertIn("Bir hedefi bıraktın", p.a_mem.add_thought.call_args.kwargs["description"])
        self.assertIn(TALK["text"], goals.card(p)["line"])
        self.assertIn("Bir hedefi bıraktın: " + MONEY["text"], goals.night_line(p))

    def test_giving_up_is_rare_a_steady_gainer_never_does(self):
        p = resident(MONEY, money=100)
        goals.observe(p)
        for day in range(30):
            later(p, 24 * 60, money=100 + 60 * (day + 1))
        self.assertEqual(p.scratch.goals_state["cur"], 0)
        self.assertEqual(p.scratch.goals_state["stalled"], 0)


class NoGoalsTest(FreshMinds):
    def test_a_resident_without_goals_is_untouched(self):
        for aims in (None, [], [{"kind": "bad"}]):
            p = baker()
            p.scratch.goals = aims
            p.a_mem = None
            goals.observe(p)
            later(p, 60)
            self.assertIsNone(getattr(p.scratch, "goals_state", None))
            self.assertEqual(goals.step_lines(p, {APPRENTICE}), [])
            self.assertEqual((goals.plan_line(p), goals.night_line(p), goals.card(p)), ("", "", None))

    def test_the_prompts_stay_byte_for_byte_without_goals(self):
        places.set_active(None)
        p = baker()
        p.scratch.goals = []
        got = {k: digest(v) for k, v in prompts(p).items()}
        self.assertEqual(got, BASELINE)
        night = diary.build_diary_prompt(p, [])
        self.assertNotIn("derdin", night)


class CardPageTest(unittest.TestCase):
    TEMPLATES = Path(__file__).resolve().parents[3] / "environment/frontend_server/templates/home"

    def test_the_card_shows_the_goal_as_one_text_line(self):
        # Same way as the place line of test_frontend_js: the page source is pinned, text only
        js = (self.TEMPLATES / "main_script.html").read_text(encoding="utf-8")
        self.assertIn('view.goal = personaData["goal"] ? personaData["goal"].line : "";', js)
        self.assertIn("set('sel-goal', v.goal ? \"🎯 \" + v.goal : \"\")", js)
        panel = (self.TEMPLATES / "outside_panel.html").read_text(encoding="utf-8")
        self.assertIn('<span id="sel-goal" class="sc-place"></span>', panel)
        css = (self.TEMPLATES.parents[1] / "static_dirs/css/style.css").read_text(encoding="utf-8")
        self.assertIn("#sel-goal:empty", css)

    def test_every_step_entry_of_the_server_sends_the_goal(self):
        # a fresh answer, a thinking resident and an answer that lands a step late
        import reverie
        from tests.test_akici_adim import Fast, Slow, run_step, settle
        from tests.test_reverie_api import make_step_server
        slow = Slow("A")
        server = make_step_server([slow, Fast("B")])
        self.addCleanup(server._drop_thinking)
        goal = {"line": "Fırın aç (1/3)", "percent": 33}
        with mock.patch.object(reverie.goals, "card", return_value=goal):
            first = run_step(self, server)["persona"]
            slow.release()
            settle(server, "A")
            late = run_step(self, server)["persona"]["A"]
        self.assertTrue(first["A"]["thinking"])
        self.assertNotIn("thinking", late)
        for entry in (first["A"], first["B"], late):
            self.assertEqual(entry["goal"], goal)


class TownRunTest(unittest.TestCase):
    def test_the_step_hands_the_card_a_goal_line(self):
        town = TownRun()
        self.addCleanup(town.close)
        moved = town.step(2)[-1]["persona"]
        goal = moved["Zehra Erdem"]["goal"]
        self.assertEqual(set(goal), {"line", "percent"})
        self.assertIn("Okul kütüphanesini", goal["line"])
        scratch = town.server.personas["Hasan Yılmaz"].scratch
        self.assertEqual(scratch.goals_state["cur"], 0)
        self.assertTrue(all(g.get("who") != APPRENTICE for g in scratch.goals))  # not in the small set


if __name__ == "__main__":
    unittest.main()
