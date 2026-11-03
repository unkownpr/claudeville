"""Regression tests for the review of 8688d16 (items 1-12): compaction margin,
toilet words, toilet breaks in a talk, the floor, invitations, promises, the
"already shopped" note and the CLI tool set. No real Claude calls."""

import asyncio
from unittest import mock

import reverie
from persona import needs
from persona.prompt_template import claude_structure as cs
from tests.test_emotions_money_needs import FreshMinds
from tests.test_persona import T0, make_persona
from tests.test_yasam_tur2 import server_with, talking
from tests.test_yasam_tur7 import Cafe, move_to, sync

ISA, MARIA, KLAUS = "Isabella Rodriguez", "Maria Lopez", "Klaus Mueller"
MIN = cs.datetime.timedelta(minutes=1)
SEC = cs.datetime.timedelta(seconds=1)


def trio(chat, order=(ISA, MARIA, KLAUS)):
    """Three people in one cafe talk; the server walks them in `order`."""
    tiles = {ISA: (1, 1), MARIA: (2, 1), KLAUS: (3, 1)}
    people = {n: make_persona(n, tiles[n]) for n in order}
    for p in people.values():
        talking(p, ISA if p.name != ISA else MARIA, chat)
    server = server_with(*people.values())
    server.maze = Cafe()
    group = reverie.ConversationGroup(participants=set(order), started_at=T0)
    group.merge_lines(chat, T0)
    server.active_conversations = {group.id: group}
    for p in people.values():
        p.scratch.conversation_group_id = group.id
    return server, group, people


def pair():
    isa, klaus = make_persona(ISA, (1, 1)), make_persona(KLAUS, (2, 1))
    chat = [[ISA, "Kahven nasıl?", KLAUS], [KLAUS, "Güzel, teşekkürler.", ISA]]
    talking(isa, KLAUS, chat)
    talking(klaus, ISA, chat)
    server = server_with(isa, klaus)
    server.maze = Cafe()
    group = reverie.ConversationGroup(participants={ISA, KLAUS}, started_at=T0)
    group.merge_lines(chat, T0)
    server.active_conversations = {group.id: group}
    isa.scratch.conversation_group_id = klaus.scratch.conversation_group_id = group.id
    return server, group, isa, klaus


def to_the_toilet(klaus, chat):
    """Klaus starts a toilet walk as a new action: he left the talk himself."""
    k = klaus.scratch
    k.act_description, k.act_address = "kafe tuvaletine gidiyor", "w:cafe:cafe bathroom:toilet"
    k.chatting_with = None
    klaus._left_conversation = (ISA, [list(x) for x in chat])


# --------------------------------------------------------------------------- 1. compaction

class CompactionMarginTest(FreshMinds):
    """#1: a talk defers compaction only with headroom; 40K of slack overflowed the CLI."""

    def test_far_over_the_limit_compacts_even_in_a_talk(self):
        p = make_persona(ISA)
        client = cs.UnifiedPersonaClient(p)
        p.scratch.chatting_with = MARIA
        self.assertFalse(client._compaction_due(cs.COMPACTION_TOKEN_LIMIT + 1000))
        p.scratch.curr_time = T0 + MIN
        # tur12b: the margin is MAX_CONTEXT - 20K now (was 12K)
        self.assertTrue(client._compaction_due(cs.COMPACTION_TOKEN_LIMIT
                                               + cs.COMPACTION_DEFER_TOKENS))


# --------------------------------------------------------------------------- 2, 9. toilet words

class ToiletWordsTest(FreshMinds):
    """#2: "dışarı" is not "diş"; #9: grooming, cleaning or waiting there is not the toilet."""

    def test_going_outside_to_the_toilet_counts(self):
        self.assertTrue(needs.toilet_trip("dışarı çıkıp tuvalete gidiyor"))
        self.assertTrue(needs._relieving("bladder", "dışarıdaki tuvaleti kullanıyor"))

    def test_grooming_cleaning_and_waiting_do_not(self):
        for act in ("banyoda saçını tarıyor", "banyoda hazırlanıyor", "banyoda makyaj yapıyor",
                    "tuvaleti temizliyor", "banyonun önünde bekliyor", "banyoyu süpürüyor",
                    "banyoda saçını tarayıp aynaya bakıyor"):
            self.assertFalse(needs._relieving("bladder", act), act)

    def test_the_toilet_itself_still_counts(self):
        for act in ("banyoda ihtiyacını gideriyor", "tuvaleti kullanıyor",
                    "kafenin banyosuna gidip kısa bir mola veriyor"):
            self.assertTrue(needs.toilet_trip(act), act)


# --------------------------------------------------------------------------- 3, 8. toilet breaks

class ToiletBreakTest(FreshMinds):
    """#3: the talk waits for a whole toilet break; #8: it is remembered once, whole."""

    def test_talk_still_open_after_seven_minutes(self):
        server, group, isa, klaus = pair()
        to_the_toilet(klaus, group.chat)
        move_to(server, klaus, (8, 1))
        sync(server, T0 + 30 * SEC)
        sync(server, T0 + 7 * MIN)
        self.assertIn(group.id, server.active_conversations, "closed before he was back")

    def test_away_is_not_stored_until_the_talk_is_over(self):
        server, group, isa, klaus = pair()
        to_the_toilet(klaus, group.chat)
        move_to(server, klaus, (8, 1))
        sync(server, T0 + 30 * SEC)
        klaus.a_mem.add_chat.assert_not_called()
        self.assertIsNone(getattr(klaus, "_moment", None), "'Isabella ile konuştun' mid-talk")
        isa.scratch.chat.append([ISA, "Döndüğünde tatlını getiririm.", KLAUS])
        sync(server, T0 + 2 * MIN)
        move_to(server, klaus, (3, 1))
        sync(server, T0 + 3 * MIN)
        self.assertIn(KLAUS, group.participants)
        klaus.a_mem.add_chat.assert_not_called()
        with mock.patch.object(reverie, "cli"):
            server._end_and_store_conversation(klaus, "it has gone quiet")
        klaus.a_mem.add_chat.assert_called_once()
        filling = klaus.a_mem.add_chat.call_args.kwargs["filling"]
        self.assertIn("Döndüğünde tatlını getiririm.", [x[1] for x in filling])

    def test_goodbye_line_for_the_toilet_is_not_stored_either(self):
        server, group, isa, klaus = pair()
        klaus.scratch.chat.append([KLAUS, "Bir dakika, tuvalete gideceğim.", ISA])
        klaus._leaving_talk = klaus._stepping_away = True
        to_the_toilet(klaus, klaus.scratch.chat)
        sync(server, T0 + 10 * SEC)
        self.assertIn(KLAUS, group.away)
        klaus.a_mem.add_chat.assert_not_called()

    def test_never_back_is_remembered_once(self):
        server, group, isa, klaus = pair()
        to_the_toilet(klaus, group.chat)
        move_to(server, klaus, (8, 1))
        sync(server, T0 + 30 * SEC)
        sync(server, T0 + 20 * MIN)
        sync(server, T0 + 21 * MIN)
        klaus.a_mem.add_chat.assert_called_once()
        self.assertIsNone(klaus.scratch.chatting_with, "storing must not touch his new action")


# --------------------------------------------------------------------------- 4, 5. the floor

class FloorTest(FreshMinds):
    """#4: the one with the floor keeps their line; #5: a silent floor passes on."""

    def test_line_of_the_floor_holder_survives_whatever_the_order(self):
        chat = [[KLAUS, "Selam"], [ISA, "Maria, kahven hazır!", MARIA]]
        server, group, people = trio(chat, order=(KLAUS, MARIA, ISA))
        server._give_the_floor()
        people[KLAUS].scratch.chat.append([KLAUS, "Ben de bir kahve alayım.", ISA])
        people[MARIA].scratch.chat.append([MARIA, "Teşekkürler Isabella!", ISA])
        sync(server, T0 + 10 * SEC)
        self.assertEqual(group.chat[-1][1], "Teşekkürler Isabella!")
        self.assertNotIn("Ben de bir kahve alayım.", [x[1] for x in group.chat])

    def test_floor_passes_when_the_one_spoken_to_stayed_silent(self):
        chat = [[KLAUS, "Selam"], [ISA, "Maria, kahven hazır!", MARIA]]
        server, group, people = trio(chat)
        people[MARIA]._prompted_for = tuple(chat[-1][:2])  # asked, chose silence
        server._give_the_floor()
        self.assertFalse(people[KLAUS]._hushed, "Klaus hushed behind a silent Maria")
        self.assertTrue(people[MARIA]._hushed)


# --------------------------------------------------------------------------- 6, 10. invitations

class InvitationTest(FreshMinds):
    """#6: thanks for an invitation is not one, nor is naming a third person;
    #10: the answer is the invitee's own line, right after the invitation."""

    def setup(self):
        isa, klaus = make_persona(ISA), make_persona(KLAUS)
        talking(isa, KLAUS, [[KLAUS, "Merhaba"]])
        talking(klaus, ISA, [[KLAUS, "Merhaba"]])
        isa._hear_new_lines()  # heard before the invitation
        return isa, klaus

    @staticmethod
    def say(speaker, hearer, text):
        speaker._line(text, [hearer.name])
        hearer.scratch.chat.append([speaker.name, text, hearer.name])
        hearer._hear_new_lines()

    def test_thanks_for_the_invitation_is_not_an_invitation(self):
        for reply in ("Davet için teşekkürler, gelirim.", "Davetini kabul ediyorum!",
                      "Beni davet ettiğin için sağ ol, uğrarım."):
            isa, klaus = self.setup()
            self.say(isa, klaus, "Yarın akşam partim var, seni de davet ediyorum!")
            self.say(klaus, isa, reply)
            self.assertNotIn(ISA, getattr(klaus.scratch, "invites", None) or {}, reply)
            self.assertNotIn(KLAUS, getattr(isa.scratch, "invited_by", None) or {}, reply)
            self.assertEqual(isa.scratch.invites[KLAUS]["answer"], "kabul etti", reply)

    def test_naming_a_third_person_does_not_invite_the_listener(self):
        isa, maria = make_persona(ISA), make_persona(MARIA)
        talking(isa, MARIA, [[MARIA, "Merhaba"]])
        talking(maria, ISA, [[MARIA, "Merhaba"]])
        self.say(isa, maria, "Klaus'u da partiye davet ettim, çok sevindi.")
        self.assertNotIn(MARIA, getattr(isa.scratch, "invites", None) or {})
        self.assertNotIn(ISA, getattr(maria.scratch, "invited_by", None) or {})
        self.say(isa, maria, "Maria, seni de partime davet ediyorum!")
        self.assertIn(MARIA, isa.scratch.invites)
        self.assertIn(ISA, maria.scratch.invited_by)

    def test_answer_only_from_the_first_two_lines(self):
        isa, klaus = self.setup()
        self.say(isa, klaus, "Yarın akşam partim var, seni de davet ediyorum!")
        for text in ("Ne zaman başlıyor?", "Saat yedide mi?", "Hayır, kahve istemem."):
            self.say(klaus, isa, text)
        self.assertIsNone(isa.scratch.invites[KLAUS]["answer"])

    def test_answer_is_the_invitees_line(self):
        isa, klaus = self.setup()
        self.say(isa, klaus, "Yarın akşam partim var, seni de davet ediyorum!")
        isa.scratch.chat.append([MARIA, "Tamam, ben de gelirim!", ISA])
        isa._hear_new_lines()
        self.assertIsNone(isa.scratch.invites[KLAUS]["answer"])
        self.say(klaus, isa, "Olur, gelirim.")
        self.assertEqual(isa.scratch.invites[KLAUS]["answer"], "kabul etti")


# --------------------------------------------------------------------------- 7. promises

class PromiseTest(FreshMinds):
    """#7: a promise naming nothing is kept by giving to that person soon; "söz" alone
    and promises for another day are not recalled today."""

    def promised(self, text):
        p = make_persona(ISA)
        talking(p, KLAUS, [[KLAUS, "Biraz acıktım"]])
        p._line(text, [KLAUS])
        return p

    def test_promise_with_no_thing_is_kept_by_giving_to_them(self):
        for text, act in (("Hemen getireceğim!", "Klaus'a kahvesini götürüyor"),
                          ("Bu benden ikram.", "Klaus'a kahve ikram ediyor")):
            p = self.promised(text)
            self.assertEqual(len(p.scratch.promises), 1, text)
            p.scratch.curr_time = T0 + 5 * MIN
            p._keep_promises(act)
            self.assertTrue(p.scratch.promises[0]["done"], text)

    def test_much_later_giving_something_else_does_not_keep_it(self):
        p = self.promised("Hemen getireceğim!")
        p.scratch.curr_time = T0 + 40 * MIN
        p._keep_promises("Klaus'a peçete veriyor")
        self.assertFalse(p.scratch.promises[0]["done"])

    def test_soz_alone_is_no_promise(self):
        p = self.promised("Söz, yarın uğrarım.")
        self.assertFalse(getattr(p.scratch, "promises", None))

    def test_promise_for_tomorrow_is_not_recalled_today(self):
        p = self.promised("Yarın sana o kitabı getiririm.")
        p.scratch.chatting_with, p.scratch.chat = None, None
        p.scratch.curr_time = T0 + 31 * MIN
        self.assertNotIn("Söz vermiştin", cs.build_step_prompt(p, [], [], {}))


# --------------------------------------------------------------------------- 11. shopped here

class ShoppedHereTest(FreshMinds):
    """#11: the "already shopped" note is not repeated while still in the shop."""

    def shopper(self, minutes_ago):
        s = make_persona(MARIA).scratch
        s.curr_time = T0.replace(hour=14, minute=30)
        s.act_description = "rafların arasında dolaşıyor"
        s.act_address = "w:The Willows Market and Pharmacy:store:shelf"
        s.purchases = [(s.curr_time - minutes_ago * MIN, "The Willows Market and Pharmacy",
                        "parti için balon alıyor")]
        return s

    def test_not_right_after_the_purchase(self):
        self.assertEqual(cs._shopped_here(self.shopper(5)), "")

    def test_later_in_the_day(self):
        self.assertIn("zaten alışveriş yaptın", cs._shopped_here(self.shopper(15)))


# --------------------------------------------------------------------------- 12. tools

class NoToolsTest(FreshMinds):
    """#12: personas use no tools; without tools=[] the CLI sends the default tool schemas."""

    def test_client_is_built_with_an_empty_tool_set(self):
        seen = []

        class Client:
            def __init__(self, options):
                seen.append(options)

            async def connect(self):
                pass

        name = "Tool Test"
        for d in (cs._persona_clients, cs._persona_locks, cs._persona_usage,
                  cs._persona_initialized, cs._session_cost_seen):
            self.addCleanup(d.pop, name, None)
        with mock.patch.object(cs, "ClaudeSDKClient", Client):
            asyncio.run(cs.UnifiedPersonaClient(make_persona(name))._get_or_create_client())
        self.assertEqual(seen[0].tools, [])
        self.assertEqual(seen[0].allowed_tools, [])
