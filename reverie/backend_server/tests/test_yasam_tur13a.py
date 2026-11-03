"""Regression tests for the Fable review of B12 (inceleme-b12 #1-#6, #8): a sip while
waiting billed as a meal, bare chewing stems, a capitalised "İkide" crashing the step,
day-part appointments without a meeting, a generic -rsa/-rse condition, the
compaction ceiling per call, and "X senin" as a handover. No real Claude calls."""

from unittest import mock

from persona import money, needs
from persona.persona import _appointment, _condition, _condition_keys
from persona.prompt_template import claude_structure as cs
from tests.test_persona import T0
from tests.test_yasam_tur9a import KLAUS, MARIA, MIN, OWNERS, MoneyState, owner, wallet
from tests.test_yasam_tur9b import Fresh
from tests.test_yasam_tur12b import KLAUS_IF, MARIA_ASK, at, speaking


# --------------------------------------------------------------------------- 1, 2. eating

class SipWhileWaitingTest(Fresh):
    """#1: a sip while waiting for (or thinking of) a meal is a drink, not the meal."""

    def test_sipping_while_waiting_is_a_drink(self):
        for act in ("kahvesini yudumlayarak sandviçini bekliyor",
                    "kahve içip akşam yemeğini bekliyor",
                    "çayını yudumlayıp yemeği düşünüyor",
                    "kahvesini içerek Isabella'nın tostu getirmesini izliyor"):
            self.assertEqual(needs.hunger_kind(act), "drink", act)

    def test_making_and_eating_is_still_a_meal(self):
        self.assertEqual(needs.hunger_kind("tost hazırlıyor, ayakta yiyor"), "meal")


class ChewingStemsTest(Fresh):
    """#2: lokma/ısır/kaşıkl/çiğn only as eating verbs."""

    def test_not_eating(self):
        for act in ("sabahtan beri bir lokma yemedi, çalışmaya devam ediyor",
                    "bir lokma bile yemeden makaleye dalıyor",
                    "kaşıkları yıkıyor",
                    "ısırgan çayı demliyor",
                    "kedi ısırdı diye düşünüyor",
                    "çiğnenmiş sakızı atıyor"):
            self.assertNotEqual(needs.hunger_kind(act), "meal", act)
            self.assertIsNone(needs.hunger_kind(act), act)

    def test_eating(self):
        for act, kind in (("kekten bir lokma alıyor", "snack"),  # cake is a snack (tur12a)
                          ("tostunu ısırıyor", "meal"),
                          ("çorbasını kaşıkla yemeye başlıyor", "meal"),
                          ("çorbasını kaşıklıyor", "meal")):
            self.assertEqual(needs.hunger_kind(act), kind, act)


# --------------------------------------------------------------------------- 3. "İkide"

class CapitalTurkishHourTest(Fresh):
    """#3: "İkide" lowercases to "i̇ki" (i + U+0307): KeyError killed the step."""

    def test_capital_i_hour_does_not_raise(self):
        try:
            _appointment("İkide kafede ol", at(10, 0), ["Hobbs Cafe"])
        except KeyError as e:  # pragma: no cover - the failure being tested
            self.fail(f"KeyError {e!r}")

    def test_capital_i_hour_is_a_two_o_clock_offer(self):
        self.assertEqual(_appointment("İkide kafede buluşalım mı", at(10, 0)), (at(14, 0), "kafe"))
        self.assertEqual(_appointment("İki buçukta kafede buluşalım mı", at(10, 0)),
                         (at(14, 30), "kafe"))

    def test_heard_capital_i_hour_is_an_offer(self):
        klaus = speaking(KLAUS, MARIA, at(10, 0))
        klaus._hear_social([[MARIA, "İkide kafede buluşalım mı?", KLAUS]])
        offer = (getattr(klaus.scratch, "appointment_offers", None) or {}).get(MARIA)
        self.assertIsNotNone(offer)
        self.assertEqual(offer["at"], at(14, 0))

    def test_capital_i_day_part_does_not_raise(self):
        self.assertEqual(_appointment("Öğleyin kafede buluşalım mı?", at(10, 0)),
                         (at(12, 30), "kafe"))
        self.assertEqual(_appointment("ÖĞLEYİN kafede buluşalım mı?", at(10, 0)),
                         (at(12, 30), "kafe"))


# --------------------------------------------------------------------------- 4. day part

class DayPartNeedsAMeetingTest(Fresh):
    """#4: a day part and a place is a meeting only with a meeting verb; "dün" is past."""

    PLANS = ("Akşam kütüphanede ders çalışacağım",
             "Bu akşam markete gitmem lazım",
             "Akşam yurtta yayın yapacağım",
             "Akşamki parti için kafede hazırlık yapıyorum",
             "Dün akşam kafede güzeldi",
             "Tamam, akşam kütüphanede çalışırım")

    def test_own_plans_are_no_appointment(self):
        for text in self.PLANS:
            self.assertIsNone(_appointment(text, at(16, 0)), text)

    def test_own_plan_and_a_tamam_files_nothing(self):
        for text in self.PLANS:
            klaus = speaking(KLAUS, MARIA, at(16, 0))
            klaus._line(text, [MARIA])
            klaus.scratch.curr_time = at(16, 2)
            klaus._hear_social([[MARIA, "Tamam", KLAUS]])
            self.assertFalse(getattr(klaus.scratch, "appointments", None), text)

    def test_invitation_and_olur_is_an_appointment(self):
        maria, klaus = speaking(MARIA, KLAUS, at(16, 31)), speaking(KLAUS, MARIA, at(16, 31))
        maria._line(MARIA_ASK, [KLAUS])
        klaus._hear_social([[MARIA, MARIA_ASK, KLAUS]])
        for p in (maria, klaus):
            p.scratch.curr_time = at(16, 32)
        klaus._line("Olur.", [MARIA])
        maria._hear_social([[KLAUS, "Olur.", MARIA]])
        for p in (klaus, maria):
            appts = getattr(p.scratch, "appointments", None) or []
            self.assertEqual([(a["at"], a["place"]) for a in appts],
                             [(at(19, 0), "kampüs bahçesi")], p.name)


# --------------------------------------------------------------------------- 5. condition

class ConditionOnlyBeforeAfterTest(Fresh):
    """#5: -rsa/-rse alone is no condition; verbs are no condition keys."""

    def test_rsa_alone_is_no_condition(self):
        self.assertIsNone(_condition("Tamam, olursa haber verirsin"))
        self.assertIsNone(_condition("Tamam, çorbamı bitirirsem gelirim."))

    def test_verbs_are_no_condition_keys(self):
        keys = _condition_keys("Tamam, çorbamı bitirirsem gelirim.", (KLAUS, MARIA))
        self.assertFalse(keys & {"geli", "biti"}, keys)

    def test_the_runs_condition_still_counts(self):
        text = "Akşam Lena'yı arayacağım, ondan önce bitirirsek olur"
        self.assertTrue(_condition(text))
        self.assertEqual(_condition_keys(_condition(text), (KLAUS, MARIA)), {"lena"})
        self.assertIn("Lena", _condition(KLAUS_IF))


# --------------------------------------------------------------------------- 6. ceiling

class CompactionCeilingPerCallTest(MoneyState):
    """#6: company defers only up to MAX - 20K - next prompt - reply."""

    def client_with_guest(self, prompt_chars=None):
        maria = wallet(MARIA, "masada oturuyor", at=T0 - 8 * MIN)
        money.update(maria, OWNERS)
        client = cs.UnifiedPersonaClient(owner())
        usage = {"context_tokens": 0}
        if prompt_chars is not None:
            usage["prompt_chars"] = prompt_chars
        patcher = mock.patch.dict(cs._persona_usage, {client.persona_name: usage}, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        return client

    def test_small_prompt_defers_to_its_ceiling(self):
        with mock.patch.object(money, "OWNERS", OWNERS):
            client = self.client_with_guest(8_000)  # ~2K tokens: ceiling 174K
            self.assertFalse(client._compaction_due(173_000))
            self.assertTrue(client._compaction_due(175_000))

    def test_large_prompt_leaves_no_room(self):
        with mock.patch.object(money, "OWNERS", OWNERS):
            client = self.client_with_guest(60_000)  # ~15K tokens: ceiling 161K
            self.assertTrue(client._compaction_due(162_000))

    def test_unknown_prompt_size_uses_a_default(self):
        with mock.patch.object(money, "OWNERS", OWNERS):
            client = self.client_with_guest()
            self.assertFalse(client._compaction_due(cs.COMPACTION_TOKEN_LIMIT + 1000))
            self.assertTrue(client._compaction_due(cs.MAX_CONTEXT_TOKENS - 20_000))

    def test_walking_still_compacts(self):
        with mock.patch.object(money, "OWNERS", OWNERS):
            client = self.client_with_guest(8_000)
            client.persona.scratch.planned_path = [(1, 1)]
            self.assertTrue(client._compaction_due(cs.COMPACTION_TOKEN_LIMIT + 1000))


# --------------------------------------------------------------------------- 8. handover

class HandoverTest(Fresh):
    """#8: "X senin" is a handover only as "bu/işte/al ... senin"."""

    def test_cake_baking_for_you_is_no_serving(self):
        self.assertEqual(money._serving("Kek senin için pişti Maria"), [])

    def test_this_coffee_is_yours_is_a_serving(self):
        self.assertTrue(money._serving("Bu kahve senin, bir de sıcak kurabiyeden tat."))
        self.assertTrue(money._serving("Bu kahve senin."))
