"""Regression tests for hakem-kosu26 #2, #6, #7, #8 (plan slot) and "what would it take" #6
(repeated free-choice chores), and inceleme-b32 #1-#4, round B33a. No real Claude calls.

hakem #2: Maria's own "erken öğle yemeği yiyor" became her order (12:15) after a coffee
served at 09:43; she was not "unserved", so the owner's walk-up never came, and the sandwich
served at 12:46 was free: Isabella's "Sabır bu kafede bedava Maria, sandviç de birazdan
hazır." at 12:39 was taken as a treat of the sandwich. #7: Klaus sat 11:28-11:46 under
"tuvaletten çıkıp kafe masasına oturuyor, ..." (a walk caption), the served cookie fed
nothing; Maria's second cookie of the visit (11:42, counter) was neither billed nor fed."""
from types import SimpleNamespace as N

from persona import money
from persona.prompt_template import claude_structure as cs
from tests.test_yasam_tur9a import COUNTER, ISA, KLAUS, MARIA, OWNERS, wallet
from tests.test_yasam_tur14a import CAFE, at, body, step
from tests.test_yasam_tur14b import MARIA_ROOM, Town, resident
from tests.test_yasam_tur16a import OwnerRegistry
from tests.test_yasam_tur20a import owner_persona
from tests.test_yasam_tur26a import prompt
from tests.test_yasam_tur32a import KLAUS_ROOM, OrderTest

TOILET = "the Ville:Hobbs Cafe:cafe bathroom:toilet"
SEATED = "tuvaletten çıkıp kafe masasına oturuyor, açlığını gidermek için bir şeyler arıyor"


def cafe(when):
    isa = wallet(ISA, "tezgâhın arkasında bekliyor", COUNTER, at=when, job={"owns": ["Hobbs Cafe"]})
    money.update(isa, OWNERS)
    return isa


def say(isa, when, line, to, act=None):
    isa.curr_time = when
    if act:
        isa.act_description = act
    money.update(isa, OWNERS)
    money.served(isa, line, to)


def maria_served_at_nine(hunger=45.0):
    """Maria at a table since 09:23, a latte and cookies served at 09:43 (run 26)."""
    isa = cafe(at(9, 20))
    maria = body(wallet(MARIA, "Hobbs Cafe'de bir köşeye oturup fizik notlarını açıyor", CAFE,
                        at=at(9, 23)), hunger=hunger)
    money.update(maria, OWNERS)
    money.ordered(maria, "Bir latte alabilir miyim?", ISA)
    say(isa, at(9, 43), "Buyur, sıcak ve köpüklü latten. Kurabiyeler de fırından yeni çıktı.",
        MARIA, "Maria'nın masasına latteyi ve sıcak kurabiyeleri servis ediyor")
    step(maria, maria.act_description, 20)
    return isa, maria


# --------------------------------------------------------------------------- hakem #2

class AHeldOrderWakesTheOwnerTest(OwnerRegistry):
    """hakem-kosu26 #2: a held eating caption after an earlier serving was no waiting guest:
    money.unserved (the owner's walk-up after SERVE_WALK_UP, the prompt's "go over") only
    knew guests served nothing."""

    def test_a_held_caption_after_a_serving_is_waiting(self):
        isa, maria = maria_served_at_nine()
        self.assertEqual(money.unserved(isa, OWNERS), [])
        maria.act_address = CAFE
        step(maria, "erken öğle yemeği yiyor", 151)  # 12:14
        self.assertEqual(maria.act_description, "yemeğini bekliyor")
        self.assertEqual(money.unserved(isa, OWNERS), [(MARIA, at(12, 14))])
        say(isa, at(12, 46), "Buyur Maria, sandviçin hazır.", MARIA,
            "hazırlanan sandviçi Maria'nın masasına götürüp servis ediyor")
        self.assertEqual(money.unserved(isa, OWNERS), [])

    def test_a_new_ask_after_a_serving_is_waiting(self):
        isa, maria = maria_served_at_nine()
        maria.curr_time = at(12, 0)
        money.ordered(maria, "Bir sandviç alabilir miyim?", ISA)
        self.assertEqual(money.unserved(isa, OWNERS), [(MARIA, at(12, 0))])

    def test_asking_again_for_what_came_is_no_wait(self):
        isa, maria = maria_served_at_nine()
        maria.curr_time = at(10, 0)
        money.ordered(maria, "Bu latte çok güzel, bir latte daha olur mu?", ISA)
        self.assertEqual(money.unserved(isa, OWNERS), [])

    def test_the_owner_prompt_says_go_over(self):
        isa = owner_persona(at(12, 21), guest=MARIA)
        maria = body(wallet(MARIA, "Hobbs Cafe'de oturuyor", CAFE, at=at(9, 23)), hunger=45.0)
        money.update(maria, OWNERS)
        money.ordered(maria, "Bir latte alabilir miyim?", ISA)
        isa.scratch.curr_time = at(9, 43)
        isa.scratch.money_time = at(9, 43)
        money.served(isa.scratch, "Buyur, latten.", MARIA)
        step(maria, "erken öğle yemeği yiyor", 171)
        isa.scratch.curr_time = at(12, 21)
        text = prompt(isa, [(MARIA, "yemeğini bekliyor", 4)])
        self.assertIn("Maria 12:14'te yemek istedi", text)
        self.assertIn("Go over, serve what they asked for", text)


class PatienceIsNoTreatTest(OwnerRegistry):
    """hakem-kosu26 #2: "Sabır bu kafede bedava Maria, sandviç de birazdan hazır." (12:39)
    made the 12:46 sandwich a treat: Maria 455 -> 455, Isabella 1500 -> 1500."""

    def setup_cafe(self):
        isa = cafe(at(12, 30))
        maria = body(wallet(MARIA, "masasında sandviçini bekliyor", CAFE, at=at(12, 30)),
                     hunger=60.0)
        money.update(maria, OWNERS)
        money.ordered(maria, "Bir sandviç alabilir miyim?", ISA)
        return isa, maria

    def test_a_free_thing_that_is_no_food_frees_nothing(self):
        for line in ("Sabır bu kafede bedava Maria, sandviç de birazdan hazır.",
                     "Bedava sabır bu kadar kötüye kullanılmaz Maria, bir tanesiyle yetin.",
                     "Sandviç geliyor; parasını unutma, bedava değil bu.",
                     "Tamam Maria, sosyoloji dersini de sandviçin yanında ücretsiz veririz."):
            money._guests.clear()
            isa, maria = self.setup_cafe()
            say(isa, at(12, 39), line, MARIA)
            say(isa, at(12, 46), "Buyur Maria, sandviçin hazır.", MARIA)
            self.assertEqual(maria.money, 500 - money.MEAL_PRICE, line)

    def test_a_treat_is_still_free(self):
        for line in ("Sandviç ikram, birazdan gelir.", "Pazarlık yok, sandviç bedava.",
                     "Bu sefer ücretsiz, sandviç birazdan hazır."):
            money._guests.clear()
            isa, maria = self.setup_cafe()
            say(isa, at(12, 39), line, MARIA)
            say(isa, at(12, 46), "Buyur Maria, sandviçin hazır.", MARIA)
            self.assertEqual(maria.money, 500, line)


# --------------------------------------------------------------------------- hakem #7

class SeatedAfterAWalkEatsTest(OwnerRegistry):
    """hakem-kosu26 #7: 11:32 "Buyur Klaus, kahven ve kurabiyen" billed 45 TL and his
    hunger went 68 -> 70: his caption was a walk ("tuvaletten çıkıp ... oturuyor")."""

    def klaus(self):
        isa = cafe(at(11, 20))
        klaus = body(wallet(KLAUS, "tuvaleti kullanıyor", TOILET, at=at(11, 24)), hunger=66.0)
        money.update(klaus, OWNERS)
        step(klaus, SEATED, 4, CAFE)
        money.ordered(klaus, "Tamam, kahve olsun. Bana bir sandviç getirirsen sevinirim.", ISA)
        step(klaus, SEATED, 4)
        return isa, klaus

    def test_the_served_cookie_feeds_and_is_billed(self):
        isa, klaus = self.klaus()
        before = klaus.needs["hunger"]
        say(isa, at(11, 32), "Buyur Klaus, kahven ve kurabiyen. Sandviç için bir dakika daha.",
            KLAUS, "Klaus'a kahvesini ve bir kurabiye servis ediyor")
        self.assertEqual(klaus.money, 500 - money.SNACK_PRICE - money.DRINK_PRICE)
        self.assertLess(klaus.needs["hunger"], before - 20)

    def test_the_sandwich_is_eaten_once(self):
        isa, klaus = self.klaus()
        say(isa, at(11, 41), "Buyur Klaus, sandviçin hazır.", KLAUS,
            "Klaus'a sandviçini masasına götürüyor")
        self.assertEqual(klaus.money, 500 - money.MEAL_PRICE)
        fed = klaus.needs["hunger"]
        self.assertLess(fed, 30)
        klaus.planned_path = [(1, 1)]
        step(klaus, "sandviçini bitirip kafeden çıkıyor, kütüphaneye geri dönüyor", 5)
        self.assertGreaterEqual(klaus.needs["hunger"], fed)  # the walk-out feeds no more

    def test_on_the_way_it_waits_for_the_seat(self):
        isa, klaus = self.klaus()
        klaus.planned_path = [(1, 1)]
        step(klaus, "kafe masasına doğru yürüyor")
        before = klaus.needs["hunger"]
        say(isa, at(11, 33), "Buyur Klaus, kurabiyen.", KLAUS)
        self.assertGreaterEqual(klaus.needs["hunger"], before)


class ASecondCookieIsASaleTest(OwnerRegistry):
    """hakem-kosu26 #7: 11:42 "tezgâhtan bir kurabiye alıp masasında yemeye başlıyor", two
    hours after the 09:43 cookies of the same visit, and 11:44 "Buyur Maria, kurabiyen":
    hunger 53 -> 58, nothing billed."""

    def test_the_counter_cookie_is_billed_and_fed_once(self):
        isa, maria = maria_served_at_nine()
        paid = maria.money
        step(maria, "tezgâhtan bir kurabiye alıp masasında yemeye başlıyor", 118, COUNTER)
        self.assertEqual(maria.money, paid - money.SNACK_PRICE)
        took = maria.needs["hunger"]
        step(maria, "tezgâhtan bir kurabiye alıp masasında yemeye başlıyor", 2)
        eaten = maria.needs["hunger"]
        self.assertLess(eaten, took - 5)
        # the owner hands over the same cookie: no second bill, no second snack's worth
        say(isa, at(11, 44), "Buyur Maria, kurabiyen.", MARIA,
            "Maria'nın masasına kurabiyesini götürüyor")
        self.assertEqual(maria.money, paid - money.SNACK_PRICE)
        self.assertEqual(maria.needs["hunger"], eaten)
        # the same caption on the next steps is the same take
        step(maria, "tezgâhtan bir kurabiye alıp masasında yemeye başlıyor", 1)
        self.assertEqual(maria.money, paid - money.SNACK_PRICE)

    def test_a_cookie_handed_a_sitting_later_is_billed(self):
        isa, maria = maria_served_at_nine()
        paid = maria.money
        step(maria, maria.act_description, 100)
        before = maria.needs["hunger"]
        say(isa, at(11, 44), "Buyur Maria, kurabiyen.", MARIA,
            "Maria'nın masasına kurabiyesini götürüyor")
        self.assertEqual(maria.money, paid - money.SNACK_PRICE)
        self.assertLess(maria.needs["hunger"], before)


# --------------------------------------------------------------------------- hakem #6

class TheFirstHourIsNoEmptyCafeTest(Town, OwnerRegistry):
    """hakem-kosu26 #6: 08:16:30 "kimse gelmedi" 20 minutes after opening at 07:56; and a
    service wait with a guest in the room is not "nothing has come of it"."""

    def owner(self, opened, started, now, guests=()):
        isa = owner_persona(opened, guest=MARIA)
        s = isa.scratch
        s.money_time = opened
        s.act_description = "kapıyı açıp tezgâhın arkasında ilk müşterileri bekliyor"
        money.update(s, OWNERS)  # opens the place
        s.act_start_time, s.curr_time = started, now
        isa._in_room = list(guests)
        return isa

    def test_twenty_minutes_after_opening(self):
        isa = self.owner(at(7, 56), at(7, 56), at(8, 16))
        text = prompt(isa, [])
        self.assertNotIn("nothing has come of it", text)
        self.assertNotIn("kimse gelmedi", text)
        self.assertIn("07:56", text)

    def test_after_the_first_hour_it_is_said(self):
        isa = self.owner(at(7, 56), at(8, 50), at(9, 10))
        self.assertIn("nothing has come of it", prompt(isa, []))

    def test_a_guest_in_the_room_is_no_empty_cafe(self):
        isa = self.owner(at(7, 56), at(12, 40), at(13, 1), guests=[MARIA])
        isa.scratch.act_description = "kasayı kontrol ederek gelecek müşterileri bekliyor"
        text = prompt(isa, [])
        self.assertNotIn("nothing has come of it", text)
        self.assertNotIn("NO CUSTOMERS", text)


# --------------------------------------------------------------------------- hakem #8

KLAUS_PLAN = [["uyuyor", 420], ["duş alıp kahvaltı yapıyor", 64],
              ["kütüphanede makalesini yazıyor", 574],
              ["Hobbs Cafe'de akşam yemeği yiyor ve kahvesini içiyor", 95],
              ["Hobbs Cafe'de tanıdık bir yüzle oturup makale ve siyaset üzerine sohbet ediyor",
               96],
              ["odasında makale taslağını gözden geçiriyor", 95]]


class TheEveningSlotCallsTest(Town):
    """hakem-kosu26 #8: Klaus asked Isabella at 18:24 "bu akşam bir süre burada olacak
    mısın?" ("Buradayım Klaus, kafe yedi buçuğa kadar açık"), walked home at 18:26 and sat
    in his room through his own 19:13 cafe slot."""

    def klaus(self, when, address=KLAUS_ROOM):
        klaus = resident(KLAUS, address, when)
        klaus.scratch.f_daily_schedule = [list(x) for x in KLAUS_PLAN]
        klaus.scratch.act_description = "masasında makalesini yazıyor"
        klaus.a_mem = N(seq_chat=[N(created=at(18, 24), object=ISA, filling=[
            [KLAUS, "Isabella, bu akşam bir süre burada olacak mısın? Makaleyle ilgili bir "
                    "şey sormak istiyorum.", ISA],
            [ISA, "Buradayım Klaus, kafe yedi buçuğa kadar açık. Makaleni sor.", KLAUS]])])
        return klaus

    def test_the_slot_is_called_before_it_starts(self):
        klaus = self.klaus(at(19, 0))
        lines = cs._plan_slot_lines(klaus)
        self.assertEqual(len(lines), 1)
        self.assertIn("19:13", lines[0])
        self.assertIn("Hobbs Cafe", lines[0])
        self.assertIn("Buradayım Klaus, kafe yedi buçuğa kadar açık", lines[0])

    def test_in_the_step_prompt(self):
        klaus = self.klaus(at(19, 5))
        klaus.a_mem = None
        self.assertIn("Planında 19:13", prompt(klaus, []))

    def test_once_and_only_when_it_fits(self):
        klaus = self.klaus(at(19, 0))
        self.assertTrue(cs._plan_slot_lines(klaus))
        klaus.scratch.curr_time = at(19, 10)
        self.assertEqual(cs._plan_slot_lines(klaus), [])  # said once
        klaus = self.klaus(at(18, 30))
        self.assertEqual(cs._plan_slot_lines(klaus), [])  # too early
        klaus = self.klaus(at(19, 0), address=CAFE)
        self.assertEqual(cs._plan_slot_lines(klaus), [])  # already there


# --------------------------------------------------------------------------- what it takes #6

class RepeatedChoresAreSeenTest(Town):
    """hakem-kosu26 "what would it take" #6: cookie dough 07:11, 13:01, 14:19, 18:21 and the
    Sofia message 11:17, 15:19, 19:33 in free choice: "(bugün ... yaptın)" was only on the
    goal and plan lines."""

    def isabella(self, now, done):
        isa = resident(ISA, COUNTER, now)
        isa.scratch.job = {"owns": ["Hobbs Cafe"]}
        isa.scratch.act_description = "tezgâhın arkasında bardak siliyor"
        isa.scratch.act_start_time = now
        isa.scratch.done_today = done
        return isa

    def test_twice_done_warns_before_a_third(self):
        isa = self.isabella(at(14, 10), [
            (at(7, 11), "mutfak tezgâhında yarınki parti için kurabiye hamuru yoğuruyor"),
            (at(9, 51), "mutfak tezgâhında parti için kek hamuru hazırlıyor"),
            (at(13, 1), "mutfak tezgâhında yarınki parti için kurabiye hamuru hazırlıyor"),
            (at(13, 21), "hazırlanan kurabiye hamurunu tepsiye dizip fırına koyuyor")])
        lines = cs._done_chore_lines(isa.scratch)
        dough = [x for x in lines if "kurabiye hamuru" in x]
        self.assertEqual(len(dough), 1)
        self.assertIn("07:11'de", dough[0])
        self.assertIn("13:01'de yine yaptın", dough[0])
        self.assertIn("üçüncü kez", dough[0])
        cake = [x for x in lines if "kek hamuru" in x]
        self.assertEqual(len(cake), 1)
        self.assertIn("09:51'de", cake[0])
        self.assertNotIn("üçüncü kez", cake[0])
        self.assertIn("13:01'de yine yaptın", prompt(isa, []))

    def test_the_message_written_once_is_said(self):
        isa = self.isabella(at(15, 0), [
            (at(11, 17), "telefondan kuzeni Sofia'ya parti hakkında kısa bir mesaj yazıyor")])
        lines = cs._done_chore_lines(isa.scratch)
        self.assertEqual(len(lines), 1)
        self.assertIn("11:17'de", lines[0])

    def test_the_action_under_way_is_not_done(self):
        isa = self.isabella(at(13, 5), [
            (at(13, 1), "mutfak tezgâhında yarınki parti için kurabiye hamuru hazırlıyor")])
        isa.scratch.act_start_time = at(13, 1)
        self.assertEqual(cs._done_chore_lines(isa.scratch), [])


# --------------------------------------------------------------------------- inceleme-b32

class ANoIsNoOrderTest(OrderTest):
    """inceleme-b32 #1-#3: a no with "şimdi/sadece + food", a deferral other than "sonra
    alırım" and praise before "ama yedim" were orders."""

    def test_no_order(self):
        for line in ("Şimdi kahve istemiyorum, tokum.", "Şimdi kahve almayayım, sadece oturacağım.",
                     "Sadece kahve istemiyorum, teşekkürler.", "Sadece su, bir şey istemiyorum.",
                     "Kurabiye mi? Tokum, bir dahakine alırım.", "Kahve mi? Bir dahaki sefere alırım.",
                     "Kahve mi? Şimdi değil, birazdan alırım.", "Tost mu? Harika ama yedim.",
                     "Tost mu? Harika ama az önce yedim, teşekkürler.",
                     "Kahve mi? Nefis kokuyor ama ben doydum."):
            self.assertIsNone(self.order_of(line)[0], line)

    def test_still_orders(self):
        for line in ("Tokum ama kahve alırım.", "Tokum, sadece kahve.",
                     "Kahveyi sonraya bırakayım, şimdi tost.", "Tost mu? Harika olur!",
                     "Bir kahve alabilir miyim?", "Şimdi bir tost alayım."):
            self.assertEqual(self.order_of(line)[0], line, line)


ISA_DAY = [["uyuyor", 360], ["kafeyi açıp hazırlık yapıyor", 120], ["kafede çalışıyor", 720],
           ["kafeyi kapatıp toparlıyor", 30], ["evde dinleniyor", 210]]


class TheOwnerEveningWaitsForClosingTest(Town):
    """inceleme-b32 #4: from 18:00 the owner whose cafe closes at 20:00 got "uğrayabilir ya da
    çağırabilirsin" and the evening goals header with two hours of work left."""

    def test_open_until_the_closing_slot_ends(self):
        isa = resident(ISA, COUNTER, at(18, 30))
        isa.scratch.job = {"owns": ["Hobbs Cafe"]}
        isa.scratch.f_daily_schedule = [list(x) for x in ISA_DAY]
        self.assertFalse(cs._evening_free(isa.scratch))
        isa.scratch.curr_time = at(19, 59)
        self.assertFalse(cs._evening_free(isa.scratch))
        isa.scratch.curr_time = at(20, 31)
        self.assertTrue(cs._evening_free(isa.scratch))

    def test_others_have_their_evening_at_six(self):
        maria = resident(MARIA, MARIA_ROOM, at(18, 0))
        self.assertTrue(cs._evening_free(maria.scratch))
        isa = resident(ISA, COUNTER, at(18, 0))
        isa.scratch.job = {"owns": ["Hobbs Cafe"]}
        isa.scratch.f_daily_schedule = [["uyuyor", 360], ["kafede çalışıyor", 1080]]
        self.assertTrue(cs._evening_free(isa.scratch))  # no closing slot: the hour decides

