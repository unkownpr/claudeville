"""Regression tests for inceleme-b30 #1, #2, #4, #9 and run 24 (hakem-kosu24 new top 8 #1,
#5, #7, #8), round B31a, plus the counter leftovers of B30a (hakem-kosu23 #7): the unbooked
plan nudge during the meeting, for an invitation goal, after a "no" and all day; a treat
billed or given all-or-nothing; "Bu kahve benden olsun" paid and "Klaus'un ısmarladığı" free;
the counter's "tezgâhın arkası" and two things taken; "neredeyse hazır" served; a handed
cookie that fed nobody; a goal done twice; the till's treat with no giver; Klaus at fatigue
94-99 with one bed nudge in two hours and a coffee at 22:04. The sentences are the run's own.
No real Claude calls."""

import datetime

from persona import money, needs
from persona.prompt_template import claude_structure as cs
from tests.test_yasam_tur9a import COUNTER, ISA, KLAUS, MARIA, OWNERS, wallet
from tests.test_yasam_tur14a import CAFE, at, body, step
from tests.test_yasam_tur14b import Town, resident
from tests.test_yasam_tur16a import OwnerRegistry
from tests.test_yasam_tur26a import prompt

PUB = "the Ville:The Rose and Crown Pub:pub:bar"
PUB_SLOT = "The Rose and Crown Pub'da Klaus'la bira içip fizik şakaları yapıyor"
ISA_PUB_GOAL = "Akşam Maria Lopez ile Rose and Crown Pub'da buluşup biraz gevezelik etmek"
KLAUS_MAYBE = "Pub'a gelip gelmeyeceğime bu akşam bakarım. Şimdi kütüphaneye dönüyorum."
KLAUS_ROOM = "the Ville:Dorm for Oak Hill College:Klaus Mueller's room:desk"
LIST_GOAL = "Yarınki 14 Şubat partisi için kurabiye ve süs malzemelerinin listesini çıkarmak"
LIST_SLOT = "tezgahta çalışırken yarınki parti için kurabiye ve süs listesi yapıyor"
LIST_0655 = "masasında yarınki 14 Şubat partisi için kurabiye ve süs malzemelerinin listesini yazıyor"
HOMEWORK_GOAL = "Fizik ödevindeki kuantum soruları bitirmek"


def near(p, *names):
    p._in_sight, p._in_room, p._in_building = list(names), list(names), list(names)


# --------------------------------------------------------------------------- inceleme #1, #2

class TheUnbookedPlanNudgeTest(Town):
    """inceleme-b30 #1 HIGH, #2: "saat konuşmadınız; ona sor ya da vazgeç" at the pub during
    the slot, for "partiye davet etmek", after "reddetti", after a cancellation, every 30 min."""

    def maria(self, when, address="the Ville:Hobbs Cafe:cafe:cafe customer seating"):
        maria = resident(MARIA, address, when)
        s = maria.scratch
        # 17:51-19:37 at the pub
        s.f_daily_schedule = [["yatakta uyuyor", 536], ["kütüphanede ders çalışıyor", 535],
                              [PUB_SLOT, 106], ["odasında gece yayını yapıyor", 263]]
        s.invites = {KLAUS: {"at": at(12, 33), "answer": None, "heard": 1,
                             "reply": KLAUS_MAYBE, "replied_at": at(12, 33)}}
        return maria

    def test_not_during_the_slot_at_the_place(self):
        maria = self.maria(at(18, 30), PUB)
        resident(KLAUS, PUB, at(18, 30))
        near(maria, KLAUS)
        self.assertEqual(cs._unbooked_plan_lines(maria), [])

    def test_not_for_a_goal_where_they_already_are(self):
        isa = resident(ISA, PUB, at(20, 0))
        isa.scratch.daily_req = [ISA_PUB_GOAL]
        resident(MARIA, PUB, at(20, 0))
        near(isa, MARIA)
        self.assertEqual(cs._unbooked_plan_lines(isa), [])

    def test_not_for_an_invitation_goal(self):
        isa = resident(ISA, "the Ville:Hobbs Cafe:cafe:behind the cafe counter", at(14, 0))
        isa.scratch.daily_req = ["Klaus ve Maria'yı partiye davet etmek"]
        resident(KLAUS, CAFE, at(14, 0))
        near(isa, KLAUS)
        self.assertEqual(cs._unbooked_plan_lines(isa), [])

    def test_not_after_a_no(self):
        maria = self.maria(at(16, 0))
        maria.scratch.invites[KLAUS].update(at=at(15, 30), answer="reddetti",
                                            reply="Bu akşam gelemem.", replied_at=at(15, 30))
        resident(KLAUS, CAFE, at(16, 0))
        near(maria, KLAUS)
        self.assertEqual(cs._unbooked_plan_lines(maria), [])

    def test_not_after_a_cancelled_hour(self):
        maria = self.maria(at(16, 0))
        maria.scratch.appointments = [{"at": at(18, 0), "place": "The Rose and Crown Pub",
                                       "with": KLAUS, "made": at(12, 40), "met": False,
                                       "passed": False, "cancelled": True,
                                       "cancelled_at": at(15, 0)}]
        resident(KLAUS, CAFE, at(16, 0))
        near(maria, KLAUS)
        self.assertEqual(cs._unbooked_plan_lines(maria), [])

    def test_twice_a_day_at_most(self):
        maria = self.maria(at(15, 0))
        resident(KLAUS, CAFE, at(15, 0))
        near(maria, KLAUS)
        said = []
        for hour, minute in ((15, 0), (15, 40), (16, 20), (17, 0)):
            maria.scratch.curr_time = at(hour, minute)
            said.append(bool(cs._unbooked_plan_lines(maria)))
        self.assertEqual(said, [True, True, False, False])

    def test_the_meeting_goal_before_it_is_still_said(self):
        isa = resident(ISA, "the Ville:Hobbs Cafe:cafe:behind the cafe counter", at(14, 0))
        isa.scratch.daily_req = [ISA_PUB_GOAL]
        resident(MARIA, CAFE, at(14, 0))
        near(isa, MARIA)
        lines = cs._unbooked_plan_lines(isa)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("Maria ile The Rose and Crown Pub", lines[0])


# --------------------------------------------------------------------------- inceleme #4, #9

class ATreatIsThatThingTest(OwnerRegistry):
    """inceleme-b30 #4, #9: the cookie beside an ordered coffee billed, a taste after the coffee
    made an unasked sandwich free, a bare taste made an unordered coffee free; "Bu kahve
    benden olsun" was paid and "Klaus'un ısmarladığı kahve" paid by nobody."""

    def setup_cafe(self, when):
        isa = wallet(ISA, "tezgâhın arkasında kasayı kontrol ediyor", COUNTER, at=when,
                     job={"owns": ["Hobbs Cafe"]})
        money.update(isa, OWNERS)
        maria = body(wallet(MARIA, "Hobbs Cafe'de oturup fizik ödevini çözmeye başlıyor", CAFE,
                            at=when), hunger=50.0)
        money.update(maria, OWNERS)
        return isa, maria

    def test_the_tasted_cookie_beside_the_ordered_coffee_is_free(self):
        isa, maria = self.setup_cafe(at(11, 0))
        money.ordered(maria, "Isabella, bir kahve alabilir miyim?", ISA)
        money.served(isa, "Buyur Maria, kahven. Yanına bir kurabiye koydum, tadına bak.", MARIA)
        self.assertEqual(maria.money, 500 - money.DRINK_PRICE)

    def test_a_taste_after_the_serving_holds_nothing(self):
        isa, maria = self.setup_cafe(at(11, 0))
        money.ordered(maria, "Isabella, bir kahve alabilir miyim?", ISA)
        money.served(isa, "Buyur Maria, kahven.", MARIA)
        isa.curr_time = at(11, 5)
        money.served(isa, "Nasıl, tadına bak bakalım?", MARIA)
        isa.curr_time = at(11, 20)
        money.served(isa, "Buyur Maria, sandviçin.", MARIA)
        self.assertEqual(maria.money, 500 - money.DRINK_PRICE - money.MEAL_PRICE)

    def test_a_bare_taste_with_no_order_is_paid(self):
        isa, maria = self.setup_cafe(at(11, 0))
        money.served(isa, "Buyur Maria, kahven. Tadına bak.", MARIA)
        self.assertEqual(maria.money, 500 - money.DRINK_PRICE)

    def test_a_named_treat_is_only_that_thing(self):
        isa, maria = self.setup_cafe(at(11, 0))
        money.ordered(maria, "Bir sandviç ve bir kahve lütfen.", ISA)
        money.served(isa, "Buyur Maria, sandviçin ve kahven. Kahve benden.", MARIA)
        self.assertEqual(maria.money, 500 - money.MEAL_PRICE)

    def test_on_me_with_olsun_is_free(self):
        isa, maria = self.setup_cafe(at(11, 0))
        money.served(isa, "Buyur Maria, bu kahve benden olsun.", MARIA)
        self.assertEqual(maria.money, 500)

    def test_someone_elses_treat_is_still_paid(self):
        isa, maria = self.setup_cafe(at(11, 0))
        money.served(isa, "Buyur Maria, Klaus'un ısmarladığı kahve.", MARIA)
        self.assertEqual(maria.money, 500 - money.DRINK_PRICE)

    def test_my_own_treat_is_free(self):
        isa, maria = self.setup_cafe(at(11, 0))
        money.served(isa, "Buyur Maria, sana kahve ısmarlıyorum.", MARIA)
        self.assertEqual(maria.money, 500)


# --------------------------------------------------------------------------- B30a counter

class BehindTheCounterTest(OwnerRegistry):
    """hakem-kosu23 #7: "Son kutu tezgâhın arkasında duruyor. Gel, kendin al" was no leave to
    take it, "Tezgâhın arkasına geçip son kurabiyeyi ve bir kahveyi alıyor" no counter take
    and only its first thing, and "Kahve neredeyse hazır, ... bir yudum al" a 25 TL coffee."""

    def setup_cafe(self, when):
        isa = wallet(ISA, "tezgâhın arkasında kasayı kontrol ediyor", COUNTER, at=when,
                     job={"owns": ["Hobbs Cafe"]})
        money.update(isa, OWNERS)
        maria = body(wallet(MARIA, "Hobbs Cafe'de oturup fizik ödevini çözüyor", CAFE,
                            at=when), hunger=50.0)
        money.update(maria, OWNERS)
        return isa, maria

    def test_take_it_yourself_behind_the_counter_is_a_permit(self):
        isa, maria = self.setup_cafe(at(11, 50))
        money.served(isa, "Son kutu tezgâhın arkasında duruyor. Gel, kendin al; bu sefer tünel "
                          "açmana gerek yok.", MARIA)
        self.assertTrue(money.guests_here(isa, OWNERS)[MARIA].get("permit"))
        self.assertEqual(maria.money, 500)

    def test_behind_the_counter_is_a_counter_take(self):
        for act in ("Tezgâhın arkasına geçip son kurabiyeyi ve bir kahveyi alıyor",
                    "tezgâhın arkasından bir kurabiye alıp masasına dönüyor"):
            self.assertTrue(money.COUNTER_TAKE_RE.search(act), act)
        self.assertFalse(money.COUNTER_TAKE_RE.search(
            "tezgâhın arkasına geçip kafenin masalarına bakarak kısa bir mola veriyor"))

    def test_both_things_taken_are_had_and_paid(self):
        isa, maria = self.setup_cafe(at(11, 51))
        step(maria, "Tezgâhın arkasına geçip son kurabiyeyi ve bir kahveyi alıyor")
        # taken on the way to the table: billed when had, each of them
        self.assertTrue(money.may_eat(maria, "snack", "", OWNERS))
        self.assertTrue(money.may_eat(maria, "drink", "", OWNERS))
        step(maria, "masasına oturup kahvesini yudumluyor")
        self.assertEqual(maria.act_description, "masasına oturup kahvesini yudumluyor")
        step(maria, "masasında kurabiyesini yiyor")
        self.assertEqual(maria.money, 500 - money.SNACK_PRICE - money.DRINK_PRICE)

    def test_both_things_taken_at_the_counter_are_paid(self):
        isa, maria = self.setup_cafe(at(11, 51))
        step(maria, "tezgâhın arkasından son kurabiyeyi ve bir kahveyi alıyor")
        self.assertEqual(maria.money, 500 - money.SNACK_PRICE - money.DRINK_PRICE)

    def test_almost_ready_is_no_serving(self):
        for line in ("Kahve neredeyse hazır, kurabiyeyi ağzına atmadan önce bir yudum al.",
                     "Kahven birazdan hazır, Maria.", "Kahven hazırlanıyor Maria."):
            money._guests.clear()
            isa, maria = self.setup_cafe(at(11, 55))
            money.served(isa, line, MARIA)
            self.assertNotIn("drink", money._paid(maria), line)


# --------------------------------------------------------------------------- hakem #5

class AHandedCookieIsServedTest(OwnerRegistry):
    """hakem-kosu24 #5: 13:47 "tezgah arkasından bir kurabiye alıp Maria'ya uzatıyor" (a
    cookie already paid at 11:48 this visit) made no serving, and "kurabiyesini bitirip"
    fed nothing: hunger 39 -> 40."""

    def test_the_second_cookie_is_served_fed_and_billed(self):
        isa = wallet(ISA, "tezgâhın arkasında kasayı kontrol ediyor", COUNTER, at=at(11, 47),
                     job={"owns": ["Hobbs Cafe"]})
        money.update(isa, OWNERS)
        maria = body(wallet(MARIA, "kuantum sorularına çalışıyor", CAFE, at=at(11, 47)),
                     hunger=34.0)
        money.update(maria, OWNERS)
        isa.curr_time = at(11, 48)
        money.served(isa, "Buyur Maria, kurabiyen.", MARIA)
        self.assertEqual(maria.money, 500 - money.SNACK_PRICE)
        step(maria, "kuantum sorularına çalışıyor", minutes=119)
        maria.needs["hunger"] = 39.0
        isa.curr_time = at(13, 47)
        isa.act_description = "tezgah arkasından bir kurabiye alıp Maria'ya uzatıyor"
        money.update(isa, OWNERS)
        self.assertEqual(len(isa.servings), 2)
        self.assertLess(maria.needs["hunger"], 39.0)
        # B33a: a second cookie a sitting later is a sale too (hakem-kosu26 #7: billed 0)
        self.assertEqual(maria.money, 500 - 2 * money.SNACK_PRICE)
        # the same action on the next step is the same serving
        isa.curr_time = at(13, 48)
        money.update(isa, OWNERS)
        self.assertEqual(len(isa.servings), 2)


# --------------------------------------------------------------------------- hakem #8

class TheTillNamesTheGiverTest(OwnerRegistry):
    """hakem-kosu24 #8: "Sandviçi yine bedava isteme bu sefer" after her own "pazarlık yok,
    ikram": the till line said " (ikram)" and not who offered it."""

    def test_the_owner_offered_it(self):
        isa = wallet(ISA, "tezgâhta", COUNTER, at=at(16, 45),
                     servings=[(at(11, 10), KLAUS, "Buyur Klaus, sandviçin; pazarlık yok, ikram.",
                                True)])
        line = next(x for _, x in cs._given_today(isa) if "servis ettin" in x)
        self.assertIn("ikram — sen teklif ettin", line)


# --------------------------------------------------------------------------- hakem #1

class TheBodyWantsBedTest(OwnerRegistry):
    """hakem-kosu24 #1: Klaus crossed fatigue 90 at 21:20, had one bed nudge (the next due at
    23:20), brewed a coffee at 94 at 22:04 and ended the run at 99.98 awake."""

    def klaus(self, when, fatigue, act="masasında video izliyor"):
        return wallet(KLAUS, act, KLAUS_ROOM, at=when, needs_time=when, needs_alerted=set(),
                      temperament={"sleep_hours": [23, 7]},
                      needs={"hunger": 20.0, "fatigue": fatigue, "bladder": 10.0})

    def test_past_95_the_nudge_comes_every_half_hour(self):
        s = self.klaus(at(21, 30), 96.0)
        fired = []
        for minute in (30, 45, 60, 75, 90):
            s.curr_time = at(21, 0) + datetime.timedelta(minutes=minute)
            fired.append(needs._exhausted(s, s.act_description))
        self.assertEqual(fired, [True, False, True, False, True])

    def test_below_95_it_stays_two_hours(self):
        s = self.klaus(at(21, 20), 91.0)
        self.assertTrue(needs._exhausted(s, s.act_description))
        s.curr_time = at(21, 50)
        self.assertFalse(needs._exhausted(s, s.act_description))

    def test_late_and_worn_out_coffee_is_refused_by_the_body(self):
        s = self.klaus(at(22, 4), 94.0, "kendine bir kahve yapıyor")
        self.assertIn("kahve değil yatak", needs.night_coffee_line(s))
        # once, in YOUR BODY; not again in the bed nudge (inceleme-b31 #8)
        self.assertNotIn("kahve değil yatak", needs.bed_line(s))

    def test_not_in_the_afternoon_nor_rested(self):
        self.assertEqual(needs.night_coffee_line(self.klaus(at(15, 0), 94.0)), "")
        self.assertEqual(needs.night_coffee_line(self.klaus(at(22, 4), 80.0)), "")
        self.assertNotIn("kahve", needs.bed_line(self.klaus(at(15, 0), 94.0)))


class TheBodyWantsBedPromptTest(Town):
    def test_in_the_step_prompt(self):
        klaus = resident(KLAUS, KLAUS_ROOM, at(22, 4))
        s = klaus.scratch
        s.act_description = "kendine bir kahve yapıyor"
        s.needs, s.needs_time, s.needs_alerted = {"hunger": 20.0, "fatigue": 94.0,
                                                  "bladder": 10.0}, at(22, 4), set()
        self.assertIn("kahve değil yatak", prompt(klaus, []))


# --------------------------------------------------------------------------- hakem #7

class ADoneGoalIsTickedTest(Town):
    """hakem-kosu24 #7: the party list written 8 times (06:55 ... 18:11), "Ödevi bitirdim"
    11:39 and "Bitti!" 13:47: the goal list never said it was done."""

    def person(self, name, when, goals, done=()):
        p = resident(name, CAFE, when)
        s = p.scratch
        s.daily_req, s.done_today = list(goals), list(done)
        s.act_description, s.act_start_time = "masada oturuyor", when
        return p

    def test_the_list_written_is_done(self):
        isa = self.person(ISA, at(9, 56), [LIST_GOAL], [(at(6, 55), LIST_0655)])
        self.assertIn("06:55", cs._already_done(isa.scratch, LIST_GOAL))
        self.assertIn("06:55", cs._already_done(isa.scratch, LIST_SLOT))
        goals = prompt(isa, []).split("Your goals for today:")[1].split("\n\n")[0]
        self.assertIn("yaptın", next(x for x in goals.splitlines() if "listesini" in x))

    def test_looking_over_the_list_is_not_writing_it(self):
        for what in ("kafeye dönüp tezgahın arkasında yarınki parti için kurabiye listesini "
                     "gözden geçiriyor",
                     "tezgah arkasında müşteri beklerken yarınki parti listesine göz atıyor"):
            isa = self.person(ISA, at(12, 0), [LIST_GOAL], [(at(9, 1), what)])
            self.assertEqual(cs._already_done(isa.scratch, LIST_GOAL), "", what)

    def test_the_homework_finished_is_done(self):
        maria = self.person(MARIA, at(12, 3), [HOMEWORK_GOAL],
                            [(at(11, 39), "ödevini bitirip defterini topluyor")])
        self.assertIn("11:39", cs._already_done(maria.scratch, HOMEWORK_GOAL))

    def test_studying_is_not_finishing(self):
        maria = self.person(MARIA, at(12, 3), [HOMEWORK_GOAL],
                            [(at(9, 33), "Hobbs Cafe'de müşteri masasına oturup fizik "
                                         "ödevine çalışıyor")])
        self.assertEqual(cs._already_done(maria.scratch, HOMEWORK_GOAL), "")

    def test_said_done_is_done(self):
        maria = self.person(MARIA, at(13, 47), [HOMEWORK_GOAL])
        cs.note_told(maria.scratch, "Bitti! Kuantum sonunda teslim oldu. Şimdi o kurabiyeyi "
                                    "alabilir miyim?", [ISA])
        self.assertIn("13:47", cs._already_done(maria.scratch, HOMEWORK_GOAL))
        isa = self.person(ISA, at(12, 26), [LIST_GOAL])
        cs.note_told(isa.scratch, "Listeyi bitirdim, kurabiyeler de yarın hazır.", [MARIA])
        self.assertIn("12:26", cs._already_done(isa.scratch, LIST_GOAL))

    def test_not_yet_done_is_not_said_done(self):
        for line in ("Ödevi bitirmem lazım, sonra konuşuruz.", "Ödevini bitirdin mi?",
                     "Kuantum sorularını bitirince gelirim."):
            maria = self.person(MARIA, at(12, 0), [HOMEWORK_GOAL])
            cs.note_told(maria.scratch, line, [ISA])
            self.assertEqual(cs._already_done(maria.scratch, HOMEWORK_GOAL), "", line)


# =========================================================================== hakem-kosu25

# Run 25 Klaus scratch.json f_daily_schedule (wake 6, lifestyle "goes to bed around 11pm"):
# the trailing "uyuyor" 347 put him to bed at 17:58 and asleep at 18:12
KLAUS_PLAN_25 = [
    ["uyuyor", 360], ["yataktan kalkıp duşa girip hızlıca hazırlanıyor", 29],
    ["Oak Hill College kütüphanesine yürüyüp masasını ayarlıyor", 29],
    ["kütüphanede gentrification makalesinin giriş bölümünü yazıyor", 116],
    ["kütüphane kantininde kahve içip yazdıklarını okuyor", 19],
    ["kütüphanede kaynakları tarıyor ve notlar alıyor", 116],
    ["Hobbs Cafe'de öğle yemeği yiyor ve Mira ile sosyoloji tartışıyor", 57],
    ["yurt odasında kısa bir kestirme yapıp sırtını esnetiyor", 44],
    ["kütüphanede okuma ve yazma çalışmasına devam ediyor", 144],
    ["yurda dönüp yemek için hazırlanıyor", 20],
    ["Hobbs Cafe'de akşam yemeği yiyor ve Mira ile konuşuyor", 73],
    ["yurt odasında Lena'ya mesaj yazıyor", 14],
    ["yurt odasında kitap okuyup gece yazdıklarını gözden geçiriyor", 57],
    ["yatağa girip uyumaya hazırlanıyor", 15], ["uyuyor", 347]]
TOK_LINE = ("Sıcak çikolata mı? Tok olmasam hemen kabul ederim ama midem şu an kuantum "
            "durgunluğunda. Sağ ol Isabella, bir dahakine kesin.")  # run 25 12:16:00
SHOP_ADDR = "the Ville:Harvey Oak Supply Store:supply store:supply store counter"


class TheNightStartsAtBedtimeTest(OwnerRegistry):
    """hakem-kosu25 #1: fit_day scaled the trailing "uyuyor" with the rest of the day."""

    def starts(self, plan):
        out, t = [], 0
        for task, minutes in plan:
            out.append((task, t))
            t += minutes
        return out, t

    def test_klaus_sleeps_from_23(self):
        plan = cs.fit_day(KLAUS_PLAN_25, 6, 0, bed_hour=23)
        starts, total = self.starts(plan)
        self.assertEqual(total, 1440)
        self.assertEqual(starts[0], ("uyuyor", 0))
        self.assertEqual(starts[-1], ("uyuyor", 23 * 60))
        for task, start in starts[1:-1]:
            self.assertFalse(task == "uyuyor" and start < 21 * 60, (task, start))
        bed = next(s for task, s in starts if task.startswith("yatağa girip"))
        self.assertGreater(bed, 22 * 60)

    def test_the_bed_hour_comes_from_the_person(self):
        s = wallet(KLAUS, "uyuyor", KLAUS_ROOM, temperament={"sleep_hours": [23, 7]})
        self.assertEqual(cs.bed_hour(s), 23)
        s = wallet(KLAUS, "uyuyor", KLAUS_ROOM, temperament={},
                   lifestyle="Klaus Mueller goes to bed around 11pm, awakes up around 7am")
        self.assertEqual(cs.bed_hour(s), 23)
        s = wallet(MARIA, "uyuyor", KLAUS_ROOM, temperament={},
                   lifestyle="Maria Lopez goes to bed around 2am, awakes up around 9am")
        self.assertEqual(cs.bed_hour(s), 2)

    def test_after_midnight_the_day_is_awake_to_its_end(self):
        plan = cs.fit_day([["uyuyor", 540], ["yayın yapıyor", 300], ["uyuyor", 120]], 9, 0,
                          bed_hour=2)
        self.assertEqual(sum(m for _, m in plan), 1440)
        self.assertEqual(plan[-1], ("yayın yapıyor", 1440 - 540))

    def test_without_a_bed_hour_it_is_as_before(self):
        self.assertEqual(cs.fit_day(KLAUS_PLAN_25, 6, 0),
                         cs.fit_day(KLAUS_PLAN_25, 6, 0, bed_hour=None))
        self.assertEqual(cs.fit_day(KLAUS_PLAN_25, 6, 0)[-1], ("uyuyor", 347))


class NotNowIsNoOrderTest(OwnerRegistry):
    """hakem-kosu25 #3: "Tok olmasam hemen kabul ederim... bir dahakine kesin" to an offered
    hot chocolate was her order; her own snack waited 19 min as "siparişini bekliyor"."""

    def setup_cafe(self, when):
        isa = wallet(ISA, "tezgâhın arkasında kasayı kontrol ediyor", COUNTER, at=when,
                     job={"owns": ["Hobbs Cafe"]})
        money.update(isa, OWNERS)
        maria = body(wallet(MARIA, "Hobbs Cafe'de fizik ödevini çözüyor", CAFE, at=when),
                     hunger=35.0)
        money.update(maria, OWNERS)
        return isa, maria

    def test_a_deferral_is_no_order(self):
        for line in (TOK_LINE, "Sıcak çikolata şimdilik kalsın, tokum.",
                     "Teşekkürler, sıcak çikolatayı sonraya bırakalım."):
            money._guests.clear()
            isa, maria = self.setup_cafe(at(12, 16))
            money.ordered(maria, line, ISA)
            self.assertIsNone(money.guests_here(isa, OWNERS)[MARIA].get("order"), line)

    def test_echoing_the_offer_is_no_order(self):
        isa, maria = self.setup_cafe(at(12, 16))
        money.ordered(maria, "Sıcak çikolata mı? Sen beni şımartıyorsun.", ISA)
        self.assertIsNone(money.guests_here(isa, OWNERS)[MARIA].get("order"))

    def test_her_own_snack_is_not_held(self):
        isa, maria = self.setup_cafe(at(12, 16))
        money.ordered(maria, TOK_LINE, ISA)
        step(maria, "kafede masasında hafif bir atıştırmalık yiyor")
        self.assertNotIn("bekliyor", maria.act_description)

    def test_an_ask_is_still_an_order(self):
        for line in ("Bir sıcak çikolata alabilir miyim?", "Sıcak çikolata lütfen.",
                     "Bir kahve sonra da bir kurabiye alabilir miyim?"):
            money._guests.clear()
            isa, maria = self.setup_cafe(at(12, 16))
            money.ordered(maria, line, ISA)
            self.assertTrue(money.guests_here(isa, OWNERS)[MARIA].get("order"), line)

    def test_ucretsiz_is_a_treat(self):
        isa, maria = self.setup_cafe(at(12, 16))
        money.served(isa, "Buyur Maria, kahven bugün ücretsiz.", MARIA)
        self.assertEqual(maria.money, 500)


class TheShoppingIsBoughtTest(OwnerRegistry):
    """hakem-kosu25 #4: "balonları ve kırmızı kurdeleyi seçip ödemeye geçiyor", "alışverişi
    bitirip kafeye geri yürüyor" and "aldığı balon ve kurdeleyle ... geri dönüyor" bought
    nothing, purchases stayed empty and the balloons were bought again at 15:56."""

    def isa(self, act, when):
        return body(wallet(ISA, act, SHOP_ADDR, at=when, job={"owns": ["Hobbs Cafe"]}))

    def test_going_to_pay_is_buying(self):
        isa = self.isa("Harvey Oak Supply Store'da balon ve kırmızı kurdeleye bakıyor", at(8, 32))
        money.update(isa, OWNERS)
        step(isa, "tezgâhta balonları ve kırmızı kurdeleyi seçip ödemeye geçiyor", minutes=7)
        self.assertEqual(isa.money, 500 - money.PURCHASE_PRICE)
        self.assertTrue(isa.purchases)

    def test_walking_out_with_what_she_bought_is_buying(self):
        isa = self.isa("yarınki parti için balon ve kurdele almaya Harvey Oak Supply Store'a "
                       "gidiyor", at(14, 30))
        money.update(isa, OWNERS)
        isa.planned_path = [(1, 1)]
        step(isa, "aldığı balon ve kurdeleyle Hobbs Cafe'ye geri dönüyor", minutes=6,
             address=COUNTER)
        self.assertEqual(isa.money, 500 - money.PURCHASE_PRICE)
        self.assertIn("zaten aldın", cs._already_bought(isa, "parti için balon almak"))

    def test_a_visit_naming_the_goods_is_remembered(self):
        # Only a visit that took them is kept unbilled; one that looked ("kurdeleye
        # bakıyor") bought nothing (inceleme-b31 #7, tests.test_yasam_tur32a)
        isa = self.isa("Harvey Oak Supply Store'da balon ve kırmızı kurdeleye bakıyor", at(8, 32))
        isa.purchases = [(at(8, 32), "Harvey Oak Supply Store", isa.act_description, "unbilled")]
        self.assertIn("zaten aldın", cs._already_bought(isa, "parti için balon almak"))
        # back in the shop later: told, but no price that was never paid
        isa.curr_time, isa.act_address = at(14, 30), SHOP_ADDR
        isa.act_description = "balon almak için raflara bakıyor"
        note = cs._shopped_here(isa)
        self.assertIn("zaten alışveriş yaptın", note)
        self.assertNotIn("TL", note)

    def test_the_finished_shopping_on_the_way_is_bought(self):
        self.assertTrue(money._buying("alışverişi bitirip kafeye geri yürüyor"))
        self.assertTrue(money._buying("balonları seçip ödemeye geçiyor"))
        self.assertTrue(money._buying("aldığı balon ve kurdeleyle Hobbs Cafe'ye geri dönüyor"))
        self.assertFalse(money._buying("aldığı notları masaya bırakıyor"))
