"""Wave 7b: illness and the body (persona/health.py). Pure code, no model call: unit tests on
bare scratches, plus a TownRun for the prompts, sightings, memory and save/load."""

import datetime
import json
import shutil
import subprocess
import types
import unittest
from pathlib import Path
from unittest import mock

from persona import almanac, belief, health, money, needs, persist, places, recall
from persona.prompt_template import claude_structure as cs
from tests.fakes import TownRun

A, B, C = "Hasan Yılmaz", "Recep Şen", "Zehra Erdem"
D = datetime.date
WINTER, SUMMER = D(2026, 12, 14), D(2026, 7, 14)
TEMPLATES = Path(__file__).resolve().parents[3] / "environment/frontend_server/templates/home"


def scratch(name="Test Kişi", age=40, fatigue=10.0, hunger=10.0):
    return types.SimpleNamespace(name=name, age=age, needs={"fatigue": fatigue, "hunger": hunger,
                                                           "bladder": 10.0}, job={},
                                 curr_time=None, act_description="")


def ill(s, kind="soğuk algınlığı", stage="hasta", left=2, day=WINTER):
    h = health.state(s, day)
    h.update(kind=kind, stage=stage, left=left, since=day.isoformat(), rolled=day.isoformat())
    return h


def history(s, start, days, run="r1", town="Çınarlı"):
    out = []
    for i in range(days):
        health.day_roll(s, start + datetime.timedelta(days=i), town, run)
        out.append((s.health["kind"], s.health["stage"]))
    return out


class SeedTest(unittest.TestCase):
    def test_same_seed_same_history_other_seed_other(self):
        a = history(scratch(), WINTER, 120)
        self.assertEqual(a, history(scratch(), WINTER, 120))
        self.assertTrue(any(k for k, _ in a))
        self.assertNotEqual(a, history(scratch(), WINTER, 120, run="r2"))
        self.assertNotEqual(a, history(scratch("Başka Kişi"), WINTER, 120))

    def test_a_date_rolls_once(self):
        s = scratch()
        ill(s, left=3)
        health.day_roll(s, WINTER + datetime.timedelta(days=1), "Çınarlı", "r")
        left = s.health["left"]
        health.day_roll(s, WINTER + datetime.timedelta(days=1), "Çınarlı", "r")
        self.assertEqual(s.health["left"], left)


class RiskTest(unittest.TestCase):
    def test_multipliers(self):
        base = health.risk(30, WINTER, "Çınarlı")
        self.assertGreater(base, health.risk(30, SUMMER, "Çınarlı"))
        self.assertGreater(health.risk(70, WINTER, "Çınarlı"), health.risk(58, WINTER, "Çınarlı"))
        self.assertGreater(health.risk(58, WINTER, "Çınarlı"), base)
        self.assertGreater(health.risk(30, WINTER, "Çınarlı", fatigue=90), base)
        self.assertGreater(health.risk(30, WINTER, "Çınarlı", hunger=90), base)
        self.assertGreater(health.risk(30, WINTER, "Çınarlı", exposure_min=60),
                           health.risk(30, WINTER, "Çınarlı", exposure_min=30))
        self.assertEqual(health.risk(30, WINTER, "Çınarlı", exposure_min=600),
                         health.risk(30, WINTER, "Çınarlı", exposure_min=180))
        self.assertLessEqual(health.risk(90, WINTER, "Çınarlı", 99, 99, 999), health.RISK_CAP)

    def test_bad_weather_costs(self):
        def at(weather, feel):
            with mock.patch.object(almanac, "weather_of", return_value=(weather, feel)):
                return health.risk(30, WINTER, "Çınarlı")

        self.assertGreater(at("karlı", "ayaz"), at("yağmurlu", "serin"))
        self.assertGreater(at("yağmurlu", "serin"), at("açık", "serin"))
        self.assertGreater(at("açık", "ayaz"), at("açık", "serin"))

    def test_exposure_is_counted_in_the_roll(self):
        s = scratch()
        s.health = health.state(s, WINTER)
        s.health["exp"] = 600.0
        with mock.patch.object(health, "risk", wraps=health.risk) as spy:
            health.day_roll(s, WINTER + datetime.timedelta(days=1), "Çınarlı", "r")
        self.assertEqual(spy.call_args.args[-1], 600.0)
        self.assertEqual(s.health["exp"], 0.0)


class StageTest(unittest.TestCase):
    def test_cold_walks_the_stages_and_recovers(self):
        s = scratch()
        ill(s, stage="belirti", left=1)
        seen = []
        with mock.patch.object(health, "risk", return_value=0.0):
            for i in range(1, 12):
                health.day_roll(s, WINTER + datetime.timedelta(days=i), "Çınarlı", "r")
                seen.append(s.health["stage"])
        order = [x for i, x in enumerate(seen) if i == 0 or x != seen[i - 1]]
        self.assertEqual(order, ["hasta", "nekahet", None])
        self.assertEqual(sum(x == "hasta" for x in seen) in (2, 3), True)
        self.assertIsNone(s.health["kind"])

    def test_skipped_stages(self):
        for kind in ("mide üşütmesi", "baş ağrısı", "bel tutulması", "kronik şikâyet"):
            s = scratch(age=70)
            h = health.state(s, WINTER)
            h.update(kind=kind)
            health._next_stage(h, health._rng("r", "x", WINTER), 0)
            self.assertEqual(h["stage"], "hasta", kind)

    def test_after_recovery_a_free_week(self):
        s = scratch()
        ill(s, stage="nekahet", left=1)
        with mock.patch.object(health, "risk", return_value=1.0):
            health.day_roll(s, WINTER + datetime.timedelta(days=1), "Çınarlı", "r")
            self.assertIsNone(s.health["kind"])
            for i in range(2, health.FREE_DAYS + 1):
                health.day_roll(s, WINTER + datetime.timedelta(days=i), "Çınarlı", "r")
                self.assertIsNone(s.health["kind"], i)
            health.day_roll(s, WINTER + datetime.timedelta(days=health.FREE_DAYS + 1),
                            "Çınarlı", "r")
            self.assertIsNotNone(s.health["kind"])

    def test_chronic_only_for_the_old(self):
        kinds = set()
        for i in range(400):
            s = scratch(f"Genç {i}", age=30)
            h = health.state(s, WINTER)
            health._start(h, WINTER, health._rng("r", s.name, WINTER), 30, None)
            kinds.add(h["kind"])
        self.assertNotIn("kronik şikâyet", kinds)
        self.assertEqual(len(kinds), 4)


class EffectTest(unittest.TestCase):
    def setUp(self):  # the illness is the town's: without a town file nobody falls ill (R6 #9)
        self.addCleanup(places.set_active, places.active())
        places.set_active(places.Registry({"town": "Çınarlı", "sectors": {"Arasta": {}}}))

    def reverie(self, *scratches, now="2026-12-14 10:00"):
        t = datetime.datetime.fromisoformat(now)
        people = {s.name: types.SimpleNamespace(scratch=s) for s in scratches}
        return types.SimpleNamespace(curr_time=t, personas=people, sim_code="r"), people

    def test_a_sick_body_tires_faster_awake_only(self):
        sick, well, asleep = scratch("Hasta"), scratch("Sağlam"), scratch("Uykucu")
        ill(sick)
        ill(asleep)
        asleep.act_description = "yatağında uyuyor"
        rv, _ = self.reverie(sick, well, asleep)
        with mock.patch.object(health, "risk", return_value=0.0):
            health.refresh(rv)
            rv.curr_time += datetime.timedelta(hours=1)
            health.refresh(rv)
        self.assertAlmostEqual(sick.needs["fatigue"], 13.0, places=2)
        self.assertEqual(well.needs["fatigue"], 10.0)
        self.assertTrue(needs.is_asleep(asleep))
        self.assertEqual(asleep.needs["fatigue"], 10.0)

    def test_the_stomach_also_hits_the_bladder(self):
        s = scratch()
        ill(s, kind="mide üşütmesi")
        rv, _ = self.reverie(s)
        with mock.patch.object(health, "risk", return_value=0.0):
            health.refresh(rv)
            rv.curr_time += datetime.timedelta(hours=1)
            health.refresh(rv)
        self.assertGreater(s.needs["bladder"], 10.0)

    def test_healthy_days_change_nothing(self):
        s = scratch()
        rv, _ = self.reverie(s)
        before = dict(s.needs)
        with mock.patch.object(health, "risk", return_value=0.0):
            for _ in range(6):
                health.refresh(rv)
                rv.curr_time += datetime.timedelta(minutes=10)
        self.assertEqual(s.needs, before)
        self.assertEqual((health.line(s), health.plan_line(s), health.card(s), health.stays_home(s)),
                         ("", "", "", False))
        self.assertEqual(s.sightings if hasattr(s, "sightings") else [], [])

    def test_text_by_stage(self):
        s = scratch()
        ill(s)
        self.assertTrue(health.stays_home(s))
        self.assertIn("Bugün ateşin var", health.line(s))
        self.assertIn("işe gidemezsin", health.line(s))
        self.assertEqual(health.card(s), "🤒 hasta")
        s.health["stage"] = "belirti"
        self.assertFalse(health.stays_home(s))
        self.assertIn("erken bırakman", health.line(s))
        s.health.update(kind="baş ağrısı", stage="hasta")
        self.assertFalse(health.stays_home(s))
        self.assertNotIn("gidemezsin", health.line(s))
        for kind, spec in health.KINDS.items():
            for stage in health.STAGES:
                if spec["days"][stage][1] > 0:
                    self.assertIn(stage, spec["text"], kind)
                    self.assertLess(len(spec["text"][stage]), 80)

    def test_plan_line_names_the_pharmacy_from_the_map_only(self):
        s = scratch()
        ill(s)
        old = places.active()
        try:
            places.set_active(places.Registry({"town": "T", "sectors": {
                "Ak Eczane": {"aliases": ["eczane"], "travel": ["eczaneye"]}}}))
            self.assertIn("eczaneye", health.plan_line(s))
            places.set_active(places.Registry())
            self.assertNotIn("eczane", health.plan_line(s))
            self.assertIn("evde dinlenmek", health.plan_line(s))
        finally:
            places.set_active(old)


class FrequencyTest(unittest.TestCase):
    def count(self, start, days=60, run="f"):
        names = [A, B, "Cemal Aydın", C, "Halil Korkmaz", "Burak Yıldırım"]
        ages = [54, 48, 58, 34, 72, 20]
        people = [scratch(n, a) for n, a in zip(names, ages)]
        starts = 0
        for s in people:
            was = None
            for i in range(days):
                health.day_roll(s, start + datetime.timedelta(days=i), "Çınarlı", run)
                if s.health["kind"] and s.health["since"] != was:
                    starts += 1
                    was = s.health["since"]
        return starts

    def test_winter_rate_is_gentle(self):
        totals = [self.count(D(2026, 12, 1), run=f"w{i}") for i in range(10)]
        weeks = 60 / 7
        mean = sum(totals) / len(totals) / weeks
        self.assertTrue(0.3 <= mean <= 2.0, (mean, totals))   # events a week in a 6-resident town
        self.assertTrue(all(2 <= t <= 24 for t in totals), totals)

    def test_summer_is_quieter(self):
        winter = sum(self.count(D(2026, 12, 1), run=f"s{i}") for i in range(10))
        summer = sum(self.count(D(2026, 6, 15), run=f"s{i}") for i in range(10))
        self.assertLess(summer, winter)


class TownTest(unittest.TestCase):
    def setUp(self):
        self.town = TownRun(start="December 8, 2026, 10:00:00")
        self.addCleanup(self.town.close)
        self.server = self.town.server
        self.p = self.server.personas
        for persona in self.p.values():
            persona.scratch.curr_time = self.server.curr_time
        patch = mock.patch.object(health, "risk", return_value=0.0)
        patch.start()
        self.addCleanup(patch.stop)

    def sick(self, name, **kw):
        s = self.p[name].scratch
        ill(s, day=self.server.curr_time.date(), **kw)
        return s

    def test_the_day_plan_prompt_holds_the_fact_only_when_ill(self):
        well = cs.build_day_planning_prompt(self.p[A], "Salı")
        self.assertNotIn("SAĞLIK", well)
        self.sick(A)
        prompt = cs.build_day_planning_prompt(self.p[A], "Salı")
        self.assertIn("SAĞLIK:", prompt)
        self.assertIn("işe gidemezsin", prompt)
        self.assertIn("eczaneye", prompt)          # the town's own pharmacy
        self.assertNotIn("SAĞLIK", cs.build_day_planning_prompt(self.p[B], "Salı"))

    def test_the_step_prompt_has_the_body_line(self):
        args = (None, [], [], {}, None, None)
        before = cs.build_step_prompt(self.p[A], *args[1:])
        self.assertNotIn("Bugün ateşin var", before)
        self.sick(A)
        after = cs.build_step_prompt(self.p[A], *args[1:])
        self.assertIn("YOUR BODY: you feel", after)
        self.assertIn("Bugün ateşin var, boğazın ağrıyor", after)

    def test_a_seer_takes_it_in_first_hand_and_once(self):
        self.sick(B)
        for persona in self.p.values():
            persona._in_room = set()
        self.p[A]._in_room = {B}
        health.refresh(self.server)
        queue = list(self.p[A].scratch.sightings)
        self.assertEqual(len(queue), 1)
        self.assertIn(B, queue[0]["text"])
        self.assertFalse(getattr(self.p[C].scratch, "sightings", None))   # not there: nothing
        self.assertIn("Recep hasta", health.mind_lines(self.p[A].scratch)[0])
        self.assertTrue(queue[0]["quiet"])  # the news line says it once; no section, no call of its own
        self.assertFalse(cs.sight_waiting(self.p[A].scratch))
        prompt = cs.build_step_prompt(self.p[A], [], [], {}, None, None)
        self.assertNotIn("=== GÖRDÜKLERİN ===", prompt)
        self.assertEqual(prompt.count("Recep hasta"), 1)
        cs._sight_commit(self.p[A])
        node = [n for n in recall.all_nodes(self.p[A]) if n.description.startswith("Kendi gözünle")]
        self.assertEqual([(n.source, n.certainty) for n in node], [(None, 1.0)])
        self.server.curr_time += datetime.timedelta(minutes=10)
        health.refresh(self.server)
        self.assertFalse(self.p[A].scratch.sightings)   # the same episode is no new sighting
        self.assertEqual(belief.label(node[0].source, node[0].certainty), "")  # first hand

    def test_company_in_the_room_builds_exposure_for_a_contagious_kind_only(self):
        self.sick(B)
        for persona in self.p.values():
            persona._in_room = set()
        self.p[A]._in_room = {B}
        health.refresh(self.server)
        self.server.curr_time += datetime.timedelta(minutes=30)
        health.refresh(self.server)
        self.assertEqual(self.p[A].scratch.health["exp"], 30.0)
        self.assertEqual(self.p[A].scratch.health["exp_kind"], "soğuk algınlığı")
        self.p[B].scratch.health["kind"] = "mide üşütmesi"
        self.server.curr_time += datetime.timedelta(minutes=30)
        health.refresh(self.server)
        self.assertEqual(self.p[A].scratch.health["exp"], 30.0)

    def test_the_owner_who_stays_home_is_named_to_the_seer(self):
        s = self.sick(B)
        s.job = {"owns": ["Şen Bakkal"], "shifts": [{"at": "Şen Bakkal", "from": "08:00",
                                                     "to": "20:00", "wage": 0}]}
        self.p[A]._in_room = {B}
        with mock.patch.dict(money.OWNERS, {"Şen Bakkal": B}), mock.patch.dict(money._people, {B: s}):
            health.refresh(self.server)
        self.assertIn("Şen Bakkal şu an kapalı, istersen onun yerine açabilirsin",
                      health.mind_lines(self.p[A].scratch)[0])

    def test_state_survives_save_and_load(self):
        s = self.sick(A)
        state = persist.dump_state(s)
        self.assertIn("health", state)
        other = self.p[C].scratch
        persist.load_state(other, state)
        self.assertEqual(other.health["kind"], "soğuk algınlığı")
        self.assertTrue(health.stays_home(other))
        self.assertEqual(other.health["rolled"], s.health["rolled"])
        persist.load_state(self.p[B].scratch, {"money_ledger": []})   # an old save
        self.assertFalse(health.stays_home(self.p[B].scratch))

    def test_the_visitor_saying_someone_is_ill_only_plants_a_belief(self):
        made = belief.visitor_word(self.p[A], f"{B.split()[0]} çok hasta, evinden çıkamıyor",
                                   self.p, lambda: 0.6)
        self.assertTrue(made)
        self.assertEqual(health.card(self.p[B].scratch), "")
        self.assertFalse(health.stays_home(self.p[B].scratch))
        health.refresh(self.server)
        self.assertEqual(health.card(self.p[B].scratch), "")

    def test_the_resident_card_gets_the_mark_through_the_step(self):
        self.sick(A)
        moved = self.town.step(1)[0]["persona"]
        self.assertEqual(moved[A]["health"], "🤒 hasta")
        self.assertEqual(moved[B]["health"], "")

    def test_a_town_runs_a_few_days_without_a_model_call_for_health(self):
        # the whole town, real draws (risk unpatched): nothing in health.py asks the model
        mock.patch.stopall()
        calls = len(self.town.llm.calls)
        for _ in range(3):
            self.server.curr_time += datetime.timedelta(days=1)
            health.refresh(self.server)
        self.assertEqual(len(self.town.llm.calls), calls)

    def test_recovery_cuts_the_neighbours_line(self):
        s = self.sick(B)
        self.p[A]._in_room = {B}
        health.refresh(self.server)
        self.assertEqual(len(health.mind_lines(self.p[A].scratch)), 1)
        s.health["stage"] = "nekahet"
        health.refresh(self.server)
        self.assertEqual(health.mind_lines(self.p[A].scratch), [])
        s.health["stage"] = "hasta"           # a new episode seen again is a new line
        s.health["since"] = "2026-12-20"
        health.refresh(self.server)
        self.assertEqual(len(health.mind_lines(self.p[A].scratch)), 1)
        s.health.update(kind=None, stage=None, since=None)
        health.refresh(self.server)
        self.assertEqual(health.mind_lines(self.p[A].scratch), [])


class WageTest(unittest.TestCase):
    SHIFT = {"at": "Has Fırın", "from": "08:00", "to": "18:00", "days": [0, 1, 2, 3, 4, 5, 6],
             "wage": 100}

    def wage(self, s):
        s.job = {"shifts": [self.SHIFT]}
        s.money_time = datetime.datetime(2026, 12, 14, 10, 0)
        s.curr_time = datetime.datetime(2026, 12, 14, 11, 0)
        s.act_address = "Çınarlı:Has Fırın:fırın salonu:tezgâh"
        s.act_description = "ekmek satıyor"
        with mock.patch.object(money, "_on_site", return_value=True):
            return money._shift_wage(s, s.job, "ekmek satıyor")

    def test_an_ill_home_bound_resident_earns_no_shift_wage(self):
        well = scratch()
        self.assertAlmostEqual(self.wage(well), 100.0)
        sick = scratch()
        ill(sick)
        self.assertTrue(health.stays_home(sick))
        self.assertEqual(self.wage(sick), 0)
        mild = scratch()
        ill(mild, kind="baş ağrısı")
        self.assertAlmostEqual(self.wage(mild), 100.0)   # a headache still works


class CardScriptTest(unittest.TestCase):
    """The card's renderCard from main_script.html, run by node against a stub document."""

    def render(self, view):
        node = shutil.which("node")
        if not node:
            self.skipTest("no node here")
        js = (TEMPLATES / "main_script.html").read_text()
        i = js.index("function renderCard(")
        j = js.index("{", i)
        depth = 0
        for k in range(j, len(js)):
            depth += {"{": 1, "}": -1}.get(js[k], 0)
            if depth == 0:
                body = js[i:k + 1]
                break
        prog = ("const els = {};\nconst document = {getElementById: (id) => "
                "els[id] || (els[id] = {textContent: '', title: ''})};\n"
                "let cardMode = 'person', selectedPersona = 'Ali';\n"
                f"const personaView = {{Ali: {json.dumps(view)}}};\n"
                "const shortAddress = (a) => a;\n" + body + "\nrenderCard();\n"
                "console.log(JSON.stringify({mood: els['sel-mood'].textContent, "
                "goal: els['sel-goal'].textContent}));")
        out = subprocess.run([node, "-e", prog], capture_output=True, text=True, check=True)
        return json.loads(out.stdout)

    def test_the_mark_sits_beside_the_mood_and_the_goal_line_stays(self):
        got = self.render({"mood": "😀 neşeli", "health": "🤒 hasta", "goal": "Para biriktir"})
        self.assertEqual(got, {"mood": "😀 neşeli · 🤒 hasta", "goal": "🎯 Para biriktir"})
        self.assertEqual(self.render({"mood": "😀 neşeli", "health": ""})["mood"], "😀 neşeli")
        self.assertEqual(self.render({"health": "🤒 hasta"})["mood"], "🤒 hasta")

    def test_the_update_keeps_the_health_of_each_step(self):
        js = (TEMPLATES / "main_script.html").read_text()
        self.assertIn('view.health = personaData["health"] || "";', js)


if __name__ == "__main__":
    unittest.main()
