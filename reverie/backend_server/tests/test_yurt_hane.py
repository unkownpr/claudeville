"""Dorm rooms are separate households (2026-12-09): a registry sector flagged "shared" splits
its residents by room; a family home stays one household. No model call."""

import unittest

from persona import health, places, work
from tests.test_bos_dukkan import lookup, resident, town
from tests.test_kasaba_prompt import BAKER, DATA

BUSE = "Çınarlı:Öğrenci Yurdu:Buse'nin odası"
SELIN = "Çınarlı:Öğrenci Yurdu:Selin'in odası"
YUSUF = "Çınarlı:Korkmazların evi:Yusuf'un odası"
HALIME = "Çınarlı:Korkmazların evi:Halime'nin odası"


class YurtHaneTest(unittest.TestCase):
    def setUp(self):
        sectors = {**DATA["sectors"], "Has Fırın": {**DATA["sectors"]["Has Fırın"], "shop": True},
                   "Öğrenci Yurdu": {"private": True, "shared": True},
                   "Korkmazların evi": {"private": True}}
        places.set_active(places.Registry({**DATA, "sectors": sectors}))
        self.addCleanup(places.set_active, None)

    def test_registry_flag(self):
        reg = places.active()
        self.assertTrue(reg.is_shared("Öğrenci Yurdu"))
        self.assertFalse(reg.is_shared("Korkmazların evi"))
        self.assertIsNone(reg.is_shared("Bilinmeyen"))

    def test_household_key(self):
        self.assertNotEqual(places.household(BUSE), places.household(SELIN))
        self.assertEqual(places.household(YUSUF), places.household(HALIME))
        self.assertEqual(places.household("Bilinmeyen evi"), "Bilinmeyen evi")
        self.assertEqual(places.household("Çınarlı:Yeni ev:oda"), "Yeni ev")
        self.assertEqual(places.household(""), "")

    def test_health_household(self):
        class S:
            def __init__(self, la):
                self.living_area = la
        self.assertNotEqual(health._household(S(BUSE)), health._household(S(SELIN)))
        self.assertEqual(health._household(S(YUSUF)), health._household(S(HALIME)))
        self.assertEqual(health._household(S("")), "")

    def test_dorm_mate_in_shop_is_a_customer(self):
        me = resident("Hasan Yılmaz", BAKER, BUSE)
        mate = resident("Selin Aydın", None, SELIN)
        people = town(me, mate)
        self.assertEqual(work.shop_state(me.scratch, ["Selin Aydın"], lookup(people)),
                         ("Has Fırın", ["Selin Aydın"]))

    def test_family_member_in_shop_is_no_customer(self):
        me = resident("Yusuf Korkmaz", BAKER, YUSUF)
        wife = resident("Halime Korkmaz", None, HALIME)
        people = town(me, wife)
        self.assertEqual(work.shop_state(me.scratch, ["Halime Korkmaz"], lookup(people)),
                         ("Has Fırın", []))


if __name__ == "__main__":
    unittest.main()
