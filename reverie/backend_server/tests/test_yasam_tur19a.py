"""Regression tests for inceleme-b18 (#1-#5, #7): the evening ask after a morning invite,
the money header, open evening slots that name someone or are a plain dinner, a stream
set-up, told-topic stems and order, and "hazır ederim" as a promise. No real Claude calls."""

import types
from unittest import mock

from persona import money
from persona.prompt_template import claude_structure as cs
from tests.test_yasam_tur9b import at
from tests.test_yasam_tur14b import COUNTER, Town, resident
from tests.test_yasam_tur18b import ISA, KLAUS, MARIA, maria_evening

MORNING = "Klaus, bugün saat 16:00'da Hobbs Cafe'de kahve içmeye gelir misin?"
EVENING = "Klaus, akşam oyun oynamaya gelir misin?"
OFFER = "Akşam planında"  # the open-evening offer (open_evening)


# --------------------------------------------------------------------------- 1. evening ask

class EveningAskAfterMorningInviteTest(Town):
    """#1: a second invite today counts from its own time, not the morning's."""

    def test_the_evening_ask_is_asked(self):
        maria, _ = maria_evening(at(11, 14))
        with mock.patch("persona.persona.cli"):
            maria._note_own_line(MORNING, KLAUS)
        self.assertEqual(maria.scratch.invites[KLAUS]["at"], at(11, 14))
        maria.scratch.invites[KLAUS].update(answer="kabul etti", heard=1)
        maria.scratch.curr_time = at(19, 5)
        with mock.patch("persona.persona.cli"):
            maria._note_own_line(EVENING, KLAUS)
        inv = maria.scratch.invites[KLAUS]
        self.assertEqual((inv["at"], inv["answer"], inv["heard"]), (at(19, 5), None, 0))
        start = at(20, 29)
        self.assertTrue(cs._asked_for(maria.scratch, KLAUS, at(19, 10), start))
        maria.scratch.curr_time = at(19, 10)
        lines = cs._unasked_plan_lines(maria)
        self.assertFalse([x for x in lines if OFFER in x], lines)

    def test_the_evening_invite_heard_counts_from_its_time(self):
        _, klaus = maria_evening(at(11, 14))
        klaus._hear_social([[MARIA, MORNING, KLAUS]])
        klaus.scratch.invited_by[MARIA]["reply"] = "Olur"
        klaus.scratch.curr_time = at(19, 5)
        klaus._hear_social([[MARIA, EVENING, KLAUS]])
        inv = klaus.scratch.invited_by[MARIA]
        self.assertEqual((inv["at"], inv["line"], inv["reply"]), (at(19, 5), EVENING, None))


# --------------------------------------------------------------------------- 2. money header

class MoneyHeaderTest(Town):
    """#2: the figures stay private, talk about money does not."""

    def test_figures_private_talk_free(self):
        isa = resident(ISA, COUNTER, at(11, 20))
        text = cs.build_step_prompt(isa, [], [], {})
        line = next(x for x in text.splitlines() if x.startswith("YOUR MONEY"))
        self.assertIn("never quote a price, a total or what someone paid", line)
        self.assertIn("the till settles itself", line)
        self.assertNotIn("not something to say", line)


# --------------------------------------------------------------------------- 3. open evening

class OpenEveningTest(Town):
    """#3: a slot naming someone else, or a plain dinner, is no evening to share."""

    def offers(self, task):
        maria, _ = maria_evening(at(19, 10))
        maria.scratch.f_daily_schedule[10][0] = task
        return [x for x in cs._unasked_plan_lines(maria) if OFFER in x]

    def test_a_slot_with_someone_else(self):
        for task in ("yurtta Sofia ile film gecesi", "Sofia'yla film izliyor",
                     "Lena’yle oyun oynuyor", "Ayşe'le sohbet ediyor"):
            self.assertEqual(self.offers(task), [], task)

    def test_a_plain_dinner(self):
        self.assertEqual(self.offers("akşam yemeği yemek"), [])
        self.assertEqual(self.offers("yurtta akşam yemeği yiyor"), [])

    def test_the_game_evening_still_offered(self):
        offers = self.offers("yurtta oyun oynayıp chat ile şakalaşıyor")
        self.assertEqual(len(offers), 1)
        self.assertIn("istersen Klaus'a da sor", offers[0])  # was "Klaus'a de sor"


# --------------------------------------------------------------------------- 4. stream set-up

class StreamSetUpTest(Town):
    """#4: setting up the stream is not the stream."""

    def test_set_up_is_not_live(self):
        for action in ("yayın ayarlarını yapıyor", "yayın kurulumunu yapıyor",
                       "yayın hazırlığını yapıyor"):
            self.assertIsNone(money.STREAMING_RE.search(action), action)

    def test_live_still_live(self):
        for action in ("odasında oyun yayını yapıyor", "yayının ikinci bölümünü yapıyor"):
            self.assertIsNotNone(money.STREAMING_RE.search(action), action)


# --------------------------------------------------------------------------- 5. told topics

def scratch(goals, when):
    return types.SimpleNamespace(curr_time=when, daily_req=list(goals))


class ToldStemsTest(Town):
    """#5: a topic needs the goal word's first six letters; a line's topics keep order."""

    def test_five_letter_collisions(self):
        s = scratch(["makalenin giriş paragrafını yazmak",
                     "Maria ile kaynaşma fırsatı bulmak"], at(10, 0))
        cs.note_told(s, "Maria, girişte bekliyorum, kaynak suyu alır mısın?", [MARIA])
        self.assertEqual((s.told or {}).get("to", {}).get(MARIA, {}), {})

    def test_goal_word_still_told(self):
        s = scratch(["makalenin giriş paragrafını yazmak"], at(10, 0))
        cs.note_told(s, "Maria, makalemin paragrafını bitirdim.", [MARIA])
        self.assertEqual(sorted(w for _, w, *_ in s.told["to"][MARIA].values()),
                         ["makalemin", "paragrafını"])

    def test_scratch_without_name(self):
        s = scratch(["Sevgililer Günü partisi için girlandlar asmak"], at(10, 0))
        cs.note_told(s, "Maria, partisi için girlandlar hazır.", [MARIA])  # no AttributeError
        self.assertIn(MARIA, s.told["to"])

    def test_three_topics_of_one_line_none_dropped(self):
        isa = resident(ISA, COUNTER, at(10, 0))
        isa.scratch.daily_req = ["Sevgililer partisi için girlandlar ve hamurlar hazırlamak"]
        cs.note_told(isa.scratch, "Maria, partisi için girlandlar asıldı, hamurlar mayalandı.",
                     [MARIA])
        lines = cs._told_lines(isa, [MARIA])
        self.assertEqual(len(lines), 1, lines)
        for word in ('"partisi"', '"girlandlar"', '"hamurlar"'):
            self.assertIn(word, lines[0])
        self.assertLess(lines[0].index("partisi"), lines[0].index("girlandlar"))

    def test_newest_first(self):
        isa = resident(ISA, COUNTER, at(9, 0))
        isa.scratch.daily_req = ["Sevgililer partisi için girlandlar ve hamurlar hazırlamak"]
        cs.note_told(isa.scratch, "Maria, partisi yarın.", [MARIA])
        isa.scratch.curr_time = at(10, 0)
        cs.note_told(isa.scratch, "Maria, girlandlar geldi.", [MARIA])
        isa.scratch.curr_time = at(11, 0)
        cs.note_told(isa.scratch, "Maria, hamurlar mayalandı.", [MARIA])
        lines = cs._told_lines(isa, [MARIA])
        self.assertIn('"hamurlar" (11:00)', lines[0])
        self.assertIn('"girlandlar" (10:00)', lines[0])
        self.assertNotIn("partisi", lines[0])


# --------------------------------------------------------------------------- 7. hazır ederim

class AoristIsAPromiseTest(Town):
    """#7: "hazır ederim" / "hazırlarım" promise a coffee, they do not hand one over."""

    def test_not_served(self):
        for line in ("Tamam Klaus, Maria gelirse ona da bir kahve hazır ederim",
                     "Tamam Klaus, Maria gelirse ona da bir kahve hazırlarım"):
            for handing in (False, True):
                self.assertEqual(money._serving(line, handing=handing), [], (line, handing))

    def test_handover_still_served(self):
        self.assertTrue(money._serving("Buyur Klaus, kahven hazır", handing=True))
