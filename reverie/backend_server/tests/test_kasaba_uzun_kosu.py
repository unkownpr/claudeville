"""Long-run soundness gate (R6): the six residents of Çınarlı run through a public holiday and two
nights on the scripted model (the local-model path, TownRun), saved and loaded in between. What
must hold however the waves are combined: no exception, a load that changes nothing, step
prompts under a ceiling, no wrong Turkish ending and no doubled full stop in any prompt, and no two
lines of one prompt that contradict each other. Pure code, no real model; about 25 seconds."""

import datetime
import json
import re
import unittest
from unittest import mock

from persona import health, persist, turkce
from tests import econ
from tests.fakes import TownRun

START = "December 31, 2026, 16:00:00"  # Thursday; the next day, 1 January, is a public holiday
SEC_PER_STEP = 30
MID = datetime.datetime(2027, 1, 1, 12, 0)      # saved and loaded here
END = datetime.datetime(2027, 1, 2, 9, 0)
AFTER_LOAD_STEPS = 120
STEP_PROMPT_MAX = 9000    # characters of one step prompt; the worst real one measured 8.4K
ILL_RISK = 0.3            # a fall ill a day: the illness paths run, not only the healthy day

FIRST = {n.split()[0] for n in (c["name"] for c in econ.TOWN["cast"])}
PLACES = list(econ.TOWN["places"])
ENDINGS = {  # a word's own forms; a place that reads like a possessive takes the n of "Okulu'nda"
    **{w: {f(w).split("'")[1] for f in (turkce.dative, turkce.accusative, turkce.genitive,
                                        turkce.locative, turkce.ablative)}
       | {"yla", "yle", "la", "le"}  # "with" is no case ending the helper makes
       for w in FIRST},
    # a place named by a common noun ("Yılmazların evi") takes no apostrophe at all
    **{p: {f(p).split("'")[1] for f in (turkce.dative, turkce.locative, turkce.genitive,
                                        turkce.ablative, turkce.accusative)}
       | {"nda", "nde", "na", "ne", "nın", "nin", "nun", "nün", "ndan", "nden", "n"}
       if turkce.is_proper(p) else set() for p in PLACES},
}
NAME_ENDING = re.compile(r"(%s)'([a-zçğıöşü]+)" % "|".join(
    sorted(map(re.escape, ENDINGS), key=len, reverse=True)))
DOUBLE_STOP = re.compile(r"(?<![.\d])\.\.(?!\.)")
# two lines of one prompt that cannot both be true: (one, the other)
CONTRADICTIONS = [
    ("Bugün işe gidemezsin", r"Vardiyan .* dk önce başladı"),
    ("Bugün işe gidemezsin", "İşe gidebilirsin"),
    ("vardiya yok", "vardiyan sürüyor"),
    ("Bugün hasta olduğun için bu beklesin", "Günün planına küçük bir yer verebilirsin"),
    (r"ilk adımı atıp barışabilirsin", r"yanına gitmek içinden gelmiyor"),
    (r"Şu an kapalı: [^.]*sahibi hasta", r"işini üstlenebilirsin; [^.]*sahipsiz"),
]


class LongRunTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stop = []
        with mock.patch.object(health, "risk", return_value=ILL_RISK), \
                mock.patch("traceback.print_exc", side_effect=lambda *a, **k: cls.stop.append(1)), \
                TownRun(provider="openai", sec_per_step=SEC_PER_STEP, start=START) as town:
            town.step_to(MID)
            town.server.save()
            cls.before = cls.snapshot(town)
            town.reopen()
            cls.after = cls.snapshot(town)
            town.step(AFTER_LOAD_STEPS)
            town.step_to(END)
            cls.errors = list(town.errors)
            cls.prompts = [(p, kind) for p, kind, _ in town.llm.calls]
            cls.steps = town.server.step

    @staticmethod
    def snapshot(town):
        server = town.server
        return {"step": server.step, "time": server.curr_time, "tiles": dict(server.personas_tile),
                "state": {n: json.dumps(persist.dump_state(p.scratch), sort_keys=True, default=str)
                          for n, p in server.personas.items()}}

    def test_nothing_raised_and_nothing_swallowed(self):
        self.assertEqual(self.errors, [])
        self.assertEqual(self.stop, [])  # health.refresh and the like print and carry on
        self.assertGreater(self.steps, 3000)

    def test_a_save_and_load_changes_nothing(self):
        self.assertEqual(self.after["step"], self.before["step"])
        self.assertEqual(self.after["time"], self.before["time"])
        self.assertEqual(self.after["tiles"], self.before["tiles"])
        for name, was in self.before["state"].items():
            self.assertEqual(self.after["state"][name], was, name)

    def test_the_run_met_the_holiday_and_asked_the_model(self):
        steps = [p for p, kind in self.prompts if "TIME:" in p]
        self.assertGreater(len(steps), 50)
        self.assertTrue(any("resmî tatil" in p for p in steps))

    def test_a_step_prompt_stays_under_its_ceiling(self):
        longest = max(len(p) for p, _ in self.prompts if "TIME:" in p)
        self.assertLessEqual(longest, STEP_PROMPT_MAX, longest)

    def test_no_prompt_has_a_wrong_ending_or_a_doubled_stop(self):
        bad = []
        for prompt, _ in self.prompts:
            for word, ending in NAME_ENDING.findall(prompt):
                if ending not in ENDINGS[word]:
                    bad.append(f"{word}'{ending}")
            bad += [prompt[max(0, m.start() - 30):m.end() + 30] for m in DOUBLE_STOP.finditer(prompt)]
        self.assertEqual(sorted(set(bad)), [])

    def test_no_prompt_holds_two_lines_that_contradict(self):
        clashes = [(one, other) for prompt, _ in self.prompts for one, other in CONTRADICTIONS
                   if re.search(one, prompt) and re.search(other, prompt)]
        self.assertEqual(clashes, [])


if __name__ == "__main__":
    unittest.main()
