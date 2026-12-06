"""Turkish text helpers. A leaf module: nothing here imports the rest of persona."""

_FOLD = str.maketrans("çğıöşüâîû", "cgiosuaiu")


def low(text):
    """Lowercase with the Turkish dotted/dotless I: "İ" -> "i", "I" -> "ı".

    str.lower() makes "İ" an "i" plus U+0307, so "İçiyor" stopped matching "iç(iyor"."""
    return (text or "").replace("İ", "i").replace("I", "ı").replace("\u0307", "").lower()


def fold(text):
    """low() with the diacritics folded (ç ğ ı ö ş ü and the circumflex vowels to ASCII),
    for comparing a spoken name with a registry name typed without Turkish letters."""
    return low(text).translate(_FOLD)


# Texts the town shows and remembers. "is idle" is what older runs saved; both read as noise.
TR_WEEKDAYS = ("Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar")
IDLE_TEXT = "düşünceli duruyor"


def idle_text(name):
    """The action line of a resident with nothing yet to show: "Hasan düşünceli duruyor"."""
    return f"{name} {IDLE_TEXT}"


def is_idle(text):
    """An action line that says nothing: the old "X is idle" or idle_text() itself."""
    text = text or ""
    return "is idle" in text or text.split(" @ ")[0].rstrip(" .").endswith(IDLE_TEXT)


def date_text(day, year=False):
    """"7 Aralık Pazartesi", with the year "7 Aralık 2026 Pazartesi"."""
    from persona.almanac import TR_MONTHS
    return (f"{day.day} {TR_MONTHS[day.month - 1]}" + (f" {day.year}" if year else "")
            + f" {TR_WEEKDAYS[day.weekday()]}")


def clock_line(when):
    """"7 Aralık Pazartesi, 06:41" for the prompt's TIME line."""
    return f"{date_text(when)}, {when:%H:%M}"


# -- case suffixes on a name (a person, a place, a room) -------------------------------------
# One core for every case. Vowel harmony follows the last vowel of the written name. Turkish
# spelling puts the apostrophe only after a proper name, so it is read off the word that takes
# the suffix: "Recep'e", "Çınarlı Okulu'na", but "sınıfa", "Yılmazların evine" (town data
# writes proper names capitalised and rooms, objects and "X'lerin evi" in lower case). A
# phrase whose last word carries the 3rd person possessive ("kıraathane salonu", "Çınarlı
# Okulu") takes the n buffer; a common noun's final p ç k softens before a vowel ("kitaba").
VOWELS = "aıoueiöü"
_HARD = "fstkçşhp"
_FOUR = {"a": "ı", "ı": "ı", "e": "i", "i": "i", "o": "u", "u": "u", "ö": "ü", "ü": "ü"}
_SOFT = {"p": "b", "ç": "c", "k": "ğ"}
_POSSESSIVE_END = "ıiuü"
_COMPOUNDS = {"buzdolabı"}  # one-word compounds with the possessive: "buzdolabına"


_CIRCUMFLEX = str.maketrans("âîû", "aiu")


def last_vowel(word):
    return next((ch for ch in reversed(low(word).translate(_CIRCUMFLEX)) if ch in VOWELS), "e")

# Loanword names whose final "l" is palatal, so they take front-vowel endings (Kemal'den)
FRONT_NAMES = {"kemal", "cemal", "nihal", "kamal", "helal"}


def _harmony(word):
    """The vowel the suffix harmonises with: the last one, front for a FRONT_NAMES name."""
    tail = low(word).split()[-1:] or [""]
    return "e" if tail[0] in FRONT_NAMES else last_vowel(word)


def _back(word):
    return _harmony(word) in "aıou"


def _ends_vowel(word):
    return low(word)[-1:] in VOWELS


def is_proper(name):
    """The word that takes the suffix is a proper name: it is written capitalised."""
    last = (name or "").split()[-1:] or [""]
    return last[0][:1].isupper()


def _possessive(name):
    """ "kıraathane salonu", "Çınarlı Okulu", "Buse'nin odası": a compound whose last word
    ends in the possessive -(s)ı, so a case suffix comes after the n buffer.
    ponytail: by form, two words or more ending in ı i u ü; a full person name ending so
    ("Ayşe Ünlü") would read as one, every caller passes a first name or a place."""
    return (len((name or "").split()) > 1 and low(name)[-1:] in _POSSESSIVE_END) \
        or low(name) in _COMPOUNDS


def _case(name, case):
    """`name` with its case suffix: 'dat' -(y)a, 'acc' -(y)ı, 'gen' -(n)ın, 'loc' -da,
    'abl' -dan."""
    name = name or ""
    sep = "'" if is_proper(name) else ""
    back = _back(name)
    stem, ends_vowel = name, _ends_vowel(name)
    if case in ("dat", "acc", "gen") and not sep and not ends_vowel \
            and name[-1:] in _SOFT and len([c for c in low(name.split()[-1]) if c in VOWELS]) > 1:
        stem = name[:-1] + ("g" if name[-2:-1] == "n" and name[-1] == "k" else _SOFT[name[-1]])
    if case in ("loc", "abl"):
        if _possessive(name):
            out = "n" + ("da" if back else "de")
        else:
            out = ("t" if low(name)[-1:] in _HARD else "d") + ("a" if back else "e")
        return f"{stem}{sep}{out}{'n' if case == 'abl' else ''}"
    if case == "gen":
        return f"{stem}{sep}{'n' if ends_vowel else ''}{_FOUR[_harmony(name)]}n"
    buffer = ("n" if _possessive(name) else "y") if ends_vowel else ""
    vowel = ("a" if back else "e") if case == "dat" else _FOUR[_harmony(name)]
    return f"{stem}{sep}{buffer}{vowel}"


def dative(name):
    """ "Zehra'ya", "Has Fırın'a", "Çınarlı Okulu'na", "sınıfa", "kıraathane salonuna"."""
    return _case(name, "dat")


def accusative(name):
    """ "Zehra'yı", "Hasan'ı", "Selin'i", "Klaus'u", "mutfağı", "oturma odasını"."""
    return _case(name, "acc")


def genitive(name):
    """ "Maria'nın", "Klaus'un", "Selin'in", "banyonun"."""
    return _case(name, "gen")


def locative(name):
    """ "Hobbs Cafe'de", "Recep'te", "Çınarlı Okulu'nda", "sınıfta"."""
    return _case(name, "loc")


def ablative(name):
    """ "Kemal'den", "Recep'ten", "Yılmazların evinden"."""
    return _case(name, "abl")


def at_clock(when):
    """ "12:03'te", "11:31'de": the time with its locative, as it is read aloud."""
    n = when.minute or when.hour % 24
    if n % 10:
        suffix = {1: "de", 2: "de", 3: "te", 4: "te", 5: "te", 6: "da", 7: "de", 8: "de",
                  9: "da"}[n % 10]
    else:
        suffix = {0: "da", 1: "da", 2: "de", 3: "da", 4: "ta", 5: "de"}[n // 10 % 6]
    return f"{when:%H:%M}'{suffix}"
