"""Buffered playback on the page (main_script.html): the player holds a few steps ahead and plays
them at a tempo eased toward the buffer, so a busy backend shows as a slower walk instead of a
freeze and a jump; with nothing to play the bar says "düşünüyor…". The page's own functions
(tempo, update(), advanceSegment, pollMovements) run by node against a fake backend."""

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parents[3] / "environment/frontend_server/templates/home"
FUNCTIONS = ("tempoTarget", "easeTempo", "tileDuration", "advanceSegment", "pollMovements",
             "maybeRequestSimulation", "update", "setThinking", "lagPressure", "speedText", "speedLabel", "showSpeed",
             "noteModelWait")
CONSTS = ("PREFETCH", "TARGET_BUFFER", "BATCH_SIZE", "TEMPO_BUFFER", "TEMPO_MIN", "TEMPO_EASE_MS",
          "THINKING_AFTER_MS", "PAUSED_SIM_INTERVAL_MS", "LAG_EASE_FROM", "TILE_MS")


def player_code():
    """The page's playback constants and functions, cut out of main_script.html by name."""
    js = (TEMPLATES / "main_script.html").read_text(encoding="utf-8")
    parts = []
    for name in CONSTS:
        line = re.search(rf"^\tconst {name}\b.*$", js, re.M)
        assert line, name
        parts.append(line.group(0))
    for name in FUNCTIONS:
        start = re.search(rf"^\t(async )?function {name}\(", js, re.M)
        assert start, name
        end = js.index("\n\t}\n", start.start())
        parts.append(js[start.start():end + 3])
    return "\n".join(parts)


DRIVER = r"""
const vm = require("vm"), fs = require("fs");
const code = fs.readFileSync(process.argv[2], "utf8");
const tick = () => new Promise(r => setImmediate(r));
function page(backendSteps) {
  const backend = [];
  for (let i = 0; i < backendSteps; i++) backend.push(mv(i));
  const note = { hidden: true }, tempoNote = { hidden: true, textContent: "" };
  const sb = {
    console, Math, JSON, Promise,
    performance: { now: () => sb.clock }, Date: { now: () => sb.clock },
    setTimeout: f => setImmediate(f),
    document: { getElementById: id => (id === "thinking-note" ? note : id === "tempo-note" ? tempoNote : null) },
    fetch: async () => ({ json: async () => (backend.length
      ? { ...backend.shift(), queued: backend.length }  // the backend's /movements reply
      : { empty: true }) }),
    clock: 0, mainCamera: null, personas: {}, step: 0, playbackSpeed: 5, tempo: 1,
    isPaused: false, isSkipping: false, segment: null, movementQueue: [], pollInProgress: false,
    lastFrameTime: null, lastPausedSimRequest: 0, starvedMs: 0, webStarted: true,
    simulationActive: true, isSimulating: false, queuedMovements: 0, simDownUntil: 0,
    requests: [], skipFound: 0, modelWait: null,
    updateFollowOffset() {}, declutter() {}, idleAll() {}, tickBubbles() {}, isMenuOpen: () => false,
    requestSimulation: n => sb.requests.push(n),
    startSegment(movement) {  // the page's skip rule: stop (and pause) at a step with an action
      sb.segment = { movement, t: 0, spent: 0, minDur: 0 };
      if (sb.isSkipping && movement.meta.had_new_action) {
        sb.skipFound++; sb.isSkipping = false; sb.isPaused = true;
      }
    },
  };
  vm.runInNewContext(code + "\n;this.C = { PREFETCH, TARGET_BUFFER, BATCH_SIZE, TEMPO_BUFFER, LAG_STEP_MS, TILE_MS };", sb);
  sb.backend = backend; sb.note = note; sb.tempoNote = tempoNote;
  return sb;
}
function mv(i, action, wait) {
  return { persona: {}, meta: { step: i, had_new_action: !!action, ...(wait ? { model_wait: wait } : {}) } };
}
async function frames(sb, n, ms = 16) {
  for (let i = 0; i < n; i++) { sb.clock += ms; sb.update(sb.clock, ms); await tick(); }
}
(async () => {
  const out = {};
  // tempo curve
  const p0 = page(0);
  const C = p0.C;
  out.targets = [0, 1, 3, C.TEMPO_BUFFER, C.TEMPO_BUFFER + 1, C.TEMPO_BUFFER + C.BATCH_SIZE, 100]
    .map(b => p0.tempoTarget(b));
  out.mostHeld = C.PREFETCH + C.TARGET_BUFFER + C.BATCH_SIZE;
  out.mostHeldTarget = p0.tempoTarget(out.mostHeld);

  // paused: nothing walks or is fetched, the backend is still asked for steps about once a second
  let sb = page(5);
  sb.movementQueue = [mv(0)]; sb.segment = { movement: mv(9), t: 0.4, spent: 0, minDur: 0 };
  sb.isPaused = true;
  await frames(sb, 190);  // 3 s
  out.pause = { t: sb.segment.t, local: sb.movementQueue.length, backend: sb.backend.length,
    requests: sb.requests.length, thinkingHidden: sb.note.hidden };

  // empty buffer: the walk slows and "düşünüyor…" shows
  sb = page(0);
  await frames(sb, 60);
  out.empty = { tempo: sb.tempo, thinkingShown: !sb.note.hidden, requests: sb.requests.length };

  // not started (before Başlat, after Durdur): no model is awaited, so no slow walk and no "model bekleniyor"
  sb = page(0);
  sb.webStarted = false; sb.simulationActive = false;
  await frames(sb, 60);
  out.idle = { tempo: sb.tempo, noteShown: !sb.tempoNote.hidden, note: sb.tempoNote.textContent };

  // full buffer: the live count from /movements keeps the tempo up to TEMPO_MAX
  sb = page(40);
  sb.queuedMovements = 0;  // the last /simulate reply is old: the batch went on since
  await frames(sb, 400);
  out.full = { tempo: sb.tempo, queued: sb.queuedMovements, thinkingHidden: sb.note.hidden };

  // skipping with a short buffer runs at the playback speed, not slowed by the tempo
  sb = page(0);
  sb.tempo = 0.3; sb.isSkipping = true;
  sb.movementQueue = [mv(1), mv(2), mv(3, true)];
  let ms = 0;
  while (sb.skipFound === 0 && ms < 20000) { await frames(sb, 1); ms += 16; }
  out.skip = { ms, found: sb.skipFound, paused: sb.isPaused, tempo: sb.tempo };
  // the model's pace: a resident near the lag bound slows the walk before the backend holds
  out.pressure = [0, 6, 9, 12, 20].map(lag => p0.lagPressure({ lag, limit: 12 }));
  out.pressureNone = [p0.lagPressure(null), p0.lagPressure({ lag: 5, limit: 0 })];
  out.floorTarget = p0.tempoTarget(100, 1);
  out.floor = C.TILE_MS / 5 / C.LAG_STEP_MS;  // at x5 a step at the bound lasts LAG_STEP_MS
  out.stepMsAtBound = [1, 5, 50].map(v => { p0.playbackSpeed = v; return C.TILE_MS / v / p0.tempoTarget(100, 1); });
  p0.playbackSpeed = 5;
  out.speedTexts = [p0.speedText(5, 1), p0.speedText(5, 0.36)];
  // the /simulate reply's wait is newer than the steps the page holds: an older one never wins
  p0.noteModelWait({ lag: 12, limit: 12, step: 20 });
  p0.noteModelWait({ lag: 3, limit: 12, step: 15 });
  p0.noteModelWait(undefined);
  out.newestWait = p0.modelWait.lag;
  p0.noteModelWait({ lag: 0, limit: 12, step: 21 });
  out.newerWait = p0.modelWait.lag;

  // at the bound with a full hand of steps: the walk slows to the floor, the bar says why, and
  // the steps in hand cover a held step (one model call, ~8-15 s) without a stop
  sb = page(0);
  const held = { lag: 12, limit: 12 };
  for (let i = 0; i < C.PREFETCH + C.TARGET_BUFFER; i++) sb.movementQueue.push(mv(i, false, held));
  sb.modelWait = held;
  let played = 0;
  while ((sb.segment || sb.movementQueue.length) && played < 120000) { await frames(sb, 1); played += 16; }
  out.held = { coverMs: played, tempo: sb.tempo, note: sb.tempoNote.textContent, noteShown: !sb.tempoNote.hidden,
    stepMs: C.LAG_STEP_MS };
  console.log(JSON.stringify(out));
})();
"""


class PlayerScriptRunTest(unittest.TestCase):
    @classmethod
    def run_player(cls):
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node yok")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "p.js").write_text(player_code(), encoding="utf-8")
            (Path(tmp) / "d.js").write_text(DRIVER, encoding="utf-8")
            done = subprocess.run([node, "d.js", "p.js"], cwd=tmp, capture_output=True, text=True,
                                  timeout=60)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout.strip().splitlines()[-1])

    @classmethod
    def setUpClass(cls):
        cls.got = cls.run_player()

    def test_tempo_rises_with_the_buffer_and_tops_out_at_the_most_the_page_holds(self):
        t = self.got["targets"]
        self.assertEqual(t[0], 0.25)
        self.assertEqual(t, sorted(t))
        self.assertAlmostEqual(t[3], 1.0)  # at the buffer it aims for: normal speed
        self.assertGreater(t[4], 1.0)
        self.assertEqual(t[5], 1.3)  # one batch over the target: TEMPO_MAX
        self.assertEqual(t[-1], 1.3)
        self.assertEqual(self.got["mostHeldTarget"], 1.3)  # reachable, not a dead constant

    def test_paused_nothing_moves_but_steps_keep_coming(self):
        p = self.got["pause"]
        self.assertEqual(p["t"], 0.4)
        self.assertEqual((p["local"], p["backend"]), (1, 5))
        self.assertIn(p["requests"], (2, 3))  # about once a second over 3 s
        self.assertTrue(p["thinkingHidden"])

    def test_an_empty_buffer_slows_the_walk_and_says_thinking(self):
        e = self.got["empty"]
        self.assertLess(e["tempo"], 1.0)
        self.assertTrue(e["thinkingShown"])
        self.assertGreater(e["requests"], 0)

    def test_before_the_start_the_bar_says_no_model_wait(self):
        # 2026-12-09: the page opened with "5x → 1,6x · model bekleniyor" before Başlat was pressed
        i = self.got["idle"]
        self.assertEqual(i["tempo"], 1)
        self.assertFalse(i["noteShown"], i["note"])

    def test_a_full_buffer_plays_at_the_top_tempo_with_a_live_count(self):
        f = self.got["full"]
        self.assertGreater(f["tempo"], 1.2)
        self.assertGreater(f["queued"], 0)  # from /movements, not the stale /simulate count
        self.assertTrue(f["thinkingHidden"])

    def test_skipping_is_not_slowed_by_a_short_buffer(self):
        s = self.got["skip"]
        self.assertEqual(s["found"], 1)
        self.assertTrue(s["paused"])
        # three steps of one tile at speed 5 (480 ms each at tempo 1); tempo 0.3 would be ~4800
        self.assertLess(s["ms"], 3 * 480 + 100)


class ModelPaceTest(unittest.TestCase):
    """The clock follows the model: near the lag bound the walk slows (the page asks fewer
    steps), the bar shows the real speed, and the steps in hand outlast a held step."""

    @classmethod
    def setUpClass(cls):
        cls.got = PlayerScriptRunTest.run_player()

    def test_pressure_rises_from_half_the_bound_to_the_bound(self):
        self.assertEqual(self.got["pressure"], [0, 0, 0.5, 1, 1])
        self.assertEqual(self.got["pressureNone"], [0, 0])
        self.assertAlmostEqual(self.got["floorTarget"], self.got["floor"])
        # at the bound a step lasts LAG_STEP_MS at any chosen speed
        self.assertEqual([round(ms) for ms in self.got["stepMsAtBound"]], [10000, 10000, 10000])

    def test_the_newest_wait_wins(self):
        self.assertEqual((self.got["newestWait"], self.got["newerWait"]), (12, 0))

    def test_the_bar_shows_the_real_speed_only_when_slower(self):
        self.assertEqual(self.got["speedTexts"], ["", "5x → 1,8x · model bekleniyor"])

    def test_steps_in_hand_cover_a_held_step_at_the_bound(self):
        held = self.got["held"]
        # six steps in hand at the bound cover several held steps (each about one call)
        self.assertGreater(held["coverMs"], 3 * held["stepMs"])
        self.assertAlmostEqual(held["tempo"], self.got["floor"], places=3)
        self.assertTrue(held["noteShown"])
        self.assertIn("model bekleniyor", held["note"])


class ThinkingMarkTest(unittest.TestCase):
    def test_a_thinking_entry_marks_the_portrait(self):
        js = (TEMPLATES / "main_script.html").read_text(encoding="utf-8")
        self.assertIn('chipEl.classList.toggle("chip-thinking", !!personaData["thinking"])', js)
        css = (TEMPLATES.parents[1] / "static_dirs/css/style.css").read_text(encoding="utf-8")
        self.assertIn(".chip.chip-thinking::before", css)
        html = (TEMPLATES / "home.html").read_text(encoding="utf-8")
        self.assertIn('id="thinking-note"', html)


if __name__ == "__main__":
    unittest.main()
