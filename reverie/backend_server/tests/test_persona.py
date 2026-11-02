"""Regression tests for persona skip/conversation logic (no real Claude calls)."""

import asyncio
import datetime
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import reverie
from persona.memory_structures.scratch import Scratch
from persona.persona import Persona
from persona.prompt_template.claude_structure import (
    ActionDecision,
    SocialDecision,
    StepResponse,
)

T0 = datetime.datetime(2023, 2, 13, 8)


def make_persona(name, tile=(1, 1)):
    p = Persona.__new__(Persona)
    p.name = name
    p.scratch = Scratch(os.path.join(tempfile.gettempdir(), "no-such-scratch.json"))
    p.scratch.name = name
    p.scratch.curr_time = T0
    p.scratch.curr_tile = tile
    p._acknowledged_nearby = set()
    return p


def action(description="kahve yapıyor", obj="coffee machine"):
    return ActionDecision(
        description=description,
        duration_minutes=30,
        sector="cafe",
        arena="kitchen",
        game_object=obj,
        emoji="☕",
        event=("A", "is", description),
    )


class Grid:
    """Minimal maze: open 10x10 grid with one arena of tiles on the right."""

    def __init__(self, arena_tiles):
        self.collision_maze = [["0"] * 10 for _ in range(10)]
        self.arena_tiles = set(arena_tiles)
        self.address_tiles = {
            "w:cafe": set(arena_tiles),
            "w:cafe:kitchen": set(arena_tiles),
            "w:cafe:kitchen:coffee machine": {(8, 1)},
        }

    def access_tile(self, tile):
        info = {"world": "w", "sector": "", "arena": "", "game_object": ""}
        if tuple(tile) in self.arena_tiles:
            info.update(sector="cafe", arena="kitchen")
        if tuple(tile) == (8, 1):
            info["game_object"] = "coffee machine"
        return info

    def has_line_of_sight(self, a, b):
        return True


class AcknowledgedNearbyTest(unittest.TestCase):
    """persona-1: the acknowledged set must not carry the distance."""

    def run_llm_step(self, p, nearby):
        p.perceive = lambda maze: []
        p._build_perception_strings = lambda maze, nodes: []
        p._get_nearby_personas = lambda maze, personas, tiles: nearby
        p._should_skip_llm_call = lambda *a: None
        p._build_accessible_locations = lambda maze: ({}, [], {}, {})

        async def step(**kwargs):
            return StepResponse(continuing=True)

        p.unified_client = SimpleNamespace(step=step)
        with mock.patch("persona.persona.emotions.feel"):
            asyncio.run(p.move(None, {}, {}, p.scratch.curr_tile, T0))

    def test_set_is_name_activity_pairs_and_consumers_work(self):
        a, b = make_persona("A"), make_persona("B", (4, 1))
        self.run_llm_step(a, [("B", ("is", "idle"), 3)])
        self.assertEqual(a._acknowledged_nearby, {("B", ("is", "idle"))})

        # Consumer inside move(): must not raise on unpack
        self.assertEqual(a._get_nearby_conversations({"A": a, "B": b}), [])

        # Consumer in reverie: the pair is already known, so no new encounter
        server = reverie.ReverieServer.__new__(reverie.ReverieServer)
        server.personas = {"A": a, "B": b}
        server.personas_tile = {"A": (1, 1), "B": (4, 1)}
        server.maze = Grid([])
        self.assertEqual(server._detect_new_encounters(), [])

    def test_one_tile_of_movement_does_not_interrupt_walk(self):
        a = make_persona("A")
        a._acknowledged_nearby = {("B", ("is", "idle"))}
        a.scratch.act_path_set = True
        a.scratch.planned_path = [(2, 1), (3, 1)]
        a._has_unheard_dialogue = lambda nearby, personas: False
        with (
            mock.patch("persona.persona.needs.update"),
            mock.patch("persona.persona.money.update"),
            mock.patch("persona.persona.needs.urgent", return_value=False),
            mock.patch("persona.persona.emotions.new_urges", return_value=False),
        ):
            result = a._should_skip_llm_call(
                False, [], [("B", ("is", "idle"), 4)], None, {}
            )
        self.assertIsNotNone(result)
        self.assertEqual(result[0], (2, 1))


class UnheardDialogueTest(unittest.TestCase):
    """persona-2: bystanders are not owed a reply."""

    def setUp(self):
        self.a, self.b, self.c = make_persona("A"), make_persona("B"), make_persona("C")
        self.a.scratch.chatting_with = "B"
        self.a.scratch.chat = [["A", "Merhaba"]]
        self.b.scratch.chatting_with = "A"
        self.b.scratch.chat = [["A", "Merhaba"], ["B", "Selam"]]
        self.personas = {"A": self.a, "B": self.b, "C": self.c}
        self.nearby = [("A", ("is", "talking"), 2), ("B", ("is", "talking"), 3)]

    def test_bystander_is_not_triggered(self):
        self.assertFalse(self.c._has_unheard_dialogue(self.nearby, self.personas))

    def test_lone_remark_does_not_trigger_bystander(self):
        self.a.scratch.chatting_with = None
        self.b.scratch.chatting_with = None
        self.b.scratch.chat = None
        self.assertFalse(self.c._has_unheard_dialogue(self.nearby, self.personas))

    def test_addressee_is_still_triggered(self):
        self.a.scratch.chatting_with = "C"
        self.assertTrue(self.c._has_unheard_dialogue(self.nearby, self.personas))


class ChattingBufferTest(unittest.TestCase):
    """persona-3: leaving a chat must drop the old partner from the buffer."""

    def test_buffer_cleared_on_leaving_and_not_merged_into_next_chat(self):
        a = make_persona("A")
        a.scratch.chatting_with = "B"
        a.scratch.chat = [["A", "Merhaba"]]
        a.scratch.chatting_with_buffer = {"B": 8}
        a._resolve_location_to_tile = lambda addr, maze, personas: (1, 1)
        maze = Grid([])

        a._process_step_response(StepResponse(action=action()), maze, {}, [])
        self.assertIsNone(a.scratch.chatting_with)
        self.assertEqual(a.scratch.chatting_with_buffer, {})

        talk = SocialDecision(wants_to_talk=True, target="C", conversation_line="Selam")
        with mock.patch("persona.persona.cli.print_conversation_line"):
            a._process_step_response(
                StepResponse(action=action(), social=talk),
                maze,
                {},
                [("C", ("is", "idle"), 2)],
            )
        self.assertEqual(a.scratch.chatting_with_buffer, {"C": 8})


class ResumeWalkTest(unittest.TestCase):
    """persona-4: resume after a chat must use the same lookup as the walk."""

    def make_walker(self, address, tile=(1, 1)):
        a = make_persona("A", tile)
        a.scratch.act_address = address
        a.scratch.act_path_set = False
        a.scratch.planned_path = []
        return a

    def test_resume_with_non_verbatim_object_walks(self):
        maze = Grid({(7, 1), (8, 1), (9, 1)})
        a = self.make_walker("w:cafe:kitchen:coffee maker")
        self.assertTrue(a._should_resume_walking(maze))
        next_tile, _, _ = a._resume_path_to_destination(
            maze, {"A": a}, "☕", "kahve yapıyor", a.scratch.act_address
        )
        self.assertNotEqual(next_tile, (1, 1))
        self.assertTrue(a.scratch.act_path_set)
        self.assertTrue(a.scratch.planned_path)

    def test_already_at_destination_does_not_resume(self):
        maze = Grid({(7, 1), (8, 1), (9, 1)})
        a = self.make_walker("w:cafe:kitchen:coffee machine", tile=(8, 1))
        self.assertFalse(a._should_resume_walking(maze))
        b = self.make_walker("w:cafe:kitchen:", tile=(7, 1))
        self.assertFalse(b._should_resume_walking(maze))


if __name__ == "__main__":
    unittest.main()
