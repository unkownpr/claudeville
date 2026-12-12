"""Live stream bridge: a paid event or a chat vote from YouTube, Twitch or TikTok becomes an owner action in town.

No model call: every tier and every chat command maps to an action that already exists (phone, show, event,
weather, give). The platform readers (canli_youtube, canli_twitch) turn their chat into one event shape,
`{platform, ad, tutar_tl, mesaj, tur}`, and hand it to Bridge.olay. Viewer text is untrusted data: it is
filtered here, and a free chat line never reaches the town as text, only as a vote for a fixed template.
"""

import collections
import random
import re
import threading
import traceback
import time
import unicodedata

import canli_twitch
import canli_youtube
import outside
import voice
from persona import places
from persona.turkce import fold

SPEAKER = "Gökten Ses"
PLATFORMS = {"youtube": "YouTube", "twitch": "Twitch", "tiktok": "TikTok"}
TURLER = ("sohbet", "bagis", "abone", "hediye")

# ponytail: hand-set TL per unit of currency; change it here when the rate drifts, no live rate call
RATES = {"TRY": 1, "USD": 40, "EUR": 45, "GBP": 52}

# One table: (ad, min TL, what it does in town). The largest tier the amount reaches is used.
TIERS = [
    {"ad": "tesekkur", "min_tl": 0, "etki": "Köye etkisi yok; ekranda teşekkür yazısı çıkar."},
    {"ad": "telefon", "min_tl": 20, "etki": "Mesaj bir sakinin telefonuna düşer."},
    {"ad": "not", "min_tl": 50, "etki": "Sakin kapısının önünde mesajı bir not olarak bulur."},
    {"ad": "gok", "min_tl": 100, "etki": "Gökten bir ses mesajı okur; köy duyar."},
    {"ad": "hava", "min_tl": 200, "etki": "Mesajda !yağmur, !kar, !fırtına ya da !güneş varsa hava değişir."},
    {"ad": "hediye", "min_tl": 300, "etki": "Hedef sakine bağış tutarında para hediye edilir."},
    {"ad": "kutlama", "min_tl": 500, "etki": "Meydanda bağışçı adına kutlama başlar."},
    {"ad": "felaket", "min_tl": 1000, "etki": "Köyde felaket olur: !sel, !yangın ya da !deprem (yoksa deprem)."},
]
ORDER = [t["ad"] for t in TIERS]
# Free chat commands, same table style: `oy` distinct viewers must ask the same thing within VOTE_WINDOW_S.
KOMUTLAR = [
    {"ad": "selam", "oy": 3, "etki": "!selam <sakin>: sakinin telefonuna uzaklardan selam düşer."},
    {"ad": "dedikodu", "oy": 3, "etki": "!dedikodu <sakin>: biri, o sakin hakkında konuşulduğunu duyar."},
    {"ad": "hava", "oy": 5, "etki": "!hava yağmur | kar | fırtına | güneş: hava değişir."},
]
NEEDS = {k["ad"]: k["oy"] for k in KOMUTLAR}
VOICED_MIN_TL = 100  # from this amount the message is a registered line the page may voice
TUTAR_MAX = 1_000_000  # largest test donation the routes accept (keeps the micros math finite)
GIFT_MAX = 500  # TL one gift may carry
EFFECT_GAP_S = 20  # real seconds between two village effects
QUEUE_MAX = 20  # waiting effects; beyond it a donation is written as thanks only
MSG_MAX = 200
NAME_MAX = 40
ANON = "Bir izleyici"
TICK_S = 1.0
VOTE_WINDOW_S = 120  # a vote counts this long
CHAT_GAP_S = 10  # one command per viewer per this many seconds
FREE_GAP_S = 60  # at most one chat effect per this many seconds
VOTES_MAX = 30  # open (command, argument) pairs; a new pair beyond it is refused
VIEWERS_MAX = 500  # remembered viewers for the per-viewer gap

WEATHER_WORDS = {"yagmur": "yağmurlu", "kar": "karlı", "firtina": "fırtınalı", "gunes": "açık"}
DISASTERS = {"sel": "Köyü sel bastı!", "yangin": "Köyde yangın çıktı!", "deprem": "Köyde deprem oldu!"}
COMMAND_RE = re.compile(r"!(\w+)")

# A link in any spelling: a scheme or www, or name + dot + 2+ letters (`a.b`, `a[.]b`, `a(.)b`, `a . b`, optional
# /path). A dot with a space on only one side is a sentence end ("köy. Nasılsınız") and stays. The ending
# must be letters then a word edge, so "köy.Nasılsınız" stays too; "okul.selam" typed with no space is lost.
_DOT = r"(?:\.|\[\.\]|\(\.\)|\s\.\s)"
URL_RE = re.compile(r"(?:https?://|www\.)\S+|\b[\w-]+(?:" + _DOT + r"[\w-]+)*" + _DOT + r"[a-zA-Z]{2,}\b(?:/\S*)?")
MAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")

# Short list, folded and with doubled letters collapsed. `SUBSTR` matches anywhere (long, unlikely inside a
# clean word); `TOKENS` only as a whole word (short, would hit clean words).
SUBSTR = ("siktir", "sikeyim", "sikik", "orospu", "yarrak", "amcik", "aminakoy", "gavat", "pezevenk", "kahpe",
          "serefsiz", "haysiyetsiz", "gerizekali", "itoglu", "fuck", "shit", "bitch", "ibne")
TOKENS = ("amk", "aq", "pic", "oc", "bok", "salak", "aptal", "puşt", "yarak")
LEET = str.maketrans("013457@$!", "oieastasi")


def _squash(text: str) -> str:
    return re.sub(r"(.)\1+", r"\1", text)


_SUBSTR = tuple(_squash(w) for w in SUBSTR)
_TOKENS = frozenset(_squash(fold(w)) for w in TOKENS)


# ---- pure helpers ---------------------------------------------------------------------------
def tier_for(tl: int) -> str:
    name = TIERS[0]["ad"]
    for t in TIERS:
        if tl >= t["min_tl"]:
            name = t["ad"]
    return name


def to_tl(amount_micros, currency) -> int:
    """TL value of a donation (whole TL, rounded down); 0 for a bad amount or an unknown currency."""
    try:
        micros = int(amount_micros)
    except (TypeError, ValueError):
        return 0
    rate = RATES.get(str(currency or "").upper())
    if rate is None or micros <= 0:
        return 0
    return int(micros / 1e6 * rate)


def profane(text) -> bool:
    if not isinstance(text, str) or not text:
        return False
    plain = COMMAND_RE.sub(" ", text)
    norm = _squash(fold(plain).translate(LEET))
    words = re.findall(r"[a-z]+", norm)
    if any(w in _TOKENS for w in words):
        return True
    spaced = " ".join(words)
    compact = "".join(words)
    return any(b in spaced or b in compact for b in _SUBSTR)


def clean_text(text) -> str:
    """Untrusted chat text: no control characters, no links or addresses, at most MSG_MAX characters."""
    if not isinstance(text, str):
        return ""
    text = "".join(" " if unicodedata.category(c)[0] == "C" else c for c in text)
    text = MAIL_RE.sub(" ", text)
    text = URL_RE.sub(" ", text)
    text = text.replace("«", '"').replace("»", '"')
    return " ".join(text.split())[:MSG_MAX]


def clean_name(name) -> str:
    out = clean_text(name)[:NAME_MAX].strip()
    return ANON if not out or profane(out) else out


def find_target(text, names):
    """The resident the message names (`@Ad` or the plain name, case and accents ignored), else None.
    Full name first, then a first name that only one resident has. The name ends at a non-letter, so
    "Ayşe'ye" matches but "Ayşeye" does not."""
    low = fold(text or "")
    ends = r"(?![^\W\d_])"
    for name in sorted(names, key=lambda n: -len(n)):
        if re.search(r"(?<![^\W\d_])@?" + re.escape(fold(name)) + ends, low):
            return name
    firsts = collections.Counter(fold(n).split()[0] for n in names if n.split())
    for name in names:
        first = fold(name).split()[0] if name.split() else ""
        if len(first) >= 3 and firsts[first] == 1 and re.search(r"(?<![^\W\d_])@?" + re.escape(first) + ends, low):
            return name
    return None


def _commands(text):
    """(weather, disaster, text without the keywords) from the chat text."""
    weather = disaster = None
    for word in COMMAND_RE.findall(text):
        key = fold(word)
        if weather is None:
            weather = WEATHER_WORDS.get(key)
        if disaster is None and key in DISASTERS:
            disaster = key
    known = {*WEATHER_WORDS, *DISASTERS}
    stripped = COMMAND_RE.sub(lambda m: "" if fold(m.group(1)) in known else m.group(0), text)
    return weather, disaster, " ".join(stripped.split())


def _fit(head, text, limit, tail="»"):
    """head + text + tail within `limit` characters (the text is cut, never the frame)."""
    return head + text[: max(0, limit - len(head) - len(tail))] + tail


def _square():
    """The town's open meeting place: a sector with a "meydan" or "merkez" alias; None when there is none."""
    reg = places.active()
    for name in reg.sectors:
        if any(fold(a) in ("meydan", "merkez") for a in reg.aliases(name)):
            return name
    return None


class Bridge:
    """Event intake for every platform: filter, tier, village effect with fallback, rate limit, chat votes."""

    def __init__(self, desk_fn, flush_fn, clock=time.monotonic, rng=random):
        self._desk_fn, self._flush, self._clock, self._rng = desk_fn, flush_fn, clock, rng
        self._lock = threading.RLock()
        self._queue = collections.deque()
        self._last_effect = None
        self._last_free = None
        self._votes = collections.OrderedDict()  # (komut, arg) -> {"t": first vote, "voters": {(platform, ad)}}
        self._viewers = collections.OrderedDict()  # (platform, ad) -> time of the last command
        self._drainer = None
        self._drain_stop = threading.Event()
        self.readers = {"youtube": canli_youtube.YouTube(self), "twitch": canli_twitch.Twitch(self)}

    # -- events ------------------------------------------------------------------------------
    def olay(self, ev):
        """One event from any reader: {platform, ad, tutar_tl, mesaj, tur}. Returns (kademe or komut, info):
        info is "queued?" for a paid event and a Turkish line for a chat line."""
        platform = ev.get("platform") if ev.get("platform") in PLATFORMS else "youtube"
        if ev.get("tur") == "sohbet":
            return self.chat(platform, ev.get("kimlik") or ev.get("ad"), ev.get("mesaj"))
        try:
            tl = max(0, int(ev.get("tutar_tl") or 0))
        except (TypeError, ValueError):
            tl = 0
        tur = ev.get("tur") if ev.get("tur") in TURLER else "bagis"
        return self._take(clean_name(ev.get("ad")), tl, ev.get("mesaj"), platform, tur)

    def donate(self, ad, amount_micros, currency, mesaj, platform="youtube"):
        """A money donation in micros of a currency: (tier name, queued?)."""
        return self._take(clean_name(ad), to_tl(amount_micros, currency), mesaj, platform, "bagis")

    def _take(self, ad, tl, mesaj, platform, tur):
        """Take one paid event: (tier name, queued?). The feed item is always written, now or when its turn comes."""
        item = {"ad": ad, "tl": tl, "raw": clean_text(mesaj), "tier": tier_for(tl), "platform": platform, "tur": tur}
        with self._lock:
            self.drain()  # no poller needed: any entry empties a queue whose window has opened
            if item["tier"] == "tesekkur":
                self._finish(item, "tesekkur", None, None)
                return "tesekkur", False
            if not self._queue and self._ready():
                return self._process(item), False
            if len(self._queue) >= QUEUE_MAX:
                self._finish(item, "tesekkur", None, None)
                return "tesekkur", False
            self._queue.append(item)
            self._wake()
            return item["tier"], True

    def _wake(self):
        if self._drainer is None:  # no reader may be on: a small timer takes the queue's and the votes' turn
            self._drainer = threading.Thread(target=self._drain_loop, args=(self._drain_stop,), daemon=True)
            self._drainer.start()

    # -- free chat votes ---------------------------------------------------------------------
    def chat(self, platform, kimlik, mesaj):
        """A chat line: a known `!komut` is one vote. `kimlik` is the platform's account id where it has one (a
        display name can be changed at will). Returns (komut or "", Turkish result line)."""
        komut, arg = self._parse(clean_text(mesaj))
        if not komut:
            return "", "Komut değil; sohbet köye gitmez."
        now, who = self._clock(), (platform, str(kimlik or "")[:NAME_MAX * 2])
        with self._lock:
            self.drain()
            last = self._viewers.get(who)
            if last is not None and now - last < CHAT_GAP_S:
                return komut, f"Çok sık; {CHAT_GAP_S} saniyede bir komut."
            self._viewers[who] = now
            self._viewers.move_to_end(who)
            while len(self._viewers) > VIEWERS_MAX:
                self._viewers.popitem(last=False)
            if (komut, arg) not in self._votes and len(self._votes) >= VOTES_MAX:
                return komut, "Çok fazla açık oylama var; biraz sonra tekrar dene."
            vote = self._votes.setdefault((komut, arg), {"t": now, "voters": set()})
            vote["voters"].add(who)
            need = NEEDS[komut]
            self._vote_turn()
            if (komut, arg) not in self._votes:
                return komut, f"Oylama tamam: {komut}."
            self._wake()
            return komut, f"Oy alındı: {komut} {min(len(vote['voters']), need)}/{need}."

    def _parse(self, text):
        """(komut, arg) from a chat line, or (None, None). The argument is a resident or a weather word only."""
        m = re.match(r"\s*!(\w+)\s*(.*)", text or "")
        komut = fold(m.group(1)) if m else None
        if komut not in NEEDS:
            return None, None
        rest = m.group(2)
        if komut == "hava":
            word = fold((rest.split() or [""])[0].lstrip("!"))
            return (komut, WEATHER_WORDS[word]) if word in WEATHER_WORDS else (None, None)
        target = find_target(rest, list(self._desk_fn().roster()))
        return (komut, target) if target else (None, None)

    def _vote_turn(self):
        """Drop old votes; fire the oldest full vote when no paid event waits and both gaps are open."""
        now = self._clock()
        for key in [k for k, v in self._votes.items() if now - v["t"] >= VOTE_WINDOW_S]:
            del self._votes[key]
        if self._queue or not self._ready() or (self._last_free is not None and now - self._last_free < FREE_GAP_S):
            return
        for (komut, arg), vote in list(self._votes.items()):
            if len(vote["voters"]) >= NEEDS[komut]:
                del self._votes[(komut, arg)]
                if self._free_effect(komut, arg, vote["voters"]):
                    self._last_free = now  # the paid gap stays as it was: a vote never makes a donor wait
                return

    def _free_effect(self, komut, arg, voters):
        """A fixed template only: the viewers' own words never reach the town."""
        desk = self._desk_fn()
        if komut == "hava":
            cmd = {"type": "weather", "weather": arg}
        elif komut == "selam":
            cmd = {"type": "phone", "name": arg, "text": "Uzaklardan bir mesaj: Birkaç kişi sana selam söylüyor!"}
        else:
            others = [n for n in desk.roster() if n != arg] or [arg]
            cmd = {"type": "show", "names": [self._rng.choice(others)],
                   "text": f"Kulağına bir dedikodu çalındı: kasabada {arg} hakkında fısıldaşılıyor."}
        try:
            if not desk.submit(cmd)[0]:
                return False
        except Exception:
            return False
        platform = collections.Counter(p for p, _ in voters).most_common(1)[0][0]
        desk.feed_add({"type": "bagis", "platform": platform, "tur": "sohbet", "ad": f"{len(voters)} izleyici",
                       "tutar_tl": None, "kademe": komut, "mesaj": None,
                       "hedef": None if komut == "hava" else arg, "ses": None})
        self._flush(desk)
        return True

    def _drain_loop(self, stop):
        while not stop.wait(TICK_S):
            with self._lock:
                if stop.is_set():
                    return
                try:
                    self.drain()
                except Exception:
                    traceback.print_exc()
                if self._drainer is not threading.current_thread():
                    return

    def _ready(self):
        return self._last_effect is None or self._clock() - self._last_effect >= EFFECT_GAP_S

    def drain(self):
        """Process the oldest waiting paid event when the effect window is open, else a full chat vote."""
        with self._lock:
            if self._queue and self._ready():
                self._process(self._queue.popleft())
            self._vote_turn()
            if not self._queue and not self._votes:
                self._drainer = None  # the timer thread ends itself when nothing waits

    def _process(self, item):
        weather, disaster, rest = _commands(item["raw"])
        text = None if not rest or profane(rest) else rest
        roster = list(self._desk_fn().roster())
        target = find_target(item["raw"], roster) or (self._rng.choice(roster) if roster else None)
        ctx = {"ad": item["ad"], "tl": item["tl"], "text": text, "weather": weather, "disaster": disaster,
               "target": target, "roster": roster}
        for tier in ORDER[ORDER.index(item["tier"]):0:-1]:
            done = self._effect(tier, ctx)
            if done is not None:
                self._last_effect = self._clock()
                self._finish(item, tier, ctx, done)
                return tier
        self._finish(item, "tesekkur", ctx, None)
        return "tesekkur"

    def _effect(self, tier, ctx):
        """Submit the tier's action; returns {} when accepted, None when refused or impossible."""
        desk, text, target, ad = self._desk_fn(), ctx["text"], ctx["target"], ctx["ad"]
        place = _square()
        try:
            if tier == "hediye":  # the wallet top-up rides on the give and lands when it is applied
                amount = min(ctx["tl"], GIFT_MAX)
                cmd = target and {"type": "give", "name": target, "amount": amount, "kredi": outside.Credit(amount)}
            elif tier == "telefon":
                cmd = text and target and {"type": "phone", "name": target,
                                           "text": f"{ad}: {text}"[:outside.SAY_MAX]}
            elif tier == "not":
                cmd = text and target and {"type": "show", "names": [target], "text": _fit(
                    "Kapının önünde bir not: «", text, outside.SHOW_MAX)}
            elif tier == "hava" and ctx["weather"]:
                cmd = {"type": "weather", "weather": ctx["weather"]}
            elif tier in ("gok", "hava"):  # a weather tier without a keyword acts as the sky voice
                cmd = text and {"type": "event", "place": place,
                                "text": _fit("Gökten bir ses duyuldu: «", text, outside.EVENT_MAX)}
            elif tier == "kutlama":
                body = _fit(f"{ad} adına kutlama: «", text, outside.EVENT_MAX) if text else f"{ad} adına kutlama!"
                cmd = {"type": "event", "kind": "kutlama", "place": place, "text": body}
            else:  # felaket: no place, so the whole town is in danger
                cmd = {"type": "event", "kind": "tehlike", "text": DISASTERS[ctx["disaster"] or "deprem"]}
            return {} if cmd and desk.submit(cmd)[0] else None
        except Exception:  # an odd roster must not lose the donation
            return None

    def _finish(self, item, tier, ctx, done):
        desk = self._desk_fn()
        text = ctx["text"] if ctx else _commands(item["raw"])[2]
        text = None if not text or profane(text) else text
        ses = None
        if text and item["tl"] >= VOICED_MIN_TL:
            lid = voice.VOICE.register(SPEAKER, text, "say")
            ses = {"name": SPEAKER, "line": lid} if lid else None
        hedef = ctx["target"] if ctx and tier in ("telefon", "not", "hediye") else None
        entry = {"type": "bagis", "platform": item["platform"], "tur": item["tur"], "ad": item["ad"],
                 "tutar_tl": item["tl"], "kademe": tier, "mesaj": text, "hedef": hedef, "ses": ses}
        if tier == "felaket":
            entry["olay"] = DISASTERS[(ctx and ctx["disaster"]) or "deprem"]
        desk.feed_add(entry)
        if tier != "tesekkur":
            self._flush(desk)


    # -- readers -----------------------------------------------------------------------------
    def state(self):
        with self._lock:
            self.drain()
            yt = self.readers["youtube"].state()
            # ponytail: the flat YouTube keys are the older /bagis contract; drop them once the page reads platformlar
            return {**yt, "kademeler": [dict(t) for t in TIERS], "komutlar": [dict(k) for k in KOMUTLAR],
                    "platformlar": {"youtube": yt, "twitch": self.readers["twitch"].state(),
                                    "tiktok": {"acik": False, "hata": None}}}

    def stop(self):
        """Close every reader and write what still waits as thanks: a paid event is never lost."""
        with self._lock:
            for r in self.readers.values():
                r.stop()
            self._drain_stop.set()
            self._drain_stop, self._drainer = threading.Event(), None
            self._votes.clear()
            while self._queue:
                self._finish(self._queue.popleft(), "tesekkur", None, None)
