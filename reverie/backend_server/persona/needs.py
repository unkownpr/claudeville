"""
Bodily needs: hunger, fatigue and bladder rise with simulated time and
drop while the persona does a matching action. The LLM never sees numbers,
only how the body feels.
"""

import datetime
import re

from persona import places
from persona.turkce import low as _low

# Points per simulated minute (0-100 scale). A real body: "a little peckish"
# about 2.8 h after a full meal, the bathroom about every 3-4 h (a run with
# 100/300 and 100/360 sent three people to the toilet 8 times and Maria to
# eat 4 times in one morning).
RISE = {"hunger": 100 / 420, "fatigue": 100 / 960, "bladder": 100 / 480}
RELIEF = {"hunger": 100 / 30, "fatigue": 100 / 420, "bladder": 100 / 5}
RELIEF_WORDS = {
    # Turkish stems are kept long: "öğle" alone is also "öğleden sonra" (afternoon),
    # "uyu" is also "uyuyamıyor" (cannot sleep) and "uyum" (harmony).
    # "yiyor/yiyip/yemeğini": a run with only "yemek" missed every "tost yiyor"
    # and people ate three times in 100 minutes.
    "hunger": ("eat", "breakfast", "lunch", "dinner", "snack", "meal", "yemek", "yemeğ",
               "kahvalt", "atıştır", r"yi(yor|yip|yerek)"),
    "fatigue": ("sleep", "nap", "go to bed", "uyuyor", "uyumak", "uyumaya", "uyuyakal",
                "uyuklu", r"uyku\b", "uykuya", "uykuda", "yatağa"),
    # "banyo": a run counted 9 of 25 toilet trips, every missed one said "banyo"
    "bladder": ("bathroom", "toilet", "restroom", "tuvalet", "lavabo", "banyo",
                "ihtiyacını gider"),
}
# The toilet itself, whatever else the action says
TOILET_RE = re.compile(r"ihtiyacını gider|tuvaleti kullan|tuvalete gir|us(e|es|ing) the "
                       r"(toilet|bathroom)", re.I)
# Leaving the bathroom, a shower, washing up or the morning routine there is not
# the toilet ("banyodan çıkıp tezgâha dönüyor", "mutfak lavabosunda fincanları yıkıyor"),
# nor is getting ready, cleaning it or waiting outside it. No "diş": with re.I
# Python folds ı and i, so "dışarı çıkıp tuvalete gidiyor" was not the toilet.
NOT_TOILET_RE = re.compile(
    r"\b(banyo|tuvalet|lavabo)\w*?(dan|den|tan|ten)\b|\bout of the (bathroom|toilet)"
    r"|\bduş|\bshower|banyo yap|\bbath(e|es|ing)?\b|\byık(a|ıy|an)|fırçal|t[ıi]raş"
    r"|\bbrush|\bhazırlan|\bmakyaj|\btar(ıyor|ayıp|ayarak)\b|\btemizl|\bsüpür|\bbekl"
    r"|\bclean|\bwait"
    # "tuvalet ihtiyacını erteliyor" on a library sofa emptied the bladder (run 13)
    r"|\bertel|sonraya bırak|\btut(uyor|arak|up)\b", re.I)
TOILET_ACTION = "tuvaleti kullanıyor"  # what a walk to a toilet becomes on arrival
MEAL_WORDS = ("breakfast", "lunch", "dinner", "meal", "yemek", "yemeğ", "kahvalt")
# A dish on its own counts too ("yoğurt ve meyve").
# Not "meyve suyu", a juice (inceleme-b26 #5: "Buyur Klaus, meyve suyun" was a meal).
FOOD_WORDS = ("tost", "yoğurt", "sandviç", "çorba", "simit", "börek", "omlet", "salata",
              "makarna", r"meyve(?!\s+suy)")
# "kekten bir lokma" is cake; "kekik" (thyme) and "kekeliyor" (stutters) are not.
# "pasta" is a cake too (run 19: served, never billed nor eaten); "pastane" is the shop.
# Plain food on its own is a bite: run 20, "aldığı peynir ve ekmeği yiyor" was a meal the
# till did not know ("buzdolabından peynir ve ekmek alıp hızlıca atıştırıyor").
# These lists are the one food vocabulary: money.FOOD_THING_RE is built from them.
SNACK_WORDS = ("snack", "atıştır", "kurabiye", "kek(?!ik|el|em)", "pasta(?!ne)", "bisküvi",
               "çikolata", "cips", "kraker", "tatlı", "peynir", "ekmek", "ekmeğ", "zeytin",
               "poğaça")
JUICES = ("portakal", "elma", "vişne", "nar", "meyve", "şeftali", "kayısı", "havuç",
          "domates", "limon", "üzüm", "ananas", "çilek", "karpuz", "greyfurt", "mandalina",
          "armut", "şalgam", "mango")
# "kahvehane/kahveci" (a place, a seller), "kahve rengi", "çayır" (meadow), "çaydanlık",
# "çaycı", "çay ocağı/bahçesi/evi" are no drink; "kahvesi", "çayını", "çaylar" are.
COFFEE_NOT = r"(?!\s?rengi|ci|hane)"
TEA_NOT = r"(?!ır|yolu|danl|cı|evi|\s(?:ocağ|bahçe|evi))"
DRINK_WORDS = ("coffee", "kahve" + COFFEE_NOT, "çay" + TEA_NOT, "süt", "tea", "milk",
               rf"(?:{'|'.join(JUICES)}) suyu", "americano", "latte", "espresso",
               "kakao", "ayran", "juice", "limonata")
# Water is its own thing: free, and no food (run 20: "Buyur suyun" was a 25 TL coffee
# twice and fed Klaus 8). Not a juice ("portakal suyu", "şeftali suyun") nor a dish's own
# ("çorba suyu", "çorbasının suyunu içiyor"), inceleme-b26 #5. "Klaus'un suyu" is water.
_NOT_WATER = "".join(f"(?<!{w} )" for w in JUICES + ("çorba",)) + r"(?<!s[ıiuü]n[ıiuü]n )"
WATER_WORDS = (_NOT_WATER + r"su\b", _NOT_WATER + "suyu", "water")
# Finishing a dish is eating it ("akşam yemeğini bitiriyor"); "çalışmayı bitirip" and
# "çorbasını bitirdikten sonra ... yola çıkıyor" (done eating; run 13 billed 60 TL for
# it in the library) are not.
_FINISHING = (r"\b(" + "|".join(MEAL_WORDS + FOOD_WORDS + SNACK_WORDS + DRINK_WORDS
                                + WATER_WORDS)
              + r")\w*\s+bitir(iyor|meye|erken|mek)")
# Chewing and sipping verbs. Run 13 missed "kaşıkla yemeye başlıyor", "kekten bir lokma
# alıyor" and "tostunu ısırıyor": Klaus paid five meals and was fed two and a half.
# Only as verbs: "bir lokma bile yemedi", "kaşıkları yıkıyor", "ısırgan çayı" and
# "çiğnenmiş sakız" fed people (inceleme-b12 #2).
# Not the noun: "hafif bir atıştırmalık hazırlıyor" fed Isabella 44->22 (run 18 13:23);
# taken ("buzdolabından bir atıştırmalık alıyor") it is still had, as before
_CHEW = (r"\b(yi(yor|yip|yerek)|yerken"
         r"|atıştır(?!malı[kğ](?!\w*(\s+bir\s+şey\w*)?\s+al(ıyor|ıp|arak)\b))"
         r"|kahvaltı\w* (yap|ed)|eat"
         r"|lokma(?!\w*\s+(bile\s+)?ye?me)|ısır(ıyor|ıp|arak|ık al)|kaşıkl(ıyor|ayıp|ayarak)"
         r"|çiğn(iyor|eyip|eyerek)|yemeye\b(?! (karar|niyet|gid|çık))|yemeğe (başl|devam|koyul)"
         # Run 15: "basit bir şeyler pişirip karnını doyuruyor" fed nobody. Verb forms
         # only: "doyurucu" is a dish, "doyurmak için" a reason to go and cook
         r"|doyur(uyor|up|arak|urken)\b"
         # Run 16: "buzdolabından bir şeyler alıp açlığını gideriyor" fed nobody (not
         # "açlığını gidermek için", a reason to go)
         r"|açlığını gider(iyor|ip|erek)\b)")
_SIP = r"\b(iç(iyor|ip|erek)|yudum|drink|sip(s|ping)?\b)"
_CHEWING_RE = re.compile(_CHEW, re.I)
_SIPPING_RE = re.compile(_SIP, re.I)
# Hunger goes only while something is being eaten or drunk now. A meal word
# alone fed people: "kahvaltı saatini bekliyor" 41->0, "yemeğinden sonra
# dinleniyor" 62->27, "akşam yemeğini sipariş ediyor" 90->51.
EATING_NOW_RE = re.compile(rf"{_CHEW}|{_SIP}|\btadın|{_FINISHING}|\bhaving\b", re.I)
# Made, served, bought, ordered, waited for or thought about is not eaten
# ("Maria için tost hazırlıyor"), unless a chewing verb says it is: "tost hazırlıyor,
# ayakta yiyor" and "sandviçini yiyor ve Isabella'yı bekliyor" are. With only a
# sipping verb it is the drink ("kahve içip akşam yemeğini bekliyor").
NOT_EATING_RE = re.compile(
    r"hazırlıyor|pişiriyor|servis|getiriyor|veriyor|satıyor|alıyor|sipariş (ed|ver)iyor"
    r"|\bbekl|düşün|\bizl", re.I)
# A drink alone or a snack takes the edge off; a meal takes it all (points per sitting)
HUNGER_CAP = {"drink": 10, "snack": 25}
# A recognised meal sitting takes at least this much at once: the LLM's meals last
# 5-10 minutes, and at RELIEF alone Klaus ate twice and stayed at hunger 100.
MEAL_FIRST = 50
STARVING = 95  # hunger this high for STARVING_MIN is said and felt (once a stretch)
STARVING_MIN = 60
FEELINGS = {
    # Tier 1 is background: worded so it does not read as a task
    "hunger": ("a little peckish, nothing that can't wait", "hungry", "starving"),
    "fatigue": ("a bit tired", "tired", "exhausted"),
    "bladder": (
        "you will want the bathroom at some point, no hurry",
        "you really need the bathroom",
        "you desperately need the bathroom",
    ),
}
LEVELS = (40, 65, 85)
CRITICAL = LEVELS[-1]
DEFAULT = {"hunger": 20.0, "fatigue": 10.0, "bladder": 10.0}

# An action that is itself a walk ("Hobbs Cafe'ye yürüyor", "kütüphaneye
# dönüyor"). Not a walk for exercise ("yürüyüş yapıyor"), not tossing in bed
# ("dönüp duruyor") and not sitting down at a desk or going live ("bilgisayarının
# başına geçip yayını açıyor" was a walk: no wage and no stream for 153 minutes).
TRAVEL_RE = re.compile(
    r"\b(walk(s|ing)? (to|toward|towards|home|back|over|into|across)\b|going to|goes to"
    r"|heading|head(s)? (to|toward|home|back)|on (his|her|their|my|the) way)"
    r"|\byürü(yor|yerek|yüp)\b|\bgid(iyor|ip|erken)\b|\bdön(üyor|üp|erken)\b(?! dur)"
    r"|(?<!başına )(?<!yayına )\bgeç(iyor|ip|erken)\b|\bçık(ıyor|ıp|arken)\b|\bvar(ıyor|ıp)\b"
    r"|yola çık|\byolda\b",
    re.I,
)
# Only the first clause says what is happening now: "kahvaltı yapıyor, sonra
# işe gidiyor" is breakfast.
_LATER_RE = re.compile(r",|;|\b(?:sonra|ardından|then)\b", re.I)
# A clause with its own verb ("kahvaltı yapıyor"); "çorbasını bitirdikten" has none and
# belongs to what follows ("... sonra kütüphaneye dönmek için yola çıkıyor").
_FINITE_RE = re.compile(r"\w(yor|yorlar)\b|\w\wing\b", re.I)
NIGHT_SLEEP_MIN = 180  # minutes; shorter lying down in the day is a nap
# Falling asleep late in the evening is the night, before one's sleep hours too: run 17,
# Maria (01-09) "yatağına uzanıp uykuya dalıyor" at 22:47 for 120 min had no dream
# Run 23, Klaus at 22:55 "odasına dönüp yatağına uzanıyor, uyumaya çalışıyor" (fatigue 83,
# sleep 23-07) had no dream: trying to sleep in bed late is the night too.
# Run 28, 21:25 (hakem-kosu28 #7): "yatağına uzanıyor ve uyuyor" too
FALLS_ASLEEP_RE = re.compile(r"uykuya dal|uyuyakal"
                             r"|yatağ(a|ına)\s+(uzanıp|girip|(uzanıyor|giriyor)\s+ve)\s+uyu"
                             r"|uyumaya çalış", re.I)
# Not asleep yet: run 23, Isabella dreamt at 22:14 on "yatakta gözleri kapalı, uykuya
# dalmadan dinleniyor" and was "yatakta uyuyor" only at 22:59. Still resting (is_asleep).
NOT_ASLEEP_YET_RE = re.compile(r"uykuya dal(madan|mıyor|amıyor|amadan)|uyumadan", re.I)
# Cannot sleep is no sleep: "uykuya dalamıyor" and "yatağa giremedi" carry the sleep stems
# "uykuya"/"yatağa" ("uyuyamıyor" has none); lying in bed that way in the sleep hours is awake.
# A negation counts only when it is the resident's present action: "uyuyabilmek için" (to
# be able to) and "uyumadığı için" / "uykusuz geçen" (a past night) are reasons, not the act.
CANT_SLEEP_RE = re.compile(
    r"uykuya dal(amı|amadı|amay|amaz)|uyuyam(ı|ad|ay|az)|uyuyabil(emi|miyor|medi|mez)|uyumu(yor|yo[rz])"
    r"|uyumadı|yatağ(a|ına)\s+gir(emedi|emiyor|emeden|emeyip|emeyince|miyor|medi)"
    r"|uyku(su)? (tutmuyor|gelmiyor|girmiyor)|uykusu(z|nu alamı)", re.I)
# ... and a positive sleep verb later in the same sentence says the sleep happens anyway.
SLEEPS_RE = re.compile(r"uyuyor|uykuya dal(ıyor|dı|ıp)|uyudu|uyumaya başl|uyuyakal", re.I)


def cant_sleep(action):
    """The action says the resident cannot sleep (CANT_SLEEP_RE) and does not then sleep."""
    for m in CANT_SLEEP_RE.finditer(action):
        if not SLEEPS_RE.search(re.split(r"[.!?]", action[m.end():], maxsplit=1)[0]):
            return True
    return False


LATE_EVENING_HOUR, EARLY_MORNING_HOUR = 21, 5
IN_BED_RE = re.compile(r"yata[kğ]", re.I)
FALLS_ASLEEP_MIN = 60  # dozing off outside bed is the night only this long
# Lying down worn out late (_exhausted_in_bed) is the night only this long: 10 min at
# 21:30 dreamt and compacted, the bed at 23:00 compacted again (inceleme-b22 #4)
EXHAUSTED_BED_MIN = 30
# Eyes closed in bed (in the sleep hours) is sleep; with a phone or a book it is not.
# "yatağına uzanıp" counted as awake and Klaus lay in bed for 1.5 h without resting.
RESTING_RE = re.compile(
    r"gözler(i|ini) kapa|eyes closed|yatakta\b[^,;]*\buzan|yatağ(a|ına)\b[^,;]*\buzan", re.I)
# "dinl" is listening (dinliyor), not resting (dinlendiriyor). "kitabını karıştırıyor"
# (run 18, Maria 21:40) is a book too. Thinking over the day is awake: run 22, Isabella
# "yatağına uzanıp gün boyunca olanları düşünerek dinleniyor" at 21:57 dreamt and compacted,
# an hour before "yatağına girip uyumaya hazırlanıyor".
AWAKE_IN_BED_RE = re.compile(
    r"telefon|kita[pb]|karıştır|oku|mesaj|izl|yaz|konuş|dinl(?!en)|düşün|phone|read|think",
    re.I)
# ... unless it is put away: run 28, 21:25 Klaus's "Kitabını bırakıp yatağına uzanıyor ve
# uyuyor" at fatigue 90 was reading in bed, a 120-min nap without a dream (hakem-kosu28 #7).
# The thing and at most one word before the verb ("kitabını komodine bırakıp").
PUT_AWAY_RE = re.compile(r"\b\w+\s+(?:\w+\s+)?(?:bırak|kapat|kenara koy)\w*", re.I)


def _awake_in_bed(action):
    """A phone, a book or a thought in bed (AWAKE_IN_BED_RE) not put away (PUT_AWAY_RE)."""
    return bool(AWAKE_IN_BED_RE.search(PUT_AWAY_RE.sub(" ", action))
                or cant_sleep(action))


# Sleeping, not lying down to rest: a sleep word or eyes closed. Only this is the night
# (dream and day-end compaction) short of NIGHT_SLEEP_MIN; "yatağına uzanıp dinleniyor"
# still rests the body (_exhausted_in_bed). "gözleri yavaş yavaş kapanıyor" (run 15) closes.
EYES_CLOSED_RE = re.compile(r"gözler(i|ini)\b[^,;]*\bkapa|eyes (are )?clos", re.I)
# A new meal starts after this long without eating (one meal spans many steps).
MEAL_GAP_MIN = 20
# What is said after the walk ("tuvalete gidip ihtiyacını gideriyor").
_AFTER_WALK_RE = re.compile(r"^[\s,;.]*(?:(?:ve|sonra|ardından|and|then)\b)?\s*", re.I)
DEFAULT_SLEEP_HOURS = (22, 7)


def matches(words, text):
    """Word-start match, so "eat" hits "eating" but not "theater"."""
    return any(re.search(rf"\b{w}", text) for w in words)


def _now_part(description):
    """The clauses up to the first with its own verb: what is happening now."""
    parts = _LATER_RE.split(description or "")
    for i, part in enumerate(parts):
        if _FINITE_RE.search(part):
            return " ".join(parts[:i + 1])
    return description or ""


def is_travel(description):
    """Is the action, as it stands now, a walk somewhere?

    "çorbasını bitirdikten sonra kütüphaneye dönmek için yola çıkıyor" is a walk:
    its first clause has no verb of its own.
    """
    return bool(TRAVEL_RE.search(_now_part(description)))


# Run 17, 17:35: "Klaus yemeğini yerken tezgahın arkasından kafeyi izliyor" fed Isabella
# 49 -> 0. "yerken" after someone's name is their meal. Not "Akşam yemeğini yerken",
# "Maria ile yerken" nor "Isabella'nın getirdiği tostu yerken" (a genitive); without a
# name it is one's own ("tostunu yerken telefonuna bakıyor" still eats).
_OTHERS_MEAL_RE = re.compile(
    r"\b(?P<name>[A-ZÇĞİÖŞÜ]\w*)(?=\s+(?!ile\b|ve\b|için\b)(?:\w+\s+){0,2}?yerken\b)")
_NOT_A_NAME = MEAL_WORDS + FOOD_WORDS + SNACK_WORDS + DRINK_WORDS + WATER_WORDS + (
    "akşam", "öğle", "sabah", "gece")
# The town's first names, filled by Persona.__init__. inceleme-b20 #1: "Mutfakta
# yemeğini yerken", "Simidini yerken" read the first word as a name (not fed, not
# billed). Empty (no server, as in most tests): any capitalised word but a meal word.
RESIDENTS: set[str] = set()


def _is_name(word):
    if RESIDENTS:
        return word in RESIDENTS
    return not matches(_NOT_A_NAME, _low(word))


def _own_meal(action):
    """The action without a "yerken" that is someone else's meal (a name before it)."""
    if any(_is_name(m.group("name")) for m in _OTHERS_MEAL_RE.finditer(action)):
        return re.sub(r"\byerken\b", "", action, flags=re.I)
    return action


# A meal word as a time or a stand-in names no meal: run 20, "akşam yemeğine kadar ...
# küçük bir atıştırmalık alıyor" was billed and fed as dinner. "yemekten sonra", "öğle
# yemeğinden önce", "akşam yemeği yerine", "kahvaltı saatine kadar". An object before
# "önce" is first, not a time: "akşam yemeğini önce Klaus'a veriyor" (inceleme-b26 #7).
_ALL_FOOD = MEAL_WORDS + FOOD_WORDS + SNACK_WORDS + DRINK_WORDS + WATER_WORDS
UNTIMED_RE = re.compile(
    r"\b(?:yeme[kğ]|kahvalt|breakfast|lunch|dinner|meal)\w*"
    r"(?:\s+(?:saat|vakt|zaman)\w*)?(?<!n[ıiuü])\s+(?:kadar|dek|değin|önce\w*|sonra\w*|until"
    r"|before|after)\b"
    # ... and what is had instead of something is not that ("kahve yerine su içiyor")
    r"|\b(?:" + "|".join(_ALL_FOOD) + r")\w*\s+(?:yerine|instead)\b", re.I)
_KINDS = (("meal", MEAL_WORDS + FOOD_WORDS), ("snack", SNACK_WORDS), ("drink", DRINK_WORDS),
          ("water", WATER_WORDS))
# A food word ending in with-case or before "ile"/"yanında"/a vessel goes along, it is not
# what is had: "tostunu kahvesiyle yiyor", "kurabiye tabağının yanında kahvesini yudumluyor"
_ALONG = r"(?!\w*(?:y?l[ae]\b|\s+(?:ile|yanında|eşliğinde)\b|\s+(?:tabağ|tabak|fincan|bardağ|bardak|kalıb|kalıp)))"
_KIND_RES = [(kind, re.compile(r"\b(?:" + "|".join(words) + ")" + _ALONG, re.I))
             for kind, words in _KINDS]
_KIND_RANK = {"water": 0, "drink": 1, "snack": 2, "meal": 3}
# Taking it is having it here ("tezgâhtan bir atıştırmalık alıyor"), for its object
_TAKE_RE = r"\bal(ıyor|ıp|arak)\b"
_VERB_RE = re.compile(rf"{_CHEW}|{_SIP}|{_FINISHING}|{_TAKE_RE}", re.I)
# Between a meal word and "atıştır": waited for or a purpose, not its object
_NOT_OBJECT_RE = re.compile(r"ken\b|\bbekl|\biçin\b", re.I)


def untimed(text):
    """The text without meal words of time or stand-in ("akşam yemeğine kadar")."""
    return UNTIMED_RE.sub(" ", text or "")


def object_kind(text):
    """The kind ("meal", "snack", "drink", "water") of what is eaten, drunk or taken: the
    food words before each such verb, in its clause and after the verb before it (Turkish
    puts the object first), the highest of them; "atıştır" is a snack unless a meal is its
    object.
    Eating right after taking eats what was taken ("bir kurabiye alıp yiyor"), and a take
    followed by eating is that eating. None when a chewing verb names nothing ("kahvesini
    içip yemeye başlıyor") or no verb names anything (the caller's old reading)."""
    text = text or ""
    foods = [(m.start(), kind) for kind, rx in _KIND_RES for m in rx.finditer(text)]
    kinds, prev_end, taken = [], 0, None
    for verb in _VERB_RE.finditer(text):
        clause_start = max(text.rfind(",", 0, verb.start()), text.rfind(";", 0, verb.start()))
        lo = max(prev_end, clause_start)
        near = [k for at, k in foods if lo <= at <= verb.start()]
        prev_end = verb.end()
        take = bool(re.match(_TAKE_RE, verb.group(), re.I))
        # One eats food and drinks a drink: "kahvesi ve pastasıyla oturup yiyor" eats the cake
        if _SIPPING_RE.match(verb.group()):
            near = [k for k in near if k in ("drink", "water")]
        elif not take and "bitir" not in _low(verb.group()):
            near = [k for k in near if k in ("meal", "snack")]
        kind = max(near, key=_KIND_RANK.get) if near else taken
        if taken and not take:
            kinds.pop()  # what was taken is what this verb has
            kind = max(kind, taken, key=_KIND_RANK.get)
        if _low(verb.group()).startswith("atıştır"):
            # A snack, unless a meal is its object: "tost hazırlayıp atıştırıyor" was a
            # 25-point bite of a toast (inceleme-b26 #8). Not a meal waited for or meant
            # ("akşam yemeğini beklerken bir şeyler atıştırıyor")
            last = max(((at, k) for at, k in foods if lo <= at < verb.start()), default=None)
            meal_obj = last and last[1] == "meal" \
                and not _NOT_OBJECT_RE.search(text, last[0], verb.start())
            kind = "meal" if meal_obj or taken == "meal" else "snack"
        taken = kind if take else None
        if kind:
            kinds.append(kind)
        elif not take and not _SIPPING_RE.match(verb.group()):
            return None  # eats something it does not name: the old reading
    return max(kinds, key=_KIND_RANK.get) if kinds else None


def only_water(text):
    """Water is the only drink the text names."""
    return matches(WATER_WORDS, text) and not matches(DRINK_WORDS, text)


def hunger_kind(action):
    """"meal", "snack" or "drink" being eaten or drunk now, else None (water: None)."""
    text = untimed(_low(_own_meal(action or "")))
    if not EATING_NOW_RE.search(text):
        return None
    if NOT_EATING_RE.search(text) and not _CHEWING_RE.search(text):
        # "kahvesini yudumlayarak sandviçini bekliyor": the coffee, not the sandwich
        return "drink" if _SIPPING_RE.search(text) and not only_water(text) else None
    # What is eaten or taken wins over a meal word elsewhere in the sentence
    obj = object_kind(text)
    if obj:
        return None if obj == "water" else obj
    if matches(MEAL_WORDS, text) or matches(FOOD_WORDS, text):
        return "meal"
    if matches(SNACK_WORDS, text):
        return "snack"
    if _CHEWING_RE.search(text):
        return "meal"  # "bir şeyler yiyor"
    if only_water(text):
        return None  # water feeds nobody
    if _SIPPING_RE.search(text) or matches(DRINK_WORDS, text):
        return "drink"
    return None  # "makalesini bitiriyor", "having a meeting"


# "yiyecek bir şeyler alıyor" (run 16, Maria 22:47 in the dorm, hunger 100 at bedtime):
# taking food is eating it where one's own food is (home, a kitchen, the fridge); at
# the market it is shopping
FETCH_FOOD_RE = re.compile(r"\byiyecek bir şey\w* al(ıyor|ıp|arak)\b", re.I)
KITCHEN_RE = re.compile(r"kitchen|mutfak|buzdolab|fridge", re.I)
# Run 27, 18:09:50 Maria at her desk "odasına girip akşam yemeğine oturuyor" fed nothing for
# 25 min (82 -> 88, hakem-kosu27 #5): at home nobody serves, sitting down to it is the meal.
# Not "yemek masasına oturup" (a table), "yemeğine oturmadan" (not yet).
SIT_TO_MEAL_RE = re.compile(r"\b(?:yemeğ(?:e|ine)|kahvaltı(?:ya|sına)|sofra(?:ya|sına))\s+"
                            r"otur(?:uyor|up|arak)\b", re.I)


def _at_home(scratch):
    """The action is in one's own building (living_area's world:sector)."""
    home = ":".join((getattr(scratch, "living_area", None) or "").split(":")[:2])
    return bool(home) and (getattr(scratch, "act_address", None) or "").startswith(home)


def eating_kind(scratch, action):
    """hunger_kind, and food taken at home or in a kitchen is a meal (FETCH_FOOD_RE); at
    home, sitting down to a meal is eating it (SIT_TO_MEAL_RE)."""
    kind = hunger_kind(action)
    if kind:
        return kind
    text = untimed(action or "")
    if SIT_TO_MEAL_RE.search(text) and not NOT_EATING_RE.search(text) and _at_home(scratch):
        return "meal"
    if not FETCH_FOOD_RE.search(action or ""):
        return kind
    where = f"{getattr(scratch, 'act_address', None) or ''} {action}"
    return "meal" if _at_home(scratch) or KITCHEN_RE.search(where) else None


def _relieving(need, action):
    """The action relieves the need. Hunger: a meal or a snack (a drink: see hunger_kind)."""
    if need == "hunger":
        return hunger_kind(action) in ("meal", "snack")
    if need == "bladder" and not TOILET_RE.search(action) and NOT_TOILET_RE.search(action):
        return False
    if need == "fatigue" and cant_sleep(action):
        return False
    return matches(RELIEF_WORDS[need], action)


def after_walk(description):
    """What is done on arrival: the clause after the walk ("" if none or another walk).

    "Hobbs Cafe'ye gidip oturma yerine geçip tost ve kahve ile öğle yemeği yiyor":
    every walk verb in -ip is skipped, not only the first.
    """
    text = description or ""
    walk = TRAVEL_RE.search(_LATER_RE.split(text, maxsplit=1)[0])
    if not walk:
        return ""
    later = text[walk.end():]
    while True:
        more = TRAVEL_RE.search(_LATER_RE.split(later, maxsplit=1)[0])
        if not more or not more.group().endswith("p"):
            break
        later = later[more.end():]
    later = _AFTER_WALK_RE.sub("", later, count=1).strip(" ,;.")
    return "" if not later or is_travel(later) else later


def relief_after_walk(description):
    """(need, clause) when a walk says what is done on arrival, else None.

    "tuvalete gidip ihtiyacını gideriyor" walked to the toilet, was asked
    "decide what you do here" at the door and went to dinner instead.
    The clause after the walk must relieve the need itself, except for the
    toilet, which the destination already names.
    """
    text = description or ""
    later = after_walk(text)
    if not later:
        return None
    low, whole = _low(later), _low(text)
    for need in RELIEF_WORDS:
        if _relieving(need, low):
            return need, later
    if _relieving("bladder", whole):
        return "bladder", later
    return None


# The place words before a toilet in a caption: "yurttaki doğu tuvaletine", "Hobbs Cafe'nin
# erkek banyosuna", "kafedeki tuvalette". Run 18 10:58: "yurttaki doğu tuvaletine yürüyor"
# while the address (Persona._nearest_toilet) was the cafe's.
_WC_NOUN_RE = re.compile(r"\b(?P<noun>tuvalet|banyo|lavabo)(?P<case>\w*)", re.I)
# Not "en yakın tuvalete", "onun", "için"
_WC_PLACE_WORD_RE = re.compile(
    r"\w+[dt][ae]ki|\w+'(n?[ıiuü]n)|\w*[aeıioöuü]n[ıiuü]n|yurdun|okulun|evin"
    r"|doğu|batı|kuzey|güney|erkek(ler)?|kadın(lar)?|ortak", re.I)
_NOT_A_PLACE_WORD = {"onun", "bunun", "şunun"}
_CAPITAL_RE = re.compile(r"[A-ZÇĞİÖŞÜ]\w*")  # "Hobbs" of "Hobbs Cafe'nin"
# Whose toilet, by the address's sector
_WC_OWNER = ((r"cafe|kafe", "kafenin"), (r"dorm|yurt", "yurdun"),
             (r"library|kütüphane", "kütüphanenin"), (r"college|okul", "okulun"),
             (r"\bpub\b|\bbar\b", "barın"), (r"market|store|shop|pharmacy", "marketin"),
             (r"house|apartment|home", "evin"))
# noun -> (dative, locative, accusative, ablative, nominative): plain, then possessed
_WC_FORMS = {
    "tuvalet": (("tuvalete", "tuvalette", "tuvaleti", "tuvaletten", "tuvalet"),
                ("tuvaletine", "tuvaletinde", "tuvaletini", "tuvaletinden", "tuvaleti")),
    "banyo": (("banyoya", "banyoda", "banyoyu", "banyodan", "banyo"),
              ("banyosuna", "banyosunda", "banyosunu", "banyosundan", "banyosu")),
    "lavabo": (("lavaboya", "lavaboda", "lavaboyu", "lavabodan", "lavabo"),
               ("lavabosuna", "lavabosunda", "lavabosunu", "lavabosundan", "lavabosu")),
}


def _wc_case(ending):
    """0 dative, 1 locative, 2 accusative, 3 ablative, 4 nominative from a noun's ending."""
    e = _low(ending)
    if re.search(r"(d|t)[ae]n$", e):
        return 3
    if re.search(r"(d|t)[ae]$", e):
        return 1
    if re.search(r"[ae]$", e):
        return 0
    if re.search(r"n[ıiuü]$|y[ıiuü]$", e) or e in ("i", "ı"):
        return 2
    return 4


def toilet_caption(description, old_address, new_address):
    """The caption with the toilet's place words for new_address, when it changed.

    Only a caption that names a place before the toilet is rewritten: "tuvalete gidiyor"
    stays. Unknown sector: the place words are dropped.
    """
    text = description or ""
    if not new_address or new_address == old_address:
        return text
    noun = _WC_NOUN_RE.search(text)
    if not noun:
        return text
    words = text[:noun.start()].split(" ")
    if words and words[-1] == "":
        words.pop()
    start = len(words)
    while start:
        word = words[start - 1]
        after = words[start] if start < len(words) else ""
        named = bool(_CAPITAL_RE.fullmatch(word)) and "'" in after
        if not named and (not _WC_PLACE_WORD_RE.fullmatch(word)
                          or _low(word) in _NOT_A_PLACE_WORD):
            break
        start -= 1
    if start == len(words):
        return text
    parts = new_address.split(":")
    sector = parts[1] if len(parts) > 1 else ""
    whose = next((g for pat, g in _WC_OWNER if re.search(pat, sector, re.I)), None)
    kind = re.search(r"\b(wo)?man's\b", parts[2] if len(parts) > 2 else "", re.I)
    kind = ("kadın " if kind.group(1) else "erkek ") if kind else ""
    plain, owned = _WC_FORMS[_low(noun["noun"])]
    case = _wc_case(noun["case"])
    place = f"{whose} {kind}{owned[case]}" if whose else \
        (f"{kind}{owned[case]}" if kind else plain[case])
    head = " ".join(words[:start])
    if not head and text[:1].isupper():
        place = place[:1].upper() + place[1:]  # "Kafenin tuvaletine gidiyor"
    return (f"{head} " if head else "") + place + text[noun.end():]


def toilet_trip(description, address=""):
    """Going to (or using) a toilet: the action names it, or its place is a toilet."""
    toilet = places.active().toilet_object() or "toilet"
    if (address or "").endswith(f":{toilet}") or (address or "").endswith(":toilet"):
        return True
    if _relieving("bladder", _low(description)):
        return True
    found = relief_after_walk(description)
    return bool(found and found[0] == "bladder")


def _held(scratch):
    """The need a relief hold (set on arrival, see Persona) is draining now, or None.

    hold: (need, until, clause[, address]). A new action in the same place does
    not end it (a line over lunch is still lunch); walking off does.
    """
    hold = getattr(scratch, "relief_hold", None)
    if not hold or not scratch.curr_time or scratch.curr_time > hold[1]:
        return None
    if (scratch.act_description or "") == hold[2]:
        return hold[0]
    same_place = len(hold) > 3 and hold[3] and getattr(scratch, "act_address", None) == hold[3]
    return hold[0] if same_place and not getattr(scratch, "planned_path", None) else None


def _on_site(scratch):
    """Standing where the action happens: not on the way, not in the corridor.

    on_site is set by Persona each step (unknown = True); a 10-minute walk
    labelled "tuvalete girip..." emptied the bladder on the road.
    """
    return getattr(scratch, "on_site", True) and not getattr(scratch, "planned_path", None)


def _eating_in_room(scratch, action):
    """Still walking (planned_path) but in the room the meal is in, at home or served there.

    Run 16: Maria "masasına dönüp sandviçi yiyor" 15 minutes on a cafe tile her path
    never left; she had paid 60 TL and her hunger went 74.7 -> 75.6.
    """
    if not getattr(scratch, "planned_path", None) or not getattr(scratch, "on_site", True):
        return False
    kind = eating_kind(scratch, action)
    if not kind:
        return False
    from persona import money
    return _at_home(scratch) or money.served_here(scratch, kind)


def update(scratch):
    """Advance needs from scratch.needs_time to scratch.curr_time."""
    if not scratch.curr_time:
        return
    if scratch.needs_time:
        minutes = (scratch.curr_time - scratch.needs_time).total_seconds() / 60
        action = _low(scratch.act_description)
        said = scratch.act_description or ""  # as written: a name before "yerken" (_own_meal)
        here = _on_site(scratch)
        asleep = here and is_asleep(scratch, action)
        held = _held(scratch)
        eats_here = here or _eating_in_room(scratch, said)
        for need, level in scratch.needs.items():
            relief = 0.0
            if need == "hunger" and eats_here:
                kind = eating_kind(scratch, said) or (
                    (hunger_kind(scratch.relief_hold[2]) or "meal") if held == "hunger" else None)
                if kind and not _may_eat(scratch, kind):
                    kind = None  # a guest eating what nobody brought (run 14)
                if kind:
                    relief = _fed(scratch, kind, RELIEF[need] * minutes,
                                  opened=_fed_at_serving(scratch, kind))
                    if relief and kind != "drink":
                        _note_meal(scratch, kind)
            elif not here or need == "hunger":
                pass
            elif need == held or (asleep if need == "fatigue" else _relieving(need, action)):
                relief = RELIEF[need] * minutes
            if relief:
                level -= relief
            else:
                # The body slows down during sleep, so nobody wakes up starving.
                level += RISE[need] * minutes / (3 if asleep else 1)
            scratch.needs[need] = min(100.0, max(0.0, level))
    if (scratch.needs or {}).get("hunger", 0.0) < STARVING:
        scratch.hunger_high_since = None
    elif not getattr(scratch, "hunger_high_since", None):
        scratch.hunger_high_since = scratch.curr_time
    scratch.needs_time = scratch.curr_time
    if is_asleep(scratch, _low(scratch.act_description)):
        scratch.asleep_seen = scratch.curr_time  # the morning counts from here (breakfast_due)
    _note_done(scratch)


def _may_eat(scratch, kind):
    """money.may_eat: in someone else's place only what was served (money imports us)."""
    from persona import money
    return money.may_eat(scratch, kind)


def _fed_at_serving(scratch, kind):
    """money.fed_at_serving: the guest was fed `kind` when it was handed over."""
    from persona import money
    return money.fed_at_serving(scratch, kind)


DONE_KEPT = 40


def _note_done(scratch):
    """scratch.done_today [(start, action)]: what was done on site today, once per action.

    Isabella made the cake batter at 11:31, 13:35 and 19:06: a later plan slot
    for it is marked as done (claude_structure._format_remaining_schedule).
    """
    start = getattr(scratch, "act_start_time", None)
    action = getattr(scratch, "act_description", None) or ""
    if not start or not action or not _on_site(scratch) or is_travel(action):
        return
    done = [x for x in getattr(scratch, "done_today", None) or []
            if x[0].date() == scratch.curr_time.date()]
    if done and done[-1][0] == start:
        done[-1] = (start, action)  # the walk's label became what is done there
    else:
        done.append((start, action))
    scratch.done_today = done[-DONE_KEPT:]


def _fed(scratch, kind, amount, opened=False):
    """Hunger relief this step; a drink or a snack is capped per sitting (HUNGER_CAP).

    Coffee alone took Klaus from 62 to 27; it now takes the edge off only.
    opened: its sitting began when it was served (fed_served), however long ago: no
    second first half of the same meal, no second snack's worth.
    """
    now = scratch.curr_time
    prev = getattr(scratch, "hunger_relief", None)
    so_far = prev[1] if prev and (now - prev[0]).total_seconds() <= MEAL_GAP_MIN * 60 else 0.0
    cap = HUNGER_CAP.get(kind)
    if opened:
        so_far = max(so_far, MEAL_FIRST if cap is None else cap)
    if cap is not None:
        amount = max(0.0, min(amount, cap - so_far))
    elif so_far < MEAL_FIRST:
        amount = max(amount, MEAL_FIRST - so_far)  # a meal sitting: half at once
    scratch.hunger_relief = (now, so_far + amount)  # still sipping keeps the sitting open
    return amount


def fed_served(scratch, kind, ate):
    """A guest seated when the meal or snack is handed over eats it now (money._serve):
    the sitting's first relief at once. ate: what the day's ledger says was eaten."""
    hunger = (getattr(scratch, "needs", None) or {}).get("hunger")
    if hunger is None or not getattr(scratch, "curr_time", None):
        return
    amount = _fed(scratch, kind, HUNGER_CAP.get(kind, 0.0))
    if amount:
        scratch.needs["hunger"] = max(0.0, hunger - amount)
        _note_meal(scratch, kind, ate)


def _note_meal(scratch, kind="meal", ate=None):
    """Stamp last_meal (and last_meal_kind); a meal after a MEAL_GAP_MIN pause goes into
    scratch.meals_eaten (ate, else the action).

    The day's meals are part of the ledger a compaction keeps.
    """
    prev = getattr(scratch, "last_meal", None)
    now = scratch.curr_time
    if prev is None or (now - prev).total_seconds() > MEAL_GAP_MIN * 60:
        eaten = getattr(scratch, "meals_eaten", None) or []
        scratch.meals_eaten = (eaten + [(now, ate or scratch.act_description or "")])[-20:]
        scratch.last_meal_kind = kind
    elif kind == "meal":
        scratch.last_meal_kind = kind  # a snack then the meal is a meal sitting
    scratch.last_meal = now


def describe(needs, busy=False):
    """Plain-language body state for the prompt.

    busy: the persona is in the middle of an activity. A mild need is then
    left out; it was read as a task and sent people home mid-shift.
    """
    feelings = []
    for need, level in needs.items():
        tier = sum(level >= t for t in LEVELS)
        if tier > (1 if busy else 0):
            feelings.append(FEELINGS[need][tier - 1])
    return ", ".join(feelings) if feelings else "fine"


def last_meal_line(scratch):
    """ "you last ate at 11:08" once a meal is over (same day only).

    A hunger meter alone made people eat lunch twice and forget the yoghurt.
    """
    when = getattr(scratch, "last_meal", None)
    now = scratch.curr_time
    if not when or not now or when.date() != now.date():
        return ""
    if (now - when).total_seconds() < 120:
        return ""  # still eating
    # Run 19: Isabella's 20:25 fridge snack was "you last ate at 20:33" and she went to
    # bed at hunger 72 without dinner
    snack = " (only a snack)" if getattr(scratch, "last_meal_kind", None) == "snack" else ""
    return f"you last ate at {when:%H:%M}{snack}"


def _starving_for(scratch):
    """The start of a stretch at hunger >= STARVING lasting STARVING_MIN, or None."""
    since = getattr(scratch, "hunger_high_since", None)
    now = scratch.curr_time
    if not since or not now or (now - since).total_seconds() < STARVING_MIN * 60:
        return None
    return since


def starving(scratch):
    """(line, first): "Çok açsın; ..." while starving for STARVING_MIN, else ("", False).

    first is True once a stretch: the step prompt then offers a feeling about it.
    Run 13: Klaus at hunger 100 for 5.5 hours was "huzurlu" and felt nothing.
    """
    since = _starving_for(scratch)
    if not since:
        return "", False
    now, meal = scratch.curr_time, getattr(scratch, "last_meal", None)
    when = (f"en son saat {meal:%H:%M} civarı yedin" if meal and meal.date() == now.date()
            else "bugün doğru dürüst bir şey yemedin")
    first = getattr(scratch, "starving_told", None) != since
    scratch.starving_told = since
    return f"Çok açsın; {when}.", first


# Where food is: a walk there for whatever reason (the cafe's toilet) goes to food
FOOD_PLACE_RE = re.compile(r"cafe|kafe|\bpub\b|restaurant|lokanta|bakery|market|kitchen|mutfak",
                           re.I)


def _food_place(place):
    """Food is served in this "sector:arena" place: the registry knows the sector, else
    FOOD_PLACE_RE (the legacy English and Turkish words)."""
    known = places.active().is_food(place.split(":")[0])
    return known if known is not None else bool(FOOD_PLACE_RE.search(place))


def _heading_to_relief(scratch, need):
    """Walking (planned_path) to where `need` goes: a toilet, or food for hunger.

    Klaus, starving, walked to the cafe toilet: "Hobbs Cafe'nin tuvaletine gidiyor",
    the same step "yeniden yöneliyor", 16:59 "bir kez daha yöneliyor" (run 14).
    """
    if not getattr(scratch, "planned_path", None):
        return False
    action = getattr(scratch, "act_description", None) or ""
    address = getattr(scratch, "act_address", None) or ""
    if need == "bladder":
        return toilet_trip(action, address)
    if need == "hunger":
        found = relief_after_walk(action)
        place = ":".join(address.split(":")[1:])
        return bool((found and found[0] == "hunger") or _food_place(place)
                    or matches(MEAL_WORDS + FOOD_WORDS + SNACK_WORDS, _low(action)))
    return False


def _starving_due(scratch):
    """True once a stretch, when starving STARVING_MIN and not eating (stamps starving_woke).

    Not on the way to food and not in the toilet: then it waits for the next step.
    """
    since = _starving_for(scratch)
    action = getattr(scratch, "act_description", None) or ""
    if not since or getattr(scratch, "starving_woke", None) == since or hunger_kind(action) \
            or is_asleep(scratch, action) or _heading_to_relief(scratch, "hunger") \
            or _held(scratch) == "bladder":
        return False
    scratch.starving_woke = since
    return True


def in_sleep_hours(scratch):
    hours = (getattr(scratch, "temperament", None) or {}).get("sleep_hours")
    start, end = hours if hours and len(hours) == 2 else DEFAULT_SLEEP_HOURS
    hour = scratch.curr_time.hour if scratch.curr_time else 0
    return (hour >= start or hour < end) if start > end else (start <= hour < end)


def _late(scratch):
    hour = scratch.curr_time.hour if scratch.curr_time else 12
    return hour >= LATE_EVENING_HOUR or hour < EARLY_MORNING_HOUR


def _exhausted_in_bed(scratch, action):
    """Lying in bed late in the evening, worn out (fatigue >= CRITICAL), is sleep.

    Run 18: Klaus (sleep 23-07) "yatağına uzanıyor ve dinleniyor" 22:02-23:00 at fatigue
    94->100, never asleep, no dream. Once asleep so it stays so for that action while
    fatigue falls, that night (scratch.bed_sleep).
    """
    if not (_late(scratch) and IN_BED_RE.search(action) and RESTING_RE.search(action)
            and not _awake_in_bed(action)):
        return False
    night = ((scratch.curr_time - datetime.timedelta(hours=12)).date(), action)
    if getattr(scratch, "bed_sleep", None) == night:
        return True
    if (getattr(scratch, "needs", None) or {}).get("fatigue", 0.0) < CRITICAL:
        return False
    scratch.bed_sleep = night
    return True


def is_asleep(scratch, action=None):
    """Asleep: a sleep word, or lying in bed eyes closed in one's sleep hours (or late
    and exhausted, _exhausted_in_bed).

    "yatakta gözleri kapalı, sabahı bekleyerek uzanıyor" at 05:00 counted
    as awake: no dream, and fatigue rose all night (+56 by the afternoon).
    """
    if action is None:
        action = getattr(scratch, "act_description", None) or ""
    action = _low(action)
    if _relieving("fatigue", action):
        return True
    return (bool(RESTING_RE.search(action)) and not _awake_in_bed(action)
            and in_sleep_hours(scratch)) or _exhausted_in_bed(scratch, action)


def _sleeping(action):
    """A sleep word (not "yatağa" alone) or eyes closed: asleep, not resting in bed."""
    if NOT_ASLEEP_YET_RE.search(action):
        return False
    words = [w for w in RELIEF_WORDS["fatigue"] if w != "yatağa"]
    return matches(words, action) or bool(EYES_CLOSED_RE.search(action))


def is_night_sleep(scratch, description, minutes):
    """Going to bed for the night, not a nap: long, or asleep in the usual sleep hours (or
    late and worn out). Lying in bed resting is the night only when long (_sleeping)."""
    if not is_asleep(scratch, description or ""):
        return False
    if (minutes or 0) >= NIGHT_SLEEP_MIN:
        return True
    low = _low(description)
    if not _sleeping(low):
        return False
    if in_sleep_hours(scratch) or (
            (minutes or 0) >= EXHAUSTED_BED_MIN and _exhausted_in_bed(scratch, low)):
        return True
    hour = scratch.curr_time.hour if scratch.curr_time else 12
    # In bed, or an hour or more: "koltukta uyuyakalıyor" for 20 min at 21:30 is a doze
    # (inceleme-b20 #8: it dreamt and compacted, the bed at 23:00 compacted again)
    return bool(FALLS_ASLEEP_RE.search(description or "")) and (
        hour >= LATE_EVENING_HOUR or hour < EARLY_MORNING_HOUR) and (
        bool(IN_BED_RE.search(description or "")) or (minutes or 0) >= FALLS_ASLEEP_MIN)


def critical_in(scratch):
    """Minutes from needs_time until a rising need turns critical (urgent asks then), or
    None. Rates as update's: asleep, fatigue falls and the rest rise at a third; a need
    already critical and asked about asks no more. (The night skip's end, reverie.)"""
    alerted = getattr(scratch, "needs_alerted", None) or set()
    asleep = _on_site(scratch) and is_asleep(scratch)
    out = None
    for need, level in (scratch.needs or {}).items():
        if (need == "fatigue" and asleep) or need not in RISE \
                or (level >= CRITICAL and need in alerted):
            continue
        minutes = max(0.0, (CRITICAL - level) / (RISE[need] / (3 if asleep else 1)))
        out = minutes if out is None else min(out, minutes)
    return out


# Run 2026-12-09 (Çınarlı, 16 residents): asked once at the CRITICAL crossing and never
# again, 11 of 16 sat at bladder 100 at 13:58, Halime for 206 minutes, Yusuf at hunger >= 85
# for 254. A need still critical (and not being seen to) asks again this often, awake.
AGAIN_EVERY_MIN = {"bladder": 30, "hunger": 60}


def _again(scratch, need, asleep):
    """An alerted need still critical asks again AGAIN_EVERY_MIN after the last ask
    (scratch.needs_asked_at). No stamp yet (an older save): this step is the last ask."""
    every = AGAIN_EVERY_MIN.get(need)
    now = scratch.curr_time
    if every is None or asleep or not now:
        return False
    asked = getattr(scratch, "needs_asked_at", None)
    if asked is None:
        asked = scratch.needs_asked_at = {}
    last = asked.get(need)
    if last is not None and (now - last).total_seconds() < every * 60:
        return False
    asked[need] = now
    return last is not None


def _handling(scratch, need, action, held):
    """On the way to it, in the toilet, or doing it now."""
    if _heading_to_relief(scratch, need) or held == "bladder" or need == held:
        return True
    if need == "fatigue":
        return is_asleep(scratch, action)
    if need == "hunger":
        return bool(hunger_kind(scratch.act_description or ""))
    return _relieving(need, action)


def urgent(scratch):
    """True when a need turns critical and the persona is not handling it; bladder and
    hunger ask again every AGAIN_EVERY_MIN while they stay so.

    Exhaustion (EXHAUSTED) asks again every EXHAUSTED_EVERY_MIN: one nudge at 85
    and Klaus sat at fatigue 90-100 for his last five hours awake.
    """
    action = _low(scratch.act_description)
    held = _held(scratch)
    asleep = is_asleep(scratch, action)
    hit = False
    for need, level in scratch.needs.items():
        if level < CRITICAL:
            scratch.needs_alerted.discard(need)
        elif _heading_to_relief(scratch, need) or held == "bladder":
            pass  # on the way to it, or in the toilet: asked once that is over
        elif need not in scratch.needs_alerted and need != held and not (
                asleep if need == "fatigue" else _relieving(need, action)):
            scratch.needs_alerted.add(need)
            _again(scratch, need, asleep)  # stamps the ask
            hit = True
        elif need in scratch.needs_alerted and not _handling(scratch, need, action, held) \
                and _again(scratch, need, asleep):
            hit = True
    starving_now = _starving_due(scratch)
    breakfast_now = breakfast_due(scratch)
    return _exhausted(scratch, action) or starving_now or breakfast_now or hit


# The critical need named in Turkish in the step prompt's YOUR BODY: the English tier alone
# ("you desperately need the bathroom") was read past for hours (run 2026-12-09).
CRITICAL_LINES = {
    "bladder": "Çişin çok sıkıştı, artık tutamıyorsun; tuvalete gitmeden başka bir şeye "
               "odaklanamazsın.",
    "hunger": "Karnın çok aç; bir şey yemeden kendini işine veremiyorsun.",
}


def critical_lines(scratch, skip=()):
    """Turkish lines (CRITICAL_LINES) for bladder and hunger at CRITICAL or more, awake and
    not handling it (_handling); needs in skip are left out."""
    action = _low(getattr(scratch, "act_description", None) or "")
    if is_asleep(scratch, action):
        return []
    held = _held(scratch)
    level = getattr(scratch, "needs", None) or {}
    return [line for need, line in CRITICAL_LINES.items()
            if need not in skip and level.get(need, 0.0) >= CRITICAL
            and not _handling(scratch, need, action, held)]


# Scorer flag (hakem-kosu28): the planners wrote Klaus's morning "kahvesini içip kütüphaneye
# yürüyor" (hunger 30 at 07:00, 83 at 10:43) and Maria's "yatakta uyanmış, telefondan
# mesajlara bakıyor" (first food 11:11); nothing asked for food before CRITICAL.
BREAKFAST_AFTER_MIN = 60  # this long up in the morning with nothing eaten asks for breakfast
BREAKFAST_LEVEL = LEVELS[0]  # ... once hunger is this high
BREAKFAST_BY_HOUR = 12  # later it is lunch


def breakfast_due(scratch):
    """True once a morning (stamps breakfast_asked): BREAKFAST_AFTER_MIN after waking (the
    last step asleep, asleep_seen) no meal or snack, hunger >= BREAKFAST_LEVEL, before
    BREAKFAST_BY_HOUR; not while eating, asleep, on the way to food or in the toilet."""
    now = scratch.curr_time
    woke = getattr(scratch, "asleep_seen", None)
    if not now or not woke or woke.date() != now.date() or now.hour >= BREAKFAST_BY_HOUR \
            or (now - woke).total_seconds() < BREAKFAST_AFTER_MIN * 60 \
            or (getattr(scratch, "needs", None) or {}).get("hunger", 0.0) < BREAKFAST_LEVEL:
        return False
    asked, meal = getattr(scratch, "breakfast_asked", None), getattr(scratch, "last_meal", None)
    if (asked and asked.date() == now.date()) or (meal and meal >= woke):
        return False
    action = getattr(scratch, "act_description", None) or ""
    if hunger_kind(action) in ("meal", "snack") or is_asleep(scratch, _low(action)) \
            or _heading_to_relief(scratch, "hunger") or _held(scratch) == "bladder":
        return False  # (a coffee is no breakfast: "sabahtan beri sadece kahveyle")
    scratch.breakfast_asked = now
    return True


def breakfast_line(scratch):
    """Turkish nudge for breakfast_due: since when up, nothing eaten."""
    woke = getattr(scratch, "asleep_seen", None)
    since = f" ({woke:%H:%M})" if woke else ""
    return (f"Uyandığından beri{since} bir şey yemedin, karnın acıkmaya başladı: "
            "kahvaltı zamanı.")


EXHAUSTED = 90
EXHAUSTED_EVERY_MIN = 120
# Run 24 (hakem #1): Klaus crossed 90 at 21:20, the next nudge was due at 23:20, and he
# ended the run at 99.98 awake. Past this the nudge comes every EXHAUSTED_DEEP_EVERY_MIN.
EXHAUSTED_DEEP = 95
EXHAUSTED_DEEP_EVERY_MIN = 30


def _exhausted(scratch, action):
    """Fatigue >= EXHAUSTED while awake and no such nudge for 2 h, 30 min past
    EXHAUSTED_DEEP (stamps exhausted_at)."""
    now = scratch.curr_time
    fatigue = scratch.needs.get("fatigue", 0)
    if fatigue < EXHAUSTED or is_asleep(scratch, action):
        return False
    every = EXHAUSTED_DEEP_EVERY_MIN if fatigue >= EXHAUSTED_DEEP else EXHAUSTED_EVERY_MIN
    last = getattr(scratch, "exhausted_at", None)
    if last and (now - last).total_seconds() < every * 60:
        return False
    scratch.exhausted_at = now
    return True


def bed_line(scratch):
    """Turkish nudge naming where the bed is (living_area without the world)."""
    home = ", ".join((getattr(scratch, "living_area", None) or "").split(":")[1:])
    where = f" Yatağın şurada: {home}." if home else ""
    # Run 19: told only to sleep, Isabella went to bed at hunger 72 without dinner
    hungry = (getattr(scratch, "needs", None) or {}).get("hunger", 0.0) >= LEVELS[1]
    eat = " Karnın da aç: yatmadan önce bir şeyler ye." if hungry else ""
    # Not the night coffee: the step prompt's YOUR BODY says it (inceleme-b31 #8, twice)
    return f"Çok yorgunsun, gözlerin kapanıyor; uyuman gerek.{eat}{where}"


# Run 24 (hakem #1): at fatigue 94 at 22:04 Klaus brewed himself a coffee to stay up
CAFFEINE_RE = re.compile(r"kahve" + COFFEE_NOT + r"|coffee|espresso|kafein|caffein|enerji içeceğ"
                         r"|energy drink", re.I)
HANDING_RE = re.compile(r"götür|getir|uzat|servis|ikram|\bserv", re.I)  # one's own cup only


def night_coffee_line(scratch):
    """From LATE_EVENING_HOUR to EARLY_MORNING_HOUR, awake at fatigue >= EXHAUSTED, the body
    turns coffee down: a Turkish line for the prompt, more so with one in hand; else ''."""
    now = getattr(scratch, "curr_time", None)
    action = getattr(scratch, "act_description", None) or ""
    if not now or (getattr(scratch, "needs", None) or {}).get("fatigue", 0) < EXHAUSTED \
            or EARLY_MORNING_HOUR <= now.hour < LATE_EVENING_HOUR or is_asleep(scratch, action):
        return ""
    if CAFFEINE_RE.search(action) and not HANDING_RE.search(action):
        return ("Bedenin bu kahveyi istemiyor: gözlerin kapanıyor; kahve değil yatak. "
                "Bu saatte kahve yapma, içme.")
    return "Gözlerin kapanıyor; kahve değil yatak: bu saatte kahve bedenine iyi gelmez."


if __name__ == "__main__":
    from types import SimpleNamespace

    t0 = datetime.datetime(2023, 2, 13, 8, 0)
    s = SimpleNamespace(
        curr_time=t0, needs_time=None, act_description="painting",
        needs=dict(DEFAULT), needs_alerted=set(),
    )
    update(s)
    s.curr_time = t0 + datetime.timedelta(hours=8)
    update(s)
    assert s.needs["bladder"] == 100 and "desperately" in describe(s.needs)
    assert urgent(s) and not urgent(s)  # fires once per crossing
    s.act_description = "using the bathroom"
    s.curr_time += datetime.timedelta(minutes=5)
    update(s)
    assert s.needs["bladder"] == 0
    s.act_description = "eating lunch"
    s.curr_time += datetime.timedelta(minutes=30)
    update(s)
    assert s.needs["hunger"] == 0
    s.act_description = "yatakta uyuyor"
    s.curr_time += datetime.timedelta(hours=8)
    update(s)
    assert s.needs["fatigue"] == 0 and s.needs["hunger"] < CRITICAL
    assert not _relieving("hunger", "öğleden sonra kütüphanede ders çalışıyor")
    assert not _relieving("fatigue", "uyuyamıyor, dönüp duruyor")
    assert not _relieving("fatigue", "uyum sağlamaya çalışıyor")
    print("needs ok")
