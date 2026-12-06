"""Save/load keeps the dynamic scratch state and the world state; writes are atomic."""

import datetime
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from persona import money, persist
from persona.memory_structures.associative_memory import AssociativeMemory
from persona.memory_structures.scratch import Scratch
from persona.memory_structures.spatial_memory import MemoryTree
from utils import file_utils

BASE = os.path.join(
    os.path.dirname(__file__),
    "../../../environment/frontend_server/storage/base/the_ville_isabella_maria_klaus",
)
T0 = datetime.datetime(2023, 2, 13, 9, 30, 15, 250)


class TmpCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name


class AtomicWriteTest(TmpCase):
    def test_json_roundtrip_leaves_no_tmp(self):
        path = os.path.join(self.dir, "a.json")
        file_utils.atomic_write_json(path, {"a": [1, 2]})
        file_utils.atomic_write_text(os.path.join(self.dir, "b.txt"), "hi")
        with open(path) as f:
            self.assertEqual(json.load(f), {"a": [1, 2]})
        self.assertEqual(sorted(os.listdir(self.dir)), ["a.json", "b.txt"])

    def test_failure_before_replace_keeps_old_file(self):
        path = os.path.join(self.dir, "a.json")
        file_utils.atomic_write_json(path, {"old": True})
        with mock.patch.object(file_utils.os, "replace", side_effect=OSError("boom")):
            with self.assertRaises(OSError):
                file_utils.atomic_write_json(path, {"new": True})
        with open(path) as f:
            self.assertEqual(json.load(f), {"old": True})
        self.assertEqual(os.listdir(self.dir), ["a.json"])  # tmp cleaned up

    def test_unserializable_object_keeps_old_file(self):
        path = os.path.join(self.dir, "a.json")
        file_utils.atomic_write_json(path, {"old": True})
        with self.assertRaises(TypeError):
            file_utils.atomic_write_json(path, {"new": object()})
        with open(path) as f:
            self.assertEqual(json.load(f), {"old": True})

    def test_scratch_save_failure_keeps_old_scratch(self):
        path = os.path.join(self.dir, "scratch.json")
        s = Scratch(path)
        s.money = 12.5
        s.save(path)
        s.money = 99.0
        with mock.patch.object(file_utils.os, "replace", side_effect=OSError("boom")):
            with self.assertRaises(OSError):
                s.save(path)
        self.assertEqual(Scratch(path).money, 12.5)


class CodecTest(unittest.TestCase):
    def test_datetime_set_tuple_roundtrip(self):
        s = Scratch("/nonexistent")
        s.needs_alerted = {"hunger", "bladder"}
        s.last_meal = T0
        s.money_visit = ("Cafe", T0)
        s.money_payers_named = {(T0.date(), "Klaus Mueller")}
        s.plan_lines = {"Klaus": "x"}
        s.money_left_entry = None
        dumped = json.loads(json.dumps(persist.dump_state(s)))
        r = Scratch("/nonexistent")
        persist.load_state(r, dumped)
        self.assertEqual(r.needs_alerted, {"hunger", "bladder"})
        self.assertIsInstance(r.needs_alerted, set)
        self.assertEqual(r.last_meal, T0)
        self.assertEqual(r.money_visit, ("Cafe", T0))
        self.assertIsInstance(r.money_visit, tuple)
        self.assertEqual(r.money_payers_named, {(T0.date(), "Klaus Mueller")})
        self.assertEqual(r.plan_lines, {"Klaus": "x"})

    def test_unknown_type_is_skipped_and_counted(self):
        s = Scratch("/nonexistent")
        s.last_meal = T0
        s.money_left_entry = ("Cafe", {"since": T0, "who": object()})
        persist.skipped.clear()
        dumped = persist.dump_state(s)
        self.assertNotIn("money_left_entry", dumped)
        self.assertEqual(persist.skipped["money_left_entry"], 1)
        self.assertIn("last_meal", dumped)

    def test_every_state_key_is_a_real_scratch_field(self):
        src = ""
        root = os.path.join(os.path.dirname(__file__), "..", "persona")
        for name in ("money.py", "needs.py", "persona.py", "goals.py", "heart.py", "visitor.py",
                     "prompt_template/claude_structure.py"):
            with open(os.path.join(root, name)) as f:
                src += f.read()
        # New fields are written by WP05/WP07/WP12; the rest must appear in the code today.
        later = {"day_plan_pending", "player_talk", "player_tries", "diary_pending", "player_inbox"}
        for key in persist.STATE_KEYS:
            if key not in later:
                self.assertIn(key, src, key)
        self.assertIn("servings", persist.STATE_KEYS)
        self.assertIn("served_by", persist.STATE_KEYS)


class ScratchSaveLoadTest(TmpCase):
    def test_state_survives_save_and_load(self):
        path = os.path.join(self.dir, "scratch.json")
        s = Scratch(path)
        s.name = "Klaus Mueller"
        s.curr_time = T0
        s.money = 42.5
        s.needs = {"hunger": 61.0, "energy": 20.0}
        s.last_meal = T0
        s.meals_eaten = [(T0, "kahvalti")]
        s.money_ledger = [(T0, "paid 5 TL")]
        s.appointments = [{"with": "Maria Lopez", "at": T0, "place": "Cafe"}]
        s.promises = [("Maria Lopez", T0, "kitap getirecek")]
        s.day_plan_pending = {"since": T0, "tries": 1}
        s.player_talk = {"line": "merhaba", "at": T0}
        s.player_inbox = ["selam"]
        s.servings = [(T0, "Maria Lopez", "kahve", False)]
        s.served_by = [(T0, "Isabella Rodriguez", "kahve")]
        s.save(path)
        r = Scratch(path)
        self.assertEqual(r.money, 42.5)
        self.assertEqual(r.needs["hunger"], 61.0)
        self.assertEqual(r.last_meal, T0)
        self.assertEqual(r.meals_eaten, [(T0, "kahvalti")])
        self.assertEqual(r.money_ledger, [(T0, "paid 5 TL")])
        self.assertEqual(r.appointments, [{"with": "Maria Lopez", "at": T0, "place": "Cafe"}])
        self.assertEqual(r.promises, [("Maria Lopez", T0, "kitap getirecek")])
        self.assertEqual(r.day_plan_pending, {"since": T0, "tries": 1})
        self.assertEqual(r.player_talk, {"line": "merhaba", "at": T0})
        self.assertEqual(r.player_inbox, ["selam"])
        self.assertEqual(r.servings, [(T0, "Maria Lopez", "kahve", False)])
        self.assertEqual(r.served_by, [(T0, "Isabella Rodriguez", "kahve")])

    def test_visitor_lines_a_call_is_out_with_survive_a_save(self):
        # the prompt moved inbox -> heard; a save while the call is out keeps them waiting
        path = os.path.join(self.dir, "scratch.json")
        s = Scratch(path)
        s.name = "Klaus Mueller"
        s.curr_time = T0
        s.player_heard = [("Ziyaretçi", "merhaba")]
        s.player_inbox = [("Ziyaretçi", "orada mısın?")]
        s.save(path)
        r = Scratch(path)
        self.assertEqual(r.player_inbox, [("Ziyaretçi", "merhaba"), ("Ziyaretçi", "orada mısın?")])
        self.assertEqual(s.player_heard, [("Ziyaretçi", "merhaba")])  # the live call keeps them

    def test_old_scratch_without_state_key_loads(self):
        path = os.path.join(self.dir, "scratch.json")
        s = Scratch(path)
        s.money = 7.0
        s.save(path)
        with open(path) as f:
            data = json.load(f)
        self.assertIn("state", data)
        del data["state"]
        with open(path, "w") as f:
            json.dump(data, f)
        r = Scratch(path)
        self.assertEqual(r.money, 7.0)
        self.assertEqual(r.needs_alerted, set())
        self.assertIsNone(getattr(r, "appointments", None))

    def test_repo_base_persona_loads_from_a_copy(self):
        copy = os.path.join(self.dir, "base")
        shutil.copytree(BASE, copy)
        mem = os.path.join(copy, "personas", "Isabella Rodriguez", "bootstrap_memory")
        scratch = Scratch(os.path.join(mem, "scratch.json"))
        self.assertEqual(scratch.name, "Isabella Rodriguez")
        scratch.money = 31.0
        scratch.appointments = [{"at": T0}]
        out = os.path.join(self.dir, "out")
        os.makedirs(os.path.join(out, "associative_memory"))
        scratch.save(os.path.join(out, "scratch.json"))
        assoc = AssociativeMemory(os.path.join(mem, "associative_memory"))
        assoc.save(os.path.join(out, "associative_memory"))
        tree = MemoryTree(os.path.join(mem, "spatial_memory.json"))
        tree.save(os.path.join(out, "spatial_memory.json"))
        again = Scratch(os.path.join(out, "scratch.json"))
        self.assertEqual(again.money, 31.0)
        self.assertEqual(again.appointments, [{"at": T0}])
        self.assertEqual(len(AssociativeMemory(os.path.join(out, "associative_memory")).id_to_node),
                         len(assoc.id_to_node))
        self.assertEqual(MemoryTree(os.path.join(out, "spatial_memory.json")).tree, tree.tree)
        self.assertEqual(sorted(os.listdir(out)), ["associative_memory", "scratch.json",
                                                   "spatial_memory.json"])


class WorldTest(TmpCase):
    def setUp(self):
        super().setUp()
        self._income = dict(money._pending_income)
        self._guests = {k: dict(v) for k, v in money._guests.items()}
        self.addCleanup(self._restore)
        money._pending_income.clear()
        money._guests.clear()

    def _restore(self):
        money._pending_income.clear()
        money._pending_income.update(self._income)
        money._guests.clear()
        money._guests.update(self._guests)

    def test_world_roundtrip(self):
        klaus = Scratch("/nonexistent")
        money._pending_income["Isabella Rodriguez"] = [("Klaus Mueller", 12, "Hobbs Cafe")]
        money._guests["Hobbs Cafe"] = {"Klaus Mueller": {
            "since": T0, "who": klaus, "came_for": "kahve",
            "served": {"what": "kahve", "gift": False, "at": T0}}}
        run = os.path.join(self.dir, "run")
        persist.save_world(run, money)
        self.assertTrue(os.path.exists(os.path.join(run, "reverie", "world.json")))
        money._pending_income.clear()
        money._guests.clear()
        self.assertTrue(persist.load_world(run, money, people={"Klaus Mueller": klaus}))
        self.assertEqual(money._pending_income, {"Isabella Rodriguez": [("Klaus Mueller", 12, "Hobbs Cafe")]})
        entry = money._guests["Hobbs Cafe"]["Klaus Mueller"]
        self.assertEqual(entry["since"], T0)
        self.assertIs(entry["who"], klaus)
        self.assertEqual(entry["served"], {"what": "kahve", "gift": False, "at": T0})

    def test_missing_world_file_changes_nothing(self):
        money._pending_income["A"] = [("B", 1, "C")]
        self.assertFalse(persist.load_world(os.path.join(self.dir, "none"), money))
        self.assertEqual(money._pending_income, {"A": [("B", 1, "C")]})

    def test_load_without_people_leaves_who_empty(self):
        money._guests["Cafe"] = {"Klaus": {"since": T0, "who": Scratch("/nonexistent")}}
        run = os.path.join(self.dir, "run")
        persist.save_world(run, money)
        money._guests.clear()
        persist.load_world(run, money)
        self.assertIsNone(money._guests["Cafe"]["Klaus"]["who"])


if __name__ == "__main__":
    unittest.main()
