"""YouTube live Super Chat bridge: a donation becomes an owner action in town (outside.Desk.submit).

No model call: every tier maps to an action that already exists (phone, show, event, weather, give).
Leaf-ish module: stdlib + the town's own helpers; the network goes through `_fetch` only, so a test
patches that one function. The API key is read with secrets_store.resolve and is never logged,
stored in state, or put in an error text.
"""

import collections
import json
import random
import re
import threading
import traceback
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

import outside
import secrets_store
import voice
from persona import places
from persona.turkce import fold

SPEAKER = "Gökten Ses"
KEY_NAME = "YOUTUBE_API_KEY"
API = "https://www.googleapis.com/youtube/v3"

# ponytail: hand-set TL per unit of currency; change it here when the rate drifts, no live rate call
RATES = {"TRY": 1, "USD": 40, "EUR": 45, "GBP": 52}

# One table: (ad, min TL, what it does in town). The largest tier the amount reaches is used.
TIERS = [
    {"ad": "tesekkur", "min_tl": 0, "etki": "Köye etkisi yok; ekranda teşekkür yazısı çıkar."},
    {"ad": "telefon", "min_tl": 20, "etki": "Mesaj bir sakinin telefonuna düşer."},
    {"ad": "not", "min_tl": 50, "etki": "Sakin kapısının önünde mesajı bir not olarak bulur."},
    {"ad": "gok", "min_tl": 100, "etki": "Gökten bir ses mesajı okur; köy duyar."},
    {"ad": "hava", "min_tl": 200, "etki": "Mesajda !yağmur, !kar, !fırtına ya da !güneş varsa hava değişir."},
    {"ad": "hediye", "min_tl": 300, "etki": "Hedef sakine bağış tutarında para hediye edilir."},
    {"ad": "kutlama", "min_tl": 500, "etki": "Meydanda bağışçı adına kutlama başlar."},
    {"ad": "felaket", "min_tl": 1000, "etki": "Köyde felaket olur: !sel, !yangın ya da !deprem (yoksa deprem)."},
]
ORDER = [t["ad"] for t in TIERS]
VOICED_MIN_TL = 100  # from this amount the message is a registered line the page may voice
TUTAR_MAX = 1_000_000  # largest test donation the routes accept (keeps the micros math finite)
GIFT_MAX = 500  # TL one gift may carry
EFFECT_GAP_S = 20  # real seconds between two village effects
QUEUE_MAX = 20  # waiting effects; beyond it a donation is written as thanks only
SEEN_MAX = 500
MSG_MAX = 200
NAME_MAX = 40
ANON = "Bir izleyici"

# Quota: liveChatMessages.list costs 5 units and the default daily quota is 10,000 units.
# A 30 s poll is 2880 calls/day = 14400 units: over the quota. 45 s is 1920 calls/day = 9600 units,
# so a 24 hour stream fits.
POLL_S = 45
BACKOFF_MAX_S = 300
TICK_S = 1.0

WEATHER_WORDS = {"yagmur": "yağmurlu", "kar": "karlı", "firtina": "fırtınalı", "gunes": "açık"}
DISASTERS = {"sel": "Köyü sel bastı!", "yangin": "Köyde yangın çıktı!", "deprem": "Köyde deprem oldu!"}
COMMAND_RE = re.compile(r"!(\w+)")

# A link in any spelling: a scheme or www, or name + dot + 2+ letters (`a.b`, `a[.]b`, `a(.)b`, `a . b`, optional
# /path). A dot with a space on only one side is a sentence end ("köy. Nasılsınız") and stays. The ending
# must be letters then a word edge, so "köy.Nasılsınız" stays too; "okul.selam" typed with no space is lost.
_DOT = r"(?:\.|\[\.\]|\(\.\)|\s\.\s)"
URL_RE = re.compile(r"(?:https?://|www\.)\S+|\b[\w-]+(?:" + _DOT + r"[\w-]+)*" + _DOT + r"[a-zA-Z]{2,}\b(?:/\S*)?")
MAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")

# Short list, folded and with doubled letters collapsed. `SUBSTR` matches anywhere (long, unlikely inside a
# clean word); `TOKENS` only as a whole word (short, would hit clean words).
SUBSTR = ("siktir", "sikeyim", "sikik", "orospu", "yarrak", "amcik", "aminakoy", "gavat", "pezevenk", "kahpe",
          "serefsiz", "haysiyetsiz", "gerizekali", "itoglu", "fuck", "shit", "bitch", "ibne")
TOKENS = ("amk", "aq", "pic", "oc", "bok", "salak", "aptal", "puşt", "yarak")
LEET = str.maketrans("013457@$!", "oieastasi")
_SUBSTR = tuple(re.sub(r"(.)\1+", r"\1", w) for w in SUBSTR)
_TOKENS = frozenset(re.sub(r"(.)\1+", r"\1", fold(w)) for w in TOKENS)

VIDEO_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}")
YT_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be", "www.youtu.be"}


# ---- pure helpers ---------------------------------------------------------------------------
def tier_for(tl: int) -> str:
    name = TIERS[0]["ad"]
    for t in TIERS:
        if tl >= t["min_tl"]:
            name = t["ad"]
    return name


def to_tl(amount_micros, currency) -> int:
    """TL value of a donation (whole TL, rounded down); 0 for a bad amount or an unknown currency."""
    try:
        micros = int(amount_micros)
    except (TypeError, ValueError):
        return 0
    rate = RATES.get(str(currency or "").upper())
    if rate is None or micros <= 0:
        return 0
    return int(micros / 1e6 * rate)


def _squash(text: str) -> str:
    return re.sub(r"(.)\1+", r"\1", text)


def profane(text) -> bool:
    if not isinstance(text, str) or not text:
        return False
    plain = COMMAND_RE.sub(" ", text)
    norm = _squash(fold(plain).translate(LEET))
    words = re.findall(r"[a-z]+", norm)
    if any(w in _TOKENS for w in words):
        return True
    spaced = " ".join(words)
    compact = "".join(words)
    return any(b in spaced or b in compact for b in _SUBSTR)


def clean_text(text) -> str:
    """Untrusted chat text: no control characters, no links or addresses, at most MSG_MAX characters."""
    if not isinstance(text, str):
        return ""
    text = "".join(" " if unicodedata.category(c)[0] == "C" else c for c in text)
    text = MAIL_RE.sub(" ", text)
    text = URL_RE.sub(" ", text)
    text = text.replace("«", '"').replace("»", '"')
    return " ".join(text.split())[:MSG_MAX]


def clean_name(name) -> str:
    out = clean_text(name)[:NAME_MAX].strip()
    return ANON if not out or profane(out) else out


def parse_video(text):
    """A video id from an id or a youtube.com/watch?v=, youtu.be/, youtube.com/live/ link; else None."""
    if not isinstance(text, str):
        return None
    text = text.strip()
    if VIDEO_ID_RE.fullmatch(text):
        return text
    try:
        u = urllib.parse.urlparse(text if "//" in text else "https://" + text)
        host = (u.hostname or "").lower()
        if u.scheme not in ("http", "https") or host not in YT_HOSTS:
            return None
        parts = [p for p in u.path.split("/") if p]
        if host.endswith("youtu.be"):
            vid = parts[0] if parts else ""
        elif parts[:1] == ["watch"]:
            vid = (urllib.parse.parse_qs(u.query).get("v") or [""])[0]
        elif parts[:1] == ["live"] and len(parts) > 1:
            vid = parts[1]
        else:
            return None
    except ValueError:
        return None
    return vid if VIDEO_ID_RE.fullmatch(vid) else None


def find_target(text, names):
    """The resident the message names (`@Ad` or the plain name, case and accents ignored), else None.
    Full name first, then a first name that only one resident has. The name ends at a non-letter, so
    "Ayşe'ye" matches but "Ayşeye" does not."""
    low = fold(text or "")
    ends = r"(?![^\W\d_])"
    for name in sorted(names, key=lambda n: -len(n)):
        if re.search(r"(?<![^\W\d_])@?" + re.escape(fold(name)) + ends, low):
            return name
    firsts = collections.Counter(fold(n).split()[0] for n in names if n.split())
    for name in names:
        first = fold(name).split()[0] if name.split() else ""
        if len(first) >= 3 and firsts[first] == 1 and re.search(r"(?<![^\W\d_])@?" + re.escape(first) + ends, low):
            return name
    return None


def _commands(text):
    """(weather, disaster, text without the keywords) from the chat text."""
    weather = disaster = None
    for word in COMMAND_RE.findall(text):
        key = fold(word)
        if weather is None:
            weather = WEATHER_WORDS.get(key)
        if disaster is None and key in DISASTERS:
            disaster = key
    known = {*WEATHER_WORDS, *DISASTERS}
    stripped = COMMAND_RE.sub(lambda m: "" if fold(m.group(1)) in known else m.group(0), text)
    return weather, disaster, " ".join(stripped.split())


def _fit(head, text, limit, tail="»"):
    """head + text + tail within `limit` characters (the text is cut, never the frame)."""
    return head + text[: max(0, limit - len(head) - len(tail))] + tail


def _square():
    """The town's open meeting place: a sector with a "meydan" or "merkez" alias; None when there is none."""
    reg = places.active()
    for name in reg.sectors:
        if any(fold(a) in ("meydan", "merkez") for a in reg.aliases(name)):
            return name
    return None


# ---- network (the only function a test must patch) -----------------------------------------
def _fetch(url: str, timeout: float = 15.0):
    """GET -> (status, parsed json or {}); 0 when the network failed. Nothing here prints the URL."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:  # noqa: S310 - fixed https host
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8"))
        except (OSError, ValueError):
            return e.code, {}
    except (OSError, ValueError):
        return 0, {}


def _reason(status, body) -> str:
    reasons = [str(e.get("reason")) for e in ((body or {}).get("error") or {}).get("errors") or []
               if isinstance(e, dict)]
    if "quotaExceeded" in reasons or "rateLimitExceeded" in reasons:
        return "YouTube günlük kotası doldu"
    if "liveChatEnded" in reasons:
        return "Canlı yayın sohbeti bitti"
    if "liveChatDisabled" in reasons:
        return "Video canlı değil ya da sohbet kapalı"
    if status == 0:
        return "YouTube'a ulaşılamadı"
    if status in (400, 401, 403):
        return "YouTube anahtarı reddedildi ya da izin yok"
    if status == 404:
        return "Video ya da sohbet bulunamadı"
    return f"YouTube hata verdi (HTTP {status})"


class Bridge:
    """Donation intake: filter, tier, village effect with fallback, rate limit, optional YouTube poller."""

    def __init__(self, desk_fn, flush_fn, clock=time.monotonic, rng=random):
        self._desk_fn, self._flush, self._clock, self._rng = desk_fn, flush_fn, clock, rng
        self._lock = threading.RLock()
        self._queue = collections.deque()
        self._last_effect = None
        self._seen = collections.OrderedDict()
        self.video = None
        self.hata = None
        self._chat = None
        self._token = None
        self._first = True
        self._backoff = POLL_S
        self._stop = None
        self._thread = None
        self._drainer = None
        self._drain_stop = threading.Event()

    # -- donation ----------------------------------------------------------------------------
    def donate(self, ad, amount_micros, currency, mesaj):
        """Take one donation: (tier name, queued?). The feed item is always written, now or when its turn comes."""
        tl = to_tl(amount_micros, currency)
        raw = clean_text(mesaj)
        item = {"ad": clean_name(ad), "tl": tl, "raw": raw, "tier": tier_for(tl)}
        with self._lock:
            self.drain()  # no poller needed: any entry empties a queue whose window has opened
            if item["tier"] == "tesekkur":
                self._finish(item, "tesekkur", None, None)
                return "tesekkur", False
            if not self._queue and self._ready():
                return self._process(item), False
            if len(self._queue) >= QUEUE_MAX:
                self._finish(item, "tesekkur", None, None)
                return "tesekkur", False
            self._queue.append(item)
            if self._drainer is None:  # the poller may be off: a small timer takes the queue's turn
                self._drainer = threading.Thread(target=self._drain_loop, args=(self._drain_stop,), daemon=True)
                self._drainer.start()
            return item["tier"], True

    def _drain_loop(self, stop):
        while not stop.wait(TICK_S):
            with self._lock:
                if stop.is_set():
                    return
                try:
                    self.drain()
                except Exception:
                    traceback.print_exc()
                if self._drainer is not threading.current_thread():
                    return

    def _ready(self):
        return self._last_effect is None or self._clock() - self._last_effect >= EFFECT_GAP_S

    def drain(self):
        """Process the oldest waiting donation when the effect window is open."""
        with self._lock:
            if self._queue and self._ready():
                self._process(self._queue.popleft())
            if not self._queue:
                self._drainer = None  # the timer thread ends itself when nothing waits

    def _process(self, item):
        weather, disaster, rest = _commands(item["raw"])
        text = None if not rest or profane(rest) else rest
        roster = list(self._desk_fn().roster())
        target = find_target(item["raw"], roster) or (self._rng.choice(roster) if roster else None)
        ctx = {"ad": item["ad"], "tl": item["tl"], "text": text, "weather": weather, "disaster": disaster,
               "target": target, "roster": roster}
        for tier in ORDER[ORDER.index(item["tier"]):0:-1]:
            done = self._effect(tier, ctx)
            if done is not None:
                self._last_effect = self._clock()
                self._finish(item, tier, ctx, done)
                return tier
        self._finish(item, "tesekkur", ctx, None)
        return "tesekkur"

    def _effect(self, tier, ctx):
        """Submit the tier's action; returns {} when accepted, None when refused or impossible."""
        desk, text, target, ad = self._desk_fn(), ctx["text"], ctx["target"], ctx["ad"]
        place = _square()
        try:
            if tier == "hediye":
                return self._gift(desk, target, min(ctx["tl"], GIFT_MAX)) if target else None
            if tier == "telefon":
                cmd = text and target and {"type": "phone", "name": target,
                                           "text": f"{ad}: {text}"[:outside.SAY_MAX]}
            elif tier == "not":
                cmd = text and target and {"type": "show", "names": [target], "text": _fit(
                    "Kapının önünde bir not: «", text, outside.SHOW_MAX)}
            elif tier == "hava" and ctx["weather"]:
                cmd = {"type": "weather", "weather": ctx["weather"]}
            elif tier in ("gok", "hava"):  # a weather tier without a keyword acts as the sky voice
                cmd = text and {"type": "event", "place": place,
                                "text": _fit("Gökten bir ses duyuldu: «", text, outside.EVENT_MAX)}
            elif tier == "kutlama":
                body = _fit(f"{ad} adına kutlama: «", text, outside.EVENT_MAX) if text else f"{ad} adına kutlama!"
                cmd = {"type": "event", "kind": "kutlama", "place": place, "text": body}
            else:  # felaket: no place, so the whole town is in danger
                cmd = {"type": "event", "kind": "tehlike", "text": DISASTERS[ctx["disaster"] or "deprem"]}
            return {} if cmd and desk.submit(cmd)[0] else None
        except Exception:  # an odd roster must not lose the donation
            return None

    def _gift(self, desk, target, amount):
        """Give the donation to the resident; the wallet is topped up by the same amount when it is applied."""
        # the top-up rides on the give and lands when it is applied (outside._give_apply)
        ok = desk.submit({"type": "give", "name": target, "amount": amount, "kredi": outside.Credit(amount)})[0]
        return {} if ok else None

    def _finish(self, item, tier, ctx, done):
        desk = self._desk_fn()
        text = ctx["text"] if ctx else _commands(item["raw"])[2]
        text = None if not text or profane(text) else text
        ses = None
        if text and item["tl"] >= VOICED_MIN_TL:
            lid = voice.VOICE.register(SPEAKER, text, "say")
            ses = {"name": SPEAKER, "line": lid} if lid else None
        hedef = ctx["target"] if ctx and tier in ("telefon", "not", "hediye") else None
        entry = {"type": "bagis", "ad": item["ad"], "tutar_tl": item["tl"], "kademe": tier, "mesaj": text,
                 "hedef": hedef, "ses": ses}
        if tier == "felaket":
            entry["olay"] = DISASTERS[(ctx and ctx["disaster"]) or "deprem"]
        desk.feed_add(entry)
        if tier != "tesekkur":
            self._flush(desk)

    # -- poller ------------------------------------------------------------------------------
    def state(self):
        with self._lock:
            self.drain()
            alive = bool(self._thread and self._thread.is_alive() and self._stop and not self._stop.is_set())
            return {"acik": alive, "video": self.video, "hata": self.hata,
                    "anahtar": bool(secrets_store.resolve(KEY_NAME)),
                    "kademeler": [dict(t) for t in TIERS]}

    def start(self, video):
        with self._lock:
            self._halt_poller()
            self.video, self._chat, self._token, self._first = video, None, None, True
            self._backoff, self.hata = POLL_S, None
            if not secrets_store.resolve(KEY_NAME):
                self.hata = f"YouTube API anahtarı yok; Ayarlar'dan {KEY_NAME} ekle."
                return
            self._stop = threading.Event()
            self._thread = threading.Thread(target=self._run, args=(self._stop,), daemon=True)
            self._thread.start()

    def _halt_poller(self):
        """Close the poller; its thread finds its own stop event set and writes nothing more."""
        if self._stop is not None:
            self._stop.set()
        self._stop = self._thread = None

    def stop(self):
        """Close the poller and write what still waits as thanks: a donation is never lost."""
        with self._lock:
            self._halt_poller()
            self._drain_stop.set()
            self._drain_stop, self._drainer = threading.Event(), None
            while self._queue:
                self._finish(self._queue.popleft(), "tesekkur", None, None)

    def _run(self, stop):
        due = 0.0
        while not stop.is_set():
            if self._clock() >= due:
                due = self._clock() + self._poll_once(stop)
            try:
                self.drain()
            except Exception:
                pass
            stop.wait(TICK_S)

    def _remember(self, mid):
        self._seen[mid] = True
        while len(self._seen) > SEEN_MAX:
            self._seen.popitem(last=False)

    def _fail(self, status, body):
        self.hata = _reason(status, body)
        if self.hata == "Canlı yayın sohbeti bitti" and self._stop is not None:
            self._stop.set()  # the caller checked this is its own stop event
        wait = min(self._backoff, BACKOFF_MAX_S)
        self._backoff = min(self._backoff * 2, BACKOFF_MAX_S)
        return wait

    def _poll_once(self, stop=None):
        """One poll step; returns the seconds to wait before the next. Never raises. `stop` is the calling
        thread's own event: once the poller was closed or reopened it is no longer self._stop, and the
        answer in flight is dropped without touching any shared state."""
        try:
            key = secrets_store.resolve(KEY_NAME)
            q = urllib.parse.quote
            with self._lock:
                if stop is not self._stop:
                    return POLL_S
                if not key:
                    self.hata = f"YouTube API anahtarı yok; Ayarlar'dan {KEY_NAME} ekle."
                    return BACKOFF_MAX_S
                video, chat, token = self.video, self._chat, self._token
            if not chat:
                status, body = _fetch(f"{API}/videos?part=liveStreamingDetails&id={q(video or '')}&key={q(key)}")
                with self._lock:
                    if stop is not self._stop:
                        return POLL_S
                    if status != 200:
                        return self._fail(status, body)
                    items = body.get("items") or []
                    chat = ((items[0] if items else {}).get("liveStreamingDetails") or {}).get("activeLiveChatId")
                    if not chat:
                        self.hata = "Video canlı değil ya da sohbet kapalı"
                        wait = min(self._backoff, BACKOFF_MAX_S)
                        self._backoff = min(self._backoff * 2, BACKOFF_MAX_S)
                        return wait
                    self._chat = chat
            url = f"{API}/liveChat/messages?liveChatId={q(chat)}&part=snippet,authorDetails&key={q(key)}"
            if token:
                url += f"&pageToken={q(token)}"
            status, body = _fetch(url)
            with self._lock:
                if stop is not self._stop:
                    return POLL_S
                if status != 200:
                    return self._fail(status, body)
                self.hata, self._backoff = None, POLL_S
                self._token = body.get("nextPageToken") or self._token
                first, self._first = self._first, False
                for it in body.get("items") or []:
                    self._take(it, skip=first)
            try:
                gap = float(body.get("pollingIntervalMillis") or 0) / 1000
            except (TypeError, ValueError):
                gap = 0
            return max(gap, POLL_S)
        except Exception:
            with self._lock:
                if stop is self._stop:
                    self.hata = "Beklenmeyen bir hata oldu; yeniden denenecek"
            return min(self._backoff, BACKOFF_MAX_S)

    def _take(self, it, skip):
        if not isinstance(it, dict) or not it.get("id") or it["id"] in self._seen:
            return
        self._remember(it["id"])
        snip = it.get("snippet") or {}
        if skip or snip.get("type") != "superChatEvent":
            return
        det = snip.get("superChatDetails") or {}
        self.donate((it.get("authorDetails") or {}).get("displayName"), det.get("amountMicros"),
                    det.get("currency"), det.get("userComment"))
