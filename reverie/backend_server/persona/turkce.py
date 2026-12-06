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


# -- case suffixes on a name (a person, a place) ---------------------------------------------
# Vowel harmony follows the last vowel of the written name; a name ending in a vowel takes the
# buffer letter (y, n); the apostrophe separates the suffix from a proper name. One place for all.
VOWELS = "aıoueiöü"
_HARD = "fstkçşhp"
_FOUR = {"a": "ı", "ı": "ı", "e": "i", "i": "i", "o": "u", "u": "u", "ö": "ü", "ü": "ü"}


def last_vowel(word):
    return next((ch for ch in reversed(low(word)) if ch in VOWELS), "e")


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


def dative(name):
    """ "Zehra'ya", "Hasan'a", "Hobbs Cafe'ye": -(y)a/-(y)e."""
    return f"{name}'{'y' if _ends_vowel(name) else ''}{'a' if _back(name) else 'e'}"


def accusative(name):
    """ "Zehra'yı", "Hasan'ı", "Selin'i", "Klaus'u": -(y)ı/-(y)i/-(y)u/-(y)ü."""
    return f"{name}'{'y' if _ends_vowel(name) else ''}{_FOUR[_harmony(name)]}"


def genitive(name):
    """ "Maria'nın", "Klaus'un", "Selin'in": -(n)ın/-(n)in/-(n)un/-(n)ün."""
    return f"{name}'{'n' if _ends_vowel(name) else ''}{_FOUR[_harmony(name)]}n"


def locative(name):
    """ "Hobbs Cafe'de", "Burak'ta": -de/-da/-te/-ta."""
    return f"{name}'{'t' if low(name)[-1:] in _HARD else 'd'}{'a' if _back(name) else 'e'}"


def ablative(name):
    """ "Kemal'den", "Burak'tan": -den/-dan/-ten/-tan."""
    return f"{locative(name)}n"


def at_clock(when):
    """ "12:03'te", "11:31'de": the time with its locative, as it is read aloud."""
    n = when.minute or when.hour % 24
    if n % 10:
        suffix = {1: "de", 2: "de", 3: "te", 4: "te", 5: "te", 6: "da", 7: "de", 8: "de",
                  9: "da"}[n % 10]
    else:
        suffix = {0: "da", 1: "da", 2: "de", 3: "da", 4: "ta", 5: "de"}[n // 10 % 6]
    return f"{when:%H:%M}'{suffix}"
