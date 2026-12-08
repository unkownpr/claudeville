"""Empty shop (2026-12-08 live run): residents greeted and served customers who were not there.
The step prompt names the state ("SHOP: ... is empty") and a caption that serves customers in
an empty shop is rewritten. Co-workers and household are no customers. No model call."""

import unittest
from unittest import mock

from persona import places, work
from persona.prompt_template import claude_structure as cs
from tests.test_kasaba_prompt import BAKER, DATA, LOCS, Base
from tests.test_persona import make_persona

APPRENTICE = {"title": "çırak", "shifts": [{"at": "Has Fırın", "from": "05:30", "to": "12:30",
                                            "days": [1, 2, 3, 4, 5, 6], "wage": 10}]}
SHOP = "Çınarlı:Has Fırın:ana oda:tezgâh"


def resident(name, job=None, home="Yılmazların evi", address=SHOP):
    p = make_persona(name)
    p.scratch.job, p.scratch.living_area, p.scratch.act_address = job, home, address
    return p


def town(*people):
    return {p.name: p for p in people}


def lookup(people):
    return lambda name: getattr(people.get(name), "scratch", None)


class ShopStateTest(Base):
    def setUp(self):
        super().setUp()
        places.set_active(places.Registry({**DATA, "sectors": {
            **DATA["sectors"], "Has Fırın": {**DATA["sectors"]["Has Fırın"], "shop": True}}}))
        self.me = resident("Hasan Yılmaz", BAKER)
        self.yusuf = resident("Yusuf Korkmaz", APPRENTICE, "Korkmazların evi")
        self.wife = resident("Zeynep Yılmaz", None, "Yılmazların evi")
        self.cust = resident("Zehra Erdem", None, "Erdemlerin evi")

    def state(self, here):
        people = town(self.me, self.yusuf, self.wife, self.cust)
        return work.shop_state(self.me.scratch, here, lookup(people))

    def test_nobody_here_is_an_empty_shop(self):
        self.assertEqual(self.state([]), ("Has Fırın", []))

    def test_coworker_and_household_are_no_customers(self):
        self.assertEqual(self.state(["Yusuf Korkmaz", "Zeynep Yılmaz"]), ("Has Fırın", []))

    def test_someone_else_is_a_customer(self):
        self.assertEqual(self.state(["Yusuf Korkmaz", "Zehra Erdem"]),
                         ("Has Fırın", ["Zehra Erdem"]))

    def test_not_a_worker_or_not_a_shop_has_no_state(self):
        self.assertIsNone(work.shop_state(self.cust.scratch, [], lookup(town(self.cust))))
        self.me.scratch.act_address = "Çınarlı:Yılmazların evi:salon:koltuk"
        self.assertIsNone(self.state([]))

    def test_step_prompt_names_the_empty_shop(self):
        self.me.scratch.job = BAKER
        self.me._in_building = []
        with mock.patch.object(cs, "_get_recent_memories", return_value=""):
            text = cs.build_step_prompt(self.me, [], [], LOCS)
        self.assertIn("SHOP: Has Fırın is empty: no customer is here now.", text)

    def test_step_prompt_lists_customers_and_not_the_coworker(self):
        cs._town.update(town(self.yusuf, self.cust))
        self.addCleanup(cs._town.clear)
        self.me._in_building = ["Yusuf Korkmaz", "Zehra Erdem"]
        with mock.patch.object(cs, "_get_recent_memories", return_value=""):
            text = cs.build_step_prompt(self.me, [], [("Zehra Erdem", "bekliyor", 1)], LOCS)
        self.assertIn("SHOP: Has Fırın, customers here: Zehra Erdem.", text)
        self.assertNotIn("is empty", text)

    def test_a_visitor_in_the_shop_is_a_customer(self):
        # review B1: the visitor's line moves inbox -> heard, the shop was "empty" to a baker
        # alone who was talking to them
        self.me._in_building = []
        self.me.scratch.player_inbox = [("Ziyaretçi", "Merhaba, ekmek var mı?")]
        self.me.scratch.player_channel = "body"
        with mock.patch.object(cs, "_get_recent_memories", return_value=""):
            text = cs.build_step_prompt(self.me, [], [], LOCS)
        self.assertIn("SHOP: Has Fırın, customers here: Yabancı.", text)
        self.assertNotIn("is empty", text)
        self.me.scratch.visitor_name = "Deniz"
        self.assertEqual(self.state([]), ("Has Fırın", ["Deniz"]))

    def test_a_message_from_far_is_no_customer(self):
        self.me.scratch.player_heard = [("Ziyaretçi", "Merhaba")]
        self.me.scratch.player_channel = "phone"
        self.assertEqual(self.state([]), ("Has Fırın", []))


class EmptyCaptionTest(unittest.TestCase):
    CUSTOMER_FICTION = (
        "kapıyı genişçe açıp ilk müşterileri gülümseyerek karşılıyor",
        "lokantayı açıp ilk müşterileri karşılamaya başlıyor",
        "tezgahın arkasında dikilip gelen müşterileri güleryüzle karşılıyor",
        "müşterileri karşılayıp reçeteleri kontrol ediyor",
        "fırından çıkan müşterilere sıcak simit ve ekmek satmaya başlıyor",
        "sıcak ekmekleri müşterilere sunuyor",
        "Yeni gelen peynirleri raflara dizip müşterilere tanıtır",
    )
    FINE = (
        "tezgahın arkasına geçip ilk müşterileri beklerken rafları düzenliyor",
        "tezgahın arkasında durup dükkanı açan ilk müşterileri bekliyor",
        "tezgahın arkasında durup müşterileri karşılamayı bekliyor",
        "tezgâhtaki ekmekleri müşterilere sunmak için düzenliyor",
        "Hasan'a yeni peynir çeşidinin müşterilere uygun olup olmadığını soruyor",
        "rafları düzenliyor",
        "müşteri verilerini deftere geçiriyor",
        "müşteri listesinin satırlarını kontrol ediyor",
    )

    def test_customer_service_in_an_empty_shop_is_rewritten(self):
        for text in self.CUSTOMER_FICTION:
            out = work.empty_shop_caption(text)
            self.assertEqual(out, work.ALONE_CAPTION, text)
        # and what it says is itself not rewritten again
        self.assertEqual(work.empty_shop_caption(work.ALONE_CAPTION), work.ALONE_CAPTION)

    def test_waiting_and_preparing_stay(self):
        for text in self.FINE:
            self.assertEqual(work.empty_shop_caption(text), text)

    def test_persona_rewrites_only_when_alone_in_own_shop(self):
        places.set_active(places.Registry({**DATA, "sectors": {
            **DATA["sectors"], "Has Fırın": {**DATA["sectors"]["Has Fırın"], "shop": True}}}))
        self.addCleanup(places.set_active, None)
        me = resident("Hasan Yılmaz", BAKER)
        yusuf = resident("Yusuf Korkmaz", APPRENTICE, "Korkmazların evi")
        cust = resident("Zehra Erdem", None, "Erdemlerin evi")
        text = "sıcak ekmekleri müşterilere sunuyor"
        for here, people, changed in (([], [me], True), (["Yusuf Korkmaz"], [me, yusuf], True),
                                      (["Zehra Erdem"], [me, cust], False)):
            me._in_building = here
            with mock.patch("persona.persona.cli"):
                out = me._empty_shop_caption(text, SHOP, town(*people))
            self.assertEqual(out != text, changed, here)
        # walking to the shop from elsewhere: nobody can be judged yet
        me._in_building = []
        me.scratch.act_address = "Çınarlı:Arasta:meydan:bank"
        self.assertEqual(me._empty_shop_caption(text, SHOP, town(me)), text)
        # a visitor (the player) standing in the shop is a customer; a message from far is not
        me.scratch.act_address, me.scratch.player_heard = SHOP, [("Ziyaretçi", "merhaba")]
        me.scratch.player_channel = "body"
        self.assertEqual(me._empty_shop_caption(text, SHOP, town(me)), text)
        me.scratch.player_channel = "phone"
        with mock.patch("persona.persona.cli"):
            self.assertEqual(me._empty_shop_caption(text, SHOP, town(me)), work.ALONE_CAPTION)


if __name__ == "__main__":
    unittest.main()
