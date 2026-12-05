"""W8e madde 5: the money goals of the town file are calibrated against the town's own income and
spending. A pure-code simulation (no model call, no randomness but the seeds): each resident of
the 16 earns what the town file says (shift wages, an owner's daily income, minus rent), spends a
typical day (a meal, a drink, a snack, now and then a purchase, all paid to the places' owners at
the registry's prices), and now and then falls ill (no wage, an owner's shop shut) or meets an
unplanned expense. A money goal must be reachable in roughly three to ten weeks, and not by
everyone, not by luck."""

import datetime
import json
import random
import statistics
import unittest
from pathlib import Path

TOWN = json.loads((Path(__file__).resolve().parents[2] / "towns" / "cinarli.json").read_text("utf-8"))
CAST = {c["name"]: c for c in TOWN["cast"]}
OWNERS = {place: c["name"] for c in TOWN["cast"] for place in (c.get("job") or {}).get("owns", [])}
START = datetime.date(2026, 12, 7)  # a Monday
SEEDS, HORIZON = 200, 100
# kind of purchase -> the places that sell it; the chance a resident buys one on a day
VENUES = {"meal": ["Gül Lokanta", "Çınaraltı Kıraathane", "Has Fırın"],
          "drink": ["Çınaraltı Kıraathane", "Gül Lokanta", "Has Fırın"],
          "snack": ["Has Fırın", "Şen Bakkal", "Çınaraltı Kıraathane"],
          "purchase": ["Şen Bakkal", "Ak Eczane", "Öz Nalbur", "Has Fırın"]}
DAILY_CHANCE = {"meal": 0.25, "drink": 0.4, "snack": 0.2, "purchase": 1 / 10}  # most meals are at home
SICK_CHANCE, SICK_DAYS = 0.02, (1, 3)
SHOCK_CHANCE, SHOCK_TL = 0.04, (100, 400)  # a repair, a medicine, a gift
LATE_FLOOR = 0.3  # money.LATE_FLOOR: what an owner who stays home keeps of the daily income


def _hours(shift):
    h = lambda t: int(t[:2]) * 60 + int(t[3:])  # noqa: E731
    return (h(shift["to"]) - h(shift["from"])) / 60


def money_goals():
    return [(c["name"], g["target"]) for c in TOWN["cast"] for g in c.get("goals", [])
            if g["kind"] == "money"]


def simulate(seed, days=HORIZON):
    """{(name, target): first day the purse held the target} for one seeded run of the town."""
    rng = random.Random(seed)
    purse = {n: c["money"] for n, c in CAST.items()}
    ill = dict.fromkeys(CAST, 0)
    reached = {}
    prices = {k: {p: TOWN["places"][p]["prices"][k] for p in v} for k, v in VENUES.items()}
    for i in range(days):
        weekday = (START + datetime.timedelta(days=i)).weekday()
        for name in CAST:
            if ill[name]:
                ill[name] -= 1
            elif rng.random() < SICK_CHANCE:
                ill[name] = rng.randint(*SICK_DAYS)
        for name, c in CAST.items():
            job, sick = c.get("job") or {}, ill[name] > 0
            for shift in job.get("shifts", []):
                if weekday in shift["days"] and not sick:
                    purse[name] += _hours(shift) * shift["wage"]
            income = job.get("daily_income", 0)
            purse[name] += income * (LATE_FLOOR if sick and job.get("owns") else 1)
            purse[name] -= job.get("rent_per_day", 0)
            for kind, chance in DAILY_CHANCE.items():
                if rng.random() >= chance:
                    continue
                open_ = [p for p in VENUES[kind] if not (weekday == 6 and p != "Çınaraltı Kıraathane")
                         and not ill.get(OWNERS.get(p), 0)]
                if not open_:
                    continue
                place = rng.choice(open_)
                purse[name] -= prices[kind][place]
                if place in OWNERS and OWNERS[place] != name:
                    purse[OWNERS[place]] += prices[kind][place]
            if rng.random() < SHOCK_CHANCE:
                purse[name] -= rng.randint(*SHOCK_TL)
            for goal in c.get("goals", []):
                if goal["kind"] == "money" and (name, goal["target"]) not in reached \
                        and purse[name] >= goal["target"]:
                    reached[(name, goal["target"])] = i + 1
    return reached


def table():
    runs = [simulate(seed) for seed in range(SEEDS)]
    out = {}
    for key in money_goals():
        days = sorted(r[key] for r in runs if key in r)
        out[key] = {"median": statistics.median(days) if len(days) > SEEDS / 2 else None,
                    "by21": sum(1 for d in days if d <= 21) / SEEDS,
                    "by70": sum(1 for d in days if d <= 70) / SEEDS}
    return out


class MoneyGoalCalibrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = table()

    def test_the_town_has_money_goals_to_calibrate(self):
        self.assertGreaterEqual(len(self.rows), 10)

    def test_no_goal_is_met_within_three_weeks_by_most_residents(self):
        for key, row in self.rows.items():
            self.assertLessEqual(row["by21"], 0.2, f"{key}: too easy, {row}")

    def test_every_goal_is_reachable_in_three_to_ten_weeks(self):
        for key, row in self.rows.items():
            self.assertIsNotNone(row["median"], f"{key}: out of reach, {row}")
            self.assertTrue(21 <= row["median"] <= 70, f"{key}: {row}")
            self.assertGreaterEqual(row["by70"], 0.55, f"{key}: {row}")

    def test_it_is_not_guaranteed(self):
        shaky = [key for key, row in self.rows.items() if row["by70"] < 0.95]
        self.assertGreaterEqual(len(shaky), 3, self.rows)

    def test_the_simulation_is_the_same_every_time(self):
        self.assertEqual(simulate(7), simulate(7))


if __name__ == "__main__":
    for key, row in table().items():
        print(key, row)
