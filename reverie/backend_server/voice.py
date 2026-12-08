"""Resident voices through ElevenLabs text-to-speech. Stdlib only, no SDK.

The page never talks to ElevenLabs and never sends text. A resident's speech line or inner
thought is registered here when the step is built (`step_payload`); the page asks for audio with
"resident name + line id" and the server looks the text up in its own record. The key comes from
secrets_store (store, then the ELEVENLABS_API_KEY variable) and goes only into the xi-api-key
header; it is never logged, returned or put in an error.

Cost limits: a character budget per run (ledger in `<run>/voice/`), a length cap per line, a disk
cache per (voice, model, text) so a second listen is free, at most CONCURRENCY calls in flight,
a timeout, and a few retries on load faults. All network access goes through `_http`, which tests patch.
"""

import hashlib
import json
import logging
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from pathlib import Path

import secrets_store
from persona.diary import looks_english

API = "https://api.elevenlabs.io"
KEY_NAME = "ELEVENLABS_API_KEY"
# Flash v2.5 lists 32 languages including Turkish; ELEVENLABS_MODEL overrides (e.g. eleven_multilingual_v2)
DEFAULT_MODEL = "eleven_flash_v2_5"
OUTPUT_FORMAT = "mp3_44100_128"
DEFAULT_BUDGET = 20000       # characters per run; CLAUDEVILLE_VOICE_BUDGET_CHARS changes the default
MAX_BUDGET = 500000
SAY_MAX, THINK_MAX = 300, 200  # characters per line / per inner thought
TIMEOUT = 20.0
RETRIES = 2
BACKOFF = 1.0
CONCURRENCY = 2
LINES_KEPT = 2000
VOICES_TTL = 600.0
VOICES_FAIL_TTL = 300.0  # a failed voice list is not asked for again for this long
STRIPES = 16
# Doc-verified premade voices (Rachel, George): used when the voice list cannot be fetched
FALLBACK = {"female": "21m00Tcm4TlvDq8ikWAM", "male": "JBFqnCBsd6RMkjVDRZzb"}
VOICE_ID_RE = re.compile(r"[A-Za-z0-9]{10,40}")
TOWN = Path(__file__).resolve().parents[1] / "towns" / "cinarli.json"

log = logging.getLogger(__name__)


def _http(method: str, url: str, body: dict | None, timeout: float, headers: dict) -> tuple[int, bytes]:
    """The only network call. (status, raw body); HTTP error statuses are returned, not raised.
    Connection faults raise URLError/OSError."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (fixed https URL)
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _budget_default() -> int:
    try:
        return min(MAX_BUDGET, max(0, int(os.environ.get("CLAUDEVILLE_VOICE_BUDGET_CHARS", DEFAULT_BUDGET))))
    except ValueError:
        return DEFAULT_BUDGET


def _model() -> str:
    return (os.environ.get("ELEVENLABS_MODEL") or "").strip() or DEFAULT_MODEL


def _cast() -> dict[str, tuple[str | None, int | None]]:
    """name -> (gender 'female'|'male'|None, age) from the Çınarlı cast."""
    try:
        cast = json.loads(TOWN.read_text("utf-8")).get("cast", [])
    except (OSError, ValueError):
        return {}
    out = {}
    for c in cast:
        g = {"kadın": "female", "erkek": "male"}.get(c.get("gender"))
        out[c.get("name")] = (g, c.get("age") if isinstance(c.get("age"), int) else None)
    return out


def _age_label(age: int | None) -> str | None:
    return None if age is None else "young" if age < 30 else "middle_aged" if age < 55 else "old"


def _pick(name: str, voices: list[dict], gender: str | None, age: int | None) -> str | None:
    """Default voice of a resident: same gender, same age band when there is one, premade first;
    the resident's name picks among the matches so the cast does not share one voice."""
    pool = [v for v in voices if gender is None or v["gender"] == gender] or voices
    pool = [v for v in pool if v["premade"]] or pool
    band = [v for v in pool if v["age"] == _age_label(age)]
    pool = band or pool
    if not pool:
        return None
    pool = sorted(pool, key=lambda v: v["voice_id"])
    return pool[int(hashlib.sha256(name.encode()).hexdigest(), 16) % len(pool)]["voice_id"]


class Voice:
    def __init__(self):
        self.lock = threading.Lock()
        self.sem = threading.BoundedSemaphore(CONCURRENCY)
        # one production per cache file at a time: a second request for the same line waits and then
        # finds the file (ponytail: 16 stripes by hash; two different lines may share one, they only wait)
        self.stripes = [threading.Lock() for _ in range(STRIPES)]
        # the owner's choices outlive a run: the page sets them, a new run keeps them
        self.budget = _budget_default()
        self.choice: dict[str, str] = {}  # resident -> voice id picked on the page
        self.reset(None)

    def reset(self, run_dir) -> None:
        """A new run: its own lines, ledger, cache folder, choices."""
        with self.lock:
            self.dir = Path(run_dir) if run_dir else None
            self.lines: OrderedDict[str, tuple[str, str]] = OrderedDict()  # id -> (speaker, text)
            self.seen: dict[str, str] = {}      # resident -> newest thought node already voiced
            self.spent = 0
            self.voices_cache: tuple[float, list[dict]] | None = None
            self.voices_failed_at: float | None = None
            if self.dir:
                try:
                    self.spent = max(0, int(json.loads((self.dir / "ledger.json").read_text("utf-8"))["spent"]))
                except (OSError, ValueError, KeyError, TypeError):
                    self.spent = 0

    # ---- registering lines (the step builds them; the page only gets ids) ----
    def register(self, speaker: str, text, kind: str) -> str | None:
        text = " ".join(str(text or "").split())[: SAY_MAX if kind == "say" else THINK_MAX]
        if not text or not speaker:
            return None
        lid = hashlib.sha256(f"{self.dir}|{speaker}|{kind}|{text}".encode()).hexdigest()[:20]
        with self.lock:
            self.lines[lid] = (speaker, text)
            self.lines.move_to_end(lid)
            while len(self.lines) > LINES_KEPT:
                self.lines.popitem(last=False)
        return lid

    def step_payload(self, name: str, persona, residents) -> dict | None:
        """Ids for one resident's movement: `chat` parallel to scratch.chat (None for the
        visitor), `thought` {id, text} for the newest thought of this step. No model call."""
        out = {}
        chat = getattr(getattr(persona, "scratch", None), "chat", None) or []
        ids = [self.register(c[0], c[1], "say")
               if isinstance(c, (list, tuple)) and len(c) >= 2 and c[0] in residents else None for c in chat]
        if any(ids):
            out["chat"] = ids
        thought = self._new_thought(name, persona)
        if thought:
            out["thought"] = thought
        return out or None

    def _new_thought(self, name: str, persona) -> dict | None:
        nodes = getattr(getattr(persona, "a_mem", None), "seq_thought", None) or []
        node = nodes[0] if nodes else None
        if node is None or getattr(node, "predicate", None) != "thought" or node.subject != name:
            return None
        with self.lock:
            if self.seen.get(name) == node.node_id:
                return None
            self.seen[name] = node.node_id
        if looks_english(node.description):  # the resident's own English thinking is not spoken
            return None
        lid = self.register(name, node.description, "think")
        return {"id": lid, "text": " ".join(str(node.description).split())[:THINK_MAX]} if lid else None

    # ---- settings and status ----
    def configure(self, budget, voices) -> str | None:
        """The page's choices: character budget and resident -> voice id. Returns a reason when refused."""
        if budget is not None:
            if type(budget) is not int or not 0 <= budget <= MAX_BUDGET:
                return f"Karakter bütçesi 0–{MAX_BUDGET} arası tam sayı olmalı."
        if voices is not None:
            if not isinstance(voices, dict) or len(voices) > 64 or not all(
                    isinstance(k, str) and len(k) <= 80 and isinstance(v, str) and (v == "" or VOICE_ID_RE.fullmatch(v))
                    for k, v in voices.items()):
                return "Ses seçimi geçersiz."
        with self.lock:
            if budget is not None:
                self.budget = budget
            if voices is not None:
                self.choice = {k: v for k, v in voices.items() if v}
        return None

    def status(self) -> dict:
        have_key = bool(secrets_store.resolve(KEY_NAME))
        reason = None if have_key else "no_key"
        with self.lock:
            return {
                "enabled": have_key,
                "reason": reason,
                "message": None if have_key else
                f"{KEY_NAME} yok: Ayarlar → Anahtarlar'dan gir ya da ortam değişkeni olarak ver.",
                "model": _model(),
                "spent_chars": self.spent,
                "budget_chars": self.budget,
                "remaining_chars": max(0, self.budget - self.spent),
                "voices": dict(self.choice),
            }

    # ---- network ----
    def _call(self, method, path, body, key) -> tuple[int, bytes]:
        """One ElevenLabs call with the retries. Raises OSError after the last transport fault."""
        last = None
        for attempt in range(RETRIES + 1):
            try:
                status, raw = _http(method, API + path, body, TIMEOUT, {"xi-api-key": key})
            except (OSError, urllib.error.URLError) as e:  # timeout, refused, DNS
                last = e
                log.warning("elevenlabs transport fault: %s", type(e).__name__)
            else:
                load = status >= 500 or (status == 429 and b"system_busy" in raw)
                if not load or attempt == RETRIES:
                    return status, raw
                last = None
            if attempt < RETRIES:
                time.sleep(BACKOFF * 2 ** attempt)
        raise last or OSError("retries used up")

    def voices(self) -> list[dict]:
        """The account's voices: [{voice_id, name, gender, age, premade}], cached; [] when it cannot be had."""
        key = secrets_store.resolve(KEY_NAME)
        if not key:
            return []
        with self.lock:
            if self.voices_cache and time.monotonic() - self.voices_cache[0] < VOICES_TTL:
                return self.voices_cache[1]
            if self.voices_failed_at is not None and time.monotonic() - self.voices_failed_at < VOICES_FAIL_TTL:
                return []
        if not self.sem.acquire(timeout=TIMEOUT):  # the list call counts against the concurrency limit too
            return []  # busy, not a failure: no negative cache
        failed = False
        try:
            status, raw = self._call("GET", "/v1/voices", None, key)
            items = json.loads(raw.decode("utf-8", "replace")).get("voices", []) if status == 200 else []
            failed = status != 200
        except (OSError, ValueError, AttributeError):
            items, failed = [], True
        finally:
            self.sem.release()
        if failed:
            with self.lock:
                self.voices_failed_at = time.monotonic()
        out = []
        for v in items if isinstance(items, list) else []:
            if not isinstance(v, dict) or not VOICE_ID_RE.fullmatch(str(v.get("voice_id", ""))):
                continue
            lab = v.get("labels") if isinstance(v.get("labels"), dict) else {}
            out.append({"voice_id": v["voice_id"], "name": str(v.get("name", ""))[:60],
                        "gender": lab.get("gender") if lab.get("gender") in ("female", "male") else None,
                        "age": lab.get("age"), "premade": v.get("category") == "premade"})
        if out:
            with self.lock:
                self.voices_cache = (time.monotonic(), out)
                self.voices_failed_at = None
        return out

    def voice_for(self, name: str) -> str:
        with self.lock:
            chosen = self.choice.get(name)
        if chosen:
            return chosen
        gender, age = _cast().get(name, (None, None))
        return _pick(name, self.voices(), gender, age) or FALLBACK[gender or "male"]

    def defaults(self, names) -> dict[str, str]:
        voices = self.voices()
        cast = _cast()
        return {n: _pick(n, voices, *cast.get(n, (None, None))) or FALLBACK[cast.get(n, (None, None))[0] or "male"]
                for n in names}

    def audio(self, speaker, line_id) -> tuple[int, bytes | dict]:
        """(200, mp3 bytes) or (status, {"reason": ...}). Text comes only from the registry."""
        key = secrets_store.resolve(KEY_NAME)
        if not key:
            return 503, {"reason": "no_key"}
        with self.lock:
            rec = self.lines.get(line_id) if isinstance(line_id, str) else None
            run = self.dir
        if rec is None or rec[0] != speaker:
            return 404, {"reason": "unknown_line"}
        if run is None:
            return 409, {"reason": "no_run"}
        text = rec[1]
        voice_id, model = self.voice_for(speaker), _model()
        cache = run / (hashlib.sha256(f"{voice_id}|{model}|{text}".encode()).hexdigest()[:32] + ".mp3")
        with self.stripes[int(cache.name[:4], 16) % STRIPES]:
            return self._produce(cache, text, voice_id, model, key)

    def _produce(self, cache: Path, text: str, voice_id: str, model: str, key: str) -> tuple[int, bytes | dict]:
        """Cache hit, or one paid call; the caller holds the line's stripe, so a parallel request
        for the same line finds the file here instead of paying twice."""
        try:
            return 200, cache.read_bytes()
        except OSError:
            pass
        with self.lock:  # reserve first, refund on a failed call: parallel lines cannot jump the budget
            if self.spent + len(text) > self.budget:
                return 402, {"reason": "budget"}
            self.spent += len(text)
        ok = False
        try:
            if not self.sem.acquire(blocking=False):
                return 429, {"reason": "busy"}
            try:
                status, raw = self._call("POST", f"/v1/text-to-speech/{voice_id}?output_format={OUTPUT_FORMAT}",
                                         {"text": text, "model_id": model}, key)
            except OSError:
                return 504, {"reason": "unreachable"}
            finally:
                self.sem.release()
            if status == 200 and raw:
                self._store(cache, raw)
                ok = True
                return 200, raw
            log.warning("elevenlabs answered %s", status)
            if status == 401:
                return 502, {"reason": "quota" if b"quota_exceeded" in raw else "key_rejected"}
            return (429, {"reason": "busy"}) if status == 429 else (502, {"reason": "api"})
        finally:
            with self.lock:
                if not ok:
                    self.spent = max(0, self.spent - len(text))
                self._ledger()

    def _store(self, cache: Path, raw: bytes) -> None:
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=cache.parent, prefix=".a-")
            with os.fdopen(fd, "wb") as f:
                f.write(raw)
            os.replace(tmp, cache)
        except OSError as e:
            log.warning("voice cache not written: %s", type(e).__name__)

    def _ledger(self) -> None:
        """Caller holds the lock."""
        if self.dir is None:
            return
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = self.dir / "ledger.json.tmp"
            tmp.write_text(json.dumps({"spent": self.spent}), "utf-8")
            os.replace(tmp, self.dir / "ledger.json")
        except OSError as e:
            log.warning("voice ledger not written: %s", type(e).__name__)


VOICE = Voice()
