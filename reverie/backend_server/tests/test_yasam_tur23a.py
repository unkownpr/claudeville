"""Regression tests for inceleme-b22 (review of B21a + B22a + B22b): the quiet-step
compaction fired inside a talk between two lines, an evening appointment nobody made,
a nameless serving never served, a 10-minute lie-down at 21:30 taken for the night, a
guest restored on the street, "akşam yemeği" read as the hour's evening, "sefer" as a
catchword and "pek bir planım yok" as a cancellation. The sentences are the runs' own.
No real Claude calls."""

import json
from types import SimpleNamespace as N

from persona import money, needs
from persona.persona import CANCEL_RE, MEET_RE, _appointment
from persona.prompt_template import claude_structure as cs
from tests.test_yasam_tur9a import CAFE, ISA, KLAUS, MIN, OWNERS, SEC
from tests.test_yasam_tur9b import VILLE, at
from tests.test_yasam_tur14b import Town, client_for, resident
from tests.test_yasam_tur16a import OwnerRegistry
from tests.test_yasam_tur20a import isabella, seated_klaus

SECTORS = [s for world in VILLE.values() for s in world]
LIBRARY = "the Ville:Oak Hill College:library:library table"


def guest_entry(name=KLAUS):
    return (money._guests.get("Hobbs Cafe") or {}).get(name)


# --------------------------------------------------------------------------- 1. quiet beat

QUIET = json.dumps({"continuing": True, "social": None})
# Run 18, 11:52:10 (conversations.jsonl): her line to Klaus; his next came at 11:53:20
HER_LINE = "Görüşürüz Klaus. Kütüphanede kahveni unutma, bu sefer bardağı da getir."


class QuietBeatIsAfterTheTalkTest(Town):
    """#1 HIGH: Klaus at 11:52:20 (131.5K, chatting with Isabella, her line at 11:52:10,
    answer "continuing") was compacted mid-talk: a quiet beat is after the talk ended."""

    def klaus(self, since_line, in_talk):
        now = at(11, 52) + 20 * SEC
        klaus = resident(KLAUS, CAFE, now)
        resident(ISA, CAFE, now)
        s = klaus.scratch
        if in_talk:
            s.chatting_with, s.conversation_group_id = ISA, "9d4f6178"
            s.chat = [[ISA, HER_LINE, KLAUS]]
        else:
            s.chatting_with, s.conversation_group_id, s.chat = None, None, []
        klaus.a_mem = N(seq_chat=[N(created=now - since_line, object=ISA,
                                    filling=[[ISA, HER_LINE, KLAUS]])])
        klaus._in_room = klaus._in_sight = [ISA]
        klaus._together_since = {ISA: now - 40 * MIN}
        klaus._last_line_at = now - since_line
        client, patcher = client_for(klaus)
        self.addCleanup(patcher.stop)
        return client

    def test_the_runs_step_mid_talk_waits(self):
        self.assertFalse(self.klaus(10 * SEC, in_talk=True)._compaction_due(131_500, QUIET))

    def test_in_talk_waits_even_minutes_after_the_line(self):
        self.assertFalse(self.klaus(2 * MIN, in_talk=True)._compaction_due(131_500, QUIET))

    def test_a_group_without_a_partner_set_is_still_the_talk(self):
        client = self.klaus(2 * MIN, in_talk=False)
        client.persona.scratch.conversation_group_id = "9d4f6178"
        self.assertFalse(client._compaction_due(131_500, QUIET))

    def test_talk_over_but_the_line_just_said_waits(self):
        self.assertFalse(self.klaus(30 * SEC, in_talk=False)._compaction_due(131_500, QUIET))

    def test_talk_over_partner_near_quiet_compacts(self):
        # hakem-kosu20 #6: 60 s (3 * LINE_GAP) compacted 10-90 s before the next line with
        # the partner two tiles away; the quiet beat is COMPACTION_QUIET with her in the room
        self.assertFalse(self.klaus(2 * MIN, in_talk=False)._compaction_due(131_500, QUIET))
        self.assertEqual(cs.QUIET_BEAT_AFTER_LINE, cs.COMPACTION_QUIET)
        self.assertTrue(self.klaus(cs.QUIET_BEAT_AFTER_LINE, in_talk=False)
                        ._compaction_due(131_500, QUIET))
        self.assertFalse(self.klaus(cs.QUIET_BEAT_AFTER_LINE - SEC, in_talk=False)
                         ._compaction_due(131_500, QUIET))


# --------------------------------------------------------------------------- 2. day part

class DayPartPlaceInItsSentenceTest(Town):
    """#2: run 18 17:10 Maria to Isabella became a 19:00 library appointment ("gel" of
    "gelmeden", the library from the other sentence)."""

    LINE = ("Klaus kütüphaneye yöneldi galiba, makalesini bitirmeye gitti. Akşam müşteriler "
            "gelmeden tezgâha geç, ben notlarıma dönerim.")

    def test_the_runs_line_is_no_appointment(self):
        self.assertIsNone(_appointment(self.LINE, at(17, 10), SECTORS, here="Hobbs Cafe"))

    def test_gelmeden_is_no_meeting(self):
        self.assertIsNone(_appointment("Akşam müşteriler gelmeden kafede ol.", at(17, 10),
                                       SECTORS))

    def test_not_coming_is_no_meeting_coming_is(self):
        for text in ("Akşam müşteriler gelmeden", "Isabel, tostum hâlâ gelmedi.",
                     "bu saatte kimse gelmeyince kafe bizim olur", "Maria gelmeyecek"):
            self.assertIsNone(MEET_RE.search(text), text)
        for text in ("yarın beşte gelmeyi unutma", "Akşam gelir misin?", "Gel otur"):
            self.assertIsNotNone(MEET_RE.search(text), text)

    def test_a_day_part_meeting_still_is(self):
        self.assertEqual(_appointment("Akşam kampüs bahçesinde biraz vakit geçirir misin?",
                                      at(10, 0), SECTORS), (at(19, 0), "kampüs bahçesi"))
        self.assertEqual(_appointment("Akşam kafeye gelir misin?", at(10, 0), SECTORS),
                         (at(19, 0), "kafe"))


# --------------------------------------------------------------------------- 3. nameless

class NamelessServingOfTheMealTest(OwnerRegistry):
    """#3: "Buyur Klaus, afiyet olsun" to a guest waiting for his lunch was never a
    serving: his "yemeğini yiyor" stayed "yemeğini bekliyor"."""

    def test_what_he_came_for_is_served(self):
        isa = isabella("tezgâhın arkasında bekliyor", at(12, 28))
        money.update(isa, OWNERS)
        klaus = seated_klaus(at(12, 20))
        klaus.act_description = "öğle yemeğini bekliyor"
        money.update(klaus, OWNERS)
        self.assertEqual(guest_entry()["came_for"], "öğle yemeği")
        money.served(isa, "Buyur Klaus, afiyet olsun.", KLAUS)
        self.assertEqual(guest_entry()["served"]["what"], "a meal")
        self.assertEqual(klaus.money, 440)
        self.assertEqual(money.unserved(isa, OWNERS), [])

    def test_came_for_nothing_still_bills_nothing(self):
        isa = isabella("tezgâhın arkasında bekliyor", at(12, 28))
        money.update(isa, OWNERS)
        klaus = seated_klaus(at(12, 20))
        money.served(isa, "Buyur Klaus, afiyet olsun.", KLAUS)
        self.assertEqual(klaus.money, 500)
        self.assertIsNone(guest_entry()["served"])


# --------------------------------------------------------------------------- 4. lie-down

class ShortLieDownIsNoNightTest(OwnerRegistry):
    """#4: "yatağına uzanıp gözlerini kapatıyor" for 10 min at 21:30, fatigue 85, was the
    night (dream and day-end compaction), and the real bed at 23:00 compacted again."""

    ACT = "yatağına uzanıp gözlerini kapatıyor"

    def klaus(self, when, fatigue):
        return N(name=KLAUS, curr_time=when, needs_time=when, act_description=self.ACT,
                 act_address="the Ville:Dorm for Oak Hill College:Klaus Mueller's room:bed",
                 temperament={"sleep_hours": [23, 7]}, planned_path=[], on_site=True,
                 needs={"hunger": 30.0, "fatigue": fatigue, "bladder": 10.0},
                 needs_alerted=set())

    def test_ten_minutes_is_a_rest(self):
        s = self.klaus(at(21, 30), 85.0)
        self.assertTrue(needs.is_asleep(s, self.ACT))
        self.assertFalse(needs.is_night_sleep(s, self.ACT, 10))

    def test_the_runs_hour_is_the_night(self):
        s = self.klaus(at(22, 2), 94.0)  # run 18: 58 min
        self.assertTrue(needs.is_night_sleep(s, "yatağına uzanıp gözlerini kapatıyor", 58))
        # Lying resting is no night short of NIGHT_SLEEP_MIN (B29a, hakem-kosu22 #8)
        self.assertFalse(needs.is_night_sleep(s, "yatağına uzanıyor ve dinleniyor", 58))


# --------------------------------------------------------------------------- 5. street

class BackOnTheStreetIsNotSeatedTest(OwnerRegistry):
    """#5: turning back on the street ("kafeye geri dönüyor", not on site) restored the
    visit: the owner saw him "masada oturuyor" while he was outside."""

    def go(self, s, when, act, address, walking):
        s.curr_time, s.act_description, s.act_address = when, act, address
        s.planned_path, s.on_site = ([(1, 1)], False) if walking else ([], True)
        money.update(s, OWNERS)

    def test_on_the_way_back_he_is_not_there_then_he_is(self):
        isa = isabella("tezgâhın arkasında bekliyor", at(11, 30))
        money.update(isa, OWNERS)
        klaus = seated_klaus(at(11, 30))
        money.served(isa, "Buyur Klaus, kahven hazır.", KLAUS)
        self.go(klaus, at(11, 52), "kafeden çıkıp kütüphaneye yürüyor", LIBRARY, True)
        self.go(klaus, at(11, 53), "kafeye geri dönüyor", CAFE, True)
        self.assertIsNone(guest_entry())
        self.go(klaus, at(11, 54), "masasına oturuyor", CAFE, False)
        self.assertEqual(guest_entry()["since"], at(11, 30))
        self.assertEqual(klaus.money, 475)


# --------------------------------------------------------------------------- 6. dinner

class EveningMealIsNoEveningTest(Town):
    """#6: "Akşam yemeği için dokuzda markete gideceğim" at 08:00 was 21:00."""

    def test_the_meal_is_no_day_part(self):
        found = _appointment("Akşam yemeği için dokuzda markete gideceğim", at(8, 0), SECTORS)
        self.assertEqual(found and found[0], at(9, 0))

    def test_the_evening_still_is(self):
        found = _appointment("Akşam dokuzda markete gideceğim", at(8, 0), SECTORS)
        self.assertEqual(found and found[0], at(21, 0))


# --------------------------------------------------------------------------- 7. sefer

class SeferIsNoCatchwordTest(Town):
    """#7: Isabella's "sefer" in 16 lines of run 072553 got the day's catchword brake."""

    def test_sefer_is_filler(self):
        words = [w for w, _ in cs._topic_words(
            "İkinci kahve mi? Bu sefer bardağı masada bırakma, geri getir.", set())]
        self.assertNotIn("sefer", words)
        self.assertIn("kuantum", [w for w, _ in cs._topic_words("Kuantum yine", set())])


# --------------------------------------------------------------------------- 9. cancel

class NoPlanIsNoCancelTest(Town):
    """#9: run 072553 17:57 "pek bir planım yok" cancelled the evening."""

    def test_the_runs_line(self):
        self.assertIsNone(CANCEL_RE.search(
            "Yayın var Klaus, 20:29'a kadar pek bir planım yok. Sen yemeğini bitir."))

    def test_a_cancel_still_is(self):
        for text in ("Bu akşam oyun yok, belki yarın.", "Plan iptal.", "Buluşma yok artık.",
                     "Partiyi iptal ettik."):
            self.assertIsNotNone(CANCEL_RE.search(text), text)


if __name__ == "__main__":
    import unittest
    unittest.main()
