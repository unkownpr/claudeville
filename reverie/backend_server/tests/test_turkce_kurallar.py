"""Turkish text rules in money.py and needs.py (WP07): dotted-I lowercase, sleep negation,
kahve/çay lookalikes, and an empty place registry changing nothing."""

import datetime
import unittest
from unittest import mock
from types import SimpleNamespace as N

from persona import money, needs, places, turkce

NIGHT = datetime.datetime(2023, 2, 13, 2, 0)


def bed(action, t=NIGHT):
    return N(curr_time=t, act_description=action, needs=dict(needs.DEFAULT), temperament={},
             living_area="", act_address="")


class LowFoldTest(unittest.TestCase):
    def test_low(self):
        self.assertEqual(turkce.low("İçiyor"), "içiyor")
        self.assertEqual(turkce.low("IŞIK"), "ışık")
        self.assertEqual(turkce.low("Isabella"), "ısabella")
        self.assertEqual(turkce.low("i̇çiyor"), "içiyor")  # i + U+0307 from a decomposed İ
        self.assertEqual(turkce.low(None), "")

    def test_fold(self):
        self.assertEqual(turkce.fold("Çınaraltı Kıraathane'ye"), "cinaralti kiraathane'ye")
        self.assertEqual(turkce.fold("ĞÖŞÜ İI tezgâh"), "gosu ii tezgah")


class DottedCapitalTest(unittest.TestCase):
    def test_sentence_starting_with_dotted_capital(self):
        self.assertEqual(needs.hunger_kind("İçiyor kahvesini"), "drink")
        self.assertEqual(needs.hunger_kind("içiyor kahvesini"), "drink")

    def test_dotted_capital_is_billed_like_the_lowercase(self):
        def paid(action):
            s = N(name="Klaus", money=500.0, money_last_paid=None, act_description=action,
                  act_address="w:Hobbs Cafe:cafe", act_start_time=NIGHT, living_area="w:yurt:oda")
            with mock.patch.object(money, "may_eat", return_value=True):
                money._pay(s, action, {})
            return s.money
        self.assertEqual(paid("içiyor kahvesini"), 500 - money.DRINK_PRICE)
        self.assertEqual(paid("İçiyor kahvesini"), 500 - money.DRINK_PRICE)


class SleepNegationTest(unittest.TestCase):
    def test_cannot_sleep_does_not_relieve_fatigue(self):
        for text in ("uykuya dalamıyor", "yatağa giremedi", "uyuyamıyor",
                     "yatakta uykuya dalamayıp tavana bakıyor", "yatağa giremeden dolaşıyor"):
            self.assertFalse(needs._relieving("fatigue", text), text)
            self.assertFalse(needs.is_asleep(bed(text), text), text)

    def test_cannot_sleep_in_bed_in_the_sleep_hours_is_awake(self):
        text = "yatağına uzanıp uyuyamıyor"
        self.assertFalse(needs.is_asleep(bed(text), text))

    def test_sleep_still_relieves(self):
        for text in ("uykuya dalıyor", "yatakta uyuyor", "yatağa girip uyuyor",
                     "uykuya dalmadan dinleniyor"):
            self.assertTrue(needs._relieving("fatigue", text), text)


class CoffeeTeaLookalikeTest(unittest.TestCase):
    def test_places_and_people_are_no_drink(self):
        for text in ("kahvehanede arkadaşıyla sohbet edip bir şeyler içiyor",
                     "kahveciye uğrayıp bir şeyler içiyor", "çayırda su içiyor",
                     "çay ocağında bir şeyler içiyor", "çay bahçesinde su içiyor",
                     "çayevinde bir şeyler içiyor", "çaydanlığı yıkayıp su içiyor"):
            self.assertNotIn("a drink", money._things(text), text)
            self.assertFalse(needs.matches(needs.DRINK_WORDS, text), text)

    def test_the_drinks_stay(self):
        for text in ("kahvesini içiyor", "çayını yudumluyor", "kahvehanede çay içiyor",
                     "bir kahve içiyor", "çaylarını içiyor", "Kahve içiyor", "çay içiyor"):
            self.assertEqual(needs.hunger_kind(text), "drink", text)

    def test_caffeine_words(self):
        self.assertFalse(needs.CAFFEINE_RE.search("kahveciye uğruyor"))
        self.assertFalse(needs.CAFFEINE_RE.search("kahvehaneye gidiyor"))
        self.assertTrue(needs.CAFFEINE_RE.search("kahvesini yapıyor"))


class EmptyRegistryTest(unittest.TestCase):
    """With the default (empty) registry money and needs decide as they always did."""

    def setUp(self):
        self.assertEqual(places.active().sectors, {})

    def test_shop_and_food_names_by_regex(self):
        self.assertTrue(money._is_shop("Harvey Oak Supply Store"))
        self.assertFalse(money._is_shop("Hobbs Cafe"))
        self.assertTrue(money._food_sold("Hobbs Cafe"))
        self.assertFalse(money._food_sold("Oak Hill College"))
        self.assertTrue(needs._food_place("Hobbs Cafe:cafe"))
        self.assertFalse(needs._food_place("Oak Hill College:library"))

    def test_toilet_address(self):
        self.assertTrue(needs.toilet_trip("bekliyor", "w:Hobbs Cafe:cafe:toilet"))
        self.assertFalse(needs.toilet_trip("bekliyor", "w:Hobbs Cafe:cafe:tuvalet"))


class RegistryDecidesTest(unittest.TestCase):
    def setUp(self):
        reg = places.Registry({
            "sectors": {"Bakkal": {"shop": True, "aliases": ["bakkal amca"]},
                        "Kıraathane": {"food": True, "service": "counter"},
                        "Kütüphane": {"food": False, "shop": False}},
            "objects": {"bed": "yatak", "toilet": "tuvalet"}})
        places.set_active(reg)
        self.addCleanup(places.set_active, None)

    def test_known_names_use_the_registry(self):
        self.assertTrue(money._is_shop("Bakkal"))
        self.assertFalse(money._is_shop("Kıraathane"))
        self.assertTrue(money._food_sold("Kıraathane"))
        self.assertFalse(money._food_sold("Kütüphane"))
        self.assertTrue(needs._food_place("Kıraathane:masa"))
        self.assertTrue(needs.toilet_trip("bekliyor", "w:Bakkal:depo:tuvalet"))

    def test_unknown_names_keep_the_regex(self):
        self.assertTrue(money._is_shop("Harvey Oak Supply Store"))
        self.assertTrue(money._food_sold("Hobbs Cafe"))
        self.assertTrue(needs._food_place("Hobbs Cafe:cafe"))

    def pay(self, sector, action):
        s = N(name="Klaus", money=500.0, money_last_paid=None, act_description=action,
              act_address=f"w:{sector}:raf", act_start_time=NIGHT, living_area="w:yurt:oda",
              curr_time=NIGHT)
        with mock.patch.object(money, "may_eat", return_value=True):
            money._pay(s, action, {})
        return s.money

    def test_registry_shop_and_food_place_are_paid_at(self):
        self.assertEqual(self.pay("Bakkal", "balon alıyor"), 500 - money.PURCHASE_PRICE)
        self.assertEqual(self.pay("Kıraathane", "kahvesini içiyor"), 500 - money.DRINK_PRICE)
        self.assertEqual(self.pay("Kütüphane", "kahvesini içiyor"), 500)


class EmptyRegistryPayTest(unittest.TestCase):
    def test_turkish_names_unknown_to_the_regex_stay_unpaid(self):
        s = N(name="Klaus", money=500.0, money_last_paid=None, act_description="balon alıyor",
              act_address="w:Bakkal:raf", act_start_time=NIGHT, living_area="w:yurt:oda")
        money._pay(s, "balon alıyor", {})
        self.assertEqual(s.money, 500)


class CaseSuffixTest(unittest.TestCase):
    """The case suffixes the screen showed wrong ("ana oda'ya", "Çınarlı Okulu'ya"): the
    apostrophe only after a proper name, the n of a possessive, a common noun's p ç k soft."""

    def test_the_names_seen_on_the_screen(self):
        for name, want in [("ana oda", "ana odaya"), ("sınıf", "sınıfa"),
                           ("kıraathane salonu", "kıraathane salonuna"),
                           ("Yılmazların evi", "Yılmazların evine"),
                           ("Çınarlı Okulu", "Çınarlı Okulu'na"), ("kitap", "kitaba"),
                           ("Recep", "Recep'e"), ("mutfak", "mutfağa"), ("Has Fırın", "Has Fırın'a"),
                           ("Buse'nin odası", "Buse'nin odasına"), ("buzdolabı", "buzdolabına")]:
            self.assertEqual(turkce.dative(name), want, name)

    def test_every_case_goes_through_one_core(self):
        def forms(n):
            return tuple(f(n) for f in (turkce.dative, turkce.accusative, turkce.genitive,
                                        turkce.locative, turkce.ablative))
        self.assertEqual(forms("oturma odası"), ("oturma odasına", "oturma odasını",
                         "oturma odasının", "oturma odasında", "oturma odasından"))
        self.assertEqual(forms("Öğrenci Yurdu"), ("Öğrenci Yurdu'na", "Öğrenci Yurdu'nu",
                         "Öğrenci Yurdu'nun", "Öğrenci Yurdu'nda", "Öğrenci Yurdu'ndan"))
        self.assertEqual(forms("dolap"), ("dolaba", "dolabı", "dolabın", "dolapta", "dolaptan"))
        self.assertEqual(forms("tezgâh"), ("tezgâha", "tezgâhı", "tezgâhın", "tezgâhta",
                                           "tezgâhtan"))

    def test_town_data_decides_proper_and_common(self):
        """Every cinarli.json name: a person and a capitalised place keep the apostrophe,
        a room, an object and "X'lerin evi" never get one."""
        import json
        from pathlib import Path
        town = json.loads((Path(__file__).resolve().parents[2] / "towns/cinarli.json")
                          .read_text("utf-8"))
        common = set(town["arenas"].values()) | set(town["objects"].values()) | {
            v for o in town["arena_overrides"].values() for v in o.values()}
        proper = {c["name"].split()[0] for c in town["cast"]} | {
            p for p in town["places"] if p.split()[-1][0].isupper()}
        for name in common | (set(town["places"]) - proper):
            self.assertNotIn("'", turkce.dative(name)[len(name):], name)
        for name in proper:
            self.assertEqual(turkce.dative(name)[len(name)], "'", name)
        from persona.persona import _town_suffix
        self.assertEqual(_town_suffix("Çınarlı Okulu", "in"), "Çınarlı Okulu'nda")
        self.assertEqual(_town_suffix("Aydınların evi", "to"), "Aydınların evine")


if __name__ == "__main__":
    unittest.main()
