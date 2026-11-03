"""Regression tests for inceleme-b26 (#1, #2, #3, #5, #6, #7, #8), round B27a: the owner's
own "alıp" hid the served meal, a leave to take it lasted the whole visit, the feelings hint
fired on every partner line and beside the scene's moment line, fruit and soup juice were
water, "Sorun yok buyur kahven" served nothing, "yemeğini önce" was a time and "tost
hazırlayıp atıştırıyor" a snack. No real Claude calls."""

from types import SimpleNamespace as N

from persona import emotions, money, needs
from tests.test_yasam_tur9a import CAFE, COUNTER, ISA, KLAUS, MARIA, SEC
from tests.test_yasam_tur14a import at, step
from tests.test_yasam_tur14b import Town, resident
from tests.test_yasam_tur16a import OwnerRegistry
from tests.test_yasam_tur20a import isabella
from tests.test_yasam_tur26a import (EATS_1443, LINE_1439, ORDER_1439, guest_entry, prompt,
                                     seated)

SCENE_ASK = "Bu sahne sende ne bıraktı?"
LINE_ASK = "az önce sana doğrudan bir şey söyledi"
MOMENT_ASK = "Az önce bir şey oldu"


# --------------------------------------------------------------------------- 1. owner's "alıp"

class TheOwnersTakeIsNoObjectTest(OwnerRegistry):
    """#1: "kurabiyeyi de alıp götürebilirsin" made the cookie the thing and the toast vanished."""

    def test_a_serving_line_keeps_the_meal(self):
        self.assertEqual(money._things("Buyur Maria, tostun ve kahven; kurabiyeyi de alıp "
                                       "götürebilirsin."), ["a meal"])

    def test_a_serving_action_keeps_the_meal(self):
        self.assertEqual(money._things("Klaus'a akşam yemeğini servis ediyor, Maria'nın "
                                       "kurabiyesini de alıp masaya bırakıyor"), ["a meal"])

    def test_the_guests_take_still_names_the_thing(self):
        self.assertEqual(money._things("tezgâhtan bir kurabiye alıp öğle yemeğine kadar "
                                       "kitabını okuyor"), ["a snack"])
        self.assertEqual(money._things("tezgâhtan bir kurabiye alıp yiyor, öğle yemeğini "
                                       "düşünüyor"), ["a snack"])


# --------------------------------------------------------------------------- 2. permit spent

class LeaveToTakeIsSpentTest(OwnerRegistry):
    """#2: one "Dolapta ... onu al" made every later eating caption a counter take."""

    def scene(self):
        """Run 20, 14:38-14:43: told to take the cheese and bread, she eats it."""
        maria = seated(MARIA, at(14, 38))
        step(maria, ORDER_1439, address=COUNTER)
        money.served(isabella("mutfakta pasta hamurunu yoğuruyor", at(14, 39)), LINE_1439,
                     MARIA)
        step(maria, EATS_1443, minutes=4, address=CAFE)
        step(maria, "aldığı peynir ve ekmeği yiyor")  # 14:45, billed as had
        return maria

    def test_a_later_dinner_waits_for_the_owner(self):
        maria = self.scene()
        self.assertEqual(maria.money, 480)
        self.assertNotIn("permit", guest_entry(MARIA))
        step(maria, "akşam yemeğini yiyor", minutes=160)
        self.assertEqual(maria.money, 480)  # nothing served: not billed, held
        self.assertIn("bekliyor", maria.act_description)

    def test_the_bite_she_took_is_still_hers(self):
        maria = self.scene()
        step(maria, "aldığı peynir ve ekmeği yiyor")
        self.assertEqual(maria.act_description, "aldığı peynir ve ekmeği yiyor")
        self.assertEqual(maria.money, 480)


# --------------------------------------------------------------------------- 3. feelings hint

class FeelingsAskedOncePerTalkTest(Town):
    """#3: Isabella speaking at 12:00:00, :20 and :40 asked Klaus three times in a minute,
    and after a scene the hint came on top of the scene's moment line."""

    def klaus(self, when, in_talk=True, group=None):
        klaus = resident(KLAUS, CAFE, when)
        s = klaus.scratch
        s.chatting_with = ISA if in_talk else None
        s.conversation_group_id, s.chat = group, []
        klaus.a_mem = N(seq_chat=[])
        return klaus

    def say(self, klaus, when, context):
        klaus.scratch.curr_time = when
        klaus._last_line_at = when
        return prompt(klaus, [(ISA, "masada", 1)], context)

    def test_one_ask_per_talk(self):
        klaus = self.klaus(at(12))
        asks = [LINE_ASK in self.say(klaus, at(12) + n * 20 * SEC,
                                     [(ISA, f"Klaus, {n}. soru?")]) for n in range(3)]
        self.assertEqual(asks, [True, False, False])

    def test_the_talk_end_asks_and_a_new_talk_asks_again(self):
        klaus = self.klaus(at(12))
        self.say(klaus, at(12), [(ISA, "Klaus, ne istersin?")])
        self.say(klaus, at(12) + 40 * SEC, [(ISA, "Klaus, görüşürüz.")])
        klaus.scratch.chatting_with = None
        klaus.scratch.curr_time = at(12, 1)
        self.assertIn(SCENE_ASK, prompt(klaus, [(ISA, "masada", 1)]))
        klaus.scratch.chatting_with = ISA
        self.assertIn(LINE_ASK, self.say(klaus, at(12, 30), [(ISA, "Klaus, yine geldin.")]))

    def test_a_line_to_someone_else_is_not_to_you(self):
        klaus = self.klaus(at(12), in_talk=False, group="g1")
        text = self.say(klaus, at(12), [(ISA, "Maria, kahven hazır.", MARIA)])
        self.assertNotIn(LINE_ASK, text)
        text = self.say(klaus, at(12) + 20 * SEC, [(ISA, "Klaus, senin de.", KLAUS)])
        self.assertIn(LINE_ASK, text)

    def test_the_scene_moment_is_asked_once(self):
        klaus = self.klaus(at(12, 1), in_talk=False)
        klaus._last_line_at = at(12, 1) - 30 * SEC
        emotions.note_moment(klaus, "Isabella ile uzunca vakit geçirdiniz, şimdi bitti")
        text = prompt(klaus, [])
        self.assertIn(MOMENT_ASK, text)
        self.assertNotIn(SCENE_ASK, text)
        klaus.scratch.curr_time = at(12, 1) + 20 * SEC
        self.assertNotIn(SCENE_ASK, prompt(klaus, []))


# --------------------------------------------------------------------------- 5. juice

class JuiceIsNoWaterTest(OwnerRegistry):
    """#5: "şeftali suyun" was free water, "çorbasının suyunu içiyor" fed nobody."""

    def test_juices_are_drinks(self):
        for line in ("Buyur Klaus, şeftali suyun.", "Buyur Klaus, meyve suyun.",
                     "Buyur Klaus, havuç suyun."):
            self.assertEqual(money._things(line), ["a drink"], line)

    def test_soup_broth_is_the_soup(self):
        self.assertNotEqual(needs.object_kind("çorbasının suyunu içiyor"), "water")
        self.assertEqual(needs.hunger_kind("çorbasının suyunu içiyor"), "meal")

    def test_water_is_still_water(self):
        for line in ("Buyur suyun.", "Klaus'un suyunu getiriyor", "Buyur Klaus, soğuk suyun",
                     "Bu senin suyun, al."):
            self.assertEqual(money._things(line), ["water"], line)
        self.assertIsNone(needs.hunger_kind("bir bardak su içiyor"))
        self.assertIsNone(needs.hunger_kind("Klaus'un getirdiği suyu içiyor"))


# --------------------------------------------------------------------------- 6. "sorun yok"

class NoProblemIsNoNegationTest(OwnerRegistry):
    """#6: "Sorun yok buyur kahven." served nothing (with a comma it served)."""

    def test_idioms_and_an_opening_no_serve(self):
        for line in ("Sorun yok buyur kahven.", "Dert değil, buyur kahven.",
                     "Önemli değil buyur kahven.", "Yok Klaus bu kahve senin, ikram."):
            clauses = money._serving(line)
            self.assertTrue(clauses, line)
            self.assertEqual(money._things(" ".join(clauses)), ["coffee"], line)

    def test_real_negations_still_serve_nothing(self):
        for line in ("Bu kurabiye senin değil.", "Kurabiye yok, bugün pişirmedim.",
                     "Al, ama kurabiyeye dokunma.", "Kahve yok buyur Klaus."):
            self.assertEqual(money._serving(line, handing=True), [], line)


# --------------------------------------------------------------------------- 7. "önce" as first

class FirstIsNoTimeTest(OwnerRegistry):
    """#7: "akşam yemeğini önce Klaus'a veriyor" lost the dinner (an object, not a time)."""

    def test_an_object_before_first_keeps_the_meal(self):
        self.assertIn("yemeğini", needs.untimed("akşam yemeğini önce Klaus'a veriyor"))
        self.assertEqual(money._things("akşam yemeğini önce Klaus'a veriyor"), ["a meal"])
        self.assertEqual(needs.hunger_kind("kahvaltısını önce yiyor, sonra işe gidiyor"),
                         "meal")

    def test_a_time_is_still_a_time(self):
        for text in ("yemekten sonra bir tatlı yiyor",
                     "akşam yemeğinden önce bir kurabiye atıştırıyor",
                     "öğle yemeği saatine kadar bir kurabiye yiyor"):
            self.assertEqual(needs.hunger_kind(text), "snack", text)


# --------------------------------------------------------------------------- 8. atıştır

class AMealSnackedIsAMealTest(OwnerRegistry):
    """#8: "tost hazırlayıp atıştırıyor" left Maria hungry (snack cap 25).

    Decision: a meal word as the verb's object (the last food before it in its clause, with
    no wait or purpose in between) keeps "meal"; anything else "atıştır"s is a snack."""

    def test_a_meal_object_is_a_meal(self):
        for text in ("mutfağa inip tost hazırlayıp atıştırıyor",
                     "latte'sini yudumlayıp kahvaltılık bir şeyler atıştırıyor"):
            self.assertEqual(needs.hunger_kind(text), "meal", text)

    def test_the_rest_is_a_snack(self):
        for text in ("akşam yemeğini beklerken bir şeyler atıştırıyor",
                     "buzdolabından peynir ve ekmek alıp hızlıca atıştırıyor",
                     "bir şeyler atıştırıyor", "tezgâh arkasında bir dilim pastayla atıştırıyor",
                     "öğle yemeğini beklerken bir kurabiye atıştırıyor",
                     "akşam yemeği için mutfakta bir şeyler atıştırıyor"):
            self.assertEqual(needs.hunger_kind(text), "snack", text)
