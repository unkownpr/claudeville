"""TikTok LIVE reader (unofficial): the TikTokLive library, on its own thread and asyncio loop.

TikTok has no public LIVE API. TikTokLive (pinned in the Dockerfile) reads a live room like the web page
does; it asks a third-party signing server (Euler Stream) for each connection, which sees the streamer's
name and this machine's address. No TikTok login, cookie or proxy is ever given to it. The library is
imported only when the page opens the reader, so tests and a closed reader never load it.
"""

import asyncio
import re

import kur
from canli_okuyucu import Baglanti, Durdu, slug

NAME_RE = re.compile(r"[a-z0-9_.]{2,24}")
DIAMOND_USD = 0.005  # what TikTok pays the streamer per diamond (the library's own gift value uses it too)
REPEAT_MAX = 10_000


def parse_channel(text):
    """A TikTok user name from `name`, `@name` or a tiktok.com/@name/live link; else None."""
    name = slug(text, r"tiktok\.com", "@")
    return name if name and NAME_RE.fullmatch(name) and not name.endswith(".") else None


def gift_tl(diamonds, repeat, streaking):
    """TL of a gift, counted once: at the end of a streak (with its repeat count), never mid-streak; else None."""
    if streaking or not isinstance(diamonds, int) or diamonds <= 0:
        return None
    repeat = repeat if isinstance(repeat, int) and 1 <= repeat <= REPEAT_MAX else 1
    return kur.tl(diamonds * repeat * DIAMOND_USD, "USD")


def _event(e, tur, tutar_tl, mesaj):
    user = e.user
    ad = user and user.nickname
    return {"platform": "tiktok", "ad": ad, "kimlik": str((user and user.id) or ad or ""),
            "id": e.common and e.common.msg_id, "tur": tur, "tutar_tl": tutar_tl, "mesaj": mesaj}


class TikTok(Baglanti):
    def _session(self, stop):
        try:
            from TikTokLive import TikTokLiveClient
            from TikTokLive.client.errors import UserNotFoundError, UserOfflineError
            from TikTokLive.events import CommentEvent, ConnectEvent, GiftEvent
        except ImportError:
            raise Durdu("TikTokLive kurulu değil; imajı yeniden kur (docker compose build).") from None
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)  # the client takes the thread's loop
        client = TikTokLiveClient(unique_id="@" + self.kanal)
        joined = False

        @client.on(ConnectEvent)
        async def _joined(_):
            nonlocal joined
            joined = True
            self._set(stop, None, True)

        @client.on(CommentEvent)
        async def _comment(e):
            self._give(stop, _event(e, "sohbet", None, e.content))

        @client.on(GiftEvent)
        async def _gift(e):
            tl = gift_tl(e.gift and e.gift.diamond_count, e.repeat_count, e.streaking)
            if tl is not None:
                self._give(stop, _event(e, "hediye", tl, ""))

        async def main():
            task = asyncio.ensure_future(client.connect())
            while not stop.is_set() and not task.done():
                await asyncio.wait({task}, timeout=1)
                self._drain()
            if not task.done():
                try:
                    await client.disconnect()
                finally:
                    task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

        try:
            loop.run_until_complete(main())
        except UserOfflineError:
            raise Durdu("TikTok yayını şu an canlı değil; yeniden denenecek.") from None
        except UserNotFoundError:
            raise Durdu("TikTok kullanıcısı bulunamadı.") from None
        finally:
            loop.close()
        return joined
