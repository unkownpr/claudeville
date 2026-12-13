"""YouTube donations on the pages: the banner script (bagis_script.html) run by node against a fake
DOM, the feed hook in outside_script.html, the Ayarlar YouTube section, and the Django proxy views."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[3]
FRONTEND = REPO / "environment" / "frontend_server"
sys.path.insert(0, str(FRONTEND))
sys.path.insert(0, str(REPO / "reverie"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "frontend_server.settings")

import django  # noqa: E402

django.setup()

from django.template.loader import render_to_string  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment, teardown_test_environment  # noqa: E402

from tests.test_django import backend_reply, start_session  # noqa: E402
from tests.test_outside_page import ShowScriptRunTest  # noqa: E402

CTX = {"persona_names": [("Ayşe Demir", "Ayşe Demir")]}


def setUpModule():
    setup_test_environment()


def tearDownModule():
    teardown_test_environment()


def node_run(files, driver):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node yok")
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in files.items():
            (Path(tmp) / name).write_text(text, encoding="utf-8")
        (Path(tmp) / "driver.js").write_text(driver, encoding="utf-8")
        done = subprocess.run([node, "driver.js"] + list(files), cwd=tmp, capture_output=True, text=True, timeout=60)
    if done.returncode != 0:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout.strip().splitlines()[-1])


BANNER_DRIVER = r"""
const vm = require("vm"), fs = require("fs");
const code = fs.readFileSync(process.argv[2], "utf8").replace(/^\s*<script[^>]*>/, "").replace(/<\/script>\s*$/, "");
class El {
  constructor() { this.style = {}; this.children = []; this._text = ""; this.hidden = false; this.attrs = {}; }
  set textContent(v) { this._text = String(v); } get textContent() { return this._text; }
  set innerHTML(v) { throw new Error("innerHTML used"); }
  setAttribute(k, v) { this.attrs[k] = v; }
  appendChild(c) { this.children.push(c); return c; }
}
const body = new El(), timers = [], fetches = [], shakes = [], starts = [], store = { "claudeville.voice.on": "1" };
const sandbox = {
  document: { createElement: () => new El(), body },
  window: { cvKamera: () => ({ shake: (ms, f) => shakes.push([ms, f]) }) },
  localStorage: { getItem: k => (k in store ? store[k] : null) },
  CSRF_TOKEN: "tok",
  setTimeout: (f, ms) => { timers.push({ f, ms }); return timers.length; },
  fetch: async (url, init) => { fetches.push({ url, body: JSON.parse(init.body), csrf: init.headers["X-CSRFToken"] });
    return { ok: true, arrayBuffer: async () => new ArrayBuffer(4) }; },
  AudioContext: class { constructor() { this.state = "running"; this.destination = {}; }
    decodeAudioData(b) { return Promise.resolve({}); }
    createBufferSource() { const s = { connect() {}, start() { starts.push(s); } }; return s; } },
  console,
};
vm.runInNewContext(code, sandbox);
const bagis = sandbox.window.bagisGoster;
const settle = async () => { for (let i = 0; i < 20; i++) await new Promise(r => setImmediate(r)); };
const band = () => body.children[0];
const view = () => ({ hidden: band().hidden, main: band().children[0].textContent, effect: band().children[1].textContent,
  msg: band().children[2].textContent, msgDisplay: band().children[2].style.display });
const fire = () => timers.shift().f();
const item = o => Object.assign({ type: "bagis", ad: "Ali", tutar_tl: 50, kademe: "tesekkur", mesaj: null, hedef: null, ses: null }, o);
const out = {};
(async () => {
  // queue: three donations go one after another, each for 8 s
  bagis(item({ ad: "A", tutar_tl: 10 })); bagis(item({ ad: "B", tutar_tl: 20 })); bagis(item({ ad: "C", tutar_tl: 30 }));
  out.q = [view().main]; out.ms = timers[0].ms;
  fire(); out.q.push(view().main); fire(); out.q.push(view().main); fire();
  out.after_last = view().hidden;
  // no message: no message line
  bagis(item({ ad: "D", mesaj: null })); out.nomsg = view(); fire();
  bagis(item({ ad: "E", mesaj: "Selam" })); out.msg = view(); fire();
  // XSS: the viewer's text stays text
  const evil = "<img src=x onerror=alert(1)>";
  bagis(item({ ad: evil, mesaj: evil })); out.xss = view(); out.evil = evil; fire();
  // tiers and Turkish suffixes
  bagis(item({ kademe: "telefon", hedef: "Nermin Kaya" })); out.tel1 = view().effect; fire();
  bagis(item({ kademe: "telefon", hedef: "Ali Yıldız" })); out.tel2 = view().effect; fire();
  bagis(item({ kademe: "hediye", hedef: "Ayşe Demir" })); out.hed = view().effect; fire();
  bagis(item({ kademe: "gok" })); out.gok = view().effect; fire();
  bagis(item({ kademe: "kutlama" })); out.kut = view(); out.kut_bg = band().style.background; fire();
  // shake only on felaket
  out.shakes_before = shakes.length;
  bagis(item({ kademe: "felaket", olay: "Köyü sel bastı!" })); out.fel = view().effect; out.shakes = shakes.slice(); fire();
  bagis(item({ kademe: "gok" })); out.shakes_after = shakes.length; fire();
  // malformed input is dropped
  const n = timers.length; bagis({ type: "say" }); bagis(null); bagis({ type: "bagis" }); out.dropped = timers.length === n;
  // voice: one clip at a time
  const ses = l => ({ name: "Gökten Ses", line: l });
  bagis(item({ ad: "V1", ses: ses("l1") })); bagis(item({ ad: "V2", ses: ses("l2") }));
  await settle(); out.f1 = fetches.map(f => f.body.line); out.csrf = fetches[0].csrf; out.url = fetches[0].url;
  fire(); await settle();                     // band 2 shows, clip 1 still playing
  out.f2 = fetches.map(f => f.body.line); out.starts2 = starts.length;
  starts[0].onended(); await settle();        // clip 1 ended: clip 2 may go
  out.f3 = fetches.map(f => f.body.line);
  starts[1].onended(); await settle(); fire();
  // voice off: banner yes, no request
  store["claudeville.voice.on"] = "0"; const c = fetches.length;
  bagis(item({ ses: ses("l3") })); await settle(); out.off = fetches.length === c; out.off_band = !band().hidden; fire();
  console.log(JSON.stringify(out));
})();
"""


def banner():
    return node_run({"page.html": render_to_string("home/bagis_script.html", {})}, BANNER_DRIVER)


class BannerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.got = banner()

    def test_queue_in_order_8s_and_hides(self):
        self.assertEqual(self.got["q"], ["A · 10 TL", "B · 20 TL", "C · 30 TL"])
        self.assertEqual(self.got["ms"], 8000)
        self.assertTrue(self.got["after_last"])

    def test_no_message_no_line(self):
        self.assertEqual(self.got["nomsg"]["msg"], "")
        self.assertEqual(self.got["nomsg"]["msgDisplay"], "none")
        self.assertEqual(self.got["msg"]["msg"], "Selam")
        self.assertNotEqual(self.got["msg"]["msgDisplay"], "none")

    def test_viewer_text_stays_text(self):
        evil = self.got["evil"]
        self.assertEqual(self.got["xss"]["main"], evil + " · 50 TL")
        self.assertEqual(self.got["xss"]["msg"], evil)  # a fake innerHTML setter throws, so none was used
        for name in ("bagis_script.html",):
            src = (FRONTEND / "templates" / "home" / name).read_text(encoding="utf-8")
            self.assertNotIn("innerHTML", src)
            self.assertNotIn("insertAdjacentHTML", src)

    def test_tier_lines(self):
        g = self.got
        self.assertEqual(g["tel1"], "Nermin'in telefonuna mesaj")
        self.assertEqual(g["tel2"], "Ali'nin telefonuna mesaj")
        self.assertEqual(g["hed"], "Ayşe'ye hediye")
        self.assertEqual(g["gok"], "Gökten bir ses!")
        self.assertEqual(g["kut"]["effect"], "Köyde kutlama!")
        self.assertIn("gradient", g["kut_bg"])
        self.assertEqual(g["fel"], "Köyü sel bastı!")

    def test_camera_shakes_only_on_disaster(self):
        self.assertEqual(self.got["shakes_before"], 0)
        self.assertEqual(len(self.got["shakes"]), 1)
        self.assertEqual(self.got["shakes"][0][0], 1500)
        self.assertLess(self.got["shakes"][0][1], 0.05)
        self.assertEqual(self.got["shakes_after"], 1)

    def test_malformed_items_dropped(self):
        self.assertTrue(self.got["dropped"])

    def test_voice_clips_do_not_overlap(self):
        g = self.got
        self.assertEqual(g["f1"], ["l1"])
        self.assertEqual(g["f2"], ["l1"])  # band 2 is up, clip 1 still playing: clip 2 waits
        self.assertEqual(g["f3"], ["l1", "l2"])
        self.assertEqual(g["csrf"], "tok")
        self.assertTrue(g["url"].endswith("/api/voice/"))

    def test_voice_off_banner_only(self):
        self.assertTrue(self.got["off"])
        self.assertTrue(self.got["off_band"])


class FeedHookTest(unittest.TestCase):
    def test_history_is_silent_and_a_new_item_reaches_the_banner(self):
        driver = ShowScriptRunTest.DRIVER.split("const out = {};")[0].replace(
            "setInterval() {}", "setInterval(f) { sandbox.tick = f; }")
        driver = driver.replace("vm.runInNewContext(code, sandbox);",
                                "const calls = [];\nsandbox.window.bagisGoster = it => calls.push(it.ad);\n"
                                "vm.runInNewContext(code, sandbox);")
        driver += r"""
const bag = ad => ({ type: "bagis", ad, tutar_tl: 5, kademe: "tesekkur" });
(async () => {
  feed.items = [bag("eski")]; feed.last = 1;
  await new Promise(r => setImmediate(r)); await new Promise(r => setImmediate(r));
  const first = calls.slice();
  feed.items = [bag("yeni")]; feed.last = 2;
  for (const f of sandbox.ticks) f();
  await new Promise(r => setImmediate(r)); await new Promise(r => setImmediate(r));
  console.log(JSON.stringify({ first, second: calls.slice() }));
})();
"""
        driver = driver.replace("setInterval(f) { sandbox.tick = f; }", "setInterval(f) { (sandbox.ticks = sandbox.ticks || []).push(f); }")
        got = node_run({"page.html": render_to_string("home/outside_script.html", CTX)}, driver)
        self.assertEqual(got["first"], [])
        self.assertEqual(got["second"], ["yeni"])

    def test_main_script_exposes_the_camera_and_includes_the_banner(self):
        src = (FRONTEND / "templates" / "home" / "main_script.html").read_text(encoding="utf-8")
        self.assertIn("window.cvKamera", src)
        self.assertIn("{% include 'home/bagis_script.html' %}", src)


AYARLAR_DRIVER = r"""
const vm = require("vm"), fs = require("fs");
const html = fs.readFileSync(process.argv[2], "utf8");
const scripts = html.split('<script type="text/javascript">').slice(1).map(s => s.split("</script>")[0]);
const first = scripts[0], second = scripts[1];
const helpers = first.split("// ---- keys")[0];
class El {
  constructor(id, tag) { this.id = id; this.tag = tag || "div"; this.children = []; this.value = ""; this.handlers = {}; this.attrs = {}; this._text = ""; }
  get textContent() { return this.children.length ? this.children.map(c => c.textContent).join(" ") : this._text; }
  set textContent(v) { this._text = String(v); this.children = []; }
  set innerHTML(v) { throw new Error("innerHTML"); }
  addEventListener(t, f) { (this.handlers[t] = this.handlers[t] || []).push(f); }
  fire(t) { for (const f of this.handlers[t] || []) f.call(this, { type: t, preventDefault() {} }); }
  appendChild(c) { this.children.push(c); return c; }
  replaceChildren() { this.children = []; this._text = ""; }
  setAttribute(k, v) { this.attrs[k] = v; } getAttribute(k) { return this.attrs[k]; }
}
const els = {};
const doc = { getElementById: id => els[id] || (els[id] = new El(id)), createElement: t => new El("new", t) };
const calls = [];
let state = { acik: false, video: null, hata: null, anahtar: false, kademeler: [{ ad: "gok", min_tl: 50, etki: "Gökten bir ses" }, { ad: "felaket", min_tl: 500, etki: "Deprem" }] };
const reply = (s, b) => ({ ok: s < 400, status: s, json: async () => b });
const sandbox = { document: doc, localStorage: { getItem: () => null, setItem() {} }, console, Number,
  fetch: async (url, init) => {
    const method = (init && init.method) || "GET", body = init && init.body ? JSON.parse(init.body) : null;
    calls.push({ url, method, body, csrf: init && init.headers && init.headers["X-CSRFToken"] });
    if (url === "/u/api_bagis" && method === "GET") return reply(sandbox.locked ? 403 : 200, sandbox.locked ? { message: "x" } : state);
    if (url === "/u/api_bagis" && method === "POST") { state = Object.assign({}, state, { acik: body.acik, video: body.video, hata: body.acik ? "Video bulunamadı." : null }); return reply(200, state); }
    if (url === "/u/api_bagis_deneme") return reply(200, { ok: true, message: "Deneme bağışı gönderildi.", kademe: "gok" });
    throw new Error("unexpected " + url);
  } };
vm.createContext(sandbox);
vm.runInContext(helpers.replace(/const CSRF_TOKEN = "[^"]*";/, 'const CSRF_TOKEN = "t";'), sandbox);
vm.runInContext(second, sandbox);
const settle = async () => { for (let i = 0; i < 10; i++) await new Promise(r => setImmediate(r)); };
(async () => {
  const out = {};
  await settle();
  const e = id => doc.getElementById(id);
  out.state = e("ay-yt-state").textContent; out.toggle0 = e("ay-yt-toggle").textContent;
  out.tiers = e("ay-yt-tiers").children.map(c => c.textContent);
  e("ay-yt-video").value = "  dQw4w9WgXcQ ";
  e("ay-yt-toggle").fire("click"); await settle();
  out.post = calls.filter(c => c.method === "POST").map(c => ({ body: c.body, csrf: c.csrf }));
  out.toggle1 = e("ay-yt-toggle").textContent; out.err = e("ay-yt-err").textContent;
  e("ay-yt-ad").value = "Deniz"; e("ay-yt-tutar").value = "75"; e("ay-yt-para").value = "TRY"; e("ay-yt-mesaj").value = "Selam";
  e("ay-yt-form").fire("submit"); await settle();
  out.deneme = calls.filter(c => c.url === "/u/api_bagis_deneme").map(c => c.body);
  out.msg = e("ay-yt-msg").textContent;
  console.log(JSON.stringify(out));
})();
"""


class AyarlarYoutubeTest(unittest.TestCase):
    def test_section_and_behaviour(self):
        html = render_to_string("home/ayarlar.html", {})
        html = html.replace("/api/bagis/deneme/", "/u/api_bagis_deneme").replace("/api/bagis/", "/u/api_bagis")
        for ident in ("ay-yt-state", "ay-yt-video", "ay-yt-toggle", "ay-yt-err", "ay-yt-tiers", "ay-yt-ad",
                      "ay-yt-tutar", "ay-yt-para", "ay-yt-mesaj", "ay-yt-msg"):
            self.assertIn(f'id="{ident}"', html)
        self.assertNotIn("innerHTML", html.split("// ---- YouTube")[1])
        got = node_run({"page.html": html}, AYARLAR_DRIVER)
        self.assertEqual(got["state"], "Anahtar: yok")
        self.assertEqual(got["toggle0"], "Aç")
        self.assertEqual(got["tiers"], ["≥50 TL — Gökten bir ses", "≥500 TL — Deprem"])
        self.assertEqual(got["post"], [{"body": {"video": "dQw4w9WgXcQ", "acik": True}, "csrf": "t"}])
        self.assertEqual(got["toggle1"], "Kapat")
        self.assertEqual(got["err"], "Video bulunamadı.")
        self.assertEqual(got["deneme"], [{"ad": "Deniz", "tutar": 75, "para": "TRY", "mesaj": "Selam"}])
        self.assertEqual(got["msg"], "Deneme bağışı gönderildi.")


STATE = {"acik": False, "video": None, "hata": None, "anahtar": True, "kademeler": []}


class ProxyTest(unittest.TestCase):
    def client(self, started=True):
        c = Client()
        if started:
            start_session(c)
        return c

    def post(self, c, path, body):
        return c.post(path, data=json.dumps(body), content_type="application/json")

    def test_locked_without_start(self):
        c = self.client(False)
        with mock.patch("translator.views.requests") as req:
            self.assertEqual(c.get("/api/bagis/").status_code, 403)
            self.assertEqual(self.post(c, "/api/bagis/", {"acik": True}).status_code, 403)
            self.assertEqual(self.post(c, "/api/bagis/deneme/", {"ad": "A", "tutar": 5, "para": "TRY"}).status_code, 403)
        self.assertFalse(req.get.called or req.post.called)

    def test_get_goes_to_backend_bagis(self):
        c = self.client()
        with mock.patch("translator.views.requests.get", return_value=backend_reply(STATE)) as get:
            r = c.get("/api/bagis/")
        self.assertEqual((r.status_code, r.json()), (200, STATE))
        self.assertEqual(get.call_args[0][0], "http://127.0.0.1:5000/bagis")

    def test_post_proxies_with_the_allowed_fields(self):
        c = self.client()
        with mock.patch("translator.views.requests.post", return_value=backend_reply(STATE)) as post:
            r = self.post(c, "/api/bagis/", {"video": "abc", "acik": True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(post.call_args[0][0], "http://127.0.0.1:5000/bagis")
        self.assertEqual(post.call_args[1]["json"], {"video": "abc", "acik": True})

    def test_backend_400_message_passes(self):
        c = self.client()
        with mock.patch("translator.views.requests.post", return_value=backend_reply({"message": "Geçersiz video."}, 400)):
            r = self.post(c, "/api/bagis/", {"video": "x", "acik": True})
        self.assertEqual((r.status_code, r.json()["message"]), (400, "Geçersiz video."))

    def test_unknown_or_bad_fields_are_400(self):
        c = self.client()
        with mock.patch("translator.views.requests.post") as post:
            for body in ({"video": "a", "acik": True, "x": 1}, {"acik": "evet"}, {"video": 5}):
                self.assertEqual(self.post(c, "/api/bagis/", body).status_code, 400, body)
            good = {"ad": "A", "tutar": 5, "para": "TRY", "mesaj": "m"}
            for bad in ({**good, "x": 1}, {**good, "para": "JPY"}, {**good, "tutar": 0}, {**good, "tutar": True},
                        {**good, "tutar": 1e308}, {**good, "tutar": 1_000_001},
                        {**good, "ad": ""}, {**good, "ad": "a" * 41}, {**good, "mesaj": "m" * 201},
                        {"ad": "A", "tutar": 5}):
                self.assertEqual(self.post(c, "/api/bagis/deneme/", bad).status_code, 400, bad)
        self.assertFalse(post.called)

    def test_ayarlar_lists_the_youtube_key_as_not_a_model_key(self):
        html = (FRONTEND / "templates/home/ayarlar.html").read_text("utf-8")
        self.assertRegex(html, r'AY_VOICE_ONLY = \[[^\]]*"YOUTUBE_API_KEY"')

    def test_deneme_proxies_to_backend_deneme(self):
        c = self.client()
        body = {"ad": "Deniz", "tutar": 75.5, "para": "USD", "mesaj": "Selam"}
        with mock.patch("translator.views.requests.post",
                        return_value=backend_reply({"ok": True, "message": "ok", "kademe": "gok"})) as post:
            r = self.post(c, "/api/bagis/deneme/", body)
        self.assertEqual((r.status_code, r.json()["kademe"]), (200, "gok"))
        self.assertEqual(post.call_args[0][0], "http://127.0.0.1:5000/bagis/deneme")
        self.assertEqual(post.call_args[1]["json"], body)

    def test_new_fields_pass_and_bad_values_stop(self):
        c = self.client()
        with mock.patch("translator.views.requests.post", return_value=backend_reply(STATE)) as post:
            for body in ({"platform": "twitch", "kanal": "abc", "acik": True},):
                self.assertEqual(self.post(c, "/api/bagis/", body).status_code, 200)
                self.assertEqual(post.call_args[1]["json"], body)
            chat = {"ad": "A", "mesaj": "!selam x", "platform": "twitch", "tur": "sohbet"}
            self.assertEqual(self.post(c, "/api/bagis/deneme/", chat).status_code, 200)
            self.assertEqual(post.call_args[1]["json"], chat)
            n = post.call_count
            for path, bad in (("/api/bagis/", {"platform": "mixer", "acik": True}),
                              ("/api/bagis/", {"platform": "twitch", "kanal": 5}),
                              ("/api/bagis/deneme/", {**chat, "platform": "mixer"}),
                              ("/api/bagis/deneme/", {**chat, "tur": "bedava"}),
                              ("/api/bagis/deneme/", {"ad": "A", "mesaj": "x", "tur": "hediye"})):
                self.assertEqual(self.post(c, path, bad).status_code, 400, bad)
            self.assertEqual(post.call_count, n)


    def test_methods(self):
        c = self.client()
        self.assertEqual(c.get("/api/bagis/deneme/").status_code, 405)
        self.assertEqual(c.delete("/api/bagis/").status_code, 405)


PLATFORM_DRIVER = BANNER_DRIVER.split("const out = {};")[0] + r"""
const out = [];
for (const o of [{ platform: "twitch", ad: "Ali", tutar_tl: 40, kademe: "telefon", hedef: "Ayşe Yılmaz" },
                 { platform: "tiktok", tur: "hediye", ad: "Su", tutar_tl: 300, kademe: "hediye", hedef: "Can Er" },
                 { platform: "twitch", tur: "abone", ad: "Veli", tutar_tl: 200, kademe: "gok" },
                 { platform: "youtube", tur: "sohbet", ad: "3 izleyici", tutar_tl: null, kademe: "selam", hedef: "Ayşe Yılmaz" },
                 { platform: "twitch", tur: "sohbet", ad: "5 izleyici", tutar_tl: null, kademe: "dedikodu", hedef: "Mehmet Kaya" },
                 { platform: "<b>x</b>", ad: "Ali", tutar_tl: 5 }]) {
  bagis(item(o)); out.push([view().main, view().effect]); fire();
}
console.log(JSON.stringify(out));
"""


class BannerPlatformTest(unittest.TestCase):
    def test_platform_name_type_and_chat_effects(self):
        got = node_run({"page.html": render_to_string("home/bagis_script.html", {})}, PLATFORM_DRIVER)
        self.assertEqual(got, [["Twitch · Ali · 40 TL", "Ayşe'nin telefonuna mesaj"],
                               ["TikTok · Su · 300 TL", "Can'a hediye"],
                               ["Twitch · Veli · abone oldu", "Gökten bir ses!"],
                               ["YouTube · 3 izleyici · sohbet oyu", "Ayşe'ye selam"],
                               ["Twitch · 5 izleyici · sohbet oyu", "Mehmet hakkında dedikodu"],
                               ["Ali · 5 TL", "Teşekkürler!"]])


AYARLAR_TWITCH_DRIVER = AYARLAR_DRIVER.split("(async () => {")[0].replace(
    'let state = { acik: false,',
    'let state = { platformlar: { twitch: { acik: false, kanal: null, bagli: false, hata: null } }, '
    'komutlar: [{ ad: "selam", oy: 3, etki: "!selam <sakin>: selam" }], acik: false,').replace(
    'if (url === "/u/api_bagis" && method === "POST") {',
    'if (url === "/u/api_bagis" && method === "POST" && body.platform === "twitch") { state = Object.assign({}, state, '
    '{ platformlar: { twitch: { acik: body.acik, kanal: body.kanal, bagli: false, hata: null } } }); return reply(200, state); }\n'
    '    if (url === "/u/api_bagis" && method === "POST") {') + r"""
(async () => {
  const out = {};
  await settle();
  const e = id => doc.getElementById(id);
  out.state0 = e("ay-tw-state").textContent; out.toggle0 = e("ay-tw-toggle").textContent;
  out.cmds = e("ay-yt-komutlar").children.map(c => c.textContent);
  e("ay-tw-kanal").value = " yayinci "; e("ay-tw-toggle").fire("click"); await settle();
  out.post = calls.filter(c => c.method === "POST").map(c => c.body);
  out.state1 = e("ay-tw-state").textContent; out.toggle1 = e("ay-tw-toggle").textContent;
  e("ay-yt-platform").value = "twitch"; e("ay-yt-tur").value = "sohbet";
  e("ay-yt-ad").value = "Deniz"; e("ay-yt-mesaj").value = "!selam Ayşe";
  e("ay-yt-form").fire("submit"); await settle();
  e("ay-yt-platform").value = "tiktok"; e("ay-yt-tur").value = "hediye"; e("ay-yt-tutar").value = "300"; e("ay-yt-para").value = "TRY";
  e("ay-yt-form").fire("submit"); await settle();
  out.deneme = calls.filter(c => c.url === "/u/api_bagis_deneme").map(c => c.body);
  console.log(JSON.stringify(out));
})();
"""


class AyarlarTwitchTest(unittest.TestCase):
    def test_connect_state_commands_and_trial_types(self):
        html = render_to_string("home/ayarlar.html", {})
        html = html.replace("/api/bagis/deneme/", "/u/api_bagis_deneme").replace("/api/bagis/", "/u/api_bagis")
        for ident in ("ay-tw-state", "ay-tw-kanal", "ay-tw-toggle", "ay-tw-err", "ay-yt-komutlar", "ay-yt-platform", "ay-yt-tur"):
            self.assertIn(f'id="{ident}"', html)
        got = node_run({"page.html": html}, AYARLAR_TWITCH_DRIVER)
        self.assertEqual((got["state0"], got["toggle0"]), ("Durum: kapalı", "Bağla"))
        self.assertEqual(got["cmds"], ["!selam <sakin>: selam (3 kişi)"])
        self.assertEqual(got["post"], [{"platform": "twitch", "kanal": "yayinci", "acik": True}])
        self.assertEqual((got["state1"], got["toggle1"]), ("Durum: bağlanıyor", "Kopar"))
        self.assertEqual(got["deneme"], [
            {"ad": "Deniz", "mesaj": "!selam Ayşe", "platform": "twitch", "tur": "sohbet"},
            {"ad": "Deniz", "tutar": 300, "para": "TRY", "mesaj": "!selam Ayşe", "platform": "tiktok", "tur": "hediye"}])


LIVE_DRIVER = BANNER_DRIVER.split("const out = {};")[0] + r"""
const out = {};
const bandEl = () => body.children.find(c => c.attrs.role === "status");
const boxEl = () => body.children.find(c => c.attrs["aria-label"] === "Kasaba oylaması");
const bview = () => [bandEl().children[0].textContent, bandEl().children[1].textContent];
const fireBand = () => { const i = timers.findIndex(t => t.ms === 8000); timers.splice(i, 1)[0].f(); };
bagis(item({ platform: "twitch", tur: "izleyici", ad: "Ali", tutar_tl: null, kademe: "soylenti", hedef: "Ayşe Yılmaz", mesaj: "Değirmen bozuk" }));
out.soy = bview(); fireBand();
bagis(item({ platform: "twitch", tur: "izleyici", ad: "Bir izleyici", tutar_tl: null, kademe: "sor", hedef: "Ayşe Yılmaz" }));
out.anon = bview(); fireBand();
bagis(item({ platform: "kick", tur: "izleyici", ad: "Nermin", tutar_tl: null, kademe: "sor", hedef: "Can Er", mesaj: "naber" }));
out.sor = bview(); fireBand();
const poll = (acik, kalan, oy) => ({ type: "bagis", ad: "Kasaba oylaması", tur: "oylama", kademe: "oylama", oylama: { acik, kalan,
  secenekler: [{ no: 1, ad: "Yağmur yağsın", oy: oy[0] }, { no: 2, ad: "<b>x</b>", oy: oy[1] }, { no: 3, ad: "Ayşe selam alsın", oy: oy[2] }] } });
bagis(poll(true, 42, [0, 0, 0]));
out.box1 = boxEl().children.map(c => c.textContent); out.boxHidden1 = boxEl().hidden; out.bandHidden = bandEl().hidden;
out.boxStyle = [boxEl().style.position, boxEl().style.fontSize, boxEl().style.bottom, boxEl().style.right];
bagis(poll(true, 30, [2, 1, 0]));
out.box2 = boxEl().children.map(c => c.textContent);
bagis(poll(false, 0, [2, 1, 0]));
out.boxHidden3 = boxEl().hidden; out.nodes = body.children.length;
bagis(item({ platform: null, tur: "oylama", ad: "Kasaba oylaması · 3 oy", tutar_tl: null, kademe: "hava" }));
out.res = bview(); fireBand();
bagis(item({ platform: null, tur: "oylama", ad: "Kasaba oylaması · 2 oy", tutar_tl: null, kademe: "oylama_yok" }));
out.yok = bview();
console.log(JSON.stringify(out));
"""


class BannerLiveTest(unittest.TestCase):
    def test_names_on_the_band_and_one_small_vote_box(self):
        got = node_run({"page.html": render_to_string("home/bagis_script.html", {})}, LIVE_DRIVER)
        self.assertEqual(got["soy"], ["Twitch · Ali", "Ali'nin söylentisi Ayşe'ye ulaştı"])
        self.assertEqual(got["sor"], ["Kick · Nermin", "Nermin'in sorusu Can'a ulaştı"])
        self.assertEqual(got["anon"], ["Twitch · Bir izleyici", "Bir izleyicinin sorusu Ayşe'ye ulaştı"])
        self.assertEqual(got["box1"], ["Kasaba oylaması · 42 sn", "!1 Yağmur yağsın — 0", "!2 <b>x</b> — 0",
                                       "!3 Ayşe selam alsın — 0"])
        self.assertEqual((got["boxHidden1"], got["bandHidden"]), (False, True))  # the poll is not a band
        self.assertEqual(got["boxStyle"], ["fixed", "14px", "calc(var(--ui-gap, 16px) + var(--cmd-h, 96px) + 8px)",
                                           "var(--ui-gap, 16px)"])  # above the command bar (style.css .side-card)
        self.assertEqual(got["box2"][1:], ["!1 Yağmur yağsın — 2", "!2 <b>x</b> — 1", "!3 Ayşe selam alsın — 0"])
        self.assertTrue(got["boxHidden3"])
        self.assertEqual(got["nodes"], 2)  # the band and the box, nothing more
        self.assertEqual(got["res"], ["Kasaba oylaması · 3 oy", "Hava değişiyor!"])
        self.assertEqual(got["yok"], ["Kasaba oylaması · 2 oy", "Yeterli oy çıkmadı"])


AYARLAR_LIVE_DRIVER = AYARLAR_DRIVER.split("(async () => {")[0].replace(
    'let state = { acik: false,',
    'let state = { soylenti: false, sor: true, komutlar: [{ ad: "selam", oy: 3, etki: "!selam <sakin>: selam" }], '
    'serbest_komutlar: [{ ad: "sor", etki: "!sor <sakin> <soru>" }, { ad: "oylama", etki: "!1 / !2 / !3" }], acik: false,').replace(
    'if (url === "/u/api_bagis" && method === "POST") {',
    'if (url === "/u/api_bagis" && method === "POST" && "sor" in body) return reply(400, { message: "Kaydedilemedi." });\n'
    '    if (url === "/u/api_bagis" && method === "POST") {') + r"""
(async () => {
  const out = {};
  await settle();
  const e = id => doc.getElementById(id);
  out.c0 = [e("ay-soylenti").checked, e("ay-sor").checked];
  out.cmds = e("ay-yt-komutlar").children.map(c => c.textContent);
  e("ay-soylenti").checked = true; e("ay-soylenti").fire("change"); await settle();
  e("ay-sor").checked = false; e("ay-sor").fire("change"); await settle();
  out.post = calls.filter(c => c.method === "POST").map(c => c.body);
  out.sorAfter = e("ay-sor").checked;
  console.log(JSON.stringify(out));
})();
"""


class AyarlarLiveTest(unittest.TestCase):
    def test_two_toggles_with_a_warning_and_the_free_commands(self):
        html = render_to_string("home/ayarlar.html", {})
        for ident in ("ay-soylenti", "ay-sor"):
            self.assertIn(f'id="{ident}" type="checkbox"', html)
        self.assertEqual(html.count("İzleyici metni köye girer; filtre her şeyi yakalamaz."), 1)  # one line for both
        html = html.replace("/api/bagis/deneme/", "/u/api_bagis_deneme").replace("/api/bagis/", "/u/api_bagis")
        got = node_run({"page.html": html}, AYARLAR_LIVE_DRIVER)
        self.assertEqual(got["c0"], [False, True])
        self.assertEqual(got["cmds"], ["!selam <sakin>: selam (3 kişi)", "!sor <sakin> <soru>", "!1 / !2 / !3"])
        self.assertEqual(got["post"], [{"soylenti": True}, {"sor": False}])
        self.assertTrue(got["sorAfter"])  # the save failed: the box shows what the server still has

    def test_proxy_passes_booleans_only(self):
        c = Client()
        start_session(c)
        with mock.patch("translator.views.requests.post", return_value=backend_reply(STATE)) as post:
            r = c.post("/api/bagis/", data=json.dumps({"soylenti": True, "sor": False}), content_type="application/json")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(post.call_args[1]["json"], {"soylenti": True, "sor": False})
            n = post.call_count
            for bad in ({"soylenti": "evet"}, {"sor": 1}):
                r = c.post("/api/bagis/", data=json.dumps(bad), content_type="application/json")
                self.assertEqual(r.status_code, 400, bad)
            self.assertEqual(post.call_count, n)


if __name__ == "__main__":
    unittest.main()
