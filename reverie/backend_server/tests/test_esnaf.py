"""Tills (WP10): at a counter venue a guest's own eating or buying is billed at the
venue's price and credited to its owner; owner and shift staff eat free. No real calls."""

import datetime
import unittest
from types import SimpleNamespace as N

from persona import money, places

MON = datetime.datetime(2023, 2, 13, 12, 0)
MIN = datetime.timedelta(minutes=1)
BAKERY = "Çınarlı:Fırın:dükkân:tezgâh"
CAFE = "the Ville:Hobbs Cafe:cafe:counter"
DATA = {"sectors": {
    "Fırın": {"food": True, "shop": True, "service": "counter",
              "prices": {"meal": 40, "snack": 8, "drink": 10, "purchase": 90}},
    "Kıraathane": {"food": True, "service": "counter", "prices": {"drink": 15}},
}}
SHIFT = {"at": "Fırın", "from": "08:00", "to": "16:00", "days": [0, 1, 2, 3, 4], "wage": 60}


def person(name, act, address=BAKERY, **kw):
    s = N(name=name, money=500.0, money_time=MON, money_last_paid=None, act_description=act,
          act_address=address, act_start_time=MON, living_area="Çınarlı:Ev:oda",
          planned_path=[], on_site=True, curr_time=MON, job={})
    for key, value in kw.items():
        setattr(s, key, value)
    return s


def step(s, act, minutes=1):
    s.curr_time += minutes * MIN
    s.act_description = act
    money.update(s, {})


class TillTest(unittest.TestCase):
    def setUp(self):
        saved = (dict(money.TILLS), dict(money._pending_income), dict(money._guests),
                 places.active())
        money._pending_income.clear()
        money._guests.clear()
        places.set_active(places.Registry(DATA))
        money.set_tills({"Fırın": "Ayşe", "Kıraathane": "Hasan"})

        def restore():
            money.set_tills(saved[0])
            money._pending_income.clear()
            money._pending_income.update(saved[1])
            money._guests.clear()
            money._guests.update(saved[2])
            places.set_active(saved[3])
        self.addCleanup(restore)

    def test_guest_meal_is_billed_at_the_venue_price_and_credited(self):
        g = person("Mehmet", "öğle yemeği yiyor")
        step(g, "öğle yemeği yiyor")
        self.assertEqual(g.money, 500 - 40)
        self.assertEqual(money._pending_income["Ayşe"], [("Mehmet", 40, "Fırın")])

    def test_drink_and_purchase_use_their_own_prices(self):
        g = person("Mehmet", "çay içiyor")
        step(g, "çay içiyor")
        self.assertEqual(g.money, 500 - 10)
        b = person("Zeynep", "ekmek ve börek alıyor")
        step(b, "ekmek ve börek alıyor")
        self.assertEqual(b.money, 500 - 90)
        self.assertEqual(sum(a for _, a, _ in money._pending_income["Ayşe"]), 100)

    def test_billed_once_per_kind_per_visit(self):
        g = person("Mehmet", "öğle yemeği yiyor")
        step(g, "öğle yemeği yiyor")
        step(g, "yemeğini yemeye devam ediyor", 5)
        self.assertEqual(g.money, 500 - 40)

    def test_owner_eats_free(self):
        o = person("Ayşe", "öğle yemeği yiyor")
        step(o, "öğle yemeği yiyor")
        self.assertEqual(o.money, 500.0)
        self.assertNotIn("Ayşe", money._pending_income)

    def test_shift_staff_eats_free_but_off_shift_pays(self):
        staff = person("Veli", "öğle yemeği yiyor", job={"shifts": [SHIFT]})
        step(staff, "öğle yemeği yiyor")
        self.assertAlmostEqual(staff.money, 500.0 + 60 / 60)  # the wage only, no bill
        off = person("Veli", "öğle yemeği yiyor", job={"shifts": [SHIFT]})
        off.curr_time = off.money_time = datetime.datetime(2023, 2, 13, 17, 0)
        step(off, "öğle yemeği yiyor")
        self.assertEqual(off.money, 500 - 40)

    def test_unregistered_sector_keeps_todays_behaviour(self):
        g = person("Mehmet", "öğle yemeği yiyor", address=CAFE)
        step(g, "öğle yemeği yiyor")
        self.assertEqual(g.money, 500 - money.MEAL_PRICE)

    def test_empty_tills_keep_todays_behaviour(self):
        money.set_tills({})
        g = person("Mehmet", "öğle yemeği yiyor")
        step(g, "öğle yemeği yiyor")
        self.assertEqual(g.money, 500 - money.MEAL_PRICE)

    def test_price_missing_from_registry_falls_back_to_the_default(self):
        g = person("Mehmet", "öğle yemeği yiyor", address="Çınarlı:Kıraathane:salon:masa")
        step(g, "öğle yemeği yiyor")
        self.assertEqual(g.money, 500 - money.MEAL_PRICE)
        self.assertEqual(money._pending_income["Hasan"][0][1], money.MEAL_PRICE)


if __name__ == "__main__":
    unittest.main()
