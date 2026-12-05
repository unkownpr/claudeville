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
