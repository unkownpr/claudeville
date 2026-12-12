"""W8c madde 4: a thought that nearly repeats the resident's own recent thought refreshes it
instead of opening a node, and a repeat never raises the importance past its cap. Measured
on the real thoughts of the 134356 run when that run's folder is present. No model calls."""

import datetime
import glob
import json
import os
import tempfile
import unittest

from persona import recall
from persona.persona import Persona
from persona.prompt_template.claude_structure import ThoughtDecision
from tests.test_bellek import ME, NOW, new_memory, resident

# W8C_RUN: the folder of that run (its personas/ is enough); colima sees only a copy under $HOME/.cache
RUN = os.environ.get("W8C_RUN") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..",
                                                "environment/frontend_server/storage/runs/"
                                    "base_cinarli_n6_20261205_134356")


def think(p, text, importance=5, minutes=0):
    p.scratch.curr_time = NOW + datetime.timedelta(minutes=minutes)
    Persona._store_thoughts(p, [ThoughtDecision(text, importance)])


class NearCopyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = resident(new_memory(tmp.name))

    def count(self):
        return len(self.p.a_mem.seq_thought)

    def test_near_copy_refreshes_the_first_node(self):
        think(self.p, "Fırın 28 yıldır bekliyor, vakit geçirme lüksü yok.", 9)
        think(self.p, "Fırın 28 yıldır bekliyor, vakit geçirme lüksü yok!", 9, minutes=20)
        self.assertEqual(self.count(), 1)
        node = self.p.a_mem.seq_thought[0]
        self.assertEqual(node.created, NOW + datetime.timedelta(minutes=20))
        self.assertGreater(node.expiration, NOW + datetime.timedelta(days=29))

    def test_a_repeat_does_not_raise_the_importance_past_the_cap(self):
        think(self.p, "Kıyafetler hazırlanmadı, bu işe engel olabilir.", 2)
        think(self.p, "Kıyafetler hazırlanmadı, bu işe engel olabilir.", 10, minutes=5)
        self.assertEqual(self.p.a_mem.seq_thought[0].poignancy, recall.REPEAT_POIGNANCY_CAP)
        think(self.p, "Hamur kabarmış mıdır acaba, bakmalıyım.", 9, minutes=6)
        think(self.p, "Hamur kabarmış mıdır acaba, bakmalıyım!", 10, minutes=7)
        self.assertEqual(self.p.a_mem.seq_thought[0].poignancy, 9, "the first telling stays")

    def test_other_thoughts_and_old_ones_open_nodes(self):
        think(self.p, "Fırın 28 yıldır bekliyor, vakit geçirme lüksü yok.")
        think(self.p, "Yataktan kalktım, şimdi banyoda temizlenmem lazım.", minutes=5)
        think(self.p, "Fırın 28 yıldır bekliyor, vakit geçirme lüksü yok.", minutes=180)
        self.assertEqual(self.count(), 3)

    def test_the_opposite_is_no_copy(self):
        think(self.p, "Baba odada, banyoda olabilir.")
        think(self.p, "Baba odada değil, banyoda olabilir.", minutes=5)
        self.assertEqual(self.count(), 2)

    def test_what_others_told_is_never_refreshed(self):
        self.p.a_mem.add_thought(NOW, NOW + datetime.timedelta(days=5), ME, "hakkında duyuldu",
                                 "söylenti", "Baba odada değil, banyoda olabilir.", set(), 4,
                                 "x", [], source="Zehra", certainty=0.5)
        think(self.p, "Baba odada değil, banyoda olabilir.", minutes=5)
        self.assertEqual(self.count(), 2)


@unittest.skipUnless(os.path.isdir(RUN), "the 134356 run is not on this machine")
class RealRunTest(unittest.TestCase):
    def test_wrong_merges_on_the_real_thoughts(self):
        """Merged pairs of the run, read by hand (2026-12-06): 12 of 72 thoughts merge and
        every pair is the same remark ("Fırın 28 yıldır bekliyor, vakit geçirme lüksü yok").
        Pinned so a looser measure shows up here."""
        merged = total = 0
        for path in glob.glob(f"{RUN}/personas/*/bootstrap_memory/associative_memory/nodes.json"):
            with open(path, encoding="utf-8") as f:
                nodes = json.load(f)
            thoughts = sorted((v for v in nodes.values() if v["type"] == "thought"),
                              key=lambda v: v["created"])
            kept = []
            for v in thoughts:
                total += 1
                at = datetime.datetime.fromisoformat(v["created"])
                if any(at - k[0] <= recall.NEAR_WINDOW and recall.near_copy(v["description"], k[1])
                       for k in kept):
                    merged += 1
                else:
                    kept.append((at, v["description"]))
        self.assertEqual((total, merged), (72, 12))


if __name__ == "__main__":
    unittest.main()
