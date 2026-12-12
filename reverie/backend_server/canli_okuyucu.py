"""What the platform readers (canli_youtube, canli_twitch) share: one thread with its own stop event, the
bridge's lock, and a bounded cache of message ids already taken. A thread whose stop event is no longer
`self._stop` was closed or reopened, and writes nothing more."""

import collections
import threading
import traceback

SEEN_MAX = 500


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

    def _remember(self, mid) -> bool:
        """True the first time an id is seen."""
        if mid in self._seen:
            return False
        self._seen[mid] = True
        while len(self._seen) > SEEN_MAX:
            self._seen.popitem(last=False)
        return True
