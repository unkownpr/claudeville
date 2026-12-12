"""Twitch reader, platform-neutral events and chat votes. No network: canli_twitch._connect is patched."""

import threading
import unittest
from unittest import mock

import bagis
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
                         ("bagis", 40, "merhaba köy", "Ali", "11"))

    def test_bits_only_from_the_tag_part(self):
        self.assertIsNone(canli_twitch.to_event(privmsg("bits=5000 ;bits=5000 selam")))
        self.assertIsNone(canli_twitch.to_event(privmsg("x", bits="-5")))
        self.assertIsNone(canli_twitch.to_event(privmsg("x", bits="10000000")))

    def test_chat_only_when_it_is_a_command(self):
        self.assertEqual(canli_twitch.to_event(privmsg("!selam Ayşe"))["tur"], "sohbet")
        self.assertIsNone(canli_twitch.to_event(privmsg("merhaba")))

    def test_tag_escapes_are_undone(self):
        ev = canli_twitch.to_event(privmsg("!selam x", name=r"Ali\sVeli"))
        self.assertEqual(ev["ad"], "Ali Veli")

    def test_subs(self):
        sub = canli_twitch.to_event(notice("resub", ";msg-param-sub-plan=2000", text="harika köy"))
        self.assertEqual((sub["tur"], sub["tutar_tl"], sub["mesaj"]), ("abone", 400, "harika köy"))
        prime = canli_twitch.to_event(notice("sub", ";msg-param-sub-plan=Prime"))
        self.assertEqual(prime["tutar_tl"], 200)
        mass = canli_twitch.to_event(notice("submysterygift", ";msg-param-mass-gift-count=5"))
        self.assertEqual(mass["tutar_tl"], 1000)
        huge = canli_twitch.to_event(notice("submysterygift", ";msg-param-mass-gift-count=99999"))
        self.assertEqual(huge["tutar_tl"], 200)  # out of range counts as one
        # the single gifts that make up a mass gift are not counted again
        self.assertIsNone(canli_twitch.to_event(notice("subgift", ";msg-param-community-gift-id=77")))
        self.assertEqual(canli_twitch.to_event(notice("subgift"))["tutar_tl"], 200)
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
        self.sent.append(data.decode())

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
        self.assertEqual([(i["platform"], i["tur"], i["tutar_tl"]) for i in items], [("twitch", "bagis", 40)])
        self.bridge.stop()  # the sub waited behind the 20 s gap: written as thanks, never lost
        self.assertEqual([(i["tur"], i["kademe"]) for i in self.feed()[1:]], [("abone", "tesekkur")])

    def test_a_closed_reader_writes_nothing(self):
        tw = self.bridge.readers["twitch"]
        old = threading.Event()
        tw._stop = threading.Event()
        tw._take(privmsg("Cheer500 x", bits=500), old)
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
             mock.patch.object(canli_twitch, "RETRY_S", 0.01):
            tw.start("kanal")
            for _ in range(200):
                if tw.hata:
                    break
                threading.Event().wait(0.01)
            self.assertIn("ulaşılamadı", tw.state()["hata"])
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
        for bad in ({"platform": "twitch", "kanal": "a\r\nb", "acik": True}, {"platform": "tiktok", "acik": True}):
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
        for bad in ({"ad": "A", "mesaj": "x", "tur": "sohbet", "platform": "kick"},
                    {"ad": "A", "tutar": 5, "para": "TRY", "tur": "bedava"}):
            self.assertEqual(self.client.post("/bagis/deneme", json=bad).status_code, 400, bad)


if __name__ == "__main__":
    unittest.main()
