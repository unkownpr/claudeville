"""Kick chat reader (unofficial): Kick's own public Pusher channel, read without an account.

Kick's public API sends chat only as webhooks to a public URL, which a local town does not have. Kick's
web page reads chat from a public Pusher channel instead; this reader does the same, read only, with a
plain WebSocket client in stdlib. The channel page answers `GET /api/v2/channels/<slug>` (behind
Cloudflare: an honest User-Agent passes; a 403 is shown, never worked around). Events are taken by exact
name only; Pusher lets no viewer publish on a public channel. Off until the page opens it.
The network goes through `_get` and `_connect` only, so a test patches those two.
"""

import base64
import hashlib
import json
import os
import re
import socket
import ssl
import urllib.error
import urllib.request

import kur
from canli_okuyucu import Baglanti, Durdu, slug

WS_HOST = "ws-us2.pusher.com"
APP_KEY = "34bf7a0ff419a2a775b9"  # Kick's public Pusher key (rotated on 2026-10-17; change it here if it moves)
WS_PATH = f"/app/{APP_KEY}?protocol=7&client=js&version=8.4.0-rc2&flash=false"
API = "https://kick.com/api/v2/channels/"
UA = "claudeville/1.0"
SLUG_RE = re.compile(r"[a-z0-9_-]{1,25}")
FRAME_MAX = 65536  # a whole message, all its fragments together
READ_S = 1.0
SUB_USD = 4.99
GIFT_COUNT_MAX = 100
CHAT = "App\\Events\\ChatMessageEvent"
SUB = "App\\Events\\SubscriptionEvent"
GIFTS = "App\\Events\\GiftedSubscriptionsEvent"
_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def parse_channel(text):
    """A channel slug (or a chatroom number) from `slug` or a kick.com/slug link; else None."""
    name = slug(text, r"kick\.com")
    return name if name and SLUG_RE.fullmatch(name) else None


def to_event(name, data):
    """An event for bagis.Bridge.olay from one Pusher message (name + decoded data), or None."""
    if not isinstance(data, dict):
        return None
    if name == CHAT:
        sender = data.get("sender") if isinstance(data.get("sender"), dict) else {}
        text = data.get("content")
        if data.get("type") != "message" or not isinstance(text, str):
            return None
        return {"platform": "kick", "ad": sender.get("username"), "kimlik": str(sender.get("id") or ""),
                "id": data.get("id"), "tur": "sohbet", "tutar_tl": None, "mesaj": text}
    if name == SUB:
        ad, count = data.get("username"), 1
    elif name == GIFTS:
        gifted = data.get("gifted_usernames")
        count = min(len(gifted), GIFT_COUNT_MAX) if isinstance(gifted, list) and gifted else 1
        ad = data.get("gifter_username")
    else:
        return None
    return {"platform": "kick", "ad": ad, "kimlik": ad, "id": None, "tur": "abone",
            "tutar_tl": kur.tl(SUB_USD * count, "USD"), "mesaj": ""}


# ---- network (the only functions a test must patch) ----------------------------------------
def _get(url):
    """GET -> (status, parsed json or {}); 0 when the network failed."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:  # noqa: S310 - fixed https host
            return r.status, json.loads(r.read(1_000_000).decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, {}
    except (OSError, ValueError):
        return 0, {}


def _connect():
    """A TLS socket after a checked WebSocket handshake with Pusher."""
    raw = socket.create_connection((WS_HOST, 443), timeout=15)
    sock = ssl.create_default_context().wrap_socket(raw, server_hostname=WS_HOST)
    key = base64.b64encode(os.urandom(16)).decode()
    sock.sendall((f"GET {WS_PATH} HTTP/1.1\r\nHost: {WS_HOST}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                  f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nUser-Agent: {UA}\r\n\r\n").encode())
    head = b""
    while b"\r\n\r\n" not in head:
        chunk = sock.recv(1024)
        if not chunk or len(head) > 8192:
            raise OSError("handshake")
        head += chunk
    want = base64.b64encode(hashlib.sha1((key + _GUID).encode()).digest())  # noqa: S324 - RFC 6455
    head, _, rest = head.partition(b"\r\n\r\n")
    if not head.startswith(b"HTTP/1.1 101") or want not in head:
        raise OSError("handshake")
    return sock, rest


def _frame(op, payload: bytes) -> bytes:
    """One masked client frame (RFC 6455 5.2); ours are all under 126 bytes."""
    if len(payload) > 125:
        raise ValueError("frame")
    mask = os.urandom(4)
    return bytes([0x80 | op, 0x80 | len(payload)]) + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload))


def _read(sock, buf, n, stop, idle):
    """`n` bytes from `buf`, then from `sock`; `idle` runs on each quiet second. EOFError on close or stop."""
    while len(buf) < n:
        if stop.is_set():
            raise EOFError
        try:
            chunk = sock.recv(4096)
        except (socket.timeout, TimeoutError):
            idle()
            continue
        if not chunk:
            raise EOFError
        buf.extend(chunk)
    out = bytes(buf[:n])
    del buf[:n]
    return out


class Kick(Baglanti):
    def _session(self, stop):
        """One connection until it closes or `stop` is set. True when the chatroom was joined."""
        room = self.kanal
        if not room.isdigit():
            status, body = _get(API + self.kanal)
            if status == 403:
                raise Durdu("Kick erişimi engelledi (HTTP 403); kanal yerine sohbet odası numarasını gir.")
            if status == 404:
                raise Durdu("Kick kanalı bulunamadı.")
            room = str(((body or {}).get("chatroom") or {}).get("id") or "")
            if not room.isdigit():
                raise OSError("no chatroom")
        sock, buf = _connect()
        buf = bytearray(buf)
        joined = False
        try:
            sock.settimeout(READ_S)

            def read(n):
                return _read(sock, buf, n, stop, self._drain)

            sock.sendall(_frame(1, json.dumps({"event": "pusher:subscribe",
                                               "data": {"auth": "", "channel": f"chatrooms.{room}.v2"}}).encode()))
            message = b""
            while not stop.is_set():
                b0, b1 = read(2)
                n = b1 & 0x7F
                if b1 & 0x80:
                    return joined  # a server never masks: not a server we trust
                if n >= 126:
                    n = int.from_bytes(read(2 if n == 126 else 8), "big")
                if len(message) + n > FRAME_MAX:
                    return joined
                payload, op = read(n), b0 & 0x0F
                if op == 8:
                    return joined
                if op == 9:
                    sock.sendall(_frame(10, payload[:125]))
                    continue
                if op not in (0, 1):
                    continue
                message += payload
                if not b0 & 0x80:
                    continue  # more fragments follow
                joined = self._message(message, stop, sock) or joined
                message = b""
            return joined
        except EOFError:
            return joined
        finally:
            sock.close()

    def _message(self, raw, stop, sock):
        """Handle one Pusher message; True when it says the chatroom was joined."""
        try:
            msg = json.loads(raw.decode("utf-8", errors="replace"))
            name = msg.get("event")
            data = json.loads(msg["data"]) if isinstance(msg.get("data"), str) else msg.get("data")
        except (ValueError, AttributeError, KeyError, TypeError):
            return False
        if name == "pusher:ping":
            sock.sendall(_frame(1, b'{"event":"pusher:pong","data":{}}'))
        elif name == "pusher_internal:subscription_succeeded":
            self._set(stop, None, True)
            return True
        self._give(stop, to_event(name, data))
        return False
