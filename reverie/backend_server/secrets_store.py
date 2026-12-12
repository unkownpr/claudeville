"""Named secrets typed into the Ayarlar page (ElevenLabs, OpenCode ...), kept in one local file.

Leaf module, stdlib only. The file lives outside the run folders (`<repo>/.secrets/keys.json`,
git- and docker-ignored, mode 0600; `CLAUDEVILLE_SECRETS_FILE` moves it). A value goes in only
through `put`, and out only through `resolve`, which the model call and the voice call use:
`status` and every error give the name and the last 4 characters at most, never the value.
The store wins over the environment variable of the same name.
"""

import json
import os
import re
import tempfile
import threading
from pathlib import Path

# Same shape as reverie.KEY_ENV_RE (a profile's key_env): a test keeps the two equal
NAME_RE = re.compile(r"[A-Z][A-Z0-9_]{0,62}(?:_API_KEY|_KEY|_TOKEN)")
# Names the Ayarlar page lists even before anything is stored
KNOWN_NAMES = ("ELEVENLABS_API_KEY", "OPENCODE_API_KEY", "YOUTUBE_API_KEY", "DEEPSEEK_API_KEY")
# Names kept for their own service (voice call, YouTube poller): a model profile must not name one as
# its key_env, or the key would go to whatever base_url the profile points at (2026-12-06 review)
RESERVED = frozenset({"ELEVENLABS_API_KEY", "YOUTUBE_API_KEY"})
VALUE_RE = re.compile(r"[\x21-\x7e]{8,512}")  # one printable ASCII token, no spaces or control characters

_lock = threading.Lock()


def path() -> Path:
    custom = os.environ.get("CLAUDEVILLE_SECRETS_FILE")
    return Path(custom) if custom else Path(__file__).resolve().parents[2] / ".secrets" / "keys.json"


def _read() -> dict[str, str]:
    try:
        data = json.loads(path().read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if NAME_RE.fullmatch(k) and isinstance(v, str)}


def _write(data: dict[str, str]) -> None:
    p = path()
    p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".keys-")  # mkstemp creates it 0600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def resolve(name: str | None) -> str | None:
    """The value of `name`: the store first, then the environment; None when neither has it."""
    if not name:
        return None
    with _lock:
        stored = _read().get(name, "").strip()
    return stored or (os.environ.get(name) or "").strip() or None


def put(name, value) -> str | None:
    """Store a value. Returns None, or a Turkish reason it was refused (the value is never in it)."""
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        return "Anahtar adı BÜYÜK_HARF olmalı ve _API_KEY, _KEY ya da _TOKEN ile bitmeli."
    if not isinstance(value, str) or not VALUE_RE.fullmatch(value.strip()):
        return "Anahtar değeri 8–512 karakterlik, boşluksuz tek parça olmalı."
    with _lock:
        data = _read()
        data[name] = value.strip()
        _write(data)
    return None


def delete(name) -> bool:
    with _lock:
        data = _read()
        if not isinstance(name, str) or name not in data:
            return False
        del data[name]
        _write(data)
    return True


def status() -> list[dict]:
    """Per name: stored?, the last 4 characters of a stored value, and whether the environment has one."""
    with _lock:
        data = _read()
    out = []
    for name in sorted(set(data) | set(KNOWN_NAMES)):
        v = data.get(name)
        out.append({
            "name": name,
            "stored": bool(v),
            "last4": v[-4:] if v and len(v) >= 12 else None,
            "env": bool((os.environ.get(name) or "").strip()),
        })
    return out
