#!/usr/bin/env node
// Playback vs model pace, measured: the page's own player (cut out of main_script.html by name)
// runs with a real clock against the live backend (flask 127.0.0.1:5000 in the same container)
// for N minutes and writes one line a second (sim time, steps in hand, tempo, the backend's
// oldest wait for the model in steps, how long nothing has played) and a summary line at the end.
// No browser, no npm deps. With the fake model (reverie/dev_fake_llm.py, one call at a time):
//
//   docker compose run --rm -d --no-deps --name cv-tempo -e FAKE_LLM_DELAY_MEDIAN=8 \
//     -e FAKE_LLM_DELAY_P90=11 -e CLAUDEVILLE_LLM_CONCURRENCY=1 -e FAKE_LLM_ACT_MINUTES=15 \
//     claudeville sh -c 'exec python /app/reverie/dev_fake_llm.py'
//   docker exec cv-tempo node /app/tools/tempo_olc.js \
//     /app/environment/frontend_server/templates/home/main_script.html 10 /app/plans/tempo.jsonl
//   docker rm -f cv-tempo
//
// 2026-12-06 (6 residents, ~8 s a call): before the lag bound 20x real time, residents waited up
// to 131 steps; after it see README "The clock follows the model".
const vm = require("vm"), fs = require("fs");
const [, , SCRIPT, MINUTES, OUT] = process.argv;
const js = fs.readFileSync(SCRIPT, "utf8");
const CONSTS = ["PREFETCH", "TARGET_BUFFER", "BATCH_SIZE", "TEMPO_BUFFER", "TEMPO_MIN", "TEMPO_EASE_MS",
  "THINKING_AFTER_MS", "PAUSED_SIM_INTERVAL_MS", "LAG_EASE_FROM", "TILE_MS"];
const FUNCS = ["tempoTarget", "lagPressure", "easeTempo", "tileDuration", "advanceSegment", "pollMovements",
  "maybeRequestSimulation", "update", "setThinking", "requestSimulation", "noteModelWait", "speedText",
  "showSpeed"];
const parts = [];
for (const n of CONSTS) { const m = js.match(new RegExp(`^\\tconst ${n}\\b.*$`, "m")); if (m) parts.push(m[0]); }
for (const n of FUNCS) {
  const m = new RegExp(`^\\t(async )?function ${n}\\(`, "m").exec(js);
  if (!m) continue;
  const end = js.indexOf("\n\t}\n", m.index);
  parts.push(js.slice(m.index, end + 3));
}
const code = parts.join("\n");
const B = "http://127.0.0.1:5000";
let startId = "";
const out = fs.createWriteStream(OUT);
const sb = {
  console, Math, JSON, Promise, Number, String, Object, Array,
  performance, Date, setTimeout,
  document: { getElementById: () => null },
  CSRF_TOKEN: "",
  fetch: async (url, opts) => {
    const path = url.includes("simulate") ? "/simulate" : "/movements";
    const r = await fetch(B + path, { ...(opts || {}), headers: { "Content-Type": "application/json", "X-Start-Id": startId } });
    return r;
  },
  mainCamera: null, personas: {}, step: 0, playbackSpeed: 5, tempo: 1,
  isPaused: false, isSkipping: false, segment: null, movementQueue: [], pollInProgress: false,
  lastFrameTime: null, lastPausedSimRequest: 0, starvedMs: 0, webStarted: true,
  simulationActive: true, isSimulating: false, queuedMovements: 0, simDownUntil: 0, simulatedStep: 0,
  modelWait: null,
  updateFollowOffset() {}, declutter() {}, idleAll() {}, tickBubbles() {}, isMenuOpen: () => false,
  updateSimStatus() {}, showNightSkip() {}, setStarted() {}, refreshBudget() {}, showStartMessage() {},
  startSegment(movement) { sb.segment = { movement, t: 0, spent: 0, minDur: 0 }; sb.shown = movement; },
};
vm.runInNewContext(code + "\n;this.__get = () => ({segment, movementQueue, queuedMovements, tempo, starvedMs});", sb);

(async () => {
  const st = await (await fetch(B + "/start", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ base: "6", fresh: true }) })).json();
  startId = st.start_id || "";
  const t0 = Date.now(), end = t0 + Number(MINUTES) * 60000;
  let last = performance.now(), starved = 0, longest = 0, lastLog = 0;
  while (Date.now() < end) {
    await new Promise(r => setTimeout(r, 16));
    const now = performance.now();
    sb.update(now, now - last); last = now;
    const g = sb.__get();
    if (g.segment) { if (starved > longest) longest = starved; starved = 0; } else starved += 16;
    if (Date.now() - lastLog >= 1000) {
      lastLog = Date.now();
      let status = {};
      try { status = await (await fetch(B + "/status")).json(); } catch (e) {}
      const th = (status.buffer || {}).thinking || {};
      const sim = sb.shown ? sb.shown.meta.curr_time : null;
      out.write(JSON.stringify({ wall: (Date.now() - t0) / 1000, sim, step: sb.shown && sb.shown.meta.step,
        buffered: g.movementQueue.length + g.queuedMovements, tempo: +g.tempo.toFixed(3),
        lag: Math.max(0, ...Object.values(th)), thinking: Object.keys(th).length, starved_ms: starved,
        longest_ms: Math.max(longest, starved), calls: (status.llm || {}).calls }) + "\n");
    }
  }
  out.end();
  const rows = fs.readFileSync(OUT, "utf8").trim().split("\n").map(l => JSON.parse(l)).filter(r => r.sim);
  const lags = rows.map(r => r.lag).sort((a, b) => a - b);
  const t = r => Date.parse(r.sim.replace(/, (\d{4}), /, " $1 "));
  let sim = 0;  // sim seconds played, a skipped night left out
  for (let i = 1; i < rows.length; i++) { const d = (t(rows[i]) - t(rows[i - 1])) / 1000; if (d >= 0 && d < 600) sim += d; }
  console.log(JSON.stringify({ samples: rows.length, lag_median: lags[lags.length >> 1], lag_max: lags[lags.length - 1],
    longest_pause_s: Math.max(...rows.map(r => r.longest_ms)) / 1000,
    sim_per_real: +(sim / (rows[rows.length - 1].wall - rows[0].wall)).toFixed(2), calls: rows[rows.length - 1].calls }));
})();
