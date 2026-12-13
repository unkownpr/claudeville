"""TL value of a foreign amount: live ECB rates (frankfurter.dev, no key), refreshed at most once a day.

Leaf module, stdlib only. The fetch runs on its own short thread, never under a caller's lock, so a
donation never waits on the network. Until a good answer arrives (or when the service is down) the
hand table below is used. A live rate must stay within half to twice the hand table and, after the
first good answer, within JUMP of the last one: a wrong answer cannot turn every donation into the top tier.
"""

import json
import math
import threading
import time
import urllib.request

URL = "https://api.frankfurter.dev/v1/latest?base=USD&symbols=TRY,EUR,GBP"
# ponytail: fallback TL per unit, set by hand on 2026-12-13 (USD 51.2); the live rate replaces it.
# Live rates outside half..double of this table are refused: update it once TRY moves that far.
FALLBACK = {"TRY": 1.0, "USD": 51.0, "EUR": 55.0, "GBP": 66.0}
JUMP = 0.2  # largest change from one accepted answer to the next
TTL_S = 24 * 3600
RETRY_S = 3600  # after a failed fetch

_lock = threading.Lock()
_live = None  # {"TRY": 1, "USD": .., "EUR": .., "GBP": ..} once fetched
_date = None  # the rates' own date from the answer
_at = _tried = None  # time.monotonic() of the last good answer / the last try


def _fetch():
    """The service's JSON answer, or None. The only function a test patches (tests/__init__ does)."""
    req = urllib.request.Request(URL, headers={"User-Agent": "claudeville", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:  # noqa: S310 - fixed https host
            return json.loads(r.read(4096).decode("utf-8"))
    except Exception:  # any trouble on the wire is "no answer"; the table stays
        return None


def parse(body, last=None):
    """TL per unit from a frankfurter answer (base USD), or None when anything is off."""
    try:
        r = body["rates"]
        usd = float(r["TRY"])
        out = {"TRY": 1.0, "USD": usd, "EUR": usd / float(r["EUR"]), "GBP": usd / float(r["GBP"])}
    except (TypeError, KeyError, ValueError, ZeroDivisionError):
        return None
    ok = all(math.isfinite(v) and FALLBACK[k] / 2 <= v <= FALLBACK[k] * 2
             and (not last or abs(v / last[k] - 1) <= JUMP) for k, v in out.items())
    return out if ok else None


def _refresh():
    global _live, _date, _at
    body = _fetch()
    fresh = _at is not None and time.monotonic() - _at < 2 * TTL_S
    new = parse(body, _live if fresh else None)  # after a long outage only the table band holds
    if new:
        with _lock:
            _live, _date, _at = new, str(body.get("date") or "")[:10] or None, time.monotonic()


def rates():
    """TL per unit now; starts a background refresh when the live table is old or missing."""
    global _tried
    now = time.monotonic()
    with _lock:
        stale = _at is None or now - _at >= TTL_S
        if stale and (_tried is None or now - _tried >= RETRY_S):  # one try per RETRY_S, even while it runs
            _tried = now
            threading.Thread(target=_refresh, name="kur", daemon=True).start()
        return dict(_live or FALLBACK)


def tl(amount, currency) -> int:
    """Whole TL (rounded down) for an amount of a currency; 0 for a bad amount or an unknown currency."""
    rate = rates().get(str(currency or "").upper())
    try:
        value = float(amount)
    except (TypeError, ValueError):
        return 0
    if rate is None or not math.isfinite(value) or value <= 0:
        return 0
    return int(value * rate)


def state():
    with _lock:
        return {"kaynak": "ECB (canlı)" if _live else "yedek tablo", "tarih": _date,
                "usd_tl": round((_live or FALLBACK)["USD"], 2)}
