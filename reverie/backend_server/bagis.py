"""Live stream bridge: a paid event or a chat vote from YouTube, Twitch or TikTok becomes an owner action in town.

No model call: every tier and every chat command maps to an action that already exists (phone, show, event,
weather, give). The platform readers (canli_youtube, canli_twitch, canli_kick, canli_tiktok) turn their chat into one event shape,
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

import canli_kick
import canli_tiktok
import canli_twitch
import canli_youtube
import kur
import outside
import voice
from persona import places
from persona.turkce import fold

SPEAKER = "Gökten Ses"
PLATFORMS = {"youtube": "YouTube", "twitch": "Twitch", "kick": "Kick", "tiktok": "TikTok"}
TURLER = ("sohbet", "bagis", "abone", "hediye")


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
VIEWER_NAME_MAX = 24  # a viewer's name in a prompt or on screen
NAME_BANNED = ("sistem", "system", "admin", "moderator")  # folded; such a name is shown as ANON
# Free viewer text (rumor, !sor) is refused, never cut: a long run of digits, a handle, or markup-like signs
TEXT_BANNED_RE = re.compile(r'\d{7,}|@\w|[{}\[\]<>`"]')  # a quote could close the line and fake a speaker
RUMOR_MAX = 80  # characters of a rumor
RUMOR_BUF = 50  # waiting rumor candidates (one per viewer)
RUMOR_GAP_S = 30  # one rumor in town per this many seconds
RUMOR_VIEWER_S = 600  # one rumor per viewer per this many seconds
RUMOR_RESIDENT_S = 300  # a resident hears at most one rumor per this many seconds
ASK_MAX = 100  # characters of a !sor question
ASK_VIEWER_S = 180
ASK_RESIDENT_S = 120
ASK_GAP_S = 20
POLL_EVERY_S = 300  # a town poll opens this long after the last one (or after chat is first seen)
POLL_LIVE_S = 600  # chat seen within this long: the stream counts as live
POLL_WINDOW_S = 60
POLL_MIN_VOTES = 3
POLL_VOTERS_MAX = 5000
POLL_RESEND_S = 10  # the open poll is re-sent this often (a reloaded page gets its vote box back)
POLL_KEYS = ("1", "2", "3")
# Extra commands for the Ayarlar list (not votes of NEEDS)
SERBEST_KOMUTLAR = [
    {"ad": "sor", "etki": "!sor <sakin> <soru>: soru sakinin telefonuna düşer (Ayarlar'dan açılır)."},
    {"ad": "oylama", "etki": "!1 / !2 / !3: açık kasaba oylamasında oy (beş dakikada bir, bir dakika)."},
]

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
    """Micros of a currency -> kur.tl."""
    try:
        return kur.tl(int(amount_micros) / 1e6, currency)
    except (TypeError, ValueError):
        return 0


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


def viewer_name(name, residents=()) -> str:
    """A viewer's name fit for a prompt and the screen: NFKC, no format characters (zero-width, bidi),
    at most VIEWER_NAME_MAX characters. A name with ':' or a quote, one that folds to a resident's full or first
    name, or one that claims a role (NAME_BANNED as a word, also glued in CamelCase: "AdminBey") becomes ANON."""
    name = unicodedata.normalize("NFKC", name) if isinstance(name, str) else ""
    name = clean_name("".join(c for c in name if unicodedata.category(c) != "Cf"))[:VIEWER_NAME_MAX].strip()
    folded = fold(name)
    taken = {fold(r) for r in residents} | {fold(r).split()[0] for r in residents if r.split()}
    words = set(re.findall(r"[^\W\d_]+", folded)) | {fold(w) for w in re.findall(r"[A-ZÇĞİÖŞÜ][a-zçğıöşü]+", name)}
    if any(c in name for c in ':"\'“”‘’') or folded in taken or words & set(NAME_BANNED):
        return ANON
    return name or ANON


def viewer_text(text, limit):
    """Free viewer text for the town, or None: refused (never cut) beyond `limit`, profane or TEXT_BANNED_RE."""
    text = clean_text(text)
    return None if not text or len(text) > limit or profane(text) or TEXT_BANNED_RE.search(text) else text


def _gap_open(times, key, now, gap):
    return times.get(key) is None or now - times[key] >= gap


def _remember(times, key, now, cap=VIEWERS_MAX):
    """LRU of key -> time."""
    times[key] = now
    times.move_to_end(key)
    while len(times) > cap:
        times.popitem(last=False)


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
        self.soylenti = self.sor = False  # viewer text into town: off until the owner turns it on
        self._rumors = collections.OrderedDict()  # viewer -> {ad, text, platform}
        # "rumor" | "ask" | (what, who) -> last time, for the rumor and !sor gaps; an entry is written only on success (a few a
        # minute), so the LRU keeps every one far past the longest gap
        self._gaps = collections.OrderedDict()
        self._poll, self._poll_t, self._last_chat, self._poll_last = None, None, None, None
        self._drainer = None
        self._drain_stop = threading.Event()
        self.readers = {"youtube": canli_youtube.YouTube(self), "twitch": canli_twitch.Twitch(self),
                        "kick": canli_kick.Kick(self), "tiktok": canli_tiktok.TikTok(self)}

    # -- events ------------------------------------------------------------------------------
    def olay(self, ev):
        """One event from any reader: {platform, ad, tutar_tl, mesaj, tur}. Returns (kademe or komut, info):
        info is "queued?" for a paid event and a Turkish line for a chat line."""
        platform = ev.get("platform") if ev.get("platform") in PLATFORMS else "youtube"
        if ev.get("tur") == "sohbet":
            return self.chat(platform, ev.get("kimlik") or ev.get("ad"), ev.get("mesaj"), ev.get("ad"))
        try:
            tl = max(0, int(ev.get("tutar_tl") or 0))
        except (TypeError, ValueError):
            tl = 0
        tur = ev.get("tur") if ev.get("tur") in TURLER else "bagis"
        return self._take(self._name(ev.get("ad")), tl, ev.get("mesaj"), platform, tur)

    def donate(self, ad, amount_micros, currency, mesaj, platform="youtube"):
        """A money donation in micros of a currency: (tier name, queued?)."""
        return self._take(self._name(ad), to_tl(amount_micros, currency), mesaj, platform, "bagis")

    def _name(self, raw):
        return viewer_name(raw, list(self._desk_fn().roster()))

    def ayarla(self, soylenti=None, sor=None):
        """The owner's kill switches; turning rumors off drops the waiting ones at once."""
        with self._lock:
            if sor is not None:
                self.sor = sor
            if soylenti is not None:
                self.soylenti = soylenti
                if not soylenti:
                    self._rumors.clear()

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
    def chat(self, platform, kimlik, mesaj, ad=None):
        """A chat line: a known `!komut` is one vote, `!1`-`!3` a poll vote, `!sor` a question, any other line a
        rumor candidate. `kimlik` is the platform's account id where it has one (a display name can be changed
        at will). Returns (komut or "", Turkish result line)."""
        text = clean_text(mesaj)
        now, who = self._clock(), (platform, str(kimlik or "")[:NAME_MAX * 2])
        m = re.match(r"!(\w+)\s*(.*)", text)
        word = fold(m.group(1)) if m else ""
        with self._lock:
            self._last_chat = now
            self._poll_t = now if self._poll_t is None else self._poll_t
            self.drain()
            if word in POLL_KEYS:
                return self._poll_vote(who, int(word))
            if word == "sor":
                return self._ask(platform, who, self._name(ad or kimlik), m.group(2))
            komut, arg = self._parse(text)
            if not komut:
                return self._rumor_take(platform, who, self._name(ad or kimlik), text)
            if not _gap_open(self._viewers, who, now, CHAT_GAP_S):
                return komut, f"Çok sık; {CHAT_GAP_S} saniyede bir komut."
            _remember(self._viewers, who, now)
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
                platform = collections.Counter(p for p, _ in vote["voters"]).most_common(1)[0][0]
                if self._free_effect(komut, arg, platform, f"{len(vote['voters'])} izleyici"):
                    self._last_free = now  # the paid gap stays as it was: a vote never makes a donor wait
                return

    def _free_effect(self, komut, arg, platform, ad, tur="sohbet"):
        """A fixed template only: the viewers' own words never reach the town."""
        desk = self._desk_fn()
        if komut == "hava":
            cmd = {"type": "weather", "weather": arg}
        elif komut == "selam":
            cmd = {"type": "phone", "name": arg, "text": "Uzaklardan bir mesaj: Birkaç kişi sana selam söylüyor!",
                   "izleyici": True}
        elif komut == "kutlama":
            cmd = {"type": "event", "kind": "kutlama", "place": _square(), "text": "Kasaba oyladı: meydanda kutlama var!"}
        else:
            others = [n for n in desk.roster() if n != arg] or [arg]
            cmd = {"type": "show", "names": [self._rng.choice(others)],
                   "text": f"Kulağına bir dedikodu çalındı: kasabada {arg} hakkında fısıldaşılıyor."}
        if not self._submit(desk, cmd):
            return False
        self._band(desk, platform, tur, ad, komut,
                   None if komut in ("hava", "kutlama") else arg)
        return True

    def _submit(self, desk, cmd):
        try:
            return bool(desk.submit(cmd)[0])
        except Exception:
            return False

    def _band(self, desk, platform, tur, ad, kademe, hedef=None, mesaj=None):
        """One feed line for the page's band (bagis_script.html), then apply what was queued."""
        desk.feed_add({"type": "bagis", "platform": platform, "tur": tur, "ad": ad, "tutar_tl": None,
                       "kademe": kademe, "mesaj": mesaj, "hedef": hedef, "ses": None})
        self._flush(desk)

    # -- rumors: a free chat line a resident overhears (owner switch, off by default) -----------
    def _rumor_take(self, platform, who, ad, text):
        text = None if text.startswith("!") else viewer_text(text, RUMOR_MAX)
        if (not self.soylenti or text is None
                or not _gap_open(self._gaps, ("rumor_by", who), self._clock(), RUMOR_VIEWER_S)
                or any(fold(c["text"]) == fold(text) for w, c in self._rumors.items() if w != who)):
            return "", "Komut değil; sohbet köye gitmez."
        self._rumors.pop(who, None)
        self._rumors[who] = {"ad": ad, "text": text, "platform": platform}
        while len(self._rumors) > RUMOR_BUF:
            self._rumors.popitem(last=False)
        self._wake()
        return "soylenti", "Söylenti adayı alındı."

    def _rumor_turn(self):
        """Every RUMOR_GAP_S: a random waiting viewer's line reaches one random resident who heard none lately."""
        now, desk = self._clock(), self._desk_fn()
        if not self.soylenti or not self._rumors or not _gap_open(self._gaps, "rumor", now, RUMOR_GAP_S):
            return
        roster = desk.roster()
        if not roster:
            self._rumors.clear()  # nobody to hear them: nothing waits, the timer may stop
        free = [n for n in roster if _gap_open(self._gaps, ("rumor_to", n), now, RUMOR_RESIDENT_S)]
        if not free:
            return
        who = self._rng.choice(list(self._rumors))
        c, target = self._rumors.pop(who), self._rng.choice(free)
        if self._submit(desk, {"type": "show", "names": [target], "text": f'{c["ad"]} diyor ki: "{c["text"]}"'}):
            for key in ("rumor", ("rumor_by", who), ("rumor_to", target)):
                _remember(self._gaps, key, now)
            self._band(desk, c["platform"], "izleyici", c["ad"], "soylenti", target, c["text"])

    # -- !sor: one viewer's question on a resident's phone (owner switch, off by default) -------
    def _ask(self, platform, who, ad, rest):
        if not self.sor:
            return "sor", "!sor kapalı."
        now, desk = self._clock(), self._desk_fn()
        roster = desk.roster()
        target = find_target(rest, list(roster))
        said = [fold(w).lstrip("@").split("'")[0] for w in rest.split()]  # "@Ad Soyad soru", "Ad'a soru"
        name = fold(target).split() if target else [None]
        words = len(name) if said[:len(name)] == name else 1 if said[:1] == name[:1] else 0
        question = viewer_text(" ".join(rest.split()[words:]), ASK_MAX) if words else None
        if not question:
            return "sor", f"Biçim: !sor <sakin> <soru> (en çok {ASK_MAX} karakter, filtreden geçmeli)."
        if not _gap_open(self._gaps, ("ask_by", who), now, ASK_VIEWER_S):
            return "sor", f"Çok sık; {ASK_VIEWER_S // 60} dakikada bir soru."
        inbox = getattr(roster[target].scratch, "phone_inbox", None) or []
        line = f'{"Bir izleyici" if ad == ANON else "İzleyici " + ad} soruyor: "{question}"'
        if (not _gap_open(self._gaps, ("ask_to", target), now, ASK_RESIDENT_S)
                or not _gap_open(self._gaps, "ask", now, ASK_GAP_S) or len(line) > outside.SAY_MAX
                or desk.queued("phone", target) or any(m.get("izleyici") == "sor" for m in inbox)
                or not self._submit(desk, {"type": "phone", "name": target, "text": line, "izleyici": "sor"})):
            return "sor", "Şu an soru gönderilemiyor; biraz sonra tekrar dene."
        for key in (("ask_by", who), ("ask_to", target), "ask"):
            _remember(self._gaps, key, now)
        self._band(desk, platform, "izleyici", ad, "sor", target, question)
        return "sor", "Soru gönderildi."

    # -- town poll: three fixed effects, !1/!2/!3, one vote per account ---------------------------
    def _poll_turn(self):
        """On every drain: open a poll when it is time, send it when it changed (or every POLL_RESEND_S), close it."""
        now = self._clock()
        live = self._last_chat is not None and now - self._last_chat < POLL_LIVE_S
        if self._poll is None and live and self._poll_t is not None and now - self._poll_t >= POLL_EVERY_S:
            self._poll_open(now)
        p = self._poll
        if p is None:
            return
        if not p["closed"] and now - p["t"] >= POLL_WINDOW_S:  # closed holds the winner, (None,) * 3 for none
            counts = collections.Counter(p["votes"].values())
            best = [o for i, o in enumerate(p["opts"]) if counts[i] == max(counts.values(), default=0)]
            p["closed"] = self._rng.choice(best) if len(p["votes"]) >= POLL_MIN_VOTES else (None,) * 3
            p["dirty"] = True
        if p["dirty"] or (not p["closed"] and now - p["sent"] >= POLL_RESEND_S):
            self._poll_push(now)
        if p["closed"]:
            self._poll_finish(now)

    def _poll_open(self, now):
        self._poll_t = now
        roster = list(self._desk_fn().roster())
        if not roster:
            return
        gossip, hello = self._rng.choice(roster), self._rng.choice(roster)
        table = {"kutlama": (None, "Meydanda kutlama"), "hava": ("yağmurlu", "Yağmur yağsın"),
                 "dedikodu": (gossip, f"{gossip} hakkında dedikodu"), "selam": (hello, f"{hello} selam alsın")}
        opts = [o for o in table if o != self._poll_last]
        while len(opts) > len(POLL_KEYS):
            opts.remove(self._rng.choice(opts))
        self._poll = {"t": now, "opts": [(o, *table[o]) for o in opts], "votes": {}, "closed": False, "dirty": True,
                      "sent": now}

    def _poll_vote(self, who, n):
        p = self._poll
        if p is None or p["closed"] or n > len(p["opts"]):
            return "", "Şu an açık oylama yok."
        if who not in p["votes"] and len(p["votes"]) >= POLL_VOTERS_MAX:
            return "oy", "Oylama dolu."
        p["votes"][who], p["dirty"] = n - 1, True  # sent on the next tick
        return "oy", f"Oy alındı: {n}."

    def _poll_push(self, now):
        p = self._poll
        counts = collections.Counter(p["votes"].values())
        p["sent"], p["dirty"] = now, False
        self._desk_fn().feed_add({
            "type": "bagis", "platform": None, "tur": "oylama", "ad": "Kasaba oylaması", "tutar_tl": None,
            "kademe": "oylama", "mesaj": None, "hedef": None, "ses": None,
            "oylama": {"acik": not p["closed"], "kalan": max(0, round(POLL_WINDOW_S - (now - p["t"]))),
                       "secenekler": [{"no": i + 1, "ad": label, "oy": counts[i]} for i, (_, _, label) in enumerate(p["opts"])]}})

    def _poll_finish(self, now):
        """Apply the winner when no paid event waits and the paid gap is open (a vote never makes a donor wait)."""
        p, desk = self._poll, self._desk_fn()
        komut, arg, _ = p["closed"]
        ad = f"Kasaba oylaması · {len(p['votes'])} oy"
        if komut and (self._queue or not self._ready()):
            return
        self._poll = None
        if komut and self._free_effect(komut, arg, None, ad, "oylama"):  # a poll is every platform's
            self._poll_last, self._last_free = komut, now
        elif p["votes"]:  # too few votes, or the effect was refused; no line for an empty poll
            self._band(desk, None, "oylama", ad, "oylama_yok")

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
            self._poll_turn()
            self._rumor_turn()
            if self._queue or self._votes or self._poll is not None or (self.soylenti and self._rumors):
                self._wake()
            else:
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
                if cmd and desk.submit(cmd)[0]:  # the resident also learns who sent it (for the thank-you)
                    who = "Bir izleyici" if ad == ANON else f"{ad} adlı bir izleyici"
                    self._submit(desk, {"type": "show", "names": [target],
                                        "text": f"{who} sana {amount} TL hediye gönderdi."})
                    return {}
                return None
            elif tier == "telefon":
                cmd = text and target and {"type": "phone", "name": target, "izleyici": True,
                                           "text": f"{ad}: {text}"[:outside.SAY_MAX]}
            elif tier == "not":
                cmd = text and target and {"type": "show", "names": [target], "text": _fit(
                    "Kapının önünde bir not: «", text, outside.SHOW_MAX, f"» (imza: {ad})")}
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
            return {**yt, "kademeler": [dict(t) for t in TIERS], "komutlar": [dict(k) for k in KOMUTLAR], "kur": kur.state(),
                    "platformlar": {name: r.state() for name, r in self.readers.items()},
                    "serbest_komutlar": [dict(k) for k in SERBEST_KOMUTLAR], "soylenti": self.soylenti, "sor": self.sor}

    def stop(self):
        """Close every reader and write what still waits as thanks: a paid event is never lost."""
        with self._lock:
            for r in self.readers.values():
                r.stop()
            self._drain_stop.set()
            self._drain_stop, self._drainer = threading.Event(), None
            self._votes.clear()
            self._rumors.clear()
            self._poll = None
            while self._queue:
                self._finish(self._queue.popleft(), "tesekkur", None, None)
