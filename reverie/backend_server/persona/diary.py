"""Resident diaries: one first-person Turkish entry per simulated day, written at bedtime.

Entries are {"date": "YYYY-MM-DD", "time": "HH:MM", "text": str}, oldest first, at most one
per date (a second write for a date replaces it). They live on persona.diary_entries and in
<persona folder>/bootstrap_memory/diary.json. Leaf module: no import of the rest of persona
(the prompt reads the day ledger lazily).
"""

import datetime
import json
import re

from persona import belief, character, goals, recall
from persona.turkce import low
from utils.file_utils import atomic_write_json

MAX_CHARS = 900        # one stored entry
YESTERDAY_CHARS = 400  # what the next day remembers of it
TRACE_DAYS = 3         # days before yesterday whose first sentence the memory block keeps
TRACE_CHARS = 300      # all of them together
MAX_DOUBTS = 3         # unsure heard things put to the resident for the night's weighing
MAX_TRIES = 3          # model calls for one night's entry, then the code-built line
NIGHT_SHIFT = datetime.timedelta(hours=12)  # as _dream: 01:00 still belongs to the night before

FALLBACK = ("Bugün günlüğüme uzun uzun yazamadım; gün her zamanki gibi geçti, "
            "yorgunum ve yarını bekliyorum.")

_TR_WORDS = frozenset((
    "ve bir bu için ile da de ama çok ben benim bugün yarın gibi sonra kadar daha olarak biraz "
    "hiç ne mi mı oldu geldi gitti sabah akşam gün yine çünkü ki ise şimdi hala hâlâ bence "
    "biz bizim onu ona onun var yok değil").split())
_EN_WORDS = frozenset((
    "the and i was to of a in my with that it for but today tomorrow felt we is are had have "
    "this on at me you he she they then so not be about after before").split())
_TR_LETTERS = set("çğıöşüÇĞİÖŞÜ")
_WORD = re.compile(r"[A-Za-zÇĞİıÖŞÜçğöşü]+")
_MARKUP = re.compile(r"<[^>]*>|[*#`]")


def looks_english(text):
    """True when more of the text's words are common English function words than Turkish ones."""
    words = _WORD.findall(str(text))
    tr = sum(1 for w in words if low(w) in _TR_WORDS)
    en = sum(1 for w in words if w.lower() in _EN_WORDS)
    return en > tr


def night_key(when):
    """The simulated day a night belongs to, 'YYYY-MM-DD' (bed at 23:00 and 01:00 agree)."""
    return (when - NIGHT_SHIFT).date().isoformat()


def _norm(text):
    return " ".join(str(text).split())


def _trim(text, limit):
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def clean(text):
    """Plain text of at most MAX_CHARS: markup characters and tags gone, whitespace single."""
    return _trim(_norm(_MARKUP.sub("", str(text))), MAX_CHARS)


def usable(raw, prompt=""):
    """The entry text of a model answer, or None when it is unusable: empty, JSON instead of
    prose, mostly not Turkish, in assistant mode (character.breaks) or a copy of the prompt."""
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text or text[0] in "{[" or text.startswith("```"):
        return None
    try:
        if isinstance(json.loads(text), (dict, list)):
            return None
    except ValueError:
        pass
    flat, asked = _norm(text), _norm(prompt)
    if asked and (flat in asked or asked[:80] in flat):
        return None
    words = _WORD.findall(text)
    if looks_english(text) or (not any(low(w) in _TR_WORDS for w in words)
                               and len(words) >= 5 and not _TR_LETTERS & set(text)):
        return None
    if character.breaks(text):
        return None
    return clean(text) or None


def entry_for(entries, date):
    return next((e for e in entries if e.get("date") == date), None)


def add(entries, date, when, text):
    """Put the day's entry in (a second write for the date replaces it); keeps the list
    oldest first. Returns the stored entry."""
    entry = {"date": date, "time": f"{when:%H:%M}", "text": clean(text)}
    entries[:] = sorted([e for e in entries if e.get("date") != date] + [entry],
                        key=lambda e: e["date"])
    return entry


def _valid(e):
    return isinstance(e, dict) and all(isinstance(e.get(k), str) for k in ("date", "time", "text"))


def load(path):
    """Entries from diary.json; a missing, broken or foreign file is an empty diary."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    entries = []
    for e in data if isinstance(data, list) else []:
        if _valid(e) and entry_for(entries, e["date"]) is None:
            entries.append({"date": e["date"], "time": e["time"], "text": clean(e["text"])})
    return sorted(entries, key=lambda e: e["date"])


def save(entries, path):
    atomic_write_json(path, list(entries))


def yesterday_text(entries, now):
    """The previous calendar day's entry, at most YESTERDAY_CHARS, else ''. Older ones are not
    carried."""
    if not now:
        return ""
    e = entry_for(entries, (now.date() - datetime.timedelta(days=1)).isoformat())
    return _trim(e["text"], YESTERDAY_CHARS) if e else ""


def recent_days(entries, now):
    """'DD.MM: first sentence' for each of the TRACE_DAYS days before yesterday that has an
    entry, oldest first, at most TRACE_CHARS in all; '' when there is none. Yesterday is left
    out: it already comes whole through yesterday_text."""
    if not now:
        return ""
    days = [(now.date() - datetime.timedelta(days=n)) for n in range(TRACE_DAYS + 1, 1, -1)]
    found = [(d, entry_for(entries, d.isoformat())) for d in days]
    found = [(d, e) for d, e in found if e and e.get("text")]
    if not found:
        return ""
    share = TRACE_CHARS // len(found) - 1  # one newline between lines
    lines = []
    for d, e in found:
        first = re.split(r"(?<=[.!?…])\s", _norm(e["text"]), maxsplit=1)[0]
        lines.append(_trim(f"{d:%d.%m}: {first}", share))
    return _trim("\n".join(lines), TRACE_CHARS)


_FORMAT = ("Cevap biçimi: önce günlük metni (düz metin). Sonra, yalnızca bugün gerçekten bir şey "
           "çıkardıysan, ayrı satırlarda en çok 2 not yaz: `NOT: <bugünden çıkardığın şey> (emin)` "
           "ya da `(emin değil)`. Yarına taşıdığın bir his varsa (kırgınlık, kaygı, sevinç), "
           "son satıra tek cümleyle `YARIN: <his> (iyi)` ya da `(kötü)` yaz.")
_FORMAT_DOUBTS = (" Emin olmadıklarının her biri için ayrı bir satır yaz: `TARTI <numara>: doğru | "
                  "yanlış | bilemiyorum — <kısa neden>`. Yalnızca bugün yaşadıklarına ve "
                  "gördüklerine bakarak tart.")


def doubts(persona):
    """The (at most MAX_DOUBTS) heard things the resident is not sure of: a source and a
    certainty below belief.BELIEVE_AT, newest first, then most poignant."""
    now = datetime.datetime.min
    found = []
    for n in recall.all_nodes(persona):
        try:
            unsure = bool(getattr(n, "source", None)) and float(n.certainty) < belief.BELIEVE_AT
        except (TypeError, ValueError):
            unsure = False
        if unsure and getattr(n, "description", None):
            created = n.created if isinstance(getattr(n, "created", None), datetime.datetime) else now
            found.append((created, getattr(n, "poignancy", 0) or 0, n))
    found.sort(key=lambda r: (r[0], r[1]), reverse=True)
    return [n for _, _, n in found[:MAX_DOUBTS]]


def build_diary_prompt(persona, doubted=None):
    """Turkish, first person, plain text; from saved state only (day ledger, feelings, mood,
    the visitor talk), so a stateless provider can write it too. doubted: the numbered doubts
    (doubts(persona) when None); the answer's TARTI lines refer to them by number."""
    s = persona.scratch
    doubted = doubts(persona) if doubted is None else doubted
    out = ["Gün bitti, yatmak üzeresin. Bugün için günlüğüne birinci tekil kişiyle, Türkçe "
           "ve düz metin olarak 4-7 cümle yaz: bugün ne yaptın, kimle karşılaştın ve neler "
           "konuşuldu, nasıl hissettin, yarın ne yapmayı planlıyorsun. Günlük metninde JSON, "
           "başlık ya da madde işareti kullanma."]
    weather = getattr(s, "day_line", "")
    if isinstance(weather, str) and weather.strip():
        out.append("Günün havası: " + _norm(weather))
    facts = []
    try:
        from persona.prompt_template.claude_structure import day_ledger
        facts += [x[2:] if x.startswith("- ") else x for x in day_ledger(persona).splitlines()]
    except Exception:  # a leaf must not fail the night over its helper
        pass
    now = s.curr_time
    for t, x in getattr(persona, "_day_feelings", None) or []:
        if now and t.date() == now.date():
            facts.append(f"{t:%H:%M} hissettiğin: {x}")
    if facts:
        out.append("Bugünün kayıtları (İngilizce olabilir; günlüğü Türkçe yaz):\n"
                   + "\n".join(f"- {_trim(_norm(x), 160)}" for x in facts[-14:]))
    news = getattr(s, "town_news", None)
    news = [n for n in news if isinstance(n, str) and n.strip()][:2] if isinstance(news, list) else []
    if news:
        out.append("Kasabada bugün: " + " ".join(_trim(_norm(n), 160) for n in news))
    label = (getattr(persona, "_mood_seen", None) or (None,))[0]
    if label:
        from persona.emotions import TR_MOOD
        out.append(f"Şu anki ruh halin: {TR_MOOD.get(label, label)}")
    talk = getattr(s, "player_talk", None)
    from persona.visitor import plain  # the visitor's words must not close the quoted frame
    from persona.visitor import speaker
    lines = [f'{speaker(s, w)}: "{_trim(plain(t), 120)}"' for w, t in
             (x for x in talk if isinstance(x, (list, tuple)) and len(x) == 2)] \
        if isinstance(talk, list) else []
    if lines:
        out.append("Tanımadığın biriyle konuştun:\n" + "\n".join(lines[-4:]))
    aim = goals.night_line(persona)
    if aim:
        out.append(aim)
    if doubted:
        out.append("Emin olmadıkların:\n" + "\n".join(
            f"{i}. {belief.label(n.source, 1.0).split(',')[0]}: {_trim(_norm(n.description), 160)}"
            for i, n in enumerate(doubted, 1)))
    out.append(_FORMAT + (_FORMAT_DOUBTS if doubted else ""))
    return "\n\n".join(out)
