"""The owner's way into the town: one command queue and one persistent feed.

Everything the owner does from the page (say, later give/order/event) goes through
Desk.submit. A command is applied under the reverie step lock: at once when no step
runs, else at the start of the next step. The feed is <run>/feed.jsonl, append-only,
one JSON object per line: {"n": int, "t": sim_time_iso, "type": ..., ...}.
"""

import json
import os
import threading
import traceback

SAY_MAX = 200  # characters; longer text is refused, never cut
INBOX_MAX = 2  # waiting visitor lines per resident (scratch.player_inbox)

FEED_FILE = "feed.jsonl"


class Reply(tuple):
    """(ok, message_tr) plus the HTTP status the route should answer with."""

    def __new__(cls, ok, message, status=None):
        self = super().__new__(cls, (ok, message))
        self.status = status or (200 if ok else 400)
        return self


def _say_check(desk, cmd):
    roster = desk.roster()
    name = cmd.get("name")
    if not isinstance(name, str) or name not in roster:
        return Reply(False, "Böyle bir sakin yok.")
    text = cmd.get("text")
    text = text.strip() if isinstance(text, str) else ""
    if not 1 <= len(text) <= SAY_MAX:
        return Reply(False, f"Mesaj 1-{SAY_MAX} karakter olmalı.")
    waiting = len(desk.inbox(name)) + desk.queued("say", name)
    if waiting >= INBOX_MAX:
        return Reply(False, f"{name} henüz önceki mesajlarını yanıtlamadı; biraz bekle.", 409)
    return Reply(True, "Mesaj iletildi.")


def _say_apply(desk, reverie, cmd):
    name, text = cmd["name"], cmd["text"].strip()
    persona = reverie.personas.get(name)
    if persona is None:
        return
    inbox = persona.scratch.player_inbox
    if len(inbox) >= INBOX_MAX:
        return  # the step loop filled it meanwhile: the owner sees no feed line
    inbox.append([desk.visitor["name"], text])
    desk.feed_add({"type": "say", "name": name, "text": text})


def _not_yet(desk, cmd):
    return Reply(False, "Bu eylem henüz yok.", 501)


# type -> (check at submit, apply under the step lock). WP16 fills the placeholders.
HANDLERS = {
    "say": (_say_check, _say_apply),
    "give": (_not_yet, None),
    "order": (_not_yet, None),
    "event": (_not_yet, None),
    "event_cancel": (_not_yet, None),
}


class Desk:
    def __init__(self, run_dir, reverie=None):
        self.run_dir = str(run_dir)
        self.reverie = reverie
        self.visitor = {"name": "Ziyaretçi", "place": None, "near": None, "money": 1000}
        self.events = []
        self._lock = threading.RLock()
        self._queue = []
        self._feed = self._read_feed()

    # -- feed ---------------------------------------------------------------
    @property
    def feed_path(self):
        return os.path.join(self.run_dir, FEED_FILE)

    def _read_feed(self):
        items = []
        try:
            with open(self.feed_path, encoding="utf-8") as f:
                for line in f:
                    try:
                        item = json.loads(line)
                    except ValueError:
                        continue  # a torn last line after a crash
                    if isinstance(item, dict) and isinstance(item.get("n"), int):
                        items.append(item)
        except OSError:
            pass
        return items

    @property
    def last(self):
        with self._lock:
            return self._feed[-1]["n"] if self._feed else 0

    def feed_add(self, item):
        """Append one item; n and t are set here. Returns the stored item."""
        with self._lock:
            now = getattr(self.reverie, "curr_time", None)
            stored = {"n": self.last + 1, "t": now.isoformat() if now else None, **item}
            os.makedirs(self.run_dir, exist_ok=True)
            with open(self.feed_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(stored, ensure_ascii=False) + "\n")
            self._feed.append(stored)
            return stored

    def feed_after(self, n):
        """Items with n strictly above <n>, oldest first."""
        with self._lock:
            return [i for i in self._feed if i["n"] > n]

    # -- commands -----------------------------------------------------------
    def roster(self):
        return getattr(self.reverie, "personas", None) or {}

    def inbox(self, name):
        persona = self.roster().get(name)
        return persona.scratch.player_inbox if persona else []

    def queued(self, kind, name):
        with self._lock:
            return sum(1 for c in self._queue if c["type"] == kind and c.get("name") == name)

    def submit(self, cmd):
        """Validate and queue a command: Reply(ok, message_tr) with a .status."""
        if not isinstance(cmd, dict) or cmd.get("type") not in HANDLERS:
            return Reply(False, "Bilinmeyen eylem.")
        check = HANDLERS[cmd["type"]][0]
        with self._lock:
            reply = check(self, cmd)
            if reply[0]:
                self._queue.append(dict(cmd))
            return reply

    def apply_pending(self, reverie=None):
        """Apply queued commands. The caller holds the step lock."""
        reverie = reverie or self.reverie
        with self._lock:
            queue, self._queue = self._queue, []
        for cmd in queue:
            apply = HANDLERS[cmd["type"]][1]
            try:
                apply(self, reverie, cmd)
            except Exception:  # one bad command must not stop the step
                traceback.print_exc()
