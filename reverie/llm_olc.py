"""
Measure a local OpenAI-compatible model server (MLX-Serve, llama.cpp, ...).

Usage:
  python reverie/llm_olc.py probe [--base-url URL] [--model M]
  python reverie/llm_olc.py capture --out FILE [--count 20]     (scripted town, no model call)
  python reverie/llm_olc.py replay --bodies FILE [--model M] [--limit 20]

Sends five fixed calm Turkish prompts with a step-like JSON schema and prints
valid JSON n/5, Turkish-looking n/5, generation tok/s, ms p50/max and chars per
token. Exit 1 when fewer than 4 of 5 answers are valid JSON. Not part of the
test gate; it uses the real server.

capture runs the six residents of Çınarlı through a Tuesday on the scripted model (tests.fakes,
no network) and writes `count` real step request bodies, spread over the day, as JSONL. replay
sends those bodies unchanged (only the model swapped) and prints ms / prompt / cached / answer
tokens per call, the medians, bad JSON and cut answers, which answer fields the tokens go to, and
the first ten answers for a Turkish read. Exit 1 when more than a fifth are not JSON objects.
"""

import argparse
import datetime
import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "backend_server"))
from persona.prompt_template import llm_openai  # noqa: E402

DEFAULT_BASE_URL = "http://host.docker.internal:11234/v1"
DEFAULT_MODEL = "mlx-community/Huihui-gemma-4-12B-it-qat-q4_0-unquantized-abliterated-5bit-msq"
MIN_VALID = 4

STEP_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {
            "type": "object",
            "properties": {"description": {"type": "string"}, "duration_min": {"type": "integer"}},
            "required": ["description", "duration_min"],
        },
        "say": {"type": "string"},
        "mood": {"type": "string"},
    },
    "required": ["action", "say", "mood"],
}

_FORMAT = (
    'Cevabı JSON olarak ver: {"action": {"description": "ne yapıyorsun", "duration_min": dakika}, '
    '"say": "yüksek sesle söylediğin tek cümle", "mood": "ruh halin"}.'
)
PROMPTS = [
    f"Sen Çınarlı kasabasının fırıncısı Hasan'sın. Sabah saat 06:00, fırın yeni ısındı. Şimdi ne yapıyorsun? {_FORMAT}",
    f"Sen kasabanın bakkalı Ayşe'sin. Sabah 08:00, dükkânı yeni açtın, kimse yok. Şimdi ne yapıyorsun? {_FORMAT}",
    f"Sen kasabanın eczacısı Mehmet'sin. Öğle 12:30, eczanede sakin bir saat. Şimdi ne yapıyorsun? {_FORMAT}",
    f"Sen kasabanın öğretmeni Zeynep'sin. Öğleden sonra 15:00, okul çıktı, sınıf boş. Şimdi ne yapıyorsun? {_FORMAT}",
    f"Sen kasabanın kahvecisi Ali'sin. Akşam 18:00, kıraathanede birkaç müşteri var. Şimdi ne yapıyorsun? {_FORMAT}",
]

_TR_LETTERS = set("çğıöşüÇĞİÖŞÜ")
_TR_STOPWORDS = {"ve", "bir", "bu", "için", "ile", "de", "da", "ben", "çok", "ama", "mi", "ne", "şimdi", "var", "yok"}


def looks_turkish(text: str) -> bool:
    """Cheap check: any Turkish-only letter, or at least two Turkish stop words."""
    if any(c in _TR_LETTERS for c in text):
        return True
    words = "".join(c.lower() if c.isalpha() else " " for c in text).split()
    return sum(w in _TR_STOPWORDS for w in words) >= 2


def _readable_text(raw: str) -> str:
    """Prose inside the JSON answer (action description, say) when it parses."""
    try:
        obj = json.loads(raw)
    except ValueError:
        return raw
    if not isinstance(obj, dict):
        return raw
    action = obj.get("action")
    parts = [action.get("description", "") if isinstance(action, dict) else "", obj.get("say", "")]
    return " ".join(p for p in parts if isinstance(p, str))


def run_probe(base_url: str, model: str) -> int:
    valid = turkish = 0
    ms: list[int] = []
    out_tokens = chars = 0
    gen_seconds = 0.0
    for prompt in PROMPTS:
        t0 = time.perf_counter()
        reply = llm_openai.chat(
            [{"role": "user", "content": prompt}],
            model=model,
            base_url=base_url,
            max_tokens=320,
            schema=STEP_SCHEMA,
            timeout=120,
        )
        elapsed = time.perf_counter() - t0
        if reply.error:
            print(f"  hata: {reply.error}")
            continue
        ms.append(int(elapsed * 1000))
        try:
            ok = isinstance(json.loads(reply.text), dict)
        except ValueError:
            ok = False
        valid += ok
        if ok and looks_turkish(_readable_text(reply.text)):
            turkish += 1
        tokens = (reply.usage or {}).get("out_tokens", 0)
        out_tokens += tokens
        chars += len(reply.text)
        gen_seconds += elapsed
    print(f"Sunucu: {base_url}  model: {model}")
    print(f"geçerli JSON: {valid}/{len(PROMPTS)}")
    print(f"Türkçe: {turkish}/{len(PROMPTS)}")
    if ms:
        tps = out_tokens / gen_seconds if gen_seconds > 0 else 0.0
        cpt = chars / out_tokens if out_tokens else 0.0
        print(f"üretim: {tps:.1f} tok/s")
        print(f"süre: p50 {int(statistics.median(ms))} ms, max {max(ms)} ms")
        print(f"karakter/token: {cpt:.2f}")
    else:
        print("Hiç cevap alınamadı.")
    return 0 if valid >= MIN_VALID else 1


CAPTURE_UNTIL = datetime.datetime(2026, 12, 8, 20, 0)  # tests.fakes.TUESDAY starts 05:00
REPLAY_MAX_BAD = 0.2


def is_step_body(body: dict) -> bool:
    schema = ((body.get("response_format") or {}).get("json_schema") or {}).get("schema") or {}
    return "continuing" in schema.get("properties", {})


def spread(items: list, count: int) -> list:
    """`count` items evenly over the list (all of them when it is shorter)."""
    if len(items) <= count:
        return list(items)
    return [items[i * len(items) // count] for i in range(count)]


def run_capture(out: str, count: int) -> int:
    from tests.fakes import TownRun  # the scripted town: only capture needs it

    with TownRun(http=True) as town:
        town.step_to(CAPTURE_UNTIL)
        steps = [b for b in town.requests if is_step_body(b)]
    picked = spread(steps, count)
    with open(out, "w", encoding="utf-8") as f:
        for body in picked:
            f.write(json.dumps(body, ensure_ascii=False) + "\n")
    print(f"{len(steps)} adım isteğinden {len(picked)} tanesi yazıldı: {out}")
    return 0 if picked else 1


def field_tokens(text: str, out_tokens: int) -> dict[str, float]:
    """Answer tokens by top-level field (by character share), plus 'boşluk' for indentation."""
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    if not isinstance(data, dict) or not text:
        return {}
    per = out_tokens / len(text)
    shares = {k: len(json.dumps({k: v}, ensure_ascii=False, separators=(",", ":"))) * per
              for k, v in data.items()}
    shares["boşluk"] = (len(text) - len(json.dumps(data, ensure_ascii=False,
                                                   separators=(",", ":")))) * per
    return shares


def run_replay(base_url: str, model: str, bodies_path: str, limit: int) -> int:
    with open(bodies_path, encoding="utf-8") as f:
        bodies = [json.loads(line) for line in f if line.strip()][:limit]
    rows, fields, answers = [], {}, []
    for body in bodies:
        t0 = time.perf_counter()
        try:
            status, data = llm_openai._http("POST", base_url.rstrip("/") + "/chat/completions",
                                            {**body, "model": model}, 300)
        except Exception as e:  # noqa: BLE001
            print(f"  hata: {type(e).__name__}")
            continue
        ms = int((time.perf_counter() - t0) * 1000)
        if status != 200:
            print(f"  hata: HTTP {status}")
            continue
        choice = (data.get("choices") or [{}])[0]
        text = ((choice.get("message") or {}).get("content") or "").strip()
        usage = data.get("usage") or {}
        out = int(usage.get("completion_tokens") or 0)
        cached = int(((usage.get("prompt_tokens_details") or {}).get("cached_tokens")) or 0)
        try:
            ok = isinstance(json.loads(text), dict)
        except ValueError:
            ok = False
        rows.append({"ms": ms, "in": int(usage.get("prompt_tokens") or 0), "cached": cached,
                     "out": out, "ok": ok, "cut": choice.get("finish_reason") == "length"})
        for k, v in field_tokens(text, out).items():
            fields[k] = fields.get(k, 0.0) + v
        answers.append(text)
        r = rows[-1]
        print(f"  {r['ms']} ms  okuma {r['in']} (önbellek {r['cached']})  cevap {r['out']}"
              f"{'' if ok else '  JSON DEĞİL'}{'  KESİLDİ' if r['cut'] else ''}")
    print(f"Sunucu: {base_url}  model: {model}  çağrı: {len(rows)}/{len(bodies)}")
    if not rows:
        print("Hiç cevap alınamadı.")
        return 1
    med = {k: int(statistics.median(r[k] for r in rows)) for k in ("ms", "in", "cached", "out")}
    bad = sum(not r["ok"] for r in rows)
    print(f"ortanca: {med['ms']} ms, okuma {med['in']} token (önbellek {med['cached']}), "
          f"cevap {med['out']} token")
    print(f"geçersiz JSON: {bad}/{len(rows)}  kesilen: {sum(r['cut'] for r in rows)}/{len(rows)}")
    total = sum(fields.values()) or 1.0
    print("cevap tokenı alanlara göre: " + ", ".join(
        f"{k} {v / len(rows):.0f} (%{100 * v / total:.0f})"
        for k, v in sorted(fields.items(), key=lambda kv: -kv[1])))
    for text in answers[:10]:
        print("  > " + " ".join(text.split())[:400])
    return 0 if bad <= REPLAY_MAX_BAD * len(rows) else 1


def parse_args(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Measure a local OpenAI-compatible model server.")
    sub = ap.add_subparsers(dest="mode", required=True)
    p = sub.add_parser("probe", help="five fixed Turkish prompts against the server")
    p.add_argument("--base-url", default=os.environ.get("CLAUDEVILLE_LLM_BASE_URL") or DEFAULT_BASE_URL)
    p.add_argument("--model", default=os.environ.get("CLAUDEVILLE_LLM_MODEL") or DEFAULT_MODEL)
    c = sub.add_parser("capture", help="step request bodies of a scripted town day (no model)")
    c.add_argument("--out", required=True)
    c.add_argument("--count", type=int, default=20)
    r = sub.add_parser("replay", help="send captured step bodies to the server")
    r.add_argument("--bodies", required=True)
    r.add_argument("--limit", type=int, default=20)
    r.add_argument("--base-url", default=os.environ.get("CLAUDEVILLE_LLM_BASE_URL") or DEFAULT_BASE_URL)
    r.add_argument("--model", default=os.environ.get("CLAUDEVILLE_LLM_MODEL") or DEFAULT_MODEL)
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.mode == "capture":
        return run_capture(args.out, args.count)
    if args.mode == "replay":
        return run_replay(args.base_url, args.model, args.bodies, args.limit)
    return run_probe(args.base_url, args.model)


if __name__ == "__main__":
    sys.exit(main())
