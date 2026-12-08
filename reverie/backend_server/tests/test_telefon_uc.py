"""A phone call takes no third (2026-12-08 live run, talk a555a3e6): Osman phoned Recep, Recep
answered Nermin by "phoning" her too, and she became a third in Osman's call while Osman was
never heard again. A resident on a call makes no second call; a call group admits nobody by
standing near one end. No model call."""

import unittest
from types import SimpleNamespace
from unittest import mock

import reverie
from persona.prompt_template import claude_structure as cs
from persona.prompt_template.claude_structure import StepResponse
from tests.test_duyma_telefon import BigGrid, on_shift
from tests.test_emotions_money_needs import FreshMinds
from tests.test_persona import make_persona
from tests.test_yasam_tur2 import server_with
from tests.test_yasam_tur4 import Rooms

OSMAN, RECEP, NERMIN = "Osman Erdem", "Recep Şen", "Nermin Şahin"
ARENAS = {(1, 1): "bakkal", (2, 1): "bakkal", (20, 20): "meydan"}
CALL = [[OSMAN, "Recep kardeşim, dilekçeyi imzala.", RECEP]]


class BigRooms(Rooms):
    """ARENAS on an open 40x40 grid: Osman's square is another room than the shop."""

    def __init__(self):
        super().__init__(ARENAS)
        self.collision_maze = [["0"] * 40 for _ in range(40)]


def on_the_phone():
    osman = make_persona(OSMAN, (20, 20))
    recep, nermin = make_persona(RECEP, (1, 1)), make_persona(NERMIN, (2, 1))
    osman.scratch.chatting_with, osman._phone_with = RECEP, RECEP
    recep.scratch.chatting_with, recep._phone_with = OSMAN, OSMAN
    for p in (osman, recep):
        p.scratch.chat = [list(e) for e in CALL]
    return osman, recep, nermin


def sync(server):
    with mock.patch.object(reverie.cli, "print_info"), mock.patch.object(reverie.cli, "print_warning"):
        server._synchronize_conversations()


def call_group(osman, recep, nermin):
    server = server_with(osman, recep, nermin)
    server.maze = Rooms(ARENAS)
    sync(server)
    return server


class NoSecondCallTest(FreshMinds):
    def test_a_resident_on_a_call_does_not_phone_a_third(self):
        osman, recep, nermin = on_the_phone()
        personas = {OSMAN: osman, RECEP: recep, NERMIN: nermin}
        recep.a_mem = mock.Mock()
        reply = StepResponse(action=cs.ActionDecision("tezgâhı siliyor", 10, "cafe", "kitchen",
                                                      "coffee machine", "🧽", (RECEP, "is", "x")),
                             social=cs.SocialDecision(True, NERMIN, "Günaydın Nermin Hanım."))
        with on_shift(), mock.patch("persona.persona.cli"):
            recep._process_step_response(reply, BigGrid(), personas, [])
        self.assertEqual(recep._phone_with, OSMAN)  # the call goes on
        self.assertEqual(recep.scratch.chatting_with, OSMAN)
        self.assertEqual([e[1] for e in recep.scratch.chat], [CALL[0][1]])  # no line to Nermin

    def test_a_line_to_the_caller_and_a_third_goes_on_the_call(self):
        # review B2: targets [Nermin, Osman] on a call with Osman ended the call, line lost
        osman, recep, nermin = on_the_phone()
        personas = {OSMAN: osman, RECEP: recep, NERMIN: nermin}
        recep.a_mem = mock.Mock()
        reply = StepResponse(action=cs.ActionDecision("tezgâhı siliyor", 10, "cafe", "kitchen",
                                                      "coffee machine", "🧽", (RECEP, "is", "x")),
                             social=cs.SocialDecision(True, [NERMIN, OSMAN], "Tamam abi, imzalarım."))
        with on_shift(), mock.patch("persona.persona.cli"):
            recep._process_step_response(reply, BigRooms(), personas, [])
        self.assertEqual(recep._phone_with, OSMAN)
        self.assertEqual(recep.scratch.chatting_with, OSMAN)
        self.assertEqual(recep.scratch.chat[-1][1:], ["Tamam abi, imzalarım.", OSMAN])


class CallGroupTest(FreshMinds):
    def test_a_third_near_one_end_is_not_admitted_by_speaking_to_that_end(self):
        osman, recep, nermin = on_the_phone()
        server = call_group(osman, recep, nermin)
        group_id = osman.scratch.conversation_group_id
        self.assertEqual(server.active_conversations[group_id].participants, {OSMAN, RECEP})
        nermin.scratch.chatting_with, nermin.scratch.chat = RECEP, [[NERMIN, "Günaydın Recep Bey.", RECEP]]
        sync(server)
        group = server.active_conversations[group_id]
        self.assertEqual(group.participants, {OSMAN, RECEP})
        self.assertNotIn("Günaydın Recep Bey.", [e[1] for e in group.chat])
        self.assertNotEqual(nermin.scratch.conversation_group_id, group_id)
        self.assertIsNone(nermin.scratch.chatting_with)

    def test_a_line_of_the_one_called_to_a_third_does_not_pull_the_third_in(self):
        osman, recep, nermin = on_the_phone()
        for p in (osman, recep, nermin):
            p.a_mem = mock.Mock()
        server = call_group(osman, recep, nermin)
        group_id = osman.scratch.conversation_group_id
        recep.scratch.chatting_with_buffer = {NERMIN: 8}
        recep.scratch.chat.append([RECEP, "Günaydın Nermin Hanım.", NERMIN])
        recep.scratch.chatting_with = NERMIN
        sync(server)
        self.assertNotIn(NERMIN, (server.active_conversations.get(group_id) or SimpleNamespace(participants=set())).participants)

    def test_answering_a_third_face_to_face_hangs_up_for_both_ends(self):
        # review B3 (talk a555a3e6): Recep, phoned by Osman, answered Nermin next to him; he
        # stayed in Osman's call, Osman heard his line, Nermin never did
        osman, recep, nermin = on_the_phone()
        for p in (osman, recep, nermin):
            p.a_mem = mock.Mock()
        server = call_group(osman, recep, nermin)
        call_id = osman.scratch.conversation_group_id
        to_her = "Günaydın Nermin Hanım, buyurun."
        recep._phone_with = None  # what Persona._process_step_response leaves for a face-to-face line
        recep.scratch.chatting_with = NERMIN
        recep.scratch.chatting_with_buffer = {NERMIN: 8}
        recep.scratch.chat = [list(e) for e in CALL] + [[RECEP, to_her, NERMIN]]
        with mock.patch.object(reverie.emotions, "scene_ended"), \
                mock.patch.object(reverie.perceive, "generate_poig_score", return_value=1), \
                mock.patch.object(reverie.belief, "gossip"):
            sync(server)
        # the call is over on both ends, stored by both
        self.assertNotIn(call_id, server.active_conversations)
        self.assertEqual((osman._phone_with, osman.scratch.chatting_with, osman.scratch.chat),
                         (None, None, None))
        self.assertIsNone(recep._phoning())
        stored = [c.kwargs["filling"] for c in osman.a_mem.add_chat.call_args_list]
        self.assertEqual([[e[1] for e in f] for f in stored], [[CALL[0][1]]])
        stored = [c.kwargs for c in recep.a_mem.add_chat.call_args_list]
        self.assertEqual([(c["o"], [e[1] for e in c["filling"]]) for c in stored],
                         [(OSMAN, [CALL[0][1]])])
        # the face-to-face talk is its own group: Nermin hears the line, not the call
        group = server.active_conversations[recep.scratch.conversation_group_id]
        self.assertEqual(group.participants, {RECEP, NERMIN})
        self.assertEqual([e[1] for e in group.chat], [to_her])
        self.assertEqual(nermin.scratch.chatting_with, RECEP)
        self.assertEqual([e[1] for e in nermin.scratch.chat], [to_her])
        self.assertEqual([e[1] for e in recep.scratch.chat], [to_her])


if __name__ == "__main__":
    unittest.main()
