"""Regression tests for the run-16 aliveness review (hakem-kosu16, new top 8 #1-#4, #7,
#8 and "What would it take" 1 and 5): a served sandwich eaten on a tile the path never
left fed nothing, "açlığını gideriyor" and "yiyecek bir şeyler alıyor" fed nothing, a
question billed a sandwich, a handover without a food word served nothing while salt
was billed as the meal, a tutor paid for a student who never came and a stream that
paid nothing, an eaten dinner slot that still sent Klaus to the cafe, and the till and
the clock spoken aloud. No real Claude calls."""

from unittest import mock

from persona import money, needs
from persona.prompt_template import claude_structure as cs
from tests.test_persona import make_persona
from tests.test_yasam_tur9a import COUNTER, ISA, KLAUS, MARIA, MIN, OWNERS, wallet
from tests.test_yasam_tur9a import step as paid_step  # money only, no body
from tests.test_yasam_tur14a import CAFE, at, body, step
from tests.test_yasam_tur16a import DORM_KITCHEN, MARIA_HOME, OwnerRegistry

LIBRARY = "the Ville:Oak Hill College:library:library table"
KLAUS_JOB = {"daily_income": 80, "words": ["tutor", "özel ders"], "wage_per_hour": 50}
MARIA_JOB = {"words": ["stream", "yayın"], "wage_per_hour": 40}


def isabella(act, when):
    return wallet(ISA, act, COUNTER, at=when, job={"owns": ["Hobbs Cafe"]})


def guest(name, when, act="masada oturuyor", hunger=20.0):
    g = body(wallet(name, act, CAFE, at=when), hunger=hunger)
    money.update(g, OWNERS)
    return g


# --------------------------------------------------------------------------- 1. on the tile

class EatenWhileThePathIsStuckTest(OwnerRegistry):
    """#1: 17:06-17:21 Maria "masasına dönüp sandviçi yiyor" on [76,26] (the cafe), the
    path never cleared; 60 TL paid, hunger 74.7 -> 75.6."""

    def maria(self, served=True):
        maria = guest(MARIA, at(17, 5), hunger=74.7)
        if served:
            money.served(isabella("tezgâhta", at(17, 5)), "Buyur Maria, sandviçin.", MARIA)
        maria.planned_path = [(76, 25)]  # stuck: the step never moved her
        return maria

    def test_served_and_in_the_room_feeds_her(self):
        maria = self.maria()
        self.assertEqual(maria.money, 500 - money.MEAL_PRICE)
        for _ in range(3):
            step(maria, "masasına dönüp sandviçi yiyor", minutes=5)
        self.assertLess(maria.needs["hunger"], 30.0)
        self.assertEqual(maria.money, 500 - money.MEAL_PRICE)  # still one sandwich

    def test_unserved_on_the_way_is_not_fed(self):
        maria = self.maria(served=False)
        step(maria, "masasına dönüp sandviçi yiyor", minutes=5)
        self.assertGreater(maria.needs["hunger"], 74.7)

    def test_outside_the_room_is_not_fed(self):
        maria = self.maria()
        maria.on_site = False
        hunger = maria.needs["hunger"]  # the serve fed her seated (B28a #1)
        step(maria, "masasına dönüp sandviçi yiyor", minutes=5)
        self.assertGreater(maria.needs["hunger"], hunger)

    def test_at_home_the_fridge_feeds_her_on_the_way(self):
        maria = body(wallet(MARIA, "buzdolabından bir şeyler alıp açlığını gideriyor",
                            DORM_KITCHEN, at=at(20, 25), living_area=MARIA_HOME,
                            planned_path=[(3, 3)]), hunger=93.0)
        step(maria, maria.act_description, minutes=5)
        self.assertLess(maria.needs["hunger"], 50.0)
        self.assertEqual(maria.money, 500)


# --------------------------------------------------------------------------- 2. eating words

class SatisfyingHungerIsEatingTest(OwnerRegistry):
    """#2: 20:25 "buzdolabından bir şeyler alıp açlığını gideriyor" and 22:47 "yiyecek
    bir şeyler alıyor" fed nothing; Maria went to bed at hunger 100."""

    def test_verb_forms_are_a_meal(self):
        for act in ("buzdolabından bir şeyler alıp açlığını gideriyor",  # Maria 20:25
                    "açlığını giderip kitabına dönüyor",
                    "tostla açlığını gidererek ders çalışıyor",
                    "basit bir şeyler pişirip karnını doyuruyor"):
            self.assertEqual(needs.hunger_kind(act), "meal", act)

    def test_purpose_is_not_eating(self):
        for act in ("açlığını gidermek için mutfağa gidiyor",
                    "açlığını gidermeyi düşünüyor"):
            self.assertIsNone(needs.hunger_kind(act), act)

    def test_dorm_evening_feeds_her(self):
        maria = body(wallet(MARIA, "buzdolabından bir şeyler alıp açlığını gideriyor",
                            DORM_KITCHEN, at=at(20, 25), living_area=MARIA_HOME), hunger=93.0)
        step(maria, maria.act_description, minutes=15)
        self.assertLess(maria.needs["hunger"], 50.0)

    def test_food_taken_in_her_kitchen_is_a_meal(self):
        maria = body(wallet(MARIA, "yiyecek bir şeyler alıyor", DORM_KITCHEN, at=at(22, 47),
                            living_area=MARIA_HOME), hunger=100.0)
        step(maria, maria.act_description, minutes=10)
        self.assertLess(maria.needs["hunger"], 60.0)
        self.assertEqual(len(getattr(maria, "meals_eaten", None) or []), 1)

    def test_food_bought_at_the_market_is_shopping(self):
        isa = body(wallet(ISA, "marketten yiyecek bir şeyler alıyor",
                          "the Ville:Willows Market and Pharmacy:store:grocery store counter",
                          at=at(18, 0)), hunger=60.0)
        step(isa, isa.act_description, minutes=10)
        self.assertGreater(isa.needs["hunger"], 60.0)


# --------------------------------------------------------------------------- 3. question

class QuestionDoesNotServeTest(OwnerRegistry):
    """#3: 16:52 "Sandviç kendi getirdiğin mi, yoksa bizim sandviçlerden istersin?" was
    cut at the comma to "Sandviç kendi getirdiğin mi" and billed Klaus 60 TL."""

    QUESTION = "Sandviç kendi getirdiğin mi, yoksa bizim sandviçlerden istersin?"

    def test_question_is_no_serving(self):
        self.assertEqual(money._serving(self.QUESTION), [])
        self.assertEqual(money._serving("Klaus, " + self.QUESTION), [])

    def test_klaus_is_not_billed(self):
        klaus = guest(KLAUS, at(16, 52))
        money.served(isabella("tezgâhta", at(16, 52)), self.QUESTION, KLAUS)
        self.assertEqual(klaus.money, 500)
        self.assertIsNone(money._guests["Hobbs Cafe"][KLAUS]["served"])

    def test_a_handover_before_the_question_still_serves(self):
        self.assertTrue(money._serving("Buyur Klaus, sandviçin, başka bir şey ister misin?"))
        self.assertTrue(money._serving("İşte kahven, şeker ister misin?"))


# --------------------------------------------------------------------------- 4. handover

class HandoverWithoutFoodWordTest(OwnerRegistry):
    """#4: 12:36 "Buyur Maria, kapağı sıkı" (her coffee to go) was free, 17:03 "tabağın
    masada" unserved, and 17:16 "Maria'ya tuzu götürüyor" billed the sandwich."""

    def test_lid_and_plate_serve(self):
        self.assertTrue(money._serving("Buyur Maria, kapağı sıkı."))
        self.assertTrue(money._serving("Klaus, tabağın masada."))

    def test_coffee_to_go_is_billed(self):
        maria = guest(MARIA, at(12, 30))
        money.ordered(maria, "Bir sütlü americano alabilir miyim, yanıma?", ISA)
        money.served(isabella("tezgâhta", at(12, 36)), "Buyur Maria, kapağı sıkı.", MARIA)
        self.assertEqual(maria.money, 500 - money.DRINK_PRICE)

    def test_salt_is_not_the_sandwich(self):
        maria = guest(MARIA, at(17, 10))
        money.ordered(maria, "Bir sandviç alabilir miyim?", ISA)
        for act in ("Maria'ya tuzu götürüyor", "Maria'ya peçete getiriyor",
                    "Maria'nın masasına bir kaşık götürüyor"):
            isa = isabella(act, at(17, 16))
            money.update(isa, OWNERS)
            self.assertEqual(maria.money, 500, act)
        self.assertIsNone(money._guests["Hobbs Cafe"][MARIA]["served"])

    def test_food_with_the_cutlery_still_serves(self):
        self.assertTrue(money._serving("Maria'ya çorbasını ve kaşığını götürüyor"))


# --------------------------------------------------------------------------- 7. work

class PayOnlyForWorkTest(OwnerRegistry):
    """#7: 15:02-15:57 Klaus paid 38 TL for a student who never came; 18:25-20:25
    "yayınının ikinci bölümünü yapıyor" paid nothing."""

    def worker(self, name, act, job, address=LIBRARY, **kw):
        s = wallet(name, act, address, at=at(15, 2), job=job, **kw)
        s.money_time = s.curr_time
        return s

    def test_tutoring_alone_pays_nothing(self):
        klaus = self.worker(KLAUS, "özel dersi için ödevini gözden geçiriyor", KLAUS_JOB)
        paid_step(klaus, klaus.act_description, minutes=55)
        self.assertEqual(klaus.money, 500)

    def test_tutoring_in_a_talk_pays(self):
        klaus = self.worker(KLAUS, "Maria'ya özel ders veriyor", KLAUS_JOB,
                            chatting_with=MARIA)
        paid_step(klaus, klaus.act_description, minutes=60)
        self.assertAlmostEqual(klaus.money, 550)

    def test_second_part_of_the_stream_pays(self):
        maria = self.worker(MARIA, "yayınının ikinci bölümünü yapıyor", MARIA_JOB,
                            address="the Ville:Dorm for Oak Hill College:Maria Lopez's room:desk",
                            living_area=MARIA_HOME)
        paid_step(maria, maria.act_description, minutes=60)
        self.assertAlmostEqual(maria.money, 540)

    def test_after_the_stream_is_not_the_stream(self):
        maria = self.worker(MARIA, "yayından sonra ödev yapıyor", MARIA_JOB,
                            address="the Ville:Dorm for Oak Hill College:Maria Lopez's room:desk",
                            living_area=MARIA_HOME)
        paid_step(maria, maria.act_description, minutes=60)
        self.assertEqual(maria.money, 500)


# --------------------------------------------------------------------------- 8. eaten slot

class EatenSlotStaysWhereYouAreTest(OwnerRegistry):
    """#8: Klaus ate at 16:52, his slot "Hobbs Cafe'de hafif bir akşam yemeği yiyor" was
    marked eaten, he walked to the cafe at 18:19 and sat down to dinner at hunger 20."""

    PLAN = [["uyuyor", 420], ["kütüphanede makalesi üzerinde çalışıyor", 660],
            ["Hobbs Cafe'de hafif bir akşam yemeği yiyor", 60],
            ["kütüphanede okumaya devam ediyor", 180]]

    def klaus(self, when, **kw):
        return wallet(KLAUS, "kütüphanede makalesini okuyor", LIBRARY, at=when,
                      f_daily_schedule=self.PLAN, **kw)

    def ate(self):
        return {"last_meal": at(17, 10), "meals_eaten": [(at(16, 52), "hafif bir şeyler yiyor")]}

    def test_marked_slot_drops_its_place(self):
        text = cs._format_remaining_schedule(self.klaus(at(18, 19), **self.ate()))
        line = next(x for x in text.splitlines() if x.startswith("- 18:00-19:00"))
        self.assertIn("olduğun yerde", line)
        self.assertIn("(zaten 16:52'de yedin)", line)
        self.assertNotIn("Hobbs Cafe", line)
        self.assertIn("hafif bir akşam yemeği", line)

    def test_place_words_are_dropped(self):
        for task, left in (("Rose and Crown'da akşam yemeği", "akşam yemeği"),
                           ("kafede öğle yemeği yiyor", "öğle yemeği yiyor"),
                           ("odasında kahvaltı yapıyor", "kahvaltı yapıyor"),
                           ("geç bir öğle yemeği", "geç bir öğle yemeği")):
            self.assertEqual(cs._without_place(task), left, task)

    def body_line(self, hunger, **kw):
        p = make_persona(KLAUS)
        s = p.scratch
        s.curr_time, s.act_description, s.act_address = at(18, 19), "makale okuyor", LIBRARY
        s.needs = {"hunger": hunger, "fatigue": 10.0, "bladder": 10.0}
        for key, value in kw.items():
            setattr(s, key, value)
        with mock.patch.object(cs.needs, "update"), mock.patch.object(money, "update"):
            text = cs.build_step_prompt(p, [], [], {})
        return next(x for x in text.splitlines() if x.startswith("YOUR BODY"))

    def test_body_says_full_after_a_meal(self):
        self.assertIn("tok", self.body_line(20.0, **self.ate()))

    def test_not_full_before_the_first_meal(self):
        self.assertNotIn("tok", self.body_line(20.0))
        self.assertNotIn("tok", self.body_line(55.0, **self.ate()))


# --------------------------------------------------------------------------- 5. till, clock

class TillAndClockStayInsideTest(OwnerRegistry):
    """What would it take 5: "Bu 60 TL'lik tost", "25 liralık çay", "Ödemeni de aldım" x2
    and "Dört dakikadır oturuyorsun" came from the numbers in the prompt."""

    def owner_prompt(self, isa_p):
        with mock.patch.object(cs, "_get_recent_memories", return_value=""):
            return cs.build_step_prompt(isa_p, [], [(MARIA, ("is", "sitting"), 8)], {})

    def owner(self):
        isa = make_persona(ISA, (0, 0))
        s = isa.scratch
        s.curr_time = at(11, 20)
        s.act_description, s.act_address = "tezgâhta bardak siliyor", COUNTER
        s.act_start_time, s.act_duration = s.curr_time - 30 * MIN, 120
        s.job, s.planned_path = {"owns": ["Hobbs Cafe"]}, []
        isa._in_room = [MARIA]
        return isa

    def test_waiting_guest_has_no_minute_count(self):
        guest(MARIA, at(11, 16))
        text = self.owner_prompt(self.owner())
        line = next(x for x in text.splitlines() if "henüz servis etmedin" in x)
        self.assertNotIn("dakika", line)
        self.assertNotRegex(line, r"\d")

    def test_money_line_is_private_bookkeeping(self):
        isa = self.owner()
        maria = guest(MARIA, at(11, 16))
        money.served(isa.scratch, "Buyur Maria, tostun hazır.", MARIA)
        self.assertEqual(maria.money, 500 - money.MEAL_PRICE)
        text = self.owner_prompt(isa)
        line = next(x for x in text.splitlines() if x.startswith("YOUR MONEY"))
        self.assertIn("sana 60 TL ödedi", line)
        self.assertIn("keep the figures to yourself", line)  # inceleme-b18 #2 wording

    def test_guest_state_has_no_price(self):
        isa = self.owner()
        guest(MARIA, at(11, 16))
        money.served(isa.scratch, "Buyur Maria, tostun hazır.", MARIA)
        money.update(isa.scratch, OWNERS)
        states = "; ".join(cs._guest_states(isa.scratch))
        self.assertIn("ödedi", states)
        self.assertNotIn("TL", states)
