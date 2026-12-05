"""W8c madde 10: a trivial promise is forgotten by a seeded draw and remembered late with a
room for an excuse; an important promise and an appointment stay. No model calls."""

import datetime
import unittest
from types import SimpleNamespace as N

from persona import forgetting
from persona.prompt_template import claude_structure as cs

T0 = datetime.datetime(2026, 12, 7, 10, 0)


def promise(what, to="Zehra Erdem", at=T0):
    return {"what": what, "to": to, "at": at, "done": False, "reminded": False}


def scratch(promises, now, name="Hasan Yılmaz"):
    return N(name=name, curr_time=now, promises=promises)


class ForgetTest(unittest.TestCase):
    def test_draw_is_the_same_every_time(self):
        p = promise("Yarın çay getiririm")
        self.assertEqual([forgetting.forgets("Hasan", p) for _ in range(5)],
                         [forgetting.forgets("Hasan", p)] * 5)

    def test_rate_is_the_one_constant(self):
        hits = sum(forgetting.forgets("Hasan", promise("çay getiririm", at=T0 + datetime.timedelta(minutes=i)))
                   for i in range(400))
        self.assertTrue(0.6 * forgetting.FORGET_RATE * 400 < hits < 1.4 * forgetting.FORGET_RATE * 400, hits)

    def test_important_promises_are_never_forgotten(self):
        for what in ("Saat 5'te sana uğrarım", "Borcumu yarın öderim", "İlacını getiririm",
                     "Mutlaka gelirim", "15:30'da orada olurum", "Parayı getiririm"):
            with self.subTest(what=what):
                self.assertFalse(forgetting.is_trivial(what))
                self.assertFalse(forgetting.forgets("Hasan", promise(what)))

    def test_small_favours_are_trivial(self):
        for what in ("Sana çay getiririm", "Kurabiye ikram edeceğim"):
            self.assertTrue(forgetting.is_trivial(what))


class ReminderTest(unittest.TestCase):
    def find(self, trivial):
        """A trivial promise the draw forgets (trivial) or keeps (not trivial), by its time."""
        for i in range(500):
            p = promise("sana çay getiririm", at=T0 + datetime.timedelta(minutes=i % 60, seconds=i))
            if forgetting.forgets("Hasan Yılmaz", p) == trivial:
                return p
        raise AssertionError("no such promise")

    def test_kept_promise_is_reminded_after_thirty_minutes_as_before(self):
        p = self.find(False)
        s = scratch([p], p["at"] + cs.PROMISE_REMIND)
        lines = cs._promise_lines(s)
        self.assertEqual(len(lines), 1)
        self.assertNotIn("aklından çıkmıştı", lines[0])

    def test_forgotten_promise_is_silent_then_comes_back_with_an_excuse(self):
        p = self.find(True)
        early = scratch([p], p["at"] + cs.PROMISE_REMIND + datetime.timedelta(minutes=5))
        self.assertEqual(cs._promise_lines(early), [])
        self.assertFalse(p["reminded"])
        late = scratch([p], p["at"] + forgetting.LATE_RECALL)
        lines = cs._promise_lines(late)
        self.assertEqual(len(lines), 1)
        self.assertIn("aklından çıkmıştı", lines[0])
        self.assertIn("özür", lines[0])
        self.assertEqual(cs._promise_lines(late), [], "once")

    def test_forgotten_promise_is_not_recalled_the_next_day(self):
        p = self.find(True)
        s = scratch([p], p["at"] + datetime.timedelta(days=1))
        self.assertEqual(cs._promise_lines(s), [])


if __name__ == "__main__":
    unittest.main()
