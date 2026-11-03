"""Regression tests for run 20 (hakem-kosu20 new top 8 #1, #2, #3, #6, #7, #8), round B26a:
a prohibition served the cookie it forbade, a snack "until dinner" was billed as the dinner,
water was a coffee, a live scene compacted on its first quiet minute, and neither the guest
nor the owner saw what had been served to whom. Plus the feelings hint after a talk (Klaus
filed one feeling in 16 hours). The sentences are the run's own. No real Claude calls."""

import json
from types import SimpleNamespace as N
from unittest import mock

from persona import money, needs
from persona.prompt_template import claude_structure as cs
from tests.test_persona import make_persona
from tests.test_yasam_tur9a import COUNTER, ISA, KLAUS, MARIA, MIN, OWNERS, SEC, wallet
from tests.test_yasam_tur14a import CAFE, at, body, step
from tests.test_yasam_tur14b import Town, client_for, resident
from tests.test_yasam_tur16a import OwnerRegistry
from tests.test_yasam_tur20a import isabella, owner_persona

# Run 20, 14:39:30-14:43:50 (movement/*.json)
ORDER_1439 = "tezgâha gidip Isabella'dan atıştırmalık sipariş ediyor"
LINE_1439 = ("Hamur işi var ama henüz pişmedi, o yüzden yemek olmaz. Dolapta biraz peynir ve "
             "ekmek var, onu al, ama kurabiye kalıplarına dokunma.")
EATS_1443 = "müşteri koltuğuna dönüp aldığı peynir ve ekmeği yiyor"
# 16:54:10, Klaus at the counter
TAKES_1654 = ("akşam yemeğine kadar açlığını bastırmak için tezgâhtan küçük bir atıştırmalık "
              "alıyor")
# 16:57:50 and 11:16:20
WATER_1657 = "Buyur suyun. Kahve yok, bu sefer sözünü tutabilirsin."
WATER_1116 = "Buyur suyun. Tostu bitirmeden konuşmayalım, bu sabah zaten yeterince konuştuk."
# 12:10:10, billed 25 TL; 12:32:30 "kahvem de gelir mi?"
COFFEE_1210 = "Kahven masanda, sıcakken iç. Notlarına bir de şekerle başla."


def guest_entry(name):
    return (money._guests.get("Hobbs Cafe") or {}).get(name)


def seated(name, when, hunger=71.0, address=CAFE):
    s = body(wallet(name, "masada ödev yapıyor", address, at=when), hunger=hunger)
    money.update(s, OWNERS)
    return s


# --------------------------------------------------------------------------- 1. negation

class ProhibitionDoesNotServeTest(OwnerRegistry):
    """#1: "onu al, ama kurabiye kalıplarına dokunma" billed Maria 20 TL for the cookie,
    and her "aldığı peynir ve ekmeği yiyor" was held as "siparişini bekliyor" for 2.5 h."""

    def scene(self):
        maria = seated(MARIA, at(14, 38))
        step(maria, ORDER_1439, address=COUNTER)
        isa = isabella("mutfakta pasta hamurunu yoğuruyor", at(14, 39))
        money.served(isa, LINE_1439, MARIA)
        return maria

    def test_the_runs_line_bills_nothing(self):
        maria = self.scene()
        self.assertEqual(maria.money, 500)
        self.assertIsNone(guest_entry(MARIA)["served"])

    def test_taking_what_she_was_told_to_take_is_eaten_and_billed(self):
        maria = self.scene()
        hunger = maria.needs["hunger"]
        step(maria, EATS_1443, minutes=4, address=CAFE)
        self.assertEqual(maria.act_description, EATS_1443)  # not "siparişini bekliyor"
        # 14:45:00, seated (the run's next caption): billed as had, once
        for _ in range(2):
            step(maria, "aldığı peynir ve ekmeği yiyor")
            self.assertEqual(maria.act_description, "aldığı peynir ve ekmeği yiyor")
            self.assertEqual(maria.money, 480)  # cheese and bread: a bite, once
        self.assertLess(maria.needs["hunger"], hunger)

    def test_a_negated_clause_never_serves(self):
        for line in ("Bu kurabiye senin değil.", "Al, ama kurabiyeye dokunma.",
                     "Kurabiye yok, bugün pişirmedim."):
            self.assertEqual(money._serving(line, handing=True), [], line)

    def test_the_rest_of_the_line_still_serves(self):
        for line, want in (("Buyur Maria, kahven hazır, soğuk değil.", ["coffee"]),
                           ("Buyur Maria, kahven. Kurabiyelere dokunma.", ["coffee"]),
                           ("Kurabiye yok ama buyur, kahven.", ["coffee"])):
            clauses = money._serving(line)
            self.assertTrue(clauses, line)
            self.assertEqual(money._things(" ".join(clauses)), want, line)

    def test_plain_foods_are_known(self):
        self.assertEqual(needs.hunger_kind(EATS_1443), "snack")
        self.assertEqual(money._things("peynir ve ekmek"), ["a snack"])
        self.assertEqual(needs.hunger_kind("birkaç zeytin atıştırıyor"), "snack")
        # ... and with a meal they are part of it
        self.assertEqual(needs.hunger_kind("dolabından ekmek ve reçel alıp evde kahvaltı "
                                           "yapıyor"), "meal")


# --------------------------------------------------------------------------- 2. object wins

class TheThingTakenIsTheKindTest(OwnerRegistry):
    """#2: "akşam yemeğine kadar ... atıştırmalık alıyor" was a 60 TL dinner, hunger -50."""

    def test_the_runs_action(self):
        self.assertEqual(needs.hunger_kind(TAKES_1654), "snack")
        self.assertEqual(money._things(TAKES_1654), ["a snack"])

    def test_billed_and_fed_as_a_snack(self):
        klaus = seated(KLAUS, at(16, 53), hunger=78.0, address=COUNTER)
        step(klaus, TAKES_1654)
        self.assertEqual(klaus.money, 480)
        self.assertGreater(klaus.needs["hunger"], 78.0 - needs.HUNGER_CAP["snack"] - 1)

    def test_a_meal_word_in_time_or_instead_names_no_meal(self):
        for text in ("yemekten sonra bir tatlı yiyor",
                     "akşam yemeğinden önce bir kurabiye atıştırıyor",
                     "öğle yemeği yerine bir kurabiye alıp yiyor"):
            self.assertEqual(needs.hunger_kind(text), "snack", text)
        self.assertEqual(needs.hunger_kind("kahvaltıdan önce bir bardak süt içiyor"), "drink")
        self.assertEqual(needs.hunger_kind("kahvesini içerek kitabını açıyor, öğle yemeğine "
                                           "kadar kafede oturuyor"), "drink")
        self.assertIsNone(needs.hunger_kind("kahve yerine su içiyor"))

    def test_meals_are_still_meals(self):
        # Run logs (kosu*.log): the "nearest word" reading made these drinks
        for text in ("tost ve kahve ile öğle yemeği yiyor", "akşam yemeğini yiyor",
                     "kahvesini içip yemeye başlıyor", "sandviçini yiyor ve kahvesini içiyor",
                     "yemeye başlıyor", "mutfakta tostunu kahvesiyle yiyor",
                     "öğle sandviçini ve kahvesini yiyor",
                     "oturma alanında sandviçini ve kahvesini yiyip içiyor"):
            self.assertEqual(needs.hunger_kind(text), "meal", text)
        self.assertEqual(money._things("Buyur Klaus, akşam yemeğin."), ["a meal"])


# --------------------------------------------------------------------------- 3. water

class WaterIsFreeTest(OwnerRegistry):
    """#3: "Buyur suyun" was a 25 TL coffee twice and fed Klaus 8 points."""

    def test_water_is_its_own_thing(self):
        self.assertEqual(money._things("Buyur suyun."), ["water"])
        self.assertIsNone(needs.hunger_kind("bardağındaki suyu içiyor"))
        self.assertIsNone(needs.hunger_kind("su içiyor"))
        self.assertEqual(needs.hunger_kind("portakal suyu içiyor"), "drink")
        self.assertEqual(needs.hunger_kind("kahve içiyor"), "drink")

    def test_served_water_costs_nothing(self):
        klaus = seated(KLAUS, at(16, 55), hunger=40.0)
        isa = isabella("Klaus'a bardak suyu götürüyor", at(16, 57))
        money.served(isa, WATER_1657, KLAUS)
        self.assertEqual(klaus.money, 500)
        self.assertEqual(guest_entry(KLAUS)["served"]["what"], "water")
        step(klaus, "bardağındaki suyu yudumluyor")
        self.assertEqual(klaus.act_description, "bardağındaki suyu yudumluyor")
        self.assertGreater(klaus.needs["hunger"], 40.0)  # no hunger effect

    def test_water_after_the_toast_adds_nothing(self):
        klaus = seated(KLAUS, at(11, 10), hunger=90.0)
        isa = isabella("tostu Klaus'un masasına götürüyor", at(11, 13))
        money.served(isa, "Buyur Klaus, tostun.", KLAUS)
        self.assertEqual(klaus.money, 440)
        isa.act_description = "suyu Klaus'un masasına götürüyor"
        money.served(isa, WATER_1116, KLAUS)
        self.assertEqual(klaus.money, 440)
        self.assertEqual(guest_entry(KLAUS)["served"]["what"], "a meal")


# --------------------------------------------------------------------------- 6. quiet beat

QUIET = json.dumps({"continuing": True, "social": None})
HER_LINE_1658 = "Su da sayılır tabii. Ama bardağı bitirmeden kapıya yönelme."


class QuietBeatIsFiveMinutesTest(Town):
    """#6: 16:59:40 Klaus (149K) compacted 100 s after the talk's line, Isabella two tiles
    away; 17:01:00 Isabella 10 s before her next line. A quiet beat is COMPACTION_QUIET
    without a line, or the partner out of the room."""

    def klaus(self, since_line, in_room=True):
        now = at(16, 59) + 40 * SEC
        klaus = resident(KLAUS, CAFE, now)
        resident(ISA, CAFE, now)
        s = klaus.scratch
        s.chatting_with, s.conversation_group_id, s.chat = None, None, []
        klaus.a_mem = N(seq_chat=[N(created=now - since_line, object=ISA,
                                    filling=[[ISA, HER_LINE_1658, KLAUS]])])
        klaus._in_room = [ISA] if in_room else []
        klaus._in_sight = klaus._in_building = [ISA]
        klaus._together_since = {ISA: now - 10 * MIN}
        klaus._last_line_at = now - since_line
        client, patcher = client_for(klaus)
        self.addCleanup(patcher.stop)
        return client

    def test_the_runs_steps_wait(self):
        self.assertFalse(self.klaus(100 * SEC)._compaction_due(148_767, QUIET))
        self.assertFalse(self.klaus(70 * SEC)._compaction_due(145_435, QUIET))

    def test_five_quiet_minutes_compact(self):
        self.assertEqual(cs.QUIET_BEAT_AFTER_LINE, cs.COMPACTION_QUIET)
        self.assertTrue(self.klaus(cs.COMPACTION_QUIET)._compaction_due(148_767, QUIET))
        self.assertFalse(self.klaus(cs.COMPACTION_QUIET - SEC)._compaction_due(148_767, QUIET))
        self.assertTrue(self.klaus(20 * MIN)._compaction_due(120_000, QUIET))

    def test_the_partner_out_of_the_room_compacts(self):
        self.assertTrue(self.klaus(100 * SEC, in_room=False)._compaction_due(120_000, QUIET))


# --------------------------------------------------------------------------- 7/8. ledger

def guest_persona(name, when, act="masada sınav notlarına bakıyor"):
    p = make_persona(name, (3, 1))
    s = p.scratch
    s.curr_time, s.act_description, s.act_address = when, act, CAFE
    s.act_start_time, s.act_duration = when, 60
    s.living_area = f"the Ville:Dorm for Oak Hill College:{name}'s room"
    s.planned_path, s.on_site = [], True
    s.money, s.money_time = 500.0, when
    money.update(s)
    return p


def prompt(p, nearby, context=None):
    with mock.patch.object(cs, "_get_recent_memories", return_value=""):
        return cs.build_step_prompt(p, [], nearby, {}, conversation_context=context)


class GuestSeesTheServeTest(OwnerRegistry):
    """#7: "Kahven masanda" at 12:10:10 (billed), "kahvem de gelir mi?" at 12:32:30."""

    def test_the_guest_is_told_what_came(self):
        maria = guest_persona(MARIA, at(12, 9))
        isa = isabella("Maria'nın masasına kahvesini koyuyor", at(12, 10))
        money.served(isa, COFFEE_1210, MARIA)
        self.assertEqual(maria.scratch.money, 475)
        maria.scratch.curr_time = at(12, 32)
        text = prompt(maria, [(ISA, "tezgâhta bardak siliyor", 3)])
        self.assertIn("Isabella bugün masana getirdi: 12:10'da kahve", text)

    def test_nothing_served_nothing_said(self):
        maria = guest_persona(MARIA, at(12, 9))
        maria.scratch.curr_time = at(12, 32)
        self.assertNotIn("masana getirdi", prompt(maria, [(ISA, "tezgâhta", 3)]))


class OwnerSeesWhatSheHandedTest(OwnerRegistry):
    """#8: 15:00:30 "Peynir ekmeğin masanda, az önce verdim" with nothing served."""

    def test_served_guest_asking(self):
        guest_persona(MARIA, at(12, 9))
        isa = owner_persona(at(12, 10), guest=MARIA)
        money.served(isa.scratch, COFFEE_1210, MARIA)
        isa.scratch.curr_time = at(12, 32)
        text = prompt(isa, [(MARIA, "masada oturuyor", 3)],
                      [(MARIA, "Kahvem de gelir mi?")])
        self.assertIn("Maria'ya bugün verdiklerin: 12:10'da kahve", text)

    def test_unserved_guest_asking(self):
        guest_persona(MARIA, at(14, 39))
        isa = owner_persona(at(15, 0), guest=MARIA)
        text = prompt(isa, [(MARIA, "masada oturuyor", 3)],
                      [(MARIA, "Siparişim hâlâ gelmedi mi?")])
        self.assertIn("Maria'ya bugün henüz bir şey vermedin", text)  # B29a, was "—"
        self.assertIn("Yaklaşık 20 dakikadır bekliyor", text)


# --------------------------------------------------------------------------- feelings hint

class FeelingsAfterTheTalkTest(Town):
    """Klaus filed 1 feeling in 16 hours over three scenes: the step after a talk ends,
    and a line said to the persona, ask for one line in "feelings"."""

    def klaus(self, last_line_ago, in_talk=False):
        now = at(17, 10)
        klaus = resident(KLAUS, CAFE, now)
        s = klaus.scratch
        s.chatting_with = ISA if in_talk else None
        s.conversation_group_id, s.chat = None, []
        klaus.a_mem = N(seq_chat=[])
        klaus._last_line_at = now - last_line_ago
        return klaus

    def test_the_step_after_a_talk_asks_once(self):
        klaus = self.klaus(30 * SEC)
        text = prompt(klaus, [])
        self.assertIn("Bu sahne sende ne bıraktı?", text)
        self.assertNotIn("Bu sahne sende ne bıraktı?", prompt(klaus, []))

    def test_a_line_said_to_you_asks(self):
        klaus = self.klaus(10 * SEC, in_talk=True)
        text = prompt(klaus, [(ISA, "masada", 1)], [(ISA, "Klaus, ne istersin?")])
        self.assertIn("Isabella az önce sana doğrudan bir şey söyledi", text)

    def test_long_after_the_talk_nothing(self):
        self.assertNotIn("sende ne bıraktı", prompt(self.klaus(20 * MIN), []))

    def test_the_example_is_not_praise(self):
        with mock.patch.object(cs, "_get_recent_memories", return_value=""):
            text = cs.build_initial_prompt(resident(KLAUS, CAFE, at(9)))
        self.assertIn("=== FEELINGS ===", text)
        self.assertNotIn('"event": "praise"', text)
