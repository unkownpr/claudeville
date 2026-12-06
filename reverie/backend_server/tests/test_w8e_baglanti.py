"""W8e: the systems of W7-W8 meet. A sick owner shuts the shop and is not late; illness and goals
become feelings; a holiday shuts the school but not the baker; the seed book survives a save;
sick days do not stall a goal; the till and the ledger speak Turkish. Pure code, no model call."""

import datetime
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as N
from unittest import mock

from persona import emotions, goals, health, heart, money, persist, places, work
from persona.prompt_template import claude_structure as cs
from tests.test_goals import MONEY, STAY, resident, days_without_gain, later
from tests.test_health import ill
from tests.test_persona import make_persona
from tests.test_w8_duygu_iliski import World
from tests.test_w8_is_saat_dukkan import (BAKER_JOB, DAY, GROCER_JOB, HOME, SHOPS, Town,
                                          at, body)

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # reverie/: build_town
import build_town  # noqa: E402

NEW_YEAR = datetime.datetime(2027, 1, 1, 9, 0)  # a Friday
OPEN_DATA = {"town": "Çınarlı", "sectors": {
    "Has Fırın": {"shop": True, "food": True, "service": "counter", "holiday_open": True},
    "Şen Bakkal": {"shop": True, "service": "counter", "holiday_open": True},
    "Çınarlı Okulu": {}, "Arasta": {}, "Yılmazların evi": {"private": True}}}
SCHOOL = "Çınarlı:Çınarlı Okulu:sınıf:sıra"
TEACHER_JOB = {"title": "öğretmen", "shifts": [{"at": "Çınarlı Okulu", "from": "08:30",
                                                "to": "15:30", "days": [0, 1, 2, 3, 4], "wage": 90}]}


class SickOwnerTest(Town):
    """Madde 1: a sick owner shuts the shop and is not told they are late."""

    def test_a_sick_owner_keeps_the_shop_shut_even_at_the_post(self):
        owner = self.see(body("Recep", GROCER_JOB, SHOPS, at(9)))
        self.assertTrue(money.shop_open("Çınarlı", "Şen Bakkal", at(9)))
        ill(owner)
        self.assertFalse(money.shop_open("Çınarlı", "Şen Bakkal", at(9)))
        self.assertFalse(money.shop_open("Çınarlı", "Şen Bakkal", at(9), present=True))
        self.assertEqual(money.shop_closed_note("Şen Bakkal", at(9)), "sahibi hasta")

    def test_a_cold_owner_who_may_work_does_not_shut_the_shop(self):
        owner = self.see(body("Recep", GROCER_JOB, SHOPS, at(9)))
        ill(owner, kind="baş ağrısı", stage="hasta", left=1)
        self.assertTrue(money.shop_open("Çınarlı", "Şen Bakkal", at(9)))

    def test_the_customer_is_told_and_nothing_is_sold(self):
        owner = self.see(body("Recep", GROCER_JOB, SHOPS, at(9)))
        ill(owner)
        cemal = body("Cemal", {}, HOME, at(9))
        self.assertEqual(work.closed_shop_lines(cemal), ["Şu an kapalı: Şen Bakkal (sahibi hasta)."])
        money.set_tills({"Şen Bakkal": "Recep"})
        guest = body("Cemal", {}, SHOPS, at(9), "alışveriş yapıp çay ve şeker alıyor")
        guest.money_time = at(8, 59)
        money.update(guest, money.OWNERS)
        self.assertEqual(guest.money, 1000.0)
        self.assertEqual(money._pending_income, {})
        address, text = work.closed_door(cemal, SHOPS, "Şen Bakkal'a yürüyor")
        self.assertEqual(address, HOME)
        self.assertEqual(text, "Şen Bakkal kapalı olduğundan olduğu yerde kalıyor.")

    def test_a_sick_resident_is_not_told_they_are_late(self):
        s = body("Hasan", BAKER_JOB, HOME, at(6, 10), "yatıyor")
        self.assertEqual(len(work.shift_lines(s)), 1)  # healthy: late
        self.assertIsNotNone(heart.late_for_shift(s))
        ill(s)
        self.assertEqual(work.shift_lines(s), [])
        self.assertEqual(work.late_minutes(s), ("", 0))
        self.assertIsNone(heart.late_for_shift(s))

    def test_a_resident_who_may_still_work_is_told_they_are_late(self):
        s = body("Hasan", BAKER_JOB, HOME, at(6, 10), "yatıyor")
        ill(s, kind="baş ağrısı", stage="hasta", left=1)
        self.assertEqual(len(work.shift_lines(s)), 1)


class HealthFeelingTest(World):
    """Madde 2: an illness and a sick neighbour are felt."""

    def sick(self, p, stage, kind="soğuk algınlığı"):
        ill(p.scratch, kind=kind, stage=stage, day=p.scratch.curr_time.date())

    def felt(self, p, ticks):
        """The events heart files over `ticks` (stage, minutes later) steps."""
        events = []
        real = emotions.feel

        def spy(persona, items, **kw):
            events.extend(i["event"] for i in items)
            return real(persona, items, **kw)

        with mock.patch.object(emotions, "feel", spy):
            for stage, minutes in ticks:
                if stage:
                    self.sick(p, stage)
                else:
                    p.scratch.health = None
                self.advance(p, minutes=minutes)
                heart.tick(p)
        return events

    def test_onset_the_worst_day_and_the_mending_are_each_felt_once(self):
        p = self.person(shifts=False)
        events = self.felt(p, [(None, 0), ("belirti", 20), ("belirti", 20), ("hasta", 20),
                               ("hasta", 20), ("nekahet", 20), ("nekahet", 20)])
        self.assertEqual(events, ["worry", "sadness", "relief"])

    def test_a_short_illness_that_ends_is_a_relief(self):
        p = self.person(shifts=False)
        events = self.felt(p, [("hasta", 0), (None, 20)])  # a headache: no mending stage
        self.assertEqual(events, ["sadness", "relief"])

    def test_someone_close_who_is_ill_worries_by_how_close(self):
        friend = self.person(shifts=False)
        self.befriend(friend, "Kemal Aydın", 8)
        stranger = self.person("Selin Aksoy", shifts=False)
        household = self.person("Zehra Erdem", shifts=False)
        for p, who_is_home in ((friend, False), (stranger, False), (household, True)):
            p.scratch.health_sick_seen = [["Kemal Aydın", who_is_home]]
        before = {p.scratch.name: self.mood(p) for p in (friend, stranger, household)}
        for p in (friend, stranger, household):
            heart.tick(p)
        self.assertIn("sick@Kemal Aydın", friend._heart["done"])
        self.assertIn("sick@Kemal Aydın", household._heart["done"])
        self.assertLess(self.mood(friend), before["Buse Yıldırım"])
        self.assertLess(self.mood(household), before["Zehra Erdem"])
        self.assertNotIn("sick@Kemal Aydın", stranger._heart["done"])
        self.assertEqual(self.mood(stranger), before["Selin Aksoy"])

    def test_health_refresh_names_who_the_resident_has_seen_ill(self):
        sick, other = self.person("Kemal Aydın", shifts=False), self.person(shifts=False)
        sick.scratch.living_area = other.scratch.living_area = "Çınarlı:Aydınların evi:ana oda"
        ill(sick.scratch, day=sick.scratch.curr_time.date())
        other.scratch.health = None
        for p in (sick, other):
            p._in_room, p._in_sight = {"Kemal Aydın", "Buse Yıldırım"}, set()
            p.scratch.sightings = []
        reverie = N(curr_time=sick.scratch.curr_time, sim_code="w8e",
                    personas={"Kemal Aydın": sick, "Buse Yıldırım": other})
        with mock.patch.object(health, "day_roll"):
            health.refresh(reverie)
        self.assertEqual(other.scratch.health_sick_seen, [["Kemal Aydın", True]])


class GoalFeelingTest(World):
    """Madde 5: reaching or giving up a goal is felt."""

    def test_reaching_a_goal_lifts_the_mood_and_giving_up_lowers_it(self):
        p = self.person(shifts=False)
        base = self.mood(p)
        self.assertTrue(heart.seed_goal(p, True))
        self.assertGreater(self.mood(p), base)
        q = self.person("Selin Aksoy", shifts=False)
        base = self.mood(q)
        self.assertTrue(heart.seed_goal(q, False))
        self.assertLess(self.mood(q), base)

    def test_goals_files_the_feeling_when_a_goal_ends(self):
        p = resident(MONEY, money=1900)
        with mock.patch.object(heart, "seed_goal") as seed:
            later(p, minutes=5)
            later(p, minutes=5, money=2100)
        seed.assert_called_once_with(p, True)
        q = resident(MONEY, money=500)
        with mock.patch.object(heart, "seed_goal") as seed:
            days_without_gain(q, goals.GIVE_UP_DAYS + 1)
        seed.assert_called_once_with(q, False)

    def test_sick_days_at_home_do_not_stall_a_goal(self):
        p = resident(MONEY, money=500)
        ill(p.scratch, day=p.scratch.curr_time.date())
        days_without_gain(p, goals.GIVE_UP_DAYS + 6)
        self.assertEqual(p.scratch.goals_state["stalled"], 0)
        self.assertEqual(p.scratch.goals_state["cur"], 0, "not given up while ill")
        q = resident(MONEY, money=500)
        days_without_gain(q, 5)
        self.assertGreater(q.scratch.goals_state["stalled"], 0)

    def test_the_plan_line_does_not_ask_a_sick_resident_to_find_time(self):
        p = resident(STAY, money=500)
        self.assertIn("küçük bir yer verebilirsin", goals.plan_line(p))
        ill(p.scratch, day=p.scratch.curr_time.date())
        line = goals.plan_line(p)
        self.assertNotIn("küçük bir yer", line)
        self.assertIn("bu beklesin", line)

    def test_the_plan_line_knows_the_place_is_shut_today(self):
        places.set_active(places.Registry(OPEN_DATA))
        self.addCleanup(places.set_active, places.Registry({}))
        school = {"text": "Okulda ustalaşmak", "kind": "stay", "place": "Çınarlı Okulu", "target": 2}
        p = resident(school, money=500, when=NEW_YEAR)
        self.assertIn("kapalı (resmî tatil)", goals.plan_line(p))
        p.scratch.curr_time = DAY.replace(hour=9)
        self.assertNotIn("kapalı", goals.plan_line(p))


class HolidayTest(Town):
    """Madde 3: on a public day the school shuts, the tradesmen keep open."""

    def setUp(self):
        super().setUp()
        places.set_active(places.Registry(OPEN_DATA))

    def test_a_tradesmans_shift_runs_on_a_holiday_a_schools_does_not(self):
        wage_job = {"shifts": [dict(GROCER_JOB["shifts"][0], wage=60)]}
        self.assertTrue(money._shift_windows(wage_job, "Şen Bakkal", NEW_YEAR, NEW_YEAR + 60 * datetime.timedelta(minutes=1)))
        self.assertEqual(money._shift_windows(TEACHER_JOB, "Çınarlı Okulu", NEW_YEAR,
                                              NEW_YEAR + datetime.timedelta(hours=2)), [])
        self.assertTrue(money._shift_windows(TEACHER_JOB, "Çınarlı Okulu", at(9), at(10)))

    def test_the_shop_is_open_on_a_holiday_with_its_owner_there(self):
        self.see(body("Recep", GROCER_JOB, SHOPS, NEW_YEAR))
        self.assertTrue(money.shop_open("Çınarlı", "Şen Bakkal", NEW_YEAR))
        self.see(body("Recep", GROCER_JOB, HOME, NEW_YEAR))
        self.assertEqual(money.shop_closed_note("Şen Bakkal", NEW_YEAR), "sahibi henüz gelmedi")

    def test_a_place_the_town_file_does_not_name_stays_shut(self):
        places.set_active(places.Registry({"town": "Çınarlı", "sectors": {"Şen Bakkal": {"shop": True}}}))
        self.see(body("Recep", GROCER_JOB, SHOPS, NEW_YEAR))
        self.assertFalse(money.shop_open("Çınarlı", "Şen Bakkal", NEW_YEAR))
        self.assertEqual(money.shop_closed_note("Şen Bakkal", NEW_YEAR), "bugün tatil")

    def test_late_lines_follow_the_same_rule(self):
        late = NEW_YEAR.replace(hour=9, minute=20)
        baker = body("Hasan", BAKER_JOB, HOME, late)
        self.assertEqual(len(work.shift_lines(baker)), 1)
        self.assertIsNotNone(heart.late_for_shift(baker))
        teacher = body("Zehra", TEACHER_JOB, HOME, late)
        self.assertEqual(work.shift_lines(teacher), [])
        self.assertIsNone(heart.late_for_shift(teacher))

    def test_the_holiday_line_says_what_is_open(self):
        teacher = N(job=TEACHER_JOB, curr_time=NEW_YEAR)
        baker = N(job=BAKER_JOB, curr_time=NEW_YEAR)
        retired = N(job={}, curr_time=NEW_YEAR)
        self.assertIn("esnaf açık; vardiya yok", work.holiday_line(teacher))
        self.assertIn("esnaf açık; vardiyan sürüyor", work.holiday_line(baker))
        self.assertIn("okul ve resmî kurumlar kapalı, esnaf açık.", work.holiday_line(retired))
        ill(baker, day=NEW_YEAR.date())
        self.assertNotIn("vardiyan sürüyor", work.holiday_line(baker))
        self.assertEqual(work.holiday_line(N(job={}, curr_time=at(9))), "")

    def test_a_town_with_no_open_place_keeps_the_old_line(self):
        places.set_active(places.Registry({"town": "Çınarlı", "sectors": {"Arasta": {}}}))
        self.assertIn("vardiya yok, dükkânlar kapalı", work.holiday_line(N(job={}, curr_time=NEW_YEAR)))


class TownFileHolidayTest(unittest.TestCase):
    def test_the_tradesmen_are_open_and_the_school_is_shut_in_the_built_registry(self):
        reg = json.loads(build_town.render("cinarli")["places.json"])["sectors"]
        for name in ("Has Fırın", "Şen Bakkal", "Ak Eczane", "Öz Nalbur", "Gül Lokanta",
                     "Çınaraltı Kıraathane"):
            self.assertTrue(reg[name].get("holiday_open"), name)
        self.assertFalse(reg["Çınarlı Okulu"].get("holiday_open"))
        self.assertFalse(reg["Öğrenci Yurdu"].get("holiday_open"))

    def test_a_workplace_without_a_decision_is_not_left_out(self):
        src = json.loads((Path(build_town.__file__).parent / "towns" / "cinarli.json").read_text("utf-8"))
        workplaces = {s["at"] for c in src["cast"] for s in (c.get("job") or {}).get("shifts", [])}
        for place in workplaces:
            self.assertIn("holiday_open", src["places"][place], place)


class HeartBookTest(World):
    """Madde 4: the seed book is saved with the run."""

    def test_a_resumed_run_does_not_file_the_same_seed_twice(self):
        p = self.person()  # 09:40, late for the 09:00 shift
        heart.tick(p)
        self.assertEqual(p._heart["neg"], 1)
        saved = json.loads(json.dumps(persist.dump_state(p.scratch)))
        q = self.person()
        q.scratch.act_address = p.scratch.act_address
        persist.load_state(q.scratch, saved)
        q._heart = None  # a new process: nothing on the persona object
        with mock.patch.object(emotions, "feel") as feel:
            heart.tick(q)
        feel.assert_not_called()
        self.assertEqual(q._heart["neg"], 1)
        self.assertIn("late", q._heart["done"])

    def test_the_book_survives_the_codec_with_its_sets_dates_and_clock(self):
        p = self.person(address="the Ville:Arasta:meydan:bank")
        p.scratch.act_address = "the Ville:Arasta:meydan:bank"
        heart.tick(p)
        self.advance(p, minutes=20)
        heart.tick(p)
        book = persist.dump_state(p.scratch)["heart_book"]
        q = make_persona("Buse Yıldırım")
        persist.load_state(q.scratch, json.loads(json.dumps({"heart_book": book})))
        self.assertEqual(q.scratch.heart_book["day"], p._heart["day"])
        self.assertEqual(q.scratch.heart_book["done"], p._heart["done"])
        self.assertEqual(q.scratch.heart_book["outdoor_since"], p._heart["outdoor_since"])

    def test_a_new_day_starts_a_clean_book_but_keeps_the_resentments_and_the_body(self):
        p = self.person(shifts=False)
        self.set_rel(p, "Kemal Aydın", resentment=0.3)
        ill(p.scratch, kind="baş ağrısı", stage="hasta", day=p.scratch.curr_time.date())
        heart.tick(p)
        mark = p._heart["body"]
        self.assertTrue(mark)
        self.advance(p, days=1)
        with mock.patch.object(emotions, "feel") as feel:
            heart.tick(p)
        self.assertEqual(p._heart["day"], p.scratch.curr_time.date())
        self.assertEqual(p._heart["body"], mark)
        self.assertIn("Kemal Aydın", p._heart["res"])
        self.assertEqual(p._heart["neg"], 0)
        feel.assert_not_called()  # the same illness is not filed again the next day


class TurkishLedgerTest(unittest.TestCase):
    """Madde 7: what the resident reads of the till and the ledger is Turkish; old lines read."""

    def test_the_new_wording_round_trips_and_the_old_one_still_reads(self):
        new = money.paid_you_text("Maria Lopez", 60, "Hobbs Cafe")
        self.assertEqual(new, "Maria Lopez sana 60 TL ödedi (Hobbs Cafe)")
        self.assertEqual(money.parse_paid_you(new), ("Maria Lopez", 60, "Hobbs Cafe"))
        self.assertEqual(money.parse_paid_you("Maria Lopez paid you 60 TL at Hobbs Cafe"),
                         ("Maria Lopez", 60, "Hobbs Cafe"))
        gave = money.you_paid_text(150, "your shopping", "Şen Bakkal")
        self.assertEqual(gave, "Şen Bakkal: alışveriş için 150 TL ödedin")
        self.assertEqual(money.parse_you_paid(gave), (150, "alışveriş", "Şen Bakkal"))
        self.assertEqual(money.parse_you_paid("you paid 150 TL for your shopping at Şen Bakkal"),
                         (150, "your shopping", "Şen Bakkal"))
        self.assertIsNone(money.parse_paid_you("talked with Maria"))
        self.assertIsNone(money.parse_you_paid("Maria sana 60 TL ödedi"))

    def test_the_readers_take_both_wordings(self):
        t = datetime.datetime(2026, 12, 8, 11, 0)
        for line in ("Maria Lopez sana 60 TL ödedi (Has Fırın)",
                     "Maria Lopez paid you 60 TL at Has Fırın"):
            s = N(money_ledger=[(t, line)])
            self.assertEqual(cs._paid_after(s, "Maria Lopez", t), "60 TL", line)
            self.assertEqual(cs._paid_after(s, "Başka Biri", t), "", line)

    def test_a_charge_a_gift_a_donation_and_the_till_write_turkish(self):
        self.addCleanup(money._pending_income.clear)
        s = N(name="Cemal", money=500.0, curr_time=at(10), money_ledger=[])
        money._charge(s, "meal", "a meal", "Gül Lokanta", "Fatma")
        self.assertEqual(s.money_ledger[-1][1], "Gül Lokanta: yemek için 60 TL ödedin")
        owner = body("Fatma", {}, "Çınarlı:Gül Lokanta:ana oda:tezgâh", at(10))
        self.assertEqual(money._pending_income["Fatma"], [("Cemal", 60, "Gül Lokanta")])
        money.update(owner, {})
        self.assertEqual(owner.money_ledger[-1][1], "Cemal sana 60 TL ödedi (Gül Lokanta)")
        self.assertEqual(owner.money_note, "Cemal sana 60 TL ödedi (Gül Lokanta)")
        for text in (s.money_ledger[-1][1], owner.money_note):
            self.assertNotRegex(text, r"\b(paid|you|the|till|short)\b")


if __name__ == "__main__":
    unittest.main()
