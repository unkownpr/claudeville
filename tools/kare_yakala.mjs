#!/usr/bin/env node
// Frame capture + motion metrics for the Phaser simulator page (no npm deps).
//
// Launches host Brave headless with its own profile and opens the page. While
// it captures --frames PNGs (Page.captureScreenshot, every --png-every'th tick
// of --interval ms), an in-page hook records every persona sprite
// (x/y/frame/anim) after each Phaser render; Runtime.evaluate fetches them at
// the end. Screenshots under swiftshader take ~200-400 ms, so positions are
// sampled in the page, not between screenshots, and resampled onto the
// --interval grid for the metrics.
// Writes <out>/positions.json (args, metrics, grid samples) and prints metrics.
//
//   node tools/kare_yakala.mjs --url http://127.0.0.1:8765/simulator_home \
//     --out ~/.cache/claudeville/kareler/run1 --frames 60 --interval 100 \
//     --warmup 4000 --follow "Klaus Mueller" --zoom 2
//   pause mid-walk: --setup "setTimeout(() => { isPaused = true; }, 2000)"
//
// Only the Brave process this script started is killed (by PID); its profile
// dir under $TMPDIR is deleted on exit.

import { spawn } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";

const BRAVE = "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser";
const TILE = 32;
const EPS = 0.01; // px; below this a sprite did not move

function parseArgs(argv) {
  const a = {
    url: "http://127.0.0.1:8765/simulator_home",
    out: path.join(os.homedir(), ".cache/claudeville/kareler/capture"),
    frames: 60,
    interval: 100,
    warmup: 4000,
    pngEvery: 1,
    follow: "",
    zoom: 0,
    setup: "", // JS run in the page right before sampling starts
    angle: "swiftshader", // WebGL backend: swiftshader (CPU) or metal (host GPU)
    viewport: "", // exact CSS viewport "WxH" (Emulation), e.g. 1120x800
    width: 1000,
    height: 700,
    browser: process.env.E2E_BROWSER_PATH || BRAVE,
  };
  for (let i = 2; i < argv.length; i++) {
    const k = argv[i].replace(/^--/, "").replace(/-(\w)/g, (_, c) => c.toUpperCase());
    if (!(k in a)) throw new Error(`unknown option ${argv[i]}`);
    const v = argv[++i];
    a[k] = typeof a[k] === "number" ? Number(v) : v;
  }
  return a;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function freePort() {
  return new Promise((resolve, reject) => {
    const s = net.createServer();
    s.unref();
    s.on("error", reject);
    s.listen(0, "127.0.0.1", () => {
      const { port } = s.address();
      s.close(() => resolve(port));
    });
  });
}

class Cdp {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.id = 0;
    this.pending = new Map();
    this.listeners = new Map();
    this.ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        msg.error ? reject(new Error(msg.error.message)) : resolve(msg.result);
      } else if (msg.method && this.listeners.has(msg.method)) {
        for (const fn of [...this.listeners.get(msg.method)]) fn(msg.params);
      }
    };
  }
  open() {
    return new Promise((resolve, reject) => {
      this.ws.onopen = resolve;
      this.ws.onerror = () => reject(new Error("CDP websocket failed"));
    });
  }
  send(method, params = {}) {
    const id = ++this.id;
    this.ws.send(JSON.stringify({ id, method, params }));
    return new Promise((resolve, reject) => this.pending.set(id, { resolve, reject }));
  }
  on(method, fn) {
    this.listeners.set(method, [...(this.listeners.get(method) || []), fn]);
  }
  once(method) {
    return new Promise((resolve) => {
      const fn = (p) => {
        this.listeners.set(method, this.listeners.get(method).filter((f) => f !== fn));
        resolve(p);
      };
      this.on(method, fn);
    });
  }
  async eval(expression) {
    const r = await this.send("Runtime.evaluate", { expression, returnByValue: true });
    if (r.exceptionDetails) {
      throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    }
    return r.result.value;
  }
}

// Installed in the page. Logical tile: personaTile (new frontend) or
// movement_target / TILE (old frontend: pixel coords of the tile corner).
const INSTALL = `(() => {
  const sample = () => {
    const out = { t: performance.now(), step: typeof step !== "undefined" ? step : null, personas: {} };
    for (const [n, s] of Object.entries(personas)) {
      const b = s.getBounds();
      let tile = null;
      if (typeof personaTile !== "undefined" && personaTile[n]) tile = personaTile[n].slice();
      else if (typeof movement_target !== "undefined" && movement_target[n])
        tile = [movement_target[n][0] / ${TILE}, movement_target[n][1] / ${TILE}];
      const a = s.anims;
      // Latest movement entry of the new frontend (undefined in older ones)
      const d = (typeof lastPersonaData !== "undefined" && lastPersonaData[n]) || null;
      const desc = (d && d.description) || "";
      const bub = typeof speechBubbles !== "undefined" && speechBubbles[n];
      out.personas[n] = { x: s.x, y: s.y, frame: s.frame && s.frame.name,
        anim: a.currentAnim ? a.currentAnim.key : null, playing: a.isPlaying,
        feetX: b.centerX, feetY: b.bottom, tile, depth: s.depth,
        lying: s.poseKind ? s.poseKind === "lying" : (!!s.isCropped || s.rotation !== 0),
        pose: s.poseKind || null,
        seat: s.seatOn ? [s.seatOn.x, s.seatOn.y, s.seatOn.dir] : null,
        pron: d ? d.pronunciatio : null, action: desc.split("@")[0],
        obj: (desc.split("@")[1] || "").split(":").pop().trim(),
        chatWith: (d && d.chatting_with) || null, chatLen: d && d.chat ? d.chat.length : 0,
        lastLine: d && d.chat && d.chat.length ? d.chat[d.chat.length - 1] : null,
        bubble: bub && bub.visible ? bub.text : null };
    }
    return out;
  };
  window.__kare = { samples: [] };
  game.events.on("postrender", () => window.__kare.samples.push(sample()));
  return performance.now();
})()`;

const isWalking = (p) => p.playing && /-walk$/.test(p.anim || "");
// Asleep in bed by the data: sleep emoji or "uyu/uzan" (not "kalk/uyan"), at a bed
const isAsleep = (p) => p.obj === "bed" && (/😴|💤|🛌/u.test(p.pron || "") ||
  (/uyu|uzan/i.test(p.action || "") && !/kalk|uyan/i.test(p.action || "")));
// Seated by the data: at a seat object or a sitting verb, no standing verb
const SEAT_OBJECTS = new Set(["desk", "computer desk", "library table", "cafe customer seating",
  "bar customer seating", "classroom student seating", "common room table",
  "common room sofa", "library sofa", "garden chair", "piano"]);
const isSeatedAction = (p) => !isAsleep(p) && !/ayakta|kalk|düzelt|temizl|sil(iyor|ip)|topl|bırak/i.test(p.action || "") &&
  (SEAT_OBJECTS.has(p.obj) || /otur(?!ma alan)|kanepe|piyano\S* çal/i.test(p.action || ""));
const DIRS = ["d", "l", "r", "u"]; // spritesheet rows: frames 0-2, 3-5, 6-8, 9-11

// Sleep pose, conversation (distance, facing, bubbles) and idle stillness.
export function lifeMetrics(grid, interval) {
  let asleep = 0, upright = 0, talk = 0, facingOk = 0, still = {}, seatedAct = 0, seatedShown = 0, shared = 0;
  let seatedPose = 0, seatedFacing = 0, seatedTurns = 0;
  const seats = {}, lastSeated = {};
  const dists = [], events = [];
  const lastLen = {};
  for (let i = 0; i < grid.length; i++) {
    const P = grid[i].personas;
    for (const [n, p] of Object.entries(P)) {
      if (p.pron === undefined) continue;
      if (isAsleep(p) && !isWalking(p)) { asleep++; if (!p.lying) upright++; }
      if (isSeatedAction(p) && !isWalking(p)) { seatedAct++; if (p.pose === "seated") seatedShown++; }
      // Seated: frame row is the seat's facing, and it never turns (no glances)
      if (p.pose === "seated" && p.seat) {
        seatedPose++;
        if (DIRS[Math.floor(p.frame / 3)] === p.seat[2]) seatedFacing++;
        const k = p.seat.join(",");
        if (lastSeated[n] && lastSeated[n].k === k && lastSeated[n].frame !== p.frame) seatedTurns++;
        lastSeated[n] = { k, frame: p.frame };
        (seats[n] || (seats[n] = new Set())).add(k);
      } else delete lastSeated[n];
      for (const [m, o] of Object.entries(P)) {
        if (m > n && p.tile && o.tile && p.tile[0] === o.tile[0] && p.tile[1] === o.tile[1] &&
            Math.hypot(p.x - o.x, p.y - o.y) < 4) shared++;
      }
      const q = p.chatWith && P[p.chatWith];
      if (q && p.tile && q.tile) {
        talk++;
        dists.push(Math.max(Math.abs(p.tile[0] - q.tile[0]), Math.abs(p.tile[1] - q.tile[1])));
        const dx = q.x - p.x, dy = q.y - p.y;
        const want = Math.abs(dx) > Math.abs(dy) ? (dx > 0 ? "r" : "l") : (dy > 0 ? "d" : "u");
        if (!isWalking(p) && typeof p.frame === "number" && DIRS[Math.floor(p.frame / 3)] === want) facingOk++;
      }
      const key = [n, p.chatWith || ""].sort().join("|");
      if (p.chatLen > (lastLen[key] || 0) && p.lastLine) {
        events.push({ i, line: p.lastLine[1], speaker: p.lastLine[0] });
      }
      lastLen[key] = p.chatLen;
      // longest identical pose while awake, idle and not talking
      const sig = `${p.frame}|${p.x.toFixed(1)}|${p.y.toFixed(1)}`;
      const st = still[n] || (still[n] = { sig: null, run: 0, max: 0 });
      if (!isWalking(p) && !isAsleep(p) && !p.chatWith && sig === st.sig) st.run++;
      else st.run = 0;
      st.sig = sig;
      st.max = Math.max(st.max, st.run);
    }
  }
  const seen = new Set();
  let lines = 0, bubbled = 0;
  for (const e of events) {
    const k = e.speaker + "|" + e.line;
    if (seen.has(k)) continue;
    seen.add(k);
    lines++;
    const head = String(e.line).slice(0, 20);
    const hit = grid.slice(e.i, e.i + 4).some((g) =>
      Object.values(g.personas).some((p) => p.bubble && p.bubble.startsWith(head)));
    if (hit) bubbled++;
  }
  dists.sort((a, b) => a - b);
  return {
    asleep_samples: asleep,
    asleep_upright_pct: asleep ? +((100 * upright) / asleep).toFixed(1) : null,
    seated_action_samples: seatedAct,
    seated_shown_pct: seatedAct ? +((100 * seatedShown) / seatedAct).toFixed(1) : null,
    seated_facing_seat_pct: seatedPose ? +((100 * seatedFacing) / seatedPose).toFixed(1) : null,
    seated_turns: seatedTurns,
    seats: Object.fromEntries(Object.entries(seats).map(([n, v]) => [n, [...v]])),
    same_tile_overdrawn_pairs: shared,
    talk_samples: talk,
    talker_distance_tiles: dists.length
      ? { min: dists[0], median: dists[Math.floor(dists.length / 2)], max: dists[dists.length - 1] } : null,
    facing_partner_pct: talk ? +((100 * facingOk) / talk).toFixed(1) : null,
    new_chat_lines: lines,
    new_lines_with_bubble: bubbled,
    longest_identical_idle_s: Object.fromEntries(
      Object.entries(still).map(([n, st]) => [n, +((st.max * interval) / 1000).toFixed(1)])),
  };
}

// Latest render sample at or before each grid tick.
export function toGrid(samples, start, interval, frames) {
  const grid = [];
  let j = 0;
  for (let k = 0; k < frames; k++) {
    const T = start + k * interval;
    while (j + 1 < samples.length && samples[j + 1].t <= T) j++;
    if (samples[j] && samples[j].t <= T) grid.push({ ...samples[j], i: k, tick: T });
  }
  return grid;
}

export function metrics(grid, render) {
  let pairs = 0, moving = 0, inPlace = 0, maxJump = 0, maxJump100 = 0, renderMax = 0, stalled = 0;
  const jumps100 = [];
  const offsets = {};
  for (let i = 1; i < grid.length; i++) {
    const a = grid[i - 1], b = grid[i];
    // Same render picked twice (the page rendered nothing for a whole tick,
    // e.g. during a screenshot): no evidence either way, skip.
    if (b.t === a.t) { stalled++; continue; }
    // px per 100 ms of real time between the two rendered samples
    const dt = b.t - a.t;
    for (const [n, p] of Object.entries(b.personas)) {
      const q = a.personas[n];
      if (!q) continue;
      pairs++;
      const d = Math.hypot(p.x - q.x, p.y - q.y);
      if (d > EPS) {
        moving++;
        maxJump = Math.max(maxJump, d);
        const j = (d * 100) / dt;
        jumps100.push(j);
        maxJump100 = Math.max(maxJump100, j);
      } else if (isWalking(p)) {
        inPlace++;
      }
      if (d <= EPS && !isWalking(p) && !p.lying && p.tile) {
        const key = `${Math.round(p.feetX - (p.tile[0] * TILE + TILE / 2))},${Math.round(
          p.feetY - (p.tile[1] * TILE + TILE))}`;
        offsets[key] = (offsets[key] || 0) + 1;
      }
    }
  }
  for (let i = 1; i < render.length; i++) {
    for (const [n, p] of Object.entries(render[i].personas)) {
      const q = render[i - 1].personas[n];
      if (q) renderMax = Math.max(renderMax, Math.hypot(p.x - q.x, p.y - q.y));
    }
  }
  jumps100.sort((x, y) => x - y);
  const span = render.length > 1 ? render[render.length - 1].t - render[0].t : 0;
  return {
    grid_frames: grid.length,
    stalled_ticks_skipped: stalled,
    persona_pairs: pairs,
    moving_pairs: moving,
    max_jump_px: +maxJump.toFixed(2),
    max_jump_px_per_100ms: +maxJump100.toFixed(2),
    p95_jump_px_per_100ms: jumps100.length
      ? +jumps100[Math.floor(jumps100.length * 0.95)].toFixed(2) : 0,
    walking_in_place_pairs: inPlace,
    walking_in_place_pct: pairs ? +((100 * inPlace) / pairs).toFixed(1) : 0,
    rest_feet_minus_tile_offsets: offsets,
    render_frames: render.length,
    render_fps: span ? +((1000 * (render.length - 1)) / span).toFixed(1) : 0,
    max_jump_px_per_render_frame: +renderMax.toFixed(2),
  };
}

async function main() {
  const a = parseArgs(process.argv);
  fs.mkdirSync(a.out, { recursive: true });
  const port = await freePort();
  const tmp = process.env.TMPDIR || os.tmpdir();
  const profile = fs.mkdtempSync(path.join(tmp, `kare_yakala_${process.pid}_`));
  const brave = spawn(a.browser, [
    "--headless=new", `--remote-debugging-port=${port}`, `--use-angle=${a.angle}`,
    ...(a.angle === "swiftshader" ? ["--enable-unsafe-swiftshader"] : []),
    `--user-data-dir=${profile}`,
    `--window-size=${a.width},${a.height}`, "--no-first-run", "--no-default-browser-check",
    "--hide-scrollbars", "--mute-audio", "about:blank",
  ], { stdio: "ignore" });
  console.error(`brave pid ${brave.pid}, CDP port ${port}, profile ${profile}`);

  let cdp;
  try {
    let target;
    for (let i = 0; i < 100 && !target; i++) {
      await sleep(200);
      try {
        const list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
        target = list.find((t) => t.type === "page");
      } catch { /* not up yet */ }
    }
    if (!target) throw new Error("Brave did not expose a page target");
    cdp = new Cdp(target.webSocketDebuggerUrl);
    await cdp.open();
    await cdp.send("Page.enable");
    await cdp.send("Runtime.enable");
    await cdp.send("Network.enable");
    if (a.viewport) {
      const [w, h] = a.viewport.split("x").map(Number);
      await cdp.send("Emulation.setDeviceMetricsOverride",
        { width: w, height: h, deviceScaleFactor: 1, mobile: false });
    }
    const errors = [];
    cdp.on("Runtime.exceptionThrown", (p) =>
      errors.push(p.exceptionDetails.exception?.description || p.exceptionDetails.text));
    cdp.on("Runtime.consoleAPICalled", (p) => {
      if (p.type === "error" || p.type === "warning") {
        errors.push(`console.${p.type}: ` + p.args.map((x) => x.value ?? x.description).join(" "));
      }
    });
    const urls = new Map();
    cdp.on("Network.requestWillBeSent", (p) => urls.set(p.requestId, p.request.url));
    cdp.on("Network.loadingFailed", (p) =>
      errors.push(`load failed ${p.errorText}: ${urls.get(p.requestId)}`));
    cdp.on("Network.responseReceived", (p) => {
      if (p.response.status >= 400) errors.push(`HTTP ${p.response.status}: ${p.response.url}`);
    });
    const loaded = cdp.once("Page.loadEventFired");
    await cdp.send("Page.navigate", { url: a.url });
    await loaded;
    let ready = false;
    for (let i = 0; i < 300 && !ready; i++) {
      ready = await cdp.eval(
        "typeof personas !== 'undefined' && Object.keys(personas).length > 0 && !!mainCamera");
      if (!ready) await sleep(200);
    }
    if (!ready) throw new Error(`personas never appeared; page errors: ${errors.join(" | ")}`);
    if (a.zoom) await cdp.eval(`mainCamera.setZoom(${a.zoom}); true`);
    if (a.follow) {
      await cdp.eval(`(() => { const p = personas[${JSON.stringify(a.follow)}];
        if (!p) throw new Error("no persona ${a.follow}"); mainCamera.startFollow(p, true); return true; })()`);
    }
    await sleep(a.warmup);
    if (a.setup) await cdp.eval(`(() => { ${a.setup}; return true; })()`);

    const start = await cdp.eval(INSTALL);
    const t0 = Date.now();
    for (let i = 0; i < a.frames; i++) {
      const wait = t0 + i * a.interval - Date.now();
      if (wait > 0) await sleep(wait);
      if (i % a.pngEvery === 0) {
        const shot = await cdp.send("Page.captureScreenshot", { format: "png" });
        fs.writeFileSync(path.join(a.out, `kare_${String(i).padStart(3, "0")}.png`),
          Buffer.from(shot.data, "base64"));
      }
    }
    const left = t0 + a.frames * a.interval - Date.now();
    if (left > 0) await sleep(left);
    const render = await cdp.eval("window.__kare.samples");
    const grid = toGrid(render, start, a.interval, a.frames);
    const m = metrics(grid, render);
    Object.assign(m, lifeMetrics(grid, a.interval));
    m.page_errors = errors;
    m.info = await cdp.eval("window.__kareInfo || null"); // set by --setup if wanted
    fs.writeFileSync(path.join(a.out, "positions.json"),
      JSON.stringify({ args: a, metrics: m, samples: grid }, null, 1));
    console.log(JSON.stringify(m, null, 2));
  } finally {
    try { if (cdp) await Promise.race([cdp.send("Browser.close"), sleep(2000)]); } catch { /* gone */ }
    if (brave.exitCode === null) {
      brave.kill("SIGTERM");
      for (let i = 0; i < 25 && brave.exitCode === null; i++) await sleep(200);
      if (brave.exitCode === null) brave.kill("SIGKILL");
    }
    await sleep(300);
    fs.rmSync(profile, { recursive: true, force: true });
  }
}

if (import.meta.url === `file://${process.argv[1]}`) {
  // exit explicitly: an open CDP socket would keep Node alive
  main().then(() => process.exit(0), (e) => {
    console.error(e.stack || String(e));
    process.exit(1);
  });
}
