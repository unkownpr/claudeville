"""YouTube live chat reader: Super Chats and chat commands become events for bagis.Bridge.

The network goes through `_fetch` only, so a test patches that one function. The API key is read
with secrets_store.resolve and is never logged, stored in state, or put in an error text.
The reader shares the bridge's lock, so a page in flight never races a Kapat.
"""

import json
import re
import urllib.error
import urllib.parse
import urllib.request

import secrets_store
from canli_okuyucu import Okuyucu

KEY_NAME = "YOUTUBE_API_KEY"
API = "https://www.googleapis.com/youtube/v3"
NO_KEY = f"YouTube API anahtarı yok; Ayarlar'dan {KEY_NAME} ekle."

# Quota: liveChatMessages.list costs 5 units and the default daily quota is 10,000 units.
# A 30 s poll is 2880 calls/day = 14400 units: over the quota. 45 s is 1920 calls/day = 9600 units,
# so a 24 hour stream fits.
POLL_S = 45
BACKOFF_MAX_S = 300
TICK_S = 1.0

VIDEO_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}")
YT_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be", "www.youtu.be"}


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


class YouTube(Okuyucu):
    """One live video's chat, polled on its own thread; a Super Chat or a `!` command goes to the bridge."""

    def __init__(self, bridge):
        super().__init__(bridge)
        self.video = None
        self._chat = None
        self._token = None
        self._first = True
        self._backoff = POLL_S

    def state(self):
        with self._lock:
            return {"acik": self._alive(), "video": self.video, "hata": self.hata,
                    "anahtar": bool(secrets_store.resolve(KEY_NAME))}

    def start(self, video):
        with self._lock:
            self.stop()
            self.video, self._chat, self._token, self._first = video, None, None, True
            self._backoff, self.hata = POLL_S, None
            if not secrets_store.resolve(KEY_NAME):
                self.hata = NO_KEY
                return
            self._open()

    def _run(self, stop):
        due = 0.0
        while not stop.is_set():
            if self._clock() >= due:
                due = self._clock() + self._poll_once(stop)
            self._drain()
            stop.wait(TICK_S)

    def _fail(self, status, body):
        self.hata = _reason(status, body)
        if self.hata == "Canlı yayın sohbeti bitti" and self._stop is not None:
            self._stop.set()  # the caller checked this is its own stop event
        return self._wait()

    def _wait(self):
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
                    self.hata = NO_KEY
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
                        return self._wait()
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
        if not isinstance(it, dict) or not it.get("id") or not self._remember(it["id"]):
            return
        snip = it.get("snippet") or {}
        if skip:
            return
        author = it.get("authorDetails") or {}
        ad = author.get("displayName")
        if snip.get("type") == "superChatEvent":
            det = snip.get("superChatDetails") or {}
            self.bridge.donate(ad, det.get("amountMicros"), det.get("currency"), det.get("userComment"),
                               platform="youtube")
        elif snip.get("type") == "textMessageEvent":
            text = (snip.get("textMessageDetails") or {}).get("messageText") or snip.get("displayMessage")
            if isinstance(text, str) and text.lstrip().startswith("!"):
                self.bridge.olay({"platform": "youtube", "ad": ad, "kimlik": author.get("channelId") or ad,
                                 "tutar_tl": None, "mesaj": text, "tur": "sohbet"})
