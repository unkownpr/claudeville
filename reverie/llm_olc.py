"""
Measure a local OpenAI-compatible model server (MLX-Serve, llama.cpp, ...).

Usage:
  python reverie/llm_olc.py probe [--base-url URL] [--model M]

Sends five fixed calm Turkish prompts with a step-like JSON schema and prints
valid JSON n/5, Turkish-looking n/5, generation tok/s, ms p50/max and chars per
token. Exit 1 when fewer than 4 of 5 answers are valid JSON. Not part of the
test gate; it uses the real server.
"""

import argparse
import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "backend_server"))
from persona.prompt_template import llm_openai  # noqa: E402

DEFAULT_BASE_URL = "http://host.docker.internal:11234/v1"
DEFAULT_MODEL = "mlx-community/Qwen3.5-9B-4bit"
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


def parse_args(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Measure a local OpenAI-compatible model server.")
    sub = ap.add_subparsers(dest="mode", required=True)
    p = sub.add_parser("probe", help="five fixed Turkish prompts against the server")
    p.add_argument("--base-url", default=os.environ.get("CLAUDEVILLE_LLM_BASE_URL") or DEFAULT_BASE_URL)
    p.add_argument("--model", default=os.environ.get("CLAUDEVILLE_LLM_MODEL") or DEFAULT_MODEL)
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    return run_probe(args.base_url, args.model)


if __name__ == "__main__":
    sys.exit(main())
