"""Tests for llm_openai: every HTTP exchange is a fake _http (no real network)."""

import json
import socket
import unittest
import urllib.error
from unittest import mock

from persona.prompt_template import llm_openai as lo
from tests import NetworkInTests

BASE = "http://fake/v1"
MSGS = [{"role": "user", "content": "Merhaba"}]
SCHEMA = {"type": "object", "properties": {"say": {"type": "string"}}, "required": ["say"]}


def completion(text, finish="stop", pt=11, ct=7):
    return 200, {
        "choices": [{"message": {"content": text}, "finish_reason": finish}],
        "usage": {"prompt_tokens": pt, "completion_tokens": ct},
    }


def chat(fake, **kw):
    kw.setdefault("model", "m")
    kw.setdefault("base_url", BASE)
    kw.setdefault("max_tokens", 100)
    with mock.patch.object(lo, "_http", fake):
        return lo.chat(MSGS, **kw)


class ChatTest(unittest.TestCase):
    def test_success_with_schema(self):
        fake = mock.Mock(return_value=completion('{"say": "Selam"}'))
        r = chat(fake, schema=SCHEMA)
        self.assertEqual(r.text, '{"say": "Selam"}')
        self.assertEqual(r.usage, {"in_tokens": 11, "out_tokens": 7})
        self.assertEqual(r.finish, "stop")
        self.assertIsNone(r.error)
        method, url, body, _timeout = fake.call_args.args
        self.assertEqual((method, url), ("POST", BASE + "/chat/completions"))
        self.assertEqual(body["model"], "m")
        self.assertEqual(body["messages"], MSGS)
        self.assertEqual(body["max_tokens"], 100)
        self.assertEqual(body["chat_template_kwargs"], {"enable_thinking": False})
        self.assertEqual(
            body["response_format"],
            {"type": "json_schema", "json_schema": {"name": "reply", "schema": SCHEMA}},
        )

    def test_no_schema_no_response_format(self):
        fake = mock.Mock(return_value=completion("Selam"))
        chat(fake)
        body = fake.call_args.args[2]
        self.assertNotIn("response_format", body)
        self.assertEqual(body["chat_template_kwargs"], {"enable_thinking": False})

    def test_trailing_slash_in_base_url(self):
        fake = mock.Mock(return_value=completion("x"))
        chat(fake, base_url=BASE + "/")
        self.assertEqual(fake.call_args.args[1], BASE + "/chat/completions")

    def test_think_block_dropped(self):
        r = chat(lambda *a: completion("<think>hmm\nuzun düşünce</think>\n  Merhaba!"))
        self.assertEqual(r.text, "Merhaba!")
        self.assertIsNone(r.error)

    def test_400_context(self):
        r = chat(lambda *a: (400, {"error": {"message": "prompt too long for context"}}))
        self.assertEqual(r.error, "context")
        self.assertEqual(r.text, "")
        self.assertIsNone(r.usage)

    def test_400_other_is_api(self):
        r = chat(lambda *a: (400, {"error": {"message": "bad schema"}}))
        self.assertEqual(r.error, "api")

    def test_500_api(self):
        r = chat(lambda *a: (500, {"error": "boom"}))
        self.assertEqual(r.error, "api")

    def test_gateway_codes_are_transport(self):
        # A proxy or tunnel in front of the server answers these when the server is gone
        # (2026-12-10: a dead Colab tunnel gave 530/502 and the outage was never noticed)
        for code in (502, 503, 504, 530):
            self.assertEqual(chat(lambda *a, c=code: (c, {"error": "gone"})).error, "transport", code)

    def test_urlerror_transport(self):
        def boom(*a):
            raise urllib.error.URLError("connection refused")

        self.assertEqual(chat(boom).error, "transport")

    def test_socket_timeout(self):
        def boom(*a):
            raise socket.timeout("timed out")

        self.assertEqual(chat(boom).error, "timeout")

    def test_urlerror_wrapping_timeout(self):
        def boom(*a):
            raise urllib.error.URLError(socket.timeout("timed out"))

        self.assertEqual(chat(boom).error, "timeout")

    def test_garbage_body_is_api(self):
        self.assertEqual(chat(lambda *a: (200, {"nope": 1})).error, "api")


class ProbeTest(unittest.TestCase):
    def run_probe(self, routes, ctx_needed=1000):
        def fake(method, url, body, timeout):
            return routes(method, url, body)

        with mock.patch.object(lo, "_http", fake):
            return lo.probe(base_url=BASE, model="m", ctx_needed=ctx_needed, schema=SCHEMA)

    @staticmethod
    def models(ctx=8192, mid="m"):
        return 200, {"data": [{"id": mid, "context_length": ctx}]}

    def test_ok(self):
        def routes(method, url, body):
            if method == "GET":
                self.assertEqual(url, BASE + "/models")
                return self.models()
            return completion('{"say": "hazırım"}')

        ok, msg, info = self.run_probe(routes)
        self.assertTrue(ok, msg)
        self.assertEqual(info["context_length"], 8192)
        self.assertIn("warm_ms", info)

    def test_model_missing(self):
        ok, msg, _ = self.run_probe(lambda m, u, b: self.models(mid="baska"))
        self.assertFalse(ok)
        self.assertIn("Model bulunamadı", msg)

    def test_ctx_too_small(self):
        ok, msg, info = self.run_probe(lambda m, u, b: self.models(ctx=512))
        self.assertFalse(ok)
        self.assertEqual(info["context_length"], 512)
        self.assertIn("bağlam", msg.lower())

    def test_warmup_bad_json(self):
        def routes(method, url, body):
            return self.models() if method == "GET" else completion("tamam değil {")

        ok, msg, _ = self.run_probe(routes)
        self.assertFalse(ok)
        self.assertIn("JSON", msg)

    def test_server_away(self):
        def boom(*a):
            raise urllib.error.URLError("refused")

        with mock.patch.object(lo, "_http", boom):
            ok, msg, _ = lo.probe(base_url=BASE, model="m", ctx_needed=1, schema=SCHEMA)
        self.assertFalse(ok)
        self.assertTrue(msg)

    def test_server_away_says_what_to_do_not_the_exception(self):
        """No Python exception name on the page; what happened and what to do, by cause."""
        import socket
        for reason, words in [(ConnectionRefusedError(61, "refused"), "kapalı"),
                              (socket.gaierror(8, "nodename"), "adres"),
                              (socket.timeout("timed out"), "yanıt vermedi")]:
            def boom(*a, reason=reason):
                raise urllib.error.URLError(reason)

            with mock.patch.object(lo, "_http", boom), self.assertLogs(lo.__name__) as logs:
                ok, msg, _ = lo.probe(base_url=BASE, model="m", ctx_needed=1, schema=SCHEMA)
            self.assertFalse(ok)
            self.assertIn(words, msg)
            self.assertNotIn("Error", msg)
            self.assertIn(BASE, msg)
            self.assertIn("URLError", "\n".join(logs.output))  # the exception goes to the log

    def test_model_not_loaded_says_what_to_do(self):
        ok, msg, _ = self.run_probe(lambda m, u, b: self.models(mid="baska"))
        self.assertIn("yüklü değil", msg)


class GuardTest(unittest.TestCase):
    def test_real_http_blocked_in_test_package(self):
        # R1: a BaseException, so chat()/probe() cannot turn it into a 'transport' reply
        with self.assertRaises(NetworkInTests) as cm:
            lo._http("GET", "http://127.0.0.1:1/v1/models", None, 1)
        self.assertIn("network in tests", str(cm.exception))

    def test_body_serialisable(self):
        # The fake sees plain JSON-able structures.
        fake = mock.Mock(return_value=completion("x"))
        chat(fake, schema=SCHEMA)
        json.dumps(fake.call_args.args[2])


if __name__ == "__main__":
    unittest.main()
