"""Regression tests for the run-11 aliveness review (hakem-kosu11, round B11b): the
day's ledger with servings, kept promises and invitation answers; compaction waits
while a guest sits in the cafe; an agreed meeting is remembered; a question is no
promise and "Yarın geleceğim" accepts; six limbic labels; a plan slot already done
and an evening that was announced. The sentences are the run's own. No real Claude
calls."""

from types import SimpleNamespace as N
from unittest import mock

from persona import emotions, money
from persona.persona import _answer
from persona.prompt_template import claude_structure as cs
from tests.test_persona import T0, make_persona
from tests.test_yasam_davranis import quiet_body
from tests.test_yasam_tur2 import talking
from tests.test_yasam_tur9a import (
    CAFE,
    COUNTER,
    ISA,
    KLAUS,
    MARIA,
    MIN,
    OWNERS,
    MoneyState,
    owner,
    step,
    wallet,
)
from tests.test_yasam_tur9b import VILLE, Fresh, planned


def at(hour, minute=0):
    return T0.replace(hour=hour, minute=minute)


def speaking(name, partner, when, heard="Nasılsın?"):
    """`name` in a talk with `partner`, who has spoken, at `when`."""
    p = make_persona(name)
    p.scratch.curr_time = when
    p.s_mem = N(tree=VILLE)
    talking(p, partner, [[partner, heard, name]])
    return p


# --------------------------------------------------------------------------- 1. ledger

class LedgerTest(MoneyState):
    """#2, #6: servings, gifts and invitation answers are in the day's ledger."""

    def serve_maria(self):
        maria = wallet(MARIA, "masada oturuyor", at=at(11, 30))
        money.update(maria, OWNERS)
        isa = wallet(ISA, "", COUNTER, at=at(11, 37), job={"owns": ["Hobbs Cafe"]})
        money.served(isa, "Buyur Maria, iki americano hazır", MARIA, OWNERS)
        step(maria, "masada americanosunu içiyor", 7)
        isa.curr_time = at(11, 38)
        money.update(isa, OWNERS)
        return isa, maria

    def test_owner_ledger_has_the_serving_and_the_payment(self):
        isa, _ = self.serve_maria()
        ledger = cs.day_ledger(N(scratch=isa))
        line = next((x for x in ledger.splitlines() if "servis ettin" in x), "")
        self.assertIn("11:37 Maria'ya servis ettin", line)
        self.assertIn("americano", line)
        self.assertIn("25 TL ödedi", line)  # americano is a drink (DRINK_PRICE)
        self.assertLessEqual(len(line), 100)

    def test_guest_ledger_has_who_served_her(self):
        _, maria = self.serve_maria()
        self.assertIn("11:37 Isabella sana servis etti", cs.day_ledger(N(scratch=maria)))

    def test_kept_promise_is_in_the_ledger_and_today(self):
        isa = speaking(ISA, MARIA, at(12, 0))
        isa._line("Maria, sana kurabiye getireceğim, fırından yeni çıktı.", [MARIA])
        self.assertEqual(len(isa.scratch.promises), 1)
        isa.scratch.curr_time = at(12, 13)
        isa._keep_promises("Maria'ya kurabiyelerini getiriyor")
        self.assertIn("12:13 Maria'ya verdiğin sözü tuttun", cs.day_ledger(isa))
        today = cs.today_so_far(isa)
        self.assertIn("12:13 Maria'ya verdiğin sözü tuttun", today)
        self.assertIn("tekrar teklif etme", today)

    def test_one_open_promise_per_person(self):
        isa = speaking(ISA, MARIA, at(12, 0))
        isa._line("Sana kurabiye getireceğim.", [MARIA])
        isa.scratch.curr_time = at(12, 5)
        isa._line("Kurabiyeyi hemen getireceğim, söz veriyorum.", [MARIA])
        self.assertEqual(len(isa.scratch.promises), 1)

    def test_invitation_answer_is_in_the_ledger(self):
        isa = speaking(ISA, KLAUS, at(12, 10))
        isa._line("Klaus, yarın 14 Şubat'ta saat beşten yediye kadar kafede parti var. "
                  "Gelmeni çok isterim, düzenli müşterilerim arasında ilk davetim sensin.",
                  [KLAUS])
        isa.scratch.curr_time = at(12, 11)
        isa._hear_social([[KLAUS, "Ben mi ilk davetin? Demek sadık müşteri olmanın bir "
                                  "faydası varmış. Yarın geleceğim, ama sevgililer gününe "
                                  "yakışmayan bir misafir olarak.", ISA]])
        ledger = cs.day_ledger(isa)
        self.assertIn("12:11 Klaus davetine", ledger)
        self.assertIn("kabul etti", ledger)
        self.assertNotIn("henüz cevap vermedi", cs.today_so_far(isa))


# --------------------------------------------------------------------------- 2. compaction

class CompactionWaitsForTheGuestTest(MoneyState):
    """#2: Maria seated at a table (no talk) or the last talk's partner still in the
    room defers the compaction; the ceiling still compacts."""

    def test_guest_in_the_cafe_defers_compaction(self):
        maria = wallet(MARIA, "masada oturuyor", at=T0 - 8 * MIN)
        with mock.patch.object(money, "OWNERS", OWNERS):
            money.update(maria, OWNERS)
            client = cs.UnifiedPersonaClient(owner())
            self.assertFalse(client._compaction_due(cs.COMPACTION_TOKEN_LIMIT + 1000))
            self.assertTrue(client._compaction_due(
                cs.COMPACTION_TOKEN_LIMIT + cs.COMPACTION_DEFER_TOKENS))

    def test_last_talk_partner_in_the_room_defers_compaction(self):
        p = make_persona(ISA)
        p.a_mem = N(seq_chat=[N(object=KLAUS, created=T0,
                                filling=[[KLAUS, "Kahve iyiydi."], [ISA, "Afiyet olsun."]])])
        p._in_room = [KLAUS]
        client = cs.UnifiedPersonaClient(p)
        over = cs.COMPACTION_TOKEN_LIMIT + 1000
        self.assertFalse(client._compaction_due(over))
        p._in_room = []
        self.assertTrue(client._compaction_due(over))

    def test_first_prompt_after_compaction_shows_each_guests_service(self):
        maria = wallet(MARIA, "masada oturuyor", at=at(11, 30))
        money.update(maria, OWNERS)
        isa = owner()
        isa.scratch.curr_time = at(11, 37)
        with mock.patch.object(money, "OWNERS", OWNERS):
            money.served(isa.scratch, "Buyur Maria, iki americano hazır", MARIA, OWNERS)
            step(maria, "masada americanosunu içiyor", 7)
            isa.scratch.curr_time = at(12, 26)
            money.update(isa.scratch, OWNERS)
            text = cs.build_initial_prompt(isa, "Bugün güzel geçti.", [(MARIA, "oturuyor")])
        self.assertIn("Maria: 11:37 americano servis edildi", text)  # tur12b: what
        self.assertIn("ödedi", text)


# --------------------------------------------------------------------------- 3. appointment

KLAUS_LINE = ("Rose and Crown'a bu akşam gitmem. Yemeğimi beşte Hobbs'ta yiyeceğim, "
              "istersen orada entropiyi tartışırız.")
MARIA_LINE = ("Beşte Hobbs'ta mı? Ben de oraya yakın takılırım, entropiyi tost yanında "
              "çözeriz. Tez konusu yok, söz.")


def agreed():
    """15:54: Klaus proposes five at Hobbs, Maria takes it up (both sides hear it)."""
    klaus = speaking(KLAUS, MARIA, at(15, 54))
    maria = speaking(MARIA, KLAUS, at(15, 54))
    klaus._line(KLAUS_LINE, [MARIA])
    maria._hear_social([[KLAUS, KLAUS_LINE, MARIA]])
    maria._line(MARIA_LINE, [KLAUS])
    klaus._hear_social([[MARIA, MARIA_LINE, KLAUS]])
    for p in (klaus, maria):
        p.scratch.chatting_with = None
        p.scratch.chat = []
        cs._town[p.name] = p
    return klaus, maria


class AppointmentTest(Fresh):
    """#4: "beşte Hobbs'ta" taken up is an appointment both remember."""

    def test_agreed_meeting_is_kept_by_both(self):
        klaus, maria = agreed()
        for p, other in ((klaus, MARIA), (maria, KLAUS)):
            got = [(a["at"], a["place"], a["with"]) for a in p.scratch.appointments]
            self.assertEqual(got, [(at(17), "Hobbs Cafe", other)], p.name)

    def test_tomorrow_or_one_sided_is_no_appointment(self):
        isa = speaking(ISA, MARIA, at(12, 30))
        isa._line("Fizik notların kurabiyeden daha mı zor? Yarın beşte gel, en kırmızı "
                  "şapka senin.", [MARIA])
        self.assertFalse(getattr(isa.scratch, "appointments", None))
        klaus = speaking(KLAUS, MARIA, at(15, 54))
        klaus._line(KLAUS_LINE, [MARIA])
        self.assertFalse(getattr(klaus.scratch, "appointments", None))

    def test_reminder_from_half_an_hour_before(self):
        _, maria = agreed()
        maria.scratch.act_address = "the Ville:Dorm for Oak Hill College:Maria's room:desk"
        maria.scratch.curr_time = at(16, 20)
        self.assertNotIn("Randevun", cs.build_step_prompt(maria, [], [], {}))
        maria.scratch.curr_time = at(16, 35)
        text = cs.build_step_prompt(maria, [], [], {})
        self.assertIn("Randevun var: saat 17:00, Hobbs Cafe, Klaus ile", text)

    def test_arriving_without_him_says_so(self):
        klaus, maria = agreed()
        klaus.scratch.act_address = "the Ville:Oak Hill College:library:desk"
        maria.scratch.act_address = CAFE
        maria.scratch.curr_time = at(17, 11)
        self.assertIn("Klaus burada değil (randevu 17:00)",
                      cs.build_step_prompt(maria, [], [], {}))

    def test_crossing_the_partner_on_the_way_is_no_walk_past(self):
        _, maria = agreed()
        s = maria.scratch
        s.curr_time = at(17, 6)
        s.act_description, s.act_address = "Hobbs Cafe'ye yürüyor", CAFE
        s.act_start_time, s.act_duration = at(17, 0), 10
        s.act_path_set, s.planned_path, s.on_site = True, [(2, 1), (3, 1)], False
        walking = ("Hobbs Cafe'ye yürüyor", "the Ville:Hobbs Cafe")
        maria._acknowledged_nearby = {(KLAUS, walking)}  # seen already: no news
        nearby = [(KLAUS, walking, 3)]
        with quiet_body():
            self.assertIsNone(maria._should_skip_llm_call(False, [], nearby, None,
                                                          {MARIA: maria}))
        text = cs.build_step_prompt(maria, [], nearby, {})
        self.assertIn("randevun olan Klaus yanından geçiyor", text)
        self.assertNotIn("By default keep walking", text)


# --------------------------------------------------------------------------- 4. regexes

class PromiseAndAcceptWordsTest(Fresh):
    """#7: a question is never a promise; "Yarın geleceğim" accepts an invitation."""

    def test_a_question_is_no_promise(self):
        isa = speaking(ISA, KLAUS, at(16, 40))
        isa._line("Az sütlü kahven hazır. Sırtına bir yastık da getireyim mi?", [KLAUS])
        self.assertFalse(getattr(isa.scratch, "promises", None))

    def test_coming_is_an_acceptance(self):
        for line in ("Ben mi ilk davetin? Demek sadık müşteri olmanın bir faydası varmış. "
                     "Yarın geleceğim, ama sevgililer gününe yakışmayan bir misafir olarak.",
                     "Beşte orada olurum.", "Maria ile birlikte geleceğiz."):
            self.assertEqual(_answer(line), "kabul etti", line)
        self.assertEqual(_answer("Yarın gelemeyeceğim, kusura bakma."), "reddetti")


# --------------------------------------------------------------------------- 5. labels

class UnmappedLabelsTest(Fresh):
    """Emotional: the six labels of run 11 that limbic had no word for."""

    def test_six_labels_map_to_limbic(self):
        expect = {"teasing": ("joy", "other"), "forgetting": ("guilt", "self"),
                  "dismissal": ("rejection", "other"), "setback": ("disappointment", None),
                  "romance": ("attraction", "other"), "self-doubt": ("worry", "self")}
        for label, (event, agency) in expect.items():
            with mock.patch.object(emotions.cli, "print_warning") as warn:
                out = emotions._english_event({"event": label, "valence": 0.3})
            self.assertEqual(out["event"], event, label)
            self.assertIn(event, emotions.KNOWN_EVENTS, label)
            warn.assert_not_called()
            if agency:
                self.assertEqual(out.get("agency"), agency, label)
        self.assertTrue(emotions._english_event({"event": "setback"}).get("blocked"))


# --------------------------------------------------------------------------- 6. plan slot

ISA_DAY = [["uyuyor", 365], ["evde kahvaltı yapıyor, duş alıp önlüğünü giyiyor", 60],
           ["Hobbs Cafe'ye yürüyüp açılış hazırlığı yapıyor", 59],
           ["Hobbs Cafe tezgâhında müşterilere kahve yapıyor", 299],
           ["tezgâhın arkasında ayakta bir çörek atıştırıyor", 30],
           ["Hobbs Cafe tezgâhında çalışmaya devam ediyor, kasa sayımı yapıyor ve yarınki "
            "parti için balon ve kalp süslerini sipariş ediyor", 388],
           ["kafeyi kapatıp kuzeni Sofia ile telefonda konuşuyor", 60],
           ["evde yarınki kekler için malzeme listesi yapıyor", 119],
           ["yatmadan önce mektuplardan birini okuyor", 60]]


class PlanSlotDoneTest(Fresh):
    """#2, #5: a slot for what was already bought says so; an evening plan is not shown
    for someone who said he is going to bed or who sleeps."""

    def test_balloons_bought_at_eight_forty_seven(self):
        isa = make_persona(ISA)
        s = isa.scratch
        s.f_daily_schedule = [list(x) for x in ISA_DAY]
        s.curr_time = at(13, 20)
        s.purchases = [(at(8, 47), "Harvey Oak Supply Store",
                        "Harvey Oak Supply Store'da balon ve kırmızı kalp süslerini satın alıyor")]
        line = next(x for x in cs._format_remaining_schedule(s).splitlines() if "balon" in x)
        self.assertIn("zaten aldın, saat 08:47", line)
        later = next(x for x in cs._format_remaining_schedule(s).splitlines()
                     if "kekler" in x)
        self.assertNotIn("zaten aldın", later)

    def evening(self):
        klaus = planned(KLAUS, [("Hobbs Cafe'de akşam yemeği yiyor", 120),
                                ("odasında tezin taslağını yeniden yazıyor", 120)])
        isa = make_persona(ISA)
        for p in (klaus, isa):
            cs._town[p.name] = p
        return klaus, isa

    def test_going_to_bed_hides_the_evening_plan(self):
        klaus, isa = self.evening()
        talking(klaus, ISA, [[ISA, "Kahven nasıldı?", KLAUS]])
        klaus.scratch.curr_time = at(17, 2)
        klaus._line("Kahve iyiydi, teşekkürler. Şimdi yurda gidip yatağa uzanacağım, yoksa "
                    "tezi değil kendimi bitireceğim.", [ISA])
        klaus.scratch.curr_time = isa.scratch.curr_time = at(17, 10)
        text = "\n".join(cs._evening_lines(isa))
        self.assertNotIn("tezin taslağını", text)
        self.assertIn("yatağa uzanacağım", text)

    def test_sleeping_hides_the_evening_plan(self):
        klaus, isa = self.evening()
        klaus.scratch.act_description = "yatağında uyuyor"
        klaus.scratch.curr_time = isa.scratch.curr_time = at(17, 10)
        self.assertNotIn("tezin taslağını", "\n".join(cs._evening_lines(isa)))
