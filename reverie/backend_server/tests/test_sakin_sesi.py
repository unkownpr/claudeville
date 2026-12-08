"""Resident voices (ElevenLabs) and the key store of the Ayarlar page.

The proxy voices only lines the server registered itself (free text is refused); the key is in no
reply, log or status; the budget, cache, retry and concurrency limits hold; the key store is a 0600
file that never returns a value. No real network (`voice._http` is patched), no real model call.
"""

import json
import os
import stat
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "environment" / "frontend_server"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "frontend_server.settings")

import django  # noqa: E402

django.setup()

from django.test import Client  # noqa: E402
from django.test.utils import setup_test_environment, teardown_test_environment  # noqa: E402

import reverie  # noqa: E402
import secrets_store  # noqa: E402
import voice  # noqa: E402
from persona.prompt_template import claude_structure  # noqa: E402
from tests import test_kasaba_kablo as kablo  # noqa: E402
from translator import views  # noqa: E402

KEY = "sk_test_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
TOKEN = "a" * 32
MP3 = b"ID3-fake-mp3-bytes"


def setUpModule():
    setup_test_environment()


def tearDownModule():
    teardown_test_environment()


class KeyStoreCase(unittest.TestCase):
    """A scratch key file; no ELEVENLABS_API_KEY in the environment unless a test sets it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        env = mock.patch.dict(os.environ, {"CLAUDEVILLE_SECRETS_FILE": str(self.tmp / "keys" / "keys.json")})
        env.start()
        self.addCleanup(env.stop)
        for name in ("ELEVENLABS_API_KEY", "OPENCODE_API_KEY"):
            os.environ.pop(name, None)


class SecretsStoreTest(KeyStoreCase):
    def test_file_is_private_and_holds_the_value(self):
        self.assertIsNone(secrets_store.put("ELEVENLABS_API_KEY", KEY))
        p = secrets_store.path()
        self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(p.parent.stat().st_mode), 0o700)
        self.assertEqual(secrets_store.resolve("ELEVENLABS_API_KEY"), KEY)

    def test_store_wins_over_the_environment_and_env_is_the_fallback(self):
        with mock.patch.dict(os.environ, {"OPENCODE_API_KEY": "env-value-123456"}):
            self.assertEqual(secrets_store.resolve("OPENCODE_API_KEY"), "env-value-123456")  # no file yet
            secrets_store.put("OPENCODE_API_KEY", "stored-value-123456")
            self.assertEqual(secrets_store.resolve("OPENCODE_API_KEY"), "stored-value-123456")
            self.assertTrue(secrets_store.delete("OPENCODE_API_KEY"))
            self.assertEqual(secrets_store.resolve("OPENCODE_API_KEY"), "env-value-123456")
        self.assertIsNone(secrets_store.resolve("OPENCODE_API_KEY"))
        self.assertIsNone(secrets_store.resolve(None))

    def test_status_never_carries_the_value(self):
        secrets_store.put("ELEVENLABS_API_KEY", KEY)
        rows = {r["name"]: r for r in secrets_store.status()}
        self.assertEqual(rows["ELEVENLABS_API_KEY"], {"name": "ELEVENLABS_API_KEY", "stored": True,
                                                      "last4": KEY[-4:], "env": False})
        self.assertNotIn(KEY, json.dumps(secrets_store.status()))
        self.assertFalse(rows["OPENCODE_API_KEY"]["stored"])

    def test_short_values_show_no_characters(self):
        secrets_store.put("OPENCODE_API_KEY", "shortval9")
        row = next(r for r in secrets_store.status() if r["name"] == "OPENCODE_API_KEY")
        self.assertTrue(row["stored"])
        self.assertIsNone(row["last4"])

    def test_bad_names_and_values_are_refused_without_echoing_them(self):
        for name, value in (("lower_api_key", KEY), ("NOT_A_SECRET", KEY), ("X_API_KEY", "short"),
                            ("X_API_KEY", "has space inside it"), ("X_API_KEY", 5), (None, KEY)):
            reason = secrets_store.put(name, value)
            self.assertTrue(reason)
            if isinstance(value, str):
                self.assertNotIn(value, reason)
        self.assertFalse(secrets_store.path().exists())

    def test_delete_unknown_and_unreadable_file(self):
        self.assertFalse(secrets_store.delete("ELEVENLABS_API_KEY"))
        secrets_store.path().parent.mkdir(parents=True)
        secrets_store.path().write_text("not json")
        self.assertIsNone(secrets_store.resolve("ELEVENLABS_API_KEY"))

    def test_name_rule_is_the_profile_key_env_rule(self):
        self.assertEqual(secrets_store.NAME_RE.pattern, reverie.KEY_ENV_RE.pattern)

    def test_store_is_git_and_docker_ignored(self):
        self.assertIn(".secrets/", (REPO / ".gitignore").read_text().splitlines())
        self.assertIn(".secrets", (REPO / ".dockerignore").read_text().splitlines())
        # the default path is that ignored folder
        os.environ.pop("CLAUDEVILLE_SECRETS_FILE")
        self.assertEqual(secrets_store.path(), REPO / ".secrets" / "keys.json")

    def test_model_call_reads_the_store_then_the_environment(self):
        profile = {"key_env": "OPENCODE_API_KEY"}
        self.assertIsNone(claude_structure._api_key(profile))
        self.assertEqual(claude_structure.missing_keys({"p": profile}, {"A": "p"}), ["OPENCODE_API_KEY"])
        secrets_store.put("OPENCODE_API_KEY", "stored-value-123456")
        self.assertEqual(claude_structure._api_key(profile), "stored-value-123456")
        self.assertEqual(claude_structure.missing_keys({"p": profile}, {"A": "p"}), [])
        self.assertIsNone(claude_structure._api_key({"key_env": None}))


class VoiceCase(KeyStoreCase):
    def setUp(self):
        super().setUp()
        secrets_store.put("ELEVENLABS_API_KEY", KEY)
        self.v = voice.Voice()
        self.v.reset(self.tmp / "run" / "voice")
        self.calls = []       # text-to-speech calls
        self.list_calls = []  # voice list calls
        self.reply = [(200, MP3)]  # text-to-speech answers, consumed in order; the last one repeats
        self.voices_reply = (200, b'{"voices": []}')  # GET /v1/voices
        for target, new in (("_http", self.fake_http), ("BACKOFF", 0)):
            p = mock.patch.object(voice, target, new)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(voice.time, "sleep")
        p.start()
        self.addCleanup(p.stop)

    def fake_http(self, method, url, body, timeout, headers):
        if url.endswith("/v1/voices"):
            self.list_calls.append(url)
            return self.voices_reply
        self.calls.append((method, url, body, headers))
        step = self.reply.pop(0) if len(self.reply) > 1 else self.reply[0]
        if isinstance(step, BaseException):
            raise step
        return step

    def line(self, text="Merhaba komşu", speaker="A", kind="say"):
        return self.v.register(speaker, text, kind)

    def tts_calls(self):
        return [c for c in self.calls if "/text-to-speech/" in c[1]]


class VoiceProxyTest(VoiceCase):
    def test_only_a_registered_line_is_voiced_and_the_call_carries_nothing_else(self):
        lid = self.line()
        self.assertEqual(self.v.audio("A", lid), (200, MP3))
        (method, url, body, headers), = self.calls
        self.assertEqual(method, "POST")
        self.assertTrue(url.startswith("https://api.elevenlabs.io/v1/text-to-speech/"))
        self.assertIn("output_format=mp3_44100_128", url)
        self.assertEqual(body, {"text": "Merhaba komşu", "model_id": "eleven_flash_v2_5"})
        self.assertEqual(headers, {"xi-api-key": KEY})

    def test_free_text_and_foreign_ids_are_refused_without_a_call(self):
        lid = self.line()
        for who, what in (("A", "Merhaba komşu"), ("A", "0" * 20), ("B", lid), ("A", None), (None, lid), ("A", 5)):
            status, body = self.v.audio(who, what)
            self.assertEqual((status, body), (404, {"reason": "unknown_line"}), (who, what))
        self.assertEqual(self.calls, [])

    def test_no_key_means_off_with_a_reason_and_no_network(self):
        secrets_store.delete("ELEVENLABS_API_KEY")
        lid = self.line()
        self.assertEqual(self.v.audio("A", lid), (503, {"reason": "no_key"}))
        st = self.v.status()
        self.assertFalse(st["enabled"])
        self.assertEqual(st["reason"], "no_key")
        self.assertIn("ELEVENLABS_API_KEY", st["message"])
        self.assertEqual(self.calls, [])

    def test_environment_key_works_without_the_store(self):
        secrets_store.delete("ELEVENLABS_API_KEY")
        with mock.patch.dict(os.environ, {"ELEVENLABS_API_KEY": KEY}):
            self.assertTrue(self.v.status()["enabled"])
            self.assertEqual(self.v.audio("A", self.line())[0], 200)
        self.assertEqual(self.calls[0][3], {"xi-api-key": KEY})

    def test_budget_stops_the_call_before_the_network(self):
        self.assertIsNone(self.v.configure(10, None))
        lid = self.line("Bu satır on karakterden uzun")
        self.assertEqual(self.v.audio("A", lid), (402, {"reason": "budget"}))
        self.assertEqual(self.tts_calls(), [])
        self.assertEqual(self.v.status()["remaining_chars"], 10)

    def test_budget_counts_what_was_spoken_and_a_failed_call_is_refunded(self):
        self.v.configure(100, None)
        self.assertEqual(self.v.audio("A", self.line("Merhaba"))[0], 200)
        self.assertEqual(self.v.status()["spent_chars"], 7)
        self.reply = [(500, b"")]
        self.assertEqual(self.v.audio("A", self.line("Başka satır"))[0], 502)
        self.assertEqual(self.v.status()["spent_chars"], 7)
        # the ledger of the run survives a restart of the process
        again = voice.Voice()
        again.reset(self.tmp / "run" / "voice")
        self.assertEqual(again.status()["spent_chars"], 7)

    def test_second_listen_comes_from_the_cache_and_is_free(self):
        lid = self.line()
        self.assertEqual(self.v.audio("A", lid), (200, MP3))
        spent = self.v.status()["spent_chars"]
        self.reply = [(500, b"")]  # would fail if it went to the network
        self.assertEqual(self.v.audio("A", lid), (200, MP3))
        self.assertEqual(len(self.tts_calls()), 1)
        self.assertEqual(self.v.status()["spent_chars"], spent)
        self.assertEqual(len(list((self.tmp / "run" / "voice").glob("*.mp3"))), 1)
        self.v.configure(0, None)  # even with the budget gone
        self.assertEqual(self.v.audio("A", lid)[0], 200)

    def test_lines_are_cut_to_the_length_limit(self):
        lid = self.line("x" * 1000)
        self.v.audio("A", lid)
        self.assertEqual(len(self.calls[0][2]["text"]), voice.SAY_MAX)
        self.calls.clear()
        lid = self.line("y" * 1000, kind="think")
        self.v.audio("A", lid)
        self.assertEqual(len(self.calls[0][2]["text"]), voice.THINK_MAX)

    def test_load_faults_are_retried_then_given_up(self):
        self.reply = [OSError("boom"), (500, b""), (200, MP3)]
        self.assertEqual(self.v.audio("A", self.line()), (200, MP3))
        self.assertEqual(len(self.tts_calls()), 3)
        self.calls.clear()
        self.reply = [OSError("down")]
        self.assertEqual(self.v.audio("A", self.line("Başka bir satır")), (504, {"reason": "unreachable"}))
        self.assertEqual(len(self.tts_calls()), voice.RETRIES + 1)
        self.assertEqual(self.v.status()["spent_chars"], len("Merhaba komşu"))

    def test_a_rejected_key_or_quota_is_not_retried(self):
        self.reply = [(401, b'{"detail": {"status": "invalid_api_key"}}')]
        self.assertEqual(self.v.audio("A", self.line()), (502, {"reason": "key_rejected"}))
        self.assertEqual(len(self.calls), 1)
        self.reply = [(401, b'{"detail": {"status": "quota_exceeded"}}')]
        self.assertEqual(self.v.audio("A", self.line("Yeni satır")), (502, {"reason": "quota"}))

    def test_rate_limit_is_load_only_for_system_busy(self):
        self.reply = [(429, b'{"detail": {"status": "system_busy"}}'), (200, MP3)]
        self.assertEqual(self.v.audio("A", self.line())[0], 200)
        self.assertEqual(len(self.calls), 2)
        self.calls.clear()
        self.reply = [(429, b'{"detail": {"status": "too_many_concurrent_requests"}}')]
        self.assertEqual(self.v.audio("A", self.line("Öteki satır")), (429, {"reason": "busy"}))
        self.assertEqual(len(self.calls), 1)

    def test_concurrent_calls_are_capped(self):
        for _ in range(voice.CONCURRENCY):
            self.assertTrue(self.v.sem.acquire(blocking=False))
        before = self.v.status()["spent_chars"]
        self.assertEqual(self.v.audio("A", self.line()), (429, {"reason": "busy"}))
        self.assertEqual(self.tts_calls(), [])
        self.assertEqual(self.v.status()["spent_chars"], before)

    def test_key_is_in_no_status_error_or_log(self):
        secrets_store.put("ELEVENLABS_API_KEY", KEY)
        seen = [json.dumps(self.v.status())]
        with self.assertLogs("voice", level="DEBUG") as logs:
            self.reply = [OSError(f"connect failed for {KEY}")]
            seen.append(json.dumps(self.v.audio("A", self.line())[1]))
            self.reply = [(401, f'{{"detail": "{KEY} is wrong"}}'.encode())]
            seen.append(json.dumps(self.v.audio("A", self.line("Bir satır daha"))[1]))
            self.reply = [(200, MP3)]
            self.v.audio("A", self.line("Üçüncü satır"))
            seen.append(json.dumps(self.v.status()))
            seen.append("\n".join(logs.output))
        for text in seen:
            self.assertNotIn(KEY, text)
        self.assertNotIn(KEY[:12], "".join(seen))


class VoiceChoiceTest(VoiceCase):
    ACCOUNT = {"voices": [
        {"voice_id": "FEM1111111111", "name": "Ayşe", "category": "premade", "labels": {"gender": "female", "age": "middle_aged"}},
        {"voice_id": "FEM2222222222", "name": "Elif", "category": "premade", "labels": {"gender": "female", "age": "young"}},
        {"voice_id": "MAL1111111111", "name": "Burak", "category": "premade", "labels": {"gender": "male", "age": "middle_aged"}},
        {"voice_id": "MAL2222222222", "name": "Cem", "category": "premade", "labels": {"gender": "male", "age": "old"}},
        {"voice_id": "CLONE00000000", "name": "Klon", "category": "cloned", "labels": {"gender": "female", "age": "middle_aged"}},
        {"voice_id": "bad id!", "name": "Bozuk"},
    ]}

    def setUp(self):
        super().setUp()
        self.voices_reply = (200, json.dumps(self.ACCOUNT).encode())

    def test_default_follows_gender_and_age_and_prefers_premade(self):
        d = self.v.defaults(["Hasan Yılmaz", "Nermin Şahin", "Buse Yıldırım"])  # erkek 54, kadın 44, kadın 20
        self.assertEqual(d["Hasan Yılmaz"], "MAL1111111111")
        self.assertEqual(d["Nermin Şahin"], "FEM1111111111")
        self.assertEqual(d["Buse Yıldırım"], "FEM2222222222")
        self.assertEqual(self.v.defaults(["Hasan Yılmaz"]), {"Hasan Yılmaz": "MAL1111111111"})  # stable

    def test_voice_list_is_cached_and_only_safe_fields_leave(self):
        out = self.v.voices()
        self.v.voices()
        self.assertEqual(len(self.list_calls), 1)
        self.assertEqual({"voice_id", "name", "gender", "age", "premade"}, set(out[0]))
        self.assertNotIn("bad id!", [v["voice_id"] for v in out])

    def test_the_owner_choice_wins_and_is_checked(self):
        self.assertIsNone(self.v.configure(None, {"Hasan Yılmaz": "ABCDEFGH12345"}))
        self.assertEqual(self.v.voice_for("Hasan Yılmaz"), "ABCDEFGH12345")
        self.assertEqual(self.v.status()["voices"], {"Hasan Yılmaz": "ABCDEFGH12345"})
        for bad in ({"A": "no spaces allowed"}, {"A": 5}, {5: "ABCDEFGH12345"}, ["x"], {"A": "../../etc"}):
            self.assertTrue(self.v.configure(None, bad), bad)
        for bad in (-1, 10**9, 1.5, "20000", True):
            self.assertTrue(self.v.configure(bad, None), bad)
        self.assertEqual(self.v.status()["voices"], {"Hasan Yılmaz": "ABCDEFGH12345"})  # nothing half applied

    def test_a_voice_list_that_fails_falls_back_to_the_documented_voices(self):
        self.voices_reply = (500, b"")
        self.assertEqual(self.v.voice_for("Nermin Şahin"), voice.FALLBACK["female"])
        self.assertEqual(self.v.voice_for("Hasan Yılmaz"), voice.FALLBACK["male"])


class VoiceListFailureTest(VoiceCase):
    def test_a_failed_voice_list_is_not_asked_for_again_for_five_minutes(self):
        self.voices_reply = (500, b"")
        self.assertEqual(self.v.voices(), [])
        asked = len(self.list_calls)
        for _ in range(3):
            self.v.voice_for("Nermin Şahin")
        self.assertEqual(len(self.list_calls), asked)  # one failed fetch only, not one per line
        later = voice.time.monotonic() + voice.VOICES_FAIL_TTL + 1
        with mock.patch.object(voice.time, "monotonic", return_value=later):
            self.v.voices()
        self.assertGreater(len(self.list_calls), asked)  # asked again after the pause

    def test_the_list_call_counts_against_the_concurrency_limit(self):
        for _ in range(voice.CONCURRENCY):
            self.v.sem.acquire()
        with mock.patch.object(voice, "TIMEOUT", 0.05):
            self.assertEqual(self.v.voices(), [])
        self.assertEqual(self.list_calls, [])  # no slot, no call, and no negative cache either
        for _ in range(voice.CONCURRENCY):
            self.v.sem.release()
        self.v.voices()
        self.assertTrue(self.list_calls)


class VoiceSameLineTest(VoiceCase):
    def test_two_parallel_requests_for_one_line_pay_once(self):
        gate = threading.Event()

        def slow(method, url, body, timeout, headers):
            self.calls.append((method, url, body, headers))
            gate.wait(0.3)
            return 200, MP3

        lid = self.line("Merhaba komşu")
        out = []
        with mock.patch.object(voice, "_http", slow):
            threads = [threading.Thread(target=lambda: out.append(self.v.audio("A", lid))) for _ in range(2)]
            for t in threads:
                t.start()
            gate.set()
            for t in threads:
                t.join(5)
        self.assertEqual(out, [(200, MP3), (200, MP3)])
        self.assertEqual(len(self.tts_calls()), 1)
        self.assertEqual(self.v.status()["spent_chars"], len("Merhaba komşu"))


class StepPayloadTest(VoiceCase):
    @staticmethod
    def node(node_id, subject, predicate, text):
        return SimpleNamespace(node_id=node_id, subject=subject, predicate=predicate, description=text)

    def persona(self, chat=None, nodes=()):
        return SimpleNamespace(scratch=SimpleNamespace(chat=chat), a_mem=SimpleNamespace(seq_thought=list(nodes)))

    def test_chat_ids_run_parallel_to_the_chat_and_skip_the_visitor(self):
        p = self.persona([["A", "Selam"], ["Ziyaretçi", "merhaba"], ["B", "Hoş geldin"]])
        out = self.v.step_payload("A", p, {"A", "B"})
        ids = out["chat"]
        self.assertEqual(len(ids), 3)
        self.assertIsNone(ids[1])
        self.assertEqual(self.v.audio("A", ids[0])[0], 200)
        self.assertEqual(self.v.audio("B", ids[2])[0], 200)
        self.assertEqual(self.v.audio("Ziyaretçi", ids[0])[0], 404)

    def test_thought_is_voiced_once_and_only_a_thought_of_the_resident(self):
        n = self.node("node_5", "A", "thought", "Bugün hava güzel, fırına uğramalıyım.")
        p = self.persona(nodes=[n])
        out = self.v.step_payload("A", p, {"A"})
        self.assertEqual(out["thought"]["text"], "Bugün hava güzel, fırına uğramalıyım.")
        self.assertEqual(self.v.audio("A", out["thought"]["id"])[0], 200)
        self.assertIsNone(self.v.step_payload("A", p, {"A"}))  # same node: nothing new
        p.a_mem.seq_thought.insert(0, self.node("node_6", "A", "is", "bir yansıma"))
        self.assertIsNone(self.v.step_payload("A", p, {"A"}))
        p.a_mem.seq_thought.insert(0, self.node("node_7", "B", "thought", "başkasının"))
        self.assertIsNone(self.v.step_payload("A", p, {"A"}))
        p.a_mem.seq_thought.insert(0, self.node("node_8", "A", "thought", "yeni düşünce"))
        self.assertEqual(self.v.step_payload("A", p, {"A"})["thought"]["text"], "yeni düşünce")

    def test_an_english_thought_is_not_voiced_but_a_turkish_one_is(self):
        p = self.persona(nodes=[self.node("node_9", "A", "thought",
                                          "I think the bakery is going to be busy today and I felt tired.")])
        self.assertIsNone(self.v.step_payload("A", p, {"A"}))
        p.a_mem.seq_thought.insert(0, self.node("node_10", "A", "thought", "Bugün fırın çok kalabalık olacak gibi."))
        self.assertEqual(self.v.step_payload("A", p, {"A"})["thought"]["text"],
                         "Bugün fırın çok kalabalık olacak gibi.")

    def test_a_persona_without_memory_or_chat_gives_nothing(self):
        self.assertIsNone(self.v.step_payload("A", SimpleNamespace(scratch=SimpleNamespace(chat=None)), {"A"}))

    def test_ids_belong_to_the_run(self):
        a = self.line()
        other = voice.Voice()
        other.reset(self.tmp / "other" / "voice")
        self.assertNotEqual(other.register("A", "Merhaba komşu", "say"), a)


class FlaskRoutesTest(kablo.ServerCase):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        env = mock.patch.dict(os.environ, {"CLAUDEVILLE_SECRETS_FILE": str(self.tmp / "keys.json")})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("ELEVENLABS_API_KEY", None)
        self.v = voice.Voice()
        self.v.reset(self.tmp / "voice")
        p = mock.patch.object(voice, "VOICE", self.v)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(voice, "_http", side_effect=lambda *a: (200, MP3))
        self.http = p.start()
        self.addCleanup(p.stop)
        self.far = {"REMOTE_ADDR": "10.0.0.7"}

    def test_a_secret_value_comes_back_in_no_reply(self):
        bodies = []
        r = self.client.post("/secrets", json={"name": "ELEVENLABS_API_KEY", "value": KEY})
        bodies.append(r.get_data(as_text=True))
        self.assertEqual(r.status_code, 200)
        bodies.append(self.client.get("/secrets").get_data(as_text=True))
        bodies.append(self.client.get("/status").get_data(as_text=True))
        bodies.append(self.client.get("/voice/voices").get_data(as_text=True))
        bodies.append(self.client.post("/secrets", json={"name": "bad", "value": KEY}).get_data(as_text=True))
        bodies.append(self.client.post("/voice/settings", json={"budget_chars": 5000}).get_data(as_text=True))
        r = self.client.delete("/secrets", json={"name": "ELEVENLABS_API_KEY"})
        bodies.append(r.get_data(as_text=True))
        bodies.append(self.client.delete("/secrets", json={"name": "ELEVENLABS_API_KEY"}).get_data(as_text=True))
        for body in bodies:
            self.assertNotIn(KEY, body)
        self.assertIsNone(secrets_store.resolve("ELEVENLABS_API_KEY"))  # the delete worked
        self.assertEqual(self.client.delete("/secrets", json={"name": "ELEVENLABS_API_KEY"}).status_code, 404)

    def test_stored_key_shows_as_saved_with_its_last_four(self):
        self.client.post("/secrets", json={"name": "ELEVENLABS_API_KEY", "value": KEY})
        row = next(k for k in self.client.get("/secrets").get_json()["keys"] if k["name"] == "ELEVENLABS_API_KEY")
        self.assertEqual((row["stored"], row["last4"]), (True, KEY[-4:]))
        voice_status = self.client.get("/status").get_json()["voice"]
        self.assertTrue(voice_status["enabled"])

    def test_status_says_why_the_voice_is_off(self):
        st = self.client.get("/status").get_json()["voice"]
        self.assertEqual((st["enabled"], st["reason"]), (False, "no_key"))
        self.assertEqual(st["budget_chars"], voice._budget_default())

    def test_secret_and_voice_routes_refuse_non_loopback(self):
        far = {"environ_base": self.far}
        self.assertEqual(self.client.get("/secrets", **far).status_code, 403)
        self.assertEqual(self.client.post("/secrets", json={"name": "X_API_KEY", "value": KEY}, **far).status_code, 403)
        self.assertEqual(self.client.delete("/secrets", json={"name": "X_API_KEY"}, **far).status_code, 403)
        self.assertEqual(self.client.get("/voice/voices", **far).status_code, 403)
        self.assertEqual(self.client.post("/voice/settings", json={"budget_chars": 1}, **far).status_code, 403)
        self.assertFalse(secrets_store.path().exists())

    def test_settings_are_checked_and_applied(self):
        r = self.client.post("/voice/settings", json={"budget_chars": 1234, "voices": {"A": "ABCDEFGH12345"}})
        self.assertEqual((r.status_code, r.get_json()["budget_chars"]), (200, 1234))
        self.assertEqual(self.client.post("/voice/settings", json={"budget_chars": -5}).status_code, 400)
        self.assertEqual(self.v.budget, 1234)

    def test_voice_needs_a_started_run_and_a_registered_line(self):
        secrets_store.put("ELEVENLABS_API_KEY", KEY)
        lid = self.v.register("A", "Merhaba komşu", "say")
        self.assertEqual(self.client.post("/voice", json={"name": "A", "line": lid}).status_code, 403)  # not started
        sid = self.start()
        head = {reverie.START_ID_HEADER: sid}
        ok = self.client.post("/voice", json={"name": "A", "line": lid}, headers=head)
        self.assertEqual((ok.status_code, ok.mimetype, ok.data), (200, "audio/mpeg", MP3))
        free = self.client.post("/voice", json={"name": "A", "text": "serbest metin"}, headers=head)
        self.assertEqual(free.status_code, 404)
        self.assertEqual(self.client.post("/voice", data="nope", headers=head).status_code, 404)
        self.assertEqual(len([c for c in self.http.call_args_list if "text-to-speech" in c.args[1]]), 1)

    def test_movement_payload_carries_ids_for_the_lines_of_the_step(self):
        # the step builder calls voice.VOICE.step_payload(name, persona, personas): see StepPayloadTest;
        # here only that the call is wired into the movement dict
        src = (REPO / "reverie/backend_server/reverie.py").read_text()
        self.assertIn('voice.VOICE.step_payload(name, persona, self.personas)', src)
        self.assertIn('movements["persona"][name]["voice"] = voiced', src)
        self.assertIn('voice.VOICE.reset(f"{sim_folder}/voice")', src)


class DjangoProxyTest(unittest.TestCase):
    def started_client(self):
        client = Client(enforce_csrf_checks=True)
        client.cookies["csrftoken"] = TOKEN
        session = client.session
        session["started"] = True
        session["start_id"] = "sid-1"
        session.save()
        from django.conf import settings
        client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key
        return client

    def post(self, client, url, body, **extra):
        return client.post(url, data=json.dumps(body), content_type="application/json",
                           HTTP_X_CSRFTOKEN=TOKEN, **extra)

    @staticmethod
    def backend(payload=None, status=200, content=b""):
        r = mock.MagicMock()
        r.status_code = status
        r.content = content
        r.json.return_value = payload if payload is not None else {}
        return r

    def test_voice_takes_a_name_and_a_line_id_and_nothing_else(self):
        client = self.started_client()
        with mock.patch.object(views.requests, "post") as post:
            for body in ({"name": "A", "line": "x", "text": "serbest"}, {"text": "serbest"}, {"name": "A"},
                         {"name": "A", "line": 5}, {"name": "A", "line": "x" * 200}, {}):
                self.assertEqual(self.post(client, "/api/voice/", body).status_code, 400, body)
            post.assert_not_called()

    def test_voice_needs_a_started_visitor_and_the_csrf_token(self):
        fresh = Client(enforce_csrf_checks=True)
        fresh.cookies["csrftoken"] = TOKEN
        with mock.patch.object(views.requests, "post") as post:
            self.assertEqual(self.post(fresh, "/api/voice/", {"name": "A", "line": "x"}).status_code, 403)
            no_token = self.started_client().post("/api/voice/", data='{"name": "A", "line": "x"}',
                                                  content_type="application/json")
            self.assertEqual(no_token.status_code, 403)
            post.assert_not_called()

    def test_voice_passes_the_audio_and_the_start_id(self):
        client = self.started_client()
        with mock.patch.object(views.requests, "post", return_value=self.backend(content=MP3)) as post:
            r = self.post(client, "/api/voice/", {"name": "A", "line": "abc"})
        self.assertEqual((r.status_code, r["Content-Type"], r.content), (200, "audio/mpeg", MP3))
        self.assertEqual(r["Cache-Control"], "no-store")
        self.assertEqual(post.call_args.kwargs["json"], {"name": "A", "line": "abc"})
        self.assertEqual(post.call_args.kwargs["headers"], {"X-Start-Id": "sid-1"})

    def test_voice_reports_the_reason_when_the_backend_refuses(self):
        client = self.started_client()
        refused = self.backend({"reason": "budget", "secret": KEY}, status=402)
        with mock.patch.object(views.requests, "post", return_value=refused):
            r = self.post(client, "/api/voice/", {"name": "A", "line": "abc"})
        self.assertEqual((r.status_code, r.json()), (402, {"reason": "budget"}))

    def test_secrets_post_and_delete_need_the_same_origin_token(self):
        body = {"name": "ELEVENLABS_API_KEY", "value": KEY}
        keys = self.backend({"keys": [{"name": "ELEVENLABS_API_KEY", "stored": True, "last4": KEY[-4:], "env": False}]})
        with mock.patch.object(views.requests, "request", return_value=keys) as req:
            plain = Client(enforce_csrf_checks=True)
            for method in ("post", "delete"):
                r = getattr(plain, method)("/api/secrets/", data=json.dumps(body), content_type="application/json")
                self.assertEqual(r.status_code, 403, method)
            cross = Client(enforce_csrf_checks=True)
            cross.cookies["csrftoken"] = TOKEN
            r = self.post(cross, "/api/secrets/", body, HTTP_ORIGIN="https://evil.example")
            self.assertEqual(r.status_code, 403)
            req.assert_not_called()
            r = self.post(cross, "/api/secrets/", body, HTTP_ORIGIN="http://testserver")
            self.assertEqual(r.status_code, 200)
        self.assertNotIn(KEY, r.content.decode())
        self.assertEqual(req.call_args.args[:2], ("POST", f"{views.BACKEND_URL}/secrets"))
        self.assertEqual(req.call_args.kwargs["json"], body)
        self.assertEqual(r["Cache-Control"], "no-store")

    def test_secrets_get_is_a_pass_through_of_names_and_last_four(self):
        keys = self.backend({"keys": [{"name": "OPENCODE_API_KEY", "stored": True, "last4": "wxyz", "env": False}]})
        with mock.patch.object(views.requests, "request", return_value=keys):
            r = Client().get("/api/secrets/")
        self.assertEqual(r.json()["keys"][0]["last4"], "wxyz")
        self.assertEqual(Client().put("/api/secrets/").status_code, 405)

    def test_ayarlar_page_has_a_password_field_and_the_token(self):
        r = Client().get("/ayarlar")
        html = r.content.decode()
        self.assertEqual(r.status_code, 200)
        self.assertIn('id="ay-key-value" type="password"', html)
        self.assertIn('autocomplete="new-password"', html)
        self.assertRegex(html, r'CSRF_TOKEN = "[^"]+"')
        for section in ("Modeller", "Ses", "Anahtarlar"):
            self.assertIn(f">{section}</h2>", html)

    def test_settings_menu_links_to_the_page_and_compose_passes_the_key(self):
        home = (REPO / "environment/frontend_server/templates/home/home.html").read_text()
        self.assertIn("{% url 'ayarlar' %}", home)
        self.assertIn('id="voice_button"', home)
        compose = (REPO / "docker-compose.yml").read_text()
        self.assertIn("ELEVENLABS_API_KEY: ${ELEVENLABS_API_KEY:-}", compose)
        self.assertNotIn("sk_", compose)


if __name__ == "__main__":
    unittest.main()
