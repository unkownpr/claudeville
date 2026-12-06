"""W8a: a late worker is told, getting ready is not repeated, a shop has hours (and an
owner who is there), a holiday has no shifts, rain and snow change the stroll. No model call."""

import datetime
import unittest
from types import SimpleNamespace as N

from persona import almanac, money, places, work
from persona.prompt_template import claude_structure as cs
from tests.test_emotions_money_needs import FreshMinds
from tests.test_persona import make_persona

DAY = datetime.datetime(2026, 12, 8, 0, 0)  # a Tuesday, no holiday
MIN = datetime.timedelta(minutes=1)
DATA = {"town": "Çınarlı", "sectors": {
    "Has Fırın": {"shop": True, "food": True, "service": "counter"},
    "Şen Bakkal": {"shop": True, "service": "counter"},
    "Arasta": {}, "Yılmazların evi": {"private": True}}}
BAKERY = "Çınarlı:Has Fırın:ana oda:tezgâh"
HOME = "Çınarlı:Yılmazların evi:ana oda:yatak"
SHOPS = "Çınarlı:Şen Bakkal:ana oda:tezgâh"
BAKER_JOB = {"title": "fırıncı", "owns": ["Has Fırın"], "daily_income": 100, "rent_per_day": 60,
             "shifts": [{"at": "Has Fırın", "from": "05:30", "to": "12:30",
                         "days": [0, 1, 2, 3, 4, 5], "wage": 0}]}
GROCER_JOB = {"title": "bakkal", "owns": ["Şen Bakkal"], "daily_income": 90, "rent_per_day": 0,
              "shifts": [{"at": "Şen Bakkal", "from": "08:00", "to": "13:00",
                          "days": [0, 1, 2, 3, 4, 5], "wage": 0}]}


def at(h, m=0, day=DAY):
    return day.replace(hour=h, minute=m)


def body(name, job, address, when, act="çalışıyor"):
    return N(name=name, job=job, act_address=address, act_description=act, curr_time=when,
             money=1000.0, money_time=when, money_last_paid=None, act_start_time=when,
             living_area="Çınarlı:Yılmazların evi:ana oda", planned_path=[], on_site=True)


class Town(unittest.TestCase):
    def setUp(self):
        saved = (dict(money.OWNERS), dict(money.TILLS), dict(money._people),
                 dict(money._pending_income), places.active())
        money.OWNERS.clear()
        money.OWNERS.update({"Has Fırın": "Hasan", "Şen Bakkal": "Recep"})
        money.set_tills({})
        money._people.clear()
        money._pending_income.clear()
        places.set_active(places.Registry(DATA))

        def restore():
            money.OWNERS.clear()
            money.OWNERS.update(saved[0])
            money.set_tills(saved[1])
            money._people.clear()
            money._people.update(saved[2])
            money._pending_income.clear()
            money._pending_income.update(saved[3])
            places.set_active(saved[4])
        self.addCleanup(restore)

    def see(self, scratch):
        money._people[scratch.name] = scratch
        return scratch


class LateForShiftTest(Town):
    def test_a_resident_at_home_forty_minutes_into_the_shift_is_told(self):
        s = body("Hasan", BAKER_JOB, HOME, at(6, 10), "kıyafetlerini giyiniyor")
        self.assertEqual(work.late_minutes(s), ("Has Fırın", 40))
        self.assertEqual(len(work.shift_lines(s)), 1)
        self.assertIn("40 dk önce başladı", work.shift_lines(s)[0])
        self.assertIn("hâlâ orada değilsin", work.shift_lines(s)[0])

    def test_nothing_before_the_shift_on_the_way_at_the_post_or_within_the_grace(self):
        self.assertEqual(work.shift_lines(body("Hasan", BAKER_JOB, HOME, at(5, 0))), [])
        self.assertEqual(work.shift_lines(body("Hasan", BAKER_JOB, BAKERY, at(6, 10))), [])
        self.assertEqual(work.shift_lines(body("Hasan", BAKER_JOB, HOME, at(5, 36))), [])
        self.assertEqual(work.shift_lines(body("Halime", {"shifts": []}, HOME, at(6, 10))), [])

    def test_a_holiday_has_no_shift_to_be_late_for(self):
        new_year = datetime.datetime(2027, 1, 1, 6, 10)
        self.assertEqual(work.shift_lines(body("Hasan", BAKER_JOB, HOME, new_year)), [])


class ShopHoursTest(Town):
    def test_open_in_the_owners_shift_while_they_are_there(self):
        self.see(body("Recep", GROCER_JOB, SHOPS, at(9)))
        self.assertTrue(money.shop_open("Çınarlı", "Şen Bakkal", at(9)))

    def test_shut_outside_the_shift_with_the_hour_it_opens(self):
        self.see(body("Recep", GROCER_JOB, HOME, at(7, 0)))
        self.assertFalse(money.shop_open("Çınarlı", "Şen Bakkal", at(7, 0)))
        self.assertEqual(money.shop_closed_note("Şen Bakkal", at(7, 0)), "08:00'de açılır")
        self.assertEqual(money.shop_closed_note("Şen Bakkal", at(13, 30)), "yarın 08:00'de açılır")

    def test_shut_in_the_shift_while_the_owner_is_not_there(self):
        self.see(body("Recep", GROCER_JOB, HOME, at(9)))
        self.assertFalse(money.shop_open("Çınarlı", "Şen Bakkal", at(9)))
        self.assertEqual(money.shop_closed_note("Şen Bakkal", at(9)), "sahibi henüz gelmedi")

    def test_the_caller_can_say_whether_the_owner_is_there(self):
        self.see(body("Recep", GROCER_JOB, SHOPS, at(9)))
        self.assertFalse(money.shop_open("Çınarlı", "Şen Bakkal", at(9), present=False))
        self.see(body("Recep", GROCER_JOB, HOME, at(9)))
        self.assertTrue(money.shop_open("Çınarlı", "Şen Bakkal", at(9), present=True))

    def test_open_where_nothing_says_otherwise(self):
        self.assertTrue(money.shop_open("Çınarlı", "Şen Bakkal", at(3)))  # owner never seen
        self.assertTrue(money.shop_open("Çınarlı", "Arasta", at(3)))  # no owner
        self.see(body("Recep", GROCER_JOB, HOME, at(3)))
        self.assertTrue(money.shop_open("", "Şen Bakkal", at(3)))  # no town: an old map

    def test_a_holiday_shuts_the_shop_and_pays_no_wage(self):
        new_year = datetime.datetime(2027, 1, 1, 9, 0)
        self.see(body("Recep", GROCER_JOB, SHOPS, new_year))
        self.assertFalse(money.shop_open("Çınarlı", "Şen Bakkal", new_year))
        self.assertEqual(money.shop_closed_note("Şen Bakkal", new_year), "bugün tatil")
        wage_job = {"shifts": [dict(GROCER_JOB["shifts"][0], wage=60)]}
        self.assertEqual(money._shift_windows(wage_job, "Şen Bakkal", new_year,
                                              new_year + 60 * MIN), [])
        self.assertTrue(money._shift_windows(wage_job, "Şen Bakkal", at(9), at(10)))

    def test_the_prompt_names_a_shop_about_to_open_not_one_shut_for_the_night(self):
        self.see(body("Recep", GROCER_JOB, HOME, at(7, 30)))
        me = body("Hasan", BAKER_JOB, BAKERY, at(7, 30))
        self.assertEqual(work.closed_shop_lines(me), ["Şu an kapalı: Şen Bakkal (08:00'de açılır)."])
        me.curr_time = at(3, 0)
        self.assertEqual(work.closed_shop_lines(me), [])

    def test_a_closed_shop_sells_nothing(self):
        self.see(body("Recep", GROCER_JOB, HOME, at(7, 0)))
        money.set_tills({"Şen Bakkal": "Recep"})
        guest = body("Cemal", {}, SHOPS, at(7, 0), "alışveriş yapıp çay ve şeker alıyor")
        guest.money_time = at(6, 59)
        money.update(guest, money.OWNERS)
        self.assertEqual(guest.money, 1000.0)
        self.assertEqual(money._pending_income, {})


class ShutDoorTest(Town):
    def test_a_walk_to_a_shut_shop_becomes_a_walk_not_taken(self):
        self.see(body("Recep", GROCER_JOB, HOME, at(6, 34)))
        cemal = body("Cemal", {}, "Çınarlı:Aydınların evi:ana oda:masa", at(6, 34))
        address, text = work.closed_door(cemal, SHOPS, "Şen Bakkal'a yürüyor, çay ve şeker alacak")
        self.assertEqual(address, "Çınarlı:Aydınların evi:ana oda:masa")
        # the caption is the resident's own action, never the model's closing-hours note
        self.assertEqual(text, "Şen Bakkal kapalı olduğundan olduğu yerde kalıyor.")
        for note in ("(", "08:00", "vazgeç", "açılır"):
            self.assertNotIn(note, text)

    def test_open_shop_owner_staff_and_non_shops_are_left_alone(self):
        self.see(body("Recep", GROCER_JOB, SHOPS, at(9)))
        cemal = body("Cemal", {}, HOME, at(9))
        self.assertEqual(work.closed_door(cemal, SHOPS, "alışveriş")[0], SHOPS)
        self.see(body("Recep", GROCER_JOB, HOME, at(6, 34)))
        cemal.curr_time = at(6, 34)
        arasta = "Çınarlı:Arasta:meydan:bank"
        self.assertEqual(work.closed_door(cemal, arasta, "geziyor")[0], arasta)
        recep = body("Recep", GROCER_JOB, HOME, at(6, 34))
        self.assertEqual(work.closed_door(recep, SHOPS, "dükkâna gidiyor")[0], SHOPS)


class OwnerAbsenceCostsIncomeTest(Town):
    def run_day(self, owner_at):
        """The baker's day in 5-minute steps from 05:00 to 13:00, rolled over at midnight."""
        s = self.see(body("Hasan", BAKER_JOB, owner_at(at(5)), at(5), "çalışıyor"))
        when = at(5)
        while when < at(13):
            when += 5 * MIN
            s.curr_time, s.act_address = when, owner_at(when)
            money.update(s, money.OWNERS)
        s.curr_time = DAY + datetime.timedelta(days=1)
        money.update(s, money.OWNERS)
        return s

    def test_an_owner_at_their_place_keeps_the_whole_income(self):
        s = self.run_day(lambda t: BAKERY)
        self.assertEqual(s.money, 1000.0 + 100 - 60)

    def test_an_owner_at_home_for_the_whole_shift_loses_most_of_it(self):
        s = self.run_day(lambda t: HOME)
        self.assertEqual(round(s.money), 1000 + 30 - 60)  # LATE_FLOOR of 100 TL stays
        self.assertIn("Kasa 70 TL eksik", s.money_note)

    def test_a_late_owner_loses_in_proportion(self):
        s = self.run_day(lambda t: HOME if t < at(6, 35) else BAKERY)  # shut 60 of 420 min
        self.assertEqual(round(s.money), 1000 + round(100 - 70 * 60 / 420) - 60)

    def test_a_shop_with_no_owner_present_is_no_income_story_for_the_rest(self):
        s = body("Halime", {"shifts": [], "daily_income": 260, "rent_per_day": 40}, HOME, at(5))
        self.see(s)
        s.curr_time = DAY + datetime.timedelta(days=1)
        money.update(s, money.OWNERS)
        self.assertEqual(s.money, 1000 + 260 - 40)


class PrepChoresTest(unittest.TestCase):
    def done(self, *acts):
        s = N(curr_time=at(7, 0), act_start_time=at(6, 59), done_today=[
            (at(5, 5 * i), a) for i, a in enumerate(acts)])
        return cs._done_chore_lines(s)

    def test_dressing_again_and_again_is_told_whatever_the_words(self):
        lines = self.done("Yataktan kalkıyor ve kıyafetlerini giyiniyor.",
                          "Kıyafetlerini ana odaya yerleştirip giyiniyor.",
                          "Ana odadaki dolaptan kıyafetlerini çıkarıp üzerine geçiyor.")
        self.assertEqual(len(lines), 1)
        self.assertIn("yine yaptın", lines[0])
        self.assertIn("dördüncü kez", lines[0])

    def test_once_is_not_told_and_classes_do_not_mix(self):
        self.assertEqual(self.done("Duş alıyor.", "Kıyafetlerini giyiniyor.",
                                   "Yastığa başını koyup dinleniyor."), [])
        lines = self.done("Duş alıyor.", "Kıyafetlerini giyiniyor.", "Duş alıp çıkıyor.")
        self.assertEqual(len(lines), 1)
        self.assertIn("Duş", lines[0])

    def test_back_to_bed_is_a_class_too(self):
        lines = self.done("Yatağına doğru yürüyor ve yastığa başını koyuyor.",
                          "Yastığa başını koyup birkaç derin nefes alıyor.")
        self.assertEqual(len(lines), 1)

    def test_bedtime_is_no_repeat(self):
        s = N(curr_time=at(23, 0), act_start_time=at(22, 59), done_today=[
            (at(21, 30), "Yatağına doğru yürüyor ve yastığa başını koyuyor."),
            (at(22, 0), "Yatağa uzanıp gözlerini kapatıyor.")])
        self.assertEqual(cs._done_chore_lines(s), [])

    def test_the_old_chores_are_unchanged(self):
        lines = self.done("Kek hamurunu hazırlıyor.", "Kek hamurunu yoğuruyor.")
        self.assertEqual(len(lines), 1)
        self.assertIn("hamur", lines[0])


class WeatherTest(FreshMinds):
    def day_with(self, weathers):
        d = datetime.datetime(2026, 12, 1, 9, 0)
        while almanac.weather_of(d.date(), "Çınarlı")[0] not in weathers:
            d += datetime.timedelta(days=1)
        return d

    def stroll(self, day):
        places.set_active(places.Registry(DATA))
        self.addCleanup(places.set_active, None)
        p = make_persona("Hasan Yılmaz")
        p.scratch.curr_time = day
        p.s_mem = N(tree={"Çınarlı": {"Arasta": {"park": ["bank"]}}})
        return cs._errand_text(p)

    def test_no_stroll_in_rain_or_snow(self):
        for kind in (("yağmurlu",), ("karlı",)):
            self.assertNotIn("biraz hava al", self.stroll(self.day_with(kind)))

    def test_a_stroll_on_a_dry_day(self):
        self.assertIn("biraz hava al", self.stroll(self.day_with(("açık", "bulutlu"))))

    def test_the_work_line_names_a_holiday(self):
        places.set_active(places.Registry(DATA))
        self.addCleanup(places.set_active, None)
        s = N(job=BAKER_JOB, curr_time=datetime.datetime(2027, 1, 1, 8, 0))
        self.assertIn("resmî tatil (Yılbaşı): vardiya yok", cs._town_work_line(s))
        s.curr_time = at(8)
        self.assertNotIn("tatil", cs._town_work_line(s))


if __name__ == "__main__":
    unittest.main()
