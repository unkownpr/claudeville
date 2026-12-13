"""What the platform readers (canli_youtube, canli_twitch, canli_kick, canli_tiktok) share: one thread with its own stop event, the
bridge's lock, and a bounded cache of message ids already taken. A thread whose stop event is no longer
`self._stop` was closed or reopened, and writes nothing more."""

import collections
import re
import threading
import traceback

SEEN_MAX = 500
RETRY_S, RETRY_MAX_S = 5, 300


class Okuyucu:
    def __init__(self, bridge):
        self.bridge, self._lock, self._clock = bridge, bridge._lock, bridge._clock
        self.hata = None
        self._stop = self._thread = None
        self._seen = collections.OrderedDict()

    def _alive(self):
        return bool(self._thread and self._thread.is_alive() and self._stop and not self._stop.is_set())

    def _open(self):
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(self._stop,), daemon=True)
        self._thread.start()

    def stop(self):
        with self._lock:
            if self._stop is not None:
                self._stop.set()
            self._stop = self._thread = None

    def _drain(self):
        """The bridge's queue turn from a reader's idle tick; its trouble must not stop the reader."""
        try:
            self.bridge.drain()
        except Exception:
            traceback.print_exc()

    def _give(self, stop, ev):
        """Hand one event to the bridge, once per message id, unless this thread was closed meanwhile."""
        if not ev:
            return
        mid = ev.pop("id", None)
        with self._lock:
            if stop is self._stop and (not mid or self._remember(mid)):
                self.bridge.olay(ev)

    def _remember(self, mid) -> bool:
        """True the first time an id is seen."""
        if mid in self._seen:
            return False
        self._seen[mid] = True
        while len(self._seen) > SEEN_MAX:
            self._seen.popitem(last=False)
        return True


def slug(text, host, strip=""):
    """Lowercase name from `name` or a `host/name` link (path and query cut); None for non-text."""
    if not isinstance(text, str):
        return None
    name = re.sub(rf"^(?:https?://)?(?:www\.|m\.)?{host}/", "", text.strip().lower()).lstrip(strip)
    return name.split("/")[0].split("?")[0]


class Durdu(Exception):
    """A session ended for a reason the page should show as is (a Turkish line)."""


class Baglanti(Okuyucu):
    """A reader that holds one connection to a channel and reconnects with a growing wait.
    A subclass gives `_session(stop)`: it returns when the connection closes, True when it got in."""

    def __init__(self, bridge):
        super().__init__(bridge)
        self.kanal = None
        self.bagli = False

    def state(self):
        with self._lock:
            alive = self._alive()
            return {"acik": alive, "kanal": self.kanal, "bagli": alive and self.bagli, "hata": self.hata}

    def start(self, kanal):
        with self._lock:
            self.stop()
            self.kanal = kanal
            self._open()

    def stop(self):
        """Kopar: a closed reader shows no old connection error."""
        with self._lock:
            super().stop()
            self.hata, self.bagli = None, False

    def _set(self, stop, hata, bagli):
        with self._lock:
            if stop is self._stop:
                self.hata, self.bagli = hata, bagli

    def _run(self, stop):
        wait = RETRY_S
        while not stop.is_set():
            try:
                if self._session(stop):
                    wait = RETRY_S  # the last session got in: start the wait over
                self._set(stop, "Bağlantı koptu; yeniden bağlanılıyor", False)
            except Durdu as e:
                self._set(stop, str(e), False)
            except Exception:
                self._set(stop, "Ulaşılamadı; yeniden denenecek", False)
            stop.wait(wait)
            wait = min(wait * 2, RETRY_MAX_S)
