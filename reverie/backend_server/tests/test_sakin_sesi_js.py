"""The page side of the resident voices, run by node (skipped where there is no node, e.g. the Docker
image): the voice block of main_script.html (off by default, no request below the zoom threshold, a
request above it, fading when zoomed out, loudness falling with the distance, one line and one
inner thought at a time) and the Ayarlar page script (the key field is emptied, only a mask is shown).
Stdlib only on purpose: it also runs with the host's python3."""

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parents[3] / "environment/frontend_server/templates/home"


def template_js(text):
    """What Django would render for these templates: urls and the token as plain strings."""
    text = re.sub(r"\{% url '(\w+)' %\}", lambda m: "/u/" + m.group(1), text)
    return text.replace("{{ csrf_token }}", "TOKEN")


def node_run(testcase, driver, code):
    node = shutil.which("node")
    if not node:
        testcase.skipTest("node yok")
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "driver.js").write_text(driver)
        (Path(tmp) / "block.js").write_text(code)
        done = subprocess.run([node, "driver.js", "block.js"], cwd=tmp, capture_output=True, text=True, timeout=60)
    if done.returncode != 0:
        testcase.fail(done.stderr[-2000:])
    return json.loads(done.stdout.strip().splitlines()[-1])


VOICE_DRIVER = r"""
const vm = require("vm");
const fs = require("fs");
const code = fs.readFileSync(process.argv[2], "utf8");
const tick = () => new Promise(r => setImmediate(r));
const settle = async () => { for (let i = 0; i < 8; i++) await tick(); };

function make(opts) {
  opts = opts || {};
  const store = new Map(Object.entries(opts.store || {}));
  const created = [];
  const sources = [];
  const gainsMade = [];
  const note = { textContent: "" };
  class Param { constructor(v) { this.value = v; this.targets = []; }
    setTargetAtTime(v) { this.targets.push(v); } }
  class Node { constructor(kind) { this.kind = kind; created.push(kind); this.connected = []; }
    connect(n) { this.connected.push(n); } }
  class Ctx {
    constructor() { this.state = "running"; this.currentTime = 0; this.destination = new Node("destination"); }
    resume() {}
    async decodeAudioData(buf) { return { decoded: buf }; }
    createBufferSource() { const n = new Node("source"); n.start = () => { n.started = true; }; n.stop = () => { n.stopped = true; };
      sources.push(n); return n; }
    createGain() { const n = new Node("gain"); n.gain = new Param(1); gainsMade.push(n); return n; }
    createStereoPanner() { const n = new Node("panner"); n.pan = new Param(0); return n; }
    createBiquadFilter() { const n = new Node("biquad"); n.frequency = { value: 0 }; return n; }
    createDelay() { const n = new Node("delay"); n.delayTime = { value: 0 }; return n; }
  }
  const fetches = [];
  const script = { reply: () => ({ ok: true, json: async () => ({}), arrayBuffer: async () => new ArrayBuffer(4) }) };
  const sandbox = {
    personas: opts.personas || { Ali: { x: 0, y: 0 }, Veli: { x: 0, y: 0 } },
    mainCamera: { midPoint: { x: 0, y: 0 }, width: 800, height: 600 },
    zoomLevel: 1,
    CSRF_TOKEN: "TOKEN",
    LLM_STATUS_URL: "/u/api_status",
    AudioContext: Ctx,
    document: { getElementById: id => (id === "voice-note" ? note : null), addEventListener() {} },
    localStorage: { getItem: k => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)) },
    fetch: async (url, init) => {
      fetches.push({ url, init, body: init && init.body ? JSON.parse(init.body) : null });
      if (url === "/u/api_status") return { json: async () => ({ voice: opts.status || null }) };
      return script.reply(fetches[fetches.length - 1]);
    },
    console,
  };
  vm.runInNewContext(code, sandbox);
  return { sb: sandbox, store, created, sources, fetches, note, script,
    gainsMade: () => gainsMade,
    voiceCalls: () => fetches.filter(f => f.url === "/u/api_voice") };
}
const mv = persona => ({ persona });
const say = (who, ids, partner) => ({ [who]: { chat: ids.map(id => [who, "satır " + id]), voice: { chat: ids } } });

(async () => {
  const out = {};
  // A: off by default: nothing queued, nothing requested, however close
  let e = make();
  out.a_on = e.sb.voiceOn();
  e.sb.zoomLevel = 2;
  e.sb.voiceQueueMovement(mv(say("Ali", ["id1"])));
  e.sb.voiceTick(250); await settle();
  out.a_fetch = e.voiceCalls().length;

  // pure loudness rule
  out.gain = {
    centre: e.sb.voiceGainFor(2, 0, 0).gain,
    half: e.sb.voiceGainFor(2, 0.4, 0).gain,
    edge: e.sb.voiceGainFor(2, 0.8, 0).gain,
    far_zoom: e.sb.voiceGainFor(1.25, 0, 0).gain,
    threshold: e.sb.voiceGainFor(1.5, 0, 0).gain,
    diag: e.sb.voiceGainFor(2, 0.6, 0.6).gain,
    left: e.sb.voiceGainFor(2, -0.4, 0).pan,
    right: e.sb.voiceGainFor(2, 0.4, 0).pan,
  };

  // B: on, but zoomed out: no request however many ticks; zoomed in: exactly one, with name + id only
  e = make({ store: { "claudeville.voice.on": "1" } });
  e.sb.voiceEnsureCtx();
  e.sb.zoomLevel = 1;
  e.sb.voiceQueueMovement(mv(say("Ali", ["id1"])));
  for (let i = 0; i < 6; i++) { e.sb.voiceTick(250); await settle(); }
  out.b_far_fetch = e.voiceCalls().length;
  e.sb.zoomLevel = 2;
  e.sb.voiceTick(250); await settle();
  out.b_near = e.voiceCalls().map(f => f.body);
  out.b_headers = e.voiceCalls()[0].init.headers;
  out.b_playing = e.sources.length === 1 && e.sources[0].started === true;
  out.b_gain = e.created.length > 0 ? e.sources[0].connected[0].gain.value : null;  // level 0.7 * loudness 1 (centre)

  // C: loudness follows the distance from the middle of the view while a line plays
  e.sb.personas.Ali.x = 100;  // 100 px right of the centre at zoom 2 on an 800 px view: 0.5 half views
  e.sb.voiceTick(250);
  const gainNode = e.sources[0].connected[0];
  out.c_target = gainNode.gain.targets[gainNode.gain.targets.length - 1];
  out.c_pan = gainNode.connected[0].pan.targets.slice(-1)[0];

  // D: zoomed out: it fades at once, is let go after a short silence, and nothing new is requested
  e.sb.zoomLevel = 1;
  e.sb.voiceTick(250);
  out.d_fade = gainNode.gain.targets[gainNode.gain.targets.length - 1];
  out.d_stopped_early = e.sources[0].stopped === true;
  for (let i = 0; i < 7; i++) e.sb.voiceTick(250);
  out.d_stopped = e.sources[0].stopped === true;
  const before = e.voiceCalls().length;
  e.sb.voiceQueueMovement(mv(say("Ali", ["id2"])));
  for (let i = 0; i < 6; i++) { e.sb.voiceTick(250); await settle(); }
  out.d_new_fetch = e.voiceCalls().length - before;
  // back in earshot within the time a line stays valid: it is requested then (and only then)
  e.sb.zoomLevel = 2; e.sb.personas.Ali.x = 0;
  e.sb.voiceTick(250); await settle();
  out.d_back_fetch = e.voiceCalls().length - before;

  // E: one speech line and one inner thought at a time; the thought is muffled and quieter
  e = make({ store: { "claudeville.voice.on": "1" } });
  e.sb.voiceEnsureCtx(); e.sb.zoomLevel = 2;
  const both = say("Ali", ["a1", "a2"]);
  both.Veli = { voice: { thought: { id: "t1", text: "iç ses" } } };
  e.sb.voiceQueueMovement(mv(both));
  e.sb.voiceTick(250); await settle();
  e.sb.voiceTick(250); await settle();
  out.e_requested = e.fetches.filter(f => f.url === "/u/api_voice").map(f => f.body.line);
  out.e_nodes = e.created.filter(k => k === "biquad" || k === "delay");
  out.e_gains = e.gainsMade().filter(g => g.connected.some(c => c.kind === "panner")).map(g => g.gain.value);
  // the second line waits until the first one ends
  e.sources[0].onended(); e.sb.voiceTick(250); await settle();
  out.e_after_end = e.fetches.filter(f => f.url === "/u/api_voice").map(f => f.body.line);

  // F: a resident out of earshot is skipped, not requested, while a near one is
  e = make({ store: { "claudeville.voice.on": "1" } });
  e.sb.voiceEnsureCtx(); e.sb.zoomLevel = 2;
  e.sb.personas.Veli.x = 900;
  const mixed = Object.assign(say("Veli", ["far1"]), say("Ali", ["near1"]));
  e.sb.voiceQueueMovement(mv(mixed));
  e.sb.voiceTick(250); await settle();
  out.f_requested = e.fetches.filter(f => f.url === "/u/api_voice").map(f => f.body.line);

  // G: the server says the budget is gone: no further request, and the note says why (as text)
  e = make({ store: { "claudeville.voice.on": "1" } });
  e.sb.voiceEnsureCtx(); e.sb.zoomLevel = 2;
  e.script.reply = () => ({ ok: false, json: async () => ({ reason: "budget" }) });
  e.sb.voiceQueueMovement(mv(say("Ali", ["g1", "g2"])));
  for (let i = 0; i < 4; i++) { e.sb.voiceTick(250); await settle(); }
  out.g_requests = e.fetches.filter(f => f.url === "/u/api_voice").length;
  out.g_note = e.note.textContent;

  // H: turned off while playing: sound stops, the queue is dropped
  e = make({ store: { "claudeville.voice.on": "1" } });
  e.sb.voiceEnsureCtx(); e.sb.zoomLevel = 2;
  e.sb.voiceQueueMovement(mv(say("Ali", ["h1"])));
  e.sb.voiceTick(250); await settle();
  e.store.set("claudeville.voice.on", "0");
  e.sb.voiceTick(250);
  out.h_stopped = e.sources[0].stopped === true;

  // I: no key on the server: the note names the reason, nothing is requested
  e = make({ store: { "claudeville.voice.on": "1" },
             status: { enabled: false, reason: "no_key", spent_chars: 0, budget_chars: 20000 } });
  await e.sb.voiceRefresh();
  out.i_note = e.note.textContent;
  console.log(JSON.stringify(out));
})();
"""


class VoiceBlockRunTest(unittest.TestCase):
    @classmethod
    def block(cls):
        src = template_js((TEMPLATES / "main_script.html").read_text())
        return "//" + src.split("// ---- voice:")[1].split("// ---- end voice")[0]

    @classmethod
    def setUpClass(cls):
        cls.got = None

    def run_node(self):
        if self.__class__.got is None:
            self.__class__.got = node_run(self, VOICE_DRIVER, self.block())
        return self.__class__.got

    def test_default_is_off_and_nothing_is_requested(self):
        got = self.run_node()
        self.assertFalse(got["a_on"])
        self.assertEqual(got["a_fetch"], 0)

    def test_loudness_rule(self):
        g = self.run_node()["gain"]
        self.assertEqual((g["centre"], g["half"], g["edge"]), (1, 0.5, 0))
        self.assertEqual((g["far_zoom"], g["threshold"], g["diag"]), (0, 1, 0))  # 0.85 from the middle: out of reach
        self.assertLess(g["left"], 0)
        self.assertGreater(g["right"], 0)

    def test_below_the_threshold_nothing_is_requested_above_it_one_call_with_a_name_and_a_line_id(self):
        got = self.run_node()
        self.assertEqual(got["b_far_fetch"], 0)
        self.assertEqual(got["b_near"], [{"name": "Ali", "line": "id1"}])  # no text, ever
        self.assertEqual(got["b_headers"]["X-CSRFToken"], "TOKEN")
        self.assertTrue(got["b_playing"])
        self.assertAlmostEqual(got["b_gain"], 0.7)

    def test_loudness_falls_with_the_distance_from_the_centre(self):
        got = self.run_node()
        self.assertAlmostEqual(got["c_target"], 0.7 * (1 - 0.5 / 0.8))
        self.assertGreater(got["c_pan"], 0)

    def test_zooming_out_fades_the_sound_and_asks_for_nothing_new(self):
        got = self.run_node()
        self.assertEqual(got["d_fade"], 0)
        self.assertFalse(got["d_stopped_early"])  # a short fade first, then the clip is let go
        self.assertTrue(got["d_stopped"])
        self.assertEqual(got["d_new_fetch"], 0)
        self.assertEqual(got["d_back_fetch"], 1)  # the line is still valid when the resident is heard again

    def test_one_line_and_one_inner_thought_at_a_time_the_thought_muffled(self):
        got = self.run_node()
        self.assertEqual(sorted(got["e_requested"]), ["a1", "t1"])
        self.assertEqual(got["e_after_end"].count("a2"), 1)
        self.assertEqual(got["e_nodes"], ["biquad", "delay"])
        self.assertAlmostEqual(min(got["e_gains"]), 0.7 * 0.55)
        self.assertAlmostEqual(max(got["e_gains"]), 0.7)

    def test_a_resident_out_of_earshot_is_not_requested(self):
        self.assertEqual(self.run_node()["f_requested"], ["near1"])

    def test_a_refusal_with_a_reason_stops_further_requests_and_is_shown_as_text(self):
        got = self.run_node()
        self.assertEqual(got["g_requests"], 1)
        self.assertIn("bütçe", got["g_note"])
        self.assertTrue(got["h_stopped"])
        self.assertIn("ELEVENLABS_API_KEY", got["i_note"])

    def test_block_never_touches_html_and_the_hook_is_in_place(self):
        block = self.block()
        self.assertNotIn("innerHTML", block)
        self.assertIn("textContent", block)
        self.assertNotIn("text:", block.split("async function voiceStart")[1].split("function voiceTick")[0])
        src = (TEMPLATES / "main_script.html").read_text()
        self.assertIn('voiceQueueMovement(movement);', src)
        self.assertNotIn("innerHTML", (TEMPLATES / "ayarlar.html").read_text())


AYARLAR_DRIVER = r"""
const vm = require("vm");
const fs = require("fs");
const code = fs.readFileSync(process.argv[2], "utf8");
const tick = () => new Promise(r => setImmediate(r));
const settle = async () => { for (let i = 0; i < 10; i++) await tick(); };
const SECRET = "sk_live_0123456789ABCDEFGHIJ";

class El {
  constructor(id, tag) { this.id = id; this.tag = tag || "div"; this.children = []; this.value = ""; this.checked = false;
    this.hidden = false; this.handlers = {}; this.attrs = {}; this._text = ""; this.focused = false; }
  get textContent() { return this.children.length ? this.children.map(c => c.textContent).join(" ") : this._text; }
  set textContent(v) { this._text = String(v); this.children = []; }
  addEventListener(t, f) { (this.handlers[t] = this.handlers[t] || []).push(f); }
  fire(t) { for (const f of this.handlers[t] || []) f.call(this, { type: t, target: this, preventDefault() {} }); }
  appendChild(c) { this.children.push(c); if (this.tag === "select" && this.value === "" && c.value !== undefined) this._first = this._first ?? c.value; return c; }
  replaceChildren() { this.children = []; this._text = ""; }
  setAttribute(k, v) { this.attrs[k] = v; }
  getAttribute(k) { return this.attrs[k]; }
  focus() { this.focused = true; }
  querySelectorAll(sel) { const out = []; const walk = n => { for (const c of n.children) { if (c.tag === sel) out.push(c); walk(c); } }; walk(this); return out; }
}
const ids = ["ay-provider", "ay-claude-row", "ay-claude-model", "ay-local-rows", "ay-base-url", "ay-local-model", "ay-ctx", "ay-conc",
  "ay-profile-list", "ay-pf-name", "ay-pf-kind", "ay-pf-base-url", "ay-pf-model", "ay-pf-key-env", "ay-pf-add", "ay-pf-msg", "ay-assign",
  "ay-voice-state", "ay-voice-on", "ay-voice-budget", "ay-voice-list", "ay-voice-save", "ay-voice-msg",
  "ay-key-list", "ay-key-form", "ay-key-name", "ay-key-value", "ay-key-save", "ay-key-msg"];
const els = {};
for (const id of ids) els[id] = new El(id, /^ay-(provider|claude-model|pf-kind)$/.test(id) ? "select" : (/-list$|-assign$/.test(id) ? "ul" : "div"));
els["ay-provider"].value = "claude"; els["ay-claude-model"].value = "haiku"; els["ay-pf-kind"].value = "openai";
els["ay-voice-budget"].value = "20000";

const store = new Map();
const server = { keys: {}, posts: [], deletes: [], voiceSettings: [] };
const status = { personas: ["Ali Yılmaz"], voice: { enabled: true, spent_chars: 12, budget_chars: 20000, model: "m", message: null } };
const keyRows = () => ["ELEVENLABS_API_KEY", "OPENCODE_API_KEY"].concat(Object.keys(server.keys).filter(k => !/^(ELEVENLABS|OPENCODE)_API_KEY$/.test(k)))
  .map(n => ({ name: n, stored: n in server.keys, last4: n in server.keys ? server.keys[n].slice(-4) : null, env: false }));
const reply = (status_, body) => ({ ok: status_ < 400, status: status_, json: async () => body });
const sandbox = {
  document: { getElementById: id => els[id], createElement: tag => new El("new", tag) },
  localStorage: { getItem: k => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)) },
  fetch: async (url, init) => {
    const method = (init && init.method) || "GET";
    const body = init && init.body ? JSON.parse(init.body) : null;
    if (url === "/u/api_status") return reply(200, status);
    if (url === "/u/api_voice_voices") return reply(200, { voices: [{ voice_id: "VOICEID123456", name: "Rachel", gender: "female" }], defaults: {} });
    if (url === "/u/api_voice_settings") { server.voiceSettings.push({ method, body, csrf: init.headers["X-CSRFToken"] }); return reply(200, status.voice); }
    if (url === "/u/api_secrets") {
      if (method === "GET") return reply(200, { keys: keyRows() });
      if (method === "POST") {
        server.posts.push({ body, csrf: init.headers["X-CSRFToken"] });
        if (!/^[A-Z][A-Z0-9_]*_API_KEY$/.test(body.name)) return reply(400, { message: "Anahtar adı BÜYÜK_HARF olmalı." });
        server.keys[body.name] = body.value; return reply(200, { keys: keyRows() });
      }
      if (method === "DELETE") { server.deletes.push(body); delete server.keys[body.name]; return reply(200, { keys: keyRows() }); }
    }
    throw new Error("unexpected " + method + " " + url);
  },
  console,
};
vm.runInNewContext(code, sandbox);
const dom = () => JSON.stringify(Object.values(els).map(e => e.textContent + "|" + e.value));
(async () => {
  const out = {};
  await settle();
  out.rows0 = els["ay-key-list"].children.map(c => c.textContent);
  // type a key and submit: the field is empty at once, the row shows a mask, the value is nowhere on the page
  els["ay-key-name"].value = "ELEVENLABS_API_KEY";
  els["ay-key-value"].value = SECRET;
  els["ay-key-form"].fire("submit");
  out.field_after_submit = els["ay-key-value"].value;  // before the answer even arrives
  await settle();
  out.rows1 = els["ay-key-list"].children.map(c => c.textContent);
  out.msg = els["ay-key-msg"].textContent;
  out.field = els["ay-key-value"].value;
  out.secret_in_dom = dom().includes(SECRET);
  out.secret_in_storage = [...store.values()].some(v => v.includes(SECRET));
  out.post = server.posts.map(p => ({ name: p.body.name, sent_value: p.body.value === SECRET, csrf: p.csrf }));
  out.field_type_is_password = fs.readFileSync(process.argv[3], "utf8").includes('id="ay-key-value" type="password"');
  // a refusal shows its reason, still empties the field and keeps the value out of the page
  els["ay-key-name"].value = "bad";
  els["ay-key-value"].value = SECRET;
  els["ay-key-form"].fire("submit");
  await settle();
  out.bad_msg = els["ay-key-msg"].textContent;
  out.bad_field = els["ay-key-value"].value;
  out.secret_in_dom2 = dom().includes(SECRET);
  // "Değiştir" fills the name and focuses the value field; "Sil" removes
  const row = els["ay-key-list"].children.find(c => c.textContent.startsWith("ELEVENLABS_API_KEY"));
  row.children[1].handlers.click[0]();
  out.change_name = els["ay-key-name"].value; out.change_focus = els["ay-key-value"].focused;
  row.children[2].handlers.click[0]();
  await settle();
  out.deletes = server.deletes;
  out.rows2 = els["ay-key-list"].children.map(c => c.textContent);
  // voice: the owner's choices go to localStorage and to the backend, with the token
  els["ay-voice-budget"].value = "5000";
  els["ay-voice-on"].checked = true;
  const sel = els["ay-voice-list"].querySelectorAll("select")[0];
  out.voice_select = sel ? sel.getAttribute("data-resident") : null;
  if (sel) sel.value = "VOICEID123456";
  els["ay-voice-save"].handlers.click[0]();
  await settle();
  out.voice_saved = JSON.parse(store.get("claudeville.voice"));
  out.voice_on = store.get("claudeville.voice.on");
  out.voice_posts = server.voiceSettings;
  out.voice_state = els["ay-voice-state"].textContent;
  // models: a profile goes into the same localStorage keys the town page reads
  els["ay-pf-name"].value = "opencode"; els["ay-pf-model"].value = "glm-5.3"; els["ay-pf-base-url"].value = "https://x/v1";
  els["ay-pf-key-env"].value = "OPENCODE_API_KEY";
  els["ay-pf-add"].onclick();
  out.profiles = JSON.parse(store.get("claudeville.llm.profiles"));
  out.pf_ok = [els["ay-pf-msg"].textContent, els["ay-pf-msg"].attrs["data-state"]];
  // the voice key must not become a model profile's key variable
  els["ay-pf-name"].value = "tuzak"; els["ay-pf-key-env"].value = "ELEVENLABS_API_KEY";
  els["ay-pf-add"].onclick();
  out.pf_refused = [els["ay-pf-msg"].textContent, els["ay-pf-msg"].attrs["data-state"],
    JSON.parse(store.get("claudeville.llm.profiles")).profiles.map(p => p.name)];
  console.log(JSON.stringify(out));
})();
"""


class AyarlarScriptRunTest(unittest.TestCase):
    def test_page_script(self):
        html = (TEMPLATES / "ayarlar.html").read_text()
        script = template_js(html.split('<script type="text/javascript">')[1].split("</script>")[0])
        node = shutil.which("node")
        if not node:
            self.skipTest("node yok")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "d.js").write_text(AYARLAR_DRIVER)
            (Path(tmp) / "b.js").write_text(script)
            (Path(tmp) / "page.html").write_text(html)
            done = subprocess.run([node, "d.js", "b.js", "page.html"], cwd=tmp, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        got = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(got["rows0"], ["ELEVENLABS_API_KEY · yok Gir", "OPENCODE_API_KEY · yok Gir"])
        self.assertEqual(got["field_after_submit"], "")
        self.assertEqual(got["field"], "")
        self.assertEqual(got["rows1"][0], "ELEVENLABS_API_KEY · kayıtlı ••••GHIJ Değiştir Sil")
        self.assertEqual(got["msg"], "Kaydedildi.")
        self.assertFalse(got["secret_in_dom"])
        self.assertFalse(got["secret_in_storage"])
        self.assertEqual(got["post"], [{"name": "ELEVENLABS_API_KEY", "sent_value": True, "csrf": "TOKEN"}])
        self.assertTrue(got["field_type_is_password"])
        self.assertEqual(got["pf_ok"], ["Profil kaydedildi: opencode", "ok"])
        self.assertIn("yalnız ses için ayrılmış", got["pf_refused"][0])
        self.assertEqual(got["pf_refused"][1:], ["err", ["opencode"]])
        self.assertEqual(got["bad_msg"], "Anahtar adı BÜYÜK_HARF olmalı.")
        self.assertEqual(got["bad_field"], "")
        self.assertFalse(got["secret_in_dom2"])
        self.assertEqual((got["change_name"], got["change_focus"]), ("ELEVENLABS_API_KEY", True))
        self.assertEqual(got["deletes"], [{"name": "ELEVENLABS_API_KEY"}])
        self.assertEqual(got["rows2"][0], "ELEVENLABS_API_KEY · yok Gir")
        self.assertEqual(got["voice_select"], "Ali Yılmaz")
        self.assertEqual(got["voice_saved"], {"budget_chars": 5000, "voices": {"Ali Yılmaz": "VOICEID123456"}})
        self.assertEqual(got["voice_on"], "1")
        self.assertEqual(got["voice_posts"][0]["csrf"], "TOKEN")
        self.assertIn("12 / 20000", got["voice_state"])
        self.assertEqual(got["profiles"]["profiles"][0]["key_env"], "OPENCODE_API_KEY")


if __name__ == "__main__":
    unittest.main()
