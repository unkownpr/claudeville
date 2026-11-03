"""Regression tests for run 23 (hakem-kosu23 new top 8 #1 prompt side, #3, #4, #8; "reach 90"
#5) and inceleme-b29 #3, round B30a: a plan naming someone with no hour agreed was never said
at the meeting, "bakarım" was taken as settled, "uyumaya çalışıyor" in bed at 22:55 was no
night and "uykuya dalmadan dinleniyor" was one, a taste and a prize were billed, a done goal
was done again, "warmth" led the feeling list, a talk that got its group id asked for a
feeling twice, and a new bag in a shop was not bought. The sentences are the run's own.
No real Claude calls."""

from types import SimpleNamespace as N
from unittest import mock

from persona import money, needs
from persona.prompt_template import claude_structure as cs
from tests.test_persona import make_persona
from tests.test_yasam_tur9a import COUNTER, ISA, KLAUS, MARIA, OWNERS, SEC, wallet
from tests.test_yasam_tur14a import CAFE, at, body, step
from tests.test_yasam_tur14b import Town, resident
from tests.test_yasam_tur16a import OwnerRegistry
from tests.test_yasam_tur26a import prompt

KLAUS_BED = "the Ville:Dorm for Oak Hill College:Klaus Mueller's room:bed"
ISA_BED = "the Ville:Isabella Rodriguez's apartment:main room:bed"
SHOP = "the Ville:Harvey Oak Supply Store:supply store:supply store product shelf"
PUB_SLOT = "The Rose and Crown Pub'da Klaus'la bira içip fizik şakaları yapıyor"
ISA_PUB_GOAL = "Akşam Maria Lopez ile Rose and Crown Pub'da buluşup biraz gevezelik etmek"
KLAUS_MAYBE = "Pub'a gelip gelmeyeceğime bu akşam bakarım. Şimdi kütüphaneye dönüyorum."
SOFIA_GOAL = "Sofia'ya parti için sabırsız olduğumu anlatan bir mesaj yazmak"
SOFIA_DONE = "masasında kuzeni Sofia'ya parti mesajı yazıyor"
LINE_ASK = "az önce sana doğrudan bir şey söyledi"


# --------------------------------------------------------------------------- hakem #3

class TheNightInBedTest(OwnerRegistry):
    """hakem-kosu23 #3: Klaus (sleep 23-07, fatigue 83) "odasına dönüp yatağına uzanıyor,
    uyumaya çalışıyor" at 22:55 had no dream; Isabella (22-06, fatigue 77) dreamt at 22:14
    on "yatakta gözleri kapalı, uykuya dalmadan dinleniyor", asleep only at 22:59."""

    def klaus(self, when, act):
        return wallet(KLAUS, act, KLAUS_BED, at=when, temperament={"sleep_hours": [23, 7]},
                      needs_time=when, needs_alerted=set(),
                      needs={"hunger": 72.0, "fatigue": 82.7, "bladder": 0.0})

    def isabella(self, when, act):
        return wallet(ISA, act, ISA_BED, at=when, temperament={"sleep_hours": [22, 6]},
                      needs_time=when, needs_alerted=set(),
                      needs={"hunger": 30.0, "fatigue": 76.7, "bladder": 31.0})

    def test_trying_to_sleep_in_bed_late_is_the_night(self):
        for act in ("odasına dönüp yatağına uzanıyor, uyumaya çalışıyor",
                    "yatağına uzanıyor, uyumaya çalışıyor"):
            for minutes in (30, 60):
                s = self.klaus(at(22, 55), act)
                self.assertTrue(needs.is_night_sleep(s, act, minutes), (act, minutes))

    def test_trying_to_sleep_in_the_afternoon_is_no_night(self):
        act = "yatağına uzanıyor, uyumaya çalışıyor"
        self.assertFalse(needs.is_night_sleep(self.klaus(at(15, 0), act), act, 30))

    def test_not_yet_asleep_is_no_night(self):
        act = "yatakta gözleri kapalı, uykuya dalmadan dinleniyor"
        for when in (at(22, 14), at(22, 55)):
            s = self.isabella(when, act)
            self.assertTrue(needs.is_asleep(s, act))  # resting: the body still rests
            self.assertFalse(needs.is_night_sleep(s, act, 45), when)

    def test_asleep_after_it_is_the_night(self):
        for act in ("yatakta uyuyor", "yatağına uzanıp uykuya dalıyor",
                    "yatakta uzanıp dinleniyor, gözleri yavaş yavaş kapanıyor"):
            self.assertTrue(needs.is_night_sleep(self.isabella(at(22, 59), act), act, 60), act)


# --------------------------------------------------------------------------- hakem #4

class TheTreatIsFreeTest(OwnerRegistry):
    """hakem-kosu23 #4: "bir kurabiye tadına bak bakalım" cost Maria 20 TL (10:58:30) and
    the coffee after "ödülün tezgâhta" / "Ödül dediğin böyle olur" 25 TL (11:55:20)."""

    def setup_cafe(self, when):
        isa = wallet(ISA, "tezgâhın arkasında kasayı kontrol ediyor", COUNTER, at=when,
                     job={"owns": ["Hobbs Cafe"]})
        money.update(isa, OWNERS)
        maria = body(wallet(MARIA, "Hobbs Cafe'de oturup fizik ödevini çözmeye başlıyor", CAFE,
                            at=when), hunger=50.0)
        money.update(maria, OWNERS)
        return isa, maria

    def test_a_taste_is_on_the_house(self):
        isa, maria = self.setup_cafe(at(10, 58))
        money.served(isa, "Maria, fizik ödevin bitmeden bir kurabiye tadına bak bakalım. Yarın "
                          "akşam beşten yediye kadar kafede parti var, sakın gelmemezlik etme!",
                     MARIA)
        self.assertEqual(maria.money, 500)

    def test_a_prize_said_before_the_serve_is_on_the_house(self):
        isa, maria = self.setup_cafe(at(11, 50))
        money.served(isa, "Tamam, ödülün tezgâhta. Gel de kutuyu alırken bir kahve de içersin.",
                     MARIA)
        money.served(isa, "Kahveyi tezgâhın arkasından sen alma, ben yaparım. Ödül dediğin böyle "
                          "olur.", MARIA)
        isa.curr_time = at(11, 56)
        money.served(isa, "Buyur Maria, kahven.", MARIA)
        self.assertEqual(maria.money, 500)
        # the treat is that one serving: the next is paid
        isa.curr_time = at(12, 30)
        money.served(isa, "Buyur Maria, sandviçin.", MARIA)
        self.assertEqual(maria.money, 500 - money.MEAL_PRICE)

    def test_on_me_is_on_the_house(self):
        for line in ("Buyur Maria, bu kahve benden!", "Buyur Maria, kahveni ben ısmarlıyorum."):
            money._guests.clear()
            isa, maria = self.setup_cafe(at(11, 0))
            money.served(isa, line, MARIA)
            self.assertEqual(maria.money, 500, line)

    def test_an_order_is_still_paid(self):
        for line in ("Buyur Maria, kahven sıcacık.",
                     "Buyur Maria, kahven. Sen bunu benden daha iyi bilirsin.",
                     "Buyur Maria, kurabiyen; tadı güzel oldu.",
                     "Tamam, karışıklık benden. Buyur Maria, kahven.",
                     "Buyur Maria, kahven. Yarın partide pasta benden, kahve senden.",
                     "Buyur Maria, kahven. Kendini ödüllendirmen güzel."):
            money._guests.clear()
            isa, maria = self.setup_cafe(at(11, 0))
            money.served(isa, line, MARIA)
            self.assertLess(maria.money, 500, line)

    def test_a_taste_of_the_order_is_paid(self):
        isa, maria = self.setup_cafe(at(11, 0))
        money.ordered(maria, "Isabella, sütlü az şekerli bir kahve alabilir miyim?", ISA)
        money.served(isa, "Buyur, sütlü az şekerli. Tartıya gerek kalmadı, tadına bak.", MARIA)
        self.assertEqual(maria.money, 500 - money.DRINK_PRICE)

    def test_a_treat_is_kept_only_a_while(self):
        isa, maria = self.setup_cafe(at(11, 0))
        money.served(isa, "Maria, bugün ödülün benden.", MARIA)
        isa.curr_time = at(12, 30)
        step(maria, "Hobbs Cafe'de fizik ödevini çözüyor", minutes=90)
        money.served(isa, "Buyur Maria, kahven.", MARIA)
        self.assertEqual(maria.money, 500 - money.DRINK_PRICE)


# --------------------------------------------------------------------------- inceleme-b29 #3

class NewThingsInAShopAreBoughtTest(OwnerRegistry):
    """inceleme-b29 #3: a bag, a phone, glasses or an umbrella bought in a shop was free."""

    def test_the_bare_thing_is_bought(self):
        for act in ("yeni bir çanta alıyor", "yeni bir telefon alıyor", "gözlük alıyor",
                    "bir şemsiye alıyor", "kalın bir mont alıyor"):
            self.assertTrue(money._buying(act), act)

    def test_ones_own_is_still_not_bought(self):
        for act in ("çantasını alıp kafeye geri yürüyor", "montunu alıp dışarı çıkıyor",
                    "gözlüğünü alıp okumaya başlıyor", "telefonunu alıp mesajlara bakıyor",
                    "şemsiyesini alıp çıkıyor", "anahtarlarını alıp kapıyı kilitliyor"):
            self.assertFalse(money._buying(act), act)

    def test_a_bag_in_the_shop_is_paid(self):
        klaus = body(wallet(KLAUS, "dükkânda raflara bakıyor", SHOP, at=at(15, 0)))
        money.update(klaus, OWNERS)
        step(klaus, "yeni bir çanta alıyor", minutes=5)
        self.assertEqual(klaus.money, 500 - money.PURCHASE_PRICE)


# --------------------------------------------------------------------------- hakem #8

class ADoneGoalIsMarkedTest(Town):
    """hakem-kosu23 #8: Isabella wrote the Sofia message at 16:18 and again at 19:16; the
    goal list never said it was done."""

    def isabella(self, when, done):
        isa = resident(ISA, "the Ville:Isabella Rodriguez's apartment:main room:desk", when)
        s = isa.scratch
        s.daily_req = [SOFIA_GOAL, "Öğle yemeğini atlamadan yemek"]
        s.done_today = done
        s.act_description, s.act_start_time = "boş kafeyi bırakıp evine gidiyor", when
        return isa

    def test_the_done_goal_says_so(self):
        isa = self.isabella(at(19, 16), [(at(16, 18), SOFIA_DONE)])
        self.assertIn("16:18", cs._already_done(isa.scratch, SOFIA_GOAL))
        goals = prompt(isa, []).split("Your goals for today:")[1].split("\n\n")[0]
        sofia = next(line for line in goals.splitlines() if "Sofia" in line)
        self.assertIn("yaptın", sofia)
        meal = next(line for line in goals.splitlines() if "Öğle" in line)
        self.assertNotIn("yaptın", meal)

    def test_a_message_to_someone_else_or_only_planned_is_not_it(self):
        for what in ("masasında Klaus'a ödev mesajı yazıyor",
                     "Sofia'ya parti heyecanını anlatan bir mesaj yazmayı düşünüyor"):
            isa = self.isabella(at(19, 16), [(at(16, 18), what)])
            self.assertEqual(cs._already_done(isa.scratch, SOFIA_GOAL), "", what)


# --------------------------------------------------------------------------- hakem #1

class APlanNamingSomeoneHasAnHourTest(Town):
    """hakem-kosu23 #1, #5: Maria's slot "Pub'da Klaus'la bira" and Isabella's goal "Akşam
    Maria Lopez ile Rose and Crown Pub'da buluşup" were walked to with no hour agreed;
    Klaus's "bu akşam bakarım" was never asked again, Maria passed him at 17:59."""

    def maria(self, when):
        maria = resident(MARIA, "the Ville:Hobbs Cafe:cafe:cafe customer seating", when)
        s = maria.scratch
        s.f_daily_schedule = [["yatakta uyuyor", 536], ["kütüphanede ders çalışıyor", 535],
                              [PUB_SLOT, 106], ["odasında gece yayını yapıyor", 263]]
        s.invites = {KLAUS: {"at": at(12, 33), "answer": None, "heard": 1,
                             "reply": KLAUS_MAYBE, "replied_at": at(12, 33)}}
        return maria

    def near(self, p, *names):
        p._in_sight, p._in_room, p._in_building = list(names), list(names), list(names)

    def test_the_hedged_plan_is_said_when_they_meet(self):
        maria = self.maria(at(17, 0))
        resident(KLAUS, "the Ville:Hobbs Cafe:cafe:cafe customer seating", at(17, 0))
        self.near(maria, KLAUS)
        lines = cs._unbooked_plan_lines(maria)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("Klaus ile", lines[0])
        self.assertIn("The Rose and Crown Pub", lines[0])
        self.assertIn("saat konuşmadınız; ona sor ya da vazgeç", lines[0])
        self.assertIn("bakarım", lines[0])
        self.assertIn("bir kez daha sor", lines[0])
        # in the step prompt too, and the ledger does not say "do not invite again"
        maria._unbooked_told = {}
        text = prompt(maria, [(KLAUS, "masada", 1)])
        self.assertIn("saat konuşmadınız", text)
        self.assertIn("davet ettin: Klaus", text)
        self.assertNotIn("tekrar davet etme", text)

    def test_once_a_while(self):
        maria = self.maria(at(17, 0))
        resident(KLAUS, "the Ville:Hobbs Cafe:cafe:cafe customer seating", at(17, 0))
        self.near(maria, KLAUS)
        self.assertTrue(cs._unbooked_plan_lines(maria))
        maria.scratch.curr_time = at(17, 0) + 20 * SEC
        self.assertEqual(cs._unbooked_plan_lines(maria), [])
        maria.scratch.curr_time = at(17, 40)
        self.assertTrue(cs._unbooked_plan_lines(maria))

    def test_not_when_they_are_not_here(self):
        maria = self.maria(at(17, 0))
        resident(KLAUS, "the Ville:Oak Hill College:library:library table", at(17, 0))
        self.near(maria)
        self.assertEqual(cs._unbooked_plan_lines(maria), [])

    def test_not_with_an_hour_agreed(self):
        maria = self.maria(at(17, 0))
        resident(KLAUS, "the Ville:Hobbs Cafe:cafe:cafe customer seating", at(17, 0))
        self.near(maria, KLAUS)
        maria.scratch.appointments = [{"at": at(18, 0), "place": "The Rose and Crown Pub",
                                       "with": KLAUS, "made": at(12, 40), "met": False,
                                       "passed": False}]
        self.assertEqual(cs._unbooked_plan_lines(maria), [])

    def test_a_goal_naming_her_is_said_too(self):
        isa = resident(ISA, "the Ville:Hobbs Cafe:cafe:behind the cafe counter", at(14, 0))
        isa.scratch.daily_req = [SOFIA_GOAL, ISA_PUB_GOAL]
        resident(MARIA, "the Ville:Hobbs Cafe:cafe:cafe customer seating", at(14, 0))
        self.near(isa, MARIA)
        lines = cs._unbooked_plan_lines(isa)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("Maria ile The Rose and Crown Pub", lines[0])
        self.assertIn("saat konuşmadınız", lines[0])
        self.assertNotIn("bakarım", lines[0])

    def test_the_unasked_slot_keeps_its_own_line(self):
        maria = self.maria(at(17, 0))
        maria.scratch.invites = {}
        resident(KLAUS, "the Ville:Hobbs Cafe:cafe:cafe customer seating", at(17, 0))
        self.near(maria, KLAUS)
        self.assertEqual(cs._unbooked_plan_lines(maria), [])
        self.assertTrue(any("henüz sormadın" in x for x in cs._unasked_plan_lines(maria)))


# --------------------------------------------------------------------------- reach-90 #5

class FeelingsListTest(OwnerRegistry):
    """hakem-kosu23 reach-90 #5: "warmth", the list's first word, was 10 of 45 feelings."""

    def test_warmth_does_not_lead(self):
        p = make_persona("A")
        with mock.patch.object(cs, "_get_recent_memories", return_value=""):
            text = cs.build_initial_prompt(p)
        feel = text.split("=== FEELINGS ===")[1].split("===")[0]
        listed = feel.split("- event: one word (")[1].split(")")[0]
        self.assertNotEqual(listed.split(",")[0].strip(), "warmth")
        self.assertIn("warmth", listed)
        self.assertNotIn("invitation or warmth", feel)


class OneAskPerTalkTest(Town):
    """hakem-kosu23: 15 of 45 feelings within 10 s of a partner line. A talk keyed by the
    partner's name on its first step and by its group id after was two talks: asked twice."""

    def test_the_group_id_arriving_is_the_same_talk(self):
        klaus = resident(KLAUS, CAFE, at(12))
        s = klaus.scratch
        s.chatting_with, s.conversation_group_id, s.chat = ISA, None, []
        klaus.a_mem = N(seq_chat=[])
        asks = []
        for n, group in enumerate((None, "g1", "g1")):
            s.conversation_group_id = group
            s.curr_time = klaus._last_line_at = at(12) + n * 20 * SEC
            asks.append(LINE_ASK in prompt(klaus, [(ISA, "masada", 1)],
                                           [(ISA, f"Klaus, {n}. soru?", KLAUS)]))
        self.assertEqual(asks, [True, False, False])

