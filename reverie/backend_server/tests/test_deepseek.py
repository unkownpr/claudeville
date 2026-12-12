"""DeepSeek (OpenAI-compatible remote): json_object body, schema text at the end of the system
message, cache hit/miss usage, USD cost summary. Every HTTP exchange is a fake _http."""

import json
import os
import tempfile
import unittest
from unittest import mock

from persona.prompt_template import claude_structure as cs
from persona.prompt_template import llm_openai as lo
from persona.prompt_template import local_prompt as lp
from tests.test_llm_provider import STEP_JSON, ProviderBase

DS = "https://api.deepseek.com"
SCHEMA = {"type": "object", "properties": {"say": {"type": "string"}}, "required": ["say"]}
MSGS = [{"role": "system", "content": "RULES"}, {"role": "user", "content": "Merhaba"}]


def completion(text, hit=0, miss=0, ct=0, finish="stop"):
    usage = {"prompt_tokens": hit + miss, "completion_tokens": ct,
             "prompt_cache_hit_tokens": hit, "prompt_cache_miss_tokens": miss}
    return 200, {"choices": [{"message": {"content": text}, "finish_reason": finish}], "usage": usage}


def chat(fake, base_url=DS, schema=SCHEMA, msgs=MSGS, **kw):
    with mock.patch.object(lo, "_http", fake):
        return lo.chat(msgs, model="deepseek-flash", base_url=base_url, max_tokens=100,
                       schema=schema, api_key="k-secret-123", **kw)


class TransportTest(unittest.TestCase):
    def test_deepseek_host_detected(self):
        self.assertTrue(lo.is_deepseek("https://api.deepseek.com"))
        self.assertTrue(lo.is_deepseek("https://api.deepseek.com/v1/"))
        self.assertFalse(lo.is_deepseek("http://host.docker.internal:11234/v1"))
        self.assertFalse(lo.is_deepseek("https://api.deepseek.com.evil.example/v1"))

    def test_body_is_json_object_with_schema_at_the_end_of_system(self):
        fake = mock.Mock(return_value=completion('{"say": "Selam"}', hit=5, miss=3, ct=2))
        chat(fake)
        body = fake.call_args.args[2]
        self.assertEqual(body["response_format"], {"type": "json_object"})
        self.assertEqual(body["thinking"], {"type": "disabled"})  # reasoning tokens are billed as output
        self.assertNotIn("chat_template_kwargs", body)
        system, user = body["messages"]
        self.assertTrue(system["content"].startswith("RULES"))
        self.assertIn("JSON", system["content"])
        self.assertTrue(system["content"].endswith(json.dumps(SCHEMA, ensure_ascii=False, sort_keys=True)))
        self.assertEqual(user, MSGS[1])
        self.assertEqual(MSGS[0]["content"], "RULES")  # the caller's list is not changed

    def test_no_system_message_gets_one(self):
        fake = mock.Mock(return_value=completion("{}"))
        chat(fake, msgs=[MSGS[1]])
        msgs = fake.call_args.args[2]["messages"]
        self.assertEqual([m["role"] for m in msgs], ["system", "user"])
        self.assertIn("JSON", msgs[0]["content"])

    def test_no_schema_no_response_format(self):
        fake = mock.Mock(return_value=completion("Selam"))
        chat(fake, schema=None)
        body = fake.call_args.args[2]
        self.assertNotIn("response_format", body)
        self.assertEqual(body["messages"], MSGS)

    def test_local_server_body_unchanged(self):
        fake = mock.Mock(return_value=(200, {"choices": [{"message": {"content": "{}"}}], "usage": {}}))
        with mock.patch.object(lo, "_http", fake):
            lo.chat(MSGS, model="m", base_url="http://fake/v1", max_tokens=100, schema=SCHEMA)
        body = fake.call_args.args[2]
        self.assertEqual(body["response_format"],
                         {"type": "json_schema", "json_schema": {"name": "reply", "schema": SCHEMA}})
        self.assertEqual(body["messages"], MSGS)
        self.assertEqual(body["chat_template_kwargs"], {"enable_thinking": False})

    def test_usage_cache_fields(self):
        r = chat(mock.Mock(return_value=completion('{"say": "x"}', hit=900, miss=100, ct=50)))
        self.assertEqual(r.usage, {"in_tokens": 1000, "out_tokens": 50,
                                   "cache_hit_tokens": 900, "cache_miss_tokens": 100})

    def test_local_usage_has_no_cache_fields(self):
        fake = mock.Mock(return_value=(200, {"choices": [{"message": {"content": "{}"}}],
                                             "usage": {"prompt_tokens": 4, "completion_tokens": 2}}))
        with mock.patch.object(lo, "_http", fake):
            r = lo.chat(MSGS, model="m", base_url="http://fake/v1", max_tokens=9, schema=SCHEMA)
        self.assertEqual(r.usage, {"in_tokens": 4, "out_tokens": 2})

    def test_empty_content_is_an_empty_text_not_an_error(self):
        r = chat(mock.Mock(return_value=completion("  \n ", hit=1, miss=1, ct=1)))
        self.assertEqual((r.text, r.error), ("", None))

    def test_key_only_in_the_header(self):
        fake = mock.Mock(return_value=completion("{}"))
        chat(fake)
        self.assertEqual(fake.call_args.args[4], {"Authorization": "Bearer k-secret-123"})
        self.assertNotIn("k-secret-123", json.dumps(fake.call_args.args[2]))


class CostTest(unittest.TestCase):
    def test_hand_computed_flash_price(self):
        # 2M hit x 0.006 + 1M miss x 0.3 + 0.5M out x 1.2 = 0.012 + 0.3 + 0.6
        usage = {"in_tokens": 3_000_000, "out_tokens": 500_000,
                 "cache_hit_tokens": 2_000_000, "cache_miss_tokens": 1_000_000}
        self.assertAlmostEqual(lo.cost_usd("deepseek-flash", usage), 0.912, places=9)

    def test_unknown_model_or_no_cache_fields_is_none(self):
        usage = {"in_tokens": 1, "out_tokens": 1, "cache_hit_tokens": 1, "cache_miss_tokens": 0}
        self.assertIsNone(lo.cost_usd("deepseek-v4-pro", usage))
        self.assertIsNone(lo.cost_usd("deepseek-flash", {"in_tokens": 1, "out_tokens": 1}))


class DeepSeekRunTest(ProviderBase):
    def setUp(self):
        super().setUp()
        self.folder = tempfile.mkdtemp(prefix="deepseek-")
        for p in (mock.patch.object(cs, "LLM_BASE_URL", DS),
                  mock.patch.object(cs, "LLM_MODEL", "deepseek-flash"),
                  mock.patch.object(cs, "_run_dir", self.folder),
                  mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": "k-secret-123"}),
                  mock.patch.object(cs.secrets_store, "resolve",
                                    lambda n: "k-secret-123" if n == "DEEPSEEK_API_KEY" else None)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lambda: __import__("shutil").rmtree(self.folder, ignore_errors=True))

    def test_default_profile_reads_the_deepseek_key(self):
        fake = self.http(completion(STEP_JSON, hit=800, miss=200, ct=40))
        self.step()
        body = self.body(fake)
        self.assertEqual(body["response_format"], {"type": "json_object"})
        self.assertEqual(fake.call_args.args[4], {"Authorization": "Bearer k-secret-123"})

    def test_consecutive_calls_share_the_whole_system_prefix_up_to_the_schema(self):
        fake = self.http(completion(STEP_JSON), completion(STEP_JSON))
        self.step()
        self.step(sectors=("Çınar Fırın", "Kafe"))
        a, b = (self.body(fake, i)["messages"][0]["content"] for i in (0, 1))
        plain = lp.build_messages(self.persona, "step", "STEP-PROMPT", 16384, 480)[0]["content"]
        self.assertTrue(a.startswith(plain) and b.startswith(plain))
        self.assertNotEqual(a, b)  # only the schema tail differs

    def test_cost_summary_file_and_call_log(self):
        self.http(completion(STEP_JSON, hit=2000, miss=1000, ct=500),
                  completion(STEP_JSON, hit=3000, miss=0, ct=100))
        self.step()
        self.step()
        with open(os.path.join(self.folder, "maliyet.json"), encoding="utf-8") as f:
            total = json.load(f)
        self.assertEqual((total["calls"], total["cache_hit_tokens"], total["cache_miss_tokens"],
                          total["out_tokens"]), (2, 5000, 1000, 600))
        # 5000 x 0.006 + 1000 x 0.3 + 600 x 1.2 = 0.03 + 0.3 + 0.72 per 1M -> 0.00105
        self.assertAlmostEqual(total["cost_usd"], 0.00105, places=9)
        with open(os.path.join(self.folder, cs.CALL_LOG), encoding="utf-8") as f:
            rows = [json.loads(line) for line in f]
        self.assertEqual([(r["cache_hit_tokens"], r["cache_miss_tokens"]) for r in rows],
                         [(2000, 1000), (3000, 0)])
        self.assertNotIn("k-secret-123", json.dumps(rows) + json.dumps(total))

    def test_empty_content_takes_the_retry_path_and_counts_both_calls(self):
        fake = self.http(completion("  ", hit=100, miss=50, ct=1), completion(STEP_JSON, hit=150, miss=0, ct=30))
        result = self.step()
        self.assertEqual(fake.call_count, 2)
        self.assertEqual(result.parse_errors, [])
        with open(os.path.join(self.folder, "maliyet.json"), encoding="utf-8") as f:
            total = json.load(f)
        self.assertEqual((total["cache_hit_tokens"], total["cache_miss_tokens"], total["out_tokens"]),
                         (250, 50, 31))

    def test_answer_without_json_stops_after_one_retry_as_on_the_local_path(self):
        fake = self.http(completion("yok", hit=1, miss=1, ct=1), completion("yine yok", hit=1, miss=1, ct=1))
        result = self.step()
        self.assertEqual(fake.call_count, 2)
        self.assertTrue(result.parse_errors)


class ProbeKeyTest(unittest.TestCase):
    def test_probe_sends_the_account_key_to_models_and_warm_up(self):
        models = {"data": [{"id": "deepseek-flash"}]}
        fake = mock.Mock(side_effect=[(200, models), completion('{"say": "hazırım"}', hit=0, miss=5, ct=2)])
        with mock.patch.object(lo, "_http", fake):
            ok, _msg, _info = lo.probe(base_url="https://api.deepseek.com", model="deepseek-flash",
                                       ctx_needed=1000, schema=SCHEMA, api_key="sk-test-key")
        self.assertTrue(ok)
        for call in fake.call_args_list:
            self.assertEqual(call.args[4], {"Authorization": "Bearer sk-test-key"})
