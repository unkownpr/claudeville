"""W8e madde 6: forgetting a small promise is personal. The rate follows the resident's temper
(the town file's innate words) and age, a promise to someone close slips less, and a promise
that may matter ("sonucu sana haber veririm") is never a small one. No model call."""

import datetime
import json
import unittest
from pathlib import Path
from types import SimpleNamespace as N
from unittest import mock

from persona import forgetting
from persona.prompt_template import claude_structure as cs

TOWN = json.loads((Path(__file__).resolve().parents[2] / "towns" / "cinarli.json").read_text("utf-8"))
T0 = datetime.datetime(2026, 12, 7, 10, 0)
TRIVIAL = ("sana çay getiririm", "kurabiye ikram edeceğim", "kitabı uğrayıp bırakırım",
           "bahçeye bakarım", "tarifi yazıp veririm")


def resident(person):
    return N(name=person["name"], innate=person["innate"], age=person["age"],
             temperament=person["temperament"])


def promise(what, minute):
    return {"what": what, "to": "Zehra Erdem", "done": False, "reminded": False,
            "at": T0 + datetime.timedelta(minutes=minute)}


def share(person, affection=0.0, n=500):
    name = person["name"]
    hits = sum(forgetting.forgets(name, promise(TRIVIAL[i % len(TRIVIAL)], i), resident(person),
                                  affection) for i in range(n))
    return hits / n


class WhatMattersTest(unittest.TestCase):
    def test_a_promise_to_report_back_is_not_a_small_one(self):
        for what in ("Sonucu sana haber veririm", "Cevabını yarın söylerim", "Ona bir cevap getiririm",
                     "Bir haber verirsem sana uğrarım"):
            self.assertFalse(forgetting.is_trivial(what), what)

    def test_the_small_favours_stay_small(self):
        for what in TRIVIAL + ("Sana simit getiririm", "Haberi gazeteden okurum"):
            self.assertTrue(forgetting.is_trivial(what), what)


class RateTest(unittest.TestCase):
    def test_the_average_resident_forgets_a_fifth_to_a_quarter(self):
        rates = [forgetting.rate_for(resident(c)) for c in TOWN["cast"]]
        self.assertTrue(0.20 <= sum(rates) / len(rates) <= 0.25, sum(rates) / len(rates))

    def test_the_rate_is_counted_over_real_draws(self):
        shares = {c["name"]: share(c) for c in TOWN["cast"]}
        mean = sum(shares.values()) / len(shares)
        self.assertTrue(0.18 <= mean <= 0.27, mean)
        for c in TOWN["cast"]:
            expected = forgetting.rate_for(resident(c))
            self.assertAlmostEqual(shares[c["name"]], expected, delta=0.06, msg=c["name"])
        self.assertLess(min(shares.values()), 0.15)
        self.assertGreater(max(shares.values()), 0.30)

    def test_the_meticulous_forget_less_and_the_scatterbrained_more(self):
        by_name = {c["name"]: c for c in TOWN["cast"]}
        tidy, scatty = by_name["Hasan Yılmaz"], by_name["Burak Yıldırım"]  # titiz / dalgın
        self.assertLess(share(tidy), 0.17)
        self.assertGreater(share(scatty), 0.33)

    def test_age_moves_it_both_ways(self):
        base = N(innate="sakin", age=40, temperament={})
        self.assertGreater(forgetting.rate_for(N(innate="sakin", age=75, temperament={})),
                           forgetting.rate_for(base))
        self.assertGreater(forgetting.rate_for(N(innate="sakin", age=17, temperament={})),
                           forgetting.rate_for(base))

    def test_a_close_friend_is_forgotten_less_often(self):
        person = TOWN["cast"][2]
        self.assertLess(forgetting.rate_for(resident(person), 0.5),
                        forgetting.rate_for(resident(person), 0.0))
        self.assertLess(share(person, affection=0.5), share(person))

    def test_the_rate_has_a_floor_and_a_ceiling(self):
        wild = N(innate="dalgın, unutkan", age=80, temperament={"forgetful": 5})
        calm = N(innate="titiz", age=40, temperament={"forgetful": 0.01})
        self.assertEqual(forgetting.rate_for(wild), forgetting.RATE_MAX)
        self.assertEqual(forgetting.rate_for(calm, 0.9), forgetting.RATE_MIN)

    def test_without_a_scratch_the_old_rate_is_the_base(self):
        self.assertEqual(forgetting.rate_for(), forgetting.FORGET_RATE)


class ReminderTest(unittest.TestCase):
    def pick(self, person):
        """A promise this resident forgets when the one promised to is a stranger and keeps when
        close: its draw sits between the two rates."""
        for i in range(2000):
            p = promise("sana çay getiririm", i)
            if forgetting.forgets(person["name"], p, resident(person)) and not forgetting.forgets(
                    person["name"], p, resident(person), 0.5):
                return p
        self.fail("no promise between the two rates")

    def test_a_close_friends_small_promise_is_still_reminded_on_time(self):
        person = TOWN["cast"][2]
        p = self.pick(person)
        s = resident(person)
        s.curr_time, s.promises = p["at"] + cs.PROMISE_REMIND, [p]
        persona = N(scratch=s)
        with mock.patch.object(cs.emotions, "relation", return_value=None):
            self.assertEqual(cs._promise_lines(s, persona), [], "a stranger's promise slipped")
        self.assertFalse(p["reminded"])
        with mock.patch.object(cs.emotions, "relation", return_value={"affection": 0.5}):
            lines = cs._promise_lines(s, persona)
        self.assertEqual(len(lines), 1)
        self.assertNotIn("aklından çıkmıştı", lines[0])


if __name__ == "__main__":
    unittest.main()
