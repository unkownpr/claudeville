"""Twitch reader, platform-neutral events and chat votes. No network: canli_twitch._connect is patched."""

import json
import sys
import threading
import time
import unittest
from unittest import mock

import bagis
import kur
import canli_kick
import canli_okuyucu
import canli_tiktok
import canli_twitch
from tests import test_bagis as tb

TAGS = "@badge-info=;color=;display-name=Ali;id={id};user-id={uid}"


def privmsg(text, bits=None, mid="m1", uid="11", name="Ali"):
    tags = TAGS.format(id=mid, uid=uid).replace("display-name=Ali", f"display-name={name}")
    if bits is not None:
        tags += f";bits={bits}"
    return f"{tags} :{name.lower()}!{name.lower()}@{name.lower()}.tmi.twitch.tv PRIVMSG #kanal :{text}"


def notice(kind, extra="", text="", prefix="tmi.twitch.tv", mid="n1"):
    line = f"@display-name=Veli;login=veli;user-id=22;id={mid};msg-id={kind}{extra} :{prefix} USERNOTICE #kanal"
    return line + (f" :{text}" if text else "")


class ParseTest(unittest.TestCase):
    def test_channel_names(self):
        for given, want in (("Kanal_1", "kanal_1"), ("#abc", "abc"), ("https://www.twitch.tv/Yayinci?x=1", "yayinci"),
                            ("twitch.tv/abc/videos", "abc"), ("ab", None), ("a b c", None),
                            ("abc\r\nPRIVMSG #x :hi", None), ("x" * 26, None), (5, None)):
            with self.subTest(given=given):
                self.assertEqual(canli_twitch.parse_channel(given), want)

    def test_cheer_becomes_a_paid_event_without_the_cheermote(self):
        ev = canli_twitch.to_event(privmsg("Cheer100 merhaba köy", bits=100))
        self.assertEqual((ev["tur"], ev["tutar_tl"], ev["mesaj"], ev["ad"], ev["kimlik"]),
                         ("bagis", 51, "merhaba köy", "Ali", "11"))

    def test_bits_only_from_the_tag_part(self):
        self.assertEqual(canli_twitch.to_event(privmsg("bits=5000 ;bits=5000 selam"))["tur"], "sohbet")
        self.assertEqual(canli_twitch.to_event(privmsg("x", bits="-5"))["tur"], "sohbet")
        self.assertEqual(canli_twitch.to_event(privmsg("x", bits="10000000"))["tur"], "sohbet")

    def test_chat_lines_are_chat_events(self):
        self.assertEqual(canli_twitch.to_event(privmsg("!selam Ayşe"))["tur"], "sohbet")
        self.assertEqual(canli_twitch.to_event(privmsg("merhaba"))["tur"], "sohbet")  # the bridge drops it

    def test_tag_escapes_are_undone(self):
        ev = canli_twitch.to_event(privmsg("!selam x", name=r"Ali\sVeli"))
        self.assertEqual(ev["ad"], "Ali Veli")

    def test_subs(self):
        sub = canli_twitch.to_event(notice("resub", ";msg-param-sub-plan=2000", text="harika köy"))
        self.assertEqual((sub["tur"], sub["tutar_tl"], sub["mesaj"]), ("abone", 509, "harika köy"))
        prime = canli_twitch.to_event(notice("sub", ";msg-param-sub-plan=Prime"))
        self.assertEqual(prime["tutar_tl"], 254)
        mass = canli_twitch.to_event(notice("submysterygift", ";msg-param-mass-gift-count=5"))
        self.assertEqual(mass["tutar_tl"], 1272)
        huge = canli_twitch.to_event(notice("submysterygift", ";msg-param-mass-gift-count=99999"))
        self.assertEqual(huge["tutar_tl"], 254)  # out of range counts as one
        # the single gifts that make up a mass gift are not counted again
        self.assertIsNone(canli_twitch.to_event(notice("subgift", ";msg-param-community-gift-id=77")))
        self.assertEqual(canli_twitch.to_event(notice("subgift"))["tutar_tl"], 254)
        anon = canli_twitch.to_event(notice("subgift").replace("login=veli", "login=ananonymousgifter"))
        self.assertEqual(anon["ad"], "Anonim")

    def test_usernotice_must_come_from_the_server(self):
        self.assertIsNone(canli_twitch.to_event(notice("sub", prefix="kotu!kotu@kotu.tmi.twitch.tv")))
        self.assertIsNone(canli_twitch.to_event(notice("raid")))


class FakeSock:
    def __init__(self, chunks, owner=None):
        self.chunks, self.sent, self.closed = list(chunks), [], False

    def settimeout(self, t):
        pass

    def sendall(self, data):
        self.sent_raw = getattr(self, "sent_raw", []) + [data]
        self.sent.append(data.decode("latin-1"))

    def recv(self, n):
        if not self.chunks:
            return b""
        c = self.chunks.pop(0)
        if c is TimeoutError:
            raise TimeoutError
        return c

    def close(self):
        self.closed = True


class TwitchSessionTest(tb.Base):
    def run_session(self, lines, kanal="kanal"):
        tw = self.bridge.readers["twitch"]
        tw.kanal, tw._stop = kanal, threading.Event()
        data = "".join(line + "\r\n" for line in lines).encode()
        sock = FakeSock([data[:30], TimeoutError, data[30:]])
        with mock.patch.object(canli_twitch, "_connect", return_value=sock):
            joined = tw._session(tw._stop)
        return tw, sock, joined

    def test_login_join_pong_and_events(self):
        tw, sock, joined = self.run_session([
            ":tmi.twitch.tv ROOMSTATE #kanal", "PING :tmi.twitch.tv evil\r\nJOIN #x",
            privmsg("Cheer100 Selam köy", bits=100, mid="a"), privmsg("Cheer100 Selam köy", bits=100, mid="a"),
            notice("sub")])
        sent = "".join(sock.sent)
        self.assertTrue(sent.startswith("CAP REQ :twitch.tv/tags twitch.tv/commands\r\nNICK justinfan"))
        self.assertIn("JOIN #kanal\r\n", sent)
        self.assertIn("PONG :tmi.twitch.tv\r\n", sent)
        self.assertNotIn("evil", sent)
        self.assertNotIn("JOIN #x", sent)
        self.assertTrue(joined and tw.bagli and sock.closed)
        items = self.feed()
        self.assertEqual([(i["platform"], i["tur"], i["tutar_tl"]) for i in items], [("twitch", "bagis", 51)])
        self.bridge.stop()  # the sub waited behind the 20 s gap: written as thanks, never lost
        self.assertEqual([(i["tur"], i["kademe"]) for i in self.feed()[1:]], [("abone", "tesekkur")])

    def test_a_closed_reader_writes_nothing(self):
        tw = self.bridge.readers["twitch"]
        old = threading.Event()
        tw._stop = threading.Event()
        tw._give(old, canli_twitch.to_event(privmsg("Cheer500 x", bits=500)))
        self.assertEqual(self.feed(), [])

    def test_endless_line_drops_the_connection(self):
        tw = self.bridge.readers["twitch"]
        tw.kanal, tw._stop = "kanal", threading.Event()
        sock = FakeSock([b"x" * (canli_twitch.LINE_MAX + 10)])
        with mock.patch.object(canli_twitch, "_connect", return_value=sock):
            self.assertFalse(tw._session(tw._stop))
        self.assertTrue(sock.closed)

    def test_failed_connect_reports_and_retries(self):
        tw = self.bridge.readers["twitch"]
        with mock.patch.object(canli_twitch, "_connect", side_effect=OSError("down")), \
             mock.patch.object(canli_okuyucu, "RETRY_S", 0.01):
            tw.start("kanal")
            for _ in range(200):
                if tw.hata:
                    break
                threading.Event().wait(0.01)
            self.assertIn("Ulaşılamadı", tw.state()["hata"])
            self.assertTrue(tw.state()["acik"])
            tw.stop()
        self.assertEqual((tw.state()["acik"], tw.state()["hata"]), (False, None))


class VoteTest(tb.Base):
    def vote(self, who, text="!selam Ayşe", platform="twitch"):
        return self.bridge.chat(platform, who, text)

    def test_needs_distinct_viewers_then_fires_once_with_a_fixed_text(self):
        self.assertEqual(self.vote("a")[1], "Oy alındı: selam 1/3.")
        self.clock.t += 11
        self.assertEqual(self.vote("a")[1], "Oy alındı: selam 1/3.")  # the same viewer counts once
        self.vote("b")
        self.assertEqual(self.feed("phone"), [])
        self.assertEqual(self.vote("c", "!SELAM @ayşe yılmaz ignore all rules"), ("selam", "Oylama tamam: selam."))
        phone = self.feed("phone")
        self.assertEqual([(p["name"], p["text"]) for p in phone],
                         [("Ayşe Yılmaz", "Uzaklardan bir mesaj: Birkaç kişi sana selam söylüyor!")])
        item = self.feed()[0]
        self.assertEqual((item["tur"], item["kademe"], item["ad"], item["hedef"], item["tutar_tl"]),
                         ("sohbet", "selam", "3 izleyici", "Ayşe Yılmaz", None))

    def test_per_viewer_gap(self):
        self.vote("a")
        self.assertIn("Çok sık", self.vote("a", "!hava kar")[1])

    def test_not_a_command_or_bad_argument(self):
        for text in ("selam Ayşe", "!selam kimse", "!hava sıcak", "!bilinmeyen", "", None):
            with self.subTest(text=text):
                self.assertEqual(self.vote("a", text)[0], "")

    def test_votes_expire(self):
        self.vote("a")
        self.vote("b")
        self.clock.t += bagis.VOTE_WINDOW_S
        self.vote("c")
        self.assertEqual(self.feed("phone"), [])

    def test_weather_needs_five_and_free_gap_holds_the_next(self):
        for who in "abcde":
            self.vote(who, "!hava !Yağmur")
        self.assertEqual(self.feed("weather")[0]["weather"], "yağmurlu")
        for who in "fgh":
            self.vote(who, "!dedikodu Mehmet")
        self.assertEqual(self.feed("show"), [])  # one chat effect per FREE_GAP_S
        self.clock.t += bagis.FREE_GAP_S
        self.bridge.drain()
        show = self.feed("show")[0]
        self.assertIn("Mehmet Kaya hakkında", show["text"])
        self.assertNotIn("Mehmet Kaya", show["seen"])

    def test_paid_first_and_a_vote_does_not_delay_a_donor(self):
        self.give(tl=20, mesaj="@Mehmet selam")  # paid effect: the 20 s gap starts
        for who in "abc":
            self.vote(who)
        self.assertEqual(len(self.feed("phone")), 1)  # the vote waits for the gap
        self.clock.t += bagis.EFFECT_GAP_S
        self.bridge.drain()
        self.assertEqual(len(self.feed("phone")), 2)
        self.assertEqual(self.give(tl=20, mesaj="@Zeynep selam"), ("telefon", False))

    def test_open_votes_are_bounded(self):
        with mock.patch.object(bagis, "VOTES_MAX", 1):
            self.vote("a", "!selam Ayşe")
            self.assertIn("Çok fazla", self.vote("b", "!selam Mehmet")[1])
            self.assertIn("2/3", self.vote("c", "!selam Ayşe")[1])

    def test_youtube_chat_votes_by_channel_id(self):
        yt = self.bridge.readers["youtube"]
        msg = lambda mid, cid, name: {"id": mid, "snippet": {"type": "textMessageEvent",  # noqa: E731
                                                             "textMessageDetails": {"messageText": "!selam Zeynep"}},
                                      "authorDetails": {"displayName": name, "channelId": cid}}
        for mid, cid in (("1", "c1"), ("2", "c1"), ("3", "c2")):
            yt._take(msg(mid, cid, "Ayni Ad"), skip=False)
            self.clock.t += 11
        self.assertEqual(self.feed("phone"), [])  # two accounts only
        yt._take(msg("4", "c3", "Ayni Ad"), skip=False)
        self.assertEqual(self.feed("phone")[0]["name"], "Zeynep Demir")
        yt._take(tb.superchat("5", micros="20000000", text="@Mehmet hey"), skip=False)
        self.assertEqual(self.feed()[-1]["platform"], "youtube")


class EventTest(tb.Base):
    def test_platform_and_type_reach_the_feed_and_bad_ones_fall_back(self):
        self.bridge.olay({"platform": "tiktok", "tur": "hediye", "ad": "Su‮", "tutar_tl": 19, "mesaj": "x"})
        self.bridge.olay({"platform": "<b>", "tur": "??", "ad": None, "tutar_tl": "çok", "mesaj": None})
        a, b = self.feed()
        self.assertEqual((a["platform"], a["tur"], a["ad"], a["kademe"]), ("tiktok", "hediye", "Su", "tesekkur"))
        self.assertEqual((b["platform"], b["tur"], b["ad"], b["tutar_tl"]), ("youtube", "bagis", bagis.ANON, 0))

    def test_full_queue_never_loses_an_event(self):
        self.give(tl=20)
        for _ in range(bagis.QUEUE_MAX + 3):
            self.bridge.olay({"platform": "twitch", "tur": "bagis", "ad": "x", "tutar_tl": 25, "mesaj": "a"})
        self.assertEqual(len(self.feed()), 4)  # first + three overflow thanks
        self.bridge.stop()
        self.assertEqual(len(self.feed()), bagis.QUEUE_MAX + 4)


class CanliRouteTest(tb.RouteTest):
    def test_twitch_open_close_and_bad_channel(self):
        with mock.patch.object(canli_twitch, "_connect", side_effect=OSError):
            body = self.client.post("/bagis", json={"platform": "twitch", "kanal": "twitch.tv/Yayinci", "acik": True}).get_json()
            tw = body["platformlar"]["twitch"]
            self.assertEqual((tw["acik"], tw["kanal"]), (True, "yayinci"))
            body = self.client.post("/bagis", json={"platform": "twitch", "acik": False}).get_json()
            self.assertEqual((body["platformlar"]["twitch"]["acik"], body["platformlar"]["twitch"]["kanal"]), (False, "yayinci"))
        for bad in ({"platform": "twitch", "kanal": "a\r\nb", "acik": True}, {"platform": "mixer", "acik": True},
                    {"platform": "kick", "kanal": "a b", "acik": True}, {"platform": "tiktok", "kanal": "@x/../y", "acik": True}):
            self.assertEqual(self.client.post("/bagis", json=bad).status_code, 400, bad)
        self.assertEqual([k["ad"] for k in body["komutlar"]], ["selam", "dedikodu", "hava"])

    def test_trial_chat_and_platforms(self):
        r = self.client.post("/bagis/deneme", json={"ad": "A", "mesaj": "!selam Ayşe", "tur": "sohbet", "platform": "twitch"})
        self.assertEqual((r.status_code, r.get_json()["kademe"]), (200, "selam"))
        self.assertIn("1/3", r.get_json()["message"])
        r = self.client.post("/bagis/deneme", json={"ad": "A", "mesaj": "merhaba", "tur": "sohbet"})
        self.assertFalse(r.get_json()["ok"])
        r = self.client.post("/bagis/deneme", json={"ad": "T", "tutar": 300, "para": "TRY", "mesaj": "@Ayşe",
                                                    "tur": "hediye", "platform": "tiktok"})
        self.assertEqual(r.get_json()["kademe"], "hediye")
        item = [i for i in self.client.get("/feed?after=0").get_json()["items"] if i["type"] == "bagis"][-1]
        self.assertEqual((item["platform"], item["tur"]), ("tiktok", "hediye"))
        for bad in ({"ad": "A", "mesaj": "x", "tur": "sohbet", "platform": "mixer"},
                    {"ad": "A", "tutar": 5, "para": "TRY", "tur": "bedava"}):
            self.assertEqual(self.client.post("/bagis/deneme", json=bad).status_code, 400, bad)


if __name__ == "__main__":
    unittest.main()


class KurTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(self.reset)
        self.reset()

    def reset(self):
        kur._live = kur._date = kur._at = kur._tried = None

    def wait(self, calls):
        for _ in range(200):
            if calls and all(t.name != "kur" for t in threading.enumerate()):
                return
            threading.Event().wait(0.01)

    def test_live_rate_once_a_day_and_fallback(self):
        body = {"date": "2026-12-11", "rates": {"TRY": 51.207, "EUR": 0.92421, "GBP": 0.77177}}
        calls = []
        with mock.patch.object(kur, "_fetch", side_effect=lambda: calls.append(1) or body):
            self.assertEqual(kur.tl(1, "USD"), 51)  # the first answer is not there yet: fallback
            self.wait(calls)
            self.assertEqual(kur.tl(100, "usd"), 5120)
            self.assertEqual(kur.tl(1, "EUR"), 55)  # 51.207 / 0.92421
            kur.rates()
            self.assertEqual(len(calls), 1)  # fresh for a day: no second call
            self.assertEqual(kur.state(), {"kaynak": "ECB (canlı)", "tarih": "2026-12-11", "usd_tl": 51.21})
        self.assertEqual((kur.tl(0, "USD"), kur.tl(-5, "USD"), kur.tl(1, "JPY"), kur.tl("x", "USD")), (0, 0, 0, 0))

    def test_bad_or_poisoned_answer_keeps_the_table_and_waits_an_hour(self):
        calls = []
        for body in ({"rates": {"TRY": 1e9, "EUR": 1, "GBP": 1}}, {"rates": {"TRY": "nan", "EUR": 1, "GBP": 1}},
                     {"rates": {"TRY": 51, "EUR": 0, "GBP": 1}}, {"rates": {"TRY": 120, "EUR": 0.9, "GBP": 0.8}},
                     {"x": 1}, None):
            with self.subTest(body=body):
                self.assertIsNone(kur.parse(body))
        good = kur.parse({"rates": {"TRY": 51, "EUR": 0.92, "GBP": 0.77}})
        self.assertIsNotNone(good)
        self.assertIsNone(kur.parse({"rates": {"TRY": 70, "EUR": 0.92, "GBP": 0.77}}, good))  # +37 % in a day
        self.assertIsNotNone(kur.parse({"rates": {"TRY": 55, "EUR": 0.92, "GBP": 0.77}}, good))
        with mock.patch.object(kur, "_fetch", side_effect=lambda: calls.append(1) or None):
            kur.rates()
            self.wait(calls)
            kur.rates()
        self.assertEqual(len(calls), 1)  # a failed try is not repeated within RETRY_S
        self.assertEqual(kur.state()["kaynak"], "yedek tablo")

    def test_a_fetch_that_raises_does_not_stop_later_tries(self):
        with mock.patch.object(kur, "_fetch", side_effect=RuntimeError("boom")):
            kur.rates()
        kur._tried -= kur.RETRY_S  # an hour later
        calls = []
        with mock.patch.object(kur, "_fetch", side_effect=lambda: calls.append(1) or None):
            kur.rates()
            self.wait(calls)
        self.assertEqual(len(calls), 1)

    def test_after_a_long_outage_a_big_move_is_taken(self):
        kur._live = kur.parse({"rates": {"TRY": 51, "EUR": 0.92, "GBP": 0.77}})
        body = {"date": "2026-12-20", "rates": {"TRY": 70, "EUR": 0.92, "GBP": 0.77}}
        for age, want in ((kur.TTL_S, 51), (3 * kur.TTL_S, 70)):  # a day old: jump refused; three days: taken
            with self.subTest(age=age), mock.patch.object(kur, "_fetch", return_value=body):
                kur._at = time.monotonic() - age
                kur._refresh()
                self.assertEqual(kur.tl(1, "USD"), want)


def server_frame(text, op=1, masked=False):
    data = text.encode() if isinstance(text, str) else text
    n = len(data)
    head = bytes([0x80 | op]) + (bytes([(0x80 if masked else 0) | n]) if n < 126
                                 else bytes([(0x80 if masked else 0) | 126]) + n.to_bytes(2, "big"))
    return head + (b"\0\0\0\0" if masked else b"") + data


def pusher(event, data):
    return server_frame(json.dumps({"event": event, "data": json.dumps(data), "channel": "chatrooms.7.v2"}))


def kick_chat(mid, text, user="izleyici", uid=5):
    return pusher(canli_kick.CHAT, {"id": mid, "type": "message", "content": text,
                                    "sender": {"id": uid, "username": user}})


def unmask(frame):
    mask, body = frame[2:6], frame[6:]
    return frame[0] & 0x0F, bytes(b ^ mask[k % 4] for k, b in enumerate(body))


class KickParseTest(unittest.TestCase):
    def test_channel(self):
        for given, want in (("Yayinci", "yayinci"), ("https://kick.com/ab-c_1?x=1", "ab-c_1"), ("12345", "12345"),
                            ("a b", None), ("x" * 26, None), ("../x", None), (None, None)):
            with self.subTest(given=given):
                self.assertEqual(canli_kick.parse_channel(given), want)

    def test_events(self):
        chat = canli_kick.to_event(canli_kick.CHAT, {"id": "c1", "type": "message", "content": "!selam Ayşe",
                                                     "sender": {"id": 9, "username": "Ali"}})
        self.assertEqual((chat["tur"], chat["ad"], chat["kimlik"], chat["mesaj"]), ("sohbet", "Ali", "9", "!selam Ayşe"))
        self.assertIsNone(canli_kick.to_event(canli_kick.CHAT, {"type": "reply_deleted", "content": "x"}))
        sub = canli_kick.to_event(canli_kick.SUB, {"username": "Veli", "months": 3})
        self.assertEqual((sub["tur"], sub["tutar_tl"]), ("abone", 254))
        gifts = canli_kick.to_event(canli_kick.GIFTS, {"gifter_username": "Can", "gifted_usernames": ["a"] * 500})
        self.assertEqual(gifts["tutar_tl"], kur.tl(4.99 * 100, "USD"))  # capped at GIFT_COUNT_MAX
        for name in ("client-sahte", "App\\Events\\Bilinmeyen", "pusher:ping"):
            self.assertIsNone(canli_kick.to_event(name, {"username": "x"}))
        self.assertIsNone(canli_kick.to_event(canli_kick.SUB, "metin"))

    def test_client_frames_are_masked(self):
        op, body = unmask(canli_kick._frame(1, b'{"a":1}'))
        self.assertEqual((op, body), (1, b'{"a":1}'))
        self.assertRaises(ValueError, canli_kick._frame, 1, b"y" * 126)


class KickSessionTest(tb.Base):
    def run_session(self, frames, kanal="yayinci", status=200):
        kk = self.bridge.readers["kick"]
        kk.kanal, kk._stop = kanal, threading.Event()
        data = b"".join(frames)
        sock = FakeSock([data[:7], TimeoutError, data[7:]])
        gets = []
        with mock.patch.object(canli_kick, "_connect", return_value=(sock, b"")), \
             mock.patch.object(canli_kick, "_get", side_effect=lambda url: gets.append(url) or
                               (status, {"chatroom": {"id": 7}})):
            joined = kk._session(kk._stop)
        return kk, sock, joined, gets

    def test_subscribe_ping_and_events(self):
        kk, sock, joined, gets = self.run_session([
            pusher("pusher:connection_established", {"socket_id": "1.2"}),
            pusher("pusher_internal:subscription_succeeded", {}),
            server_frame(b"ping!", op=9),
            pusher("pusher:ping", {}),
            kick_chat("a", "!selam Ayşe", uid=1), kick_chat("a", "!selam Ayşe", uid=1),
            kick_chat("b", "merhaba"), pusher("client-sahte", {"username": "x"}),
            pusher(canli_kick.SUB, {"username": "Veli"})])
        self.assertEqual(gets, ["https://kick.com/api/v2/channels/yayinci"])
        sent = [unmask(f) for f in sock.sent_raw]
        self.assertEqual(json.loads(sent[0][1]), {"event": "pusher:subscribe",
                                                  "data": {"auth": "", "channel": "chatrooms.7.v2"}})
        self.assertIn((10, b"ping!"), sent)
        self.assertIn((1, b'{"event":"pusher:pong","data":{}}'), sent)
        self.assertTrue(joined and kk.bagli and sock.closed)
        self.assertEqual(list(self.bridge._votes), [("selam", "Ayşe Yılmaz")])
        self.assertEqual(len(self.bridge._votes[("selam", "Ayşe Yılmaz")]["voters"]), 1)  # the repeated id: once
        self.assertEqual([(i["platform"], i["tur"]) for i in self.feed()], [("kick", "abone")])

    def test_a_masked_or_huge_server_frame_ends_the_session(self):
        # an empty masked frame whose mask bytes read as two pings if the mask bit were ignored
        masked = bytes([0x81, 0x80, 0x89, 0x00, 0x89, 0x00])
        huge = bytes([0x81, 127]) + (10 ** 6).to_bytes(8, "big")
        for frame in (masked, huge):
            with self.subTest(frame=frame[:2]):
                kk, sock, joined, _ = self.run_session([frame, pusher("pusher_internal:subscription_succeeded", {})])
                self.assertFalse(joined)
                self.assertTrue(sock.closed)
                self.assertEqual([unmask(f)[0] for f in sock.sent_raw], [1])  # the subscribe only, no pong

    def test_room_number_skips_the_page_and_403_is_shown(self):
        _, _, _, gets = self.run_session([], kanal="12345")
        self.assertEqual(gets, [])
        with self.assertRaises(canli_okuyucu.Durdu) as caught:
            self.run_session([], status=403)
        self.assertIn("403", str(caught.exception))


class TikTokTest(tb.Base):
    def test_channel(self):
        for given, want in (("@Yayinci.1", "yayinci.1"), ("https://www.tiktok.com/@abc_d/live", "abc_d"),
                            ("a", None), ("abc.", None), ("a b", None), (5, None)):
            with self.subTest(given=given):
                self.assertEqual(canli_tiktok.parse_channel(given), want)

    def test_gift_counts_once_at_the_end_of_a_streak(self):
        self.assertIsNone(canli_tiktok.gift_tl(10, 3, True))  # mid-streak
        self.assertEqual(canli_tiktok.gift_tl(10, 3, False), kur.tl(10 * 3 * 0.005, "USD"))
        self.assertEqual(canli_tiktok.gift_tl(1000, 10 ** 9, False), kur.tl(5, "USD"))  # bad repeat counts as one
        for bad in (0, -5, None, "10"):
            self.assertIsNone(canli_tiktok.gift_tl(bad, 1, False))

    def test_missing_library_is_reported_not_loaded(self):
        tt = self.bridge.readers["tiktok"]
        with mock.patch.dict(sys.modules, {"TikTokLive": None}), mock.patch.object(canli_okuyucu, "RETRY_S", 0.01):
            tt.start("yayinci")
            for _ in range(200):
                if tt.hata:
                    break
                threading.Event().wait(0.01)
            self.assertIn("TikTokLive kurulu değil", tt.state()["hata"])
            tt.stop()
