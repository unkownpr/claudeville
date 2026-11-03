"""Regression tests for the run-14 review (hakem-kosu14, top-8 #3, #4, #7, #8; "reach 90"
#1, #3, #5): a planned evening with someone nobody asked, compactions on transition steps,
the third person dropped from a talk, and two people sitting mute side by side.
No real Claude calls."""

import datetime
from types import SimpleNamespace as N
from unittest import mock

import reverie
from persona import money
from persona.persona import _goes_to
from persona.prompt_template import claude_structure as cs
from persona.prompt_template.claude_structure import ActionDecision, SocialDecision
from tests.test_persona import T0, make_persona
from tests.test_yasam_tur2 import server_with, talking
from tests.test_yasam_tur7 import sync
from tests.test_yasam_tur9a import CAFE, COUNTER, MIN, OWNERS, MoneyState, Ville, owner, wallet
from tests.test_yasam_tur9b import VILLE, Fresh, at

ISA, MARIA, KLAUS = "Isabella Rodriguez", "Maria Lopez", "Klaus Mueller"
LIMIT = cs.COMPACTION_TOKEN_LIMIT
SEC = datetime.timedelta(seconds=1)
DORM_ROOM = "the Ville:Dorm for Oak Hill College:Klaus Mueller's room:desk"
MARIA_ROOM = "the Ville:Dorm for Oak Hill College:Maria Lopez's room:desk"
LIBRARY = "the Ville:Oak Hill College:library:library table"
TOILET = "the Ville:Hobbs Cafe:cafe bathroom:toilet"
# Run 14: Maria's plan, 17:45-19:45 "Klaus ve arkadaşlarıyla oyun gecesi"
GAME_NIGHT = "Klaus ve arkadaşlarıyla oyun gecesi"
MARIA_PLAN = [["uyuyor", 480], ["kütüphanede ders çalışıyor", 585], [GAME_NIGHT, 120],
              ["uyuyor", 255]]
MARIA_ASKS = "Klaus, bu akşam oyun gecesine gelir misin?"
KLAUS_YES = "Olur, gelirim!"


class Town(Fresh, MoneyState):
    def setUp(self):
        super().setUp()
        if hasattr(cs, "_compacted_at"):  # red run: missing before the fix
            patcher = mock.patch.dict(cs._compacted_at, clear=True)
            patcher.start()
            self.addCleanup(patcher.stop)


def resident(name, address, when, tile=(1, 1)):
    p = make_persona(name, tile)
    s = p.scratch
    s.curr_time, s.act_address = when, address
    s.act_description, s.act_start_time, s.act_duration = "masada ders çalışıyor", when, 60
    s.living_area = "the Ville:Dorm for Oak Hill College:" + f"{name}'s room"
    p.s_mem = N(tree=VILLE)
    cs._town[name] = p
    return p


def maria_with_plan(when):
    maria = resident(MARIA, MARIA_ROOM, when)
    maria.scratch.f_daily_schedule = [list(x) for x in MARIA_PLAN]
    return maria


# --------------------------------------------------------------------------- A. handshake

class UnaskedInvitationTest(Town):
    """#3, #8, reach-90 #1: a plan slot naming a resident is an unasked invitation."""

    def test_slot_naming_klaus_is_on_her_mind_as_unasked(self):
        maria = maria_with_plan(at(16, 0))
        resident(KLAUS, LIBRARY, at(16, 0))
        lines = cs._unasked_plan_lines(maria)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("oyun gecesi", lines[0])
        self.assertIn("17:45", lines[0])
        self.assertIn("Klaus'a henüz sormadın", lines[0])

    def test_klaus_in_the_building_is_named_where_he_is(self):
        maria = maria_with_plan(at(17, 0))
        resident(KLAUS, DORM_ROOM, at(17, 0))
        maria._in_building = [KLAUS]
        line = cs._unasked_plan_lines(maria)[0]
        self.assertIn("Klaus şu an yurtta, odasında", line)

    def test_klaus_in_sight_is_named_next_to_her(self):
        maria = maria_with_plan(at(17, 59))
        resident(KLAUS, DORM_ROOM, at(17, 59))
        maria._in_sight = [KLAUS]
        self.assertIn("Klaus şu an yanında", cs._unasked_plan_lines(maria)[0])

    def test_shown_in_the_step_prompt(self):
        maria = maria_with_plan(at(16, 0))
        resident(KLAUS, LIBRARY, at(16, 0))
        text = cs.build_step_prompt(maria, [], [], {})
        self.assertIn("ON YOUR MIND", text)
        self.assertIn("Klaus'a henüz sormadın", text)

    def test_asking_makes_an_appointment_on_both_sides(self):
        maria = maria_with_plan(at(16, 0))
        klaus = resident(KLAUS, LIBRARY, at(16, 0))
        talking(maria, KLAUS, [[KLAUS, "Selam Maria.", MARIA]])
        talking(klaus, MARIA, [[KLAUS, "Selam Maria.", MARIA]])
        maria._line(MARIA_ASKS, [KLAUS])
        klaus._hear_social([[MARIA, MARIA_ASKS, KLAUS]])
        klaus._line(KLAUS_YES, [MARIA])
        maria._hear_social([[KLAUS, KLAUS_YES, MARIA]])
        for p, other in ((maria, KLAUS), (klaus, MARIA)):
            apps = getattr(p.scratch, "appointments", None) or []
            self.assertEqual([a["with"] for a in apps], [other], p.name)
            self.assertEqual(apps[0]["at"], at(17, 45), p.name)
        self.assertEqual(cs._unasked_plan_lines(maria), [])
        # Klaus's own plan has nothing: the appointment shows in his prompt at the hour
        klaus.scratch.curr_time = at(17, 30)
        self.assertTrue(any("Maria" in x and "17:45" in x
                            for x in cs._appointment_lines(klaus)))

    def test_an_unrelated_question_is_no_offer(self):
        maria = maria_with_plan(at(10, 0))
        klaus = resident(KLAUS, LIBRARY, at(10, 0))
        talking(maria, KLAUS, [[KLAUS, "Selam Maria.", MARIA]])
        maria._line("Kahve içer misin?", [KLAUS])
        klaus._hear_social([[MARIA, "Kahve içer misin?", KLAUS]])
        self.assertFalse(getattr(maria.scratch, "appointment_offers", None))

    def test_walk_over_to_klaus_in_the_building(self):
        maria = maria_with_plan(at(17, 0))
        maria.scratch.curr_tile = (14, 0)
        klaus = resident(KLAUS, "the Ville:Dorm:common room", at(17, 0), tile=(19, 3))
        maria._in_building = [KLAUS]
        personas = {MARIA: maria, KLAUS: klaus}
        desc = "Klaus'un odasına gidip oyun gecesini soruyor"
        self.assertFalse(_goes_to(KLAUS, desc))
        self.assertEqual(maria._named_nearby(desc, [], personas), KLAUS)

    def test_unasked_partner_passing_stops_the_walk_once(self):
        maria = maria_with_plan(at(17, 59))
        resident(KLAUS, DORM_ROOM, at(17, 59))
        nearby = [(KLAUS, ("is", "walking"), 3)]
        self.assertEqual(maria._unasked_passing_by(nearby), KLAUS)
        self.assertIsNone(maria._unasked_passing_by(nearby))


# --------------------------------------------------------------------------- B. compaction

def client_for(p, prompt_chars=8_000):
    client = cs.UnifiedPersonaClient(p)
    patcher = mock.patch.dict(cs._persona_usage, {
        client.persona_name: {"context_tokens": 0, "prompt_chars": prompt_chars}})
    patcher.start()
    return client, patcher


class CompactionOnTransitionsTest(Town):
    """#4, reach-90 #5: no compaction on the toilet inside a scene, the exit step or the
    arrival; the ledger keeps orders; the ceiling still compacts."""

    def client(self, p):
        client, patcher = client_for(p)
        self.addCleanup(patcher.stop)
        return client

    def maria_in_toilet(self, last_line_min, isa_address=COUNTER):
        now = at(16, 56)
        maria = resident(MARIA, TOILET, now)
        maria.scratch.act_description = "kafenin banyosunda ihtiyacını gideriyor"
        maria._away_talk = (ISA, [[ISA, "Akşam yemeğin de burada mı?", MARIA]])
        maria._last_line_at = now - last_line_min * MIN
        resident(ISA, isa_address, now)
        return maria

    def test_toilet_inside_a_live_scene_is_not_between_places(self):
        client = self.client(self.maria_in_toilet(2))
        self.assertFalse(client._compaction_due(LIMIT + 1000))

    def test_toilet_after_the_scene_went_quiet_compacts(self):
        client = self.client(self.maria_in_toilet(6))
        self.assertTrue(client._compaction_due(LIMIT + 1000))

    def test_toilet_with_the_partner_elsewhere_compacts(self):
        client = self.client(self.maria_in_toilet(2, isa_address=LIBRARY))
        self.assertTrue(client._compaction_due(LIMIT + 1000))

    def test_ceiling_compacts_in_the_toilet_scene(self):
        client = self.client(self.maria_in_toilet(2))
        self.assertTrue(client._compaction_due(cs.MAX_CONTEXT_TOKENS - 20_000))

    def test_not_on_the_exit_step_but_on_the_first_step_alone(self):
        guest = wallet(KLAUS, "masada oturuyor", at=T0 - 8 * MIN)
        with mock.patch.object(money, "OWNERS", OWNERS):
            money.update(guest, OWNERS)
            isa = owner()
            client = self.client(isa)
            self.assertFalse(client._compaction_due(LIMIT + 1000))
            money._guests.clear()  # 17:48 Klaus walks out: his guest entry is gone
            isa._in_room = []
            isa._in_sight = [KLAUS]
            isa.scratch.curr_time = T0 + 10 * SEC
            self.assertFalse(client._compaction_due(LIMIT + 1000), "the exit step")
            isa.scratch.curr_time += 10 * SEC
            self.assertFalse(client._compaction_due(LIMIT + 1000), "Klaus still in sight")
            isa._in_sight = []
            isa.scratch.curr_time += 10 * SEC
            self.assertTrue(client._compaction_due(LIMIT + 1000))

    def test_not_on_the_arrival_step(self):
        now = at(17, 59)
        klaus = resident(KLAUS, "the Ville:Dorm:common room", now)
        klaus.scratch.act_description = "yurda yürüyor"  # the walk's own action
        klaus._walked_at = now
        klaus._in_sight = [MARIA]
        client = self.client(klaus)
        self.assertFalse(client._compaction_due(LIMIT + 1000))
        self.assertTrue(client._compaction_due(cs.MAX_CONTEXT_TOKENS - 20_000))
        klaus._in_sight = []
        self.assertTrue(client._compaction_due(LIMIT + 1000), "arrived alone")

    def test_both_sides_of_a_scene_not_within_the_hour(self):
        now = at(17, 0)
        isa = resident(ISA, COUNTER, now)
        isa.a_mem = N(seq_chat=[N(object=MARIA, created=now - 30 * MIN,
                                  filling=[[MARIA, "Sütsüz latte lütfen."], [ISA, "Hemen."]])])
        getattr(cs, "_compacted_at", {})[MARIA] = now - 20 * MIN
        client = self.client(isa)
        self.assertFalse(client._compaction_due(LIMIT + 1000))
        self.assertTrue(client._compaction_due(cs.MAX_CONTEXT_TOKENS - 20_000))
        getattr(cs, "_compacted_at", {})[MARIA] = now - 70 * MIN
        self.assertTrue(client._compaction_due(LIMIT + 1000))

    def test_ledger_keeps_the_regular_order(self):
        with mock.patch.object(money, "OWNERS", OWNERS):
            maria = resident(MARIA, CAFE, at(9, 52))
            maria.scratch.money, maria.scratch.money_time = 500.0, at(9, 50)
            maria.scratch.on_site = True
            maria.scratch.act_description = "masada oturuyor"
            money.update(maria.scratch, OWNERS)
            isa = resident(ISA, COUNTER, at(9, 52))
            talking(maria, ISA, [[ISA, "Ne alırsın Maria?", MARIA]])
            maria._line("Sütsüz latte alabilir miyim?", [ISA])
            for p in (maria, isa):
                p.scratch.curr_time = at(16, 57)
            self.assertIn("Sütsüz latte", cs.day_ledger(isa))
            self.assertIn("Sütsüz latte", cs.day_ledger(maria))


# --------------------------------------------------------------------------- C. third person

def three_at_the_cafe():
    maze = Ville()
    isa = make_persona(ISA, (1, 1))
    maria = make_persona(MARIA, (3, 1))
    klaus = make_persona(KLAUS, (6, 1))
    chat = [[ISA, "Siz ikiniz birbirinizi fizik kitabı gibi okuyun.", MARIA],
            [MARIA, "Klaus, kuantum demişken...", KLAUS],
            [KLAUS, "Evet, beşte konuşalım.", MARIA]]
    for p in (isa, maria, klaus):
        talking(p, MARIA if p is not maria else KLAUS, chat)
        p.scratch.chatting_end_time = T0 + MIN
    server = server_with(isa, maria, klaus)
    server.maze = maze
    group = reverie.ConversationGroup(participants={ISA, MARIA, KLAUS}, started_at=T0)
    group.merge_lines(chat, T0)
    server.active_conversations = {group.id: group}
    for p in (isa, maria, klaus):
        p.scratch.conversation_group_id = group.id
    return server, group, isa, maria, klaus


class ThirdPersonTest(Town):
    """#7, reach-90 #3: a member walking to the counter does not end the talk."""

    def test_walker_does_not_end_the_seated_pair(self):
        server, group, isa, maria, klaus = three_at_the_cafe()
        isa.scratch.planned_path = [(0, 0)]  # 17:21 Isabella walks to the counter
        self.assertTrue(server._side_by_side(group))
        sync(server, T0 + 4 * MIN)
        self.assertIn(group.id, server.active_conversations)
        self.assertTrue(getattr(maria, "_nudge_talk", False))
        self.assertTrue(getattr(klaus, "_nudge_talk", False))
        self.assertFalse(getattr(isa, "_nudge_talk", False), "the walker is no sitter")

    def test_leaver_out_of_the_room_shrinks_the_group(self):
        server, group, isa, maria, klaus = three_at_the_cafe()
        isa.scratch.curr_tile = server.personas_tile[ISA] = (16, 1)  # out of the cafe
        isa.scratch.planned_path = [(17, 1)]
        sync(server, T0 + 4 * MIN)  # silent past CONVERSATION_SILENCE
        self.assertIn(group.id, server.active_conversations)
        self.assertNotIn(ISA, group.participants)
        self.assertEqual(group.participants, {MARIA, KLAUS})

    def test_farewell_to_everyone_of_the_recent_talk(self):
        maze = Ville()
        klaus = make_persona(KLAUS, (6, 1))
        klaus.scratch.act_address = CAFE
        klaus.a_mem = N(seq_chat=[N(object=MARIA, created=T0 - 20 * MIN,
                                    filling=[[ISA, "Kek nasıl?"], [MARIA, "Harika."],
                                             [KLAUS, "Bakarım."]])])
        leave = ActionDecision("kafeden çıkıp yurda dönüyor", 10, "Dorm", "common room", "",
                               "🚶", (KLAUS, "walk", "dorm"))
        self.assertTrue(klaus._farewell_slot(None, None, SocialDecision(), False, leave,
                                             "the Ville:Dorm:common room:", maze, {ISA, MARIA}))
        note = klaus._notes[-1]
        self.assertIn("Isabella", note)
        self.assertIn("Maria", note)

    def test_guest_leaving_the_owners_place_says_goodbye(self):
        maze = Ville()
        klaus = make_persona(KLAUS, (6, 1))
        klaus.scratch.act_address = CAFE
        leave = ActionDecision("kafeden çıkıp yurda dönüyor", 10, "Dorm", "common room", "",
                               "🚶", (KLAUS, "walk", "dorm"))
        with mock.patch.object(money, "OWNERS", OWNERS):
            self.assertTrue(klaus._farewell_slot(None, None, SocialDecision(), False, leave,
                                                 "the Ville:Dorm:common room:", maze, {ISA}))
        self.assertIn("Isabella", klaus._notes[-1])

    def test_farewell_from_a_talk_names_the_whole_room(self):
        maze = Ville()
        maria = make_persona(MARIA, (3, 1))
        maria.scratch.act_address = CAFE
        talking(maria, ISA, [[ISA, "Görüşürüz o zaman.", MARIA]])
        maria.a_mem = N(seq_chat=[N(object=KLAUS, created=T0 - 5 * MIN,
                                    filling=[[KLAUS, "Kuantum mu?"], [MARIA, "Evet."]])])
        leave = ActionDecision("kafeden çıkıp yurda dönüyor", 10, "Dorm", "common room", "",
                               "🚶", (MARIA, "walk", "dorm"))
        self.assertTrue(maria._farewell_slot(ISA, None, SocialDecision(), False, leave,
                                             "the Ville:Dorm:common room:", maze, {ISA, KLAUS}))
        self.assertIn("Klaus", maria._notes[-1])


# --------------------------------------------------------------------------- D. silent pair

def mute_pair(know=True):
    maria, klaus = make_persona(MARIA, (3, 1)), make_persona(KLAUS, (6, 1))
    for p in (maria, klaus):
        p.scratch.act_description = "masada kitap okuyor"
        p.scratch.act_address = CAFE
    if know:
        maria.scratch.learned = "Klaus Mueller ile aynı kolejde okuyor."
    server = server_with(maria, klaus)
    server.maze = Ville()
    return server, maria, klaus


class SilentPairTest(Town):
    """#8, reach-90 #3: two who know each other, ten mute minutes in one room: a nudge."""

    def test_nudged_once_after_ten_minutes(self):
        server, maria, klaus = mute_pair()
        sync(server, T0)
        sync(server, T0 + 5 * MIN)
        self.assertFalse(getattr(maria, "_nudge_talk", False))
        sync(server, T0 + 11 * MIN)
        self.assertTrue(maria._nudge_talk)
        self.assertTrue(klaus._nudge_talk)
        self.assertTrue(any("Klaus" in n for n in maria._notes), maria._notes)
        maria._nudge_talk = klaus._nudge_talk = False
        sync(server, T0 + 15 * MIN)
        self.assertFalse(maria._nudge_talk, "nudged twice")

    def test_strangers_are_not_nudged(self):
        server, maria, klaus = mute_pair(know=False)
        sync(server, T0)
        sync(server, T0 + 11 * MIN)
        self.assertFalse(getattr(maria, "_nudge_talk", False))

    def test_waiting_owner_is_told_where_people_are(self):
        isa = resident(ISA, COUNTER, at(15, 0))
        s = isa.scratch
        s.act_description = "tezgâhın arkasında müşteri bekliyor"
        s.act_start_time = at(14, 35)
        resident(KLAUS, LIBRARY, at(15, 0))
        resident(MARIA, MARIA_ROOM, at(15, 0))
        text = cs.build_step_prompt(isa, [], [], {})
        self.assertIn("REALITY CHECK", text)
        self.assertIn("Klaus şu an kütüphanede", text)
        self.assertIn("Maria şu an yurtta", text)


if __name__ == "__main__":
    import unittest
    unittest.main()
