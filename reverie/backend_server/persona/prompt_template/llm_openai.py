"""OpenAI-compatible chat transport (MLX-Serve, llama.cpp, ...). Leaf module:
stdlib only, no project imports, no environment reads (the caller passes
base_url/model and, for a remote account, the key; the key goes only into the
Authorization header and is never logged, returned or put in an error). All network access goes through `_http`, which tests patch.
"""

import json
import logging
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, NamedTuple

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)
_CONTEXT_HINTS = ("context", "length", "too long")


class Reply(NamedTuple):
    """Same field order as claude_structure.ModelReply; error is None or one of
    'timeout' | 'transport' | 'api' | 'context'."""

    text: str
    usage: dict[str, int] | None
    finish: str | None
    error: str | None
    # an 'api' fault that is only load (HTTP 429 / 529), not a fault of the key or account
    transient: bool = False


DEEPSEEK_HOST = "api.deepseek.com"
# DeepSeek takes response_format text | json_object only; json_object needs the word "json" and the
# shape in the prompt. The shape goes at the END of the system message so what comes before it
# (rules, identity) stays byte-identical between calls and hits the prefix cache.
_JSON_SCHEMA_NOTE = ("Reply with exactly one JSON object and nothing else. "
                     "It must match this JSON Schema:\n")
# ponytail: USD per 1M tokens (hit, miss, out), normal hours, from api-docs.deepseek.com; the
# discount hours (half price) are not modelled, so the summary is an upper bound. Update by hand.
PRICES_PER_M = {"deepseek-flash": (0.006, 0.3, 1.2)}


def is_deepseek(base_url: str) -> bool:
    return urllib.parse.urlsplit(base_url).hostname == DEEPSEEK_HOST


def cost_usd(model: str, usage: dict | None) -> float | None:
    """USD of one call (or a sum of calls) from cache hit/miss/out tokens; None when the usage has
    no cache fields (not DeepSeek) or the model has no price in the table."""
    price = PRICES_PER_M.get(model)
    if price is None or not usage or "cache_hit_tokens" not in usage:
        return None
    hit, miss, out = price
    return (usage["cache_hit_tokens"] * hit + usage.get("cache_miss_tokens", 0) * miss
            + usage.get("out_tokens", 0) * out) / 1_000_000


def _with_schema_note(messages: list[dict], schema: dict) -> list[dict]:
    note = _JSON_SCHEMA_NOTE + json.dumps(schema, ensure_ascii=False, sort_keys=True)
    if messages and messages[0].get("role") == "system":
        return [{**messages[0], "content": f"{messages[0]['content']}\n\n{note}"}, *messages[1:]]
    return [{"role": "system", "content": note}, *messages]


def _http(method: str, url: str, body: dict | None, timeout: float,
          headers: dict[str, str] | None = None) -> tuple[int, dict]:
    """The only network call. Returns (status, parsed JSON dict); HTTP error
    statuses are returned, not raised. Connection faults raise URLError/OSError.
    `headers` (the Authorization of a remote account) is passed only when there is one."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (operator-configured URL)
            status, raw = resp.status, resp.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    try:
        parsed = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        parsed = {"error": raw.decode("utf-8", "replace")[:500]}
    return status, parsed if isinstance(parsed, dict) else {"error": parsed}


def _unreachable(exc: BaseException, base_url: str) -> str:
    """What the page says when the server did not answer: what happened and what to do.
    The exception itself goes to the log, never to the page."""
    logging.getLogger(__name__).warning("local model unreachable at %s: %s: %s",
                                        base_url, type(exc).__name__, exc)
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, socket.gaierror):
        return (f"Yerel model sunucusunun adresi bulunamadı: {base_url}. "
                "⚙ menüsündeki adresi kontrol et.")
    if _is_timeout(exc):
        return (f"Yerel model sunucusu yanıt vermedi: {base_url}. Sunucu meşgul ya da "
                "model hâlâ yükleniyor olabilir; biraz bekleyip tekrar dene.")
    if isinstance(reason, ConnectionRefusedError):
        return (f"Yerel model sunucusu kapalı görünüyor: {base_url}. Sunucuyu başlat "
                "(make yerel), sonra tekrar dene.")
    return (f"Yerel model sunucusuna bağlanılamadı: {base_url}. Sunucunun açık ve adresin "
            "doğru olduğunu kontrol edip tekrar dene.")


def _is_timeout(exc: BaseException) -> bool:
    if isinstance(exc, socket.timeout | TimeoutError):
        return True
    return isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, socket.timeout | TimeoutError)


def chat(
    messages: list[dict],
    *,
    model: str,
    base_url: str,
    max_tokens: int,
    schema: dict | None = None,
    temperature: float = 0.7,
    timeout: float = 120,
    api_key: str | None = None,
) -> Reply:
    """One POST to <base_url>/chat/completions. Never raises. api_key: a remote account
    (Bearer header; the local-server-only chat_template_kwargs field is then left out)."""
    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if not api_key:
        body["chat_template_kwargs"] = {"enable_thinking": False}
    if schema is not None and is_deepseek(base_url):
        body["messages"] = _with_schema_note(messages, schema)
        body["response_format"] = {"type": "json_object"}
        body["thinking"] = {"type": "disabled"}  # on by default; its tokens bill as output (2026-12-12: 56% of a run)
    elif schema is not None:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "reply", "schema": schema}}
    try:
        url = base_url.rstrip("/") + "/chat/completions"
        if api_key:
            status, data = _http("POST", url, body, timeout, {"Authorization": f"Bearer {api_key}"})
        else:
            status, data = _http("POST", url, body, timeout)
    except Exception as e:  # noqa: BLE001 (every transport fault maps to an error code)
        return Reply("", None, None, "timeout" if _is_timeout(e) else "transport")
    if status != 200:
        blob = json.dumps(data, ensure_ascii=False).lower()
        if status == 400 and any(h in blob for h in _CONTEXT_HINTS):
            return Reply("", None, None, "context")
        if status in (502, 503, 504, 530):  # a proxy/tunnel in front: the server is gone
            return Reply("", None, None, "transport")
        return Reply("", None, None, "api", transient=status in (429, 529))
    try:
        choice = data["choices"][0]
        text = _THINK.sub("", choice["message"]["content"] or "").strip()
        finish = choice.get("finish_reason")
        usage = data.get("usage") or {}
        counted = {"in_tokens": int(usage.get("prompt_tokens") or 0),
                   "out_tokens": int(usage.get("completion_tokens") or 0)}
        if "prompt_cache_hit_tokens" in usage:  # DeepSeek's automatic prefix cache
            counted["cache_hit_tokens"] = int(usage.get("prompt_cache_hit_tokens") or 0)
            counted["cache_miss_tokens"] = int(usage.get("prompt_cache_miss_tokens") or 0)
        return Reply(text, counted, finish, None)
    except (KeyError, IndexError, TypeError, ValueError):
        return Reply("", None, None, "api")


# The warm-up answers with the real step schema: a smaller limit cuts the object short
# (finish 'length') and a healthy server looks schema-incapable (measured: 76 tokens).
WARM_MAX_TOKENS = 480


def probe(*, base_url: str, model: str, ctx_needed: int, schema: dict,
          api_key: str | None = None) -> tuple[bool, str, dict]:
    """Check the server before a run: model listed, context big enough, one
    short schema-constrained warm-up call returns valid JSON."""
    info: dict[str, Any] = {"context_length": None, "warm_ms": None, "models": []}
    try:
        url = base_url.rstrip("/") + "/models"
        if api_key:
            status, data = _http("GET", url, None, 10, {"Authorization": f"Bearer {api_key}"})
        else:
            status, data = _http("GET", url, None, 10)
    except Exception as e:  # noqa: BLE001
        return False, _unreachable(e, base_url), info
    if status != 200:
        return False, f"Model listesi alınamadı (HTTP {status}): {base_url}", info
    entries = data.get("data") if isinstance(data.get("data"), list) else []
    info["models"] = [m["id"] for m in entries if isinstance(m, dict) and isinstance(m.get("id"), str)]
    entry = next((m for m in entries if isinstance(m, dict) and m.get("id") == model), None)
    if entry is None:
        return False, (f"Model bulunamadı: {model} sunucuda yüklü değil. Sunucuda bu modeli "
                       "yükle ya da ⚙ menüsünden yüklü bir model seç."), info
    ctx = entry.get("context_length")
    info["context_length"] = ctx
    if isinstance(ctx, int) and ctx < ctx_needed:
        return False, f"Model bağlam penceresi yetersiz: {ctx} < {ctx_needed} token", info
    t0 = time.perf_counter()
    reply = chat(
        [{"role": "user", "content": 'Kısaca "hazırım" de. Cevabı JSON olarak ver.'}],
        model=model,
        base_url=base_url,
        max_tokens=WARM_MAX_TOKENS,
        schema=schema,
        temperature=0.0,
        timeout=60,
        api_key=api_key,
    )
    info["warm_ms"] = int((time.perf_counter() - t0) * 1000)
    if reply.error:
        return False, f"Isındırma çağrısı başarısız ({reply.error})", info
    try:
        valid = isinstance(json.loads(reply.text), dict)
    except ValueError:
        valid = False
    if not valid:
        return False, "Isındırma çağrısı geçerli JSON döndürmedi (json_schema desteği yok olabilir)", info
    return True, "Model hazır", info
