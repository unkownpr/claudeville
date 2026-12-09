"""The visitor (the owner) as the step prompt sees them: nobody in the town knows them.

A leaf module: the prompt block, the answer's validity and the retry rule live here;
claude_structure builds the prompt and parses the answer, persona.py applies the outcome,
outside.py decides the channel. A line reaches a resident in one of three ways (CHANNELS):
  body  - the owner walks the map and stands within HEAR_R of the resident: a stranger,
  phone - a message from an unknown number (outside.py holds it while they sleep or work),
  voice - a voice from nowhere, whose source the resident cannot see: only lines waiting in a
          save from before hearing range (2026-12-08); a spoken line now needs the body near.
The owner's name ("Ziyaretçi", VISITOR) is an internal key only; a resident calls them what
they learned: a stranger, an unknown number, an unseen voice, or the name they were told.

Scratch fields (all optional, read with defaults): player_inbox (waiting lines),
player_heard (lines in the call being made), player_talk (last TALK_LINES lines, both
sides), player_tries (put-backs spent on the current line), player_reply,
player_channel (the channel of the waiting lines), player_reply_channel, player_said_again
(a reply that repeated the last one word for word, named once in the next block),
player_service_again (a reply in a service-desk register, named once the same way), voice_count
(unseen voices heard), visitor_name / visitor_name_from (the name they learned and from
whom; None: from the owner's own mouth), phone_inbox (messages not read yet, outside.py)."""

import logging
import os
import re

from persona.turkce import fold

VISITOR = "Ziyaretçi"  # internal key of the owner (belief.VISITOR, the inbox lines)
MAX_REPLY = 200       # chars of a visitor_reply; above it the reply is rejected
MAX_TRIES = 2         # an unusable answer puts the line back this many times
MAX_BLOCK = 1400      # chars of the prompt block
TALK_LINES = 4        # lines of the talk kept (scratch.player_talk)
NO_REPLY = "(cevap vermedi)"
HEAR_R = 4            # tiles: a body this near is heard and can be talked to (talk range)
OWN_LINE_WORDS = 6    # one's own earlier answer in "Daha önce": its first words, not a quote
SAME_MIN_CHARS, SAME_MIN_SHARE = 20, 0.8  # a cut-off copy: the shorter answer is this much a prefix
SAID_AGAIN_CHARS = 60  # the repeated answer named in the next block

BODY, PHONE, VOICE = "body", "phone", "voice"
CHANNELS = (BODY, PHONE, VOICE)
MARK = "=== SANA SÖYLENEN ==="  # every channel's section starts with it (in_prompt)

_SPEAKER = {BODY: "Yabancı", PHONE: "Bilinmeyen numara", VOICE: "Görünmeyen ses"}
_ANSWER = {
    BODY: 'Ona cevabını üst düzey "visitor_reply" alanına yaz (en çok 200 karakter, Türkçe, '
          'kendi sesinle). "social" alanını bunun için kullanma.',
    VOICE: 'Ağzından çıkanı (seslenme, mırıldanma, dua) üst düzey "visitor_reply" alanına yaz '
           '(en çok 200 karakter, Türkçe, kendi sesinle). "social" alanını bunun için kullanma.',
    PHONE: 'Cevap yazarsan mesajını üst düzey "visitor_reply" alanına yaz (en çok 200 karakter, '
           'Türkçe, kendi üslubunla); yazmak istemezsen o alanı hiç yazma.',
}

_QUOTES = str.maketrans({'"': "'", "“": "'", "”": "'", "«": "'", "»": "'"})


def plain(text):
    """Text from outside on one line, quotes neutralised: it is put inside a quoted frame in a
    prompt and must not close it (the one helper of a spoken line and a shown thing)."""
    return " ".join(str(text).split()).translate(_QUOTES)


def _short(text, limit):
    text = plain(text)
    return text if len(text) <= limit else text[:limit - 1] + "…"


def usable_reply(value):
    """The reply as a clean string, or None when it is unusable (not text, empty, too long)."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text if 0 < len(text) <= MAX_REPLY else None


def in_prompt(prompt):
    """A visitor's line waits in this prompt (the local schema then offers visitor_reply)."""
    return MARK in (prompt or "")


def channel(scratch):
    c = getattr(scratch, "player_channel", None)
    return c if c in CHANNELS else VOICE


def known_name(scratch):
    name = getattr(scratch, "visitor_name", None)
    return name if isinstance(name, str) and name.strip() else None


# "Adım Deniz", "benim adım Deniz", "ismim Deniz": the owner telling their name. The name must
# be capitalised ("bir adım attım" is a step, "adım adım" is "step by step").
_NAME_RE = re.compile(r"(?:^|[\s,.;:!?])(?:[Bb]enim\s+)?(?:[Aa]dım|[İi]smim)\s+"
                      r"([A-ZÇĞİÖŞÜ][a-zçğıöşü]{1,19})\b")


# "Merhaba, ben Deniz, bu kasabaya yeni geldim." (run 2: never learned, the next three replies
# had no name): "ben" and a capitalised word that ends the clause ("Ben Ankara'dan" does not).
_BEN_RE = re.compile(r"(?:^|[\s,.;:!?])[Bb]en\s+([A-ZÇĞİÖŞÜ][a-zçğıöşü]{1,19})(?=\s*(?:[,.;:!?]|$))")


def said_name(text):
    """The name the owner gives in this line, or None."""
    m = _NAME_RE.search(str(text or "")) or _BEN_RE.search(str(text or ""))
    if not m or fold(m.group(1)) == "adim":
        return None
    return m.group(1)


def learn(scratch, text):
    """The owner told this resident their name: learned first hand. Returns the name or None."""
    name = said_name(text)
    if name:
        scratch.visitor_name, scratch.visitor_name_from = name, None
    return name


def hear_name(scratch, lines, personas):
    """After a talk: a resident who does not know the owner's name learns it when someone who
    knows it said it in the talk (gossip, not first hand). lines: [speaker, line, ...]."""
    me = getattr(scratch, "name", None)
    if known_name(scratch):
        return None
    for entry in lines or []:
        if not entry or len(entry) < 2 or entry[0] == me or entry[0] not in personas:
            continue
        name = known_name(personas[entry[0]].scratch)
        if name and re.search(rf"\b{re.escape(fold(name))}\b", fold(str(entry[1]))):
            scratch.visitor_name, scratch.visitor_name_from = name, entry[0]
            return name
    return None


def speaker(scratch, who):
    """How a speaker of the talk is named in this resident's prompt: 'Sen', the name the owner
    gave, else what the channel shows of them."""
    if who == getattr(scratch, "name", None):
        return "Sen"
    return known_name(scratch) or _SPEAKER[channel(scratch)]


def _name_part(scratch):
    name = known_name(scratch)
    if not name:
        return "Adını bilmiyorsun."
    if getattr(scratch, "visitor_name_from", None):
        return f"Başkalarından duyduğun kadarıyla adı {name}; onu tanımıyorsun."
    return f"Karşındaki kişinin adı {name}; kendisi söyledi. Onun dışında onu tanımıyorsun."


def address_form(scratch):
    """"sen" or "siz" to the owner now: the resident's one choice for a stranger
    (soul.stranger_form), warmed to "sen" once the stranger has told their name and a whole
    talk (TALK_LINES) has gone by, unless the resident is suspicious. Chosen in code."""
    from persona import soul  # leaf: soul has no imports of its own
    form = soul.stranger_form(scratch)
    if form == "siz" and known_name(scratch) and len(_talk(scratch)) >= TALK_LINES \
            and soul.temper(scratch) != "şüpheci":
        return "sen"
    return form


def _voice_text(scratch):
    """The unseen voice, concrete (outside._voice_scene): where, who is near, first time or
    again. Live 2026-12-06 the bare line got a bare "Bu bir işaret, dinliyorum."."""
    from persona.turkce import locative
    scene = getattr(scratch, "voice_scene", None) or {}
    where = scene.get("where")
    near = [str(n) for n in scene.get("near") or []][:3]
    count = getattr(scratch, "voice_count", 0) or 0
    place = f"Şu an {locative(where)} bulunuyorsun. " if where else ""
    around = (f"Yanında {', '.join(near)} var ama onlar bir şey duymuş gibi değil. " if near
              else "Etrafında kimse yok. ")
    again = "Bu sesi ilk kez duyuyorsun." if count <= 1 else \
        f"Bu sesi daha önce de duydun; bu {count}. kez."
    return (f"{place}{around}O sırada kaynağını göremediğin bir ses duydun; nereden geldiği belli "
            f"değil, tanıdığın birinin sesi de değil. {again}")


def situation(scratch):
    """The Turkish sentence of what is happening, by channel (named in code, never guessed)."""
    from persona import soul  # leaf: soul has no imports of its own
    ch, temper = channel(scratch), soul.temper_text(scratch)
    if ch == BODY:
        woke = ("Uyuyordun; yatağının yanında konuşan bu ses seni uykudan uyandırdı, henüz "
                "tam ayılmadın. ") if getattr(scratch, "woken_by_talk", False) else ""
        text = (f"{woke}Yanında daha önce kasabada hiç görmediğin biri duruyor ve seninle konuşuyor; "
                f"kasabadan biri değil. {_name_part(scratch)} Çevrendekiler de duyabilir.")
    elif ch == PHONE:
        who = f"kendini {known_name(scratch)} diye tanıtan birinden" if known_name(scratch) \
            else "tanımadığın bir numaradan"
        # The phone's state named (live 2026-12-06: a message marked "görüldü" was answered
        # "henüz okumadım")
        text = (f"Telefonuna {who} mesaj geldi; telefonunu açıp mesajı okudun, gönderen de "
                "okuduğunu görüyor. Numaranı nereden bulduğunu bilmiyorsun. "
                "Cevap yazmak zorunda değilsin.")
    else:
        text = _voice_text(scratch)
    form = address_form(scratch)
    text += f' Ona "{form}" diye hitap ediyorsun. {_FORM_EXAMPLE[form]} {_HUMAN[ch]}'
    return f"{text} {temper}".rstrip()


# How a townsperson answers a stranger (live 2026-12-09: a text from an unknown number got
# "mesajınız için teşekkürler"): the wrong state is named, not behaviour in general.
_HUMAN = {
    BODY: 'Kısa, gündelik, kendi ağzınla konuşursun; yabancıya meraklı ya da temkinlisin. '
          '"Size nasıl yardımcı olabilirim" bir tezgâh memurunun lafıdır, Çınarlı\'da kimse böyle '
          'konuşmaz.',
    PHONE: 'Mesaja kısa, gündelik, kendi ağzınla yazarsın; meraklı ya da temkinlisin ("Kim bu?", '
           '"Tanıyor muyuz?"). "Merhabalar, mesajınız için teşekkürler" bir müşteri hizmetleri '
           'yazısıdır, Çınarlı\'da kimse böyle mesaj yazmaz.',
    VOICE: 'Ağzından çıkan kısa, gündelik, kendi sözün olur; şaşkın ya da temkinlisin. '
           '"Size nasıl yardımcı olabilirim" bir görevlinin lafıdır, böyle konuşmazsın.',
}
# A service-desk formula in a reply, folded (persona.turkce.fold). Conservative: a false
# positive throws away a good human line, so only phrases a person does not use.
# "yardımcı olabilirim" alone stays out: a resident offering a hand says it too.
_SERVICE = ("mesajiniz icin tesekkur", "size nasil yardimci")


def service_formula(text):
    """The service-desk phrase in a reply, or None."""
    low = fold(str(text or ""))
    return next((p for p in _SERVICE if p in low), None)


# The address as words (run 2: Halime, told "siz", said "gelip durma" and "Yanınızda" to one
# stranger): a line of examples, not a rule on Turkish endings.
_FORM_EXAMPLE = {"siz": 'Örneğin: "buyurun", "geldiniz", "nasılsınız".',
                 "sen": 'Örneğin: "buyur", "geldin", "nasılsın".'}
# The other form in a reply, measured only (a Turkish ending is not corrected in code):
# checked on the 94 talk lines and 28 visitor replies of the kept runs, every hit was a
# real second person ("olduğun" sen, "oğlunuzun" siz); a bare "-sın" ending ("olsun") and
# the imperative ("gelip durma") are left out.
_FORM_RE = {
    "siz": re.compile(r"\b(?:siz|size|sizi|sizin|sizde|sizden|sizinle|sizler)\b|\w*[ıiuü]n[ıiuü]z\w*"),
    "sen": re.compile(r"\b(?:sen|sana|seni|senin|sende|senden|seninle|mısın|misin|musun|müsün)\b"
                      r"|\w+[dt][ıiuü]ğ[ıiuü]n\b"),
}


def address_slips(text, form):
    """The words of the other address in a reply to the owner told `form` ([] when none)."""
    other = "sen" if form == "siz" else "siz"
    low = str(text or "").replace("I", "ı").replace("İ", "i").lower()
    return [m.group(0) for m in _FORM_RE[other].finditer(low)]


def _talk(scratch):
    talk = getattr(scratch, "player_talk", None)
    return [list(line) for line in talk if isinstance(line, (list, tuple)) and len(line) == 2] \
        if isinstance(talk, list) else []


def block(scratch, note=""):
    """The Turkish section of the waiting lines, by channel: MARK, what is happening (and the
    note, a line from code), the last talk lines and the waiting lines. '' without a waiting
    line. At most MAX_BLOCK chars; the oldest talk lines go first. The owner's internal name
    never appears in it."""
    heard = [line for line in (getattr(scratch, "player_heard", None) or [])][-2:]
    if not heard:
        return ""

    def row(who, text, own=False):
        # One's own earlier answers shortened: run 3 (2026-12-07) Recep's whole answer stood
        # here and the next, different question got it back word for word
        if own:
            # Run 4: the quoted line (cut at 60 chars) was copied back, cut. Not a quote now: the
            # first words and that it was said (no model call to summarise it)
            gist = " ".join(plain(text).split()[:OWN_LINE_WORDS]).rstrip(",;:")
            return f"{speaker(scratch, who)}: {gist}… (bunu söyledin, yineleme)"
        return f'{speaker(scratch, who)}: "{_short(text, MAX_REPLY)}"'

    again = getattr(scratch, "player_said_again", None)
    if again:  # the last answer repeated the one before it: not sent, named here once
        note = (f"(Az önce aynen bunu söyledin: '{_short(again, SAID_AGAIN_CHARS)}' Bu söz "
                f"duyduğuna karşılık değildi, ona ulaşmadı.) {note}").strip()
    service = getattr(scratch, "player_service_again", None)
    if service:  # the last answer sounded like a service desk: not sent, named here once
        note = (f"(Az önce şunu yazdın: '{_short(service, SAID_AGAIN_CHARS)}' Bu bir memurun "
                f"lafıydı, sen kasabalısın; ona ulaşmadı.) {note}").strip()
    head = f"\n{MARK}\n{situation(scratch)}\n" + (f"{note}\n" if note else "")
    tail = ("Şimdi duyduğun:\n" + "\n".join(row(w, t) for w, t in heard) + "\n"
            + _ANSWER[channel(scratch)] + "\n")
    room = MAX_BLOCK - len(head) - len(tail) - len("Daha önce:\n")
    older = []
    for who, text in reversed(_talk(scratch)[-TALK_LINES:]):
        line = row(who, text, who == getattr(scratch, "name", None)) + "\n"
        if len(line) > room:
            break
        room -= len(line)
        older.insert(0, line)
    middle = "Daha önce:\n" + "".join(older) if older else ""
    return head + middle + tail


def _last_own(scratch):
    return next((t for w, t in reversed(_talk(scratch)) if w == getattr(scratch, "name", None)), None)


def _same(a, b):
    """The same answer: equal, or one is the other cut off (run 4: a "…"-shortened line copied)."""
    if not (a and b):
        return False
    a, b = (fold(plain(t)).strip(" .!?…") for t in (a, b))
    if a == b:
        return True
    common = len(os.path.commonprefix([a, b]))
    return common >= SAME_MIN_CHARS and common >= SAME_MIN_SHARE * min(len(a), len(b))


def unanswered_text(scratch, line):
    """The memory of a line the resident did not answer, in the resident's own terms."""
    what = {BODY: "Tanımadığım bir yabancı bana bir şey söyledi, cevap veremedim",
            PHONE: "Tanımadığım bir numaradan mesaj geldi, cevap yazmadım",
            VOICE: "Kaynağını göremediğim bir ses bana bir şey söyledi, cevap veremedim"}
    return f'{what[channel(scratch)]}: "{plain(line)[:80]}"'


def settle(scratch, reply):
    """After a model call that answered: the heard lines are used up. A usable reply
    (visitor_reply) becomes scratch.player_reply (its channel player_reply_channel) and joins
    player_talk. An unusable one puts the lines back (player_tries counts it), at most
    MAX_TRIES times, then the visitor gets NO_REPLY; a phone message may simply go unanswered
    (no retry, nothing sent back). Returns the lines nobody answered (to remember) or []."""
    heard = list(getattr(scratch, "player_heard", None) or [])
    scratch.player_heard = []
    if not heard:
        return []
    text = usable_reply(reply)
    scratch.player_said_again = None
    if text and _same(text, _last_own(scratch)):
        # Run 3 (2026-12-07): Recep answered "ne zamandır yaşıyorsun?" and then "Bugün neler
        # yapmayı düşünüyorsun?" with one sentence, word for word (two calls, two prompts:
        # the model copied its line from "Daha önce"). Not sent twice and no extra call: the
        # line waits like an unusable answer and the next block names the repeat.
        scratch.player_said_again, text = text, None
    scratch.player_service_again = None
    formula = service_formula(text) if text else None
    if formula:  # waits like a repeat, on the phone too; logged, never rewritten
        scratch.player_service_again, text = text, None
        logging.getLogger(__name__).info("service formula %s: %r",
                                         getattr(scratch, "name", "?"), formula)
    tries = getattr(scratch, "player_tries", 0) or 0
    phone = channel(scratch) == PHONE
    if text is None and tries < MAX_TRIES and (not phone or formula):
        scratch.player_tries = tries + 1
        scratch.player_inbox = heard + list(scratch.player_inbox or [])
        return []
    scratch.player_tries = 0
    scratch.woken_by_talk = False  # told once, in the answer to the line that woke them
    slips = address_slips(text, address_form(scratch)) if text else []
    if slips:  # measured and logged, never rewritten
        scratch.address_slips = (getattr(scratch, "address_slips", 0) or 0) + 1
        logging.getLogger(__name__).info("address slip %s: told %s, said %s",
                                         getattr(scratch, "name", "?"), address_form(scratch), slips)
    scratch.player_reply = text or (None if phone else NO_REPLY)
    scratch.player_reply_channel = channel(scratch)
    talk = _talk(scratch) + [list(line) for line in heard]
    if text:
        talk.append([scratch.name, text])
    scratch.player_talk = talk[-TALK_LINES:]
    return [] if text else heard
