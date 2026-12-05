"""The visitor (the owner, talking from outside the map) as the step prompt sees them.

A leaf module: the prompt block, the answer's validity and the retry rule live here;
claude_structure builds the prompt and parses the answer, persona.py applies the outcome.
Scratch fields (all optional, read with defaults): player_inbox (waiting lines),
player_heard (lines in the call being made), player_talk (last TALK_LINES lines, both
sides), player_tries (put-backs spent on the current line), player_reply."""

MAX_REPLY = 200       # chars of a visitor_reply; above it the reply is rejected
MAX_TRIES = 2         # an unusable answer puts the line back this many times
MAX_BLOCK = 1200      # chars of the prompt block
TALK_LINES = 4        # lines of the talk kept (scratch.player_talk)
NO_REPLY = "(cevap vermedi)"


_QUOTES = str.maketrans({'"': "'", "\u201c": "'", "\u201d": "'", "«": "'", "»": "'"})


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


def _talk(scratch):
    talk = getattr(scratch, "player_talk", None)
    return [list(line) for line in talk if isinstance(line, (list, tuple)) and len(line) == 2] \
        if isinstance(talk, list) else []


def block(scratch):
    """The Turkish visitor section: the last talk lines and the waiting lines. '' without a
    waiting line. At most MAX_BLOCK chars; the oldest talk lines go first."""
    heard = [line for line in (getattr(scratch, "player_heard", None) or [])][-2:]
    if not heard:
        return ""
    me = getattr(scratch, "name", None)

    def row(who, text):
        return f'{"Sen" if who == me else who}: "{_short(text, MAX_REPLY)}"'

    head = ("\n=== ZİYARETÇİ ===\nKasaba dışından bir ziyaretçi seninle konuşuyor; kendini "
            "tanıtmadıysa kim olduğunu bilmezsin.\n")
    tail = ("Şimdi söylediği:\n" + "\n".join(row(w, t) for w, t in heard) +
            '\nCevabını üst düzey "visitor_reply" alanına yaz (en çok 200 karakter, Türkçe, '
            'kendi sesinle). "social" alanını ziyaretçi için kullanma.\n')
    room = MAX_BLOCK - len(head) - len(tail) - len("Konuşmanız:\n")
    older = []
    for who, text in reversed(_talk(scratch)[-TALK_LINES:]):
        line = row(who, text) + "\n"
        if len(line) > room:
            break
        room -= len(line)
        older.insert(0, line)
    middle = "Konuşmanız:\n" + "".join(older) if older else ""
    return head + middle + tail


def settle(scratch, reply):
    """After a model call that answered: the heard lines are used up. A usable reply
    (visitor_reply) becomes scratch.player_reply and joins player_talk. An unusable one puts
    the lines back (player_tries counts it), at most MAX_TRIES times, then the visitor gets
    NO_REPLY. Returns the lines nobody answered (to remember) or [] when answered."""
    heard = list(getattr(scratch, "player_heard", None) or [])
    scratch.player_heard = []
    if not heard:
        return []
    text = usable_reply(reply)
    tries = getattr(scratch, "player_tries", 0) or 0
    if text is None and tries < MAX_TRIES:
        scratch.player_tries = tries + 1
        scratch.player_inbox = heard + list(scratch.player_inbox or [])
        return []
    scratch.player_tries = 0
    scratch.player_reply = text or NO_REPLY
    talk = _talk(scratch) + [list(line) for line in heard]
    if text:
        talk.append([scratch.name, text])
    scratch.player_talk = talk[-TALK_LINES:]
    return [] if text else heard
