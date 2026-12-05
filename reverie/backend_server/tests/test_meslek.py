"""Shift wages (WP10): a shift pays by presence at the shift's sector during its hours,
silently; the old word-based wage is untouched. No real Claude calls."""

import datetime
import unittest
from types import SimpleNamespace as N

from persona import money

MON = datetime.datetime(2023, 2, 13, 10, 0)  # a Monday
MIN = datetime.timedelta(minutes=1)
SHOP = "Çınarlı:Fırın:dükkân:tezgâh"
SHIFT = {"at": "Fırın", "from": "08:00", "to": "16:00", "days": [0, 1, 2, 3, 4], "wage": 60}


def worker(act, address=SHOP, at=MON, job=None, **kw):
    s = N(name="Ayşe", money=500.0, money_time=at, money_last_paid=None, act_description=act,
          act_address=address, act_start_time=at, living_area="Çınarlı:Ev:oda",
          planned_path=[], on_site=True, curr_time=at,
          job=job if job is not None else {"title": "Çırak", "shifts": [SHIFT]})
    for key, value in kw.items():
        setattr(s, key, value)
    return s


def step(s, act, minutes=30, address=None):
    s.curr_time += minutes * MIN
    s.act_description = act
    if address:
        s.act_address = address
    money.update(s, {})


class ShiftWageTest(unittest.TestCase):
    def test_present_in_the_shift_is_paid_per_minute(self):
        s = worker("hamur yoğuruyor")
        step(s, "hamur yoğuruyor", 30)
        self.assertAlmostEqual(s.money, 530.0)
        self.assertIsNone(getattr(s, "money_spent", None))
        self.assertFalse(getattr(s, "money_ledger", None))

    def test_walking_pays_nothing(self):
        s = worker("hamur yoğuruyor")
        s.planned_path = [(1, 1)]
        step(s, "hamur yoğuruyor", 30)
        self.assertEqual(s.money, 500.0)
        s2 = worker("fırına yürüyor")
        step(s2, "fırına yürüyor", 30)
        self.assertEqual(s2.money, 500.0)

    def test_toilet_pays_nothing(self):
        s = worker("tuvalete gidiyor")
        step(s, "tuvalete gidiyor", 30)
        self.assertEqual(s.money, 500.0)

    def test_sleep_pays_nothing(self):
        s = worker("yatakta uyuyor")
        step(s, "yatakta uyuyor", 30)
        self.assertEqual(s.money, 500.0)

    def test_elsewhere_pays_nothing(self):
        s = worker("hamur yoğuruyor", address="Çınarlı:Meydan:çeşme")
        step(s, "hamur yoğuruyor", 30)
        self.assertEqual(s.money, 500.0)

    def test_outside_the_shift_hours_or_days_pays_nothing(self):
        late = worker("hamur yoğuruyor", at=datetime.datetime(2023, 2, 13, 17, 0))
        step(late, "hamur yoğuruyor", 30)
        sunday = worker("hamur yoğuruyor", at=datetime.datetime(2023, 2, 19, 10, 0))
        step(sunday, "hamur yoğuruyor", 30)
        self.assertEqual((late.money, sunday.money), (500.0, 500.0))

    def test_only_the_minutes_inside_the_shift_count(self):
        s = worker("hamur yoğuruyor", at=datetime.datetime(2023, 2, 13, 15, 40))
        step(s, "hamur yoğuruyor", 30)  # 15:40-16:10, 20 minutes inside
        self.assertAlmostEqual(s.money, 520.0)

    def test_shift_ignores_service_words(self):
        s = worker("hiçbir şey yapmıyor, ekmek diziyor")
        step(s, "hiçbir şey yapmıyor, ekmek diziyor", 60)
        self.assertAlmostEqual(s.money, 560.0)

    def test_legacy_words_wage_is_unchanged(self):
        job = {"title": "dev", "words": ["kodlama"], "wage_per_hour": 30}
        s = worker("kodlama yapıyor", address="Çınarlı:Ev:masa", job=job)
        step(s, "kodlama yapıyor", 60)
        self.assertAlmostEqual(s.money, 530.0)
        idle = worker("kitap okuyor", address="Çınarlı:Ev:masa", job=job)
        step(idle, "kitap okuyor", 60)
        self.assertEqual(idle.money, 500.0)

    def test_daily_income_and_rent_still_apply_with_shifts(self):
        job = {"shifts": [SHIFT], "daily_income": 100, "rent_per_day": 40}
        s = worker("uyuyor", at=datetime.datetime(2023, 2, 13, 23, 50), job=job,
                   address="Çınarlı:Ev:oda")
        step(s, "uyuyor", 20)
        self.assertAlmostEqual(s.money, 560.0)


if __name__ == "__main__":
    unittest.main()
