"""W8d madde 8: the fallback day varies by seed (evening, lunch place, a gap), Sunday has its
own flow, and none of it overrules shifts, shop hours, illness or a public holiday."""

import datetime
import itertools
import statistics
import unittest
from unittest import mock

from persona import dayflow, health, money, places
from persona.persona import town_schedule
from tests.test_kasaba_persona import SUNDAY, WEDNESDAY, Town, minute_texts

MONDAY = datetime.datetime(2026, 12, 7, 6, 0)


def day_of(p, when):
    p.scratch.curr_time = when
    return minute_texts(town_schedule(p.scratch))


def free_minutes(p, texts):
    """Minute -> text where the resident is awake and not on shift: what the flow governs."""
    return {m: t for m, t in enumerate(texts)
            if "uyku" not in t and "vardiya" not in t and "yatmaya" not in t}


class NightBySeasonTest(unittest.TestCase):
    """Run 3 (2026-12-07): 05:12 in December was drawn nearly as light as day and is_night was a
    fixed 19-06. Now the season's sun sets both (dayflow.night_curve)."""

    def at(self, month, day, h, m=0):
        return datetime.datetime(2026, month, day, h, m)

    def test_a_december_morning_is_dark_until_after_seven(self):
        self.assertGreaterEqual(dayflow.darkness(self.at(12, 7, 5, 10)), 0.75)
        self.assertTrue(dayflow.is_night(self.at(12, 7, 6, 45)))
        self.assertTrue(0 < dayflow.darkness(self.at(12, 7, 7, 45)) < dayflow.NIGHT_DARK)  # dawn
        self.assertEqual(dayflow.darkness(self.at(12, 7, 12)), 0)

    def test_a_december_evening_darkens_after_five(self):
        self.assertFalse(dayflow.is_night(self.at(12, 7, 16, 30)))
        self.assertTrue(dayflow.is_night(self.at(12, 7, 17, 30)))
        self.assertGreater(dayflow.darkness(self.at(12, 7, 23)), dayflow.darkness(self.at(12, 7, 18, 30)))

    def test_a_june_evening_is_still_light_at_nine_and_dawn_is_early(self):
        self.assertFalse(dayflow.is_night(self.at(6, 21, 20, 30)))
        self.assertFalse(dayflow.is_night(self.at(6, 21, 6, 0)))
        self.assertTrue(dayflow.is_night(self.at(6, 21, 23, 0)))


class DayFlow(Town):
    def week(self, p):
        return [day_of(p, MONDAY + datetime.timedelta(days=k)) for k in range(7)]

    def test_week_is_not_one_template(self):
        sims = []
        for p in self.people.values():
            days = self.week(p)
            for a, b in itertools.combinations(days, 2):
                same = [m for m in range(1440)
                        if a[m] == b[m] and "uyku" not in a[m] and "vardiya" not in a[m]]
                free = [m for m in range(1440) if "uyku" not in a[m] and "vardiya" not in a[m]
                        or "uyku" not in b[m] and "vardiya" not in b[m]]
                sims.append(len(same) / max(1, len(free)))
        self.assertLess(statistics.mean(sims), 0.8)

    def test_same_resident_same_date_same_day(self):
        p = self.people["Recep Şen"]
        self.assertEqual(day_of(p, WEDNESDAY), day_of(p, WEDNESDAY))

    def test_evening_and_lunch_places_change_over_a_week(self):
        tea, lunch = set(), set()
        for p in self.people.values():
            for day in self.week(p):
                joined = "\n".join(dict.fromkeys(day))
                tea.add(("çay içip sohbet" in joined, p.name))
                lunch.add(("Lokanta'da öğle" in joined, p.name))
        self.assertGreater(sum(1 for on, _ in tea if on), 0)
        self.assertGreater(sum(1 for on, _ in tea if not on), 0)
        self.assertGreater(sum(1 for on, _ in lunch if on), 0)
        self.assertGreater(sum(1 for on, _ in lunch if not on), 0)
        mixed = [p.name for p in self.people.values()
                 if len({"çay içip sohbet" in "\n".join(d) for d in self.week(p)}) == 2]
        self.assertGreaterEqual(len(mixed), 4)  # one resident's own evenings differ day to day

    def test_gap_is_twenty_to_forty_minutes_and_only_on_free_time(self):
        seen = 0
        for p in self.people.values():
            for day in self.week(p):
                n = day.count("plansız vakit, aklına eseni yapma")
                self.assertIn(n, (0, 20, 30, 40))
                seen += bool(n)
                for m, t in enumerate(day):
                    if "vardiya" in t:
                        self.assertNotIn("plansız", t)
        self.assertGreater(seen, 10)

    def test_sunday_without_shift_starts_later_with_a_long_breakfast(self):
        late = 0
        for name, p in self.people.items():
            if any(6 in (s.get("days") or range(7)) for s in p.scratch.job.get("shifts") or []):
                continue
            p.scratch.curr_time = WEDNESDAY
            wed = town_schedule(p.scratch)
            p.scratch.curr_time = SUNDAY
            sun = town_schedule(p.scratch)
            with self.subTest(name=name):
                self.assertGreater(sun[0][1], wed[0][1])  # the night is longer
                breakfast = next(m for t, m in sun if "kahvaltı" in t)
                self.assertEqual(breakfast, 60)
                late += 1
        self.assertGreater(late, 3)

    def test_sunday_morning_walk_when_the_weather_allows(self):
        walks = 0
        for p in self.people.values():
            for k in range(0, 60, 7):  # Sundays
                day = datetime.datetime(2026, 12, 6, 6) + datetime.timedelta(days=k)
                texts = "\n".join(dict.fromkeys(day_of(p, day)))
                if "yürüyüş" in texts:
                    walks += 1
                    self.assertNotIn(
                        dayflow.almanac.weather_of(day.date(), self.registry.town)[0],
                        dayflow.BAD_WEATHER)
        self.assertGreater(walks, 3)

    def test_public_holiday_has_no_shift(self):
        p = self.people["Recep Şen"]
        new_year = datetime.datetime(2027, 1, 1, 6)  # Friday: a shift day otherwise
        self.assertTrue(any("vardiya" in t for t in day_of(p, datetime.datetime(2026, 12, 31, 6))))
        self.assertFalse(any("vardiya" in t for t in day_of(p, new_year)))

    def test_shop_shut_means_no_meal_there(self):
        with mock.patch.object(money, "shop_open", return_value=False):
            for p in self.people.values():
                for day in self.week(p):
                    lines = list(dict.fromkeys(day))
                    self.assertFalse([x for x in lines if x.endswith("öğle yemeği")
                                      and not x.startswith("evde")], lines)
                    self.assertFalse([x for x in lines if "çay içip" in x], lines)

    def test_ill_resident_has_no_outing(self):
        with mock.patch.object(health, "stays_home", return_value=True):
            for p in self.people.values():
                for day in self.week(p):
                    joined = "\n".join(dict.fromkeys(day))
                    self.assertNotIn("yürüyüş", joined)
                    self.assertNotIn("plansız", joined)
                    self.assertNotIn("çay içip", joined)

    def test_plan_prompt_line_agrees_with_the_day(self):
        p = self.people["Recep Şen"]
        p.scratch.curr_time = SUNDAY
        line = dayflow.plan_line(p.scratch)
        self.assertIn("pazar", line)
        self.assertIn("plansız vakit", line)
        self.assertLess(len(line), 200)
        places.set_active(None)
        self.assertEqual(dayflow.plan_line(p.scratch), "")


if __name__ == "__main__":
    unittest.main()
