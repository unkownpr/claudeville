"""YouTube Super Chat bridge: tiers, filter, poller, routes. No network, no model, no voice call."""

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from flask import Flask

import bagis
import canli_okuyucu
import canli_youtube
import kur
import outside
import reverie
import secrets_store
import voice
from persona import almanac, places
from tests.test_reverie_api import StepPersona, make_step_server

NAMES = ("Ayşe Yılmaz", "Mehmet Kaya", "Zeynep Demir")
TOWN = Path(__file__).resolve().parents[2] / "towns" / "cinarli.json"
PLACES = Path(__file__).resolve().parents[3] / "environment/frontend_server/static_dirs/assets/cinarli/matrix/places.json"


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class FirstRng:
    def choice(self, seq):
        return list(seq)[0]


def make_persona(name):
    p = StepPersona(name)
    p.a_mem = mock.MagicMock()
    p.flee_path = lambda maze, avoid: None  # nobody finds a way out: the flight is not under test
    return p


def make_server(run_dir):
    server = make_step_server([make_persona(n) for n in NAMES])
    server.sim_code = "sim"
    for p in server.personas.values():
        p.scratch.player_inbox = []
        p.scratch.act_description = "okuyor"
        p.scratch.curr_time = server.curr_time
        p.scratch.money = 0
    server.desk = outside.Desk(run_dir, server)
    server.desk.visitor["tile"] = [10, 11]
    return server


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.server = make_server(self.dir)
        self.desk = self.server.desk
        self.clock = Clock()
        self.flushed = 0
        self.bridge = bagis.Bridge(lambda: self.desk, self.flush, clock=self.clock, rng=FirstRng())
        self.yt = self.bridge.readers["youtube"]
        places.set_active(places.Registry(json.loads(PLACES.read_text("utf-8"))))
        self.addCleanup(places.set_active, None)
        voice.VOICE.reset(self.dir + "/voice")
        self.addCleanup(voice.VOICE.reset, None)
        self.addCleanup(almanac.set_owner_weather, None, None)
        self.addCleanup(lambda: self.bridge.stop())

    def flush(self, desk):
        self.flushed += 1
        desk.apply_pending(self.server)

    def feed(self, kind="bagis"):
        return [i for i in self.desk.feed_after(0) if i["type"] == kind]

    def give(self, ad="Can", tl=10, mesaj="selam", para="TRY"):
        return self.bridge.donate(ad, int(tl * 1_000_000), para, mesaj)


class TierTest(Base):
    def test_table_is_ordered_and_documented(self):
        mins = [t["min_tl"] for t in bagis.TIERS]
        self.assertEqual(mins, sorted(mins))
        self.assertEqual([t["ad"] for t in bagis.TIERS],
                         ["tesekkur", "telefon", "not", "gok", "hava", "hediye", "kutlama", "felaket"])
        self.assertTrue(all(t["etki"] for t in bagis.TIERS))

    def test_boundaries(self):
        for tl, want in ((0, "tesekkur"), (19, "tesekkur"), (20, "telefon"), (49, "telefon"), (50, "not"),
                         (99, "not"), (100, "gok"), (199, "gok"), (200, "hava"), (299, "hava"),
                         (300, "hediye"), (499, "hediye"), (500, "kutlama"), (999, "kutlama"),
                         (1000, "felaket"), (50000, "felaket")):
            with self.subTest(tl=tl):
                self.assertEqual(bagis.tier_for(tl), want)

    def test_currency_conversion(self):
        self.assertEqual(bagis.to_tl("20000000", "TRY"), 20)
        self.assertEqual(bagis.to_tl(5_000_000, "USD"), 5 * kur.FALLBACK["USD"])
        self.assertEqual(bagis.to_tl(2_000_000, "eur"), 2 * kur.FALLBACK["EUR"])
        self.assertEqual(bagis.to_tl(1_000_000, "GBP"), kur.FALLBACK["GBP"])
        self.assertEqual(bagis.to_tl(19_990_000, "TRY"), 19)
        self.assertEqual(bagis.tier_for(bagis.to_tl(5_000_000, "JPY")), "tesekkur")
        self.assertEqual(bagis.to_tl("abc", "TRY"), 0)
        self.assertEqual(bagis.to_tl(-5, "TRY"), 0)

    def test_usd_reaches_a_higher_tier(self):
        self.assertEqual(bagis.tier_for(bagis.to_tl(1_000_000, "USD")), "not")  # 1 USD ≈ 51 TL


class FilterTest(unittest.TestCase):
    def test_control_chars_urls_and_mail_are_removed(self):
        out = bagis.clean_text("merhaba\n\x00dünya https://evil.example/x www.kotu.com a@b.com tamam")
        self.assertEqual(out, "merhaba dünya tamam")

    def test_links_in_every_spelling_are_removed(self):
        for link in ("discord.gg/abc", "site.ru/x", "kotu.site", "evil . com", "evil[.]com", "evil(.)com/x",
                     "EVIL.COM", "bit.ly/3abc"):
            with self.subTest(link=link):
                self.assertEqual(bagis.clean_text(f"selam {link} tamam"), "selam tamam")

    def test_plain_turkish_sentences_are_not_touched(self):
        for sentence in ("Selam köy. Nasılsınız", "Merhaba, bugün hava çok güzel. Hepinize iyi yayınlar.",
                         "Saat 5.30'da buluşalım.", "Dr. Ali geldi mi?", "Çınarlı'da hava güzel... Yağmur yağacak mı?",
                         "Ayşe'ye selam söyleyin. Mehmet'e de.", "Fırın açık mı. Ekmek lazım", "1.5 kilo domates alın.",
                         "Bu köy harika!!! Devam edin. Teşekkürler", "Yarın görüşürüz. Sağlıcakla kalın."):
            with self.subTest(sentence=sentence):
                self.assertEqual(bagis.clean_text(sentence), sentence)

    def test_length_cap(self):
        self.assertEqual(len(bagis.clean_text("a" * 500)), 200)

    def test_profanity_is_caught_with_letter_games(self):
        for bad in ("siktir git", "S1KT1R", "s.i.k.t.i.r", "siiiiktir", "orospu", "amk", "ŞEREFSİZ"):
            with self.subTest(bad=bad):
                self.assertTrue(bagis.profane(bad))
        for good in ("Merhaba köy", "boksör geldi", "kitap okuyorum", "Amina selam"):
            with self.subTest(good=good):
                self.assertFalse(bagis.profane(good))

    def test_name_filter(self):
        self.assertEqual(bagis.clean_name("siktir"), "Bir izleyici")
        self.assertEqual(bagis.clean_name("  "), "Bir izleyici")
        self.assertEqual(bagis.clean_name("Can\n"), "Can")
        self.assertEqual(len(bagis.clean_name("x" * 100)), 40)


class VideoTest(unittest.TestCase):
    def test_four_forms_and_junk(self):
        vid = "dQw4w9WgXcQ"
        for text in (vid, f"https://www.youtube.com/watch?v={vid}&t=3", f"https://youtu.be/{vid}?si=x",
                     f"https://www.youtube.com/live/{vid}?feature=share"):
            with self.subTest(text=text):
                self.assertEqual(canli_youtube.parse_video(text), vid)
        for bad in ("", "kısa", "https://evil.com/watch?v=" + vid, "https://youtube.com/", None, 5,
                    vid + "xx"):
            with self.subTest(bad=bad):
                self.assertIsNone(canli_youtube.parse_video(bad))


class TargetTest(Base):
    def test_target_by_mention_name_and_fold(self):
        f = lambda t: bagis.find_target(t, NAMES)  # noqa: E731
        self.assertEqual(f("@Mehmet merhaba"), "Mehmet Kaya")
        self.assertEqual(f("selam ayşe'ye"), "Ayşe Yılmaz")
        self.assertEqual(f("AYSE nasılsın"), "Ayşe Yılmaz")
        self.assertEqual(f("zeynep demir selam"), "Zeynep Demir")
        self.assertIsNone(f("kimse yok burada"))

    def test_no_name_picks_a_random_resident(self):
        self.give(tl=20, mesaj="kimse yok")
        sent = self.feed("phone")[0]
        self.assertEqual((sent["name"], sent["text"]), ("Ayşe Yılmaz", "Can: kimse yok"))


class EffectTest(Base):
    def fill_events(self):
        self.desk.events.extend({"id": i, "text": "x", "place": None, "at": "08:00", "start": self.server.curr_time,
                                 "woken": True, "notice": False} for i in (1, 2))

    def test_thanks_only_writes_the_feed(self):
        self.assertEqual(self.give(tl=19)[0], "tesekkur")
        item = self.feed()[0]
        self.assertEqual((item["kademe"], item["tutar_tl"], item["ad"], item["mesaj"], item["ses"]),
                         ("tesekkur", 19, "Can", "selam", None))
        self.assertEqual(self.flushed, 0)
        self.assertEqual(self.feed("phone"), [])

    def test_phone_goes_to_the_named_resident(self):
        self.give(tl=20, mesaj="@Mehmet selam")
        sent = self.feed("phone")[0]
        self.assertEqual((sent["name"], sent["text"]), ("Mehmet Kaya", "Can: @Mehmet selam"))
        item = self.feed()[0]
        self.assertEqual((item["kademe"], item["hedef"]), ("telefon", "Mehmet Kaya"))

    def test_note_is_shown_to_the_target(self):
        self.give(tl=50, mesaj="Zeynep kapıya bak")
        seen = self.feed("show")[0]
        self.assertEqual(seen["seen"], ["Zeynep Demir"])
        self.assertIn("Kapının önünde bir not: «Zeynep kapıya bak»", seen["text"])
        self.assertEqual(self.feed()[0]["kademe"], "not")
        self.assertIsNone(self.feed()[0]["ses"])

    def test_sky_voice_is_an_event_with_a_registered_line(self):
        self.give(tl=100, mesaj="merhaba köy")
        ev = self.feed("event")[0]
        self.assertEqual(ev["text"], "Gökten bir ses duyuldu: «merhaba köy»")
        self.assertEqual(ev["place"], "Arasta")
        item = self.feed()[0]
        self.assertEqual((item["kademe"], item["ses"]["name"]), ("gok", "Gökten Ses"))
        self.assertEqual(voice.VOICE.lines[item["ses"]["line"]], ("Gökten Ses", "merhaba köy"))

    def test_weather_keyword_maps_to_a_real_owner_weather(self):
        for word, want in (("!yağmur", "yağmurlu"), ("!KAR", "karlı"), ("!fırtına", "fırtınalı"),
                           ("!güneş", "açık")):
            with self.subTest(word=word):
                self.assertIn(want, almanac.OWNER_WEATHERS)
                self.clock.t += 100
                self.give(tl=200, mesaj=f"{word} olsun")
                self.assertEqual(self.desk.world["weather"], want)
                self.assertEqual(self.feed()[-1]["mesaj"], "olsun")

    def test_weather_without_keyword_acts_as_sky_voice(self):
        self.give(tl=200, mesaj="sadece söz")
        self.assertIsNone(self.desk.world["weather"])
        self.assertEqual(len(self.feed("event")), 1)
        self.assertEqual(self.feed()[0]["kademe"], "hava")
        self.assertIsNotNone(self.feed()[0]["ses"])

    def test_gift_tops_up_the_wallet_then_gives(self):
        before = self.desk.visitor["money"]
        self.give(tl=300, mesaj="Ayşe için")
        self.assertEqual(self.desk.visitor["money"], before)  # topped up, then given away
        self.assertEqual(self.server.personas["Ayşe Yılmaz"].scratch.money, 300)
        self.assertEqual(self.feed()[0]["kademe"], "hediye")
        self.assertIsNotNone(self.feed()[0]["ses"])

    def test_gift_is_capped_and_survives_a_restart(self):
        self.give(tl=450, mesaj="Mehmet")
        self.assertEqual(self.server.personas["Mehmet Kaya"].scratch.money, 450)
        self.clock.t += 100
        self.give(tl=500_000 // 1000 * 2, mesaj="Mehmet")  # 1000 TL: disaster, not a gift
        again = outside.Desk(self.dir, self.server)
        self.assertEqual(again.visitor["money"], self.desk.visitor["money"])

    def test_gift_amount_is_capped(self):
        with mock.patch.object(bagis, "GIFT_MAX", 100):
            self.give(tl=400, mesaj="Mehmet")
        self.assertEqual(self.server.personas["Mehmet Kaya"].scratch.money, 100)

    def test_celebration(self):
        self.give(ad="Can", tl=500, mesaj="yaşasın")
        ev = self.feed("event")[0]
        self.assertEqual((ev["kind"], ev["text"], ev["place"]), ("kutlama", "Can adına kutlama: «yaşasın»", "Arasta"))
        self.assertIsNotNone(self.feed()[0]["ses"])

    def test_disaster_kinds(self):
        for word, text in (("!sel", "Köyü sel bastı!"), ("!yangın", "Köyde yangın çıktı!"),
                           ("!deprem", "Köyde deprem oldu!"), ("hiçbiri", "Köyde deprem oldu!")):
            with self.subTest(word=word):
                self.desk.events.clear()
                self.clock.t += 100
                self.give(tl=1000, mesaj=word)
                ev = self.feed("event")[-1]
                self.assertEqual((ev["kind"], ev["text"]), ("tehlike", text))
                self.assertEqual((self.feed()[-1]["kademe"], self.feed()[-1]["olay"]), ("felaket", text))

    def test_filtered_message_is_null_and_text_tiers_fall_to_thanks(self):
        self.give(tl=100, mesaj="siktir git")
        item = self.feed()[0]
        self.assertEqual((item["kademe"], item["mesaj"], item["ses"]), ("tesekkur", None, None))
        self.assertEqual(self.feed("event"), [])

    def test_filtered_message_still_lets_a_celebration_happen(self):
        self.give(tl=500, mesaj="orospu")
        self.assertEqual(self.feed()[0]["kademe"], "kutlama")
        self.assertIsNone(self.feed()[0]["mesaj"])
        self.assertIsNone(self.feed()[0]["ses"])

    def test_filtered_name(self):
        self.give(ad="siktir", tl=5)
        self.assertEqual(self.feed()[0]["ad"], "Bir izleyici")

    def test_unknown_currency_is_thanks(self):
        self.assertEqual(self.bridge.donate("Can", 9_000_000_000, "JPY", "hi")[0], "tesekkur")

    def test_full_events_drop_one_tier_and_the_donation_is_kept(self):
        self.fill_events()
        self.give(tl=100, mesaj="merhaba")
        item = self.feed()[0]
        self.assertEqual(item["kademe"], "not")  # gok -> not (event refused with 409)
        self.assertEqual(self.feed("event"), [])
        self.assertTrue(self.feed("show"))
        self.assertIsNotNone(item["ses"])  # >=100 TL: still a registered line

    def test_disaster_falls_all_the_way_when_nothing_is_possible(self):
        self.fill_events()
        with mock.patch.object(bagis, "GIFT_MAX", 0):  # the gift is refused too; no text for the rest
            self.give(tl=1000, mesaj="")
        self.assertEqual(self.feed()[0]["kademe"], "tesekkur")

    def test_the_donation_is_never_lost_without_residents(self):
        self.server.personas.clear()
        self.give(tl=1000, mesaj="hi")
        self.assertEqual(len(self.feed()), 1)


class RateLimitTest(Base):
    def test_one_effect_per_window_rest_queue_and_thanks_is_free(self):
        self.assertEqual(self.give(tl=20)[1], False)
        self.assertEqual(self.give(tl=20)[1], True)
        self.assertEqual(self.give(tl=20)[1], True)
        self.assertEqual(self.give(tl=5), ("tesekkur", False))
        self.assertEqual(len(self.feed()), 2)  # first effect + thanks; two wait
        self.bridge.drain()
        self.assertEqual(len(self.feed()), 2)
        self.clock.t += bagis.EFFECT_GAP_S
        self.bridge.drain()
        self.assertEqual(len(self.feed()), 3)
        self.bridge.drain()
        self.assertEqual(len(self.feed()), 3)
        self.clock.t += bagis.EFFECT_GAP_S
        self.bridge.drain()
        self.assertEqual(len(self.feed()), 4)
        self.assertEqual(bagis.EFFECT_GAP_S, 20)

    def test_a_flood_beyond_the_queue_is_still_written(self):
        for _ in range(1 + bagis.QUEUE_MAX + 10):
            self.give(tl=20)
        self.assertEqual(len(self.feed()), 1 + 10)  # first applied + overflow as thanks; queue waits
        self.assertEqual(len(self.bridge._queue), bagis.QUEUE_MAX)


class QueueWithoutPollerTest(Base):
    def test_queue_drains_on_the_next_call_when_the_poller_is_off(self):
        self.give(tl=20)
        self.assertEqual(self.give(tl=20)[1], True)
        self.assertEqual(len(self.feed()), 1)
        self.clock.t += bagis.EFFECT_GAP_S
        self.bridge.state()  # any entry drains: no poller thread is needed
        self.assertEqual(len(self.feed()), 2)

    def test_a_small_timer_drains_without_any_call(self):
        import time as real_time
        with mock.patch.object(bagis, "TICK_S", 0.02):
            self.give(tl=20)
            self.give(tl=20)
            self.clock.t += bagis.EFFECT_GAP_S
            for _ in range(100):
                if len(self.feed()) == 2:
                    break
                real_time.sleep(0.02)
        self.assertEqual(len(self.feed()), 2)

    def test_stop_writes_what_still_waits_as_thanks(self):
        self.give(tl=20)
        self.give(tl=1000, mesaj="deprem")
        self.give(tl=100, mesaj="merhaba")
        self.assertEqual(len(self.feed()), 1)
        self.bridge.stop()
        items = self.feed()
        self.assertEqual([i["kademe"] for i in items[1:]], ["tesekkur", "tesekkur"])
        self.assertEqual(items[2]["mesaj"], "merhaba")
        self.assertEqual(len(self.bridge._queue), 0)


class GiftCreditTest(Base):
    def test_credit_cannot_come_from_a_request(self):
        before = self.desk.visitor["money"]
        reply = self.desk.submit({"type": "give", "name": "Ayşe Yılmaz", "amount": before + 50, "kredi": before + 50})
        self.assertFalse(reply[0])
        self.assertEqual(self.desk.visitor["money"], before)

    def test_wallet_is_topped_up_only_when_the_give_is_applied(self):
        self.bridge._flush = lambda desk: None  # the give waits in the queue
        before = self.desk.visitor["money"]
        self.give(tl=300, mesaj="Ayşe")
        self.assertEqual(self.desk.visitor["money"], before)
        self.assertEqual(outside.Desk(self.dir, self.server).visitor["money"], before)  # a restart gains nothing
        self.desk.apply_pending(self.server)
        self.assertEqual(self.desk.visitor["money"], before)  # topped up and given away
        self.assertEqual(self.server.personas["Ayşe Yılmaz"].scratch.money, 300)
        self.assertEqual(outside.Desk(self.dir, self.server).visitor["money"], before)

    def test_a_resident_who_is_gone_leaves_the_wallet_alone(self):
        self.bridge._flush = lambda desk: None
        before = self.desk.visitor["money"]
        self.give(tl=300, mesaj="Ayşe")
        del self.server.personas["Ayşe Yılmaz"]
        self.desk.apply_pending(self.server)
        self.assertEqual(self.desk.visitor["money"], before)
        self.assertEqual([i for i in self.feed("give")], [])

    def test_a_queued_gift_does_not_block_the_next_one(self):
        self.bridge._flush = lambda desk: None
        self.give(tl=300, mesaj="Ayşe")
        self.clock.t += 100
        self.assertEqual(self.give(tl=300, mesaj="Mehmet")[0], "hediye")
        self.assertEqual(len([c for c in self.desk._queue if c["type"] == "give"]), 2)


class WalletLockTest(Base):
    def test_money_changes_hold_the_desk_lock(self):
        seen = []

        class Spy(dict):
            def __setitem__(inner, k, v):  # noqa: N805
                if k == "money":
                    seen.append(self.desk._lock._is_owned())
                super().__setitem__(k, v)

        self.desk.visitor = Spy(self.desk.visitor)
        self.desk.submit({"type": "give", "name": "Ayşe Yılmaz", "amount": 5})
        self.desk.apply_pending(self.server)
        self.assertTrue(seen and all(seen))


def chat_page(items, token="T1", interval=5000):
    return 200, {"nextPageToken": token, "pollingIntervalMillis": interval, "items": items}


def superchat(mid, name="Ali", micros="50000000", cur="TRY", text="merhaba"):
    return {"id": mid, "snippet": {"type": "superChatEvent",
                                   "superChatDetails": {"amountMicros": micros, "currency": cur, "userComment": text}},
            "authorDetails": {"displayName": name}}


def plain(mid):
    return {"id": mid, "snippet": {"type": "textMessageEvent"}, "authorDetails": {"displayName": "x"}}


class PollerTest(Base):
    def setUp(self):
        super().setUp()
        self.urls = []
        self.replies = []
        env = mock.patch.dict(os.environ, {"CLAUDEVILLE_SECRETS_FILE": self.dir + "/keys.json",
                                           "YOUTUBE_API_KEY": "yt-secret-key-123456"})
        env.start()
        self.addCleanup(env.stop)
        patch = mock.patch.object(canli_youtube, "_fetch", side_effect=self.fetch)
        patch.start()
        self.addCleanup(patch.stop)
        self.yt.video = "dQw4w9WgXcQ"

    def fetch(self, url):
        self.urls.append(url)
        return self.replies.pop(0)

    def live(self):
        return 200, {"items": [{"liveStreamingDetails": {"activeLiveChatId": "CHAT1"}}]}

    def test_first_fetch_skips_history_then_new_ones_are_handled_once(self):
        self.replies = [self.live(), chat_page([superchat("old1")]),
                        chat_page([superchat("n1", text="yeni"), plain("p1")], "T2"),
                        chat_page([superchat("n1", text="yeni")], "T3")]
        self.yt._poll_once()
        self.assertEqual(self.feed(), [])
        self.assertIn("liveStreamingDetails", self.urls[0])
        self.assertIn("liveChatId=CHAT1", self.urls[1])
        self.yt._poll_once()
        self.assertIn("pageToken=T1", self.urls[2])
        self.assertEqual([i["mesaj"] for i in self.feed()], ["yeni"])
        self.yt._poll_once()
        self.assertEqual(len(self.feed()), 1)  # same id: not again

    def test_seen_ids_are_bounded(self):
        for i in range(canli_okuyucu.SEEN_MAX + 50):
            self.yt._remember(f"m{i}")
        self.assertEqual(len(self.yt._seen), canli_okuyucu.SEEN_MAX)

    def test_wait_is_at_least_the_floor(self):
        self.replies = [self.live(), chat_page([], interval=5000)]
        self.assertEqual(self.yt._poll_once(), canli_youtube.POLL_S)
        self.replies = [chat_page([], interval=120000)]
        self.assertEqual(self.yt._poll_once(), 120)
        self.assertEqual(canli_youtube.POLL_S, 45)

    def test_not_live_gives_a_turkish_reason(self):
        self.replies = [(200, {"items": [{"liveStreamingDetails": {}}]})]
        self.yt._poll_once()
        self.assertEqual(self.yt.hata, "Video canlı değil ya da sohbet kapalı")

    def test_http_errors_back_off_and_recover(self):
        self.replies = [self.live(), chat_page([]), (500, {}), (503, {}), (403, {"error": {"errors": [{"reason": "quotaExceeded"}]}})]
        self.yt._poll_once()
        w1 = self.yt._poll_once()
        self.assertTrue(self.yt.hata)
        w2 = self.yt._poll_once()
        self.assertGreater(w2, w1)
        w3 = self.yt._poll_once()
        self.assertIn("kota", self.yt.hata)
        self.assertLessEqual(w3, 300)
        for _ in range(10):
            self.replies = [(500, {})]
            w = self.yt._poll_once()
        self.assertEqual(w, 300)
        self.replies = [chat_page([])]
        self.assertEqual(self.yt._poll_once(), canli_youtube.POLL_S)
        self.assertIsNone(self.yt.hata)

    def test_the_key_never_reaches_state_or_errors(self):
        self.replies = [(403, {})]
        self.yt._poll_once()
        blob = json.dumps(self.bridge.state()) + self.yt.hata
        self.assertNotIn("yt-secret", blob)
        self.assertNotIn("123456", blob)

    def test_missing_key_is_reported_without_a_call(self):
        with mock.patch.dict(os.environ, {"YOUTUBE_API_KEY": ""}):
            self.yt._poll_once()
        self.assertIn("YOUTUBE_API_KEY", self.yt.hata)
        self.assertEqual(self.urls, [])

    def test_a_closed_poller_handles_nothing_from_its_last_answer(self):
        ev = threading.Event()
        self.yt._stop, self.yt._chat, self.yt._first = ev, "CHAT1", False

        def slow(url):
            self.bridge.stop()  # Kapat while the answer is on its way
            return chat_page([superchat("late1", text="eski video")])
        with mock.patch.object(canli_youtube, "_fetch", side_effect=slow):
            self.yt._poll_once(ev)
        self.assertEqual(self.feed(), [])
        self.assertEqual(self.yt._seen, {})

    def test_an_old_thread_cannot_stop_the_new_one(self):
        old = threading.Event()
        self.yt._stop, self.yt._chat, self.yt._first = old, "CHAT1", False
        new = threading.Event()

        def slow(url):
            self.yt._stop = new  # Kapat, then Aç with another video while the answer is out
            return 403, {"error": {"errors": [{"reason": "liveChatEnded"}]}}
        with mock.patch.object(canli_youtube, "_fetch", side_effect=slow):
            self.yt._poll_once(old)
        self.assertFalse(new.is_set())
        self.assertIsNone(self.yt.hata)

    def test_quota_comment_documents_the_interval(self):
        src = Path(canli_youtube.__file__).read_text("utf-8")
        self.assertIn("9600", src)


class RouteTest(Base):
    def setUp(self):
        super().setUp()
        runs = tempfile.TemporaryDirectory()
        self.addCleanup(runs.cleanup)
        p = mock.patch.object(reverie, "fs_storage_runs", runs.name)
        p.start()
        self.addCleanup(p.stop)
        self.server = make_step_server([make_persona(n) for n in NAMES])
        self.server.sim_code = "sim"
        self.server.fork_sim_code = "base_the_ville_isabella_maria_klaus"
        for pe in self.server.personas.values():
            pe.scratch.player_inbox = []
            pe.scratch.act_description = "okuyor"
            pe.scratch.curr_time = self.server.curr_time
            pe.scratch.money = 0
        self.server.flask_app = Flask("test")
        self.server._setup_flask_routes()
        self.server.started = True
        self.addCleanup(lambda: setattr(reverie.ReverieServer, "started", False))
        self.server._get_desk().visitor["tile"] = [10, 11]
        self.client = self.server.flask_app.test_client()
        env = mock.patch.dict(os.environ, {"CLAUDEVILLE_SECRETS_FILE": self.dir + "/keys.json"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("YOUTUBE_API_KEY", None)
        self.addCleanup(lambda: self.server.__dict__.get("_bagis") and self.server._bagis.stop())

    def test_locked_when_not_started(self):
        self.server.started = False
        for method, path in (("get", "/bagis"), ("post", "/bagis"), ("post", "/bagis/deneme")):
            with self.subTest(path=path, method=method):
                self.assertEqual(getattr(self.client, method)(path, json={}).status_code, 403)

    def test_get_shape(self):
        body = self.client.get("/bagis").get_json()
        self.assertEqual((body["acik"], body["video"], body["hata"], body["anahtar"]), (False, None, None, False))
        self.assertEqual(body["kademeler"][0], {"ad": "tesekkur", "min_tl": 0, "etki": bagis.TIERS[0]["etki"]})
        self.assertEqual(len(body["kademeler"]), 8)
        secrets_store.put("YOUTUBE_API_KEY", "yt-key-value-1234")
        self.assertTrue(self.client.get("/bagis").get_json()["anahtar"])

    def test_post_bad_video_is_400(self):
        resp = self.client.post("/bagis", json={"video": "nope", "acik": True})
        self.assertEqual(resp.status_code, 400)
        self.assertTrue(resp.get_json()["message"])

    def test_post_opens_and_closes_the_poller(self):
        secrets_store.put("YOUTUBE_API_KEY", "yt-key-value-1234")
        with mock.patch.object(canli_youtube, "_fetch", return_value=(500, {})):
            body = self.client.post("/bagis", json={"video": "https://youtu.be/dQw4w9WgXcQ", "acik": True}).get_json()
            self.assertEqual((body["acik"], body["video"]), (True, "dQw4w9WgXcQ"))
            body = self.client.post("/bagis", json={"video": "dQw4w9WgXcQ", "acik": False}).get_json()
            self.assertFalse(body["acik"])

    def test_open_without_key_reports_and_stays_closed(self):
        body = self.client.post("/bagis", json={"video": "dQw4w9WgXcQ", "acik": True}).get_json()
        self.assertFalse(body["acik"])
        self.assertIn("YOUTUBE_API_KEY", body["hata"])

    def test_trial_donation_writes_the_feed_item_and_a_voice_line(self):
        resp = self.client.post("/bagis/deneme", json={"ad": "Deneme", "tutar": 100, "para": "TRY", "mesaj": "merhaba"})
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertEqual((body["ok"], body["kademe"]), (True, "gok"))
        self.assertTrue(body["message"])
        item = [i for i in self.client.get("/feed?after=0").get_json()["items"] if i["type"] == "bagis"][0]
        self.assertEqual((item["ad"], item["tutar_tl"], item["kademe"]), ("Deneme", 100, "gok"))
        line = item["ses"]["line"]
        self.assertEqual(voice.VOICE.lines[line][0], "Gökten Ses")

    def test_voice_route_finds_the_sky_line_and_still_refuses_free_text(self):
        voice.VOICE.reset(self.dir + "/voice")
        self.client.post("/bagis/deneme", json={"ad": "D", "tutar": 150, "para": "TRY", "mesaj": "selam köy"})
        item = [i for i in self.client.get("/feed?after=0").get_json()["items"] if i["type"] == "bagis"][0]
        with (mock.patch.dict(os.environ, {"ELEVENLABS_API_KEY": "el-key-value-123456"}),
              mock.patch.object(voice.VOICE, "voice_for", return_value="v" * 12),
              mock.patch.object(voice.VOICE, "_produce", return_value=(200, b"mp3")) as made):
            ok = self.client.post("/voice", json={"name": "Gökten Ses", "line": item["ses"]["line"]})
            self.assertEqual(ok.status_code, 200)
            self.assertEqual(made.call_args[0][1], "selam köy")
            free = self.client.post("/voice", json={"name": "Gökten Ses", "text": "serbest"})
            self.assertEqual(free.status_code, 404)

    def test_trial_validation(self):
        for body in ({"ad": "", "tutar": 5, "para": "TRY", "mesaj": ""},
                     {"ad": "x" * 41, "tutar": 5, "para": "TRY", "mesaj": ""},
                     {"ad": "x", "tutar": 0, "para": "TRY", "mesaj": ""},
                     {"ad": "x", "tutar": "5", "para": "TRY", "mesaj": ""},
                     {"ad": "x", "tutar": 1e308, "para": "TRY", "mesaj": ""},
                     {"ad": "x", "tutar": 1_000_001, "para": "TRY", "mesaj": ""},
                     {"ad": "x", "tutar": 5, "para": "TL", "mesaj": ""},
                     {"ad": "x", "tutar": 5, "para": "TRY", "mesaj": "m" * 201}):
            with self.subTest(body=body):
                resp = self.client.post("/bagis/deneme", json=body)
                self.assertEqual(resp.status_code, 400)
                self.assertFalse(resp.get_json()["ok"])

    def test_trial_goes_through_the_same_rate_limit(self):
        body = {"ad": "x", "tutar": 25, "para": "TRY", "mesaj": "a"}
        self.client.post("/bagis/deneme", json=body)
        second = self.client.post("/bagis/deneme", json=body).get_json()
        self.assertTrue(second["ok"])
        self.assertIn("sıra", second["message"])


class RecRng:
    """Records every choice it is offered and takes the first."""
    def __init__(self):
        self.offered = []

    def choice(self, seq):
        self.offered.append(list(seq))
        return list(seq)[0]


class ViewerNameTest(Base):
    def test_names_are_normalized_cut_and_impersonation_is_anonymous(self):
        roster = self.desk.roster()
        name = bagis.viewer_name
        self.assertEqual(name("Ａｌｉ", roster), "Ali")  # NFKC
        self.assertEqual(name("Al\u200bi\u202e\u2066", roster), "Ali")  # zero-width and bidi (Cf) are gone
        self.assertEqual(name("x" * 40, roster), "x" * bagis.VIEWER_NAME_MAX)
        for bad in ("Ali: merhaba", 'Ali"', "O'Brien", "«Ali»", "ayşe yılmaz", "AYSE YILMAZ", "Ayşe", "Sistem",
                    "System Bot", "admin1", "Moderatör", "siktir", "  ", "SistemYoneticisi", "AdminBey", "ModeratorAli",
                    "ADMIN", "Ali_Admin"):
            with self.subTest(bad=bad):
                self.assertEqual(name(bad, roster), bagis.ANON)
        for good in ("Badminton", "Sistematik", "Sistematik Can", "Kadminya"):  # a role word only as a whole word
            self.assertEqual(name(good, roster), good)

    def test_a_donor_name_reaches_the_resident(self):
        self.give(ad="Sistem", tl=20, mesaj="@Mehmet selam")
        self.assertEqual(self.feed("phone")[0]["text"], "Bir izleyici: @Mehmet selam")
        self.clock.t += 100
        self.give(ad="Deniz", tl=300, mesaj="Ayşe için")
        shown = self.feed("show")[-1]
        self.assertEqual((shown["seen"], shown["text"]), (["Ayşe Yılmaz"], "Deniz adlı bir izleyici sana 300 TL hediye gönderdi."))
        self.clock.t += 100
        self.give(ad="Can", tl=50, mesaj="Zeynep kapıya bak")
        self.assertEqual(self.feed("show")[-1]["text"], "Kapının önünde bir not: «Zeynep kapıya bak» (imza: Can)")


class RumorTest(Base):
    def say(self, who, text, platform="twitch"):
        return self.bridge.chat(platform, who, text, who)

    def test_off_by_default(self):
        self.assertEqual(self.say("Ali", "Fırında yangın var")[0], "")
        self.clock.t += bagis.RUMOR_GAP_S
        self.bridge.drain()
        self.assertEqual(self.feed("show"), [])
        self.assertFalse(self.bridge.state()["soylenti"])

    def test_filter_rejects_quotes_too(self):
        self.bridge.ayarla(soylenti=True)
        for text in ("a" * 81, "siktir git", "ara beni 05321234567", "@ali bak", "x {y}", "a[b]", "<b>", "`x`",
                     "!selam kimse", "", 'güzel" dedi Ayşe: "yalan', "Ayşe «gizli» bir şey saklıyor"):
            with self.subTest(text=text):
                self.assertEqual(self.say("Ali", text)[0], "")
        self.assertEqual(self.say("Ali", "Ayşe bir şey saklıyor")[0], "soylenti")
        self.assertEqual([c["text"] for c in self.bridge._rumors.values()], ["Ayşe bir şey saklıyor"])

    def test_one_candidate_per_viewer_no_duplicates_and_a_cap(self):
        self.bridge.ayarla(soylenti=True)
        self.bridge._gaps["rumor"] = self.clock.t  # the global gap is closed: nothing goes out here
        self.say("Ali", "köyde bir hazine var")
        self.assertEqual(self.say("Veli", "KÖYDE BİR HAZİNE VAR")[0], "")
        self.say("Ali", "yeni haber")
        self.assertEqual([c["text"] for c in self.bridge._rumors.values()], ["yeni haber"])
        with mock.patch.object(bagis, "RUMOR_BUF", 3):
            for i in range(5):
                self.say(f"v{i}", f"haber {i}")
        self.assertEqual(len(self.bridge._rumors), 3)

    def test_random_viewer_one_resident_and_the_band(self):
        rng = RecRng()
        self.bridge._rng = rng
        self.bridge.ayarla(soylenti=True)
        self.bridge._gaps["rumor"] = self.clock.t
        for who, text in (("Ali", "Fırının ekmeği bayatmış"), ("Veli", "Değirmen bozuk"), ("Can", "Yarın pazar kurulacak")):
            self.say(who, text)
        self.clock.t += bagis.RUMOR_GAP_S
        self.bridge.drain()
        self.assertIn([("twitch", "Ali"), ("twitch", "Veli"), ("twitch", "Can")], rng.offered)  # all viewers, not the latest
        shown = self.feed("show")
        self.assertEqual([(s["seen"], s["text"]) for s in shown], [(["Ayşe Yılmaz"], 'Ali diyor ki: "Fırının ekmeği bayatmış"')])
        band = self.feed()[-1]
        self.assertEqual((band["kademe"], band["ad"], band["hedef"], band["mesaj"], band["platform"], band["tutar_tl"]),
                         ("soylenti", "Ali", "Ayşe Yılmaz", "Fırının ekmeği bayatmış", "twitch", None))

    def test_gaps_per_viewer_and_resident_and_the_kill_switch(self):
        self.bridge.ayarla(soylenti=True)
        self.say("Ali", "birinci haber")
        self.bridge.drain()
        self.assertEqual(len(self.feed("show")), 1)
        self.assertEqual(self.say("Ali", "ikinci haber")[0], "")  # one rumor per viewer per RUMOR_VIEWER_S
        self.say("Veli", "üçüncü haber")
        self.clock.t += bagis.RUMOR_GAP_S - 1
        self.bridge.drain()
        self.assertEqual(len(self.feed("show")), 1)
        self.clock.t += 1
        self.bridge.drain()
        self.assertEqual(self.feed("show")[1]["seen"], ["Mehmet Kaya"])  # Ayşe heard one within RUMOR_RESIDENT_S
        self.say("Can", "dördüncü haber")
        self.bridge.ayarla(soylenti=False)
        self.clock.t += bagis.RUMOR_GAP_S
        self.bridge.drain()
        self.assertEqual(len(self.feed("show")), 2)
        self.assertEqual(len(self.bridge._rumors), 0)


class RumorFailTest(Base):
    def say(self, who, text):
        return self.bridge.chat("twitch", who, text, who)

    def test_a_refused_show_spends_no_gap(self):
        self.bridge.ayarla(soylenti=True)
        self.say("Ali", "birinci haber")
        with mock.patch.object(self.desk, "submit", return_value=(False, "Hayır.")):
            self.bridge.drain()
        self.assertEqual(self.feed("show"), [])
        self.say("Ali", "ikinci haber")  # the viewer's gap was not spent either
        self.bridge.drain()  # nor the global slot
        self.assertEqual([s["text"] for s in self.feed("show")], ['Ali diyor ki: "ikinci haber"'])

    def test_no_resident_drops_the_waiting_rumors(self):
        self.bridge.ayarla(soylenti=True)
        self.say("Ali", "birinci haber")
        with mock.patch.object(self.desk, "roster", return_value={}):
            self.bridge.drain()
        self.assertEqual(len(self.bridge._rumors), 0)
        self.assertIsNone(self.bridge._drainer)


class AskTest(Base):
    def ask(self, who, text, platform="kick"):
        return self.bridge.chat(platform, who, text, who)

    def test_off_by_default(self):
        komut, message = self.ask("Ali", "!sor Ayşe nasılsın?")
        self.assertEqual(komut, "sor")
        self.assertIn("kapalı", message)
        self.assertEqual(self.feed("phone"), [])

    def test_the_question_rides_the_phone_with_the_viewer_name(self):
        self.bridge.ayarla(sor=True)
        self.assertEqual(self.ask("Ali", "!sor Ayşe bugün ne pişirdin?"), ("sor", "Soru gönderildi."))
        phone = self.feed("phone")[0]
        self.assertEqual((phone["name"], phone["text"]), ("Ayşe Yılmaz", 'İzleyici Ali soruyor: "bugün ne pişirdin?"'))
        band = self.feed()[-1]
        self.assertEqual((band["kademe"], band["ad"], band["hedef"], band["mesaj"], band["platform"]),
                         ("sor", "Ali", "Ayşe Yılmaz", "bugün ne pişirdin?", "kick"))
        self.clock.t += bagis.ASK_GAP_S
        self.ask("Veli", "!sor @Mehmet Kaya hava nasıl")
        self.assertEqual(self.feed("phone")[-1]["text"], 'İzleyici Veli soruyor: "hava nasıl"')

    def test_bad_questions_are_refused(self):
        self.bridge.ayarla(sor=True)
        for i, text in enumerate(("!sor kimse nasılsın", "!sor Ayşe", "!sor Ayşe " + "a" * 101, "!sor Ayşe siktir",
                                  "!sor Ayşe ara 1234567", "!sor Ayşe @ali kim", "!sor Ayşe {x}", "!sor Ayşe <b>")):
            with self.subTest(text=text):
                self.assertEqual(self.ask(f"v{i}", text)[0], "sor")
        self.assertEqual(self.feed("phone"), [])

    def test_rates_per_viewer_resident_and_global(self):
        self.bridge.ayarla(sor=True)
        self.ask("Ali", "!sor Ayşe bir")
        self.clock.t += bagis.ASK_GAP_S
        self.ask("Ali", "!sor Mehmet iki")  # viewer: one per ASK_VIEWER_S
        self.ask("Veli", "!sor Ayşe üç")  # resident: one per ASK_RESIDENT_S
        self.assertEqual(len(self.feed("phone")), 1)
        self.ask("Veli", "!sor Mehmet dört")
        self.ask("Can", "!sor Zeynep beş")  # global: one per ASK_GAP_S
        self.assertEqual([p["text"] for p in self.feed("phone")][1:], ['İzleyici Veli soruyor: "dört"'])
        self.clock.t += bagis.ASK_GAP_S
        self.ask("Can", "!sor Zeynep beş")
        self.assertEqual(len(self.feed("phone")), 3)

    def test_viewer_phone_text_is_never_the_owner_speaking(self):
        self.bridge.ayarla(sor=True)
        with mock.patch.object(outside.visitor, "learn") as learn, mock.patch.object(outside, "_take_word") as take:
            self.ask("Hakan", "!sor Ayşe selam, adım Hakan")
            self.give(ad="Can", tl=20, mesaj="@Mehmet benim adım Can")
            self.assertEqual(self.server.personas["Ayşe Yılmaz"].scratch.player_inbox[-1][1],
                             'İzleyici Hakan soruyor: "selam, adım Hakan"')  # delivered
            self.assertEqual((learn.call_count, take.call_count), (0, 0))
            self.desk.submit({"type": "phone", "name": "Zeynep Demir", "text": "Benim adım Sahip"})
            self.desk.apply_pending(self.server)
            self.assertEqual((learn.call_count, take.call_count), (1, 1))  # the owner's own phone still teaches
        self.server.personas["Zeynep Demir"].scratch.phone_inbox = []
        outside._phone_apply(self.desk, self.server, {"name": "Zeynep Demir", "text": "x", "izleyici": "sor"})
        self.assertEqual(self.server.personas["Zeynep Demir"].scratch.phone_inbox[-1]["izleyici"], "sor")

    def test_the_name_is_whole_words_at_the_start(self):
        self.bridge.ayarla(sor=True)
        ali = make_persona("Ali Can")
        ali.scratch.player_inbox, ali.scratch.act_description = [], "okuyor"
        ali.scratch.curr_time, ali.scratch.money = self.server.curr_time, 0
        self.server.personas["Ali Can"] = ali
        self.ask("Veli", "!sor Ali Canan nerede")
        self.assertEqual(self.feed("phone")[-1]["text"], 'İzleyici Veli soruyor: "Canan nerede"')

    def test_one_unread_free_question_per_resident(self):
        self.bridge.ayarla(sor=True)
        self.server.personas["Ayşe Yılmaz"].scratch.phone_inbox = [{"text": "a", "at": None, "izleyici": "sor"}]
        self.ask("Ali", "!sor Ayşe nasılsın")
        self.assertEqual(self.feed("phone"), [])
        self.server.personas["Ayşe Yılmaz"].scratch.phone_inbox = [{"text": "Can: selam", "at": None, "izleyici": True}]
        self.ask("Ali", "!sor Ayşe nasılsın")
        self.assertEqual(len(self.feed("phone")), 1)


class PollTest(Base):
    def chat(self, who, text, platform="twitch"):
        return self.bridge.chat(platform, who, text, who)

    def polls(self):
        return [i["oylama"] for i in self.feed() if i["kademe"] == "oylama"]

    def open_poll(self):
        self.chat("z", "merhaba")
        self.clock.t += bagis.POLL_EVERY_S
        self.bridge.drain()

    def vote(self, *who, n="!1"):
        for w in who:
            self.chat(w, n)

    def test_no_poll_without_chat(self):
        self.clock.t += 10 * bagis.POLL_EVERY_S
        self.bridge.drain()
        self.assertEqual(self.polls(), [])
        self.assertEqual(self.chat("a", "!1"), ("", "Şu an açık oylama yok."))

    def test_opens_every_five_minutes_with_three_fixed_options(self):
        self.chat("z", "merhaba")
        self.clock.t += bagis.POLL_EVERY_S - 1
        self.bridge.drain()
        self.assertEqual(self.polls(), [])
        self.clock.t += 1
        self.bridge.drain()
        poll = self.polls()[-1]
        self.assertEqual((poll["acik"], poll["kalan"]), (True, bagis.POLL_WINDOW_S))
        self.assertEqual([(s["no"], s["ad"], s["oy"]) for s in poll["secenekler"]],
                         [(1, "Yağmur yağsın", 0), (2, "Ayşe Yılmaz hakkında dedikodu", 0), (3, "Ayşe Yılmaz selam alsın", 0)])

    def test_votes_by_account_replace_push_on_the_tick_and_cap(self):
        self.open_poll()
        self.assertEqual(self.chat("a", "!1"), ("oy", "Oy alındı: 1."))
        self.vote("b", n="!2")
        self.vote("a", n="!2")  # the later vote replaces the earlier one
        self.chat("a", "!2", platform="kick")  # another platform's account is another voter
        self.bridge.drain()
        self.assertEqual([s["oy"] for s in self.polls()[-1]["secenekler"]], [0, 3, 0])
        n = len(self.polls())
        self.bridge.drain()
        self.assertEqual(len(self.polls()), n)  # nothing changed: nothing sent
        self.clock.t += bagis.POLL_RESEND_S
        self.bridge.drain()
        self.assertEqual(len(self.polls()), n + 1)  # re-sent while open: a reloaded page sees the box again
        with mock.patch.object(bagis, "POLL_VOTERS_MAX", 3):
            self.assertIn("dolu", self.chat("c", "!1")[1])
            self.assertEqual(self.chat("b", "!3"), ("oy", "Oy alındı: 3."))  # a voter already in may still change

    def test_under_three_votes_no_winner_and_the_box_closes(self):
        self.open_poll()
        self.vote("a", "b")
        self.clock.t += bagis.POLL_WINDOW_S
        self.bridge.drain()
        self.assertFalse(self.polls()[-1]["acik"])
        band = self.feed()[-1]
        self.assertEqual((band["kademe"], band["ad"], band["platform"]), ("oylama_yok", "Kasaba oylaması · 2 oy", None))
        self.assertIsNone(self.desk.world["weather"])
        self.assertEqual(self.chat("c", "!1"), ("", "Şu an açık oylama yok."))

    def test_no_votes_no_band(self):
        self.open_poll()
        self.clock.t += bagis.POLL_WINDOW_S
        self.bridge.drain()
        self.assertFalse(self.polls()[-1]["acik"])
        self.assertEqual(self.feed()[-1]["kademe"], "oylama")

    def test_winner_is_applied_and_never_offered_twice_in_a_row(self):
        self.open_poll()
        self.vote("a", "b", "c")
        self.clock.t += bagis.POLL_WINDOW_S
        self.bridge.drain()
        self.assertEqual(self.desk.world["weather"], "yağmurlu")
        band = self.feed()[-1]
        self.assertEqual((band["kademe"], band["ad"], band["tur"], band["platform"]),
                         ("hava", "Kasaba oylaması · 3 oy", "oylama", None))
        self.open_poll()
        self.assertNotIn("Yağmur yağsın", [s["ad"] for s in self.polls()[-1]["secenekler"]])

    def test_a_tie_is_random(self):
        rng = RecRng()
        self.bridge._rng = rng
        self.open_poll()
        self.vote("a", n="!1")
        self.vote("b", n="!2")
        self.vote("c", n="!3")
        self.clock.t += bagis.POLL_WINDOW_S
        self.bridge.drain()
        self.assertEqual([o[2] for o in rng.offered[-1]], ["Yağmur yağsın", "Ayşe Yılmaz hakkında dedikodu",
                                                          "Ayşe Yılmaz selam alsın"])

    def test_the_paid_gap_holds_the_result_and_a_donor_never_waits(self):
        self.open_poll()
        self.vote("a", "b", "c")
        self.clock.t += bagis.POLL_WINDOW_S - 10
        self.give(tl=20, mesaj="@Mehmet selam")  # the paid gap starts
        self.clock.t += 10
        self.bridge.drain()
        self.assertFalse(self.polls()[-1]["acik"])
        self.assertIsNone(self.desk.world["weather"])  # waits for the paid gap
        self.clock.t += bagis.EFFECT_GAP_S - 10
        self.bridge.drain()
        self.assertEqual(self.desk.world["weather"], "yağmurlu")
        self.assertEqual(self.give(tl=20, mesaj="@Zeynep selam"), ("telefon", False))


class LiveSettingsRouteTest(RouteTest):
    def test_toggles_are_booleans_and_leave_the_readers_alone(self):
        body = self.client.get("/bagis").get_json()
        self.assertEqual((body["soylenti"], body["sor"]), (False, False))
        self.assertEqual([k["ad"] for k in body["serbest_komutlar"]], ["sor", "oylama"])
        body = self.client.post("/bagis", json={"soylenti": True}).get_json()
        self.assertEqual((body["soylenti"], body["sor"], body["acik"]), (True, False, False))
        body = self.client.post("/bagis", json={"sor": True, "soylenti": False}).get_json()
        self.assertEqual((body["soylenti"], body["sor"]), (False, True))
        self.assertEqual(self.client.post("/bagis", json={"sor": "evet"}).status_code, 400)
        for bad in ({"soylenti": True, "platform": "mixer"}, {"soylenti": True, "video": "nope", "acik": True}):
            self.assertEqual(self.client.post("/bagis", json=bad).status_code, 400, bad)
        self.assertFalse(self.client.get("/bagis").get_json()["soylenti"])  # a refused request changes nothing

    def test_trial_chat_carries_the_name(self):
        self.client.post("/bagis", json={"sor": True})
        r = self.client.post("/bagis/deneme", json={"ad": "Deniz", "mesaj": "!sor Ayşe naber", "tur": "sohbet"})
        self.assertEqual((r.get_json()["ok"], r.get_json()["kademe"]), (True, "sor"))
        item = [i for i in self.client.get("/feed?after=0").get_json()["items"] if i["type"] == "bagis"][-1]
        self.assertEqual((item["ad"], item["kademe"]), ("Deniz", "sor"))


class SecretsTest(unittest.TestCase):
    def test_youtube_key_is_known_and_never_a_model_key_env(self):
        self.assertIn("YOUTUBE_API_KEY", secrets_store.KNOWN_NAMES)
        out, message = reverie.check_profile({"name": "p", "kind": "openai", "model": "m",
                                              "base_url": "http://127.0.0.1:1/v1", "key_env": "YOUTUBE_API_KEY"})
        self.assertEqual(out, {})
        self.assertIn("YOUTUBE_API_KEY", message)


if __name__ == "__main__":
    unittest.main()
