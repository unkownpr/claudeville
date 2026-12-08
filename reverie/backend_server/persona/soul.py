"""The resident's soul in parts: what the step prompt carries of it, chosen by code.

scratch.soul (free text) stays the CORE: it rides in the identity block of the session-start
prompt and of the local system message, a fixed prefix the prompt cache keeps; core_line()
adds the temper toward the unknown there. scratch.soul_parts holds the rest (the town file,
build_town.py): past, values, fears, wishes, way of talking, habits, secrets, belief, people
and the temper. A step prompt carries at most STEP_PARTS of them, picked here from the moment
(who is near, a stranger or an unseen voice, the hour); no model call.

Leaf module, pure: no I/O.
"""

PARTS = ("gecmis", "degerler", "korkular", "arzular", "konusma", "aliskanliklar", "sirlar",
         "inanc")
TEMPERS = ("ürkek", "meraklı", "şüpheci", "kaderci")
LABELS = {"gecmis": "Your past", "degerler": "What you value", "korkular": "Your fears",
          "arzular": "Your wishes", "konusma": "Your way of talking",
          "aliskanliklar": "Your habits", "sirlar": "Your secret (you tell no one)",
          "inanc": "Your belief"}
# The hour turns the part a quiet step shows (every part comes round in a day)
ROTATION = ("gecmis", "aliskanliklar", "arzular", "degerler", "konusma", "korkular", "sirlar")
STEP_PARTS = 2
PART_MAX = 220  # chars of one picked line

# How a temper meets what it cannot explain (a stranger, a voice, a message from nobody)
_TEMPER_TEXT = {
    "ürkek": "You are timid: you flinch, pull back, may pray silently; you do not trust easily.",
    "meraklı": "You are curious: even when startled you ask who it is and what they want.",
    "şüpheci": "You are sceptical: you first look for a game, a joke or tiredness; you want proof.",
    "kaderci": "You are fatalistic: you take it as a sign or fate and meet it calmly.",
}


def _clip(text, limit=PART_MAX):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def parts(scratch) -> dict:
    sp = getattr(scratch, "soul_parts", None)
    return sp if isinstance(sp, dict) else {}


def temper(scratch):
    """The temper toward the unknown, one of TEMPERS, or None."""
    t = parts(scratch).get("bilinmeyene")
    return t if t in TEMPERS else None


def temper_text(scratch) -> str:
    """One English sentence on how this resident meets the unexplained; '' without a temper."""
    return _TEMPER_TEXT.get(temper(scratch), "")


def stranger_form(scratch) -> str:
    """How this resident addresses a stranger, "sen" or "siz": one choice, by age and temper
    (live 2026-12-06: Halime said "sen" and "siz" to the same stranger in one reply). Young
    and curious: "sen"; everyone else: "siz". visitor.address_form may warm it up later."""
    age = getattr(scratch, "age", None)
    young = isinstance(age, int) and not isinstance(age, bool) and age < 30
    return "sen" if young and temper(scratch) == "meraklı" else "siz"


def core_line(scratch) -> str:
    """The identity block's line on the temper and the address to a stranger (fixed per
    resident: prefix-cache safe)."""
    t = temper(scratch)
    if not t:
        return ""
    return (f"Your temper toward the unknown: {t}. {_TEMPER_TEXT[t]} "
            f"You address someone you do not know as \"{stranger_form(scratch)}\" "
            "(Turkish form of address).")


def pick(scratch, names=(), unknown=False, now=None) -> list[str]:
    """At most STEP_PARTS lines of the soul for this step prompt: the belief when something
    unexplained reaches the resident (unknown), the shared past with someone near (names),
    then the part of the hour. [] without soul_parts."""
    sp = parts(scratch)
    if not sp:
        return []
    out = []
    if unknown and sp.get("inanc"):
        out.append(f"{LABELS['inanc']}: {_clip(sp['inanc'])}")
    people = sp.get("insanlar") if isinstance(sp.get("insanlar"), dict) else {}
    for name in names:
        if len(out) >= STEP_PARTS:
            break
        if people.get(name):
            out.append(f"You and {str(name).split()[0]}: {_clip(people[name])}")
    if len(out) < STEP_PARTS:
        hour = getattr(now, "hour", 0) or 0
        for i in range(len(ROTATION)):
            key = ROTATION[(hour + i) % len(ROTATION)]
            if sp.get(key):
                out.append(f"{LABELS[key]}: {_clip(sp[key])}")
                break
    return out[:STEP_PARTS]
