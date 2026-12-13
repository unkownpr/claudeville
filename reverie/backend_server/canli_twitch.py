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

import kur
from canli_okuyucu import Baglanti, slug

HOST, PORT = "irc.chat.twitch.tv", 6697
CHANNEL_RE = re.compile(r"[a-z0-9_]{3,25}")
BIT_USD = 0.01  # Twitch pays the streamer 1 cent per Bit
SUB_USD = {"1000": 4.99, "2000": 9.99, "3000": 24.99}  # list price by plan; Prime counts as 1000
GIFT_COUNT_MAX = 100  # largest mass gift counted
BITS_MAX = 1_000_000
LINE_MAX = 16_384  # a longer line without an end drops the connection
READ_S = 1.0
ANON_GIFTER = "ananonymousgifter"


def parse_channel(text):
    """A channel name from `name`, `#name` or a twitch.tv/name link; else None."""
    name = slug(text, r"twitch\.tv", "#")
    return name if name and CHANNEL_RE.fullmatch(name) else None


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
            return {**base, "tur": "bagis", "tutar_tl": kur.tl(bits * BIT_USD, "USD"), "mesaj": " ".join(words)}
        return {**base, "tur": "sohbet", "tutar_tl": None, "mesaj": text}
    if command != "USERNOTICE" or prefix != "tmi.twitch.tv":
        return None
    kind = tags.get("msg-id")
    plan_usd = SUB_USD.get(tags.get("msg-param-sub-plan"), SUB_USD["1000"])
    if (tags.get("login") or "").lower() == ANON_GIFTER or kind == "anonsubgift":
        base["ad"] = "Anonim"
    count, mesaj = 1, ""
    if kind in ("sub", "resub"):
        mesaj = text
    elif kind == "submysterygift":
        count = _int(tags.get("msg-param-mass-gift-count"), 1, GIFT_COUNT_MAX) or 1
    elif kind not in ("subgift", "anonsubgift") or tags.get("msg-param-community-gift-id"):
        return None
    return {**base, "tur": "abone", "tutar_tl": kur.tl(plan_usd * count, "USD"), "mesaj": mesaj}


# ---- network (the only function a test must patch) -----------------------------------------
def _connect(timeout=15.0):
    raw = socket.create_connection((HOST, PORT), timeout=timeout)
    return ssl.create_default_context().wrap_socket(raw, server_hostname=HOST)


class Twitch(Baglanti):
    """One channel's chat on its own thread."""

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
                        self._give(stop, to_event(line, parts))
            return joined
        finally:
            sock.close()
