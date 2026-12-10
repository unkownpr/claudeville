"""Named model profiles and a profile per resident: validation, /start + /status, the call
seam (two fake endpoints), the key (only the NAME of an environment variable travels),
remote faults and the 5-in-a-row outage, the node-run page block. No real network."""

import asyncio
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import reverie
from persona.prompt_template import claude_structure as cs
from persona.prompt_template import llm_openai as lo
from tests import test_kasaba_kablo as kablo
from tests.test_llm_provider import STEP_JSON, ProviderBase, completion
from tests.test_llm_settings import pin_module_vars, setUpModule, tearDownModule  # noqa: F401

SECRET = "sk-ZZZ-secret-value-0123456789"
OPENCODE = {"name": "opencode", "kind": "openai", "base_url": "https://opencode.ai/inference/openai/v1",
            "model": "glm-5.3", "ctx": 32768, "concurrency": 2, "key_env": "OPENCODE_API_KEY"}
LOCAL = {"name": "yerel", "kind": "openai", "base_url": "http://127.0.0.1:11234/v1", "model": "m/x"}


def pin_profiles(case):
    """Fresh PROFILES/ASSIGNMENTS for the test, the real ones back afterwards."""
    for name in ("PROFILES", "ASSIGNMENTS"):
        p = mock.patch.object(cs, name, {})
        p.start()
        case.addCleanup(p.stop)


class CheckProfileTest(unittest.TestCase):
    def test_every_field_has_a_bad_value(self):
        bad = {
            "name": ["", " x", "x" * 41, "genel", "GENEL", "a/b", None, 3, "-x"],
            "kind": ["gpt", "", None, "Claude", "OpenAI", 1],
            "model": ["", "/x", "a b", "a" * 121, None, "x;rm", 5],
            "base_url": ["", "file:///etc/passwd", "javascript:alert(1)", "ftp://h/v1", "http://", None,
                         "http://u:p@h/v1", "http://u@h/v1", "http://h:99999/v1", "http://" + "h" * 200],
            "ctx": [2047, 262145, True, 4096.5, "4096", None, -1],
            "concurrency": [0, 17, True, 2.5, "2", -1],
            # a key VALUE (or anything that is not a key-like variable name) never passes
            "key_env": [SECRET, "sk-abc", "openai_api_key", "PATH", "HOME", "A B_API_KEY", "X" * 80 + "_API_KEY",
                        "OPENCODE_API_KEY\n", 7, "KEY"],
        }
        for field, values in bad.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    out, message = reverie.check_profile({**OPENCODE, field: value})
                    self.assertEqual(out, {})
                    self.assertTrue(message)

    def test_the_voice_key_is_not_a_model_profiles_key_env(self):
        out, message = reverie.check_profile({**OPENCODE, "key_env": "ELEVENLABS_API_KEY"})
        self.assertEqual(out, {})
        self.assertIn("ELEVENLABS_API_KEY", message)
        self.assertIn("ses", message)
        self.assertIsNone(reverie.check_profile(OPENCODE)[1])  # another name still passes

    def test_claude_profile_has_no_address_or_key(self):
        claude = {"name": "uzman", "kind": "claude", "model": "sonnet"}
        self.assertEqual(reverie.check_profile(claude)[1], None)
        for extra in ({"base_url": "http://h/v1"}, {"key_env": "X_API_KEY"}):
            with self.subTest(extra=extra):
                self.assertTrue(reverie.check_profile({**claude, **extra})[1])
        self.assertTrue(reverie.check_profile({**claude, "model": "Opus 4"})[1])

    def test_good_profile_is_normalized(self):
        out, message = reverie.check_profile(OPENCODE)
        self.assertIsNone(message)
        self.assertEqual(out, OPENCODE)
        out, _ = reverie.check_profile({k: v for k, v in LOCAL.items()})
        self.assertEqual((out["ctx"], out["concurrency"], out["key_env"]), (16384, None, None))

    def test_not_an_object_is_refused(self):
        for value in ("x", [], 3, None, True):
            with self.subTest(value=value):
                self.assertTrue(reverie.check_profile(value)[1])


class CheckLlmProfilesTest(unittest.TestCase):
    def setUp(self):
        pin_profiles(self)

    def test_assignments_must_name_a_known_profile(self):
        out, message = reverie.check_llm({"profiles": [OPENCODE], "assignments": {"Aylin Demir": "opencode"}})
        self.assertIsNone(message)
        self.assertEqual(out["assignments"], {"Aylin Demir": "opencode"})
        self.assertEqual(list(out["profiles"]), ["opencode"])
        for bad in ({"Aylin Demir": "yok"}, {"": "opencode"}, {"A" * 81: "opencode"}, {"A": None}, {"A": 5},
                    ["opencode"], "opencode"):
            with self.subTest(bad=bad):
                self.assertTrue(reverie.check_llm({"profiles": [OPENCODE], "assignments": bad})[1])

    def test_genel_assignment_is_the_default_and_is_dropped(self):
        out, _ = reverie.check_llm({"profiles": [OPENCODE], "assignments": {"A": "genel", "B": "opencode"}})
        self.assertEqual(out["assignments"], {"B": "opencode"})

    def test_duplicate_names_too_many_and_bad_lists_are_refused(self):
        self.assertTrue(reverie.check_llm({"profiles": [OPENCODE, dict(OPENCODE, name="OpenCode")]})[1])
        many = [dict(LOCAL, name=f"p{i}") for i in range(reverie.MAX_PROFILES + 1)]
        self.assertTrue(reverie.check_llm({"profiles": many})[1])
        for bad in ("x", {"a": 1}, 3, [1], [{"name": "a"}]):
            with self.subTest(bad=bad):
                self.assertTrue(reverie.check_llm({"profiles": bad})[1])

    def test_assignments_alone_use_the_current_profiles(self):
        cs.PROFILES["opencode"] = dict(OPENCODE)
        out, message = reverie.check_llm({"assignments": {"A": "opencode"}})
        self.assertIsNone(message)
        self.assertEqual(out, {"assignments": {"A": "opencode"}})
        self.assertTrue(reverie.check_llm({"assignments": {"A": "baska"}})[1])

    def test_dropping_a_profile_drops_its_assignments(self):
        cs.PROFILES.update(opencode=dict(OPENCODE), yerel=dict(LOCAL))
        cs.ASSIGNMENTS.update({"A": "opencode", "B": "yerel"})
        out, _ = reverie.check_llm({"profiles": [LOCAL]})
        self.assertEqual(out["assignments"], {"B": "yerel"})

    def test_the_old_shape_is_untouched(self):
        old = {"provider": "openai", "base_url": "http://h:1/v1", "local_model": "q", "ctx": 4096}
        out, message = reverie.check_llm(old)
        self.assertIsNone(message)
        self.assertEqual(out, old)  # no profiles/assignments keys appear


class StartProfilesTest(kablo.ServerCase):
    def setUp(self):
        super().setUp()
        pin_module_vars(self)
        pin_profiles(self)
        for name, value in (("PROVIDER", "claude"), ("CLAUDE_MODEL", None), ("LLM_CONCURRENCY", None)):
            p = mock.patch.object(cs, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.server.step = 0
        p = mock.patch.object(cs, "has_sessions", return_value=False)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.dict(os.environ, {"OPENCODE_API_KEY": SECRET})
        p.start()
        self.addCleanup(p.stop)

    def post(self, llm, **extra):
        return self.client.post("/start", json={"llm": llm, **extra})

    def test_profiles_are_applied_and_status_shows_them_without_the_key(self):
        resp = self.post({"profiles": [OPENCODE, LOCAL], "assignments": {"Aylin Demir": "opencode"}})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        status = self.client.get("/status")
        llm = status.get_json()["llm"]
        rows = {p["name"]: p for p in llm["profiles"]}
        self.assertEqual(set(rows), {"opencode", "yerel"})
        self.assertEqual(rows["opencode"]["key_env"], "OPENCODE_API_KEY")
        self.assertTrue(rows["opencode"]["key_set"])
        self.assertEqual(rows["opencode"]["residents"], ["Aylin Demir"])
        self.assertIsNone(rows["yerel"]["key_set"])
        self.assertEqual(llm["assignments"], {"Aylin Demir": "opencode"})
        # the key value is in no response
        for body in (status.get_data(as_text=True), resp.get_data(as_text=True)):
            self.assertNotIn(SECRET, body)

    def test_a_missing_key_variable_is_a_clear_turkish_400_and_changes_nothing(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OPENCODE_API_KEY")
            resp = self.post({"profiles": [OPENCODE], "assignments": {"Aylin Demir": "opencode"}})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("OPENCODE_API_KEY ortam değişkeni", resp.get_json()["message"])
        self.assertEqual(cs.PROFILES, {})
        self.assertEqual(cs.ASSIGNMENTS, {})

    def test_an_unassigned_profile_needs_no_key_yet(self):
        os.environ.pop("OPENCODE_API_KEY")
        self.assertEqual(self.post({"profiles": [OPENCODE]}).status_code, 200)

    def test_bad_profile_refuses_the_whole_body(self):
        before = (dict(cs.PROFILES), dict(cs.ASSIGNMENTS), cs.LLM_CTX)
        resp = self.post({"ctx": 9999, "profiles": [dict(OPENCODE, key_env=SECRET)]})
        self.assertEqual(resp.status_code, 400)
        self.assertNotIn(SECRET, resp.get_data(as_text=True))
        self.assertEqual((dict(cs.PROFILES), dict(cs.ASSIGNMENTS), cs.LLM_CTX), before)

    def test_changing_an_assignment_drops_sessions_and_a_running_town_refuses(self):
        self.server.step = 3
        with mock.patch.object(cs, "drop_sessions") as drop:
            self.assertEqual(self.post({"profiles": [LOCAL], "assignments": {"A": "yerel"}}).status_code, 200)
            drop.assert_called_once_with()
            drop.reset_mock()
            self.post({"profiles": [LOCAL], "assignments": {"A": "yerel"}})  # same again: nothing to drop
            drop.assert_not_called()
        self.start()
        with mock.patch.object(cs, "drop_sessions"):
            self.assertEqual(self.post({"profiles": [LOCAL], "assignments": {}}).status_code, 409)

    def test_old_body_leaves_profiles_alone(self):
        cs.PROFILES["yerel"] = dict(LOCAL, ctx=16384, concurrency=None, key_env=None)
        cs.ASSIGNMENTS["A"] = "yerel"
        self.assertEqual(self.post({"ctx": 9000}).status_code, 200)
        self.assertEqual(self.client.get("/status").get_json()["llm"]["assignments"], {"A": "yerel"})


class CallSeamProfilesTest(ProviderBase):
    """Two fake endpoints: each resident's call goes to its own profile's address."""

    def setUp(self):
        super().setUp()
        pin_profiles(self)
        cs.PROFILES.update(opencode=dict(OPENCODE), uzman={"name": "uzman", "kind": "claude", "model": "sonnet",
                                                            "base_url": None, "ctx": 16384, "concurrency": None,
                                                            "key_env": None})
        p = mock.patch.dict(os.environ, {"OPENCODE_API_KEY": SECRET})
        p.start()
        self.addCleanup(p.stop)

    def calls(self, name, fake):
        self.persona.name = name
        client = cs.UnifiedPersonaClient(self.persona)
        asyncio.run(client._send_prompt("hi", kind="step"))
        return fake

    def test_each_resident_goes_to_its_own_address_with_its_own_model_and_key(self):
        cs.ASSIGNMENTS["Aylin Demir"] = "opencode"
        seen = []

        def fake(method, url, body, timeout, headers=None):
            seen.append((url, body["model"], headers))
            return completion(STEP_JSON)

        with mock.patch.object(lo, "_http", fake):
            self.calls("Aylin Demir", None)  # assigned: the remote profile
            self.calls("Ali Usta", None)  # not assigned: the plain (genel) local settings
        remote, plain = seen
        self.assertEqual(remote[0], "https://opencode.ai/inference/openai/v1/chat/completions")
        self.assertEqual(remote[1], "glm-5.3")
        self.assertEqual(remote[2], {"Authorization": f"Bearer {SECRET}"})
        self.assertEqual(plain[0], "http://fake/v1/chat/completions")
        self.assertEqual(plain[1], "m")
        self.assertIsNone(plain[2])  # no key for the plain server: no header at all

    def test_remote_body_has_the_schema_and_no_local_only_field(self):
        cs.ASSIGNMENTS["Aylin Demir"] = "opencode"
        bodies = []

        def fake(method, url, body, timeout, headers=None):
            bodies.append(body)
            return completion(STEP_JSON)

        with mock.patch.object(lo, "_http", fake):
            self.calls("Aylin Demir", None)
        self.assertEqual(bodies[0]["response_format"]["type"], "json_schema")
        self.assertNotIn("chat_template_kwargs", bodies[0])

    def test_the_call_log_carries_the_profile_and_never_the_key(self):
        cs.ASSIGNMENTS["Aylin Demir"] = "opencode"
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(cs, "_run_dir", tmp), \
                mock.patch.object(lo, "_http", lambda *a, **k: completion(STEP_JSON)):
            self.calls("Aylin Demir", None)
            self.calls("Ali Usta", None)
            text = (Path(tmp) / "llm_calls.jsonl").read_text(encoding="utf-8")
        rows = [json.loads(line) for line in text.splitlines()]
        self.assertEqual([(r["persona"], r["profile"], r["model"]) for r in rows],
                         [("Aylin Demir", "opencode", "glm-5.3"), ("Ali Usta", "genel", "m")])
        self.assertNotIn(SECRET, text)
        self.assertNotIn("Bearer", text)

    def test_a_remote_profile_has_no_budget_and_its_own_slots(self):
        cs.ASSIGNMENTS["Aylin Demir"] = "opencode"
        with mock.patch.object(cs, "_spent_usd", 99.0), mock.patch.object(cs, "BUDGET_USD", 1.0):
            self.assertFalse(cs._budget_out("Aylin Demir"))
        self.assertEqual(cs._concurrency("Aylin Demir"), 2)  # the profile's own limit
        self.assertEqual(cs._concurrency("Ali Usta"), 1)  # the plain local default

        async def two():
            return cs._slot_semaphore("Aylin Demir"), cs._slot_semaphore("Ali Usta"), cs._slot_semaphore("Aylin Demir")

        a, b, a2 = asyncio.run(two())
        self.assertIsNot(a, b)
        self.assertIs(a, a2)

    def test_a_claude_profile_is_not_the_openai_path_and_owns_the_budget(self):
        cs.ASSIGNMENTS["Aylin Demir"] = "uzman"
        self.assertFalse(cs._is_local("Aylin Demir"))
        self.assertTrue(cs._is_local("Ali Usta"))
        self.assertEqual(cs._model_name("Aylin Demir"), "sonnet")
        with mock.patch.object(cs, "_spent_usd", 99.0), mock.patch.object(cs, "BUDGET_USD", 1.0):
            self.assertTrue(cs._budget_out("Aylin Demir"))
            self.assertFalse(cs._budget_out("Ali Usta"))

    def test_a_missing_key_variable_is_an_api_fault_with_a_turkish_line_and_no_http_call(self):
        cs.ASSIGNMENTS["Aylin Demir"] = "opencode"
        os.environ.pop("OPENCODE_API_KEY")
        lines = []
        with mock.patch.object(lo, "_http", side_effect=AssertionError("http")), \
                mock.patch.object(cs.cli, "print_error", lambda m: lines.append(m)):
            self.persona.name = "Aylin Demir"
            client = cs.UnifiedPersonaClient(self.persona)
            self.assertEqual(asyncio.run(client._send_prompt("hi", kind="step")), ("", None))
        self.assertEqual(client.last_error, "api")
        self.assertTrue(any("OPENCODE_API_KEY ortam değişkeni tanımlı değil" in line for line in lines))


class RemoteFaultTest(ProviderBase):
    """401/403/429/5xx of a remote account: the existing fault classes and the R5 stop."""

    def setUp(self):
        super().setUp()
        pin_profiles(self)
        cs.PROFILES["opencode"] = dict(OPENCODE)
        cs.ASSIGNMENTS["Aylin Demir"] = "opencode"
        p = mock.patch.dict(os.environ, {"OPENCODE_API_KEY": SECRET})
        p.start()
        self.addCleanup(p.stop)

    def fail(self, status, n=1):
        with mock.patch.object(lo, "_http", lambda *a, **k: (status, {"error": {"message": "nope"}})):
            for _ in range(n):
                self.client.last_error = None
                asyncio.run(self.client._send_prompt("hi", kind="step"))

    def test_bad_key_and_server_faults_are_api_faults_that_count_toward_the_stop(self):
        for status in (401, 403, 500, 502, 503):
            with self.subTest(status=status):
                cs.llm_reset()
                self.fail(status)
                # 502/503: a gateway saying the server is gone (transport), still a stop
                self.assertEqual(self.client.last_error, "transport" if status in (502, 503) else "api")
                self.assertEqual(cs._stats["streak"], 1)

    def test_rate_limit_is_load_not_an_outage(self):
        for status in (429, 529):
            with self.subTest(status=status):
                cs.llm_reset()
                self.fail(status, n=cs.DOWN_AFTER + 2)
                self.assertEqual(self.client.last_error, "api")
                self.assertEqual(cs._stats["streak"], 0)
                self.assertFalse(cs.llm_down())

    def test_five_in_a_row_stop_and_one_success_clears(self):
        cs.llm_reset()
        self.fail(401, n=cs.DOWN_AFTER)
        self.assertTrue(cs.llm_down())
        with mock.patch.object(lo, "_http", lambda *a, **k: completion(STEP_JSON)):
            asyncio.run(self.client._send_prompt("hi", kind="step"))
        self.assertFalse(cs.llm_down())

    def test_a_keyless_local_server_api_fault_still_stays_out_of_the_streak(self):
        cs.ASSIGNMENTS.clear()  # back on the plain local settings
        cs.llm_reset()
        self.fail(500, n=cs.DOWN_AFTER + 1)
        self.assertEqual(cs._stats["streak"], 0)

    def test_timeouts_and_transport_count_as_before(self):
        cs.llm_reset()
        with mock.patch.object(lo, "_http", side_effect=OSError("down")):
            for _ in range(cs.DOWN_AFTER):
                asyncio.run(self.client._send_prompt("hi", kind="step"))
        self.assertTrue(cs.llm_down())

    def test_chat_never_puts_the_key_in_the_reply(self):
        with mock.patch.object(lo, "_http", lambda *a, **k: (401, {"error": SECRET})):
            r = lo.chat([{"role": "user", "content": "x"}], model="m", base_url="http://h/v1", max_tokens=5,
                        api_key=SECRET)
        self.assertEqual((r.error, r.transient), ("api", False))
        self.assertNotIn(SECRET, repr(r))


class NodePageTest(unittest.TestCase):
    """The model profiles block of main_script.html, run by node against a small fake DOM."""

    TEMPLATES = Path(__file__).resolve().parents[3] / "environment/frontend_server/templates/home"
    DRIVER = r'''
const vm = require("vm");
const fs = require("fs");
const code = fs.readFileSync(process.argv[2], "utf8");
class El {
  constructor(id, value) {
    this.id = id; this.value = value || ""; this.hidden = false; this.handlers = {}; this.children = [];
    this.textContent = ""; this.attrs = {};
  }
  addEventListener(t, f) { (this.handlers[t] = this.handlers[t] || []).push(f); }
  fire(t) { for (const f of this.handlers[t] || []) f.call(this, { type: t, target: this }); }
  appendChild(c) { this.children.push(c); return c; }
  replaceChildren() { this.children = []; }
  getAttribute(k) { return this.attrs[k]; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
}
function env(saved, status) {
  const els = {};
  const add = (id, v) => (els[id] = new El(id, v));
  for (const id of ["llm-profile-list", "pf-name", "pf-base-url", "pf-model", "pf-ctx", "pf-concurrency",
    "pf-key-env", "pf-add", "pf-opencode", "sel-model"]) add(id);
  add("pf-kind", "openai");
  const assign = ["Aylin Demir", "Ali Usta"].map(n => { const s = new El("sel-" + n); s.attrs["data-persona-name"] = n; return s; });
  const store = new Map(); if (saved) store.set("claudeville.llm.profiles", JSON.stringify(saved));
  const sandbox = {
    document: { getElementById: id => els[id], createElement: () => new El("new"),
      querySelectorAll: q => (q === ".llm-assign" ? assign : []) },
    localStorage: { getItem: k => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, v) },
    fetch: async () => ({ json: async () => status }),
    LLM_STATUS_URL: "/s", showStartMessage: m => { sandbox.msgs.push(m); }, msgs: [], console,
  };
  vm.runInNewContext(code, sandbox);
  return { els, assign, sandbox, store };
}
const tick = () => new Promise(r => setImmediate(r));
const opts = s => s.children.map(o => o.value);
(async () => {
  const out = {};
  let e = env(null, { llm: { profiles: [] } }); await tick();
  // template fills the form, Ekle adds the profile, the selects offer it
  e.els["pf-opencode"].fire("click");
  out.tpl = { name: e.els["pf-name"].value, url: e.els["pf-base-url"].value, model: e.els["pf-model"].value,
    key: e.els["pf-key-env"].value };
  e.els["pf-add"].fire("click");
  out.added = e.sandbox.llmProfilesBody();
  out.list = e.els["llm-profile-list"].children.length;
  out.options = opts(e.assign[0]);
  out.formCleared = e.els["pf-name"].value;
  // an assignment is sent and saved; the card label follows
  e.assign[0].value = "opencode"; e.assign[0].fire("change");
  out.body = e.sandbox.llmProfilesBody();
  out.saved = JSON.parse(e.store.get("claudeville.llm.profiles"));
  e.sandbox.llmCardModel("Aylin Demir"); out.label = e.els["sel-model"].textContent;
  e.sandbox.llmCardModel("Ali Usta"); out.labelDefault = e.els["sel-model"].textContent;
  // back to genel drops the assignment
  e.assign[0].value = "genel"; e.assign[0].fire("change");
  out.afterGenel = e.sandbox.llmProfilesBody().assignments;
  // a bad add (no model) is refused with a message
  e.els["pf-name"].value = "x"; e.els["pf-add"].fire("click");
  out.refused = { n: e.sandbox.llmProfilesBody().profiles.length, msgs: e.sandbox.msgs.filter(Boolean).length };  // a good add clears ("")
  // the reserved name is refused too
  e.els["pf-name"].value = "genel"; e.els["pf-model"].value = "m"; e.els["pf-add"].fire("click");
  out.reserved = e.sandbox.llmProfilesBody().profiles.length;
  // delete: the profile goes, its assignments go, the selects shrink
  e.assign[1].value = "opencode"; e.assign[1].fire("change");
  e.els["llm-profile-list"].children[0].children[1].fire("click");
  out.afterDel = { body: e.sandbox.llmProfilesBody(), options: opts(e.assign[1]), value: e.assign[1].value };
  // a claude profile has no address or key in the body
  e.els["pf-name"].value = "uzman"; e.els["pf-kind"].value = "claude"; e.els["pf-model"].value = "sonnet";
  e.els["pf-base-url"].value = "http://x"; e.els["pf-key-env"].value = "X_API_KEY";
  e.els["pf-add"].fire("click");
  out.claude = e.sandbox.llmProfilesBody().profiles[0];
  // saved choice comes back; status rows (key_set, residents) are stripped; no key value anywhere
  e = env({ profiles: [{ name: "o", kind: "openai", model: "m", base_url: "https://h/v1", key_env: "O_API_KEY",
    key_set: true, residents: ["Ali Usta"], concurrency: null }], assignments: { "Ali Usta": "o" } }, null);
  await tick();
  out.loaded = e.sandbox.llmProfilesBody(); out.loadedValue = e.assign[1].value;
  e = env(null, { llm: { profiles: [{ name: "s", kind: "openai", model: "m", base_url: "https://h/v1", key_set: false }],
    assignments: {} } }); await tick();
  out.fromStatus = e.sandbox.llmProfilesBody();
  console.log(JSON.stringify(out));
})();
'''

    def block(self):
        js = (self.TEMPLATES / "main_script.html").read_text()
        body = js.split("// ---- model profiles")[1].split("// ---- end model profiles")[0]
        return body.split("\n", 1)[1]

    def run_node(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node yok")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "block.js").write_text(self.block(), encoding="utf-8")
            (Path(tmp) / "driver.js").write_text(self.DRIVER, encoding="utf-8")
            done = subprocess.run([node, "driver.js", "block.js"], cwd=tmp, capture_output=True, text=True,
                                  timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout.strip().splitlines()[-1])

    def test_add_assign_delete_and_the_body_the_page_sends(self):
        got = self.run_node()
        self.assertEqual(got["tpl"], {"name": "opencode", "url": "https://opencode.ai/inference/openai/v1",
                                      "model": "glm-5.3", "key": "OPENCODE_API_KEY"})
        added = got["added"]["profiles"][0]
        self.assertEqual((added["name"], added["kind"], added["model"], added["key_env"], added["ctx"]),
                         ("opencode", "openai", "glm-5.3", "OPENCODE_API_KEY", 32768))
        self.assertEqual((got["list"], got["options"], got["formCleared"]), (1, ["genel", "opencode"], ""))
        self.assertEqual(got["body"]["assignments"], {"Aylin Demir": "opencode"})
        self.assertEqual(got["saved"]["assignments"], {"Aylin Demir": "opencode"})
        self.assertEqual((got["label"], got["labelDefault"]), ("Model: opencode · glm-5.3", "Model: genel"))
        self.assertEqual(got["afterGenel"], {})
        self.assertEqual(got["refused"], {"n": 1, "msgs": 1})
        self.assertEqual(got["reserved"], 1)
        self.assertEqual(got["afterDel"], {"body": {"profiles": [], "assignments": {}}, "options": ["genel"],
                                           "value": "genel"})
        self.assertEqual(got["claude"], {"name": "uzman", "kind": "claude", "model": "sonnet", "concurrency": None})

    def test_saved_choice_and_status_fill_the_page_and_no_key_value_exists(self):
        got = self.run_node()
        self.assertEqual(got["loaded"], {
            "profiles": [{"name": "o", "kind": "openai", "model": "m", "base_url": "https://h/v1",
                          "key_env": "O_API_KEY", "concurrency": None}],
            "assignments": {"Ali Usta": "o"}})
        self.assertEqual(got["loadedValue"], "o")
        self.assertEqual(got["fromStatus"]["profiles"][0]["name"], "s")
        for banned in ("key_set", "residents", "sk-"):
            self.assertNotIn(banned, json.dumps(got["fromStatus"]) + json.dumps(got["loaded"]))

    def test_home_markup_has_the_fields_and_never_a_key_input(self):
        html = (self.TEMPLATES / "home.html").read_text()
        for needle in ('id="pf-name"', 'id="pf-key-env"', 'id="pf-opencode"', 'class="llm-assign"',
                       'id="llm-profile-list"'):
            self.assertIn(needle, html)
        self.assertNotIn('type="password"', html)
        self.assertIn('id="sel-model"', (self.TEMPLATES / "outside_panel.html").read_text())


if __name__ == "__main__":
    unittest.main()
