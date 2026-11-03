"""Regression tests for review inceleme-b24 #2, #3, #5: a ready coffee taken in one
action and drunk in the next was held as "kahvesini bekliyor", any "alıyor" in a shop
was a 150 TL purchase, and "Kurabiyeyi de yanına bıraktım" served nothing.
No real Claude calls."""

from persona import money
from tests.test_yasam_tur9a import KLAUS, MARIA, OWNERS, wallet
from tests.test_yasam_tur14a import CAFE, at, body, step
from tests.test_yasam_tur16a import OwnerRegistry
from tests.test_yasam_tur20a import isabella
from tests.test_yasam_tur24a import guest_entry, ordering_klaus, shopper

DRINKS_IT = "masasında kahvesini yudumluyor"


# --------------------------------------------------------------------------- #2 ready, taken
class ReadyThenTakenTest(OwnerRegistry):
    """#2: "kahven hazır", then "kahvesini alıp masasına oturuyor" (no eating verb) and
    "kahvesini yudumluyor": the take was not seen, the drink was held as waiting."""

    def ready(self, line="Klaus, kahven hazır."):
        isa = isabella("tezgâhın arkasında bekliyor", at(17, 4))
        klaus = ordering_klaus(at(16, 35))
        money.served(isa, line, KLAUS)
        self.assertIsNone(guest_entry()["served"])  # ready is not handed over
        return klaus

    def test_taken_then_drunk(self):
        klaus = self.ready()
        step(klaus, "kahvesini alıp masasına oturuyor")
        self.assertEqual(klaus.money, 475)
        step(klaus, DRINKS_IT)
        self.assertEqual(klaus.act_description, DRINKS_IT)
        self.assertEqual(klaus.money, 475)  # billed once

    def test_taken_on_the_way_to_the_table(self):
        klaus = self.ready()
        klaus.planned_path, klaus.on_site = [(1, 1), (2, 1)], False
        step(klaus, "kahvesini alıp masasına doğru yürüyor")
        self.assertEqual(guest_entry()["served"]["what"], "coffee")
        klaus.planned_path, klaus.on_site = [], True
        step(klaus, DRINKS_IT)
        self.assertEqual(klaus.act_description, DRINKS_IT)
        self.assertEqual(klaus.money, 475)

    def test_taking_another_thing_is_not_the_ready_one(self):
        klaus = self.ready("Klaus, pastan hazır.")
        step(klaus, "kahvesini alıp masasına oturuyor")
        self.assertEqual(klaus.money, 500)
        step(klaus, DRINKS_IT)
        self.assertEqual(klaus.act_description, "kahvesini bekliyor")

    def test_taking_nothing_named_is_no_take(self):
        klaus = self.ready()
        step(klaus, "çantasını alıp masasına oturuyor")
        self.assertEqual(klaus.money, 500)
        self.assertIsNone(guest_entry()["served"])

    def test_no_ready_no_take(self):
        isa = isabella("tezgâhın arkasında bekliyor", at(17, 4))
        klaus = ordering_klaus(at(16, 35))
        money.served(isa, "Kahven birazdan hazır olur Klaus.", KLAUS)
        step(klaus, "kahvesini alıp masasına oturuyor")
        self.assertEqual(klaus.money, 500)


# --------------------------------------------------------------------------- #3 shop takes
class ShopTakeIsNotAlwaysBuyingTest(OwnerRegistry):
    """#3: taking advice, help, one's phone or a basket in a shop was a 150 TL purchase."""

    BUYS = ("tezgâhta balon ve kalp süslerini alıp kasada ödemesini yapıyor",
            "Harvey Oak Supply Store'da yarınki parti için balon ve kalp süsleri alıyor",
            "parti için balon ve kalp süslerini tezgâhtan alıyor",
            "balonları ve kırmızı kurdeleyi alıp kasaya götürüyor",
            "doğum günü kartı ve havai fişek alıyor",
            "yeni bir telefon kılıfı alıyor")
    NOT_BUYS = ("satıcıdan tavsiye alıyor",
                "satıcıdan yardım alıyor",
                "telefonunu eline alıp arıyor",
                "raftan bir ürünü eline alıp inceliyor",
                "sepet alıp rafların arasında dolaşıyor",
                "satıcıdan bir öneri alıyor",
                "kasiyerden izin alıp depoya bakıyor",
                "kredi kartını geri alıp çantasına koyuyor")

    def test_the_goods_are_bought(self):
        for act in self.BUYS:
            s = shopper(act)
            money.update(s, OWNERS)
            self.assertEqual(s.money, 1350, act)

    def test_other_takes_are_not(self):
        for act in self.NOT_BUYS:
            s = shopper(act)
            money.update(s, OWNERS)
            self.assertEqual(s.money, 1500, act)


# --------------------------------------------------------------------------- #5 yanına
class BesideItTest(OwnerRegistry):
    """#5: "Buyur Maria, kahven hazır. Kurabiyeyi de yanına bıraktım" (kosu log): the
    cookie was neither billed nor eaten."""

    LINE = ("Buyur Maria, kahven hazır. Kurabiyeyi de yanına bıraktım, savunmasını yapmaya "
            "devam edebilirsin.")

    def test_put_beside_it_is_served_with_it(self):
        self.assertEqual(len(money._serving(self.LINE, None)), 2)
        isa = isabella("tezgâhın arkasında bekliyor", at(16, 40))
        maria = body(wallet(MARIA, "masaya oturuyor", CAFE, at=at(16, 35)), hunger=63.0)
        money.update(maria, OWNERS)
        money.served(isa, self.LINE, MARIA)
        self.assertEqual(maria.money, 455)  # coffee 25 + cookie 20

    def test_beside_it_without_a_serving_before_is_not(self):
        # Real lines (kosu logs): a bargain and a promise, nothing served before them
        for line in ("Kurabiyeler kuru çıkarsa sen de bir cümle yazarsın, ben de yanına bir "
                     "tost koyarım. Pazarlık kabul.",
                     "Tamam Maria, yemeğin hazırlanıyor. Açlıktan ölmeden önce bir kurabiye "
                     "de yanına gelsin.",
                     "Kurabiyeyi de yanına bıraktım."):
            self.assertEqual(money._serving(line, None), [], line)
