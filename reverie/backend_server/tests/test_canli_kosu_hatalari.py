"""Live run of 2026-12-06 (Qwen 9B local, 6 residents, x5): what it showed, fixed. No real
model calls."""

import datetime
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from types import SimpleNamespace

from persona import needs, soul, visitor
from persona.prompt_template import claude_structure as cs
from tests.test_dunya import WorldCase
from tests.test_yasam_tur9a import MARIA
from tests.test_yasam_tur9b import at
from tests.test_yasam_tur14b import Town, resident
from tests.test_yasam_tur30b import MARIA_BED, client, run_move, stub_world
from persona.prompt_template.claude_structure import StepResponse


class FirstNightIsSleepTest(Town):
    """#3: at 05:01 of a new run Cemal stood "düşünceli duruyor" (no action yet) while his day
    plan was asked: is_asleep said no, a phone message was "görüldü" at once and the lights
    and the voice read him awake. In bed at night he is asleep from the first step on."""

    def test_asleep_while_the_first_plan_call_is_out(self):
        maria = resident(MARIA, MARIA_BED, at(5, 0), tile=(125, 54))
        s = maria.scratch
        s.curr_time = None  # a new run: the first day
        s.act_description = s.act_address = s.act_start_time = s.act_duration = None
        s.living_area = "the Ville:Dorm for Oak Hill College:Maria Lopez's room"
        seen = []

        async def plan(new_day, first_try=True):
            seen.append((s.act_description, needs.is_asleep(s)))
        maria._handle_new_day = plan
        stub_world(maria)
        calls = client(maria, StepResponse(continuing=True))
        with mock.patch.object(needs, "update"):
            run_move(maria, {MARIA: maria}, at(5, 0) + datetime.timedelta(seconds=10), skip=False)
        self.assertEqual(seen, [("yatakta uyuyor", True)])
        self.assertEqual(calls, [])
        self.assertTrue(needs.is_asleep(s))


# Halime's replies to the stranger in the live run (c2.jsonl), in order


if __name__ == "__main__":
    unittest.main()
