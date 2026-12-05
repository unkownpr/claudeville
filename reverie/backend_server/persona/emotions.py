"""
Emotions, mood, drives and relationships, powered by limbic
(https://github.com/fistu4088/limbic) and run on simulated time.

The persona says how events touched them in the "feelings" list of its step
reply, so no extra LLM call is needed. limbic turns those appraisals into
emotions that fade, a mood that drifts, loneliness and boredom that build up,
and per-person affection, trust and resentment.
"""

import datetime
import json
import os
import re

from limbic import Limbic, Store

import cli_interface as cli
from persona import needs

DB_PATH = ":memory:"  # ReverieServer points this at <sim_folder>/limbic.db

TR_MOOD = {
    "anguished": "çok acı içinde", "depressed": "çökkün", "sad": "üzgün",
    "glum": "keyifsiz", "neutral": "sakin", "content": "huzurlu",
    "cheerful": "neşeli", "happy": "mutlu", "elated": "coşkulu",
}
MOOD_EMOJI = {
    "anguished": "😣", "depressed": "😞", "sad": "😢", "glum": "😕", "neutral": "😐",
    "content": "🙂", "cheerful": "😊", "happy": "😄", "elated": "🤩",
}

_store = None
_minds = {}


def _now(persona):
    return persona.scratch.curr_time.timestamp()


def mind(persona):
    global _store
    name = persona.scratch.name
    if name not in _minds:
        if _store is None:
            _store = Store(DB_PATH)
        s = persona.scratch
        _minds[name] = Limbic(
            name,
            store=_store,
            temperament={
                "name": name,
                "description": f"{s.innate}. {s.learned}",
                **(getattr(s, "temperament", None) or {}),
            },
            clock=lambda: _now(persona),
        )
        # limbic.db is written every step, scratch only on save: a resumed run
        # can start behind the stored state, and limbic never advances backwards
        st = _minds[name].state
        st.t = min(st.t, _now(persona))
    return _minds[name]


def describe(persona, interlocutor=None):
    """Current inner state as prompt text, without limbic's assistant-style rules."""
    text = mind(persona).prompt(now=_now(persona), interlocutor=interlocutor)
    keep = [
        line for line in text.splitlines()
        if not line.startswith(("## ", "Hard rules", "<!--", "You may say"))
    ]
    return "\n".join(keep).strip()


def relation(persona, name):
    """limbic's (affection, trust, resentment) towards one person, or None when the persona has
    no relationship with them (nothing is created)."""
    rel = mind(persona).state.relationships.get(name)
    if not isinstance(rel, dict):
        return None
    return {k: float(rel.get(k) or 0.0) for k in ("affection", "trust", "resentment")}


def feel(persona, feelings, present=(), visitors=(), unsaid=None, answered=()):
    """Feed the persona's own appraisals into limbic; malformed items are skipped.

    present: townspeople with the persona right now; visitors: out-of-town
    people talking to them. Only a feeling about one of them is contact; a
    feeling about anyone or anything else is just a thought. unsaid: the one we
    are walking over to with a line not said yet; what it says to them is no feeling yet
    (_about_unsaid). answered: those who spoke to us this step or within ANSWER_WITHIN;
    "they did not answer" about them is not felt (_about_answered).
    """
    m = mind(persona)
    now = _now(persona)
    here = set(present) | set(visitors)
    _note_said(persona)
    for item in feelings or []:
        if not isinstance(item, dict):
            _log_dropped(persona, {}, "not an object")
            continue
        item = _english_event(item)
        why = _about_unsaid(item, unsaid) or _about_answered(item, answered) \
            or _silence_early(persona, item, here) or _felt_lately(persona, item)
        if why:
            _log_dropped(persona, item, why)
            continue
        target = item.get("target")
        target = str(target).strip() if isinstance(target, str) else ""
        absent = target not in here
        rel = m.state.relationships.get(target)
        kept = (rel["last_seen"], rel.get("interactions", 0)) if absent and rel else None
        if absent:
            item = {**item, "interaction": False}
        try:
            m.feel(_felt_strength(item), now=now, speaker=None if absent else target)
        except (TypeError, ValueError):
            _log_dropped(persona, item, "malformed")
            continue
        _log_feeling(persona, item)
        _note_day_feeling(persona, item)
        try:
            valence = float(item.get("valence") or 0)
        except (TypeError, ValueError):
            valence = 0.0
        persona._last_felt = (persona.scratch.curr_time, valence)
        if kept:
            # limbic stamps last_seen for any target; missing someone must not
            rel["last_seen"], rel["interactions"] = kept
        if target in present:
            # People you have met in town are people you can go and find
            m.note_channel(target, "in person", now)
            if not m.state.relationships[target].get("reachable"):
                m.set_relationship(target, reachable=True)


# What a feeling says was said to someone: run 24, 21:25:50 Maria walking over to Klaus
# filed "Klaus'a davet ettim, cevabını bilmiyorum"; the invitation was said at 21:26:30
# (hakem-kosu24 #3). Said, or its answer awaited: not "sormak istiyorum" (still to come)
# ... and "konuşmaya cesaret edebildiğim" about a line held and dropped (run 26, 11:28:20,
# hakem-kosu26 #4)
SAID_RE = re.compile(r"\b(davet|teklif|itiraf) ett(im|ik)\b|\b(sordum|söyledim|dedim|çağırdım)\b"
                     r"|\bdavetim|\bteklifim|cevap (vermedi|gelmedi)"
                     r"|\bcesaret (ett(im|iğim)|edebil(dim|diğim))\b"
                     r"|\bI (asked|told|said|invited)\b", re.I)
# "They did not answer": run 26, 18:25:40 Klaus's "Isabella hâlâ cevap vermedi" in the step
# her answer came (hakem-kosu26 #5). Not "net bir cevap vermedi": a vague answer is one
# ... and "Klaus'un cevap vermemesi" (run 27, 20:58:40); not "karşılık bulmadı" (an answer
# that did not amuse, 13:53:10)
# ... and "Klaus cevabını vermeden konuyu değiştirdi" (run 28, 18:00:40, felt on the spot
# in the step of her own new line, hakem-kosu28 #2); not one's own "cevabımı veremeden"
SILENCE_RE = re.compile(r"(?<!net bir )(?<!açık bir )\b(cevap|cevabı|cevabını|yanıt|yanıtı"
                        r"|yanıtını|karşılık) "
                        r"(vermedi\w*|vermiyor\w*|vermeme\w*|vermeyince|vermeyiş\w*|vermeden"
                        r"|vermeyip|gelmedi\w*|gelmiyor\w*|gelmeme\w*|gelmeyince)\b"
                        r"|\bsessiz kaldı\b", re.I)
ANSWER_WITHIN = datetime.timedelta(seconds=30)
# "They did not answer" is felt only once our last line to them is this old and they said
# nothing since: run 27, 18:58:10 Maria's "Klaus cevap vermedi" ten seconds after her
# question, his answer at 18:58:30; at a shared table a pause is longer (20:58:40, a 2 min
# 40 s pause at the pool table before "Vurdun mu?", hakem-kosu27 #4)
SILENCE_WAIT = datetime.timedelta(minutes=1)
SILENCE_WAIT_HERE = datetime.timedelta(minutes=3)


def _about_unsaid(item, unsaid):
    """Why a feeling about `unsaid` (walked over to, the line not said yet) is early, or
    "": it is about what was said to them."""
    if not unsaid or str(item.get("target") or "") != unsaid \
            or not SAID_RE.search(str(item.get("summary") or "")):
        return ""
    return f"about a line to {unsaid.split()[0]} not said yet"


def _about_answered(item, answered):
    """Why "they did not answer" about someone who just spoke to us is wrong, or ""."""
    target = str(item.get("target") or "")
    if not target or target not in set(answered or ()) \
            or not SILENCE_RE.search(str(item.get("summary") or "")):
        return ""
    return f"{target.split()[0]} answered within {ANSWER_WITHIN.seconds} s"


def _note_said(persona):
    """persona._said_last: {name: when} of our last line to each (Persona._said_to keeps
    only the last line; a line to the partner without an addressee is to them)."""
    at, to = getattr(persona, "_said_to", None) or (None, set())
    said = getattr(persona, "_said_last", None) or {}
    if at:
        partner = getattr(persona.scratch, "chatting_with", None)
        for name in set(to or ()) or ({partner} if partner else set()):
            if not said.get(name) or said[name] < at:
                said[name] = at
    persona._said_last = said
    return said


def last_heard(persona, name):
    """(when, line) of the last line `name` said to us (hear), or None."""
    lines = (getattr(persona, "_heard_from", None) or {}).get(name) or []
    return lines[-1] if lines else None


def last_talk(persona, name):
    """When we last talked with `name` (their last line to us or ours to them), or None."""
    heard = last_heard(persona, name)
    times = [x for x in (heard[0] if heard else None, _note_said(persona).get(name)) if x]
    return max(times) if times else None


def _silence_early(persona, item, here=()):
    """Why "they did not answer" is not (yet) true, or "": our last line to them is younger
    than SILENCE_WAIT (SILENCE_WAIT_HERE when they are with us), or they spoke to us after it."""
    target = str(item.get("target") or "")
    now = persona.scratch.curr_time
    if not target or not now or not SILENCE_RE.search(str(item.get("summary") or "")):
        return ""
    said = _note_said(persona).get(target)
    if not said:
        return ""
    first = target.split()[0]
    heard = last_heard(persona, target)
    if heard and heard[0] >= said:
        return f"{first} spoke after our line ({said:%H:%M:%S})"
    wait = SILENCE_WAIT_HERE if target in set(here or ()) else SILENCE_WAIT
    if now - said < wait:
        return f"our line to {first} was {int((now - said).total_seconds())} s ago"
    return ""


def waits_for_talk(item, said_to=()):
    """Is this appraisal read after the step's talk is synced: about one we said a line to
    this step (it may be held, _about_unsaid) or about someone not answering (their
    answer may come this very step, _about_answered)."""
    if not isinstance(item, dict):
        return False
    target = str(item.get("target") or "")
    return bool(target) and (target in set(said_to or ())
                             or bool(SILENCE_RE.search(str(item.get("summary") or ""))))


REPEAT_WINDOW = datetime.timedelta(minutes=60)
# One brush-off is one wound whatever it is called: run 28, Isabella's "Bu konuda pek konuşmak
# istemiyorum" (18:16) and "Belki yarın konuşuruz" (18:17) were Klaus's rebuff 18:16:30 and
# rejection 18:17:30, both at 0.8 (hakem-kosu28 #6). These labels are one event to the
# same-event-and-target dedupe of _felt_lately.
HURT_EVENTS = {"rebuff", "rejection", "hurt"}
# Felt at most once a day about the same person: the till wrote four
# "X paid, after the empty room" successes for Isabella in one day.
ONCE_A_DAY = ("success", "praise")

# Event labels the model writes in Turkish, as limbic's English events. limbic
# picks the emotion from valence/agency/prospective, so a label also brings
# the appraisal hints its English word implies (EVENT_HINTS).
TR_EVENTS = {
    "endişe": "worry", "kaygı": "worry", "korku": "fear", "teşekkür": "gratitude",
    "minnet": "gratitude", "şükran": "gratitude", "hayal kırıklığı": "disappointment",
    "utanç": "shame", "mahcubiyet": "embarrassment", "sevinç": "joy", "mutluluk": "joy",
    "neşe": "joy", "gurur": "pride", "rahatlama": "relief", "rahatlık": "relief",
    "üzüntü": "sadness", "keder": "sadness", "yalnızlık": "loneliness", "öfke": "anger",
    "kızgınlık": "anger", "sinir": "anger", "can sıkıntısı": "boredom", "sıkıntı": "boredom",
    "umut": "hope", "özlem": "longing", "heyecan": "excitement", "şaşkınlık": "surprise",
    "kıskançlık": "jealousy", "suçluluk": "guilt", "başarı": "success",
    "başarısızlık": "failure", "kayıp": "loss", "övgü": "praise", "hakaret": "insult",
    "şaka": "joke", "espri": "joke", "ret": "rejection", "reddedilme": "rejection",
    "davet": "invitation", "iyilik": "kindness", "şefkat": "tenderness", "sevgi": "affection",
    "hayranlık": "admiration", "merak": "curiosity", "gerginlik": "nervousness",
    "tedirginlik": "nervousness", "huzur": "contentment", "sıcaklık": "warmth",
    "borç": "debt", "aidiyet": "belonging", "cesaret": "courage", "hüzün": "sadness",
    # English labels limbic has no word for (run 9: "no limbic mapping")
    "doubt": "worry", "şüphe": "worry", "kuşku": "worry", "encounter": "attention",
    "karşılaşma": "attention", "pleasure": "joy", "zevk": "joy", "keyif": "joy",
    # run 11: six more labels limbic had no word for
    "teasing": "joy", "takılma": "joy", "forgetting": "guilt", "unutkanlık": "guilt",
    "dismissal": "rejection", "geri çevrilme": "rejection", "setback": "disappointment",
    "aksilik": "disappointment", "romance": "attraction", "romantizm": "attraction",
    "self-doubt": "worry", "self_doubt": "worry", "self doubt": "worry",
    "kendinden şüphe": "worry",
    # run 27: six more (hakem-kosu27 #7). limbic feels from valence/agency, the word is its
    # habituation and our dedupe key: obligation and rivalry about Maria (20:42, 21:00) are
    # two words, both felt
    "humor": "joke", "mizah": "joke", "conflict": "tension", "çatışma": "tension",
    "tartışma": "tension", "need": "belonging", "ihtiyaç": "belonging",
    "companionship": "warmth", "arkadaşlık": "warmth", "yoldaşlık": "warmth",
    "obligation": "nervousness", "yükümlülük": "nervousness", "sorumluluk": "nervousness",
    "rivalry": "excitement", "rekabet": "excitement",
}
KNOWN_EVENTS = set(TR_EVENTS.values()) | {
    "praise", "insult", "success", "failure", "loss", "worry", "joke", "rejection", "rebuff",
    "threat", "affection", "flirt", "thanks", "chat", "amusement", "frustration", "anger",
    "comfort", "crush", "awkwardness", "anticipation", "annoyance", "attraction", "tension",
    "attention",
}
EVENT_HINTS = {
    "worry": {"prospective": True}, "fear": {"prospective": True},
    "loss": {"loss": True}, "disappointment": {"blocked": True},
    "shame": {"agency": "self"}, "embarrassment": {"agency": "self"},
    "guilt": {"agency": "self"}, "gratitude": {"agency": "other"},
}
# Hints of the label as written, before it became limbic's word: a doubt is a
# worry about oneself (Klaus doubting his own paper)
_SELF, _TEASE = {"agency": "self"}, {"agency": "other", "humor": 0.4}
_ROMANCE, _DISMISS = {"agency": "other", "romance": 0.6}, {"agency": "other", "rebuff": True}
LABEL_HINTS = {"doubt": _SELF, "şüphe": _SELF, "kuşku": _SELF,
               # run 11: teasing and romance come from someone else, forgetting and
               # self-doubt from oneself, a dismissal is someone pulling back
               "teasing": _TEASE, "takılma": _TEASE, "romance": _ROMANCE,
               "romantizm": _ROMANCE, "dismissal": _DISMISS, "geri çevrilme": _DISMISS,
               "forgetting": _SELF, "unutkanlık": _SELF, "self-doubt": _SELF,
               "self_doubt": _SELF, "self doubt": _SELF, "kendinden şüphe": _SELF,
               # run 27: a joke is funny (limbic's amusement comes from humor)
               "humor": {"humor": 0.4}, "mizah": {"humor": 0.4}}
_warned_events: set = set()

# Target-less lows: "the cafe is empty" came back seven times a day as worry, endişe,
# loss and disappointment. A new one is dropped if it shares LOW_OVERLAP of its words
# with one felt within LOW_WINDOW, or with two felt today, whatever its label (run 21:
# the label let four through). A different worry (money) still counts.
LOW_WINDOW = datetime.timedelta(hours=3)
LOW_OVERLAP = 0.2
# "yok", "var", "gün", "hiç" are in every other low; with _shared's prefix rule "param yok,
# kira günü yaklaşıyor" was the empty cafe ("kimse yok, gün boşa geçiyor"), inceleme-b28 #1
_STOP = {"ve", "bu", "da", "de", "ama", "için", "diye", "beni", "bana", "çok", "biraz", "bir",
         "gibi", "daha", "ile", "hâlâ", "yok", "var", "gün", "hiç", "the", "and", "is", "my",
         "me", "of"}
# The body's lows (hunger, tiredness, the toilet) come back as the body does: a third
# hunger at dinner is no repeat of the morning's (inceleme-b28 #4)
BODY_LOW_RE = re.compile(r"\baç\b|açlı|acık|yorgun|uykusuz|uykum|bitkin|tuvalet|sidik|mide")
# A no-show filed about someone our wait ended for within CAME_WITHIN is no no-show
# (run 22, 20:41: "Isabella gelmedi" ten minutes after she handed over the cookies)
CAME_WITHIN = datetime.timedelta(hours=1)
# "Isabella (hâlâ) gelmedi", not "Klaus partiye kesin gelmedi" (he did not commit)
_NO_SHOW = r"(?:(?:hâlâ|yine|henüz|bugün|bir türlü|de|da|\d\S*)\s+)?(?:gelmedi|uğramadı|gelmeyince)"
# A polite no to the owner's offer is service, not a wound: run 23, four of Isabella's 19
# feelings were Klaus's "Kahve yok", "Kurabiye yok ... teşekkürler", "düşüneceğim" filed
# as rebuff, disappointment and rejection (hakem-kosu23 #6). Dropped (with a log line)
# when his lines to her within DECLINE_WITHIN say no politely and none of them is rude.
DECLINE_EVENTS = {"rejection", "rebuff", "disappointment"}
DECLINE_WITHIN = datetime.timedelta(minutes=5)
POLITE_NO_RE = re.compile(
    r"\bhayır\b[^.!?]{0,25}(teşekkür|sağ ?ol)|\byok\b[,\s]+(teşekkür|sağ ?ol)"
    r"|(?:^|[.!?]\s*)\w+\s+yok\b|düşüneceğim|düşünürüm|düşüneyim|bakarım|bakarız|bakacağım"
    r"|şimdilik (yok|kalsın|almayayım)|almayayım|\bgerek yok|\bkalsın\b|\bno,? thanks"
    r"|\bnot now\b"
    # run 25: "tok sayılırım", "bir dahakine kesin", "bugünlük yetti" (hakem-kosu25 #7)
    r"|\btok\b|\bdoydum\b|bir dahaki(ne| sefere)|bugünlük yet|\bbelki sonra\b"
    r"|\bsonra (alırım|yerim|içerim|alayım|yiyeyim|içeyim)\b", re.I)
# ... and a yes to it is no wound at all: "tok sayılırım. Yine de bir tane alıp"
# (taking one, not any "tamam": run logs 1-25 had 315 such lines)
YES_RE = re.compile(r"\byine de\b[^.!?]{0,30}\bal(ayım|ırım|ıp)\b"
                    r"|\bbir (tane|dilim|parça|fincan|bardak)\w*\s+al(ayım|ırım|ıp)\b", re.I)
# A plate offered by anyone (Maria's to Klaus, run 25, 16:21) is no service but is a plate
FOOD_RE = re.compile(r"\b(?:" + "|".join(needs.MEAL_WORDS + needs.FOOD_WORDS
                                         + needs.SNACK_WORDS + needs.DRINK_WORDS)
                     + r"|ikram)", re.I)
# Rude, not "X yeter" (enough X), "karışmam" or "chat beni bırakmadı" (run logs 1-23)
RUDE_RE = re.compile(
    r"(beni|bizi) rahat bırak|rahat bırak\w* (beni|bizi)|\bbeni bırak\b|başımdan|\bkarışma\b"
    r"|\bsus\b|\bkes (artık|şunu|sesini)|defol|\b(bana|sana) ne\s*([!?.,]|$)|yeter artık"
    r"|artık yeter|bıktım|sıktın|ısrar etme|aptal|salak|saçmalama\b|saçmalıyorsun|çek git"
    r"|leave me alone|shut up"
    # her coffee or food run down: "Kahven berbat olmuş, yok teşekkürler" (inceleme-b30 #6)
    r"|\b(kahve|çay|yemek|yemeğ|kurabiye|tost|sandviç|pasta|tatlı)\w*\s+(\w+\s+)?"
    r"(berbat|iğrenç|rezalet|kötü)", re.I)
# A no to an invitation or a plan is no service: "Partiye gelemem, bakarım", "bu akşam
# başka planım var" (inceleme-b30 #6); the owner's disappointment there is real. Coming is
# "gel", "gelemem", "gelmeyeceğim", "gelirim", not "iyi gelir", "hoş geldin" (inceleme-b31 #3)
NOT_SERVICE_RE = re.compile(
    r"\b(parti|pub|davet|plan|oyun|film|maç|buluş|gel\b|gele?me|gelemi|gelmiyor|geleceğ(im|iz)"
    r"|gelir(im|iz|sin|siniz|sen|seniz)\b|gelir\s+mi|geliyor(um|uz)\b|gelebilir\s+mi)", re.I)
HEARD_KEPT = 5  # lines per speaker kept for the check above
# limbic weighs a feeling by valence and intensity both, so a mild worry (-0.3,
# 0.4) left sadness at 0.03-0.06 and nobody below "sakin" after 11 bad things.
# 1.5 still left Isabella "sakin" (p -0.084 against glum's -0.10) after an empty
# afternoon and a missing 60 TL in run 9; tests/test_yasam_tur9b replays that day.
NEGATIVE_GAIN = 2.0
# The good mirror of the lows above: "Maria came, a customer at last" was felt four
# times a day as relief, pleasure and praise. Same words about the same person
# within POSITIVE_WINDOW count once (see _positive_repeat).
POSITIVE_FAMILY = {"relief", "joy", "praise", "warmth", "contentment", "pleasure"}
POSITIVE_WINDOW = datetime.timedelta(hours=3)
# What was felt today, for the night's dream (time, summary)
DAY_FEELINGS = 8


def _english_event(item):
    """The item with its event label in limbic's English and the hints it implies."""
    event = " ".join(str(item.get("event") or "").lower().split())
    english = TR_EVENTS.get(event, event)
    if english and english not in KNOWN_EVENTS and english not in _warned_events:
        _warned_events.add(english)
        cli.print_warning(f"  feeling label '{english}' has no limbic mapping")
    out = {**item, "event": english} if english else dict(item)
    for key, value in {**EVENT_HINTS.get(english, {}), **LABEL_HINTS.get(event, {})}.items():
        out.setdefault(key, value)
    return out


def _felt_strength(item):
    """What limbic gets: a negative feeling weighs at least its own intensity."""
    try:
        valence = float(item.get("valence") or 0)
        intensity = float(item.get("intensity") or 0)
    except (TypeError, ValueError):
        return item
    if valence >= 0:
        return item
    return {**item, "intensity": min(1.0, intensity * NEGATIVE_GAIN),
            "valence": -min(1.0, max(-valence, intensity))}


def _words(summary):
    return {w[:4] for w in re.findall(r"\w+", summary) if w not in _STOP and len(w) > 1}


def _shared(words, other):
    """Words in both, each word matched once; a three-letter word matches the longer one
    it starts ("boş"/"boşa")."""
    left = set(other)
    for x in sorted(words, key=len, reverse=True):
        y = x if x in left else next((y for y in sorted(left) if min(len(x), len(y)) == 3
                                      and (x.startswith(y) or y.startswith(x))), None)
        if y is not None:
            left.discard(y)
    return len(other) - len(left)


def _like(words, other):
    shared = _shared(words, other)
    return shared >= 2 and shared / max(1, min(len(words), len(other))) >= LOW_OVERLAP


def _low_repeat(persona, item, when):
    """Why a target-less negative is the same low as recent ones, or "": like one felt
    within LOW_WINDOW, or like two already felt today. The summary decides, not the label.

    Run 21: Isabella's empty cafe came back as worry, boredom, loneliness and loneliness
    (08:04-19:13); different labels let it through (hakem-kosu21 #8)."""
    try:
        negative = float(item.get("valence") or 0) < 0
    except (TypeError, ValueError):
        negative = False
    if item.get("target") or not negative:
        return ""
    summary = " ".join(str(item.get("summary") or "").lower().split())
    words = _words(summary)
    # The window is hours (a low at 23:50 is still there at 00:30); the twice rule is today
    recent = [(t, w, felt) for t, w, felt in getattr(persona, "_low_recent", [])
              if t <= when and (when - t < LOW_WINDOW or t.date() == when.date())]
    today = [x for x in recent if x[0].date() == when.date()]
    why = ""
    if any(when - t < LOW_WINDOW and _like(words, w) for t, w, _ in recent):
        why = "like a recent low feeling"
    elif not BODY_LOW_RE.search(summary) \
            and sum(1 for _, w, felt in today if felt and _like(words, w)) >= 2:
        why = "felt twice today already"
    # A dropped one still counts as felt within the window: the worry is still there
    persona._low_recent = recent + [(when, words, not why)]
    return why


def _came_after_all(persona, item, when):
    """Why a negative "X gelmedi" is false, or "": our wait for X ended with X here within
    CAME_WITHIN (Persona._wait_ended). Run 22: Maria's wait caption outlived Isabella's
    visit and the model filed the no-show at 20:41 (hakem-kosu22 #1). Not any time X was
    in the room: Klaus and Maria in the common room at 14:40, his 15:00 wait for her in
    the library was a real no-show (inceleme-b29 #2)."""
    try:
        negative = float(item.get("valence") or 0) < 0
    except (TypeError, ValueError):
        negative = False
    summary = " ".join(str(item.get("summary") or "").lower().split())
    if not negative or not summary:
        return ""
    for name, seen in (getattr(persona, "_wait_ended", None) or {}).items():
        first = re.escape(str(name).split()[0].lower())
        if when - seen <= CAME_WITHIN and re.search(
                rf"\b{first}\S*\s+{_NO_SHOW}", summary):
            return f"{name.split()[0]} came, the wait for them ended at {seen:%H:%M}"
    return ""


def _polite_no(persona, item, when):
    """Why a rejection, rebuff or disappointment (or a feeling marked rebuff) about someone
    is no wound, or "": their last lines to us (within DECLINE_WITHIN) turned an offer down
    politely, put it off or said yes (POLITE_NO_RE, YES_RE), none rudely and none about an
    invitation or a plan (RUDE_RE, NOT_SERVICE_RE), and the offer was our service (we are
    in the place we own) or something to eat or drink (FOOD_RE: anyone's plate, run 25
    16:21). Maria's "pub teklifime net bir cevap vermemesi" is a plan (run 23, 12:39);
    at the pub "Yok, teşekkürler" with nothing named is not the owner's service
    (inceleme-b30 #6)."""
    event = str(item.get("event") or "").lower().strip()
    target = str(item.get("target") or "")
    if (event not in DECLINE_EVENTS and not item.get("rebuff")) or not target:
        return ""
    lines = [text for t, text in (getattr(persona, "_heard_from", None) or {}).get(target, [])
             if datetime.timedelta(0) <= when - t <= DECLINE_WITHIN]
    if not lines or any(RUDE_RE.search(x) or NOT_SERVICE_RE.search(x) for x in lines) \
            or not any(POLITE_NO_RE.search(x) or YES_RE.search(x) for x in lines):
        return ""
    owns = (getattr(persona.scratch, "job", None) or {}).get("owns") or []
    place = getattr(persona.scratch, "act_address", None) or ""
    if not any(p in place for p in owns) and not any(FOOD_RE.search(x) for x in lines):
        return ""
    return f"a polite no from {target.split()[0]} to an offer"


def _felt_lately(persona, item):
    """Why this is not a new event, or "": the same feeling within the hour (same
    words, or the same event about the same target); success/praise about someone
    once a day; a low or good feeling like a recent one (_low_repeat, _positive_repeat).

    After a compaction Klaus filed "Maria kahvemi getirdi..." again eleven
    minutes later, and limbic counted the kindness twice. The dedupe lives
    here, not in the prompt: told "only once", the model stopped feeling.
    """
    when = persona.scratch.curr_time
    if not when:
        return ""
    target = str(item.get("target") or "")
    summary = " ".join(str(item.get("summary") or "").lower().split())
    event = str(item.get("event") or "").lower().strip()
    keys = []
    if summary:
        keys.append(("said", target, summary))
    if event and target:
        # Without a target the event alone says too little: "worry: the cafe
        # is empty" then "worry: the rent" are two things
        keys.append(("event", target, "rebuff" if event in HURT_EVENTS else event))
    if event in ONCE_A_DAY and target:
        keys.append(("day", target, event, when.date()))
    recent = {k: t for k, t in getattr(persona, "_felt_recent", {}).items()
              if (k[3] == when.date() if k[0] == "day" else when - t < REPEAT_WINDOW)}
    persona._felt_recent = recent
    came = _came_after_all(persona, item, when) or _polite_no(persona, item, when)
    if came:
        return came
    hit = next((k for k in keys if k in recent), None)
    if hit:
        return {"said": "same words within the hour", "event": "same event and target "
                "within the hour", "day": "once a day about them"}[hit[0]]
    low = _low_repeat(persona, item, when)
    if low:
        return low
    if _positive_repeat(persona, item, when, target):
        return "like a recent good feeling about them"
    for k in keys:
        recent[k] = when
    return ""


def _positive_repeat(persona, item, when, target):
    """A good feeling of POSITIVE_FAMILY about someone, like one felt about them within
    POSITIVE_WINDOW (LOW_OVERLAP of the words): "Maria came" again, not a new joy.

    Family and target alone flattened Maria's crush on Klaus (joke, warmth, praise).
    """
    try:
        positive = float(item.get("valence") or 0) > 0
    except (TypeError, ValueError):
        positive = False
    if not (target and positive and str(item.get("event") or "") in POSITIVE_FAMILY):
        return False
    words = _words(" ".join(str(item.get("summary") or "").lower().split()))
    recent = [(t, who, w) for t, who, w in getattr(persona, "_good_recent", None) or []
              if when - t < POSITIVE_WINDOW]
    hit = any(who == target and len(words & w) >= 2
              and len(words & w) / max(1, min(len(words), len(w))) >= LOW_OVERLAP
              for _, who, w in recent)
    persona._good_recent = recent + [(when, target, words)]  # a dropped one still counts
    return hit


def _note_day_feeling(persona, item):
    """persona._day_feelings: today's last DAY_FEELINGS (time, summary)."""
    when, summary = persona.scratch.curr_time, str(item.get("summary") or "").strip()
    if not summary:
        return
    kept = [(t, x) for t, x in getattr(persona, "_day_feelings", None) or []
            if t.date() == when.date()]
    persona._day_feelings = (kept + [(when, summary)])[-DAY_FEELINGS:]


def _log_dropped(persona, item, why):
    """One run-log line per appraisal feel() throws away: who, label, target, why.

    Klaus filed one feeling in 16 hours (run 20) and nothing showed whether he wrote
    any. The summary is the model's own text and stays out of the log.
    """
    event = str(item.get("event") or "?")
    target = str(item.get("target") or "-")
    cli.print_info(f"  {persona.scratch.name}: feeling '{event}' about {target} dropped ({why})")


def _log_feeling(persona, item):
    """One line per accepted feeling in feelings.log next to limbic.db."""
    if not DB_PATH.endswith("limbic.db"):
        return  # in-memory store (tests): no run folder to write into
    path = os.path.join(os.path.dirname(DB_PATH), "feelings.log")
    stamp = persona.scratch.curr_time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(path, "a", encoding="utf-8") as log:
            log.write(f"[{stamp}] {persona.scratch.name}: "
                      f"{json.dumps(item, ensure_ascii=False)}\n")
    except OSError:
        pass


def hear(persona, lines):
    """Lines townspeople said to the persona: real contact for limbic.

    Talking is contact whether or not the persona names a feeling about it:
    it eases loneliness and slowly builds the relationship (limbic appraises
    the line itself; a plain chat is a mild, mundane event).
    """
    m = mind(persona)
    now = _now(persona)
    when = persona.scratch.curr_time
    for speaker, text in lines:
        if not speaker or speaker == persona.scratch.name or not text:
            continue
        if when:  # what they said to us lately (_polite_no)
            heard = getattr(persona, "_heard_from", None) or {}
            kept = [(t, x) for t, x in heard.get(speaker, []) if when - t <= DECLINE_WITHIN]
            heard[speaker] = (kept + [(when, str(text))])[-HEARD_KEPT:]
            persona._heard_from = heard
        felt = m.observe(str(text), speaker=speaker, now=now, channel="in person")
        _nudge_mood(m, felt)
        if not m.state.relationships[speaker].get("reachable"):
            m.set_relationship(speaker, reachable=True)


# A plain line heard moves the mood this much per unit of valence (at most
# HEARD_MOOD_MAX per line). limbic lets small talk only pull the mood back to
# baseline, so a whole day of talk left Isabella "sakin" in every snapshot.
HEARD_MOOD_GAIN = 0.4
HEARD_MOOD_MAX = 0.05


def _nudge_mood(m, felt):
    """Let mundane heard lines lift (or lower) the mood a little."""
    for result in felt or []:
        if not isinstance(result, dict):
            continue
        effects = (result.get("effects") or {})
        if not effects.get("mundane"):
            continue  # a real emotion already moved the mood
        try:
            valence = float((result.get("appraisal") or {}).get("valence") or 0)
        except (TypeError, ValueError):
            continue
        delta = max(-HEARD_MOOD_MAX, min(HEARD_MOOD_MAX, HEARD_MOOD_GAIN * valence))
        m.state.mood["p"] = max(-1.0, min(1.0, m.state.mood["p"] + delta))


# Drives limbic only voices once they are strong (social > 0.6 is a day and a
# half alone); half a day without anyone is already felt as wanting company.
# 0.2 was reached after a night's sleep, so everyone was "lonely" by mid-morning.
LONELY_AT = 0.3
DRIFT_AFTER_MIN = 120  # one activity this long and the mind starts to wander
GOALS_REVIEW_HOURS = (10, 15)  # mid-morning and afternoon the day's goals come back
# A drive urge is felt when it arises, then fades from the prompt: repeated in
# every step it became the persona's whole day.
URGE_SHOWN_MIN = 15
# One action this long asks for a break, a meal or someone, once in each hour more of it:
# run 28, Maria's stream 187 min and Klaus's article 255 min under one caption each
# (hakem-kosu28, scorer flags)
LONG_ACTION_MIN = 90
LONG_ACTION_EVERY = datetime.timedelta(hours=1)
# The evening alone with someone known awake in the same building: a way over, once in each
# COMPANY_EVERY from COMPANY_QUIET after one's own last line (or from COMPANY_FROM_HOUR).
# Run 28: Klaus and Maria in their dorm rooms 18:36-23:00, ten tiles and a wall apart, not
# a line. Their prompts came only at plan-slot ends (19:06, 20:06, 20:46; 18:34, 18:59,
# 20:59), and the prompt's company line (claude_structure._company_lines) waited an hour
# after one's last line: Maria's 18:59:40 was 59 min after 18:00:40 (hakem-kosu28 #1).
COMPANY_FROM_HOUR = 18
COMPANY_UNTIL = (21, 30)
COMPANY_QUIET = datetime.timedelta(minutes=30)
COMPANY_EVERY = datetime.timedelta(hours=1)
COMPANY_QUOTE_CHARS = 90
FAREWELL_RE = re.compile(
    r"görüşürüz|görüşmek üzere|hoşça kal|hoşçakal|güle güle|sonra konuşuruz|kendine iyi bak"
    r"|iyi (günler|akşamlar|geceler|çalışmalar)|\bbye\b|see you"
    r"|\bben kaç(tım|ayım)\b|\bbana müsaade", re.I)
# Leaving now: "Ben gidiyorum Isabella" twice and Maria still sat 41 min. The bare
# verb only with a leaving word before it or ending the sentence.
LEAVING_RE = re.compile(
    r"\b(ben|hadi|neyse|artık)\b[^.!?]{0,20}\b(gidiyorum|kalkıyorum|çıkıyorum)\b"
    r"|\b(gidiyorum|kalkıyorum|çıkıyorum)\s*(!|\.|$)", re.I)
# Not leaving the talk: the toilet is a short leave ("şimdi gerçekten tuvalet
# ölçümüne gidiyorum" ended Klaus's talk), and a plan for later is not now
# ("Yarın İstanbul'a gidiyorum", "sabah 7'de kalkıyorum").
NOT_LEAVING_RE = re.compile(
    r"tuvalet|banyo|lavabo|\btoilet|\bbathroom|\byarın|\bsabah|\bakşam|\böğle|\bgece"
    r"|\bsaat\s*\d|\d\s*['’]?\s*[dt][ae]\b|\bsonra|\bbirazdan|\bhafta", re.I)


# Coming back soon: "Odamdan kitabı alıp hemen geliyorum" is a short leave.
# Not "dönüyorum" alone: "yurda dönüyorum" is going home.
COMING_BACK_RE = re.compile(
    r"\bgel(iyorum|ip|eceğim)\b|\bgeri (dön|gel)|\b(hemen|birazdan|az sonra)\b", re.I)
NEXT_DAY_RE = re.compile(r"\byarın|\bhafta|\btomorrow", re.I)


def coming_back(text):
    """A line saying the speaker will be right back (not tomorrow)."""
    text = text or ""
    return bool(COMING_BACK_RE.search(text) and not NEXT_DAY_RE.search(text)
                and not FAREWELL_RE.search(text))


def is_farewell(text):
    """A goodbye: a farewell idiom, or leaving now (not the toilet, not later)."""
    text = text or ""
    return bool(FAREWELL_RE.search(text)
                or (LEAVING_RE.search(text) and not NOT_LEAVING_RE.search(text)))
# A focus that is about other people: telling, inviting or asking them.
SPREAD_RE = re.compile(
    r"\b(tell(s|ing)?|ask(s|ing)?) (everyone|everybody|people|others)\b|\binvit"
    r"|\bwith others\b|herkese|davet", re.I)


def _spreading_goal(currently):
    """The sentence of `currently` about telling or asking people, or ''."""
    for sentence in re.split(r"(?<=[.!?])\s+", currently or ""):
        if SPREAD_RE.search(sentence):
            return sentence.strip()
    return ""


def _drive_urges(persona, present=()):
    """(key, line) for what the body and day are asking for right now.

    present: people with the persona now.
    """
    s = persona.scratch
    doing = getattr(s, "act_description", None) or ""
    started = getattr(s, "act_start_time", None)
    if not s.curr_time or needs.is_asleep(s, doing):
        return []  # asleep: nothing is felt
    out = []
    goal = _spreading_goal(getattr(s, "currently", None))
    if goal and present:
        # Isabella was "telling everyone to join the party" and invited nobody
        # all day, with Klaus at a table for half an hour. Once a day per person.
        known = mind(persona).state.relationships
        for name in sorted(n for n in present if n in known):
            out.append((f"tell@{s.curr_time.date()}@{name}",
                        f"{name} is here. You have not brought this up with them yet: "
                        f"{goal}"))
    unexplained = _unexplained_mood(persona)
    if unexplained:
        out.append(unexplained)
    if mind(persona).state.drives.get("social", 0.0) >= LONELY_AT:
        out.append(("lonely", "You have hardly talked to anyone for hours; you would "
                              "like some company."))
    company = _company_urge(persona)
    if company:
        out.append(company)
    if started and doing:
        minutes = (s.curr_time - started).total_seconds() / 60
        if minutes >= LONG_ACTION_MIN and not getattr(s, "chatting_with", None):
            n = int((minutes - LONG_ACTION_MIN) * 60 // LONG_ACTION_EVERY.total_seconds())
            what = doing if len(doing) <= 60 else doing[:57] + "..."
            out.append((f"long@{started}@{n}",
                        f"{int(minutes)} dakikadır aynı şeyi yapıyorsun ({what}); mola, yemek "
                        "ya da biriyle konuşmak?"))
        if minutes >= DRIFT_AFTER_MIN:
            # Klaus wrote for six hours and felt nothing: ask once how it is going
            out.append((f"drift@{started}",
                        f"You have been at this ({doing}) for over "
                        f"{int(minutes // 60)} hours; your attention keeps drifting. "
                        "How is it going, and how do you feel about it? If something "
                        "stirs, add one feeling."))
    goals = getattr(s, "daily_req", None) or []
    slot = max((h for h in GOALS_REVIEW_HOURS if s.curr_time.hour >= h), default=None)
    if goals and slot is not None:
        when = "It is mid-morning" if slot < 12 else "It is afternoon"
        out.append((f"goals@{s.curr_time.date()}@{slot}",
                    f"{when}. Your goals for today were: " + "; ".join(goals[:6])
                    + ". Which of them have you not got to yet?"))
    return out


def _company_urge(persona):
    """(key, line) naming the known people awake in our building (Persona._in_building) with a
    way over, in the evening, alone (nobody in our room, no talk, not walking, not at work in
    our own place), from COMPANY_QUIET after our last line; a new key each COMPANY_EVERY.
    What they last said to us today is quoted. None otherwise."""
    s = persona.scratch
    now = s.curr_time
    if not now or now.hour < COMPANY_FROM_HOUR or (now.hour, now.minute) >= COMPANY_UNTIL \
            or getattr(s, "chatting_with", None) or getattr(s, "planned_path", None) \
            or getattr(persona, "_in_room", None):
        return None
    owns = (getattr(s, "job", None) or {}).get("owns") or []
    if any(o in (getattr(s, "act_address", None) or "") for o in owns):
        return None
    known = mind(persona).state.relationships
    near = [n for n in getattr(persona, "_in_building", None) or [] if n in known]
    if not near:
        return None
    base = now.replace(hour=COMPANY_FROM_HOUR, minute=0, second=0, microsecond=0)
    last = getattr(persona, "_last_line_at", None)
    if last and last.date() == now.date():
        base = max(base, last + COMPANY_QUIET)
    if now < base:
        return None
    n = int((now - base) // COMPANY_EVERY)
    names = ", ".join(x.split()[0] for x in near)
    line = (f"Akşam oldu ve bir süredir yalnızsın; {names} de şu an bu binada, uyanık. "
            "Odasına uğrayabilir, kapısını çalıp bir şey sorabilir ya da birlikte bir şey "
            "yapmayı önerebilirsin.")
    for name in near:
        heard = last_heard(persona, name)
        if heard and heard[0].date() == now.date():
            said = " ".join(str(heard[1]).split())
            if len(said) > COMPANY_QUOTE_CHARS:
                said = said[:COMPANY_QUOTE_CHARS - 3] + "..."
            line += f' {name.split()[0]} sana en son (saat {heard[0]:%H:%M}) "{said}" demişti.'
    return (f"company@{base:%Y-%m-%d %H:%M}@{n}", line)


def company_urged(persona):
    """A company urge (_company_urge) woke the persona within COMPANY_EVERY."""
    now = persona.scratch.curr_time
    fired = getattr(persona, "_urges_fired", None) or {}
    return bool(now) and any(key.startswith("company@") and when
                             and datetime.timedelta(0) <= now - when < COMPANY_EVERY
                             for key, when in fired.items())


def _close(m, kind, targets, now):
    for it in m.intents("pending"):
        if it["kind"] == kind and it["target"] in targets:
            m.dismiss(it["id"], now)


def new_urges(persona, present=()):
    """True if limbic created an intent (missing someone...) or a drive just
    crossed into an urge. Each drive urge wakes the persona once.

    present: people with the persona now; wondering why a talk with them
    stopped makes no sense once you meet again.
    """
    m = mind(persona)
    now = _now(persona)
    _keep_closed_talks_closed(persona, m)
    created = m.evaluate_intents(now)
    if present:
        _close(m, "check_in", set(present), now)
    keys = {key for key, _ in _drive_urges(persona, present)}
    seen = getattr(persona, "_urges_seen", set())
    fired = getattr(persona, "_urges_fired", {})
    for key in keys - seen:
        fired[key] = persona.scratch.curr_time
    persona._urges_fired = fired
    persona._urges_seen = keys | {k for k in seen if "@" in k}  # "lonely" may come back
    _settle_unfelt(persona)
    scene = wake_for_scene(persona)
    return any(it["status"] == "pending" for it in created) or bool(keys - seen) or scene


def conversation_closed(persona, partner, lines, walked_off=False):
    """A talk ended with a goodbye, or the persona walked off: nothing to wonder about.

    limbic opens a check_in ("stopped and you wonder why") for any engaging
    talk that went quiet; after "Görüşürüz" Maria wondered three times.
    """
    names = set(partner if isinstance(partner, list) else [partner])
    names |= {str(line[0]) for line in lines or [] if line}
    names.discard(persona.scratch.name)
    said_bye = any(len(line) > 1 and is_farewell(str(line[1]))
                   for line in (lines or [])[-2:])
    if not (walked_off or said_bye):
        return
    m = mind(persona)
    closed = getattr(persona, "_talks_closed", set())
    persona._talks_closed = closed | names
    _keep_closed_talks_closed(persona, m)
    _close(m, "check_in", names, _now(persona))
    m.save()


def _keep_closed_talks_closed(persona, m):
    """No check_in for a talk that ended with a goodbye, until a new talk starts.

    Marking the thread once was not enough: any later line or feeling about
    the partner (Isabella's warmth for Maria right after "Yarın da gel")
    re-opens limbic's thread, and 20 minutes later she wondered whether
    something had happened to Maria.
    """
    closed = getattr(persona, "_talks_closed", None)
    if not closed:
        return
    s = persona.scratch
    if s.chatting_with:
        closed -= set(s.get_conversation_participants())  # talking again
    th = m.state.thread
    if th and th.get("partner") in closed:
        th["checked_in"] = True


def unanswered(persona, target, line):
    """The persona's last words to someone got no reply: it stays on their mind."""
    m = mind(persona)
    try:  # limbic has no public API for a host-made intent
        from limbic.intents import _new_intent

        _new_intent(m.state, "unanswered", target, _now(persona), m.engine.t.intent_ttl_h,
                    urgency=0.5, line=str(line)[:160])
    except (ImportError, AttributeError, TypeError, KeyError):
        return  # a limbic change must not crash a step
    m.save()


def urge_lines(persona, present=()):
    """Open intents and drive urges as felt urges for the step prompt."""
    lines = []
    for it in mind(persona).intents():
        if it["status"] != "pending":
            continue
        if it["kind"] == "reach_out":
            lines.append(
                f"You miss {it['target']}; you have not seen them for about "
                f"{it.get('absent_h', '?')} hours. You feel like going to find them."
            )
        elif it["kind"] == "check_in":
            lines.append(
                f"Your good talk with {it['target']} about "
                f"{it.get('topic') or 'something'} stopped and you wonder why."
            )
        elif it["kind"] == "unanswered":
            lines.append(
                f"You said to {it['target']}: \"{it.get('line', '')}\" and never got an "
                f"answer. It is still on your mind."
            )
    fired = getattr(persona, "_urges_fired", {})
    now = persona.scratch.curr_time
    shown = datetime.timedelta(minutes=URGE_SHOWN_MIN)
    return lines + [line for key, line in _drive_urges(persona, present)
                    if key in fired and now - fired[key] <= shown]


# Something happened (a talk ended, a plan fell through) and no feeling was
# named since: the next prompt brings it up once, within MOMENT_WINDOW. Klaus
# talked with Maria at 11:09 and then wrote for six hours with zero feelings.
MOMENT_WINDOW = datetime.timedelta(minutes=60)


def note_moment(persona, what):
    """Remember that something just happened to the persona (Turkish, e.g. 'Maria ile konuştun')."""
    when = persona.scratch.curr_time
    if when and what:
        persona._moment = (when, what)


# A scene: talk with others adding up to SCENE_LINES lines (one group or a few in a row,
# each within MOMENT_WINDOW of the last). Run 15: Klaus felt nothing for an hour of
# games and a toast with Maria; the only moment was "Maria ile konuştun", never asked.
SCENE_LINES = 5
SCENE_QUOTES = 3
SCENE_QUOTE_CHARS = 90


# A talk that ends with nothing felt still leaves one neutral, low-intensity mark in
# limbic (source "moment", not the persona's own "manual" feelings); talks with the
# same people within MOMENT_WINDOW are one scene, one mark. Run 20: Klaus talked
# three times (the party, Isabella's table, Maria at his bed) and filed nothing.
# The mark waits for the asking step (moment_line, wake_for_scene): written at the
# end of the talk, a feeling named at the wake left the neutral mark too (inceleme-b26 #4).
MOMENT_INTENSITY = 0.1


def _talked_with(persona, said):
    me, others = persona.scratch.name, []
    for who, _ in said:
        if who != me and who.split()[0] not in others:
            others.append(who.split()[0])
    return others


def _hold_unfelt(persona, said, started):
    """A talk ended with no feeling named since `started`: hold its low moment until
    the persona was asked (_settle_unfelt). A talk with other people gives up the
    held one's ask (its moment is overwritten): that one is settled now."""
    now = persona.scratch.curr_time
    _settle_unfelt(persona)
    since = started or now - MOMENT_WINDOW
    felt = getattr(persona, "_last_felt", None)
    if felt and felt[0] and felt[0] >= since:
        return
    others = _talked_with(persona, said)
    held = getattr(persona, "_unfelt_held", None)
    if held and held[1] != others:
        _settle_unfelt(persona, force=True)
        held = None
    persona._unfelt_held = (now, others, held[2] if held else since)


def _settle_unfelt(persona, force=False):
    """Write the held low moment once the step after the ask (a prompt after the talk
    ended, moment_line) or MOMENT_WINDOW passed with nothing felt; a feeling drops it."""
    held = getattr(persona, "_unfelt_held", None)
    now = persona.scratch.curr_time
    if not held or not now:
        return
    ended, others, since = held
    felt = getattr(persona, "_last_felt", None)
    if felt and felt[0] and felt[0] >= since:
        persona._unfelt_held = None
        return
    asked = getattr(persona, "_prompted_at", None)
    # the talk's last step is prompted before it ends, in the same curr_time: no ask
    if not (force or now - ended > MOMENT_WINDOW or (asked and ended < asked < now)):
        return
    persona._unfelt_held = None
    last = getattr(persona, "_unfelt_mark", None)
    if last and last[1] == others and ended - last[0] <= MOMENT_WINDOW:
        return
    try:
        mind(persona).feel({"event": "chat", "summary": f"Az önce {' ve '.join(others)} ile "
                            "konuştun", "valence": 0.0, "intensity": MOMENT_INTENSITY,
                            "relevance": 0.3, "agency": "circumstance", "interaction": False},
                           now=_now(persona), source="moment")
    except (TypeError, ValueError):
        return
    persona._unfelt_mark = (ended, others)
    cli.print_info(f"  {persona.scratch.name}: talk with {', '.join(others)} ended, no "
                   "feeling named (low moment noted)")


def scene_ended(persona, lines, started=None):
    """A talk ended: once its lines add up to a scene, the moment quotes them and the
    persona is woken once to say how it felt (moment_line, wake_for_scene). Nothing
    felt since `started` (the talk's start) nor when asked: one low moment in limbic
    (_hold_unfelt, _settle_unfelt)."""
    me, now = persona.scratch.name, persona.scratch.curr_time
    said = [(str(e[0]), " ".join(str(e[1]).split())) for e in lines or []
            if e and len(e) > 1 and e[0] and e[1]]
    if not now or not any(who != me for who, _ in said):
        return
    _hold_unfelt(persona, said, started)
    kept = getattr(persona, "_scene_lines", None)
    if kept and now - kept[0] > MOMENT_WINDOW:
        kept = None
    said = (kept[1] if kept else []) + said
    if len(said) < SCENE_LINES:
        persona._scene_lines = (now, said)
        return
    persona._scene_lines = None
    others = _talked_with(persona, said)
    quotes = "; ".join(
        f'{"sen" if who == me else who.split()[0]}: "{text[:SCENE_QUOTE_CHARS]}"'
        for who, text in said[-SCENE_QUOTES:])
    note_moment(persona, f"{' ve '.join(others)} ile uzunca vakit geçirdiniz, şimdi bitti; "
                         f"son sözler: {quotes}")
    persona._scene_wake = now


def wake_for_scene(persona):
    """True once after a scene ended (scene_ended), when not walking and not asleep."""
    when = getattr(persona, "_scene_wake", None)
    s = persona.scratch
    if not when or not s.curr_time:
        return False
    felt = getattr(persona, "_last_felt", None)
    if s.curr_time - when > MOMENT_WINDOW or getattr(persona, "_moment_told", None) == when \
            or (felt and felt[0] and felt[0] >= when):
        # too late, already asked in a step since, or the scene's last step felt it
        # (moment_line would say nothing: a wasted step, inceleme-b16 #3)
        persona._scene_wake = None
        return False
    if getattr(s, "planned_path", None) or needs.is_asleep(s):
        return False  # walking off after it: asked on arrival
    persona._scene_wake = None
    return True


def moment_line(persona):
    """Once: 'something just happened and you did not say how it felt', or ''."""
    moment = getattr(persona, "_moment", None)
    now = persona.scratch.curr_time
    if now:
        persona._prompted_at = now  # this step's reply may name a feeling (_settle_unfelt)
    if not moment or not now or getattr(persona, "_moment_told", None) == moment[0]:
        return ""
    when, what = moment
    felt = getattr(persona, "_last_felt", None)
    if now - when > MOMENT_WINDOW or (felt and felt[0] and felt[0] >= when):
        return ""
    persona._moment_told = when
    return (f"Az önce bir şey oldu ({what}) ve nasıl hissettirdiğini söylemedin. "
            "Küçük de olsa sende ne bıraktıysa \"feelings\"e kısa bir satır yaz.")


def acted_on(persona, target):
    """Close urges toward someone (or a group) once the persona talks to them."""
    m = mind(persona)
    targets = target if isinstance(target, list) else [target]
    for it in m.intents():
        if it["target"] in targets and it["status"] == "pending":
            m.claim(it["id"], _now(persona))


def mood(persona):
    """Short Turkish mood label for the UI, e.g. '😊 neşeli'."""
    label = mind(persona).tick(_now(persona))["label"]
    _note_mood(persona, label)
    return f"{MOOD_EMOJI.get(label, '')} {TR_MOOD.get(label, label)}".strip()


# Moods that are not the calm everyday ones: held this long with no feeling of
# the same sign behind them, the persona is asked once what is behind it
# (Klaus was "keyifsiz" a third of the day and named nothing).
MOOD_SIGN = {"anguished": -1, "depressed": -1, "sad": -1, "glum": -1,
             "cheerful": 1, "happy": 1, "elated": 1}
UNEXPLAINED_MOOD = datetime.timedelta(hours=2)


def _note_mood(persona, label):
    """Remember since when the persona has been in this mood (persona._mood_seen).

    Sleep and a new day start the clock again: an evening mood was asked
    about first thing in the morning ("you have not named why").
    """
    s = persona.scratch
    now = s.curr_time
    seen = getattr(persona, "_mood_seen", None)
    if (not seen or seen[0] != label or needs.is_asleep(s)
            or (seen[1] and now and seen[1].date() != now.date())):
        persona._mood_seen = (label, now)


def _unexplained_mood(persona):
    """(key, line) when a non-calm mood has lasted UNEXPLAINED_MOOD with no matching feeling."""
    seen = getattr(persona, "_mood_seen", None)
    now = persona.scratch.curr_time
    if not seen or not seen[1] or not now or not MOOD_SIGN.get(seen[0]):
        return None
    label, since = seen
    if now - since < UNEXPLAINED_MOOD:
        return None
    felt = getattr(persona, "_last_felt", None)
    if felt and felt[0] and now - felt[0] < UNEXPLAINED_MOOD and (
            (felt[1] > 0) - (felt[1] < 0)) == MOOD_SIGN[label]:
        return None
    return (f"mood@{since}",
            f"You have felt {TR_MOOD.get(label, label)} for a couple of hours and have not "
            "named why. If something is behind it, add one feeling about it.")
