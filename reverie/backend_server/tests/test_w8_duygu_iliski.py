"""W8b: the town day seeds feelings, a grudge drives behaviour, the night hands a feeling on.

Pure code and the in-memory limbic store: no model call (FakeLLM only where the diary runs).
"""

import asyncio
import datetime
import os
import tempfile
import unittest
from unittest import mock

from persona.memory_structures.scratch import Scratch
from persona import almanac, diary, emotions, heart, places, reflect
from persona.persona import Persona
from tests.fakes import FakeLLM
from tests.test_emotions_money_needs import FreshMinds, praise
from tests.test_gunluk import ENTRY, DiaryTestCase, sleeper
from tests.test_persona import make_persona

MON = datetime.datetime(2023, 2, 13)  # a Monday


def at(hour, minute=0, days=0):
    return MON.replace(hour=hour, minute=minute) + datetime.timedelta(days=days)


SECTORS = {"Çınarlı Okulu": {}, "Arasta": {"outdoor": True}, "Öğrenci Yurdu": {"private": True}}
SHIFT = {"at": "Çınarlı Okulu", "from": "09:00", "to": "15:00", "days": [0, 1, 2, 3, 4]}


class World(FreshMinds):
    def setUp(self):
        super().setUp()
        saved = places.active()
        places.set_active(places.Registry({"town": "Çınarlı", "sectors": SECTORS}))
        self.addCleanup(places.set_active, saved)

    def person(self, name="Burak Yıldırım", when=None, address=None, temperament=None, shifts=True):
        p = make_persona(name)
        s = p.scratch
        s.curr_time = when or at(9, 40)
        s.act_address = address or "the Ville:Öğrenci Yurdu:oda:yatak"
        s.act_description = "oturuyor"
        s.job = {"shifts": [SHIFT]} if shifts else {}
        s.temperament = temperament or {}
        return p

    def mood(self, p):
        return emotions.mind(p).state.mood["p"]

    def advance(self, p, **kw):
        p.scratch.curr_time += datetime.timedelta(**kw)

    def set_rel(self, p, who, **fields):
        m = emotions.mind(p)
        emotions.feel(p, [praise(who)], present={who})  # creates the relationship
        m.set_relationship(who, **fields)

    def befriend(self, p, who, times=8):
        """Kind things two hours apart, each its own words: affection grows."""
        for i in range(times):
            self.advance(p, hours=2)
            emotions.feel(p, [{"event": "kindness", "summary": f"{who} yardım etti {i}",
                               "valence": 0.8, "intensity": 0.8, "agency": "other",
                               "target": who}], present={who})


class SeedTest(World):
    """Madde 2: events of the day become feelings."""

    def test_late_for_the_shift_seeds_a_bad_feeling_once(self):
        p = self.person()  # 09:40, shift began 09:00, still at the dorm
        before = self.mood(p)
        heart.tick(p)
        self.assertLess(self.mood(p), before)
        n = p._heart["neg"]
        self.advance(p, minutes=5)
        heart.tick(p)
        self.assertEqual(p._heart["neg"], n)  # once a day
        self.assertEqual(n, 1)

    def test_on_time_at_the_shift_place_is_not_late(self):
        p = self.person(address="the Ville:Çınarlı Okulu:sınıf:sıra")
        before = self.mood(p)
        heart.tick(p)
        self.assertEqual(p._heart["neg"], 0)
        self.assertGreaterEqual(self.mood(p), before)

    def test_late_helper_needs_the_shift_to_be_on_and_not_nearly_over(self):
        p = self.person(when=at(9, 10))
        self.assertIsNone(heart.late_for_shift(p.scratch))  # 10 min in: not yet
        p.scratch.curr_time = at(9, 40)
        self.assertEqual(heart.late_for_shift(p.scratch), (40, "Çınarlı Okulu"))
        p.scratch.curr_time = at(14, 45)  # last half hour
        self.assertIsNone(heart.late_for_shift(p.scratch))
        p.scratch.curr_time = at(9, 40, days=5)  # Saturday
        self.assertIsNone(heart.late_for_shift(p.scratch))

    def test_rain_outdoors_seeds_after_a_quarter_hour(self):
        p = self.person(when=at(11, 0), address="the Ville:Arasta:meydan:bank", shifts=False)
        with mock.patch.object(almanac, "weather_of", return_value=("yağmurlu", "serin")):
            heart.tick(p)
            self.assertEqual(p._heart["neg"], 0)
            self.advance(p, minutes=16)
            before = self.mood(p)
            heart.tick(p)
        self.assertEqual(p._heart["neg"], 1)
        self.assertLess(self.mood(p), before)

    def test_dry_weather_or_indoors_seeds_nothing_bad(self):
        p = self.person(when=at(11, 0), address="the Ville:Arasta:meydan:bank", shifts=False)
        q = self.person("Cemal", when=at(11, 0), address="the Ville:Çınarlı Okulu:sınıf:sıra",
                        shifts=False)
        with mock.patch.object(almanac, "weather_of", return_value=("yağmurlu", "serin")):
            for who in (p, q):
                heart.tick(who)
                self.advance(who, minutes=20)
                heart.tick(who)
        self.assertEqual(p._heart["neg"], 1)
        self.assertEqual(q._heart["neg"], 0)  # a classroom is not out in the rain

    def test_a_fine_day_outdoors_is_a_good_seed(self):
        p = self.person(when=at(11, 0), address="the Ville:Arasta:meydan:bank", shifts=False)
        with mock.patch.object(almanac, "weather_of", return_value=("açık", "ılık")):
            heart.tick(p)
            self.advance(p, minutes=20)
            heart.tick(p)
        self.assertEqual((p._heart["neg"], p._heart["pos"]), (0, 1))

    def test_a_promise_not_kept_is_felt_and_the_moment_is_not_asked_again(self):
        p = self.person(shifts=False)
        emotions.note_moment(p, "Kemal saat 09:00 randevusuna gelmedi")
        before = self.mood(p)
        self.assertTrue(heart.seed_promise(p, "Kemal Aydın", came=True))
        self.assertLess(self.mood(p), before)
        self.assertEqual(emotions.moment_line(p), "")  # felt: nothing left to ask
        self.assertFalse(heart.seed_promise(p, "Kemal Aydın", came=True))  # once a day

    def test_a_rise_of_resentment_nobody_named_is_a_hurt(self):
        p = self.person(shifts=False)
        self.set_rel(p, "Kemal Aydın", resentment=0.0)
        heart.tick(p)
        self.assertEqual(p._heart["neg"], 0)
        self.advance(p, minutes=30)
        emotions.mind(p).set_relationship("Kemal Aydın", resentment=0.4)
        heart.tick(p)
        self.assertEqual(p._heart["neg"], 1)

    def test_a_named_feeling_is_not_doubled_by_a_hurt_seed(self):
        p = self.person(shifts=False)
        self.set_rel(p, "Kemal Aydın", resentment=0.0)
        heart.tick(p)
        emotions.feel(p, [{"event": "insult", "summary": "bana bağırdı", "valence": -0.8,
                           "intensity": 0.8, "agency": "other", "target": "Kemal Aydın"}],
                      present={"Kemal Aydın"})
        heart.tick(p)
        self.assertEqual(p._heart["neg"], 0)

    def test_a_gift_is_good_news(self):
        p = self.person(shifts=False)
        before = self.mood(p)
        self.assertTrue(heart.seed_gift(p, 50))
        self.assertGreater(self.mood(p), before)

    def test_a_warm_talk_with_a_friend_is_a_good_seed(self):
        p = self.person(shifts=False)
        self.befriend(p, "Kemal Aydın", 6)
        self.assertGreaterEqual(emotions.relation(p, "Kemal Aydın")["affection"], 0.2)
        p._heard_from = {"Kemal Aydın": [(p.scratch.curr_time, "Günaydın")]}
        heart.tick(p, present={"Kemal Aydın"})
        self.assertEqual(p._heart["pos"], 1)

    def test_a_long_absence_of_a_friend_is_missed_once(self):
        p = self.person(shifts=False)
        self.befriend(p, "Kemal Aydın", 8)
        self.assertGreaterEqual(emotions.relation(p, "Kemal Aydın")["affection"], 0.25)
        self.advance(p, days=3)
        p._heart = None
        heart.tick(p)
        self.assertEqual(p._heart["neg"], 1)
        self.assertIn("miss", p._heart["done"])

    def test_no_seed_without_a_town_or_asleep(self):
        places.set_active(None)
        p = self.person()
        self.assertEqual(heart.tick(p), [])
        self.assertFalse(hasattr(p, "_heart"))
        places.set_active(places.Registry({"town": "Çınarlı", "sectors": SECTORS}))
        p.scratch.act_description = "yatakta uyuyor"
        p.scratch.temperament = {"sleep_hours": [1, 10]}
        self.assertEqual(heart.tick(p), [])
        self.assertFalse(hasattr(p, "_heart"))

    def test_temperament_sets_the_strength(self):
        touchy = self.person("Hasan", temperament={"reactivity": 1.4, "negative_sensitivity": 1.4})
        calm = self.person("Recep", temperament={"reactivity": 0.6, "negative_sensitivity": 0.6})
        drops = []
        for p in (touchy, calm):
            before = self.mood(p)
            heart.tick(p)
            drops.append(before - self.mood(p))
        self.assertGreater(drops[0], drops[1] * 1.5)
        self.assertGreater(drops[1], 0)


class DayMixTest(World):
    """The mix of a day: counted over many resident-days with the real seed caps and limbic
    (circumstances come from a seeded draw: 15% late, 30% of days out after work, 70% talk, so
    the rates are assumptions; the caps and the limbic effect are the real code)."""

    def test_days_are_mixed_not_grey(self):
        names = ["Hasan Yılmaz", "Recep Şen", "Burak Yıldırım", "Cemal Aydın", "Halil Korkmaz",
                 "Zehra Doğan"]
        bad_days = good_days = quiet_days = total = 0
        worst, kinds = {}, {}
        for day in range(20):
            weather, feel = almanac.weather_of((MON + datetime.timedelta(days=day)).date(),
                                               "Çınarlı")
            for name in names:
                p = self.person(name, when=at(9, 0, days=day), shifts=True)
                late = almanac._draw("late", name, day) < 0.15
                p.scratch.act_address = ("the Ville:Öğrenci Yurdu:oda:yatak" if late
                                         else "the Ville:Çınarlı Okulu:sınıf:sıra")
                outside = almanac._draw("out", name, day) < 0.3
                promise = almanac._draw("promise", name, day) < 0.1
                gift = almanac._draw("gift", name, day) < 0.1
                chats = almanac._draw("chat", name, day) < 0.7
                for minute in range(0, 9 * 60, 15):  # 09:00-18:00
                    p.scratch.curr_time = at(9, 0, days=day) + datetime.timedelta(minutes=minute)
                    if minute >= 6 * 60:  # after the shift (09:00-15:00)
                        p.scratch.act_address = ("the Ville:Arasta:meydan:bank" if outside
                                                 else "the Ville:Çınarlı Okulu:sınıf:sıra")
                    if chats and minute % 120 == 0:
                        emotions.hear(p, [("Kemal Aydın", "Günaydın, nasılsın?")])
                    heart.tick(p)
                if promise:
                    heart.seed_promise(p, "Kemal Aydın", came=True)
                if gift:
                    heart.seed_gift(p, 50)
                st = p._heart
                for key in st["done"]:
                    kinds[key.split("@")[0]] = kinds.get(key.split("@")[0], 0) + 1
                total += 1
                bad_days += bool(st["neg"])
                good_days += bool(st["pos"])
                quiet_days += not (st["neg"] or st["pos"])
                worst[name] = max(worst.get(name, 0), st["neg"])
        self.assertEqual(total, 120)
        # printed for the report: real numbers of this simulation
        print(f"\n  gün karışımı: {total} sakin-gün; kötü tohumlu {bad_days}, iyi tohumlu "
              f"{good_days}, sessiz {quiet_days}; türler {kinds}")
        self.assertLessEqual(max(worst.values()), heart.NEG_PER_DAY)  # never a grey day
        self.assertGreater(bad_days / total, 0.15)  # a day moves people ...
        self.assertLess(bad_days / total, 0.75)      # ... but not everyone, always
        self.assertGreater(good_days / total, 0.15)  # good days exist as well
        neg = sum(kinds.get(k, 0) for k in ("late", "lonely", "promise", "weather", "miss", "hurt"))
        pos = sum(kinds.get(k, 0) for k in ("done", "gift", "warm", "fine"))
        print(f"  kötü tohum payı: {neg / (neg + pos):.2f} ({neg} kötü, {pos} iyi)")
        self.assertGreater(neg / (neg + pos), 0.15)
        self.assertLess(neg / (neg + pos), 0.45)


class GrudgeTest(World):
    """Madde 3: resentment and affection turn into behaviour."""

    def blocks(self, p, who, days=1):
        out = []
        for d in range(days):
            for hour in range(8, 24, heart.AWAY_BLOCK_H):
                p.scratch.curr_time = at(hour, 0, days=d)
                out.append(heart.keeps_away(p, who))
        return out

    def test_no_grudge_no_keeping_away(self):
        p = self.person(shifts=False)
        self.set_rel(p, "Kemal Aydın", resentment=0.1)
        self.assertFalse(any(self.blocks(p, "Kemal Aydın", days=10)))
        self.assertFalse(heart.keeps_away(p, "Yabancı"))  # nobody known

    def test_a_grudge_keeps_them_away_most_of_the_time_never_always(self):
        p = self.person(shifts=False)
        self.set_rel(p, "Kemal Aydın", resentment=0.7)
        got = self.blocks(p, "Kemal Aydın", days=30)
        share = sum(got) / len(got)
        print(f"\n  küs (kırgınlık 0.7): yaklaşmama payı {share:.2f} ({len(got)} blok)")
        self.assertGreater(share, 0.6)
        self.assertLess(share, 1.0)  # some blocks let them through: no lock
        self.assertEqual(got, self.blocks(p, "Kemal Aydın", days=30))  # reproducible

    def test_affection_softens_and_a_bigger_grudge_hardens(self):
        a, b = self.person("Hasan", shifts=False), self.person("Recep", shifts=False)
        self.set_rel(a, "Kemal Aydın", resentment=0.3, affection=0.8)
        self.set_rel(b, "Kemal Aydın", resentment=0.3, affection=0.0)
        self.assertLess(sum(self.blocks(a, "Kemal Aydın", 30)),
                        sum(self.blocks(b, "Kemal Aydın", 30)))

    def test_the_grudge_thaws_with_time(self):
        p = self.person(shifts=False)
        self.set_rel(p, "Kemal Aydın", resentment=0.9)
        p.scratch.curr_time = at(12)
        self.assertGreater(emotions.relation(p, "Kemal Aydın")["resentment"], 0.8)
        for day in range(1, 10):
            p.scratch.curr_time = at(12, days=day)
            emotions.mind(p).tick(p.scratch.curr_time.timestamp())
        self.assertLess(emotions.relation(p, "Kemal Aydın")["resentment"], heart.RESENT_AT)
        self.assertFalse(any(self.blocks(p, "Kemal Aydın", days=1)))

    def test_a_warm_contact_lowers_the_grudge(self):
        p = self.person(shifts=False)
        self.set_rel(p, "Kemal Aydın", resentment=0.5)
        before = emotions.relation(p, "Kemal Aydın")["resentment"]
        self.befriend(p, "Kemal Aydın", 4)
        self.assertLess(emotions.relation(p, "Kemal Aydın")["resentment"], before - 0.1)

    def test_missing_them_wins_over_the_grudge(self):
        p = self.person(shifts=False)
        self.set_rel(p, "Kemal Aydın", resentment=0.9)
        m = emotions.mind(p)
        m.state.intents.append({"id": 7, "kind": "reach_out", "target": "Kemal Aydın",
                                "created": 0, "expires": 1e12, "status": "pending",
                                "urgency": 1})
        self.assertFalse(any(self.blocks(p, "Kemal Aydın", days=3)))

    def test_may_approach_refuses_and_says_why(self):
        p = self.person(shifts=False)
        self.set_rel(p, "Kemal Aydın", resentment=1.0)
        refused = 0
        for d in range(20):
            for hour in range(8, 24, heart.AWAY_BLOCK_H):
                p.scratch.curr_time = at(hour, 0, days=d)
                p._notes = []
                if Persona._may_approach(p, "Kemal Aydın") is None:
                    refused += 1
                    self.assertEqual(p._notes, [heart.away_note("Kemal Aydın")])
        self.assertGreater(refused, 20)

    def test_a_talk_with_a_grudge_is_cut_short(self):
        p = self.person(shifts=False)
        self.set_rel(p, "Kemal Aydın", resentment=0.6)
        self.set_rel(p, "Zehra Doğan", resentment=0.0)
        self.assertTrue(heart.talk_short(p, ["Kemal Aydın"]))
        self.assertFalse(heart.talk_short(p, ["Zehra Doğan"]))
        self.assertFalse(heart.talk_short(p, []))

    def test_a_chance_to_make_up(self):
        a, b = self.person("Hasan", shifts=False), self.person("Kemal Aydın", shifts=False)
        town = {"Hasan": a, "Kemal Aydın": b}
        self.set_rel(b, "Hasan", resentment=0.5)  # Kemal holds a grudge against Hasan
        line, = heart.amends_lines(a, ["Kemal Aydın"], town)
        self.assertIn("Kemal", line)
        self.assertIn("gönlünü", line)
        self.set_rel(a, "Kemal Aydın", resentment=0.4, affection=0.5)  # and Hasan against Kemal
        self.assertTrue(heart.amends_lines(b, ["Hasan"], town))
        self.assertEqual(heart.amends_lines(a, [], town), [])


class NightCarryTest(DiaryTestCase):
    NIGHT = ENTRY + "\nNOT: Klaus yorgundu. (emin)\nYARIN: Isabella'nın sözü içime oturdu (kötü)"

    def test_split_hides_the_line_and_keeps_the_rest(self):
        text, notes, verdicts = reflect.split(self.NIGHT)
        self.assertEqual(text, ENTRY)
        self.assertEqual(notes, [("Klaus yorgundu", True)])
        self.assertEqual(verdicts, {})
        self.assertEqual(reflect.split(ENTRY + "\nYARIN: iyiyim (iyi)")[0], ENTRY)

    def test_carry_reads_the_mark_not_the_words(self):
        self.assertEqual(reflect.carry(self.NIGHT), ("Isabella'nın sözü içime oturdu", -1))
        self.assertEqual(reflect.carry(ENTRY + "\nyarın - Maria ile buluşacağım için heyecanlıyım "
                                       "(İyi)."), ("Maria ile buluşacağım için heyecanlıyım", 1))
        self.assertIsNone(reflect.carry(ENTRY + "\nYARIN: bir şey var"))  # no sign: not guessed
        self.assertIsNone(reflect.carry(ENTRY))
        self.assertIsNone(reflect.carry(None))

    def test_the_diary_prompt_asks_for_it(self):
        p = sleeper()
        self.assertIn("YARIN:", diary.build_diary_prompt(p))

    def test_the_night_stores_it_and_the_morning_files_it_once(self):
        p = sleeper()
        saved = places.active()
        places.set_active(places.Registry({"town": "Çınarlı", "sectors": SECTORS}))
        self.addCleanup(places.set_active, saved)
        with FakeLLM([self.NIGHT]):
            asyncio.run(p._write_diary())
        nf = p.scratch.night_feeling
        self.assertEqual((nf["text"], nf["valence"]), ("Isabella'nın sözü içime oturdu", -1))
        p.scratch.act_description = "oturuyor"
        before = emotions.mind(p).state.mood["p"]
        heart.tick(p)  # the same evening: not yet
        self.assertEqual(emotions.mind(p).state.mood["p"], before)
        p.scratch.curr_time = at(8, 0, days=1)
        lines = heart.tick(p)
        self.assertEqual(lines, ['Dünden kalan his: "Isabella\'nın sözü içime oturdu"'])
        after = emotions.mind(p).state.mood["p"]
        self.assertLess(after, before)
        p.scratch.curr_time = at(8, 30, days=1)
        self.assertEqual(len(heart.tick(p)), 1)  # still shown ...
        self.assertAlmostEqual(emotions.mind(p).state.mood["p"], after, delta=0.05)  # ... not filed again
        p.scratch.curr_time = at(12, 30, days=1)
        self.assertEqual(heart.tick(p), [])  # fades from the page
        p.scratch.curr_time = at(8, 0, days=3)
        heart.tick(p)
        self.assertIsNone(p.scratch.night_feeling)  # a stale one is dropped

    def test_it_survives_a_save(self):
        p = make_persona("Maria")
        p.scratch.night_feeling = {"night": "2023-02-13", "text": "x", "valence": 1}
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "scratch.json")
            p.scratch.save(path)
            self.assertEqual(Scratch(path).night_feeling["text"], "x")


if __name__ == "__main__":
    unittest.main()
