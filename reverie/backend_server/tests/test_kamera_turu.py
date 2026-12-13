"""Camera tour (?tur=1) on the page (main_script.html): every resident in turn by sorted name at zoom 2,
then a wide view with a slow pan over several points, then again. The page's own functions run by node
against a fake camera and fake timers. Without tur=1 nothing runs."""

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parents[3] / "environment/frontend_server/templates/home"
FUNCTIONS = ("setZoomLevel", "tourResident", "tourOverview", "tourLoop", "startTour")
CONSTS = ("TUR_PERSON_MS", "TUR_OVERVIEW_MS", "TUR_PATH")


def tour_code():
    js = (TEMPLATES / "main_script.html").read_text(encoding="utf-8")
    parts = []
    for name in CONSTS:
        line = re.search(rf"^\tconst {name}\b.*$", js, re.M)
        assert line, name
        parts.append(line.group(0))
    for name in FUNCTIONS:
        start = re.search(rf"^\tfunction {name}\(", js, re.M)
        assert start, name
        end = js.index("\n\t}\n", start.start())
        parts.append(js[start.start():end + 3])
    return "\n".join(parts)


DRIVER = r"""
const vm = require("vm"), fs = require("fs");
const code = fs.readFileSync(process.argv[2], "utf8");
function page(search, names) {
  const log = [], timers = [];
  const sb = {
    console, Math, Object, RegExp,
    location: { search },
    setTimeout: (f, ms) => { timers.push({ f, ms, at: sb.now + ms }); return timers.length; },
    document: { getElementById: () => null },
    cameraBounds: () => [0, 0, 1, 1], worldLabelShow() {},
    zoomLevel: 1, now: 0, personas: {}, mapBounds: { width: 1000, height: 800 },
    mainCamera: { width: 800, height: 600,
      setZoom: z => log.push("zoom " + z), setBounds() {},
      pan: (x, y, ms, ease) => log.push(["pan", x, y, ms, ease]) },
    selectPersona: n => log.push("select " + n),
    closeCard: () => log.push("close"),
  };
  for (const n of names) sb.personas[n] = {};
  vm.runInNewContext(code + "\n;this.C = { TUR_PERSON_MS, TUR_OVERVIEW_MS };", sb);
  sb.log = log; sb.timers = timers;
  sb.run = until => {  // fire timers in time order up to `until` ms
    for (;;) {
      timers.sort((a, b) => a.at - b.at);
      if (!timers.length || timers[0].at > until) return;
      const t = timers.shift(); sb.now = t.at; t.f();
    }
  };
  return sb;
}
const out = {};
{
  const sb = page("", ["b", "a"]);
  vm.runInNewContext("startTour()", sb);
  out.off = { log: sb.log.length, timers: sb.timers.length };
}
{
  const sb = page("?x=1&tur=1", ["Zed", "Abe", "Mia"]);
  vm.runInNewContext("startTour()", sb);
  const C = sb.C, cycle = 3 * C.TUR_PERSON_MS + C.TUR_OVERVIEW_MS;
  sb.run(cycle - 1);
  out.first = sb.log.slice();
  sb.log.length = 0;
  sb.run(cycle + 1);  // the loop restarts
  out.second = sb.log.slice();
  sb.personas.Abe = undefined; delete sb.personas.Abe; sb.personas.Kim = {};  // a new cast, picked up next loop
  sb.run(2 * cycle - 1); sb.log.length = 0;  // finish loop 2
  sb.run(3 * cycle - 1);
  out.third = sb.log.filter(x => typeof x === "string" && x.startsWith("select"));
}
{
  const sb = page("?tur=1", []);  // scene not ready: waits, then starts
  vm.runInNewContext("startTour()", sb);
  sb.run(1200); out.waiting = sb.log.length;
  sb.personas.Ann = {};
  sb.run(2000); out.started = sb.log.slice();
}
console.log(JSON.stringify(out));
"""


class CameraTourTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node yok")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "code.js").write_text(tour_code(), encoding="utf-8")
            (Path(tmp) / "driver.js").write_text(DRIVER, encoding="utf-8")
            done = subprocess.run([node, "driver.js", "code.js"], cwd=tmp, capture_output=True, text=True, timeout=60)
        if done.returncode != 0:
            raise AssertionError(done.stderr)
        cls.got = json.loads(done.stdout.strip().splitlines()[-1])

    def test_inactive_without_tur_param(self):
        self.assertEqual(self.got["off"], {"log": 0, "timers": 0})

    def test_visits_residents_by_sorted_name_at_zoom_two(self):
        log = self.got["first"]
        self.assertEqual([x for x in log if isinstance(x, str) and x.startswith("select")],
                         ["select Abe", "select Mia", "select Zed"])
        self.assertEqual(log[:2], ["zoom 2", "select Abe"])

    def test_overview_closes_card_zooms_out_and_pans_at_least_three_times(self):
        log = self.got["first"]
        i = log.index("close")
        self.assertEqual(log[i + 1], "zoom 0.75")
        pans = [x for x in log if isinstance(x, list)]
        self.assertGreaterEqual(len(pans), 3)
        self.assertTrue(all(p[4] == "Sine.easeInOut" for p in pans))
        self.assertGreaterEqual(sum(p[3] for p in pans), 25000 - 1)  # keeps moving the whole phase

    def test_loops_and_rereads_residents(self):
        self.assertEqual(self.got["second"][:2], ["zoom 2", "select Abe"])
        self.assertEqual(self.got["third"], ["select Kim", "select Mia", "select Zed"])

    def test_waits_for_personas(self):
        self.assertEqual(self.got["waiting"], 0)
        self.assertIn("select Ann", self.got["started"])
