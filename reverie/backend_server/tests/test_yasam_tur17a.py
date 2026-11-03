"""Regression tests for the B15a/B16a/B16b review (inceleme-b16 #1-#6): a running-joke
counter that names the cafe's menu, a real handover thrown away for a promise in the same
sentence, a wasted scene wake, "hazır" in the future served while carrying something,
"şekerli/sade" not a thing and "getirmeyi unutma" serving a cookie, and the tile event's
subject taken from the model. No real Claude calls."""

import json

from persona import emotions, money
from persona.prompt_template import claude_structure as cs
from tests.test_yasam_tur9a import COUNTER, ISA, KLAUS, MARIA, OWNERS, wallet
from tests.test_yasam_tur14a import CAFE, at
from tests.test_yasam_tur14b import Town
from tests.test_yasam_tur16a import EVENING, OwnerRegistry, SceneEndFeelingTest


# --------------------------------------------------------------------------- 1. repeats

# Run 15 (base_the_ville_isabella_maria_klaus_20261103_103045), 09:23 at the cafe
PARTY_TALK = [
    [ISA, "Maria! Tam zamanında geldin, bu sabah kafe bomboştu. Bak, yarın için süslerimi "
          "asıyorum, kaç kişi partiye gelir sence?"],
    [MARIA, "Isabella! Parti için girlanda mı alıyorsun? Ben de sabahtan beri balon gibi "
            "şişmiş bir kuantum durumuyum, ama henüz patlamadım."],
    [ISA, "Maria, kahvaltını bitir, sorun yok. Yarın 14 Şubat'ta saat beşten yediye kadar "
          "kafede parti var, gelmezsen ayıp olur!"],
    [MARIA, "Parti mi? Gelirim tabii, ama önce kahvemi bitirmem lazım. Bu sabah entropim çok "
            "yüksek."],
    [ISA, "Entropin yüksekse kahve şart Maria. Her zamanki sütlü mü, yoksa bugün siparişini "
          "değiştiriyor musun?"],
    [MARIA, "Her zamanki sütlüsü olsun, ama bu sefer şekerini çift koy. Kuantum dünyasında "
            "enerji lazım."],
    [ISA, "Çift şeker mi? Demek siparişini değiştiriyorsun Maria, bunu da not ediyorum. "
          "Kahven geliyor, bir de yarın partiye gelmeyi unutma."],
    [MARIA, "Tamam, söz veriyorum, partiye gelirim. Kahve için teşekkürler."],
    [ISA, "Söz verdin, unutma. Kahven birazdan masanda olur."],
    [ISA, "Buyur Maria, çift şekerli sütlü kahven. Afiyet olsun, kuantum enerjin de yerine "
          "gelsin."],
    [ISA, "Ödemeni de aldım Maria, teşekkürler. Sen kahveni iç, ben süsleri tamamlayayım."],
    [MARIA, "Girlandalar gerçekten güzel olmuş. Bu sessizlik de benim için biraz fazla fizik "
            "gibi oldu, bir şey söylesene."],
    [ISA, "Beğendin mi gerçekten? Sen de bu sabah kuantumdan konuşuyorsun, ben de süsle cevap "
          "veriyorum. Yarın gelirsen daha güzel görünecek."],
    [MARIA, "Evet, gerçekten beğendim. Yarın kıyafetimi de süsle uyumlu seçerim, merak etme."],
]

# Run 15, 10:55 at the cafe table (27 lines; Maria's "kuantum" in 4 of her lines)
SANDWICH_TALK = [
    [MARIA, "Sandviç mi hazırlıyorsun? Karnım ödevden daha yüksek sesle konuşuyor, bir tane "
            "de bana ayır, parasını öderim."],
    [ISA, "Sandviçi iki kişilik yapıyorum zaten Maria. Parasını ödemene gerek yok, bu sefer "
          "ikram, ama bir dahaki sefere borç defterine yazarım."],
    [MARIA, "İkram mı? Bu sabah kahve, şimdi sandviç... Bu kafenin sadakat programına üye "
            "olmuşum galiba. Teşekkürler!"],
    [ISA, "Sadakat kartın bile yok ama müdavimlerimden birisin, sayılır. Sandviç birazdan "
          "hazır."],
    [MARIA, "Sandviç gelene kadar ikinci soruya bir bakayım. Sen de kek hamurunu fazla "
            "kurcalama, o da fizik gibi kendi kurallarına göre çalışıyor."],
    [ISA, "Kek hamuru fizikten daha uysal Maria, merak etme. Sen ödevine dön, sandviç sana "
          "gelir."],
    [ISA, "Klaus! Hoş geldin. Bu sabah kafe epey sessizdi, sen de gelince iyi oldu. Yarın "
          "akşam beşten yediye kadar parti var, sen de gel."],
    [MARIA, "Selam Klaus! Bu sabah kafeye biraz kuantum gibi geldim, ama parti mi? Belki "
            "gelirim, sen de gelirsen iyi olur."],
    [ISA, "Kuantum gibi gel, kek ve sandviç seni bekliyor. Klaus da gelirse masayı "
          "genişletiriz."],
    [ISA, "Klaus, hoş geldin! Sandviç birazdan hazır. Bir şey içer misin, kahve mi yoksa "
          "başka bir şey mi?"],
    [MARIA, "Klaus, sen de mi kahvaltıya buraya geldin? Bu sabah kuantum enerjimi kahveden "
            "almaya çalışıyorum, senin yanında biraz daha şansım olur mu acaba?"],
    [KLAUS, "Isabella, sandviç ne zaman gelir? Açlıktan kâğıt yiyecek hâle geldim."],
    [ISA, "Sandviçler hazır! Maria, senin payın burada. Klaus, kahven için de birazdan "
          "dönerim, sen ne içeceğini söylemeyi unutma."],
    [MARIA, "Açlık da bir tür potansiyel enerji, Klaus. Sandviç gelince ikimiz de boşalmadan "
            "doluruz."],
    [KLAUS, "Kahve olsun ama küçük. Bu hafta kendime kahve limiti koydum, kimse ciddiye "
            "almıyor."],
    [ISA, "Limit mi? Tamam, küçük yapıyorum. Ama fincanın dibine bir kaşık köpük koyarsam "
          "bunu limit saymam, değil mi?"],
    [MARIA, "Kahve limiti mi? Kuantum mekaniğinde limit yok Klaus, sadece belirsizlik var. "
            "Sen de bir köpükle idare et."],
    [KLAUS, "Köpük de kahveden sayılır. Ama bu konuda ben değil, sen karar ver."],
    [ISA, "Karar mı? Tamam, köpük kahveden sayılmaz ama benim kafemde kural benim. Bir dakika "
          "sabret, fincanın hazır."],
    [KLAUS, "Tamam, köpüğü kabul ediyorum. Teşekkürler Isabella."],
    [ISA, "25 lirayı da mı verdin? Köpük parası mı bu? Tamam, fincanı tam kıvamında yapıp sana "
          "getiriyorum."],
    [KLAUS, "Köpük de fiyata dahil herhâlde. Bu kafenin fiyatlandırması da kuantum gibi."],
    [MARIA, "Ölçtükçe fiyat değişiyor demek, kafe de tam bir kuantum sistemi. Sandviçi "
            "gözlemleyince fiyatını öğreneceğiz herhâlde."],
    [ISA, "Ölçmeden bedava Maria, sandviç ikramdı zaten. Ödevini bitir de kuantum sohbetini "
          "sonra yaparız."],
    [ISA, "Buyur Klaus, küçük kahven hazır. Köpüğü de koydum, limit kâğıdını cebine koy."],
    [KLAUS, "Teşekkürler. Limit kâğıdını cebime koydum, bu sefer de kanıtım var."],
    [ISA, "Kanıtı masada tut Klaus, kahve soğumadan iç. Limit mi, bir bakarız."],
]

# Run 15, 12:34 (the owner was told '"kahve" sözünü 5 kez kullandın' while serving it)
COFFEE_TALK = [
    [ISA, "Maria, kahven hazır. Sorunu bitirince gel, soğutmam."],
    [MARIA, "Tamam, bu soruyu iki dakikada bitiriyorum. Kahveyi soğutma, kuantum gibi bozulur."],
    [ISA, "Kuantum kahveyi bozuyorsa sen bozma Maria, iki dakika bekle. Kahve kıvamında."],
    [MARIA, "Tamam, ödevi kapattım sayılır. Kahveyi getirir misin?"],
    [ISA, "Geliyorum Maria, bu sefer kuantum yok, sadece sıcak kahve."],
    [MARIA, "Sadece sıcak kahve, tamam. Bu sefer ölçmeden içeceğim."],
    [ISA, "Ölçmeden iç Maria, bir dakika kaldı. Fincanı getiriyorum."],
    [ISA, "Buyur Maria, sıcak kahven. Ölçmeden iç, yoksa soğur."],
    [MARIA, "Teşekkürler Isabella, bu kahve kuantum mekaniğinden daha iyi bir şey."],
    [ISA, "Kuantumdan iyi olduğunu duymak güzel Maria. Ama kahveyi bitirince kek hamuruna "
          "dokunma, yarına kalsın."],
    [MARIA, "Kek hamuruna dokunmam, kuantum ölçümü bozulur."],
]


class CafeRepeatsTest(Town):
    """#1: "sandviç" in 45 prompt-steps, "kahve" 31, "hazır" 16, "parti" 15; "kuantum" 8."""

    def caught(self, talk):
        """{word} named to anyone at any step of the talk."""
        out = set()
        for i in range(1, len(talk) + 1):
            for name in (ISA, MARIA, KLAUS):
                out |= {w for w, _ in cs._repeated_words(talk[:i], name)}
        return out

    def test_the_joke_is_caught(self):
        self.assertEqual(cs._repeated_words(SANDWICH_TALK, MARIA), [("kuantum", 4)])

    def test_menu_ready_and_party_are_not(self):
        for talk in (PARTY_TALK, SANDWICH_TALK, COFFEE_TALK):
            self.assertLessEqual(self.caught(talk), {"kuantum"}, talk[0][1])

    def test_the_owner_serving_coffee_is_not_told_kahve(self):
        self.assertEqual(cs._repeated_words(COFFEE_TALK, ISA), [])
        self.assertEqual(cs._repeated_words(SANDWICH_TALK, ISA), [])

    def test_the_place_word_is_not_counted(self):
        talk = [[ISA, "Kütüphanede bugün kimse yok."], [ISA, "Kütüphaneye gidiyorum ben."],
                [ISA, "Kütüphanenin kapısı açık."], [ISA, "Kütüphane güzel."]]
        self.assertEqual(cs._repeated_words(talk, ISA), [])


# --------------------------------------------------------------------------- 2/4/5. serving

class CafeServingTest(OwnerRegistry):
    def owner(self, act):
        return wallet(ISA, act, COUNTER, at=at(17, 17), job={"owns": ["Hobbs Cafe"]})

    def guest(self, name, order=None):
        g = wallet(name, "masada oturuyor", CAFE, at=at(17, 17))
        money.update(g, OWNERS)
        if order:
            money.ordered(g, order, ISA)
        return g

    # #2: a promise part throws away the handover in the same sentence
    def test_buyur_with_a_promise_part_still_serves(self):
        self.assertTrue(money._serving("Buyur Klaus, sandviçin hazır, sakın şimdi kâğıda "
                                       "dönüşme."))
        self.assertTrue(money._serving("Buyur Maria, sıcak kahven, otur rahatına bak."))

    def test_a_promise_about_the_rest_is_still_no_serving(self):
        self.assertEqual(money._serving("Maria, kek hazır, şimdi gelir."), [])
        self.assertEqual(money._serving("Kahven hazır, şimdi getiriyorum."), [])
        self.assertEqual(money._serving("Sandviç ikram, birazdan gelir."), [])
        # a handover word beside a promise about the thing itself: still a promise
        self.assertEqual(money._serving("Bu kahve senin, birazdan hazır olacak."), [])
        self.assertEqual(money._serving("Bu kek senin, yarına saklarım"), [])

    def test_klaus_is_billed_for_the_sandwich(self):
        klaus = self.guest(KLAUS)
        isa = self.owner("Klaus'un sandviçini hazırlıyor")
        money.served(isa, "Buyur Klaus, sandviçin hazır, sakın şimdi kâğıda dönüşme.", KLAUS)
        self.assertEqual(klaus.money, 500 - money.MEAL_PRICE)

    # #4: "hazır" ahead of time while carrying something over
    def test_ready_later_is_no_serving_while_handing(self):
        for line in ("Kahve dönünce hazır olur, kuantum gibi bekletmem.",
                     "Sandviç iki dakikaya hazır."):
            self.assertEqual(money._serving(line, handing=True), [], line)

    def test_ready_later_bills_nothing_on_a_handover_walk(self):
        klaus = self.guest(KLAUS)
        isa = self.owner("Klaus'un küçük kahvesini masasına götürüyor")
        money.served(isa, "Sandviç iki dakikaya hazır.", KLAUS)
        money.served(isa, "Kahve dönünce hazır olur, kuantum gibi bekletmem.", KLAUS)
        self.assertEqual(klaus.money, 500)
        self.assertIsNone(money._guests["Hobbs Cafe"][KLAUS]["served"])

    def test_ready_now_while_handing_still_serves(self):
        self.assertTrue(money._serving("Sandviçler hazır! Maria, senin payın burada.",
                                       handing=True))

    # #5: how the coffee is had names it; a reminder is no serving
    def test_buyurun_sugared_and_plain_serves_both(self):
        self.assertTrue(money._serving("Buyurun, Maria şekerli, Klaus sade."))
        maria = self.guest(MARIA, "Bir kahve alabilir miyim, şekerli olsun.")
        klaus = self.guest(KLAUS, "Bana da bir kahve, sade.")
        isa = self.owner("Maria ve Klaus'un kahvelerini masaya götürüyor")
        money.served(isa, "Buyurun, Maria şekerli, Klaus sade.", [MARIA, KLAUS])
        self.assertEqual(maria.money, 500 - money.DRINK_PRICE)
        self.assertEqual(klaus.money, 500 - money.DRINK_PRICE)

    def test_sadece_is_not_plain(self):
        self.assertEqual(money._serving("Buyurun, sadece bakıyorsunuz sanırım."), [])

    def test_bring_your_notes_is_no_cookie(self):
        self.assertEqual(money._serving("Kurabiyeye karşı duramayacağını biliyordum, fizik "
                                        "notlarını da getirmeyi unutma."), [])


# --------------------------------------------------------------------------- 3. scene wake

class SceneWakeAfterFeelingTest(Town):
    """#3: the farewell step's feeling and scene_ended share one curr_time."""

    ended = SceneEndFeelingTest.ended

    def test_no_wake_when_the_last_step_felt(self):
        klaus, _maria = self.ended(EVENING)
        klaus._last_felt = (at(20, 50), 0.6)
        self.assertFalse(emotions.wake_for_scene(klaus))
        self.assertIsNone(klaus._scene_wake)

    def test_wake_when_the_feeling_was_before_the_scene(self):
        klaus, _maria = self.ended(EVENING)
        klaus._last_felt = (at(20, 10), 0.6)
        self.assertTrue(emotions.wake_for_scene(klaus))


# --------------------------------------------------------------------------- 6. tile subject

class TileEventSubjectTest(Town):
    """#6: the ghost purge keys on persona.name; the model's subject is not trusted."""

    def test_subject_is_the_persona(self):
        payload = {"action": {"description": "kahve yapıyor", "duration_minutes": 10,
                              "location": {"sector": "cafe", "arena": "kitchen",
                                           "object": "x"},
                              "event": ["Isabella", "kahve", "yapıyor"]}}
        result = cs.parse_step_response(json.dumps(payload), ISA, ["cafe"],
                                        {"cafe": ["kitchen"]}, {})
        self.assertEqual(result.action.event, (ISA, "kahve", "yapıyor"))


if __name__ == "__main__":
    import unittest
    unittest.main()
