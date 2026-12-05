"""WP25: the date-derived day line (weather, season, public holiday) and its place in town_news."""

import datetime
import os
import subprocess
import sys
import tempfile
import unittest

import outside
from persona import almanac, persist, places
from tests.test_outside_actions import ActionsBase

TOWN_NAME = "Çınarlı"
YEAR = [datetime.date(2023, 1, 1) + datetime.timedelta(days=i) for i in range(365)]
BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Pinned literal for a known date and town: the same in every process and every release.
PINNED = ("2023-11-08", "Bugün hava bulutlu ve serin, sonbahar.")


def lines(days, town=TOWN_NAME):
    return [almanac.day_line(d, town) for d in days]


class DayLineTest(unittest.TestCase):
    def test_same_date_same_line(self):
        for d in YEAR[::17]:
            self.assertEqual(almanac.day_line(d, TOWN_NAME), almanac.day_line(d, TOWN_NAME))
        d = datetime.date(2023, 3, 3)
        self.assertEqual(almanac.day_line(d, TOWN_NAME),
                         almanac.day_line(datetime.datetime(2023, 3, 3, 14, 30), TOWN_NAME))

    def test_pinned_literal_in_another_process(self):
        day, expected = PINNED
        self.assertEqual(almanac.day_line(datetime.date.fromisoformat(day), TOWN_NAME), expected)
        code = ("import datetime; from persona import almanac; "
                f"print(almanac.day_line(datetime.date.fromisoformat({day!r}), {TOWN_NAME!r}))")
        for seed in ("1", "2"):  # str hash() differs per process; the line must not
            out = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, text=True, check=True,
                                 capture_output=True, timeout=60,
                                 env={**os.environ, "PYTHONHASHSEED": seed})
            self.assertEqual(out.stdout.strip(), expected)

    def test_no_snow_in_summer_no_heat_in_january(self):
        summer = [d for d in YEAR if d.month in (7, 8)]
        self.assertFalse([x for x in lines(summer) if "karlı" in x])
        january = [d for d in YEAR if d.month == 1]
        self.assertFalse([x for x in lines(january) if "sıcak" in x])

    def test_the_year_has_variety_but_weather_comes_in_spells(self):
        year = lines(YEAR)
        weathers = {w for w in almanac.WEATHERS if any(f"hava {w}" in x for x in year)}
        self.assertGreaterEqual(len(weathers), 4)
        changes = sum(a != b for a, b in zip(year, year[1:]))
        self.assertLess(changes, 200)
        self.assertGreater(changes, 40)  # not one weather all year

    def test_holiday_names_the_day(self):
        line = almanac.day_line(datetime.date(2023, 10, 29), TOWN_NAME)
        self.assertIn("29 Ekim Cumhuriyet Bayramı", line)
        self.assertTrue(line.startswith("Bugün 29 Ekim Cumhuriyet Bayramı; hava "))
        for month, day in ((1, 1), (4, 23), (5, 1), (5, 19), (7, 15), (8, 30)):
            self.assertIn(f"{day} ", almanac.day_line(datetime.date(2023, month, day), TOWN_NAME))
        plain = almanac.day_line(datetime.date(2023, 10, 28), TOWN_NAME)
        self.assertTrue(plain.startswith("Bugün hava "))

    def test_no_weekday_and_one_short_line(self):
        for x in lines(YEAR[::7]):
            self.assertNotIn("\n", x)
            self.assertLess(len(x), 120)
            for weekday in ("pazartesi", "salı", "cuma", "pazar"):
                self.assertNotIn(weekday, x.lower())


class NewsTest(ActionsBase):
    def setUp(self):
        super().setUp()
        self.server.curr_time = datetime.datetime(2023, 2, 13, 8)
        self.line = almanac.day_line(self.server.curr_time.date(), "t")

    def refresh(self):
        self.desk.apply_pending(self.server)

    def test_active_registry_gives_everyone_the_line_outside_town_news(self):
        self.refresh()
        for p in (self.A, self.B, self.C):
            self.assertEqual(p.scratch.day_line, self.line)
            self.assertEqual(p.scratch.town_news, [])
        self.run_cmd({"type": "event", "text": "Akşam pazarı kuruluyor"})
        for p in (self.A, self.B, self.C):
            self.assertEqual(p.scratch.day_line, self.line)
            self.assertEqual(len(p.scratch.town_news), 1)
            self.assertIn("Akşam pazarı kuruluyor", p.scratch.town_news[0])
            self.assertNotIn(self.line, p.scratch.town_news)

    def test_no_registry_empty_line(self):
        places.set_active(None)
        self.refresh()
        for p in (self.A, self.B, self.C):
            self.assertEqual(p.scratch.day_line, "")
            self.assertEqual(p.scratch.town_news, [])

    def test_the_line_is_not_an_event(self):
        self.refresh()
        self.refresh()
        self.assertIsNone(self.C.scratch.town_due)  # the sleeper is not woken
        for p in (self.A, self.B):
            self.assertIsNone(p.scratch.town_due)  # nobody is asked because of the weather
        self.assertEqual(self.desk.feed_after(0), [])
        self.assertEqual(self.desk.events, [])
        self.assertEqual(self.desk.public_events(), [])

    def test_events_announce_and_cancel_as_before(self):
        self.run_cmd({"type": "event", "text": "bir"})
        self.run_cmd({"type": "event", "text": "iki"})
        self.assertEqual([i["type"] for i in self.desk.feed_after(0)], ["event", "event"])
        self.assertFalse(self.desk.submit({"type": "event", "text": "üç"})[0])
        self.assertIsNone(self.C.scratch.town_due)
        self.assertTrue(self.B.scratch.town_due)
        self.run_cmd({"type": "event_cancel", "id": 1})
        self.assertEqual(len(self.B.scratch.town_news), 1)
        self.run_cmd({"type": "event_cancel", "id": 2})
        self.assertEqual(self.B.scratch.town_news, [])
        self.assertEqual(self.B.scratch.day_line, self.line)
        self.assertEqual([i["type"] for i in self.desk.feed_after(0)],
                         ["event", "event", "event_cancel", "event_cancel"])

    def test_the_line_follows_the_date_at_midnight(self):
        self.refresh()
        before = self.B.scratch.day_line
        self.server.curr_time = datetime.datetime(2023, 2, 13, 23, 50)
        self.refresh()
        self.assertEqual(self.B.scratch.day_line, before)  # steady through the day
        seen = set()
        for days in range(1, 40):
            day = datetime.datetime(2023, 2, 13) + datetime.timedelta(days=days)
            self.server.curr_time = day
            self.refresh()
            self.assertEqual(self.B.scratch.day_line, almanac.day_line(day.date(), "t"))
            seen.add(self.B.scratch.day_line)
        self.assertGreater(len(seen), 1)

    def test_the_line_is_derived_not_saved(self):
        self.assertNotIn("day_line", persist.STATE_KEYS)
        self.refresh()
        saved = self.B.scratch.day_line
        self.B.scratch.day_line = ""  # what a load leaves: the field is not restored
        reborn = outside.Desk(tempfile.mkdtemp(dir=self.dir), self.server)  # a resumed run
        reborn.apply_pending(self.server)
        self.assertEqual(self.B.scratch.day_line, saved)  # rebuilt at the first step

class DateLineTest(unittest.TestCase):
    """The weather rides on the prompt's date line; without it the line is byte-identical."""

    def _scratch(self, **kw):
        import datetime
        import types
        return types.SimpleNamespace(curr_time=datetime.datetime(2023, 11, 8, 9, 0),
                                     currently="", daily_req=[], **kw)

    def test_weather_follows_the_date(self):
        from persona.prompt_template import claude_structure as cs
        bare = cs.date_line(self._scratch())
        self.assertEqual(cs.date_line(self._scratch(day_line="")), bare)
        self.assertEqual(cs.date_line(self._scratch(day_line="Bugün hava bulutlu ve serin, sonbahar.")),
                         bare + " Bugün hava bulutlu ve serin, sonbahar.")


if __name__ == "__main__":
    unittest.main()
