"""Twitch chat reader: anonymous IRC over TLS, no account and no token.

Twitch lets anyone read a channel's chat as `justinfan<digits>`. With the tags capability a cheer carries a
`bits` tag and a sub arrives as USERNOTICE; both are written by Twitch's server, a chatter cannot forge them.
The network goes through `_connect` only, so a test patches that one function. Reading the socket happens
outside the bridge's lock, so a stuck connection never blocks a donation or a Kapat.
"""

import random
import re
import socket
import ssl

from canli_okuyucu import Okuyucu

HOST, PORT = "irc.chat.twitch.tv", 6697
CHANNEL_RE = re.compile(r"[a-z0-9_]{3,25}")
BIT_TL = 0.4  # ponytail: hand-set, 100 Bits ≈ 1 USD
SUB_TL = {"1000": 200, "2000": 400, "3000": 1000}  # a sub by plan; Prime counts as 1000
GIFT_COUNT_MAX = 100  # largest mass gift counted
BITS_MAX = 1_000_000
LINE_MAX = 16_384  # a longer line without an end drops the connection
READ_S = 1.0
RETRY_S, RETRY_MAX_S = 5, 300
ANON_GIFTER = "ananonymousgifter"


def parse_channel(text):
    """A channel name from `name`, `#name` or a twitch.tv/name link; else None."""
    if not isinstance(text, str):
        return None
    name = text.strip().lower()
    name = re.sub(r"^(?:https?://)?(?:www\.|m\.)?twitch\.tv/", "", name).lstrip("#").split("/")[0].split("?")[0]
    return name if CHANNEL_RE.fullmatch(name) else None


def _unescape(v):
    return re.sub(r"\\(.)?", lambda m: {"s": " ", ":": ";", "\\": "\\", "r": "\r", "n": "\n"}.get(m.group(1) or "", ""), v)


def split_line(line):
    """(tags, prefix, command, params, trailing) of one IRC line; tags only from the leading `@` part."""
    tags = {}
    if line.startswith("@"):
        raw, _, line = line[1:].partition(" ")
        for pair in raw.split(";"):
            k, _, v = pair.partition("=")
            tags[k] = _unescape(v)
    prefix = ""
    if line.startswith(":"):
        prefix, _, line = line[1:].partition(" ")
    line, _, trailing = line.partition(" :")
    parts = line.split()
    return tags, prefix, (parts[0] if parts else ""), parts[1:], trailing


def _int(v, low, high):
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if low <= n <= high else None


def to_event(line, parts=None):
    """An event for bagis.Bridge.olay from one chat line (or its split_line parts), or None."""
    tags, prefix, command, _, text = parts or split_line(line)
    login = prefix.split("!")[0]
    ad = tags.get("display-name") or tags.get("login") or login
    base = {"platform": "twitch", "ad": ad, "kimlik": tags.get("user-id") or login, "id": tags.get("id")}
    if command == "PRIVMSG":
        bits = _int(tags.get("bits"), 1, BITS_MAX)
        if bits:  # cheermotes ("Cheer100") are not words to keep
            words = [w for w in text.split() if not re.fullmatch(r"[A-Za-z]+\d+", w)]
            return {**base, "tur": "bagis", "tutar_tl": int(bits * BIT_TL), "mesaj": " ".join(words)}
        if text.lstrip().startswith("!"):
            return {**base, "tur": "sohbet", "tutar_tl": None, "mesaj": text}
        return None
    if command != "USERNOTICE" or prefix != "tmi.twitch.tv":
        return None
    kind = tags.get("msg-id")
    plan_tl = SUB_TL.get(tags.get("msg-param-sub-plan"), SUB_TL["1000"])
    if (tags.get("login") or "").lower() == ANON_GIFTER or kind == "anonsubgift":
        base["ad"] = "Anonim"
    if kind in ("sub", "resub"):
        return {**base, "tur": "abone", "tutar_tl": plan_tl, "mesaj": text}
    if kind in ("subgift", "anonsubgift") and not tags.get("msg-param-community-gift-id"):
        return {**base, "tur": "abone", "tutar_tl": plan_tl, "mesaj": ""}
    if kind == "submysterygift":
        count = _int(tags.get("msg-param-mass-gift-count"), 1, GIFT_COUNT_MAX) or 1
        return {**base, "tur": "abone", "tutar_tl": plan_tl * count, "mesaj": ""}
    return None


# ---- network (the only function a test must patch) -----------------------------------------
def _connect(timeout=15.0):
    raw = socket.create_connection((HOST, PORT), timeout=timeout)
    return ssl.create_default_context().wrap_socket(raw, server_hostname=HOST)


class Twitch(Okuyucu):
    """One channel's chat on its own thread; reconnects with a growing wait."""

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
                self._set(stop, "Twitch bağlantısı koptu; yeniden bağlanılıyor", False)
            except Exception:
                self._set(stop, "Twitch'e ulaşılamadı; yeniden denenecek", False)
            stop.wait(wait)
            wait = min(wait * 2, RETRY_MAX_S)

    def _session(self, stop):
        """One connection until it closes or `stop` is set. True when the channel was joined."""
        sock = _connect()
        joined = False
        try:
            sock.settimeout(READ_S)
            nick = f"justinfan{random.randint(10000, 99999)}"
            sock.sendall(f"CAP REQ :twitch.tv/tags twitch.tv/commands\r\nNICK {nick}\r\nJOIN #{self.kanal}\r\n"
                         .encode("ascii"))
            buf = b""
            while not stop.is_set():
                try:
                    data = sock.recv(4096)
                except (socket.timeout, TimeoutError):
                    self._drain()
                    continue
                if not data:
                    return joined
                buf += data
                *lines, buf = buf.split(b"\r\n")
                if len(buf) > LINE_MAX:
                    return joined
                for raw in lines:
                    line = raw.decode("utf-8", errors="replace")
                    parts = split_line(line)
                    command = parts[2]
                    if command == "PING":
                        sock.sendall(b"PONG :tmi.twitch.tv\r\n")
                    elif command == "RECONNECT":
                        return joined
                    elif command == "ROOMSTATE":
                        joined = True
                        self._set(stop, None, True)
                    else:
                        self._take(line, stop, parts)
            return joined
        finally:
            sock.close()

    def _take(self, line, stop, parts=None):
        ev = to_event(line, parts)
        if not ev:
            return
        mid = ev.pop("id")
        with self._lock:
            if stop is self._stop and mid and self._remember(mid):  # with the tags capability every line has an id
                self.bridge.olay(ev)
