"""Buffered playback on the page (main_script.html): the player holds a few steps ahead and plays
them at a tempo eased toward the buffer, so a busy backend shows as a slower walk instead of a
freeze and a jump; with nothing to play the bar says "düşünüyor…". Run by node."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


class TempoScriptRunTest(unittest.TestCase):
    """The page's tempo block (main_script.html), run by node."""

    TEMPLATES = Path(__file__).resolve().parents[3] / "environment/frontend_server/templates/home"
    DRIVER = r"""
const vm = require("vm"), fs = require("fs");
const sb = {};
vm.runInNewContext(fs.readFileSync(process.argv[2], "utf8") +
  "\n;this.api = { tempoTarget, easeTempo, TEMPO_MIN, TEMPO_MAX, TEMPO_BUFFER };", sb);
const { tempoTarget, easeTempo } = sb.api;
const out = { targets: [0, 1, 2, 4, 8, 100].map(tempoTarget) };
// 2 s with nothing buffered, 16 ms frames: the tempo glides down, no frame jumps far
let t = 1, maxStep = 0; const path = [];
for (let i = 0; i < 125; i++) { const n = easeTempo(t, 0, 16); maxStep = Math.max(maxStep, Math.abs(n - t)); t = n; if (i % 25 === 0) path.push(t); }
out.down = path; out.downEnd = t; out.maxStep = maxStep;
// a player fed one step every 1.2 s at 5x (480 ms a step at tempo 1): it slows instead of
// running dry and waiting; the longest wait with nothing to play is recorded
let tempo = 1, buf = 4, sinceMade = 0, left = 0, idle = 0, idleMax = 0;
for (let ms = 0; ms < 120000; ms += 16) {
  sinceMade += 16; if (sinceMade >= 1200) { sinceMade = 0; buf++; }
  tempo = easeTempo(tempo, buf, 16);
  if (left <= 0 && buf > 0) { buf--; left = 480 / tempo; idle = 0; }
  if (left > 0) left -= 16; else { idle += 16; idleMax = Math.max(idleMax, idle); }
}
out.feedTempo = tempo; out.idleMax = idleMax;
console.log(JSON.stringify(out));
"""

    def test_tempo_follows_the_buffer_smoothly_and_a_slow_backend_plays_without_stalls(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node yok")
        js = (self.TEMPLATES / "main_script.html").read_text()
        block = js.split("// ---- playback tempo")[1].split("// ---- end playback tempo")[0]
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "b.js").write_text(block, encoding="utf-8")
            (Path(tmp) / "d.js").write_text(self.DRIVER, encoding="utf-8")
            done = subprocess.run([node, "d.js", "b.js"], cwd=tmp, capture_output=True, text=True,
                                  timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(got["targets"][0], 0.25)
        self.assertAlmostEqual(got["targets"][3], 1.0)
        self.assertEqual(got["targets"][-1], 1.3)
        self.assertEqual(got["targets"], sorted(got["targets"]))
        self.assertEqual(got["down"], sorted(got["down"], reverse=True))
        self.assertLess(got["downEnd"], 0.5)  # 2 s is ~1.3 easing times: most of the way down
        self.assertLess(got["maxStep"], 0.02)  # eased: no visible jump between frames
        self.assertLess(got["feedTempo"], 0.6)  # slowed toward the backend's pace
        self.assertLess(got["idleMax"], 2000)  # never a 2 s stop with nothing to play

    def test_the_player_uses_the_tempo_and_shows_the_thinking_mark(self):
        js = (self.TEMPLATES / "main_script.html").read_text()
        self.assertIn("return 2400 / playbackSpeed / tempo;", js)
        self.assertIn("tempo = easeTempo(tempo, movementQueue.length + queuedMovements, ms);", js)
        html = (self.TEMPLATES / "home.html").read_text()
        self.assertIn('id="thinking-note"', html)
        self.assertIn("düşünüyor…", html)



if __name__ == "__main__":
    unittest.main()
