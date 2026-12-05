"""Tests for reverie/llm_olc.py probe mode with a fake _http (no real network)."""

import contextlib
import importlib.util
import io
import os
import unittest
from unittest import mock

from persona.prompt_template import llm_openai

_PATH = os.path.join(os.path.dirname(__file__), "..", "..", "llm_olc.py")
_spec = importlib.util.spec_from_file_location("llm_olc", _PATH)
lo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lo)

GOOD = '{"action": {"description": "Fırında ekmek pişiriyor", "duration_min": 30}, "say": "Günaydın, ekmekler çıktı", "mood": "neşeli"}'
ENGLISH = '{"action": {"description": "baking bread", "duration_min": 30}, "say": "hello there", "mood": "ok"}'


def run(replies):
    """replies: list of (status, body) returned per POST in order."""
    it = iter(replies)

    def fake(method, url, body, timeout):
        return next(it)

    out = io.StringIO()
    with mock.patch.object(llm_openai, "_http", fake), contextlib.redirect_stdout(out):
        rc = lo.main(["probe", "--base-url", "http://fake/v1", "--model", "m"])
    return rc, out.getvalue()


def ok(text, pt=100, ct=20):
    return 200, {
        "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": pt, "completion_tokens": ct},
    }


class ProbeModeTest(unittest.TestCase):
    def test_all_valid(self):
        rc, out = run([ok(GOOD)] * 5)
        self.assertEqual(rc, 0)
        self.assertIn("geçerli JSON: 5/5", out)
        self.assertIn("Türkçe: 5/5", out)
        self.assertIn("tok/s", out)
        self.assertIn("p50", out)

    def test_four_valid_still_passes(self):
        rc, out = run([ok(GOOD)] * 4 + [ok("bozuk {")])
        self.assertEqual(rc, 0)
        self.assertIn("geçerli JSON: 4/5", out)

    def test_three_valid_fails(self):
        rc, out = run([ok(GOOD)] * 3 + [ok("x"), ok("y")])
        self.assertEqual(rc, 1)
        self.assertIn("geçerli JSON: 3/5", out)

    def test_turkish_count(self):
        rc, out = run([ok(GOOD)] * 3 + [ok(ENGLISH)] * 2)
        self.assertIn("geçerli JSON: 5/5", out)
        self.assertIn("Türkçe: 3/5", out)
        self.assertEqual(rc, 0)

    def test_server_down(self):
        rc, out = run([(500, {"error": "x"})] * 5)
        self.assertEqual(rc, 1)
        self.assertIn("geçerli JSON: 0/5", out)

    def test_defaults_from_env(self):
        with mock.patch.dict(os.environ, {"CLAUDEVILLE_LLM_BASE_URL": "http://e/v1", "CLAUDEVILLE_LLM_MODEL": "em"}):
            args = lo.parse_args(["probe"])
        self.assertEqual((args.base_url, args.model), ("http://e/v1", "em"))

    def test_defaults_without_env(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDEVILLE_LLM_")}
        with mock.patch.dict(os.environ, env, clear=True):
            args = lo.parse_args(["probe"])
        self.assertEqual(args.base_url, "http://host.docker.internal:11234/v1")
        self.assertEqual(args.model, "mlx-community/Qwen3.5-9B-4bit")

    def test_no_ozet_mode(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            lo.parse_args(["ozet", "x"])


if __name__ == "__main__":
    unittest.main()
