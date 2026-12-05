"""W8e madde 8: the lines the shift, the shop hours, the illness, the goals and the feelings put
in one step must not contradict each other. A pure-code scan of the 16 residents of the town
file over 14 days (a public holiday and several sick days among them), in half-hour steps. It
asks each module for its line and checks the pairs that can clash. No model call."""

import datetime
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as N

from persona import almanac, goals, health, heart, money, places, work
from tests.test_health import ill

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # reverie/: build_town
import build_town  # noqa: E402

TOWN = json.loads((Path(build_town.__file__).parent / "towns" / "cinarli.json").read_text("utf-8"))
START = datetime.date(2026, 12, 28)  # a Monday; 2027-01-01 (Yılbaşı) is day 4
DAYS = 14
STEP = datetime.timedelta(minutes=30)


def make_resident(person):
    s = N(name=person["name"], age=person["age"], job=person["job"], goals=person.get("goals"),
          money=float(person["money"]), needs={"fatigue": 20.0, "hunger": 20.0, "bladder": 10.0},
          living_area=f"Çınarlı:{person['home']}", curr_time=None, act_address=None,
          act_description="", on_site=True, chatting_with=None, health=None,
          temperament=person["temperament"], innate=person["innate"])
    return N(name=person["name"], scratch=s)


def home_address(person):
    return f"Çınarlı:{person['home'].split(':')[0]}:{person['home'].split(':')[1]}:yatak"


def where(person, s, now, step):
    """At home when ill, else at the shift's place unless a third of the days are slept through."""
    if health.stays_home(s):
        return home_address(person)
    for shift in s.job.get("shifts") or []:
        for w_from, w_to, _ in money._shift_windows(s.job, shift["at"], now, now + datetime.timedelta(microseconds=1)):
            if w_from <= now < w_to and (now.day + step + len(s.name)) % 3:
                return f"Çınarlı:{shift['at']}:ana oda:masa"
    return home_address(person)


class Scan:
    """Walks the town and collects the clashes."""

    def __init__(self, run):
        self.run = run
        self.people = {c["name"]: make_resident(c) for c in TOWN["cast"]}
        self.cast = {c["name"]: c for c in TOWN["cast"]}
        self.clashes, self.seen = [], dict.fromkeys(
            ("late", "sick_home", "holiday", "sick_owner_shut", "stay_goal_shut", "feeling_late"), 0)

    def force_illness(self, idx, day_no, day):
        for i, (name, p) in enumerate(self.people.items()):
            window = {0: (2, 4), 1: (4, 6), 2: (9, 10)}[i % 3]
            if window[0] <= day_no <= window[1] and i % 2 == 0:
                ill(p.scratch, day=day, left=2)

    def clash(self, now, name, what):
        self.clashes.append(f"{now:%m-%d %H:%M} {name}: {what}")

    def run_scan(self):
        reg = places.active()
        for day_no in range(DAYS):
            day = START + datetime.timedelta(days=day_no)
            for name, p in self.people.items():
                health.day_roll(p.scratch, day, "Çınarlı", self.run, name)
            self.force_illness(0, day_no, day)
            holiday = (day.month, day.day) in almanac.HOLIDAYS
            for step in range(33):
                now = datetime.datetime.combine(day, datetime.time(5, 30)) + step * STEP
                for name, p in self.people.items():
                    s = p.scratch
                    s.curr_time, s.act_address = now, where(self.cast[name], s, now, step)
                for name, p in self.people.items():
                    self.check(reg, p, now, holiday, step)

    def check(self, reg, p, now, holiday, step):
        s, name = p.scratch, p.name
        sick = health.stays_home(s)
        late, heart_late = work.shift_lines(s), heart.late_for_shift(s)
        self.seen["late"] += bool(late)
        self.seen["sick_home"] += sick
        self.seen["holiday"] += holiday
        self.seen["feeling_late"] += bool(heart_late)
        if (late or heart_late) and sick:
            self.clash(now, name, "told late but too ill to leave the house")
        for place in ([work.late_minutes(s)[0]] if late else []) + ([heart_late[1]] if heart_late else []):
            if holiday and not reg.holiday_open(place):
                self.clash(now, name, f"late for a shift at {place}, shut on a public day")
        if holiday and "vardiyan sürüyor" in work.holiday_line(s) and sick:
            self.clash(now, name, "holiday line says the shift goes on, the body says no")
        if sick and "işe gidemezsin" not in health.line(s):
            self.clash(now, name, "home-bound but the body line allows work")
        if step == 6:  # the day plan is built in the morning
            self.check_plan(reg, p, now, holiday, sick)
        for place in s.job.get("owns") or []:
            if sick and money._shift_windows(s.job, place, now, now + datetime.timedelta(microseconds=1)) \
                    and money.shop_open("Çınarlı", place, now):
                self.clash(now, name, f"owner ill but {place} open")
            elif sick and money._shift_windows(s.job, place, now, now + datetime.timedelta(microseconds=1)):
                self.seen["sick_owner_shut"] += 1
                if money.shop_closed_note(place, now) != "sahibi hasta":
                    self.clash(now, name, f"{place} shut but the note is not 'sahibi hasta'")

    def check_plan(self, reg, p, now, holiday, sick):
        s = p.scratch
        line = goals.plan_line(p)
        if not line:
            return
        asks = "küçük bir yer verebilirsin" in line
        if asks and sick:
            self.clash(now, p.name, "plan asks a home-bound resident to find time for a goal")
        goal = goals._active(s, goals._state(s))
        if goal and goal["kind"] == "stay":
            place = goal["place"]
            owner = money._owner_of(place)
            shut = (holiday and reg.is_private(place) is False and not reg.holiday_open(place)) \
                or bool(owner and owner in self.people and health.stays_home(self.people[owner].scratch))
            if shut:
                self.seen["stay_goal_shut"] += 1
                if asks or "kapalı" not in line and not sick:
                    self.clash(now, p.name, f"goal at {place} which is shut today: {line}")


class ConsistencyScanTest(unittest.TestCase):
    def setUp(self):
        saved = (dict(money.OWNERS), dict(money._people), places.active())
        self.addCleanup(self.restore, saved)
        places.set_active(places.Registry(json.loads(build_town.render("cinarli")["places.json"])))
        money.OWNERS.clear()
        money.OWNERS.update({place: c["name"] for c in TOWN["cast"]
                             for place in (c.get("job") or {}).get("owns", [])})

    @staticmethod
    def restore(saved):
        money.OWNERS.clear()
        money.OWNERS.update(saved[0])
        money._people.clear()
        money._people.update(saved[1])
        places.set_active(saved[2])

    def scan(self, run):
        scan = Scan(run)
        money._people.clear()
        money._people.update({name: p.scratch for name, p in scan.people.items()})
        scan.run_scan()
        return scan

    def test_no_two_lines_of_one_step_contradict_each_other(self):
        for run in ("w8e-a", "w8e-b", "w8e-c"):
            with self.subTest(run=run):
                scan = self.scan(run)
                self.assertEqual(scan.clashes[:5], [], f"{len(scan.clashes)} clashes")

    def test_the_scan_really_meets_the_cases_it_is_about(self):
        scan = self.scan("w8e-a")
        for case, count in scan.seen.items():
            self.assertGreater(count, 0, f"the scan never met: {case}")


if __name__ == "__main__":
    unittest.main()
