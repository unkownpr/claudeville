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
