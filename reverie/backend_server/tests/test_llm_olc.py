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
        self.assertEqual(args.model, "mlx-community/Huihui-gemma-4-12B-it-qat-q4_0-unquantized-abliterated-5bit-msq")

    def test_no_ozet_mode(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            lo.parse_args(["ozet", "x"])


if __name__ == "__main__":
    unittest.main()


class ReplayTest(unittest.TestCase):
    """replay: captured step bodies go out unchanged but for the model; medians and fields."""

    PRETTY = '{\n  "continuing": true,\n  "thoughts": [\n    {"content": "Ekmek pişti."}\n  ]\n}'
    LINE = '{"continuing":true}'

    def run_replay(self, replies):
        import json
        import tempfile
        body = {"model": "old", "messages": [{"role": "user", "content": "x"}],
                "response_format": {"type": "json_schema",
                                    "json_schema": {"schema": {"properties": {"continuing": {}}}}}}
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write((json.dumps(body) + "\n") * len(replies))
        self.addCleanup(os.unlink, f.name)
        sent, it = [], iter(replies)

        def fake(method, url, body, timeout):
            sent.append(body)
            return next(it)

        out = io.StringIO()
        with mock.patch.object(llm_openai, "_http", fake), contextlib.redirect_stdout(out):
            rc = lo.main(["replay", "--bodies", f.name, "--base-url", "http://fake/v1",
                          "--model", "new"])
        return rc, out.getvalue(), sent

    def test_bodies_go_out_with_the_model_swapped(self):
        rc, text, sent = self.run_replay([ok(self.LINE, 100, 8), ok(self.PRETTY, 120, 30)])
        self.assertEqual(rc, 0)
        self.assertEqual([b["model"] for b in sent], ["new", "new"])
        self.assertEqual(sent[0]["response_format"]["type"], "json_schema")
        self.assertIn("cevap 19 token", text)
        self.assertIn("geçersiz JSON: 0/2", text)

    def test_bad_json_over_a_fifth_fails(self):
        rc, text, _ = self.run_replay([ok("hazırım"), ok(self.LINE)])
        self.assertEqual(rc, 1)
        self.assertIn("geçersiz JSON: 1/2", text)

    def test_indentation_is_counted_as_its_own_field(self):
        shares = lo.field_tokens(self.PRETTY, 30)
        self.assertGreater(shares["boşluk"], 0)
        self.assertEqual(lo.field_tokens(self.LINE, 5)["boşluk"], 0)
        self.assertLess(shares["boşluk"], 30)

    def test_spread_picks_evenly(self):
        self.assertEqual(lo.spread(list(range(10)), 5), [0, 2, 4, 6, 8])
        self.assertEqual(lo.spread([1, 2], 5), [1, 2])
