"""Regression tests for the review of 5d85a66 (feelings, talk tempo, walk + relief,
ledger, wage gate). No real Claude calls."""

import datetime
import json
import os
import shutil
import tempfile
from unittest import mock

import reverie
from persona import emotions, money
from persona.prompt_template import claude_structure as cs
from persona.prompt_template.claude_structure import (
    ActionDecision,
    SocialDecision,
    StepResponse,
)
from tests.test_emotions_money_needs import FreshMinds
from tests.test_persona import T0, Grid, make_persona
from tests.test_yasam_davranis import quiet_body
from tests.test_yasam_tur2 import server_with, talking
from tests.test_yasam_tur3 import wallet
from tests.test_yasam_tur5 import at_coffee_machine, item, pinned_pair, walker

ISA, MARIA, KLAUS = "Isabella Rodriguez", "Maria Lopez", "Klaus Mueller"
MIN = datetime.timedelta(minutes=1)
SEC = datetime.timedelta(seconds=1)


def sync(server, at):
    server.curr_time = at
    for p in server.personas.values():
        p.scratch.curr_time = at
    with mock.patch.object(reverie.cli, "print_info"):
        server._synchronize_conversations()


# --------------------------------------------------------------------------- 1. wage gate

class StreamIsWorkTest(FreshMinds):
    """#1: "bilgisayarın" is not "ayar": Maria's stream is paid, the walk to it is not."""

    def test_stream_start_is_paid_and_walk_is_not(self):
        job = {"words": ["yayın"], "wage_per_hour": 60}
        for act, paid in (("bilgisayarın başına oturup Twitch yayınına başlıyor", True),
                          ("yayına gitmek için yürüyor", False),
                          ("yayın ayarlarını kontrol ediyor", False)):
            s = wallet(MARIA, act, address="the Ville:Dorm:room", job=job)
            money.update(s, {})
            s.curr_time = T0 + 60 * MIN
            money.update(s, {})
            self.assertEqual(round(s.money) > 500, paid, act)


# --------------------------------------------------------------------------- 2, 5. goodbye

class GoodbyeIsHeardTest(FreshMinds):
    """#2: the other one hears the goodbye and may answer; #5: the leaver stops talking."""

    def goodbye(self):
        server, group, klaus, maria = pinned_pair()
        with mock.patch("persona.persona.cli"):
            klaus._process_continuing_social(
                SocialDecision(True, MARIA, "Görüşürüz Maria, iyi çalışmalar!"),
                [(MARIA, ("is", "x"), 1)], server.personas)
        self.assertTrue(klaus._leaving_talk)
        sync(server, T0 + 10 * SEC)
        return server, group, klaus, maria

    def test_other_one_hears_the_goodbye_and_can_answer(self):
        server, group, klaus, maria = self.goodbye()
        self.assertIsNone(klaus.scratch.chatting_with)
        self.assertIn(group.id, server.active_conversations, "closed before Maria heard it")
        self.assertEqual(maria.scratch.chatting_with, KLAUS)
        self.assertFalse(any("turned to something else" in n
                             for n in getattr(maria, "_notes", None) or []))
        maria.scratch.curr_time = T0 + 20 * SEC
        self.assertTrue(maria._has_unheard_dialogue([(KLAUS, ("is", "x"), 1)], server.personas))
        with mock.patch("persona.persona.cli"):
            maria._process_continuing_social(SocialDecision(True, KLAUS, "Güle güle Klaus!"),
                                             [(KLAUS, ("is", "x"), 1)], server.personas)
        sync(server, T0 + 20 * SEC)
        self.assertNotIn(group.id, server.active_conversations)
        self.assertIsNone(klaus.scratch.chatting_with, "the leaver was pulled back in")
        self.assertIsNone(klaus.scratch.conversation_group_id)
        filling = maria.a_mem.add_chat.call_args.kwargs["filling"]
        self.assertEqual([line[1] for line in filling][-2:],
                         ["Görüşürüz Maria, iyi çalışmalar!", "Güle güle Klaus!"])

    def test_silent_listener_is_told_they_said_goodbye(self):
        server, group, klaus, maria = self.goodbye()
        sync(server, T0 + 20 * SEC)
        self.assertNotIn(group.id, server.active_conversations)
        self.assertIsNone(maria.scratch.chatting_with)
        self.assertTrue(any("they said goodbye" in n for n in maria._notes), maria._notes)

    def test_goodbye_ends_the_talk_action(self):
        server, group, klaus, maria = pinned_pair()
        s = klaus.scratch
        s.act_description, s.act_start_time, s.act_duration = "Maria ile sohbet ediyor", \
            T0 - 10 * MIN, 20
        klaus._chat_action = s.act_start_time
        with mock.patch("persona.persona.cli"):
            klaus._process_continuing_social(SocialDecision(True, MARIA, "Görüşürüz Maria!"),
                                             [(MARIA, ("is", "x"), 1)], server.personas)
        sync(server, T0)
        self.assertEqual(s.act_duration, 10, "still 'talking' alone after the goodbye")


# --------------------------------------------------------------------------- 3. greeting

class GreetingIsNotGoodbyeTest(FreshMinds):
    """#3: "İyi günler Klaus, hoş geldin!" in an Isabella-Maria talk greets Klaus."""

    def test_greeting_a_newcomer_is_not_a_goodbye(self):
        isa = make_persona(ISA)
        talking(isa, MARIA, [[MARIA, "Kahven çok güzel"], [ISA, "Teşekkürler!"]])
        isa._line("İyi günler Klaus, hoş geldin!", [KLAUS])
        self.assertFalse(getattr(isa, "_leaving_talk", False))
        isa._line("Görüşürüz Maria!", [MARIA])
        self.assertTrue(isa._leaving_talk)


# --------------------------------------------------------------------------- 4. waiting

class WaitCheckTest(FreshMinds):
    """#4: someone nearby beats the wait check, and the check is said once per action."""

    def waiter(self):
        p = make_persona(ISA)
        s = p.scratch
        s.act_description, s.act_address = "tezgâhın arkasında müşteri bekliyor", "w:cafe:kitchen"
        s.act_start_time, s.act_duration = T0, 60
        s.curr_time = T0 + 25 * MIN
        return p

    def test_customer_shows_the_nearby_block(self):
        p = self.waiter()
        text = cs.build_step_prompt(p, [], [(MARIA, ("is", "entering"), 2)], {})
        self.assertNotIn("You have been waiting", text)
        self.assertIn("Someone is nearby", text)

    def test_wait_check_once_per_action(self):
        p = self.waiter()
        self.assertIn("You have been waiting", cs.build_step_prompt(p, [], [], {}))
        p.scratch.curr_time += MIN
        self.assertNotIn("You have been waiting", cs.build_step_prompt(p, [], [], {}))


# --------------------------------------------------------------------------- 6. relief hold

class SleepKeepsItsLengthTest(FreshMinds):
    """#6: a walk to bed keeps the LLM's length; only bladder and hunger are held."""

    def skip(self, p):
        with quiet_body():
            return p._should_skip_llm_call(False, [], [], Grid({(8, 1), (8, 2)}), {p.name: p})

    def test_nap_stays_a_nap(self):
        p = at_coffee_machine("odasına gidip biraz uyuyor")
        p.scratch.needs["fatigue"] = 50.0
        self.skip(p)
        self.assertEqual(p.scratch.act_duration, 15)
        self.assertIsNone(getattr(p.scratch, "relief_hold", None))

    def test_night_sleep_keeps_its_hours(self):
        p = at_coffee_machine("odasına gidip uyuyor")
        p.scratch.act_duration = 540
        p.scratch.needs["fatigue"] = 70.0
        self.skip(p)
        self.assertEqual(p.scratch.act_duration, 540)

    def test_meal_hold_lasts_as_long_as_the_hunger(self):
        # Not cut to the action's 15 min since tur9a #6 (a relief cut short)
        p = at_coffee_machine("kafeye gidip öğle yemeği yiyor")
        p.scratch.needs["hunger"] = 90.0  # 27 min to eat it away
        self.skip(p)
        self.assertEqual(p.scratch.act_duration, 27)


# --------------------------------------------------------------------------- 7. feelings

class TargetlessFeelingsTest(FreshMinds):
    """#7: two different worries without a target are two feelings."""

    def test_different_targetless_worries_both_count(self):
        p = make_persona(ISA)
        m = emotions.mind(p)
        with mock.patch.object(m, "feel", wraps=m.feel) as fed:
            emotions.feel(p, [item(summary="kafe bomboş")])
            p.scratch.curr_time += 10 * MIN
            emotions.feel(p, [item(summary="kira ödemesi yaklaşıyor")])
            self.assertEqual(fed.call_count, 2)
            p.scratch.curr_time += 10 * MIN
            emotions.feel(p, [item(summary="kira ödemesi yaklaşıyor")])
            self.assertEqual(fed.call_count, 2, "same words within the hour")


# --------------------------------------------------------------------------- 8. approach

class ApproachNeedsTheNameTest(FreshMinds):
    """#8: the name must govern the 'goes to' word."""

    def act(self, description):
        isa, klaus = make_persona(ISA, (1, 1)), make_persona(KLAUS, (6, 1))
        act = ActionDecision(description, 5, "cafe", "kitchen", "", "🙂", (ISA, "is", "x"))
        with mock.patch("persona.persona.cli"):
            isa._process_step_response(StepResponse(action=act), Grid(set()),
                                       {ISA: isa, KLAUS: klaus}, [(KLAUS, ("is", "eating"), 5)])
        return getattr(isa, "_approaching", None)

    def test_waving_then_own_table_is_not_an_approach(self):
        self.assertIsNone(self.act("Klaus'a el sallayıp kendi masasına oturuyor"))

    def test_going_to_his_table_is_an_approach(self):
        self.assertEqual(self.act("Klaus'un masasına gidip makalesini soruyor"), KLAUS)


# --------------------------------------------------------------------------- 9. walking

class WalkDefaultOnlyForPeopleTest(FreshMinds):
    """#9: an urgent need or a visitor's message is no 'keep walking' moment."""

    def test_urgent_need_mid_walk_is_not_told_to_keep_walking(self):
        p, _ = walker()
        p.scratch.on_site = False
        with quiet_body(), mock.patch("persona.persona.needs.urgent", return_value=True):
            self.assertIsNone(p._should_skip_llm_call(False, [], [], Grid(set()), {p.name: p}))
        self.assertNotIn("keep walking", cs.build_step_prompt(p, [], [], {}))

    def test_visitor_message_mid_walk_is_not_told_to_keep_walking(self):
        p, _ = walker()
        p.scratch.on_site = False
        p.scratch.player_inbox = [("Ziyaretçi", "Merhaba")]
        with quiet_body():
            self.assertIsNone(p._should_skip_llm_call(False, [], [], Grid(set()), {p.name: p}))
        self.assertFalse(p._was_walking)


# --------------------------------------------------------------------------- 10. mood

class MoodAfterSleepTest(FreshMinds):
    """#10: an evening mood is not asked about first thing in the morning."""

    def test_sleep_restarts_the_mood_clock(self):
        p = make_persona(KLAUS)
        s = p.scratch
        s.curr_time, s.act_description = datetime.datetime(2023, 2, 13, 20), "kitap okuyor"
        emotions._note_mood(p, "glum")
        s.curr_time, s.act_description = datetime.datetime(2023, 2, 13, 23), "yatakta uyuyor"
        emotions._note_mood(p, "glum")
        s.curr_time = datetime.datetime(2023, 2, 14, 6, 55)
        emotions._note_mood(p, "glum")
        s.curr_time, s.act_description = datetime.datetime(2023, 2, 14, 7, 10), "kahvaltı yapıyor"
        emotions._note_mood(p, "glum")
        self.assertIsNone(emotions._unexplained_mood(p))

    def test_new_day_restarts_the_mood_clock(self):
        p = make_persona(KLAUS)
        s = p.scratch
        s.act_description = "makale yazıyor"
        s.curr_time = datetime.datetime(2023, 2, 13, 23)
        emotions._note_mood(p, "glum")
        s.curr_time = datetime.datetime(2023, 2, 14, 0, 30)
        emotions._note_mood(p, "glum")
        s.curr_time = datetime.datetime(2023, 2, 14, 1, 30)
        self.assertIsNone(emotions._unexplained_mood(p))


# --------------------------------------------------------------------------- 11. tempo

class NoGroupCapTest(FreshMinds):
    """#11: LINE_GAP alone paces a group; there is no group-wide hush."""

    def test_busy_group_does_not_hush_someone_whose_gap_is_over(self):
        people = [make_persona(n, (1 + k, 1)) for k, n in enumerate((ISA, MARIA, KLAUS))]
        for p in people:
            talking(p, ISA if p.name != ISA else MARIA, [])
        server = server_with(*people)
        group = reverie.ConversationGroup(participants={ISA, MARIA, KLAUS}, started_at=T0)
        server.active_conversations = {group.id: group}
        for p in people:
            p.scratch.conversation_group_id = group.id
        speakers = (ISA, MARIA, KLAUS)
        for k in range(6):
            group.add_line(speakers[k % 3], f"satır {k}", T0 + 10 * k * SEC)
        sync(server, T0 + 50 * SEC)
        isa = server.personas[ISA]  # Klaus said the last line, Isabella's turn
        isa._last_spoke_at = T0 + 30 * SEC  # 20 s ago: LINE_GAP is over
        self.assertTrue(isa._has_unheard_dialogue([], {}))
        self.assertFalse(hasattr(reverie, "GROUP_LINES_PER_MIN"))


# --------------------------------------------------------------------------- 12. open talks

class OpenTalksAreStoredTest(FreshMinds):
    """#12: talks still open when the run is saved reach conversations.jsonl, once."""

    def setUp(self):
        super().setUp()
        self.root = tempfile.mkdtemp(prefix="tur6_conv_")
        self.addCleanup(shutil.rmtree, self.root, True)

    def records(self):
        path = f"{self.root}/runs/sim/conversations.jsonl"
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as f:
            return [json.loads(x) for x in f]

    def test_save_writes_open_talks_without_duplicates(self):
        server, group, klaus, maria = pinned_pair()
        server.sim_code, server.fork_sim_code, server.step = "sim", "base", 3
        server.start_time, server.sec_per_step = T0, 10
        server.maze.maze_name = "grid"
        for sub in ("runs/sim", "sim/reverie"):
            os.makedirs(f"{self.root}/{sub}")
        for p in (klaus, maria):
            p.save = mock.Mock()
        with mock.patch.object(reverie, "fs_storage_runs", f"{self.root}/runs"), \
                mock.patch.object(reverie, "fs_storage", self.root), \
                mock.patch.object(reverie.cli, "print_info"):
            server._save_unlocked()
            server._save_unlocked()  # nothing new: nothing written again
            self.assertEqual(len(self.records()), 1)
            self.assertEqual(len(self.records()[0]["lines"]), 2)
            group.add_line(MARIA, "Kahve ister misin?", T0 + MIN, KLAUS)
            for p in (klaus, maria):
                p.scratch.chat = [list(x) for x in group.chat]
                p.scratch.chatting_end_time = T0 + MIN
            maria.scratch.curr_tile = server.personas_tile[MARIA] = (7, 1)
            maria.scratch.planned_path = [(8, 1)]  # on her way: not side by side (tur9a #5)
            sync(server, T0 + 10 * MIN)  # silence ends it
        recs = self.records()
        self.assertNotIn(group.id, server.active_conversations)
        self.assertEqual(len(recs), 2)
        self.assertEqual([ln["text"] for ln in recs[1]["lines"]], ["Kahve ister misin?"])
        texts = [ln["text"] for r in recs for ln in r["lines"]]
        self.assertEqual(len(texts), len(set(texts)), "a line was written twice")
