"""The owner's way into the town: one command queue and one persistent feed.

Everything the owner does from the page (say, later give/order/event) goes through
Desk.submit. A command is applied under the reverie step lock: at once when no step
runs, else at the start of the next step. The feed is <run>/feed.jsonl, append-only,
one JSON object per line: {"n": int, "t": sim_time_iso, "type": ..., ...}.
"""

import logging
import datetime
import json
import os
import threading
import traceback
import unicodedata
import zlib

import props
from path_finder import PathFinder
from persona import almanac, belief, dayflow, emotions, health, heart, money, needs, places, spread, visitor
from persona.turkce import dative, fold, locative
from utils import collision_block_id

SAY_MAX = 200  # characters; longer text is refused, never cut
INBOX_MAX = 2  # waiting visitor lines per resident (scratch.player_inbox)
PHONE_MAX = 2  # unread phone messages per resident (scratch.phone_inbox), as many as are shown
PHONE_BUSY_MIN = 30  # sim minutes a message waits for a resident on shift before it is read

FEED_FILE = "feed.jsonl"
START_MONEY = 1000  # TL the owner carries per run
EVENT_MAX = 200  # characters of an event text
EVENTS_OPEN_MAX = 2
SHOW_MIN = 3  # characters of a shown thing (WP28)
SHOW_MAX = 200
SHOW_NAMES_MAX = 6
SIGHTS_MAX = 3  # waiting sightings per resident (scratch.sightings); the oldest drops
DUE_SPREAD = 10  # sim minutes: residents notice a new event 0..N minutes after it starts
WORLD_MAX = 200  # the owner's walls and things on the map together
PROP_MAX = 60  # characters of a thing's name
WEATHER_NEWS_MIN = 120  # sim minutes a weather change stays town news
NOTICE_R = 5  # tiles: a resident this near a new wall or thing notices it (once)
EVAC_NEAR = 12  # tiles: a "tehlike" event at a place sends the buildings this near out too
ITEMS = {"meal": "yemek", "snack": "atıştırmalık", "drink": "içecek", "purchase": "alışveriş"}


def _read_items(path):
    items = []
    try:
        with open(path, encoding="utf-8") as f:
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


def feed_last(run_dir):
    """The newest feed number in <run_dir>/feed.jsonl (0 when there is none)."""
    return max((i["n"] for i in _read_items(os.path.join(str(run_dir), FEED_FILE))), default=0)


def trim_feed(run_dir, n):
    """Cut the feed back to items up to <n> (the length a full save recorded); the file
    is rewritten atomically. None (a save from before the field) leaves it alone."""
    if not isinstance(n, int) or isinstance(n, bool):
        return
    path = os.path.join(str(run_dir), FEED_FILE)
    items = _read_items(path)
    if not os.path.exists(path) or all(i["n"] <= n for i in items):
        return
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for item in items:
            if item["n"] <= n:
                f.write(json.dumps(item, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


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
    if not 1 <= len(text) <= SAY_MAX or any(unicodedata.category(c) == "Cc" for c in text):
        return Reply(False, f"Mesaj 1-{SAY_MAX} karakter olmalı, satır sonu ya da kontrol karakteri içermemeli.")
    waiting = len(desk.inbox(name)) + len(desk.heard(name)) + desk.queued("say", name)
    if waiting >= INBOX_MAX:
        return Reply(False, f"{name} henüz önceki mesajlarını yanıtlamadı; biraz bekle.", 409)
    if _body(desk) is None:
        return Reply(False, "Kasabada değilsin; seni duymaz. Kasabaya gir ya da Telefon'dan yaz.")
    if name not in _near(desk.reverie, desk):
        return Reply(False, f"{name} uzakta; seni duymaz. Yanına yürü ya da Telefon'dan yaz.")
    return Reply(True, "Yanındasın: yüz yüze söyledin.")


def _take_word(persona, reverie, text):
    """What the owner says is hearsay for the one addressed, about the residents it names or,
    naming nobody, about the listener (WP23, WP27)."""
    try:
        belief.visitor_word(persona, text, reverie.personas, lambda: belief.certainty_from_trust(
            (emotions.relation(persona, belief.VISITOR) or {}).get("trust")))
    except Exception:  # noqa: BLE001 - belief bookkeeping must never stop the line or the feed
        logging.getLogger(__name__).exception("visitor word not taken as a belief")


def _say_apply(desk, reverie, cmd):
    """A spoken line, face to face: heard only while the owner's body stands near (HEAR_R).
    One who walked off since the check does not hear it (the page is told, say_unheard).
    Lines of another channel still waiting keep this one for the next step."""
    name, text = cmd["name"], cmd["text"].strip()
    persona = reverie.personas.get(name)
    if persona is None:
        return
    if name not in _near(reverie, desk):
        desk.feed_add({"type": "say_unheard", "name": name, "text": text})
        return
    s = persona.scratch
    channel = visitor.BODY
    inbox = s.player_inbox
    waiting = inbox or desk.heard(name)
    if len(inbox) + len(desk.heard(name)) >= INBOX_MAX or (waiting and visitor.channel(s) != channel):
        desk.requeue(cmd)  # accepted with a 200: kept for the next step, never dropped
        return
    _leave_previous(desk, reverie, name)
    if needs.is_asleep(s):
        _woken_by_talk(reverie, persona)
    s.player_channel = channel
    inbox.append([desk.visitor["name"], text])
    visitor.learn(s, text)
    _take_word(persona, reverie, text)
    now = getattr(s, "curr_time", None) or reverie.curr_time
    _overheard(desk, reverie, name, text, now)
    desk.feed_add({"type": "say", "name": name, "text": text, "channel": channel})


def _woken_by_talk(reverie, persona):
    """A stranger talking at the bedside wakes the sleeper: the action is waking up, and the
    answer's situation says so (visitor.situation). Run 2: Zehra, "yatakta uyuyor", answered
    "Uyuyordum, ancak bir soruya cevap vermek için uyanıyorum." No model call."""
    s = persona.scratch
    tile = (getattr(reverie, "personas_tile", None) or {}).get(persona.name)
    try:
        address = reverie.maze.place_address(tuple(tile))
    except (IndexError, KeyError, TypeError, AttributeError):
        address = s.act_address
    s.add_new_action(address, 2, "uyandırıldı, gözlerini ovuşturuyor", "😳",
                     (persona.name, "is", "waking"), None, None, None, None, None, None,
                     (None, None, None))
    s.woken_by_talk = True


def _overheard(desk, reverie, name, text, now):
    """A line said face to face is heard by the others standing near too (a sighting each)."""
    first = name.split()[0]
    for other in _near(reverie, desk):
        persona = reverie.personas.get(other)
        if other == name or persona is None or needs.is_asleep(persona.scratch):
            continue
        _sight(persona.scratch, f"Tanımadığın bir yabancı {dative(first)} şöyle dedi: "
               f"{visitor.plain(text)}", now, _sector_now(reverie, persona))


def _leave_previous(desk, reverie, name):
    """The owner turned from a resident they stood by to another one: the one left behind
    gives up the lines still waiting (WP08: one thought each), the inbox is emptied and the
    page sees "(cevap vermedi)" for them. A phone message and an unseen voice stay: run 3
    (2026-12-07) one voice line to Cemal and Hasan at once lost Cemal's without a trace."""
    before, desk.last_talk = desk.last_talk, name
    previous = reverie.personas.get(before) if before and before != name else None
    if previous is None or visitor.channel(previous.scratch) != visitor.BODY:
        return
    lines, previous.scratch.player_inbox = list(previous.scratch.player_inbox), []
    previous.scratch.player_tries = 0
    for _, line in lines:
        previous.note_visitor_unanswered(line)
    if lines:
        desk.feed_add({"type": "reply", "name": before, "text": visitor.NO_REPLY,
                       "channel": visitor.BODY})


# -- give / order ------------------------------------------------------------
def _amount(cmd):
    amount = cmd.get("amount")
    return amount if isinstance(amount, int) and not isinstance(amount, bool) else None


class Credit(int):
    """The wallet top-up a donation's give carries (bagis.py). A request body cannot build one."""


def _credit(cmd):
    """The top-up a give carries: 0 when none; None when the field is there but is not a real Credit."""
    if "kredi" not in cmd:
        return 0
    k, amount = cmd["kredi"], _amount(cmd)
    return k if type(k) is Credit and amount is not None and 0 <= k <= amount else None


def _give_check(desk, cmd):
    if cmd.get("name") not in desk.roster():
        return Reply(False, "Böyle bir sakin yok.")
    amount = _amount(cmd)
    if amount is None or amount < 1:
        return Reply(False, "Miktar 1 TL ya da daha fazla, tam sayı olmalı.")
    kredi = _credit(cmd)
    if kredi is None:
        return Reply(False, "Bilinmeyen alan: kredi.")
    if amount - kredi > desk.spendable():
        return Reply(False, f"Yeterli paran yok ({desk.spendable()} TL kaldı).", 409)
    return Reply(True, "Para verildi.")


def _give_apply(desk, reverie, cmd):
    name, amount = cmd["name"], cmd["amount"]
    persona = reverie.personas.get(name)
    kredi = _credit(cmd) or 0  # a donation's top-up lands now, with the give, never before
    if persona is None:
        return
    with desk._lock:
        if amount > desk.visitor["money"] + kredi:
            return
        desk.visitor["money"] += kredi - amount
    persona.scratch.money += amount
    now = persona.scratch.curr_time
    text = f"Tanımadığım biri bana {amount} TL verdi"
    persona.a_mem.add_thought(now, now + datetime.timedelta(days=30), name,
                              "thought", text[:50], text, {"thought", "visitor"}, 4, text, None)
    desk.feed_add({"type": "give", "name": name, "amount": amount, **({"kredi": int(kredi)} if kredi else {})})
    try:
        heart.seed_gift(persona, amount)  # good news; a feeling must never undo the give
    except (AttributeError, TypeError, ValueError):
        pass


def _sector(place):
    """The registry's own name of a counter/table place, or None."""
    if not isinstance(place, str):
        return None
    name = next((n for n in places.active().sectors if fold(n) == fold(place)), None)
    return name if name and places.active().service(name) in ("counter", "table") else None


def _price(place, item):
    price = places.active().price(place, item)
    return money.PRICES[item] if price is None else price


def till_owner(place):
    """Who is paid at this place: the counter's till owner, else the resident who owns it."""
    for table in (money.TILLS, money.OWNERS):
        owner = next((o for n, o in table.items() if fold(n) == fold(place)), None)
        if owner:
            return owner
    return None


def _order_check(desk, cmd):
    place, item = _sector(cmd.get("place")), cmd.get("item")
    if place is None:
        return Reply(False, "Orada sipariş verilemez.")
    if till_owner(place) is None:
        return Reply(False, "Bu mekânın sahibi yok; sipariş verilemez.")
    if item not in ITEMS:
        return Reply(False, "Sipariş türü yemek, atıştırmalık, içecek ya da alışveriş olmalı.")
    now = getattr(desk.reverie, "curr_time", None)
    if money.shop_open(places.active().town, place, now, True) is False:  # a shut place sells nothing
        return Reply(False, f"{place} şu an kapalı ({money.shop_closed_note(place, now) or 'çalışma saati dışı'}); "
                            "sipariş verilemez.", 409)
    price = _price(place, item)
    if price < 1:
        return Reply(False, "Bu ücretsiz; sipariş gerekmez.")
    if price > desk.spendable():
        return Reply(False, f"Yeterli paran yok ({desk.spendable()} TL kaldı).", 409)
    return Reply(True, "Sipariş verildi.")


def _order_apply(desk, reverie, cmd):
    place, item = _sector(cmd["place"]), cmd["item"]
    price = _price(place, item)
    with desk._lock:
        if price > desk.visitor["money"]:
            return
        desk.visitor["money"] -= price
    owner = till_owner(place)
    if owner:
        money._pending_income.setdefault(owner, []).append((desk.visitor["name"], price, place))
        boss = reverie.personas.get(owner)
        if boss is not None and place in (getattr(boss.scratch, "act_address", None) or ""):
            boss._notes = (getattr(boss, "_notes", None) or []) + [
                f"Ziyaretçi {ITEMS[item]} sipariş verdi ({price} TL)."]
    desk.feed_add({"type": "order", "place": place, "item": item, "price": price, "owner": owner})


# -- town events -------------------------------------------------------------
def _hhmm(text):
    try:
        if len(text) != 5 or text[2] != ":":
            return None
        return datetime.time(int(text[:2]), int(text[3:]))
    except (TypeError, ValueError):
        return None


def _event_start(created, at):
    """When an event starts: today at <at>, but never before it was announced."""
    start = datetime.datetime.combine(created.date(), _hhmm(at))
    return max(start, created)


def _event_check(desk, cmd):
    text = cmd.get("text")
    text = text.strip() if isinstance(text, str) else ""
    if not 1 <= len(text) <= EVENT_MAX:
        return Reply(False, f"Olay metni 1-{EVENT_MAX} karakter olmalı.")
    place, at = cmd.get("place"), cmd.get("at")
    if place is not None and _event_place(place) is None:
        return Reply(False, "Böyle bir yer yok.")
    if at is not None and (not isinstance(at, str) or _hhmm(at) is None):
        return Reply(False, "Saat SS:DD biçiminde olmalı.")
    if cmd.get("kind") is not None and cmd["kind"] not in spread.KINDS:
        return Reply(False, "Olay türü: " + ", ".join(spread.KINDS) + ".")
    if len(desk.events) + desk.queued("event") >= EVENTS_OPEN_MAX:
        return Reply(False, f"En çok {EVENTS_OPEN_MAX} açık olay olabilir; birini iptal et.", 409)
    return Reply(True, "Olay duyuruldu.")


def _event_place(place):
    if not isinstance(place, str) or not place.strip():
        return None
    sectors = places.active().sectors
    if not sectors:
        return place.strip()[:60]
    return next((n for n in sectors if fold(n) == fold(place)), None)


def _event_apply(desk, reverie, cmd):
    if len(desk.events) >= EVENTS_OPEN_MAX:
        return
    now = reverie.curr_time
    at = cmd.get("at") or now.strftime("%H:%M")
    place = _event_place(cmd.get("place")) if cmd.get("place") is not None else None
    event = {"id": desk.next_event_id(), "text": cmd["text"].strip(), "place": place, "at": at}
    if cmd.get("kind") is not None:
        event["kind"] = cmd["kind"]
    item = desk.feed_add({"type": "event", **event})
    start = _event_start(now, at)
    desk.events.append({**event, "start": start, "woken": False, "notice": now < start})
    return item


def _cancel_check(desk, cmd):
    found = any(e["id"] == cmd.get("id") for e in desk.events)
    if not found or isinstance(cmd.get("id"), bool):
        return Reply(False, "Böyle bir açık olay yok.")
    return Reply(True, "Olay iptal edildi.")


def _cancel_apply(desk, reverie, cmd):
    gone = next((e for e in desk.events if e["id"] == cmd["id"]), None)
    if gone is not None:
        desk.events[:] = [e for e in desk.events if e is not gone]
        # the feed names the event, not its number ("Olay iptal edildi: #1")
        desk.feed_add({"type": "event_cancel", "id": cmd["id"], "text": gone.get("text", "")})


def _news_line(event):
    where = f"{event['place']}, " if event.get("place") else ""
    return f"{event['text']} ({where}saat {event['at']})"


def _due_minutes(name):
    return zlib.crc32(name.encode("utf-8")) % (DUE_SPREAD + 1)


def _place_tiles(reverie, place):
    """The map tiles of a sector; empty without a map."""
    keys = getattr(getattr(reverie, "maze", None), "address_tiles", None) or {}
    return {t for k, tiles in keys.items() if k.count(":") == 1
            and fold(k.split(":")[1]) == fold(place) for t in tiles}


def _spread_plan(reverie, event):
    """Who learns of an event at a place, when and from whom (persona.spread.plan); None when
    the event has no place or the place or the residents are not on a map (all hear it at
    once, as for an announcement to the whole town)."""
    tiles = _place_tiles(reverie, event.get("place")) if event.get("place") else set()
    roster = getattr(reverie, "personas", None) or {}
    where = {n: tuple(t) for n, t in (getattr(reverie, "personas_tile", None) or {}).items()
             if n in roster}
    if event.get("outdoor"):  # the weather: those outside see it, the rest hear it
        here = [n for n, p in roster.items() if n in where and _outdoors_now(reverie, p)]
        tiles = {t for s in places.active().sectors if places.active().is_outdoor(s)
                 for t in _place_tiles(reverie, s)} | {where[n] for n in here}
    else:
        here = [n for n, p in roster.items()
                if fold(_sector_now(reverie, p) or "") == fold(event.get("place") or "")]
    if not tiles or not where:
        return None
    return spread.plan(event["start"], tiles, where, here)


def _outdoors_now(reverie, persona):
    """Under the open sky: on a tile with no sector (a street) or in an open-air sector."""
    tile = (getattr(reverie, "personas_tile", None) or {}).get(persona.name)
    maze = getattr(reverie, "maze", None)
    if tile and hasattr(maze, "access_tile"):
        try:
            sector = maze.access_tile(tuple(tile))["sector"]
        except (IndexError, KeyError, TypeError):
            sector = _sector_now(reverie, persona)
        return not sector or bool(places.active().is_outdoor(sector))
    sector = _sector_now(reverie, persona)
    return bool(sector) and bool(places.active().is_outdoor(sector))


def _told(persona, line, seen, teller):
    """The news line as this resident came by it: seen, or heard (from whom, how far believed)."""
    if seen:
        return f"Gördün: {line}"
    if not teller:
        return f"Duydun: {line}"
    try:
        trust = (emotions.relation(persona, teller) or {}).get("trust")
    except (AttributeError, KeyError, TypeError):
        trust = None
    how = belief.label(teller, belief.relay(1.0, belief.certainty_from_trust(trust)))
    return f"{how}: {line}"


def _news_for(events, persona, now):
    """The resident's town_news: an event with a plan reaches them at its time and with its
    wording; before that only an advance notice (announced before it began) is known."""
    out = []
    for e in events:
        if e.get("about") == persona.name:  # their own move: they have the sighting
            continue
        line = _news_line(e)
        reach = (e.get("reach") or {}).get(persona.name)
        if reach is None or e["start"] > now:
            out.append(line)
        elif reach[0] <= now:
            out.append(_told(persona, line, reach[1], reach[2]))
        elif e.get("notice"):
            out.append(line)
    return out


def _seed_news(persona, event, seen):
    """A feeling from the kind of event (tehlike, kutlama, kötü haber), weaker when only heard.
    limbic scales it by the resident's temperament (heart.seed); a feeling never stops a step."""
    kind = event.get("seed") or spread.KINDS.get(event.get("kind"))
    if event.get("outdoor"):
        kind = (spread.WEATHER_NEWS.get(event.get("kind")) or ("", None))[1]
    if not kind or not places.active().sectors:
        return
    word, valence, intensity, summary = kind
    try:
        heart.seed(persona, f"news@{event['id']}", heart._item(
            word, f"{summary}: {event['text']}"[:200], valence,
            intensity * (1.0 if seen else spread.HEARD_FACTOR)))
    except (AttributeError, TypeError, ValueError):
        pass


def _arrivals(reverie, events, now):
    """Someone who reaches the place of a running event after it began, not having seen it,
    SEES it now (once): their line turns from "Duydun" to "Gördün". Only events with a plan."""
    for e in events:
        reach = e.get("reach")
        if not reach or not e.get("place") or e["start"] > now:
            continue
        saw = e.setdefault("saw", set())
        for name, persona in reverie.personas.items():
            got = reach.get(name)
            if got is None or got[1] or name in saw:
                continue
            if fold(_sector_now(reverie, persona) or "") == fold(e["place"]):
                saw.add(name)
                reach[name] = (min(got[0], now), True, None)


def _near_danger(reverie, event, persona):
    """Is the resident in the sector of a danger event or in a building near it (EVAC_NEAR
    tiles)? An event without a place is the whole town's."""
    if not event.get("place"):
        return True
    if fold(_sector_now(reverie, persona) or "") == fold(event["place"]):
        return True
    tile = (getattr(reverie, "personas_tile", None) or {}).get(persona.name)
    tiles = _place_tiles(reverie, event["place"])
    return bool(tile and tiles and min(_chebyshev(tile, t) for t in tiles) <= EVAC_NEAR)


def _flee(reverie, event, persona):
    """A "tehlike" event (an earthquake): the residents in or near its place who are inside a
    building run out to open ground at once, without a model call (persona.flee_path).
    They ask the model again when the run is over, with the event in their news."""
    if event.get("kind") != "tehlike" or event.get("outdoor") or event.get("about"):
        return
    maze = getattr(reverie, "maze", None)
    tile = (getattr(reverie, "personas_tile", None) or {}).get(persona.name)
    if tile is None or not hasattr(maze, "walkable") or _outdoors_now(reverie, persona) \
            or not _near_danger(reverie, event, persona):
        return
    s = persona.scratch
    s.curr_tile = tuple(tile)
    place = event.get("place")
    avoid = _place_tiles(reverie, place) if place and places.active().is_outdoor(place) else ()
    path = persona.flee_path(maze, set(avoid))
    if path:  # no way out: the talk and the day go on
        _leave_talk(reverie, persona, "danger: you ran out")
        persona.start_flee(maze, path)


def _refresh_news(desk, reverie):
    """Every step start: each resident's town_news is the open events (derived), and an
    event that has just started wakes each awake, idle resident once. An event at a place
    that is on the map spreads by distance (persona.spread): those in the place see it when it
    starts, the others hear it later and nearest first, each woken when it reaches them. Also
    each resident's scratch.day_line: the date's almanac line while a town registry is active,
    else "". It is derived, not saved (rebuilt at the first step after a load), and not an
    event: it never wakes anyone and is not in town_news, desk.events or the feed."""
    now = reverie.curr_time
    reg = places.active()
    day_line = almanac.day_line(now.date(), reg.town) if reg.sectors else ""
    for kept in (desk.weather_news, desk.move_news, desk.power_news):
        kept[:] = [e for e in kept
                   if now - e["start"] <= datetime.timedelta(minutes=WEATHER_NEWS_MIN)]
    news = desk.events[:EVENTS_OPEN_MAX] + desk.weather_news + desk.move_news + desk.power_news
    for e in news:
        if not e["woken"] and e["start"] <= now and "reach" not in e:
            e["reach"] = _spread_plan(reverie, e)
            e["woke"] = set()
    starting = [e for e in news
                if not e["woken"] and e["start"] <= now and not e["reach"]]
    spreading = [e for e in news if not e["woken"] and e.get("reach")]
    health.refresh(reverie)
    _arrivals(reverie, desk.events, now)
    _notice_world(desk, reverie, now)
    dark = _darkness(desk, reverie) if reg.sectors else set()
    _notice_visitor(desk, reverie, now)
    for persona in reverie.personas.values():
        s = persona.scratch
        s.town_news = _news_for(news, persona, now)
        s.in_dark = persona.name in dark  # perceive sees less (not saved: derived each step)
        s.day_line = f"{day_line} {DARK_LINE}".strip() if s.in_dark else day_line
        if s.in_dark:
            try:
                heart.seed_dark(persona)  # a feeling must never stop a step
            except (AttributeError, TypeError, ValueError):
                pass
        awake = not needs.is_asleep(s)
        free = awake and not getattr(s, "chatting_with", None)
        if starting and free:
            s.town_due = max(e["start"] for e in starting) + datetime.timedelta(
                minutes=_due_minutes(persona.name))
        for e in starting:
            if awake:
                _seed_news(persona, e, False)
            _flee(reverie, e, persona)
        for e in spreading:
            reach = e["reach"].get(persona.name)
            if reach and reach[0] <= now and persona.name not in e["woke"]:
                e["woke"].add(persona.name)
                if awake:
                    _seed_news(persona, e, reach[1])
                _flee(reverie, e, persona)
                if free:
                    s.town_due = reach[0] + datetime.timedelta(
                        minutes=_due_minutes(persona.name) % 3)
    for event in starting:
        event["woken"] = True
    for event in spreading:
        if set(event["reach"]) <= event["woke"]:
            event["woken"] = True


# -- show: something only the chosen residents see (WP28) ----------------------
def _show_text(text):
    """The text stripped, or None when it is not text of SHOW_MIN-SHOW_MAX characters or
    holds a control character (a newline included)."""
    text = text.strip() if isinstance(text, str) else ""
    if not SHOW_MIN <= len(text) <= SHOW_MAX or any(unicodedata.category(c) == "Cc" for c in text):
        return None
    return text


def _show_place(place):
    """The registry's own sector name for a place, or None (also without a town registry)."""
    if not isinstance(place, str):
        return None
    return next((n for n in places.active().sectors if fold(n) == fold(place)), None)


def _sector_now(reverie, persona):
    """The sector the resident stands in: by the map tile, else by their action's address."""
    tile = (getattr(reverie, "personas_tile", None) or {}).get(persona.name)
    maze = getattr(reverie, "maze", None)
    if tile and hasattr(maze, "get_tile_path"):
        try:
            return maze.get_tile_path(tuple(tile), "sector").split(":")[1]
        except (IndexError, KeyError, TypeError):
            pass
    parts = (getattr(persona.scratch, "act_address", None) or "").split(":")
    return parts[1] if len(parts) > 1 and parts[1] else None


def _show_seers(reverie, cmd):
    """Who sees it: the named residents, or those in the chosen sector now (roster order)."""
    roster = getattr(reverie, "personas", None) or {}
    if cmd.get("names") is not None:
        return [n for n in dict.fromkeys(cmd["names"]) if n in roster]
    sector = _show_place(cmd.get("place"))
    return [n for n, p in roster.items()
            if sector and fold(_sector_now(reverie, p) or "") == fold(sector)]


def _show_check(desk, cmd):
    if _show_text(cmd.get("text")) is None:
        return Reply(False, f"Metin {SHOW_MIN}-{SHOW_MAX} karakter olmalı, satır sonu içermemeli.")
    names, place = cmd.get("names"), cmd.get("place")
    if (names is None) == (place is None):
        return Reply(False, "Kim görsün: ya sakin adlarını ya da bir mekânı seç.")
    if names is not None:
        if not isinstance(names, list) or not 1 <= len(names) <= SHOW_NAMES_MAX:
            return Reply(False, f"1-{SHOW_NAMES_MAX} sakin seç.")
        roster = desk.roster()
        if any(not isinstance(n, str) or n not in roster for n in names):
            return Reply(False, "Böyle bir sakin yok.")
    elif not places.active().sectors:
        return Reply(False, "Mekân seçimi için kasaba kaydı gerekli.")
    elif _show_place(place) is None:
        return Reply(False, "Böyle bir yer yok.")
    reply = Reply(True, "Gösterildi.")
    reply.extra = {"seen": _show_seers(desk.reverie, cmd)}  # who will see it, as of now
    return reply


def _show_apply(desk, reverie, cmd):
    text, now = _show_text(cmd["text"]), reverie.curr_time
    seen = _show_seers(reverie, cmd)
    for name in seen:
        # where it was shown: the chosen place, else the sector the resident stands in now
        where = _show_place(cmd.get("place")) or _sector_now(reverie, reverie.personas[name])
        _sight(reverie.personas[name].scratch, text, now, where)
    desk.feed_add({"type": "show", "text": text, "seen": seen,
                   "place": _show_place(cmd.get("place")) if cmd.get("place") else None})


def _sight(scratch, text, now, where):
    """Queue one sighting (the WP28 GÖRDÜKLERİN section); the same text waits once."""
    queue = list(getattr(scratch, "sightings", None) or [])
    if any(q.get("text") == text for q in queue):
        return
    item = {"text": text, "time": now}
    if where:
        item["place"] = where
    scratch.sightings = (queue + [item])[-SIGHTS_MAX:]


# -- the world: weather, walls and things the owner puts on the map ---------------
def _weather_check(desk, cmd):
    weather, feel = cmd.get("weather"), cmd.get("feel")
    if weather is not None and weather not in almanac.OWNER_WEATHERS:
        return Reply(False, "Hava: " + ", ".join(almanac.OWNER_WEATHERS) + " ya da takvim.")
    if feel is not None and (weather is None or feel not in almanac.FEELS):
        return Reply(False, "Sıcaklık: " + ", ".join(almanac.FEELS) + ".")
    return Reply(True, "Hava değişti." if weather else "Hava takvime bırakıldı.")


def _weather_apply(desk, reverie, cmd):
    weather, feel = cmd.get("weather"), cmd.get("feel")
    desk.world["weather"], desk.world["feel"] = weather, feel if weather else None
    almanac.set_owner_weather(weather, feel)
    item = desk.feed_add({"type": "weather", "weather": weather, "feel": desk.world["feel"]})
    now = getattr(reverie, "curr_time", None)
    if weather and now:  # a change of weather is town news: those outside see it
        desk.weather_news[:] = [{
            "id": f"hava-{item['n']}", "text": spread.WEATHER_NEWS[weather][0], "place": None,
            "at": now.strftime("%H:%M"), "start": now, "woken": False, "notice": False,
            "kind": weather, "outdoor": True}]


def _tile(cmd, maze):
    """(x, y) of the command inside the map, else None."""
    x, y = cmd.get("x"), cmd.get("y")
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in (x, y)):
        return None
    width, height = getattr(maze, "maze_width", 0), getattr(maze, "maze_height", 0)
    return (x, y) if 0 <= x < width and 0 <= y < height else None


def _world_full(desk):
    w = desk.world
    queued = sum(desk.queued(k) for k in ("block", "prop", "break"))
    return len(w["blocks"]) + len(w["props"]) + len(w["breaks"]) + queued >= WORLD_MAX


def _standing(reverie):
    return {tuple(t) for t in (getattr(reverie, "personas_tile", None) or {}).values()}


NO_WAY = "Oradan kasabaya yol yok; sakin oraya konamaz."


def _town(reverie):
    """The walkable part of the map the residents' homes are joined to (maze.region: cached,
    renewed when a wall changes). A resident or the owner's body is only put down in it: run 2
    of the local model, Hasan was carried to (18,66), a 7507-tile strip round the map with no
    way into town, and stood there for 700 steps. Without a home on the map (a test town) the
    residents' own tiles are the seeds."""
    maze = reverie.maze
    tiles = getattr(maze, "address_tiles", None) or {}
    seeds = set()
    for persona in (getattr(reverie, "personas", None) or {}).values():
        home = getattr(persona.scratch, "living_area", None)
        seeds |= {t for t in tiles.get(home, ()) if maze.walkable(t)} if isinstance(home, str) else set()
    if not seeds:
        seeds = _standing(reverie)
    return maze.region(seeds)


def _strands(desk, reverie, tile):
    """Putting the map's own wall back on the tile would leave someone now in town (a resident,
    the owner's body) with no way back to it."""
    maze = reverie.maze
    if not maze.cuts_off(tile):
        return False
    who = _standing(reverie) | ({_body(desk)} if _body(desk) else set())
    before = _town(reverie)
    maze.set_break(tile, False)
    try:
        after = _town(reverie)
        return any(t in before and t not in after for t in who)
    finally:
        maze.set_break(tile, True)


def _wall_problem(desk, reverie, tile):
    """Why a walkable tile cannot be walled (a wall or a thing that blocks); None when it can."""
    maze = reverie.maze
    if tile in _standing(reverie):
        return "Bu karede biri duruyor."
    if maze.access_tile(tile).get("game_object"):
        return "Bu karede bir eşya (yatak, tezgâh...) var; engel konamaz."
    if maze.cuts_off(tile):
        return "Bu engel bir yeri tümden kapatır (kapı ya da tek geçit); konamaz."
    return None


def _block_problem(desk, reverie, cmd):
    """Why this wall cannot go up (or come down) now, in Turkish; None when it can."""
    maze = getattr(reverie, "maze", None)
    if not hasattr(maze, "set_block"):
        return "Harita yok."
    tile = _tile(cmd, maze)
    if tile is None:
        return "Kare haritanın içinde olmalı (x, y tam sayı)."
    if cmd.get("on", True) is False:
        return None if tile in desk.world["blocks"] else "Bu karede senin koyduğun bir engel yok."
    if tile in desk.world["blocks"] or not maze.walkable(tile):
        return "Bu kare zaten yürünemez."
    if tile in desk.world["props"]:
        return "Bu karede bir eşya var; önce onu kaldır."
    return _wall_problem(desk, reverie, tile)


def _block_check(desk, cmd):
    if cmd.get("on", True) not in (True, False):
        return Reply(False, "on true ya da false olmalı.")
    problem = _block_problem(desk, desk.reverie, cmd)
    if problem:
        return Reply(False, problem)
    if cmd.get("on", True) and _world_full(desk):
        return Reply(False, f"En çok {WORLD_MAX} engel ve eşya olabilir; birini kaldır.", 409)
    return Reply(True, "Engel kondu." if cmd.get("on", True) else "Engel kaldırıldı.")


def _replan(reverie, tile):
    """A walk planned through a tile that is shut now is planned again."""
    for persona in reverie.personas.values():
        s = persona.scratch
        if tile in {tuple(t) for t in (getattr(s, "planned_path", None) or [])}:
            s.planned_path, s.act_path_set = [], False


def _put(desk, reverie, tile, name=None):
    """A wall (name None) or a thing on the tile; a thing that blocks is a wall on the maze too."""
    if name is None or not props.find(name)["walk"]:
        reverie.maze.set_block(tile, True)
        _replan(reverie, tile)
    if name is None:
        desk.world["blocks"].add(tile)
    else:
        desk.world["props"][tile] = name


def _lift(desk, reverie, tile):
    """Take the owner's wall or thing off the tile: its name (None for a wall)."""
    desk.noticed.pop(tile, None)
    desk.shifted.discard(tile)
    if tile in desk.world["blocks"]:
        desk.world["blocks"].discard(tile)
        reverie.maze.set_block(tile, False)
        return None
    name = desk.world["props"].pop(tile)
    if not props.find(name)["walk"]:
        reverie.maze.set_block(tile, False)
    return name


def _undo_mark(cmd):
    return {"undo": cmd["undo"]} if isinstance(cmd.get("undo"), int) else {}


def _world_add(desk, cmd, item):
    """Write a world change to the feed and keep it for Geri al (an undo takes its own off)."""
    stored = desk.feed_add({**item, **_undo_mark(cmd), **({"clear": True} if cmd.get("clear") else {})})
    desk.remember(stored)
    return stored


def _block_apply(desk, reverie, cmd):
    if _block_problem(desk, reverie, cmd):  # the town moved since the check: not applied
        return
    tile, on = (cmd["x"], cmd["y"]), cmd.get("on", True)
    if on:
        _put(desk, reverie, tile)
    else:
        _lift(desk, reverie, tile)
    _world_add(desk, cmd, {"type": "block", "x": tile[0], "y": tile[1], "on": on,
                           **_feed_place(reverie.maze, tile)})


def _prop_name(name):
    name = name.strip() if isinstance(name, str) else ""
    if not 1 <= len(name) <= PROP_MAX or any(unicodedata.category(c) == "Cc" for c in name):
        return None
    return props.find(name)["name"] or name


def _prop_problem(desk, reverie, cmd):
    maze = getattr(reverie, "maze", None)
    if not hasattr(maze, "walkable"):
        return "Harita yok."
    tile = _tile(cmd, maze)
    if tile is None:
        return "Kare haritanın içinde olmalı (x, y tam sayı)."
    if cmd.get("on", True) is False:
        return None if tile in desk.world["props"] else "Bu karede senin koyduğun bir eşya yok."
    name = _prop_name(cmd.get("name"))
    if name is None:
        return f"Eşyanın adı 1-{PROP_MAX} karakter olmalı, satır sonu içermemeli."
    if tile in desk.world["props"]:
        return "Bu karede zaten bir eşya var."
    if not maze.walkable(tile):
        return "Bu kare yürünemez; eşya yürünebilir bir kareye konur."
    if not props.find(name)["walk"]:  # a fence, a pit: the rules of a wall
        return _wall_problem(desk, reverie, tile)
    return None


def _prop_check(desk, cmd):
    if cmd.get("on", True) not in (True, False):
        return Reply(False, "on true ya da false olmalı.")
    problem = _prop_problem(desk, desk.reverie, cmd)
    if problem:
        return Reply(False, problem)
    if cmd.get("on", True) and _world_full(desk):
        return Reply(False, f"En çok {WORLD_MAX} engel ve eşya olabilir; birini kaldır.", 409)
    return Reply(True, "Eşya kondu." if cmd.get("on", True) else "Eşya kaldırıldı.")


def _prop_apply(desk, reverie, cmd):
    if _prop_problem(desk, reverie, cmd):
        return
    tile, on = (cmd["x"], cmd["y"]), cmd.get("on", True)
    if on:
        name = _prop_name(cmd["name"])
        _put(desk, reverie, tile, name)
    else:
        name = _lift(desk, reverie, tile)
    _world_add(desk, cmd, {"type": "prop", "x": tile[0], "y": tile[1], "name": name, "on": on,
                           **_feed_place(reverie.maze, tile)})


# -- the map's own walls: knocked down (walkable, sight goes through) and put back ----------
def _break_problem(desk, reverie, cmd):
    maze = getattr(reverie, "maze", None)
    if not hasattr(maze, "set_break"):
        return "Harita yok."
    tile = _tile(cmd, maze)
    if tile is None:
        return "Kare haritanın içinde olmalı (x, y tam sayı)."
    if cmd.get("on", True) is False:
        if tile not in desk.world["breaks"]:
            return "Bu karede yıktığın bir duvar yok."
        if tile in desk.world["props"]:
            return "Bu karede bir eşya var; önce onu kaldır."
        if tile in _standing(reverie):
            return "Bu karede biri duruyor."
        if _strands(desk, reverie, tile):
            return "Bu duvar geri konursa biri kasabadan kopar; önce onu başka yere taşı."
        return None
    if tile[0] in (0, maze.maze_width - 1) or tile[1] in (0, maze.maze_height - 1):
        return "Haritanın kenarındaki duvar yıkılamaz."
    if tile in desk.world["breaks"]:
        return "Bu duvar zaten yıkık."
    if tile in desk.world["blocks"] or tile in desk.world["props"]:
        return "Bu karede senin koyduğun bir şey var; Kaldır onu kaldırır."
    if maze.walkable(tile):
        return "Bu kare zaten yürünebilir; yıkılacak duvar yok."
    if maze.access_tile(tile).get("game_object"):
        return "Bu karede bir eşya (yatak, tezgâh...) var; yıkılamaz."
    return None


def _break_check(desk, cmd):
    if cmd.get("on", True) not in (True, False):
        return Reply(False, "on true ya da false olmalı.")
    problem = _break_problem(desk, desk.reverie, cmd)
    if problem:
        return Reply(False, problem)
    if cmd.get("on", True) and _world_full(desk):
        return Reply(False, f"En çok {WORLD_MAX} engel ve eşya olabilir; birini kaldır.", 409)
    return Reply(True, "Duvar yıkıldı." if cmd.get("on", True) else "Duvar geri kondu.")


def _break_apply(desk, reverie, cmd):
    if _break_problem(desk, reverie, cmd):
        return
    tile, on = (cmd["x"], cmd["y"]), cmd.get("on", True)
    reverie.maze.set_break(tile, on)
    if on:
        desk.world["breaks"].add(tile)
    else:
        desk.world["breaks"].discard(tile)
        desk.noticed.pop(tile, None)
        _replan(reverie, tile)
    _world_add(desk, cmd, {"type": "break", "x": tile[0], "y": tile[1], "on": on,
                           **_feed_place(reverie.maze, tile)})


# -- shift: the owner drags a wall or a thing of theirs to another tile ---------------------
def _shift_tiles(desk, reverie, cmd):
    """(from, to, name or None for a wall, problem)."""
    maze = getattr(reverie, "maze", None)
    if not hasattr(maze, "set_block"):
        return None, None, None, "Harita yok."
    src, dst = _tile(cmd, maze), _tile({"x": cmd.get("to_x"), "y": cmd.get("to_y")}, maze)
    if src is None or dst is None:
        return src, dst, None, "Kare haritanın içinde olmalı (x, y tam sayı)."
    if src in desk.world["props"]:
        name = desk.world["props"][src]
    elif src in desk.world["blocks"]:
        name = None
    else:
        return src, dst, None, "Bu karede taşınacak senin koyduğun bir şey yok."
    if src == dst:
        return src, dst, name, "Aynı kare; başka bir kareye bırak."
    target = {"x": dst[0], "y": dst[1], "name": name}
    problem = _block_problem(desk, reverie, target) if name is None \
        else _prop_problem(desk, reverie, target)
    return src, dst, name, problem


def _shift_check(desk, cmd):
    problem = _shift_tiles(desk, desk.reverie, cmd)[3]
    return Reply(False, problem) if problem else Reply(True, "Yeri değişti.")


def _shift_apply(desk, reverie, cmd):
    """Atomic: lifted from the old tile and put on the new one, or left where it was."""
    src, dst, name, problem = _shift_tiles(desk, reverie, cmd)
    if problem:
        return
    _lift(desk, reverie, src)
    target = {"x": dst[0], "y": dst[1], "name": name}
    if (_block_problem if name is None else _prop_problem)(desk, reverie, target):
        _put(desk, reverie, src, name)  # the old tile cut the new one off: back where it was
        return
    _put(desk, reverie, dst, name)
    desk.shifted.add(dst)  # those near see it once in its new place
    _world_add(desk, cmd, {"type": "shift", "what": "block" if name is None else "prop",
                           "name": name, "x": src[0], "y": src[1], "to": list(dst),
                           **_feed_place(reverie.maze, dst)})


# -- Geri al and Hepsini temizle ---------------------------------------------------------
UNDOABLE = ("block", "prop", "break", "shift", "move")


def _inverse(item):
    """The command that takes a feed item of the owner's back."""
    kind, x, y = item["type"], item.get("x"), item.get("y")
    if kind == "shift":
        return {"type": "shift", "x": item["to"][0], "y": item["to"][1], "to_x": x, "to_y": y}
    if kind == "move":
        return {"type": "move", "name": item["name"], "x": item["from"][0], "y": item["from"][1]}
    cmd = {"type": kind, "x": x, "y": y, "on": not item.get("on", True)}
    if kind == "prop" and cmd["on"]:
        cmd["name"] = item.get("name")
    return cmd


def _undo_check(desk, cmd):
    ahead = desk.queued("undo")
    if len(desk.done) <= ahead:
        return Reply(False, "Geri alınacak bir değişiklik yok.")
    back = _inverse(desk.done[-1 - ahead])
    reply = HANDLERS[back["type"]][0](desk, back)
    if not reply[0]:
        return Reply(False, "Geri alınamıyor: " + reply[1], reply.status)
    reply = Reply(True, "Son değişiklik geri alındı.")
    reply.extra = {"undo": back}
    return reply


def _undo_apply(desk, reverie, cmd):
    if not desk.done:
        return
    item = desk.done[-1]
    back = {**_inverse(item), "undo": item["n"]}
    HANDLERS[back["type"]][1](desk, reverie, back)


def _clear_check(desk, cmd):
    w = desk.world
    if not (w["blocks"] or w["props"] or w["breaks"]):
        return Reply(False, "Temizlenecek bir şey yok.")
    return Reply(True, "Engeller, eşyalar ve yıkılan duvarlar temizlendi.")


def _clear_apply(desk, reverie, cmd):
    """Every wall and thing of the owner off, every knocked-down wall back (not where someone
    stands now). Each change is its own feed line; Geri al does not bring them back."""
    for tile in sorted(desk.world["props"]):
        _prop_apply(desk, reverie, {"x": tile[0], "y": tile[1], "on": False, "clear": True})
    for tile in sorted(desk.world["blocks"]):
        _block_apply(desk, reverie, {"x": tile[0], "y": tile[1], "on": False, "clear": True})
    for tile in sorted(desk.world["breaks"]):
        _break_apply(desk, reverie, {"x": tile[0], "y": tile[1], "on": False, "clear": True})


# -- light: lamps and lanterns, the rooms lit at night, a power cut ------------------------
DARK_LINE = "Etraf karanlık, önünü zor görüyorsun."


def _power_check(desk, cmd):
    on = cmd.get("on")
    if on not in (True, False):
        return Reply(False, "on true ya da false olmalı.")
    return Reply(True, "Elektrik geldi." if on else "Elektrik kesildi.")


def _power_apply(desk, reverie, cmd):
    on = cmd["on"]
    if desk.world["power"] == on:
        return
    desk.world["power"] = on
    item = desk.feed_add({"type": "power", "on": on})
    now = getattr(reverie, "curr_time", None)
    if now:  # the whole town sees the lights go out (or come back) at once
        text, seed = spread.POWER_NEWS[on]
        desk.power_news[:] = [{
            "id": f"elektrik-{item['n']}", "text": text, "place": None,
            "at": now.strftime("%H:%M"), "start": now, "woken": False, "notice": False,
            "kind": "elektrik", "seed": seed}]


def _lights(desk):
    """(x, y, radius) of the lights burning now: an electric one only with power."""
    out = []
    for tile, name in sorted(desk.world["props"].items()):
        e = props.find(name)
        if e["light"] and (desk.world["power"] or not e["electric"]):
            out.append((tile[0], tile[1], e["light"]))
    return out


def _in_dark(desk, reverie, persona, lights):
    """Night, awake, no light within reach, and outdoors or indoors in a power cut."""
    s = persona.scratch
    tile = (getattr(reverie, "personas_tile", None) or {}).get(persona.name)
    if tile is None or not dayflow.is_night(s.curr_time or reverie.curr_time) or needs.is_asleep(s):
        return False
    x, y = tile
    if any(max(abs(x - lx), abs(y - ly)) <= r for lx, ly, r in lights):
        return False
    return not desk.world["power"] or _outdoors_now(reverie, persona)


def _darkness(desk, reverie):
    """Who stands in the dark now; also tells dayflow which open-air places have a light."""
    lights = _lights(desk)
    maze = getattr(reverie, "maze", None)
    dayflow.set_lit({fold(_sector_at(maze, (x, y))) for x, y, _ in lights} - {""})
    return {n for n, p in reverie.personas.items() if _in_dark(desk, reverie, p, lights)}


def _notice_text(desk, tile):
    if tile in desk.world["breaks"]:
        return "Buradaki duvar yıkılmış, artık oradan geçilebiliyor"
    name = desk.world["props"].get(tile)
    if name:
        if tile in desk.shifted:
            return f"{name} yer değiştirmiş, artık burada duruyor"
        return props.find(name)["line"] or f"Yakında daha önce olmayan bir şey duruyor: {name}"
    if tile in desk.shifted:
        return "Yoldaki engelin yeri değişmiş, artık burada duruyor"
    return "Yolda daha önce olmayan bir engel var (duvar ya da çit), oradan geçilmiyor"


def _notice_seed(desk, persona, tile):
    """A thing of the catalog with a feeling (a gift, a pit) moves the one who sees it."""
    e = props.find(desk.world["props"].get(tile))
    if not e["seed"] or tile in desk.shifted:
        return
    word, valence, intensity = e["seed"]
    try:
        heart.seed(persona, f"prop@{tile[0]},{tile[1]}", heart._item(word, e["line"], valence, intensity))
    except (AttributeError, TypeError, ValueError):
        pass


def _notice_world(desk, reverie, now):
    """An awake resident within NOTICE_R tiles of a new wall, thing or knocked-down wall (and in
    sight of it, when the map tells) sees it once: a sighting, as a shown thing (WP28)."""
    items = list(desk.world["blocks"]) + list(desk.world["props"]) + list(desk.world["breaks"])
    tiles = getattr(reverie, "personas_tile", None) or {}
    maze = getattr(reverie, "maze", None)
    if not items or not tiles:
        return
    for name, persona in reverie.personas.items():
        at = tiles.get(name)
        if at is None or needs.is_asleep(persona.scratch):
            continue
        at = tuple(at)
        for tile in items:
            seen = desk.noticed.setdefault(tile, set())
            if name in seen or max(abs(at[0] - tile[0]), abs(at[1] - tile[1])) > NOTICE_R:
                continue
            if hasattr(maze, "has_line_of_sight") and not maze.has_line_of_sight(at, tile):
                continue
            seen.add(name)
            _sight(persona.scratch, _notice_text(desk, tile), now, _sector_now(reverie, persona))
            _notice_seed(desk, persona, tile)


# -- move: the owner picks a resident up and puts them down on another tile ----------
def _move_problem(desk, reverie, cmd):
    """Why this resident cannot be put on that tile, in Turkish; None when they can."""
    name = cmd.get("name")
    if not isinstance(name, str) or name not in desk.roster():
        return "Böyle bir sakin yok."
    maze = getattr(reverie, "maze", None)
    if not hasattr(maze, "walkable"):
        return "Harita yok."
    tile = _tile(cmd, maze)
    if tile is None:
        return "Kare haritanın içinde olmalı (x, y tam sayı)."
    tiles = getattr(reverie, "personas_tile", None) or {}
    if tuple(tiles.get(name) or ()) == tile:
        return "Zaten bu karede."
    if not maze.walkable(tile):
        return "Bu kare yürünemez (duvar ya da engel)."
    if tile in desk.world["props"] or maze.access_tile(tile).get("game_object"):
        return "Bu karede bir eşya var; sakin oraya konamaz."
    if tile in {tuple(t) for n, t in tiles.items() if n != name}:
        return "Bu karede biri duruyor."
    if tile not in _town(reverie):
        return NO_WAY
    return None


def _move_check(desk, cmd):
    problem = _move_problem(desk, desk.reverie, cmd)
    return Reply(False, problem) if problem else Reply(True, "Sakin yerleştirildi.")


def _sector_at(maze, tile):
    """The sector a tile is in, "" on a street or without a map."""
    try:
        return maze.get_tile_path(tile, "sector").split(":")[1]
    except (IndexError, KeyError, TypeError, AttributeError):
        return ""


def _place_phrase(maze, tile):
    """Where a tile is, for a resident's own words: the sector's name, else the street."""
    return _sector_at(maze, tile) or "sokakta bir yer"


def _feed_place(maze, tile):
    """The place of a feed line ("Arasta'ya engel koydu"): the sector with its cases; nothing
    on a street, where the line keeps the coordinates."""
    sector = _sector_at(maze, tile)
    return {"place": sector, "place_to": dative(sector), "place_in": locative(sector)} \
        if sector else {}


def _leave_talk(reverie, persona, why):
    """The resident's talk is over and an answer the model owes them is dropped (it was asked
    for the old situation)."""
    s, name = persona.scratch, persona.name
    if getattr(s, "chatting_with", None) or getattr(s, "conversation_group_id", None):
        group = reverie.active_conversations.get(getattr(s, "conversation_group_id", None) or "")
        reverie._end_and_store_conversation(persona, why)
        persona.end_talk_action()
        s.conversation_group_id = None
        if group:
            group.remove_participant(name)
            group.said_goodbye.add(name)
    drop = getattr(reverie, "_drop_call_of", None)
    if drop:
        drop(name)


def _move_apply(desk, reverie, cmd):
    """The resident is on the new tile now: a talk they were in is over, a sleeper is awake, the
    walk they planned is gone, and they (and those near) take it in once as a sighting (the
    resident's next own step call decides what to do; no model call here)."""
    if _move_problem(desk, reverie, cmd):  # the town moved since the check: not applied
        return
    name, tile = cmd["name"], (cmd["x"], cmd["y"])
    persona, maze = reverie.personas[name], reverie.maze
    s = persona.scratch
    old = tuple(reverie.personas_tile[name])
    _leave_talk(reverie, persona, "you were carried off")
    maze.remove_subject_events_from_tile(name, old)
    reverie.personas_tile[name] = tile
    s.curr_tile = tile
    s.planned_path, s.act_path_set = [], False
    with getattr(reverie, "_movements_lock", None) or threading.Lock():
        for ahead in getattr(reverie, "_pending_movements", None) or []:  # steps computed before
            entry = (ahead.get("persona") or {}).get(name)  # the move still walk the old way
            if entry:
                entry["movement"] = tile
    where = _place_phrase(maze, tile)
    now = getattr(s, "curr_time", None) or reverie.curr_time
    try:  # where they stand now: the card's 📍 and the next prompt's location (run 2: Hasan,
        address = maze.place_address(tile)  # carried onto a street, was "Çınarlı::")
    except (IndexError, KeyError, TypeError, AttributeError):
        address = s.act_address
    if not needs.is_asleep(s):
        s.act_address = address
    else:  # woken: awake before the sighting is shown
        s.add_new_action(address, 1, "uyanıyor, şaşkınlıkla etrafına bakıyor", "😳",
                         (name, "is", "waking"), None, None, None, None, None, None,
                         (None, None, None))
    _sight(s, f"Kendini birden şurada buldun: {where}; buraya nasıl geldiğini bilmiyorsun",
           now, _sector_now(reverie, persona))
    try:
        heart.seed_moved(persona, where)  # a feeling must never undo the move
    except (AttributeError, TypeError, ValueError):
        pass
    seen = []
    for other_name, other in reverie.personas.items():  # those who see it appear
        at = (getattr(reverie, "personas_tile", None) or {}).get(other_name)
        if other_name == name or at is None or needs.is_asleep(other.scratch):
            continue
        at = tuple(at)
        if max(abs(at[0] - tile[0]), abs(at[1] - tile[1])) > NOTICE_R:
            continue
        if hasattr(maze, "has_line_of_sight") and not maze.has_line_of_sight(at, tile):
            continue
        _sight(other.scratch, f"{name} birden burada belirdi; nereden geldiğini kimse görmedi",
               now, _sector_now(reverie, other))
        seen.append(other_name)
    item = _world_add(desk, cmd, {"type": "move", "name": name, "x": tile[0], "y": tile[1],
                                  "from": list(old), **_feed_place(maze, tile)})
    _move_news(desk, reverie, item, name, tile, seen, now)


def _move_news(desk, reverie, item, name, tile, seen, now):
    """The move is town news like a change of weather (persona.spread): those who saw them
    appear saw it, the others hear it by distance, and it fades after WEATHER_NEWS_MIN. The
    moved resident has their own sighting and is left out."""
    if not now:
        return
    where = {n: tuple(t) for n, t in (getattr(reverie, "personas_tile", None) or {}).items()
             if n != name and n in reverie.personas}
    desk.move_news[:] = [e for e in desk.move_news if e["about"] != name] + [{
        "id": f"tasima-{item['n']}", "text": f"{name} bir anda ortaya çıktı, nereden geldiğini "
        "kimse görmedi", "place": item.get("place") or None, "at": now.strftime("%H:%M"),
        "start": now, "woken": False, "notice": False, "kind": "taşıma", "about": name,
        "reach": spread.plan(now, {tile}, where, seen), "woke": set()}]


# -- the owner's body on the map: enter, walk, leave (nobody knows them) ------------
def _body(desk):
    tile = desk.visitor.get("tile")
    return tuple(tile) if tile else None


def _chebyshev(a, b):
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]))


def _in_view(maze, a, b, radius):
    return _chebyshev(a, b) <= radius and (not hasattr(maze, "has_line_of_sight")
                                           or maze.has_line_of_sight(a, b))


def _near(reverie, desk):
    """Residents within visitor.HEAR_R of the owner's body (and in sight of it): they hear it
    and can be talked to face to face. [] without a body or a map."""
    body = _body(desk)
    tiles = getattr(reverie, "personas_tile", None) or {}
    maze = getattr(reverie, "maze", None)
    if body is None:
        return []
    return sorted(n for n, t in tiles.items() if t is not None and _in_view(maze, tuple(t), body, visitor.HEAR_R))


def _entry_tile(desk, reverie):
    """Where the owner comes into town: the tile of the town (_town) nearest the map's edge,
    the lowest (y, x) on a tie."""
    seen = _town(reverie)
    if desk.entry and desk.entry in seen:
        return desk.entry
    maze = reverie.maze
    w, h = maze.maze_width, maze.maze_height
    if not seen:
        return None
    desk.entry = min(seen, key=lambda t: (min(t[0], t[1], w - 1 - t[0], h - 1 - t[1]), t[1], t[0]))
    return desk.entry


def _enter_check(desk, cmd):
    if _body(desk) is not None:
        return Reply(False, "Zaten kasabadasın.")
    if not hasattr(getattr(desk.reverie, "maze", None), "walkable"):
        return Reply(False, "Harita yok.")
    return Reply(True, "Kasabaya girdin; kimse seni tanımıyor.")


def _enter_apply(desk, reverie, cmd):
    if _body(desk) is not None or not hasattr(getattr(reverie, "maze", None), "walkable"):
        return
    tile = _entry_tile(desk, reverie)
    if tile is None:
        return
    desk.visitor["tile"], desk.visitor_seen = list(tile), set()
    desk.feed_add({"type": "enter", "x": tile[0], "y": tile[1]})
    _notice_visitor(desk, reverie, reverie.curr_time)


def _walk_path(desk, reverie, cmd):
    """(path, problem): the walk from the body to the tile round walls and things, or a Turkish
    reason why there is none."""
    body = _body(desk)
    if body is None:
        return None, "Önce kasabaya gir."
    maze = getattr(reverie, "maze", None)
    if not hasattr(maze, "walkable"):
        return None, "Harita yok."
    tile = _tile(cmd, maze)
    if tile is None:
        return None, "Kare haritanın içinde olmalı (x, y tam sayı)."
    if tile == body:
        return None, "Zaten oradasın."
    if not maze.walkable(tile):
        return None, "Oraya yürünemez (duvar ya da engel)."
    if tile in desk.world["props"]:
        return None, "Orada bir eşya duruyor."
    if tile in {tuple(t) for t in (getattr(reverie, "personas_tile", None) or {}).values() if t}:
        return None, "Orada biri duruyor."
    path = PathFinder(maze.collision_maze, collision_block_id, set(desk.world["props"])) \
        .find_path(body, tile)
    if not path or tuple(path[-1]) != tile:
        return None, "Oraya giden bir yol yok."
    return [list(p) for p in path], None


def _walk_check(desk, cmd):
    """The body is the owner's, not the sim's: it moves at once (under the desk lock), so the
    next arrow or click walks on from the new tile even while the sim is paused or mid-step.
    Who sees it waits for the step (_walk_apply)."""
    path, problem = _walk_path(desk, desk.reverie, cmd)
    if problem:
        return Reply(False, problem)
    desk.visitor["tile"] = path[-1]
    desk.visitor["near"] = _near(desk.reverie, desk)
    desk.feed_add({"type": "walk", "x": path[-1][0], "y": path[-1][1]})
    reply = Reply(True, "Yürüyorsun.")
    reply.extra = {"path": path}
    return reply


def _walk_apply(desk, reverie, cmd):
    _notice_visitor(desk, reverie, reverie.curr_time)


def _leave_check(desk, cmd):
    return Reply(True, "Kasabadan çıktın.") if _body(desk) is not None \
        else Reply(False, "Kasabada değilsin.")


def _leave_apply(desk, reverie, cmd):
    if _body(desk) is None:
        return
    desk.visitor["tile"], desk.visitor["near"], desk.visitor_seen = None, [], set()
    desk.feed_add({"type": "leave"})


def _notice_visitor(desk, reverie, now):
    """Every step and after each walk: who stands near the body (visitor.near, for the page),
    and each awake resident who first sees it (within their vision and in sight) takes in a
    stranger once a visit, a sighting. One who learned the owner's name sees them by it."""
    body = _body(desk)
    desk.visitor["near"] = _near(reverie, desk)
    tiles = getattr(reverie, "personas_tile", None) or {}
    maze = getattr(reverie, "maze", None)
    if body is None or not now:
        return
    for name, persona in reverie.personas.items():
        at, s = tiles.get(name), persona.scratch
        if at is None or name in desk.visitor_seen or needs.is_asleep(s):
            continue
        if not _in_view(maze, tuple(at), body, getattr(s, "vision_r", None) or 8):
            continue
        desk.visitor_seen.add(name)
        known = visitor.known_name(s)
        text = (f"Adının {known} olduğunu bildiğin yabancı yine buralarda" if known else
                "Daha önce kasabada hiç görmediğin bir yabancı buralarda dolaşıyor")
        _sight(s, text, now, _sector_now(reverie, persona))


# -- phone: a message from an unknown number, read when the resident can --------------
def _phone_check(desk, cmd):
    roster = desk.roster()
    name = cmd.get("name")
    if not isinstance(name, str) or name not in roster:
        return Reply(False, "Böyle bir sakin yok.")
    text = cmd.get("text")
    text = text.strip() if isinstance(text, str) else ""
    if not 1 <= len(text) <= SAY_MAX or any(unicodedata.category(c) == "Cc" for c in text):
        return Reply(False, f"Mesaj 1-{SAY_MAX} karakter olmalı, satır sonu ya da kontrol karakteri içermemeli.")
    unread = len(getattr(roster[name].scratch, "phone_inbox", None) or []) + desk.queued("phone", name)
    if unread >= PHONE_MAX:
        return Reply(False, f"{name} önceki mesajlarını henüz okumadı; biraz bekle.", 409)
    return Reply(True, "Mesaj gönderildi.")


def _phone_apply(desk, reverie, cmd):
    persona = reverie.personas.get(cmd["name"])
    if persona is None:
        return
    s = persona.scratch
    now = getattr(s, "curr_time", None) or reverie.curr_time
    # a viewer's line (bagis.py, "izleyici") is not the owner speaking: it never teaches who the owner is
    s.phone_inbox = list(getattr(s, "phone_inbox", None) or []) + [
        {"text": cmd["text"].strip(), "at": now.isoformat() if now else None,
         **({"izleyici": cmd["izleyici"]} if cmd.get("izleyici") in (True, "sor") else {})}]
    desk.feed_add({"type": "phone", "name": cmd["name"], "text": cmd["text"].strip()})


def _on_shift(s, now):
    try:
        return any(a <= now <= b for a, b, _ in heart.shifts_today(s))
    except (AttributeError, TypeError, ValueError):
        return False


def _deliver_phone(desk, reverie):
    """Every step start: an unread message is read when the resident is awake, no other line
    waits for them, and (on shift) it has waited PHONE_BUSY_MIN. Read, it waits in the inbox
    for the next step call like a spoken line; the page sees "görüldü" (phone_seen)."""
    now = getattr(reverie, "curr_time", None)
    for name, persona in reverie.personas.items():
        s = persona.scratch
        unread = getattr(s, "phone_inbox", None) or []
        if not unread or not now or needs.is_asleep(s) or s.player_inbox or desk.heard(name):
            continue
        try:
            sent = datetime.datetime.fromisoformat(unread[0].get("at") or "")
        except (TypeError, ValueError):
            sent = now
        if _on_shift(s, now) and now - sent < datetime.timedelta(minutes=PHONE_BUSY_MIN):
            continue
        s.phone_inbox, s.player_channel = [], visitor.PHONE
        s.player_inbox = [[desk.visitor["name"], m.get("text", "")] for m in unread][-INBOX_MAX:]
        for m in unread:
            if not m.get("izleyici"):
                visitor.learn(s, m.get("text", ""))
                _take_word(persona, reverie, m.get("text", ""))
        desk.feed_add({"type": "phone_seen", "name": name, "count": len(unread)})


# type -> (check at submit, apply under the step lock)
HANDLERS = {
    "say": (_say_check, _say_apply),
    "give": (_give_check, _give_apply),
    "order": (_order_check, _order_apply),
    "event": (_event_check, _event_apply),
    "event_cancel": (_cancel_check, _cancel_apply),
    "show": (_show_check, _show_apply),
    "weather": (_weather_check, _weather_apply),
    "block": (_block_check, _block_apply),
    "prop": (_prop_check, _prop_apply),
    "move": (_move_check, _move_apply),
    "break": (_break_check, _break_apply),
    "shift": (_shift_check, _shift_apply),
    "undo": (_undo_check, _undo_apply),
    "clear": (_clear_check, _clear_apply),
    "power": (_power_check, _power_apply),
    "enter": (_enter_check, _enter_apply),
    "walk": (_walk_check, _walk_apply),
    "leave": (_leave_check, _leave_apply),
    "phone": (_phone_check, _phone_apply),
}


class Desk:
    def __init__(self, run_dir, reverie=None):
        self.run_dir = str(run_dir)
        self.reverie = reverie
        # tile: the owner's body on the map (None: not in town); near: who hears it now
        self.visitor = {"name": visitor.VISITOR, "place": None, "near": [], "money": START_MONEY,
                        "tile": None}
        self.visitor_seen = set()  # residents who saw the body this visit (not saved)
        self.entry = None  # the tile the owner comes in by (_entry_tile)
        self.events = []  # open events: {id, text, place, at, start, woken, kind, notice, reach, woke}
        self.last_talk = None  # the resident the owner spoke to last
        # the owner's world: weather (None: the almanac's), walls {(x, y)}, things {(x, y): name},
        # the map's walls knocked down {(x, y)}, the power (False: a power cut)
        self.world = {"weather": None, "feel": None, "blocks": set(), "props": {},
                      "breaks": set(), "power": True}
        self.weather_news = []  # the last weather change as a news item (not saved)
        self.move_news = []  # the last move of each resident as a news item (not saved)
        self.power_news = []  # the last power cut or return as a news item (not saved)
        self.noticed = {}  # (x, y) -> residents who saw that wall or thing
        self.shifted = set()  # tiles a wall or thing was dragged to (noticed as moved)
        self.done = []  # the owner's feed items Geri al can take back, oldest first
        self._rooms = {}  # arena address -> its tiles' box, for the rooms lit at night
        self._lock = threading.RLock()
        self._queue = []
        self._feed = self._read_feed()
        self._rebuild()

    def _rebuild(self):
        """Wallet, open events and last talk again from the feed (a restart keeps them)."""
        spent, open_events = 0, {}
        now = getattr(self.reverie, "curr_time", None)  # the saved sim time on a resume
        for item in self._feed:
            kind = item.get("type")
            if kind == "give":  # a donation's give brought its own money (kredi)
                spent += item.get("amount", 0) - item.get("kredi", 0)
            elif kind == "order":
                spent += item.get("price", 0)
            elif kind == "say":
                self.last_talk = item.get("name")
            elif kind == "event":
                try:
                    created = datetime.datetime.fromisoformat(item["t"])
                    start = _event_start(created, item["at"])
                except (KeyError, TypeError, ValueError):
                    continue
                open_events[item["id"]] = {
                    "id": item["id"], "text": item["text"], "place": item.get("place"),
                    "at": item["at"], "start": start, "kind": item.get("kind"),
                    "woken": start <= (now or created), "notice": created < start}
            elif kind == "event_cancel":
                open_events.pop(item.get("id"), None)
            elif kind in ("weather", "block", "prop", "break", "shift", "power"):
                self._rebuild_world(item)
            elif kind in ("enter", "walk"):
                self.visitor["tile"] = [item.get("x"), item.get("y")]
            elif kind == "leave":
                self.visitor["tile"] = None
            if kind in UNDOABLE:
                self.remember(item)
        self.visitor["money"] = START_MONEY - spent
        self.events = list(open_events.values())
        self._sync_world()

    def _rebuild_world(self, item):
        world = self.world
        if item["type"] == "weather":
            world["weather"], world["feel"] = item.get("weather"), item.get("feel")
            return
        if item["type"] == "power":
            world["power"] = item.get("on", True) is not False
            return
        tile = (item.get("x"), item.get("y"))
        on = item.get("on", True)
        if item["type"] == "shift":
            to = tuple(item.get("to") or ())
            if tile in world["blocks"]:
                world["blocks"].discard(tile)
                world["blocks"].add(to)
            elif tile in world["props"]:
                world["props"][to] = world["props"].pop(tile)
        elif item["type"] == "break":
            (world["breaks"].add if on else world["breaks"].discard)(tile)
        elif item["type"] == "block":
            (world["blocks"].add if on else world["blocks"].discard)(tile)
        elif on:
            world["props"][tile] = item.get("name")
        else:
            world["props"].pop(tile, None)

    def _sync_world(self):
        """The run's world on the module and the map: the owner's weather, the walls on the maze
        (a fresh desk clears walls another run left). What stands at a load was seen already.
        ponytail: who noticed a thing is not saved; after a load nobody notices it again."""
        almanac.set_owner_weather(self.world["weather"], self.world["feel"])
        maze = getattr(self.reverie, "maze", None)
        if hasattr(maze, "set_block"):
            maze.clear_blocks()
            inside = [t for t in sorted(self.world["breaks"])
                      if 0 <= t[0] < maze.maze_width and 0 <= t[1] < maze.maze_height]
            for tile in inside:
                maze.set_break(tile, True)
            walls = sorted(self.world["blocks"]) + sorted(
                t for t, n in self.world["props"].items() if not props.find(n)["walk"])
            for tile in walls:
                if 0 <= tile[0] < maze.maze_width and 0 <= tile[1] < maze.maze_height:
                    maze.set_block(tile, True)
        everyone = set(self.roster())
        self.noticed = {t: set(everyone) for t in list(self.world["blocks"]) + list(self.world["props"])
                        + list(self.world["breaks"])}

    def remember(self, item):
        """Geri al's book: an undo takes its item off, a Hepsini temizle line drops every wall and
        thing from it (only the moves stay), any other owner change goes on top."""
        if isinstance(item.get("undo"), int):
            self.done = [i for i in self.done if i["n"] != item["undo"]]
        elif item.get("clear"):
            self.done = [i for i in self.done if i["type"] == "move"]
        else:
            self.done.append(item)

    def _lit_rooms(self):
        """Boxes [x0, y0, x1, y1] of the indoor rooms (arenas) with someone awake in them (their
        lights are on at night); none in a power cut."""
        maze = getattr(self.reverie, "maze", None)
        tiles = getattr(self.reverie, "personas_tile", None) or {}
        if not self.world["power"] or not hasattr(maze, "get_tile_path"):
            return []
        lit = set()
        for name, persona in self.roster().items():
            if name not in tiles or needs.is_asleep(persona.scratch):
                continue
            tile = tuple(tiles[name])
            sector = _sector_at(maze, tile)
            if sector and not places.active().is_outdoor(sector):
                try:
                    lit.add(maze.get_tile_path(tile, "arena").rstrip(":"))  # no arena: the sector
                except (IndexError, KeyError, TypeError):
                    continue
        out = []
        for room in sorted(lit):
            if room not in self._rooms:
                got = list((getattr(maze, "address_tiles", None) or {}).get(room) or ())
                self._rooms[room] = [min(t[0] for t in got), min(t[1] for t in got),
                                     max(t[0] for t in got), max(t[1] for t in got)] if got else None
            if self._rooms[room]:
                out.append(self._rooms[room])
        return out

    def public_world(self):
        """The world for JSON: the owner's choice, the weather in force, walls and things."""
        now = getattr(self.reverie, "curr_time", None)
        reg = places.active()
        weather = almanac.weather_of(now.date(), reg.town) if now and (reg.town or self.world["weather"]) \
            else None
        return {"weather": self.world["weather"], "feel": self.world["feel"],
                "now": list(weather) if weather else None,
                "blocks": [list(t) for t in sorted(self.world["blocks"])],
                "props": [{"x": t[0], "y": t[1], "name": n, "icon": props.find(n)["icon"],
                           "walk": props.find(n)["walk"], "light": props.find(n)["light"]}
                          for t, n in sorted(self.world["props"].items())],
                "breaks": [list(t) for t in sorted(self.world["breaks"])],
                "power": self.world["power"], "lights": [list(t) for t in _lights(self)],
                "rooms": self._lit_rooms(), "undo": bool(self.done), "catalog": props.public()}

    def spendable(self):
        """Money not yet promised to queued gives and orders."""
        with self._lock:
            queued = 0
            for c in self._queue:
                if c["type"] == "give":
                    queued += c["amount"] - c.get("kredi", 0)
                elif c["type"] == "order":
                    queued += _price(_sector(c["place"]), c["item"])
            return self.visitor["money"] - queued

    def requeue(self, cmd):
        """Put an accepted command back for the next step."""
        with self._lock:
            self._queue.append(dict(cmd))

    def heard(self, name):
        persona = self.roster().get(name)
        return (getattr(persona.scratch, "player_heard", None) or []) if persona else []

    def next_event_id(self):
        with self._lock:
            return 1 + max((i.get("id", 0) for i in self._feed if i.get("type") == "event"),
                           default=0)

    # -- feed ---------------------------------------------------------------
    @property
    def feed_path(self):
        return os.path.join(self.run_dir, FEED_FILE)

    def _read_feed(self):
        return _read_items(self.feed_path)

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

    def public_events(self):
        """Open events for JSON: what the owner announced (the rest is the Desk's own state)."""
        return [{k: e[k] for k in ("id", "text", "place", "at", "kind") if e.get(k) is not None
                 or k in ("place", "at")} for e in self.events]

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

    def queued(self, kind, name=None):
        with self._lock:
            return sum(1 for c in self._queue
                       if c["type"] == kind and (name is None or c.get("name") == name))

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
        if reverie is not None and getattr(reverie, "curr_time", None):
            with self._lock:
                _deliver_phone(self, reverie)
                _refresh_news(self, reverie)
