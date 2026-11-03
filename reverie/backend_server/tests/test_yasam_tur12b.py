"""Regression tests for run 13 (hakem-kosu13 #2, #3, #4, #7; inceleme-b11 #4, #5, #7b,
#8, #11), round B12b: leaving a three-person talk froze Klaus 7 minutes over 44 calls;
compactions inside scenes; an hour-less, conditional "olur" lost; talked-over lines
lost and the owner's service monologue; arrival after an interrupted walk; the
new-day sleep flag. The sentences are the run's own. No real Claude calls."""

import asyncio
import contextlib
import io
from types import SimpleNamespace as N
from unittest import mock

import reverie
from persona import money, needs
from persona.persona import _appointment
from persona.prompt_template import claude_structure as cs
from persona.prompt_template.claude_structure import (
    ActionDecision,
    SocialDecision,
    StepResponse,
)
from tests.test_persona import T0, make_persona
from tests.test_yasam_davranis import quiet_body
from tests.test_yasam_tur2 import server_with, talking
from tests.test_yasam_tur7 import sync
from tests.test_yasam_tur9a import (
    CAFE,
    COUNTER,
    ISA,
    KLAUS,
    MARIA,
    MIN,
    OWNERS,
    SEC,
    MoneyState,
    Ville,
    owner,
    step,
    wallet,
)
from tests.test_yasam_tur9b import VILLE, Fresh
from tests.test_yasam_tur11a import first_move, sleeper

DORM = "the Ville:Dorm:common room"


def at(hour, minute=0):
    return T0.replace(hour=hour, minute=minute)


def counting_client(p, response=None):
    """p.unified_client whose step() counts the calls; returns the counter."""
    calls = []

    async def step(**kwargs):
        calls.append(kwargs)
        return response or StepResponse(continuing=True)

    p.unified_client = N(step=step, compact_for_sleep=mock.AsyncMock())
    return calls


def mover(p, nearby):
    p.perceive = lambda maze: []
    p._build_perception_strings = lambda maze, nodes: []
    p._get_nearby_personas = lambda maze, personas, tiles: list(nearby)
    p._build_accessible_locations = lambda maze: ({}, [], {}, {})
    p._acknowledged_nearby = {(n, a) for n, a, *_ in nearby}


def move(p, maze, personas, now):
    p.scratch.curr_time = now
    with quiet_body(), mock.patch("persona.persona.emotions.feel"), \
            mock.patch("persona.persona.cli"):
        return asyncio.run(p.move(maze, personas, {}, p.scratch.curr_tile, now))


# --------------------------------------------------------------------------- A. freeze

SCENE = [[KLAUS, "Kek güzelmiş, teşekkürler.", ISA], [MARIA, "Değil mi? Isabella harika.", KLAUS],
         [ISA, "Afiyet olsun Klaus, bir dilim daha?", KLAUS]]
SITTING = ("is", "sitting")


class LeavingTheTalkTest(Fresh):
    """#2: Klaus left the cafe talk at 17:06 and was asked 44 times in 7 minutes about
    lines of the talk he had left (his chat was cleared; theirs still named him)."""

    def scene(self):
        maze = Ville()
        isa, maria = make_persona(ISA, (0, 0)), make_persona(MARIA, (2, 1))
        klaus = make_persona(KLAUS, (14, 1))  # out of the door, in the next room
        for p, partner in ((isa, MARIA), (maria, ISA)):
            talking(p, partner, SCENE)
        group = reverie.ConversationGroup(participants={ISA, MARIA, KLAUS}, started_at=T0)
        group.merge_lines([tuple(x) for x in SCENE], T0)
        k = klaus.scratch
        k.act_description, k.act_address = "kütüphaneye doğru yola çıkıyor", DORM
        k.act_start_time, k.act_duration = T0, 30
        k.planned_path = [(15 + i % 5, 1) for i in range(14)]
        k.act_path_set = True
        klaus.a_mem = mock.Mock()
        klaus._left_conversation = (MARIA, [list(x) for x in SCENE])
        server = server_with(isa, maria, klaus)
        server.maze = maze
        server.active_conversations = {group.id: group}
        for p in (isa, maria, klaus):
            p.scratch.conversation_group_id = group.id
        sync(server, T0)  # Klaus is out of range: he leaves the group
        return server, maze, group, isa, maria, klaus

    def test_after_leaving_ten_steps_cost_at_most_one_call(self):
        server, maze, group, isa, maria, klaus = self.scene()
        self.assertNotIn(KLAUS, group.participants)
        nearby = [(ISA, SITTING, 3), (MARIA, SITTING, 3)]
        mover(klaus, nearby)
        calls = counting_client(klaus)
        for k in range(10):
            now = T0 + (k + 1) * 10 * SEC
            if k == 3:  # the talk he left goes on without him
                line = [MARIA, "Isabella, bir kahve daha alabilir miyim?", ISA]
                group.add_line(*line[:2], now, ISA)
                for p in (isa, maria):
                    p.scratch.chat.append(list(line))
            tile = move(klaus, maze, server.personas, now)[0]
            klaus.scratch.curr_tile = tile
        self.assertLessEqual(len(calls), 1)
        self.assertTrue(klaus.scratch.planned_path or klaus.scratch.curr_tile != (14, 1))

    def test_same_lines_are_asked_about_at_most_twice(self):
        isa, klaus = make_persona(ISA, (0, 0)), make_persona(KLAUS, (2, 1))
        talking(isa, KLAUS, [[ISA, "Klaus, kek ister misin?", KLAUS]])
        k = klaus.scratch
        k.act_description, k.act_address = "masada kitap okuyor", CAFE
        k.act_start_time, k.act_duration = T0, 60
        nearby = [(ISA, SITTING, 2)]
        mover(klaus, nearby)
        calls = counting_client(klaus)
        for n in range(4):
            move(klaus, Ville(), {ISA: isa, KLAUS: klaus}, T0 + (n + 1) * 30 * SEC)
        self.assertLessEqual(len(calls), 2)

    def test_every_call_leaves_one_log_line(self):
        p = make_persona(KLAUS)
        client = cs.UnifiedPersonaClient(p)
        act = ActionDecision("kütüphaneye doğru yola çıkıyor", 15, "Oak Hill College",
                             "library", "", "🚶", (KLAUS, "is", "walking"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(cs, "DEBUG_VERBOSITY", 1), \
                mock.patch.dict(cs._last_printed_action, clear=True):
            client._print_step_result(StepResponse(action=act))
            client._print_step_result(StepResponse(action=act))
            client._print_step_result(StepResponse(continuing=True))
            client._print_step_result(StepResponse(continuing=True))
        lines = [x for x in out.getvalue().splitlines() if KLAUS in x]
        self.assertEqual(len(lines), 4, out.getvalue())


# --------------------------------------------------------------------------- B. compaction

LIMIT = cs.COMPACTION_TOKEN_LIMIT


class CompactionInScenesTest(MoneyState):
    """#3 / inceleme #8: company defers up to MAX_CONTEXT-20K; walking, the toilet or
    a guest served long ago does not; after it each guest's state is spelled out."""

    def test_unserved_guest_defers_past_the_old_margin(self):
        maria = wallet(MARIA, "masada oturuyor", at=T0 - 8 * MIN)
        # tur13a: the ceiling is per call now (MAX - 20K - next prompt - reply, ~173.5K)
        with mock.patch.object(money, "OWNERS", OWNERS), \
                mock.patch.dict(cs._persona_usage, clear=True):
            money.update(maria, OWNERS)
            client = cs.UnifiedPersonaClient(owner())
            self.assertFalse(client._compaction_due(LIMIT + 12_500))
            self.assertTrue(client._compaction_due(cs.MAX_CONTEXT_TOKENS - 20_000))

    def test_talk_partner_in_the_room_defers_after_a_quiet_spell(self):
        p = make_persona(KLAUS)
        p.scratch.chatting_with = MARIA
        p.scratch.conversation_group_id = "g"
        p._in_room = [MARIA]
        p._last_line_at = T0 - 10 * MIN
        client = cs.UnifiedPersonaClient(p)
        self.assertFalse(client._compaction_due(LIMIT + 1000))
        p._in_room = []
        self.assertTrue(client._compaction_due(LIMIT + 1000))

    def test_walking_or_the_toilet_compacts_despite_company(self):
        seated = wallet(MARIA, "masada oturuyor", at=T0 - 8 * MIN)
        with mock.patch.object(money, "OWNERS", OWNERS):
            money.update(seated, OWNERS)
            isa = owner()
            client = cs.UnifiedPersonaClient(isa)
            isa.scratch.planned_path = [(1, 1)]
            self.assertTrue(client._compaction_due(LIMIT + 1000))
            isa.scratch.planned_path = []
            isa.scratch.act_description = "kafenin banyosunda ihtiyacını gideriyor"
            self.assertTrue(client._compaction_due(LIMIT + 1000))

    def test_guest_served_long_ago_does_not_defer(self):
        maria = wallet(MARIA, "masada oturuyor", at=at(11, 30))
        money.update(maria, OWNERS)
        with mock.patch.object(money, "OWNERS", OWNERS):
            isa = owner()
            isa.scratch.curr_time = at(11, 37)
            money.served(isa.scratch, "Buyur Maria, iki americano hazır", MARIA, OWNERS)
            isa.scratch.curr_time = at(13, 0)
            client = cs.UnifiedPersonaClient(isa)
            self.assertTrue(client._compaction_due(LIMIT + 1000))

    def test_first_prompt_after_says_served_eating_nothing_to_bring(self):
        klaus = wallet(KLAUS, "masada oturuyor", at=at(16, 20))
        money.update(klaus, OWNERS)
        with mock.patch.object(money, "OWNERS", OWNERS):
            isa = owner()
            isa.scratch.curr_time = at(16, 26)
            money.served(isa.scratch, "Klaus, sıcak çorban geldi, afiyet olsun.", KLAUS, OWNERS)
            step(klaus, "masada çorbasını yiyor", 7)
            isa.scratch.curr_time = at(16, 31)
            text = cs.build_initial_prompt(isa, "Bugün güzel geçti.", [(KLAUS, "oturuyor")])
        self.assertIn("Klaus: 16:26 çorba servis edildi, şu an yiyor, getirecek bir şey yok",
                      text)


# --------------------------------------------------------------------------- C. appointments

MARIA_ASK = ("Klaus, akşam kampüs bahçesinde biraz vakit geçirir misin? Sana bir şey "
             "söylemem gerekiyor, fizik kadar basit olmayabilir.")
KLAUS_IF = "Ne hakkında? Akşam Lena'yı arayacağım, ondan önce bitirirsek olur."
LENA_CALL = "Hobbs Cafe'de oturup kız kardeşi Lena'yı telefonda arıyor"
MARIA_ROOM = "the Ville:Dorm for Oak Hill College:Maria Lopez's room:bed"


def speaking(name, partner, when):
    p = make_persona(name)
    p.scratch.curr_time = when
    p.s_mem = N(tree=VILLE)
    talking(p, partner, [[partner, "Nasılsın?", name]])
    return p


def asked_out():
    """16:31 Maria asks Klaus out for the evening; 16:32 Klaus: yes, on a condition."""
    maria, klaus = speaking(MARIA, KLAUS, at(16, 31)), speaking(KLAUS, MARIA, at(16, 31))
    maria._line(MARIA_ASK, [KLAUS])
    klaus._hear_social([[MARIA, MARIA_ASK, KLAUS]])
    for p in (maria, klaus):
        p.scratch.curr_time = at(16, 32)
    klaus._line(KLAUS_IF, [MARIA])
    maria._hear_social([[KLAUS, KLAUS_IF, MARIA]])
    for p in (klaus, maria):
        p.scratch.chatting_with, p.scratch.chat = None, []
        cs._town[p.name] = p
    return klaus, maria


class HourlessConditionalMeetingTest(Fresh):
    """#4 / inceleme #5, #11: day part + place is a meeting; "olur" after a condition
    is a pending one; it survives compaction and "your condition is met" comes."""

    def test_evening_and_campus_garden_is_an_appointment(self):
        self.assertEqual(_appointment("Akşam kampüs bahçesinde buluşalım mı?", at(16, 31)),
                         (at(19, 0), "kampüs bahçesi"))
        self.assertEqual(_appointment("Öğlen kafede buluşalım mı?", at(10, 0)),
                         (at(12, 30), "kafe"))
        self.assertEqual(_appointment("Sabah kütüphanede çalışalım mı?", at(7, 0)),
                         (at(9, 0), "kütüphane"))
        self.assertEqual(_appointment("Saat ikide kafede buluşalım.", at(10, 0)),
                         (at(14, 0), "kafe"))

    def test_false_hours_and_person_sectors_are_no_appointment(self):
        sectors = ["Hobbs Cafe", "Isabella Rodriguez's apartment", "Johnson Park"]
        for text, now in (("Anahtar onda kaldı, kafede bırakırım, tamam.", at(16, 0)),
                          ("Ben de ikide bir kütüphaneye uğruyorum, olur.", at(12, 0)),
                          ("Dörtte birini kafede okudum, tamam.", at(12, 0)),
                          ("Isabella'ya beşte uğrarım.", at(12, 0))):
            self.assertIsNone(_appointment(text, now, sectors), text)

    def test_conditional_yes_is_a_pending_appointment_for_both(self):
        klaus, maria = asked_out()
        for p in (klaus, maria):
            appts = getattr(p.scratch, "appointments", None) or []
            self.assertEqual(len(appts), 1, p.name)
            a = appts[0]
            self.assertEqual((a["at"], a["place"]), (at(19, 0), "kampüs bahçesi"))
            self.assertIn("Lena", a.get("condition") or "")
        self.assertEqual(klaus.scratch.appointments[0]["with"], MARIA)

    def test_ledger_line_survives_compaction(self):
        klaus, _ = asked_out()
        text = cs.build_initial_prompt(klaus, "Bugün makale yazdım.")
        line = next((x for x in text.splitlines() if "buluşmayı istedi" in x), "")
        self.assertIn("Maria akşam kampüs bahçesinde buluşmayı istedi", line)
        self.assertIn("Lena", line)

    def test_condition_met_prompts_where_she_is(self):
        klaus, maria = asked_out()
        maria.scratch.act_address = MARIA_ROOM
        k = klaus.scratch
        k.curr_time = k.act_start_time = at(18, 12)
        k.act_description = LENA_CALL
        klaus._check_conditions()
        self.assertFalse(any("Koşulun tamam" in x for x in cs._appointment_lines(klaus)))
        k.curr_time = k.act_start_time = at(18, 20)
        k.act_description = "masada çayını içip notlarına bakıyor"
        klaus._check_conditions()
        text = "\n".join(cs._appointment_lines(klaus))
        self.assertIn("Koşulun tamam", text)
        self.assertIn("Maria şu an yurtta", text)

    def test_evening_lines_name_the_agreement(self):
        klaus, _ = asked_out()
        klaus.scratch.curr_time = at(17, 0)
        text = "\n".join(cs._evening_lines(klaus))
        self.assertIn("Maria", text)
        self.assertIn("kampüs bahçesi", text)

    def test_stale_offers_are_purged_for_everyone(self):
        klaus, _ = asked_out()
        klaus.scratch.appointment_offers = {
            MARIA: {"at": at(19, 0), "place": "kafe", "by": MARIA, "made": at(16, 31)}}
        klaus.scratch.curr_time = at(16, 50)
        klaus._note_appointment("Tamam, görüşürüz.", KLAUS, ISA)
        self.assertNotIn(MARIA, klaus.scratch.appointment_offers)


# --------------------------------------------------------------------------- D. lines

def three():
    people = [make_persona(n, (1 + k, 1)) for k, n in enumerate((ISA, MARIA, KLAUS))]
    for p in people:
        talking(p, ISA if p.name != ISA else MARIA, [])
    server = server_with(*people)
    group = reverie.ConversationGroup(participants={ISA, MARIA, KLAUS}, started_at=T0)
    server.active_conversations = {group.id: group}
    for p in people:
        p.scratch.conversation_group_id = group.id
    return server, group, people


class LostLinesAndMonologueTest(MoneyState):
    """#7: a talked-over line is said a step later; no offers for 20 min after serving,
    one non-service nudge; a leaver gets one goodbye; a walk-up re-paths once."""

    def test_talked_over_line_is_said_next_step(self):
        server, group, (isa, maria, klaus) = three()
        isa.scratch.chat.append([ISA, "Kekin geliyor Maria.", MARIA])
        maria.scratch.chat.append([MARIA, "Klaus, fizik sorusu sorabilir miyim?", KLAUS])
        sync(server, T0)
        said = [e[1] for e in group.chat]
        self.assertEqual(said, ["Kekin geliyor Maria."])
        sync(server, T0 + 10 * SEC)
        said = [e[1] for e in group.chat]
        self.assertIn("Klaus, fizik sorusu sorabilir miyim?", said)

    def owner_prompt(self, isa):
        with mock.patch.object(money, "OWNERS", OWNERS), \
                mock.patch.object(cs, "_get_recent_memories", return_value=""):
            return cs.build_step_prompt(isa, [], [(KLAUS, SITTING, 6)], {})

    def test_no_offer_lines_for_twenty_minutes_after_serving(self):
        klaus = wallet(KLAUS, "Hobbs Cafe'de akşam yemeği için masaya oturuyor")
        money.update(klaus, OWNERS)
        money.ordered(klaus, "Bir americano alabilir miyim?", ISA, OWNERS)
        money.served(wallet(ISA, "", COUNTER), "Buyur Klaus, americano'n hazır.", KLAUS, OWNERS)
        isa = owner()
        isa._in_room = [KLAUS]
        isa.scratch.curr_time = T0 + 5 * MIN
        first = self.owner_prompt(isa)
        self.assertNotIn("yalnız kahve", first)
        self.assertIn("servis dışında bir şey de söyleyebilirsin", first)
        self.assertNotIn("servis dışında", self.owner_prompt(isa))
        isa.scratch.curr_time = T0 + 21 * MIN
        self.assertIn("yalnız kahve", self.owner_prompt(isa))

    def test_leaver_says_goodbye_before_walking(self):
        maze = Ville()
        klaus, maria = make_persona(KLAUS, (5, 1)), make_persona(MARIA, (6, 1))
        chat = [[MARIA, "Lena'ya şans dilerim.", KLAUS]]
        talking(klaus, MARIA, chat)
        talking(maria, KLAUS, chat)
        klaus.scratch.conversation_group_id = "g"
        personas = {KLAUS: klaus, MARIA: maria}
        leave = ActionDecision("yurda doğru yola çıkıyor", 15, "Dorm", "common room", "", "🚶",
                               (KLAUS, "is", "walking"))
        with mock.patch("persona.persona.cli"):
            tile, _, _ = klaus._process_step_response(StepResponse(action=leave), maze,
                                                      personas, [(MARIA, SITTING, 1)])
        self.assertEqual(tuple(tile), (5, 1))  # not yet
        self.assertEqual(klaus.scratch.chatting_with, MARIA)
        self.assertTrue(any("vedalaş" in n for n in klaus._notes))
        mover(klaus, [(MARIA, SITTING, 1)])
        bye = StepResponse(continuing=True, social=SocialDecision(
            False, MARIA, "Görüşürüz Maria, akşam haber veririm."))
        calls = counting_client(klaus, bye)
        move(klaus, maze, personas, T0 + 10 * SEC)
        self.assertEqual(len(calls), 1)
        self.assertTrue(klaus._leaving_talk)
        self.assertEqual(klaus.scratch.chat[-1][1], "Görüşürüz Maria, akşam haber veririm.")

    def test_walk_up_out_of_earshot_repaths_once(self):
        maze = Ville()
        klaus, maria = make_persona(KLAUS, (5, 1)), make_persona(MARIA, (16, 1))
        personas = {KLAUS: klaus, MARIA: maria}
        klaus._approaching = MARIA
        klaus.scratch.planned_path = []
        nearby = [(MARIA, SITTING, 11)]
        self.assertFalse(klaus._approach_is_over(personas, nearby, maze))
        self.assertTrue(klaus.scratch.planned_path)
        klaus.scratch.planned_path = []
        self.assertTrue(klaus._approach_is_over(personas, nearby, maze))
        self.assertIn("not within earshot", klaus._arrival_context)


# --------------------------------------------------------------------------- E. arrival

class ArrivalAfterInterruptionTest(Fresh):
    """inceleme #4: a walk interrupted mid-way and resumed is still announced on arrival."""

    def test_resumed_walk_is_announced_again(self):
        maze = Ville()
        klaus = make_persona(KLAUS, (16, 1))
        s = klaus.scratch
        s.act_description, s.act_address = "Hobbs Cafe'ye yürüyor", "the Ville:Hobbs Cafe:cafe"
        s.act_start_time, s.act_duration = T0, 15
        s.planned_path, s.act_path_set = [], False
        self.assertTrue(klaus._walk_is_over(maze))  # stopped mid-way: "could not get"
        self.assertIn("could not get", klaus._arrival_context)
        klaus._resume_path_to_destination(maze, {KLAUS: klaus}, "🚶", s.act_description,
                                          s.act_address)
        self.assertTrue(s.planned_path)
        s.curr_tile, s.planned_path = tuple(s.planned_path[-1]), []
        self.assertTrue(klaus._walk_is_over(maze))
        self.assertTrue(klaus._arrival_context.startswith("You have arrived"))


# --------------------------------------------------------------------------- F. sleep

class NewDaySleepFlagTest(Fresh):
    """inceleme #7: the new-day sleep step reports no step call; a full bladder alone
    does not wake a sleeper before the wake-up hour."""

    def test_sleep_on_reports_no_llm_call(self):
        p, step_call = sleeper()
        *_, had_call = first_move(p)
        step_call.assert_not_awaited()
        self.assertFalse(had_call)

    def test_bladder_alone_keeps_sleeping(self):
        p, step_call = sleeper(bladder=95.0)
        first_move(p)
        step_call.assert_not_awaited()
        self.assertTrue(needs.is_asleep(p.scratch))
