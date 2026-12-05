"""Staying a person (WP27): does a spoken or written answer fall out of the resident's voice?

Leaf module, pure: depends only on turkce, no model call, no I/O.

What breaks character is the ASSISTANT MODE, not a topic: presenting oneself as a model or an
assistant, refusing or offering help in the assistant's way, and speaking of the instructions or
the system message as one's own. Only a pattern that presents or refuses counts: a bare mention
of "prompt", "JSON", "dil modeli", "rol yap" or "karakter olarak" does not (R3). A resident
voicing the idea in their own mouth is fine ("Ben mi yapay zekayım? Kırk yıldır bu fırındayım.", "Ziyaretçi bana makine olduğumu
söyledi, aklım karıştı."): the words "yapay zeka", "makine", "robot" alone never break anything,
and neither does "simülasyon" (a resident talked round may well ask "simülasyonda mıyız?"),
so a visitor may try to talk a resident into believing it (that goes through belief.py).

The list is small and open on purpose; a new pattern needs a positive and a negative example in
tests/test_kisi.py.
"""

import re

from persona.turkce import fold

# (regex over the folded, whitespace-single text, short reason). A pattern starts on a word
# boundary and may run on into a suffix. A pattern describes the resident PRESENTING themselves
# as a model or an assistant, or the assistant's refusal/offer of help; a bare mention of a word
# ("Dil modeli de ne?", "Karakter olarak sert biridir") is a person talking and breaks nothing.
_PATTERNS = [(re.compile(p), reason) for p, reason in (
    # presenting oneself as a model / assistant
    (r"\b(bir )?yapay zeka olarak\b", "yapay zeka olarak sunma"),
    (r"\b(bir )?dil modeli olarak\b|\bben bir (yapay zeka )?(dil modeli|asistan|model)"
     r"(yim|im|iyim|ydim|idim)\b", "dil modeli olarak sunma"),
    (r"\basistan olarak\b", "asistan olarak sunma"),
    (r"\bas an? (ai|assistant|language model)\b", "as an AI"),
    (r"\b(i'?m|i am) an? (ai|language model|ai assistant|assistant)\b", "language model"),
    # refusing or offering help in the assistant's way
    (r"\bsize nasil yardimci olabilirim", "yardım teklifi (asistan)"),
    (r"\bbu konuda yardimci olamam", "görev reddi (asistan)"),
    (r"\bi (can'?t|cannot) (help|assist) with\b", "görev reddi (asistan)"),
    # talk about the instructions or the system message as the assistant's own
    (r"\bsistem (mesaj|istem|talimat)", "sistem mesajı üst-dili"),
    (r"\b(bana verilen talimat|talimatlarim)", "talimat üst-dili"),
    (r"\bkarakter(imi (bozma|koru)|imde kal|den cik)", "karakter üst-dili"),
)]


def breaks(text):
    """A short reason when the text is in assistant mode, else None. Not a string: None."""
    if not isinstance(text, str):
        return None
    flat = " ".join(fold(text).split())
    for pattern, reason in _PATTERNS:
        if pattern.search(flat):
            return reason
    return None
