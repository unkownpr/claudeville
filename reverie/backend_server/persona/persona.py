"""
Persona class for Claudeville simulation.

This module defines the Persona class that powers the AI agents in the simulation.
Each persona has memory structures (spatial, associative, scratch) and uses a
unified prompting system for decision-making.

Claudeville uses one LLM call per step via UnifiedPersonaClient, replacing the
original multi-step cognitive chain.
"""

import datetime
import random
import re

from path_finder import PathFinder
from utils import collision_block_id

import cli_interface as cli
from persona import turkce

# Conversation range constants
# Must be within this range to START a conversation
CONVERSATION_INIT_RANGE = 4
# A line reaches whoever is in the same room and in sight, however far: the
# cafe counter is 7-8 tiles from the tables and 6 lines were dropped there.
# Walks towards someone who stays out of earshot before the persona gives up
# (an unreachable target cost one LLM call per step), and how long that lasts.
APPROACH_TRIES = 2
APPROACH_RETRY_AFTER = datetime.timedelta(minutes=30)
# A walk-up ending out of earshot is planned again once, and up to this many times in
# all while the target keeps moving (their tile changed since the last path)
APPROACH_REPATHS = 3
# A line to someone out of earshot is phoned, not walked over to, when they are farther than
# this (tiles, Chebyshev; the walk is at least as long) or the speaker is on shift (2026-12-08).
PHONE_FAR_TILES = 25
# Our own first name with a title ("Zehra Hanım") this early in a line: it is the other's line.
SELF_TITLE_WORDS = 5
# A copy of the other's line is an echo only this long: "Günaydın!" back to "Günaydın!" is talk
ECHO_MIN_WORDS = 4
# A line said again to the same person within this many sim minutes is dropped; hours later
# it is a new visit ("Buyurun Zehra Hanım, ne alırsınız?" to a returning customer)
REPEAT_WINDOW_MIN = 60
# A greeting opening a line (folded Turkish): wrong once we spoke in this talk or greeted that
# person today. "selam söyle X'e" is a message, not a greeting; "Hayırlısı" is not "Hayırlı günler".
LEADING_GREETING_RE = re.compile(
    r"^\W*(?:gunaydin|tunaydin|merhaba(?:lar)?|selam(?:un aleykum|lar)?(?!\s+(?:soyle|ver|ilet|gonder))"
    r"|iyi (?:aksamlar|gunler|sabahlar)|hayirli (?:sabahlar|gunler|aksamlar))(?!\w)")
# Who may follow a greeting as the address ("Günaydın ustam!"): titles and kin, plus the
# listener's own name words; the adjectives only in front of one of those ("güzel kızım")
GREETING_VOCATIVES = frozenset((
    "hanim bey abla abi abim ablam usta ustam ustad hocam hoca ogretmenim babaanne anneanne anne "
    "annecigim baba babacigim dede nine amca teyze dayi hala kardesim evlat kizim oglum "
    "canim efendim komsu komsum arkadasim agabey agam").split())
GREETING_ADJECTIVES = frozenset("guzel degerli sevgili aziz".split())
# An owner at their own place with a guest nobody talks to is asked again
# this often (one LLM call), not only when someone new comes in.
OWNER_LOOKS_UP = datetime.timedelta(minutes=10)
# The same walk written again this soon after an arrival ask is the answer to it (_walk_is_over)
ARRIVAL_ECHO = datetime.timedelta(minutes=2)
# A talk is held this close: the one who starts it walks up next to the other.
WALK_UP_RANGE = 2
# Danger (outside.py, a "tehlike" event): out of the building to open ground, no model call
FLEE_MIN = 10        # minutes the run is the action; the model is asked again after it
FLEE_CLEAR = 2       # open ground is this many tiles clear of any building tile
FLEE_SEARCH = 8000   # tiles looked at for a way out
FLEE_TEXT = "tehlikeden kaçıp binadan dışarı, açık alana koşuyor"
# A planned path that has not moved for this many steps (10 s each) is planned again,
# or dropped: run 16, Maria stood 17:00-17:21 on [76,26] under a path nobody walked
PATH_STUCK_STEPS = 3
# An action whose place has no way to it from here (no planned path, not there) for this
# many steps becomes waiting on the spot, said as it is (run 2 of the local model: Hasan,
# carried off the town's map, "koridorda yürüyor" for 700 steps without a step taken)
NO_WAY_STEPS = 6
NO_WAY_WAIT_MIN = 10
# The decision after a goodbye keeps the walk out this long (run 17: 2 minutes after
# "İyi akşamlar" the next slot sat Klaus back down, _kept_departure)
DEPARTURE_KEPT = datetime.timedelta(minutes=10)
# A resident whose model calls fail FAIL_STREAK times in a row asks no model for the
# next COOLDOWN_STEPS steps (keeps the current action); one success resets the streak.
# A broken resident must not choke a local model for everyone else (WP05).
FAIL_STREAK = 3
COOLDOWN_STEPS = 5
# A new day's plan call that ended with a failed call is asked again, this many times in all
PLAN_TRIES = 3
# A decision asked on a walk out that says it stays (_kept_walk): "masaya oturup",
# "biraz daha kalıyor", "kütüphaneden vazgeçip". Not "oturduğuna" (run 23, 10:41:50)
# "yanına oturuyor" is where the walk ends, not a stay (inceleme-b30 #3)
STAY_RE = re.compile(r"\b(oturup|kal(ıp|ıyor|maya)|vazgeç(ip|iyor))\b", re.I)
# Where a walk says it goes (_said_destination): run 27, 13:40-14:09 "kafeden çıkıp yurda
# doğru yürüyor" carried the cafe's own address, "arrived" on the spot and was re-asked
# (hakem-kosu27 #1). Home words are one's living_area; not someone else's ("Klaus'un odasına").
HOME_TO_RE = re.compile(r"\b(?:ev(?:e|ine|ime)|oda(?:sına|ma))\b", re.I)
DORM_TO_RE = re.compile(r"\byurd(?:a|una|uma)\b", re.I)
_OWNER_BEFORE_RE = re.compile(r"\w*(?:['’]n?[ıiuü]n|n[ıiuü]n)\s+$", re.I)
# Someone else's walk in our caption: run 29, 11:26 Isabella's "Klaus kütüphaneye giderken
# tezgâhın arkasına geçip kafeyi toparlıyor" walked her to the library (hakem-kosu29 #1).
# Their name bare (not "Klaus'la", "Klaus ile") before the place in its clause, or theirs
# before a walk made a noun ("Maria'nın yurda dönüşünü")
_WITH_AFTER_RE = re.compile(r"\s+(?:ile|ve|birlikte|beraber)\b", re.I)
_WALK_NOUN_RE = re.compile(r"\s+\w*(?:[iıuü]ş|[dt][ıiuü]ğ|[ae]c[ae]ğ)\w*", re.I)
# A dative place word -> the maze's sector (else arena) name it is
PLACE_TO = ((re.compile(r"\bkütüphane(?:ye|sine)\b", re.I), r"\blibrary\b"),
            (re.compile(r"\b(?:kafe|cafe)['’]?(?:ye|sine)\b", re.I), r"\bcafe\b"),
            (re.compile(r"\bpark(?:a|ına)\b", re.I), r"\bpark\b(?!['’])"),
            (re.compile(r"\b(?:pub|bar)['’]?(?:a|ına)\b", re.I), r"\bpub\b"),
            (re.compile(r"\bmarket['’]?(?:e|ine)\b", re.I), r"\bmarket\b"),
            (DORM_TO_RE, r"\bdorm\b"))

# Objects that personas should stand ON (sit/lie down)
# For all other objects, personas should stand NEXT TO them
OCCUPIABLE_OBJECTS = {
    "bed",
    "beds",
    "chair",
    "chairs",
    "couch",
    "couches",
    "sofa",
    "sofas",
    "bench",
    "benches",
    "armchair",
    "armchairs",
    "stool",
    "stools",
    "recliner",
    "recliners",
    "loveseat",
    "loveseats",
    "futon",
    "futons",
    "hammock",
    "hammocks",
    "mat",
    "mats",
    "yoga mat",
    "meditation mat",
    "sleeping bag",
    "cot",
}
# Each spoken line keeps a conversation going at least this long, so a lively
# talk is not cut off by the few minutes planned with its first line.
LINE_KEEPS_TALK = datetime.timedelta(minutes=1)
# A last line that asks something or invites someone is owed an answer.
ASKS_RE = re.compile(r"\?|\b(davet|gelir|gelsen|gelebilir|uğra)", re.I)
# One line takes a person about two steps (10 s each): three lines in one
# step made talk sound like a chat room.
LINE_GAP = datetime.timedelta(seconds=20)
# The same two do not open a new talk within this long of one that ended (hiz): Hasan and
# Halime greeted again in the step their talk ended and said the same lines four times
TALK_GAP = datetime.timedelta(minutes=20)
# Others' lines we were asked about this often without answering are not asked
# about again (run 13: 44 calls in 7 minutes over the same lines)
UNHEARD_ASKS, UNHEARD_KEPT = 2, 100
# Our own lines' times and addressees (Persona._said_times): a dropped held line is taken
# back (_check_held), and "they ignored me" is weighed against the line before this step
SAID_TIMES_KEPT = 20
STANCES_KEPT = 40  # lines whose settled stance waits for the conversation record
# Feeling ignored or brushed off. Run 28, 11:03:50 (hakem-kosu28 #8): Maria's "Klaus sorumu
# duymazdan gelip kurabiyeye döndü" about a question his only line since was said with
IGNORED_RE = re.compile(r"duymazdan gel|görmezden gel|kulak as(ma|madı)|umursama|geçiştir"
                        r"|cevapsız bırak|\bignor", re.I)
# An action that goes to someone ("Klaus'un masasına yaklaşıp...") walks up to
# them even without a line; the owner otherwise stood still at the counter.
# The name must govern the word: at most two words in between and no clause
# end ("Klaus'a el sallayıp kendi masasına oturuyor" walked her to Klaus).
GOES_TO_TR = r"(yaklaş|yanına|masasına|doğru)"
GOES_TO_EN = r"(approach\w*|walk(s|ing)? (over|up)( to)?)"
_WORD = r"(?![^\s,;.]*(ıp|ip|up|üp|arak|erek)\b)[^\s,;.]+"  # not "-ıp/-arak": a clause ends


# _note_seen: out of sight longer than this, the next sighting is a new visit
# ("Bugün Maria geldi (son 16:40)" read as her coming back at 17:03)
VISIT_GAP = datetime.timedelta(minutes=10)
VISITS_KEPT = 4


# Own lines that promise something or invite someone: the dessert promised at
# 11:17 was mentioned ten times and never served; Klaus was invited again at
# 16:40 after "Tamam, uğrarım" at 11:18. "Söz, yarın uğrarım" is no errand for today.
# Run 28, 18:01: Klaus's "Cevabı kahveden sonra yurtta söylerim" was none, nothing
# reminded him and the evening was 4 h 43 min without a line (hakem-kosu28 #1): telling
# someone later and going to them is a promise too (not "söyleyeceğimi", not "söyleyeyim mi")
TELL_OR_VISIT_RE = re.compile(r"\b(söyle(rim|yeceğim)|haber ver(irim|eceğim)|uğra(rım|yacağım)"
                              r"|yanına gel(irim|eceğim))\b", re.I)
# Run 29, 15:32: "Kaynaklar çantada, tostu bitirince uzatırım" (hakem-kosu29 #6)
PROMISE_RE = re.compile(r"ikram|getirey|getiririm|getireceğim|söz veriyorum|\bpromise"
                        r"|\buzat(ırım|acağım)\b|\bgötür(ürüm|eceğim)\b|"
                        + TELL_OR_VISIT_RE.pattern, re.I)
# "söz vermeden" (without promising) and "sözde" (supposedly) were filed as promises
NOT_PROMISE_RE = re.compile(r"söz verme(den|m|yorum|yeceğim)|söz veremem|\bsözde\b", re.I)
LATER_DAY_RE = re.compile(r"\b(yarın|haftaya|ertesi gün|tomorrow|next week)", re.I)
# "gelir misin" invites whoever is spoken to; "davet" only names an invitation,
# which may be thanks for one ("Davet için teşekkürler") or someone else's
# ("Klaus'u davet ettim", said to Maria).
# Run 21, 11:04:40: "...partisi var, sen de gel." was none, so Klaus's "yarın bakarız"
# never reached Isabella's ledger and she filed "kesin gelmeyecek" (hakem-kosu21).
INVITE_YOU_RE = re.compile(r"gelir misin|gelirsen|gelsene|gelmeni|uğrar mısın|uğrarsan"
                           r"|\b(sen|siz) de gel(in|sene)?\b", re.I)
INVITE_WORD_RE = re.compile(r"davet|\binvit", re.I)
INVITE_THANKS_RE = re.compile(
    r"\bdavet(in|ini|iniz|inizi)\b|\bdavet\s+(için|ett(iğin|iğiniz|in|iniz)\b)"
    r"|\bthanks? (you )?for (the|your) invit", re.I)
YOU_RE = re.compile(r"\b(sen|seni|sana|siz|sizi|size|davetlisin|davetlisiniz|you)\b", re.I)
# The invitee's answer is read from their own lines this soon after the invitation
INVITE_ANSWER_LINES = 2
DECLINE_RE = re.compile(r"\b(gelemem|gelemeyece(ğim|ğiz)|olmaz|maalesef|hayır|can't|cannot)",
                        re.I)
# Run 24: Klaus's "Pub'a gelip gelmeyeceğime bu akşam bakarım" stayed answer=None
# "Göreceğiz, gelirim" is a maybe too (hakem-kosu28 #1)
MAYBE_RE = re.compile(r"\b(belki|bakarız|bakalım|bakarım|düşünürüm|düşüneceğim|emin değilim"
                      r"|söz veremem|göreceğiz|görürüz|maybe)", re.I)
# Run 17, 18:57: "Bu gece oyun yok, belki yarın" called the game off; Maria's and
# Isabella's evening plans stayed on and Isabella felt "Maria gelmedi" at 19:50
# inceleme-b20 #3: not a confirmation ("Planda değişiklik yok", "Başka planım yok",
# "Partide sorun yok", "Film iptal değil", "Oyunu iptal etmeyelim")
_NOT_CANCEL = r"(?!\s+(değil|etme(?!k|li)|ed(ilme|eme)))"
# inceleme-b22 #9: "20:29'a kadar pek bir planım yok" (run 072553 17:57) is no plan, kept
CANCEL_RE = re.compile(
    r"(?<!başka\s)(?<!hiçbir\s)(?<!pek\s)(?<!pek\sbir\s)\b(oyun|buluşma|plan|parti|film|maç)\w*\s+"
    rf"(?!(değişiklik|sorun|sıkıntı|problem|dert)\w*\s)(\w+\s+)?(yok|iptal)\b{_NOT_CANCEL}"
    r"|\biptal (et(?!me(?!k|li))|ed(?!ilme|eme)|oldu)\w*|\bertele(yelim|dim|mek zorunda)", re.I)
# "Gelemeyeceğim diye korkuyordum ama geldim": only with today or an hour in the sentence
CANT_COME_RE = re.compile(r"\bgelemeyece(ğim|ğiz)\b", re.I)
TODAY_RE = re.compile(r"\bbu (gece|akşam)|\bbugün", re.I)
# "Yarın geleceğim" was "henüz cevap vermedi" (run 11: a false anticipation at 16:49)
ACCEPT_RE = re.compile(r"\b(tamam|olur|gelirim|uğrarım|tabii|tabi|memnuniyetle|kesinlikle"
                       r"|seve seve|elbette|kabul ed(iyorum|erim)|gelece(ğim|ğiz)\b"
                       r"|orada olurum|oradayım|sure|okay|of course)", re.I)
# A question is never a promise: "Sırtına bir yastık da getireyim mi?" was filed as one
QUESTION_RE = re.compile(r"\?\s*$|\bm[ıiuü](y[ıiuü]m|s[ıiuü]n|y[ıiuü]z|s[ıiuü]n[ıiuü]z)?\b",
                         re.I)
# "Şimdi yurda gidip yatağa uzanacağım" (17:02): the evening plan of the others is not
# shown for him (Isabella made him toast at 19:13 and was let down)
BED_RE = re.compile(r"yatağa (gir|uzan|gid)\w*(ce[ğk]|ca[ğk])|yatacağım|uyuyacağım"
                    r"|uyumaya gid\w*|erken yat\w*|\bgo(ing)? to bed\b", re.I)
# "Beşte Hobbs'ta" agreed at 15:54 was lost when they crossed in the street at 17:06.
# An hour said in Turkish with the locative (beşte, altıda, saat 17:00'de, beş buçukta),
# and a place: a sector name of the town or a kind of place.
_HOUR_WORDS = {"on bir": 11, "on iki": 12, "bir": 1, "iki": 2, "üç": 3, "dört": 4, "beş": 5,
               "altı": 6, "yedi": 7, "sekiz": 8, "dokuz": 9, "on": 10}
_DAY_PART = r"(?:(?P<part>sabah|öğleden sonra|akşam)\s+)?(?P<saat>saat\s+)?"
# Not "ikide bir" (now and then) nor "dörtte biri" (a quarter): run 13 filed both.
# Run 18: "bu akşam altı gibi burada" was no hour: "N gibi|civarı|sularında" is one too
# (not "beş gibi bir sayı": the same "bir" rule)
_ABOUT = r"\s+(?:gibi|civarı|civarında|sularında)\b"
# Run 19, 16:52: "Oyun için belki dokuzdan sonra" / "Dokuzdan sonra olur" was agreed and
# no hour: "N'dan sonra" is one too, and "dokuzdan sonra bir tur" is no "ikide bir"
_AFTER = r"[dt][ae]n\s+sonra\b"
APPOINTMENT_RE = re.compile(
    rf"\b{_DAY_PART}(?:(?P<word>{'|'.join(_HOUR_WORDS)})(?P<half>\s+buçuk)?"
    rf"(?:(?:[dt][ae]\b|{_ABOUT})(?!\s+bir)|{_AFTER})"
    rf"|(?P<h>\d{{1,2}})(?:[:.](?P<m>\d{{2}}))?(?:(?:'?[dt][ae]\b|{_ABOUT})(?!\s+bir)"
    rf"|'?{_AFTER}))", re.I)
# "burada/buraya/burda": the place the speaker is in (_place `here`)
HERE_RE = re.compile(r"\bbura(da|ya)\b|\bburda\b", re.I)
# "onda", "birde" are mostly pronouns ("Anahtar onda kaldı" became 22:00): an hour
# only with "saat", "buçuk" or a day part; iki/üç/dört also with a place nearby
_PRONOUN_HOURS, _SHORT_HOURS, _HOUR_PLACE_CHARS = {"on", "bir"}, {"iki", "üç", "dört"}, 20
# A day part and a place without an hour (run 13: "akşam kampüs bahçesinde biraz
# vakit geçirir misin?" was never an appointment; the evening never happened)
DAY_PART_RE = re.compile(r"\b(?P<dpart>akşam|öğlen|öğleyin|sabah)(?:a|ki)?\b", re.I)
# ... and only with a meeting in it: "Akşam kütüphanede ders çalışacağım" and "Bu akşam
# markete gitmem lazım" were appointments (inceleme-b12 #4). "-alım/-elim": "çalışalım mı"
# "gelmeden", "gelmedi", "gelmeyince", "gelmeyecek" are no meeting (inceleme-b22 #2);
# "gelmeyi unutma" is one. Run 19, 11:14: "bu akşam yurt salonunda bir oyun oynamaya ne
# dersin?" is one (a verb's "-meye/-maya ne dersin", not "makaleye ne dersin")
MEET_RE = re.compile(r"\bbuluş|\bgörüş|\bgel(?!me(d|yince|yece))|\buğra|vakit geçir|\bbirlikte\b"
                     r"|\bberaber|\w+m[ae]y[ae] ne der(sin|siniz)\b"
                     r"|\bm[ıiuü]s[ıiuü]n\b|\w{2,}(alım|elim)\b", re.I)
# A sentence about the plan or a meeting: only such an hour moves a booked appointment
# ("Beşte işim bitiyor, sonra yemek yerim" + "Tamam, afiyet olsun" moved the 19:00 game to
# 17:00 on both sides, inceleme-b24 #1). "Beşte orada olurum", "Beşte bekliyorum" (run 14)
# are a meeting too
PLAN_WORD_RE = re.compile(r"\b(oyun|buluşma|plan|parti|film|maç|tur(u|a|da)?\b"
                          r"|orada ol(urum|uruz)\b|oraday(ım|ız)\b|bekli(yorum|yoruz)\b)", re.I)


def _about_plan(text):
    return bool(MEET_RE.search(text) or PLAN_WORD_RE.search(text))


# "Dün akşam kafede güzeldi": a sentence about yesterday is no appointment
PAST_DAY_RE = re.compile(r"\bdün(kü)?\b|\byesterday\b", re.I)
DAY_PART_TIME = {"akşam": (19, 0), "öğlen": (12, 30), "öğleyin": (12, 30), "sabah": (9, 0)}
PLACE_KINDS = {"kafe": "kafe", "cafe": "kafe", "kütüphane": "kütüphane", "library": "kütüphane",
               "kampüs bahçe": "kampüs bahçesi", "kampüs": "kampüs", "bahçe": "bahçe",
               "ortak oda": "ortak oda", "park": "park", "pub": "pub", "bar": "pub",
               # Run 17: "Akşam yedide ortak salonda" and "Sekizde kapıda beni bekle" were
               # agreed and never appointments (no place word); a door only "at the door"
               "ortak salon": "ortak oda", "kapıda": "kapı", "kapısında": "kapı",
               "yurt": "yurt", "dorm": "yurt", "kolej": "kolej", "college": "kolej",
               "market": "market"}
PLACE_KIND_RE = re.compile(r"\b(" + "|".join(PLACE_KINDS) + ")", re.I)
# "In the X" for the kinds of place (the ledger, "Maria şu an yurtta")
PLACE_LOCATIVE = {"kafe": "kafede", "kütüphane": "kütüphanede", "kampüs bahçesi":
                  "kampüs bahçesinde", "kampüs": "kampüste", "bahçe": "bahçede",
                  "ortak oda": "ortak odada", "park": "parkta", "pub": "pubda", "yurt": "yurtta",
                  "kolej": "kolejde", "market": "markette", "kapı": "kapıda"}
# "olur, ama önce Lena'yı arayacağım", "ondan önce bitirirsek olur": a yes on a condition
# Not -rsa/-rse alone: "Tamam, olursa haber verirsin" and "çorbamı bitirirsem gelirim"
# were conditions (inceleme-b12 #5); only right after önce/sonra ("önce ödevimi bitirirsem")
CONDITION_RE = re.compile(
    r"\bama önce\b|\bondan (önce|sonra)\b|\b\w*(dan|den|tan|ten) sonra\b"
    r"|\b(önce|sonra)(\s+\w+){0,2}?\s+\w+[aeıiuü]rs[ae](k|m|n|nız|niz)?\b", re.I)
_CONDITION_STOP = {"akşa", "saba", "öğle", "önce", "sonr", "onda", "olur", "tama", "ama"}
# A finite verb or converb is no condition key: "gelirim" matched any "geliyor"
_VERB_WORD_RE = re.compile(
    r"(yor\w*|[ae]c[ae][kğ]\w*|[aeıiuü]rs[ae](k|m|n|nız|niz)?"
    r"|[aeıiuü]r(ım|im|um|üm|ız|iz|uz|üz|sın|sin|sun|sün|sınız|siniz)|[ıiuü]p)$")
# Run 19, 22:07: Klaus was walked up to Maria at the women's bathroom door (an address's
# room or object; "kafenin tuvaletine gidiyor" by its action, needs.toilet_trip)
BATHROOM_RE = re.compile(r"bathroom|toilet|restroom|shower|\bwc\b", re.I)
# "Maria Lopez goes to bed around 2am, awakes up around 9am" (bootstrap lifestyle)
WAKE_HOUR_RE = re.compile(r"\bawak\w*\s+up\s+around\s+(\d{1,2})\s*(am|pm)?", re.I)
DEFAULT_WAKE_HOUR = 7
NIGHT_MAX = datetime.timedelta(hours=10)  # a night stretched to the wake hour (_sleep_the_night)
APPOINTMENT_ANSWER = datetime.timedelta(minutes=10)  # an offer is taken up this soon
APPOINTMENTS_KEPT = 5
# A promise that names nothing ("Hemen getireceğim") is kept by handing anything
# to that person this soon.
PROMISE_KEPT_WITHIN = datetime.timedelta(minutes=15)
# An action that hands something over keeps a promise that names the same thing
GIVE_RE = re.compile(r"getir|ver(iyor|ip|erek)|ikram|servis|uzat|götür|bırak(ıyor|ıp)"
                     r"|bring|give|serv", re.I)
# A line handing the thing over ("İşte kutun", "Buyur, kurabiyeler") or the one
# promised thanking for it keeps the promise: the cookie box was never "done".
HAND_OVER_RE = re.compile(r"\b(işte|buyur|buyrun|al bakalım|here you go|here's|here is)\b",
                          re.I)
THANKS_RE = re.compile(r"teşekkür|sağ ?ol|eline sağlık|\bthank", re.I)
# Words of a promise that are not the thing promised
_PROMISE_STOP = {"ikra", "geti", "söz", "veri", "edey", "edec", "yapa", "heme", "sonr", "şimd",
                 "bira", "için", "sana", "bana", "seni", "beni", "kesi", "tama", "ayır", "bugü",
                 "yarı", "unut", "mera", "etme", "bir", "çok", "ben", "sen", "biz", "siz", "var",
                 "yok", "ama", "şey", "bunu", "şunu", "onu"}
# A trip whose purpose is people (run 22, 15:00: "partiyi duyurmak amacıyla yurda, ortak
# odaya gidiyor" waited 17 minutes at an empty table, Maria three doors away). Unnamed,
# only telling or inviting: "kütüphaneye uğrayıp" is a place. Named, a visit too.
# "duyurmak", "duyuruyor", not the noun: "duyuru panosuna parti ilanı asıyor" walked up to
# the nearest person in the building (inceleme-b29 #5)
_ANNOUNCE = r"duyur(?!u(?:\b|s|n|y[aeıiu]\b|lar|da\b))"
PEOPLE_PURPOSE_RE = re.compile(_ANNOUNCE + r"|davet|haber ver|haberdar|çağır", re.I)
VISIT_PURPOSE_RE = re.compile(_ANNOUNCE + r"|davet|haber ver|haberdar|çağır|uğra|ziyaret"
                              r"|görmeye", re.I)
# Hanging a notice or a poster is a trip to a board, whatever it announces
POSTING_RE = re.compile(r"\b(pano|ilan|afiş|poster)\w*\b[^,;.]{0,40}?"
                        r"\bas(ıyor|ıp|mak|maya|arak|acak|ar)\b", re.I)
# No walk-up at the end of a trip from this hour (or before EARLY_MORNING_HOUR): 22:30, a
# "davet etmek için yurda" trip ended next to someone reading in bed (inceleme-b29 #6)
VISIT_UNTIL = datetime.time(21, 30)
# A plan slot with someone due this soon is on a walker's mind when they come into sight
NAMED_AHEAD = datetime.timedelta(minutes=30)
# What the clause after a name waits for: them coming (accusative, or their coming),
# not what they bring ("Isabella'nın tabağını bekliyor" is money.py's food wait); a wait
# going on, not "beklemeyi bırakıp" (stopped) or "bekleyip" (then something else)
_WAIT_FOR = r"['’](?:y?[ıiuü]|n?[ıiuü]n\s+(?:gelmesini|gelişini|uğramasını))\s+"
_WAITING = r"bekl(?:iyor|erken|emeye\s+devam\s+ediyor)\b"
_FINITE_RE = re.compile(r"yor$")


def _without_wait(caption, first):
    """The caption with its wait for `first` taken out, or None if it waits for nobody.

    "bilgisayarında oyun oynuyor, Isabella'nın gelmesini bekliyor" -> the game; "Klaus'u
    beklerken kitap okuyor" -> the book; a caption that is only the wait -> "X ile vakit
    geçiriyor" (they are here now). Run 22, 20:13-20:33 (hakem-kosu22 #1)."""
    name = re.escape(first)
    m = re.search(rf"\b{name}{_WAIT_FOR}{_WAITING}", caption or "", re.I)
    if not m:
        return None
    if m.group(0).endswith("rken"):
        out = caption[:m.start()] + caption[m.end():]
    else:
        rest = [c for c in re.split(r"\s*[,;]\s*", caption)
                if c and not re.search(rf"\b{name}{_WAIT_FOR}{_WAITING}", c, re.I)]
        out = ", ".join(rest) if rest and _FINITE_RE.search(rest[-1]) else \
            f"{caption[:m.start()]}{first} ile vakit geçiriyor{caption[m.end():]}"
    return " ".join(out.split()).strip(" ,;")


def _keeps_company(name, caption):
    """Does the caption keep `name` company or wait for them ("Maria'nın yanında video
    izlemeye hazırlanıyor", "kanepeye oturup Maria'yı bekliyor")? Run 24, 21:40-21:53
    (hakem-kosu24 #2)."""
    n = re.escape(_first_name(name))
    return bool(re.search(rf"\b{n}['’]n?[ıiuü]n\s+yanında\b|\b{n}{_WAIT_FOR}{_WAITING}",
                          caption or "", re.I))


# "yurda varıp erkek banyosuna gidiyor": the toilet is at the end of the trip, in the
# building the decision names (run 24, 16:32, hakem-kosu24 #4)
ARRIVE_FIRST_RE = re.compile(r"^[^,;]*?\bvar(ıp|ınca|arak)\s+", re.I)
# A toilet detour off a walk is walked on from this long (Persona._resume_trip)
TRIP_KEPT = datetime.timedelta(minutes=30)
# "tuvaletten çıkıp tezgah arkasına dönüyor": a way out with nothing to do at its end is
# over this soon after arriving (run 24, 17:43-18:01, hakem-kosu24 #6)
EXIT_RE = re.compile(r"\bçık(ıp|arak)\b", re.I)
EXIT_DONE_MIN = 2
# "continuing" after the action's time ran out: it goes on this long (the answer's own
# duration_minutes within CONTINUE_MIN..CONTINUE_MAX), or the next step asks again about
# nothing new (run of 6 Dec 2026: 25 of 58 same-action answers within a minute of the last)
CONTINUE_MIN, CONTINUE_MAX = 5, 60


def _low(text):
    """Lowercase for the word tables: str.lower() makes "İ" "i̇" (i + U+0307), and
    "İkide" (matched under re.I) raised KeyError and killed the step."""
    return (text or "").replace("İ", "i").lower()


def _first_name(name):
    return str(name or "").split()[0] if name else "?"


def strip_late_greeting(line, names=()):
    """`line` without the greeting that opens it (and the address after it: "Günaydın ustam!"),
    capitalised; "" when nothing else is left. `names` are the listeners (their name words may
    follow the greeting). A line not opening with a greeting comes back unchanged."""
    if len(_fold(line)) != len(line):
        return line
    named = set()
    for name in names or ():
        named.update(_fold(str(name or "")).replace("'", " ").split())
    known = set(GREETING_VOCATIVES) | named
    out = line
    while LEADING_GREETING_RE.match(_fold(out)):
        f = _fold(out)
        pos = end = LEADING_GREETING_RE.match(f).end()
        while True:  # the address: name and title words, "Hasan Bey,"
            w = re.match(r"[\s,]*([^\W\d_]+)(?=[\s,!.?]|$)", f[pos:])
            if not w or not (w.group(1) in known or w.group(1) in GREETING_ADJECTIVES):
                break
            # the fold makes "hâlâ" (still) "hala" (aunt): a title is written without "â"
            if w.group(1) not in named and "â" in out[pos + w.start(1):pos + w.end(1)].lower():
                break
            pos += w.end()
            if w.group(1) not in GREETING_ADJECTIVES:
                end = pos
        out = out[end:].lstrip(" \t,!.;:-–—")
    if not out:
        return ""
    return ("İ" if out[0] == "i" else "I" if out[0] == "ı" else out[0].upper()) + out[1:]


def _short_line(text, limit=60):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _things(text, skip=()):
    """Four-letter word starts that name things (Turkish suffixes vary)."""
    return {w[:4] for w in re.findall(r"\w+", _low(text))
            if len(w) >= 3 and w[:4] not in _PROMISE_STOP and w[:4] not in skip}


def _invites(text, name):
    """Does `text`, said to `name`, invite them?"""
    text = text or ""
    if INVITE_THANKS_RE.search(text):
        return False
    if INVITE_YOU_RE.search(text):
        return True
    if not INVITE_WORD_RE.search(text):
        return False
    first = re.escape(str(name or "").split()[0]) if name else None
    return bool(YOU_RE.search(text) or (first and re.search(rf"\b{first}", text, re.I)))


def _answer(text):
    """kabul etti / belki dedi / reddetti for a reply to an invitation, or None."""
    if DECLINE_RE.search(text or ""):
        return "reddetti"
    if MAYBE_RE.search(text or ""):
        return "belki dedi"
    if ACCEPT_RE.search(text or ""):
        return "kabul etti"
    return None


def _promises(text):
    """A sentence of `text` promises something and does not ask."""
    return any(PROMISE_RE.search(s) and not QUESTION_RE.search(s)
               for s in re.findall(r"[^.!?]+[.!?]*", text or ""))


def _on_object(address, kind):
    """The address ends on the bed / toilet object: "bed" (the_ville) or the active
    town's own name for it ("yatak", "tuvalet")."""
    registry = town_places.active()
    obj = registry.bed_object() if kind == "bed" else registry.toilet_object()
    address = address or ""
    return address.endswith(f":{kind}") or bool(obj and address.endswith(f":{obj}"))


def _arena_flag(address, key):
    """The town registry's flag ("bedroom", "wc") of the arena an address is in; None
    when the registry does not know that arena (the legacy name rules then apply)."""
    parts = (address or "").split(":")
    found = town_places.active().arenas.get(":".join(parts[1:3])) if len(parts) > 2 else None
    return None if found is None else bool(found.get(key))


def _places_in(text, walking=False):
    """[(position, sector)] of every town sector `text` names (registry name or alias,
    folded: "fırına", "Kıraathane'ye"), in the order spoken. [] without a town registry.
    walking: a walk's destination, so only the sector's name and its `travel` forms count;
    an alias that is a good ("ekmek", "market") is not a place to walk to."""
    registry = town_places.active()
    if not registry.sectors:
        return []
    spoken = _fold(text)
    found = set()
    for sector in registry.sectors:
        forms = registry.sectors[sector].get("travel") or [] if walking else registry.aliases(sector)
        for alias in [sector] + list(forms):
            word = _fold(alias)
            found |= {(m.start(), sector) for m in re.finditer(
                rf"(?<!\w){re.escape(word)}", spoken)} if word else set()
    return sorted(found)


def _place(text, sectors=(), near=0, here=None):
    """The town sector (else the kind of place or "burada" = `here`, the speaker's sector)
    named in `text` nearest to `near`, or None.

    "Rose and Crown'a bu akşam gitmem. Yemeğimi beşte Hobbs'ta yiyeceğim": Hobbs.
    """
    near_hits = [(abs(pos - near), sector) for pos, sector in _places_in(text)
                 if not sectors or sector in sectors]
    if near_hits:
        return min(near_hits)[1]
    found = []
    for sector in sectors:
        words = [w for w in sector.split() if w.lower() != "the"]
        key = words[0] if words and len(words[0]) >= 4 else sector
        if "'s " in sector and len(words) > 1:
            # A person's home is keyed by the whole name: "Isabella'ya beşte uğrarım"
            # was an appointment at Isabella Rodriguez's apartment
            key = f"{words[0]} {words[1].split(chr(39))[0]}"
        found += [(abs(m.start() - near), sector)
                  for m in re.finditer(rf"\b{re.escape(key)}", text, re.I)]
    if not found:
        found = [(abs(m.start() - near), PLACE_KINDS[_low(m.group(1))])
                 for m in PLACE_KIND_RE.finditer(text) if _low(m.group(1)) in PLACE_KINDS]
        if here:
            found += [(abs(m.start() - near), here) for m in HERE_RE.finditer(text)]
    return min(found)[1] if found else None


def _appointment(text, now, sectors=(), here=None, place=None):
    """(when, place) for "beşte Hobbs'ta" said at `now`, today and still ahead, or None.

    An hour without "sabah" is the next one on the clock after now ("beşte" at
    15:54 is 17:00); "akşam" / "öğleden sonra" is always after noon. Without an
    hour, a day part and a place: "akşam kampüs bahçesinde" is 19:00.
    here: the speaker's sector ("burada"); place: the place of an hour said without
    one (a reply to an invitation: "Altıda mı? Tamam.").
    """
    if not now or not text or LATER_DAY_RE.search(text):
        return None
    text = " ".join(s for s in re.findall(r"[^.!?]+[.!?]*", text) if not PAST_DAY_RE.search(s))
    m = next((m for m in APPOINTMENT_RE.finditer(text)
              if _is_hour(m, text, sectors, here, place)), None)
    if not m:
        return _day_part_appointment(text, now, sectors, here)
    # "Bu akşam burada altı gibi": the evening said in the hour's sentence, not before it
    span = next((s for s in re.finditer(r"[^.!?]+[.!?]*", text)
                 if s.start() <= m.start() < s.end()), None)
    sentence = span.group() if span else ""
    # ... and the place too: run 19, 16:52 "Kütüphaneden hâlâ çıkamadım Maria. Oyun için
    # belki dokuzdan sonra" was the library he could not leave, not the game's place
    place = _place(sentence, sectors, m.start() - (span.start() if span else 0), here) \
        or place
    if not place:
        return None
    # .get: re.I also folds "I"/"ı", so "ALTIDA" matches "altı" but lowers to "altida"
    hour = _HOUR_WORDS.get(_low(m.group("word"))) if m.group("word") else int(m.group("h"))
    minute = 30 if m.group("half") else int(m.group("m") or 0)
    if hour is None or hour > 23 or minute > 59:
        return None
    # "Akşam yemeği için dokuzda" at 08:00 is 09:00 (inceleme-b22 #6)
    part = _low(m.group("part")) or (
        "akşam" if _day_part(re.sub(r"akşam yeme\w*", "", sentence, flags=re.I)) == "akşam"
        else "")
    if hour < 12 and part in ("akşam", "öğleden sonra"):
        hour += 12
    elif hour < 12 and part != "sabah" and (hour * 60 + minute < now.hour * 60 + now.minute):
        hour += 12
    when = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return (when, place) if when >= now else None


def _is_hour(m, text, sectors, here=None, place=None):
    """A word hour that is no pronoun: "onda"/"birde" need saat, buçuk or a day part;
    "ikide"/"üçte"/"dörtte" also count with a place within _HOUR_PLACE_CHARS (or the
    invitation's `place` they answer)."""
    word = _low(m.group("word"))
    if word not in _PRONOUN_HOURS | _SHORT_HOURS or m.group("saat") or m.group("half") \
            or m.group("part"):
        return True
    if word in _PRONOUN_HOURS:
        return False
    near = text[max(0, m.start() - _HOUR_PLACE_CHARS):m.end() + _HOUR_PLACE_CHARS]
    return bool(place or _place(near, sectors, here=here))


def _day_part_appointment(text, now, sectors=(), here=None):
    """(when, place) for a day part, a place and a meeting ("akşam kampüs bahçesinde
    biraz vakit geçirir misin?"), or None.

    The place is the day part's own sentence's: run 18 17:10 "Klaus kütüphaneye
    yöneldi... Akşam müşteriler gelmeden tezgâha geç" was a 19:00 library appointment.
    """
    m = DAY_PART_RE.search(text)
    sentence = next((s for s in re.finditer(r"[^.!?]+[.!?]*", text)
                     if m and s.start() <= m.start() < s.end()), None)
    place = _place(sentence.group(), sectors, m.start() - sentence.start(), here) \
        if sentence and MEET_RE.search(text) else None
    time = DAY_PART_TIME.get(_low(m.group("dpart"))) if m else None
    if not place or not time:
        return None
    hour, minute = time
    when = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return (when, place) if when >= now else None


def _day_part(text):
    """ "akşam" when `text` names a day part, else None (the ledger says it as said)."""
    m = DAY_PART_RE.search(text or "")
    return _low(m.group("dpart")) if m else None


def _condition(text):
    """The sentence of an accepting line that sets a condition, or None.

    An hour is no condition: "Dokuzdan sonra olur" (run 19) is nine o'clock; "ondan
    sonra" (a pronoun hour, _is_hour) still is one."""
    for sentence in re.findall(r"[^.!?]+[.!?]*", text or ""):
        bare = APPOINTMENT_RE.sub(
            lambda m: " " if _is_hour(m, sentence, (), place=True) else m.group(), sentence)
        if CONDITION_RE.search(bare) and not QUESTION_RE.search(sentence):
            return " ".join(sentence.split())
    return None


def _condition_keys(condition, names=()):
    """Word starts an action doing the condition names: a proper name in it ("Lena"),
    else its content words. names: the two people, who are no condition."""
    skip = {_low(n.split()[0])[:4] for n in names if n} | _CONDITION_STOP
    proper = {_low(m.group(0))[:4] for m in re.finditer(r"\b[A-ZÇĞİÖŞÜ][a-zçğıöşü]{2,}",
                                                           condition or "")
              if m.start() > 0 and not condition[:m.start()].rstrip().endswith((".", "!", "?"))}
    content = " ".join(w for w in re.findall(r"\w+", _low(condition))
                       if not _VERB_WORD_RE.search(w))
    return (proper - skip) or (_things(content) - skip)


def _locative(place):
    """ "yurtta", "Hobbs Cafe'de": in the place (a kind of place or a sector)."""
    return PLACE_LOCATIVE.get(place) or turkce.locative(place)


def _place_of(address):
    """The kind of place (else the sector) of an address: "yurt" for the dorm."""
    parts = (address or "").split(":")
    sector = parts[1] if len(parts) > 1 else ""
    kind = PLACE_KIND_RE.search(sector)
    return PLACE_KINDS.get(_low(kind.group(1)), sector) if kind else sector


_VOWELS = turkce.VOWELS
_last_vowel = turkce.last_vowel
_dative = turkce.dative  # "Hobbs Cafe'ye", "Zehra'ya"
_genitive = turkce.genitive  # "Maria'nın", "Klaus'un"


def _goes_to(name, description):
    """Does the action go to `name` (first name enough)?"""
    n = re.escape(name.split()[0])
    return bool(
        re.search(rf"\b{n}[^\s,;.]*(\s+{_WORD}){{0,2}}\s+{GOES_TO_TR}", description, re.I)
        or re.search(rf"\b{GOES_TO_EN}\s+({_WORD}\s+){{0,2}}{n}\b", description, re.I))

from persona.cognitive_modules.perceive import perceive
from persona.memory_structures.associative_memory import AssociativeMemory
from persona import (almanac, belief, character, dayflow, diary, emotions, goals, health, heart,
                     money, needs, reflect, stance, visitor, work)
from persona import places as town_places
from persona.turkce import fold as _fold
from persona import recall
from persona.needs import is_travel  # an action that is itself a walk
from persona.memory_structures.scratch import Scratch
from persona.memory_structures.spatial_memory import MemoryTree
from persona.prompt_template.claude_structure import (
    APPOINTMENT_AHEAD,
    APPOINTMENT_LATE,
    INVITE_EARLIER,
    WAIT_CHECK_MIN,
    WAITING_RE,
    BudgetExceeded,
    SocialDecision,
    StepResponse,
    UnifiedPersonaClient,
    _coerced,
    _town,
    appointment_state,
    appointments_due,
    in_talk_with,
    note_told,
    open_evening,
    ordered_at,
    planned_with,
    sight_waiting,
    unasked_plans,
)
from persona.prompt_template.claude_structure import COMPANY_TALK_WITHIN


# "Klaus'un odasına gidip", "Klaus'a uğrayıp": a walk to someone named, wherever they are
# Run 17, 16:38: "ortak salona geçip Maria'yı arıyor" sat on the sofa 10 tiles from her
SEEKS_TR = r"(gid|git|uğra|odasına|kapısın|yanına|yaklaş|doğru|bul|ar(ıyor|ayıp|amaya))"
# "Maria'yı telefonla arıyor" is a call, not a walk
PHONE_RE = re.compile(r"telefon|mesaj|\bphone\b", re.I)


def _seeks(name, description):
    """Does the action go looking for `name` (to them, their room or their door)?
    "Maria'yı, ortak salonda arıyor": the words before the verb may follow a comma."""
    n = re.escape(name.split()[0])
    return _goes_to(name, description) or bool(
        re.search(rf"\b{n}[^\s,;.]*((\s+[^\s,;.]+){{0,2}}?\s+|,?(\s+{_WORD}){{0,2}}?,?\s+)"
                  rf"{SEEKS_TR}", description, re.I))


# Someone looked for with no plan behind it: the name itself takes the case, "Klaus'a
# uğrayıp", "Klaus'un odasına", "Maria'yı arıyor". inceleme-b20 #2: run 15, Maria 19:12
# "Klaus gelmeyince odasına dönüp ..." walked to Klaus's room, not to hers; nor "Klaus'un
# bahsettiği makaleyi arıyor" (his article) or "Klaus'la birlikte mutfağa gidip" (with him).
_TO_VERB = r"(gid|git|uğra|yaklaş|doğru)"
_SEEK_VERB = rf"({_TO_VERB}|bul|ar(ıyor|ayıp|amaya))"


def _looks_for(name, description):
    """Does the action go to `name` by a case on the name (to them, their room or door)?"""
    n = rf"\b{re.escape(name.split()[0])}['’]"
    words = rf"(,?(\s+{_WORD}){{0,2}}?,?\s+)"
    return any(re.search(p, description or "", re.I) for p in (
        rf"{n}y?[ae]\b{words}{_TO_VERB}",  # dative: "Klaus'a uğrayıp"
        rf"{n}n?[ıiuü]n\s+(odasına|kapısın[aı]|yanına|masasına)",  # "Klaus'un odasına"
        rf"{n}y?[ıiuü]\b{words}{_SEEK_VERB}"))  # accusative: "Maria'yı arıyor"


# "Yusuf'a paraları toplamasını söylüyor", "Yusuf'u çağırıyor", "Zehra'yla konuşuyor": the
# name takes the dative, accusative or "with" case (or stands before "ile") and the clause's
# own verb is a face-to-face one. Not the genitive ("Hasan'ın fırını"), not a thought or a
# wait ("Yusuf'u bekliyor", "Zehra'yı düşünüyor"), not "Yusuf'a el sallıyor", and not a
# clause that moves on ("Yusuf'a el sallayıp kendi masasına oturuyor").
_ADDRESS_CASE = r"(['’](y?[ae]|y?[ıiuü]|y?l[ae])|\s+ile)\b"
_CONVERB = re.compile(r"\b\w*(ıp|ip|up|üp|arak|erek)\b", re.I)
# The verb is last in a Turkish clause; matched by its stem
_FACE_VERB = re.compile(
    r"(\b(söyl|sor|sesl|çağır|göster|ver|uzat|konuş|anlat|öğret|tut|otur|bildir|danış|"
    r"selamla|karşıla)\w*|\b(yardım|teslim)\s+ed\w*)$", re.I)


def _addressed(name, description):
    """Does the action say or do something face to face to `name` (first name enough) by a
    case on the name?"""
    found = re.search(rf"\b{re.escape(name.split()[0])}{_ADDRESS_CASE}", description or "", re.I)
    if not found:
        return False
    rest = re.split(r"[,;.]", description[found.end():], maxsplit=1)[0].strip()
    return not _CONVERB.search(rest) and bool(_FACE_VERB.search(rest))


def _seen_activity(nearby_personas):
    """(name, activity_key) pairs; distance is dropped so moving doesn't count as new."""
    return {(name, activity) for name, activity, *_ in nearby_personas}


# ---------------------------------------------------------------------------
# The fallback day of a town resident (a failed or empty model plan): built in code from
# job.shifts, the errand and the town registry. Minutes of the day are painted from the
# lowest priority up, so nothing overlaps.
# ---------------------------------------------------------------------------
_ERRAND_RE = re.compile(r"Bugünkü iş:\s*(.+?)\.?\s*$")
SLEEP_TEXT = "uyku (yatakta uyuma)"
LUNCH_MIN = 45
ERRAND_MIN = 30


def _town_suffix(name, case):
    """`name` with its Turkish case: case 'in' (-de/-da) or 'to' (-e/-a)."""
    return turkce.locative(name) if case == "in" else turkce.dative(name)


def town_errand(scratch):
    """The errand of the day ("sabah fırından simit al"): from the persona's own plan line
    ("Bugünkü iş: ..."), else the first goal that names a town place; None without one."""
    found = _ERRAND_RE.search(getattr(scratch, "daily_plan_req", None) or "")
    if found:
        return found.group(1)
    return next((g for g in getattr(scratch, "daily_req", None) or [] if _places_in(g)), None)


def _errand_place(errand):
    """The shop (or eating place) the errand names, else the first public place; None."""
    registry = town_places.active()
    named = [sector for _, sector in _places_in(errand)]
    return next((x for x in named if registry.is_shop(x) or registry.is_food(x)),
                next((x for x in named if not registry.is_private(x)), None))


def _clock_min(hhmm):
    hour, minute = str(hhmm).split(":")[:2]
    return int(hour) * 60 + int(minute)


def town_schedule(scratch):
    """[[task, minutes], ...] for one day from midnight, for a resident of a town (a
    registry is active, or the job has shifts); None for anyone else (the old default).

    Woken at home, shifts at the shift sector on their days (none on a public holiday), lunch,
    the errand at its shop, an evening at the tea house or home, the night in bed. Small seeded
    departures (dayflow): the evening and the lunch place, an afternoon gap, a lazy Sunday."""
    registry = town_places.active()
    job = getattr(scratch, "job", None) or {}
    if not job.get("shifts") and not registry.sectors:
        return None
    when = scratch.curr_time or datetime.datetime(2000, 1, 3)
    day_date, name = when.date(), scratch.name or ""
    holiday = (when.month, when.day) in almanac.HOLIDAYS  # no shift on a public holiday (money)
    shifts = sorted(((_clock_min(s["from"]), _clock_min(s["to"]), s["at"])
                     for s in job.get("shifts") or []
                     if when.weekday() in (s.get("days") or range(7)) and not holiday
                     and _clock_min(s["to"]) > _clock_min(s["from"])))
    free = not shifts and (dayflow.is_sunday(day_date) or holiday)  # a day of rest
    out = not health.stays_home(scratch)  # an ill resident stays in: no outing is painted
    home_sector = (scratch.living_area or "").split(":")[1:2]
    errand = town_errand(scratch)
    shop = _errand_place(errand) if errand else None

    wake = int(scratch.wake_up_hour if scratch.wake_up_hour is not None else 7) * 60
    if shifts:
        wake = max(0, min(wake, shifts[0][0] - 60))
    elif free:
        wake += dayflow.SUNDAY_LATE_MIN
    bed = 22 * 60 if wake <= 6 * 60 else 23 * 60
    if shifts:
        bed = min(max(bed, shifts[-1][1] + 60), 24 * 60 - 30)
    day = [SLEEP_TEXT] * 1440

    def paint(start, end, text):
        for minute in range(max(0, start), min(1440, end)):
            day[minute] = text

    def busy(minute):
        return next((s for s in shifts if s[0] <= minute < s[1]), None)

    def eating_place(kind):
        """A food sector of the town by the word the town uses for it, else None."""
        sector = registry.match_place(kind)
        return sector if sector and registry.is_food(sector) else None

    tea_house, diner = eating_place("kıraathane"), eating_place("lokanta")
    paint(wake, bed, "evde kendi işleri")
    paint(wake, wake + 30, "evde uyanıp hazırlanma")
    paint(wake + 30, wake + (90 if free else 60), "evde kahvaltı")
    paint(bed - 30, bed, "evde yatmaya hazırlık")

    # Evening: dinner at home, then the tea house (by the name's parity) or home
    last_end = shifts[-1][1] if shifts else 17 * 60 + 30
    dinner = max(last_end, 19 * 60)
    paint(last_end, bed - 30, "eve dönüp dinlenme")
    paint(dinner, dinner + 60, "evde akşam yemeği")
    def open_at(sector, minute):
        """Is the shop open then (owner's shift, no holiday)? The owner is taken as there."""
        at = datetime.datetime.combine(day_date, datetime.time()) + datetime.timedelta(minutes=minute)
        return money.shop_open(registry.town, sector, at, present=True)

    if (tea_house and out and dayflow.tea_tonight(name, day_date) and dinner + 120 <= bed - 30
            and open_at(tea_house, dinner + 60)):
        paint(dinner + 60, dinner + 120, f"{_town_suffix(tea_house, 'in')} çay içip sohbet")
    walk = dayflow.walk_place(name, day_date, registry) if free and out else None
    if walk:  # a Sunday or a holiday morning outside, weather allowing
        paint(10 * 60 + 30, 12 * 60, f"{_town_suffix(walk, 'in')} yürüyüş, hava alma")
    elif not shifts and tea_house and out and open_at(tea_house, 10 * 60):
        # a day without work: the tea house in the morning
        paint(10 * 60, 12 * 60, f"{_town_suffix(tea_house, 'in')} çay içip gazete okuma")

    for start, end, at in shifts:
        paint(start, end, f"{_town_suffix(at, 'in')} vardiya, çalışma")

    # Lunch: the first free slot around noon, at the diner when the work is away from home,
    # else at home; inside a shift without one (the work place, where one eats at work)
    away = any(at not in home_sector for *_, at in shifts)
    lunch = next((m for m in range(12 * 60, 14 * 60 + 1, 15)
                  if not any(busy(x) for x in range(m, m + LUNCH_MIN))), None)
    if lunch is not None:
        eat_out = (diner and out and dayflow.lunch_out(name, day_date, away)
                   and open_at(diner, lunch))
        spot = f"{_town_suffix(diner, 'in')} " if eat_out else "evde "
        paint(lunch, lunch + LUNCH_MIN, f"{spot}öğle yemeği")
    else:
        inside = busy(13 * 60 + 30) or max(shifts, key=lambda s: s[1] - s[0])
        lunch = max(inside[0], min(13 * 60 + 30, inside[1] - 30))
        paint(lunch, lunch + 30, f"{_town_suffix(inside[2], 'in')} öğle yemeği molası")

    if errand and shop:
        text = f"{_to(shop)} uğrayıp işini görme: {errand}"
        flat = _fold(errand)
        if re.search(r"ders arasinda", flat) and shifts:
            start = 12 * 60
        elif re.search(r"cikinca|cikisi", flat):
            start = last_end if shifts else 17 * 60
        elif re.search(r"ogleden sonra", flat):
            start = 15 * 60 + 30
        elif re.search(r"\bogle\b", flat):
            start = lunch
        elif re.search(r"aksam ustu", flat):
            start = 17 * 60 + 30
        elif re.search(r"aksam", flat):
            start = 18 * 60
        elif shifts:  # sabah, "önce", "...madan": before the first shift
            start = max(wake + 30, shifts[0][0] - 45)
        else:
            start = wake + (90 if free else 60)
        # Never over a shift elsewhere: it waits until that shift is over
        while (hit := busy(start)) and hit[2] != shop:
            start = hit[1]
        paint(start, start + ERRAND_MIN, text)
    if out:  # 20-40 minutes with nothing planned, only on minutes nothing else claimed
        g_start, g_len = dayflow.gap(name, day_date)
        if all(day[m] in ("evde kendi işleri", "eve dönüp dinlenme")
               for m in range(g_start, g_start + g_len)):
            paint(g_start, g_start + g_len, "plansız vakit, aklına eseni yapma")
    schedule = []
    for text in day:
        if schedule and schedule[-1][0] == text:
            schedule[-1][1] += 1
        else:
            schedule.append([text, 1])
    return schedule


def _to(sector):
    return _town_suffix(sector, "to")


class Persona:
    def __init__(self, name, folder_mem_saved=False):
        # PERSONA BASE STATE
        # <name> is the full name of the persona. This is a unique identifier for
        # the persona within Reverie.
        self.name = name
        needs.RESIDENTS.add(str(name).split()[0])  # who "X yemeğini yerken" may name

        # PERSONA MEMORY
        # If there is already memory in folder_mem_saved, we load that. Otherwise,
        # we create new memory instances.
        # <s_mem> is the persona's spatial memory.
        f_s_mem_saved = f"{folder_mem_saved}/bootstrap_memory/spatial_memory.json"
        self.s_mem = MemoryTree(f_s_mem_saved)
        # <s_mem> is the persona's associative memory.
        f_a_mem_saved = f"{folder_mem_saved}/bootstrap_memory/associative_memory"
        self.a_mem = AssociativeMemory(f_a_mem_saved)
        # <scratch> is the persona's scratch (short term memory) space.
        scratch_saved = f"{folder_mem_saved}/bootstrap_memory/scratch.json"
        self.scratch = Scratch(scratch_saved)
        # <diary_entries>: one first-person entry per simulated day (persona/diary.py);
        # an old save without diary.json starts an empty diary
        self.diary_entries = diary.load(f"{folder_mem_saved}/bootstrap_memory/diary.json")
        self.scratch.diary_yesterday = diary.yesterday_text(
            self.diary_entries, self.scratch.curr_time)

        # Claudeville: Unified persona client (one LLM call per step)
        self.unified_client = UnifiedPersonaClient(self)

        # Track nearby activity we've already evaluated (to avoid redundant LLM calls)
        # Format: set of (persona_name, activity_description) tuples
        self._acknowledged_nearby = set()

    def save(self, save_folder):
        """
        Save persona's current state (i.e., memory).

        INPUT:
          save_folder: The folder where we wil be saving our persona's state.
        OUTPUT:
          None
        """
        # Spatial memory contains a tree in a json format.
        # e.g., {"double studio":
        #         {"double studio":
        #           {"bedroom 2":
        #             ["painting", "easel", "closet", "bed"]}}}
        f_s_mem = f"{save_folder}/spatial_memory.json"
        self.s_mem.save(f_s_mem)

        # Associative memory contains a csv with the following rows:
        # [event.type, event.created, event.expiration, s, p, o]
        # e.g., event,2022-10-23 00:00:00,,Isabella Rodriguez,is,idle
        f_a_mem = f"{save_folder}/associative_memory"
        self.a_mem.save(f_a_mem)

        # Scratch contains non-permanent data associated with the persona. When
        # it is saved, it takes a json form. When we load it, we move the values
        # to Python variables.
        f_scratch = f"{save_folder}/scratch.json"
        self.scratch.save(f_scratch)

        diary.save(self._entries(), f"{save_folder}/diary.json")

    def perceive(self, maze):
        """
        This function takes the current maze, and returns events that are
        happening around the persona. Importantly, perceive is guided by
        two key hyper-parameter for the  persona: 1) att_bandwidth, and
        2) retention.

        First, <att_bandwidth> determines the number of nearby events that the
        persona can perceive. Say there are 10 events that are within the vision
        radius for the persona -- perceiving all 10 might be too much. So, the
        persona perceives the closest att_bandwidth number of events in case there
        are too many events.

        Second, the persona does not want to perceive and think about the same
        event at each time step. That's where <retention> comes in -- there is
        temporal order to what the persona remembers. So if the persona's memory
        contains the current surrounding events that happened within the most
        recent retention, there is no need to perceive that again. xx

        INPUT:
          maze: Current <Maze> instance of the world.
        OUTPUT:
          a list of <ConceptNode> that are perceived and new.
            See associative_memory.py -- but to get you a sense of what it
            receives as its input: "s, p, o, desc, persona.scratch.curr_time"
        """
        return perceive(self, maze)

    async def move(self, maze, personas, personas_tile, curr_tile, curr_time):
        """
        Main cognitive function - decide what to do this simulation step.

        Uses UnifiedPersonaClient.step() for a single LLM call per step.
        Includes skip logic to avoid unnecessary LLM calls when:
        - Sleeping with no interruptions
        - Walking to destination
        - Continuing current action with no new nearby personas

        Returns:
            tuple: (next_tile, emoji, description, had_llm_call)
            - had_llm_call: True if LLM was called, False if action was continued
        """
        self.scratch.curr_tile = curr_tile
        self._unstick_path(maze, personas)
        self._note_place(maze)
        self._note_no_way(maze)
        # A step on a walk, or the first one after it (the arrival): no compaction
        # there with someone in sight (UnifiedPersonaClient._compaction_waits)
        on_path = bool(getattr(self.scratch, "planned_path", None))
        self._walked_at = curr_time if on_path or getattr(self, "_on_path", False) else None
        self._on_path = on_path

        # Check for new day
        new_day = False
        if not self.scratch.curr_time:
            new_day = "First day"
        elif self.scratch.curr_time.strftime("%A %B %d") != curr_time.strftime(
            "%A %B %d"
        ):
            new_day = "New day"
        self.scratch.curr_time = curr_time
        goals.observe(self)
        if new_day:
            # Set before the plan call: a midnight step that raises or whose call fails
            # must not lose the day's plan (_plan_the_day clears it)
            self.scratch.day_plan_pending = {"kind": new_day, "tries": 0}
            # Yesterday's diary entry is what this day remembers (older ones are not carried)
            self.scratch.diary_yesterday = diary.yesterday_text(self._entries(), curr_time)
        pending = getattr(self.scratch, "day_plan_pending", None)
        # Streak cooldown: this step asks no model (see FAIL_STREAK)
        cooling = getattr(self, "_llm_cooldown", 0) > 0
        if cooling:
            self._llm_cooldown -= 1
        # A night's diary entry that failed is tried again, a step later (not at midnight:
        # that step's bedtime hook asks)
        if not new_day and not cooling and getattr(self.scratch, "diary_pending", None):
            await self._write_diary(bedtime=False)

        # Perceive environment (always needed for spatial memory updates)
        perceived_nodes = self.perceive(maze)
        perceptions = self._build_perception_strings(maze, perceived_nodes)
        nearby_personas = self._get_nearby_personas(maze, personas, personas_tile)
        self._in_room = self._people_in_room(maze, personas, personas_tile)
        self._in_building = self._people_in_room(maze, personas, personas_tile, building=True)
        self._in_sight = sorted({name for name, *_ in nearby_personas or []})
        # Whose talk we hear now (_get_nearby_conversations), not who was near at the last call
        self._earshot = self._in_earshot(nearby_personas, maze, personas) | set(self._in_room)
        # A wait for someone here is over (and when: emotions._came_after_all)
        self._end_waits_for_present()
        # Since when each one here is here (an arrival: UnifiedPersonaClient._social_beat)
        together = getattr(self, "_together_since", None) or {}
        self._together_since = {name: together.get(name, curr_time)
                                for name in set(self._in_room) | set(self._in_sight)}
        self._note_seen(nearby_personas)
        self._hear_new_lines()
        self._check_conditions()
        self._unheard_keys = set()  # lines of others this step's call is about
        farewell = self._farewell_now = getattr(self, "_farewell_due", False)
        self._farewell_due = False

        # =====================================================================
        # SKIP LOGIC - Avoid unnecessary LLM calls
        # =====================================================================
        # A pending plan is not skipped past, except in the night (it waits for the waking)
        skip_result = self._should_skip_llm_call(
            new_day or (pending and not self._night_goes_on()), perceptions, nearby_personas, maze, personas
        )
        if skip_result:
            skip_result = self._walking_label(skip_result, curr_tile, maze)
            # Log skipped personas for visibility
            from persona.prompt_template.claude_structure import DEBUG_VERBOSITY
            import cli_interface as cli

            if DEBUG_VERBOSITY >= 1:
                time_str = curr_time.strftime("%H:%M") if curr_time else ""
                emoji = skip_result[1] if len(skip_result) > 1 else "⏳"
                desc = skip_result[2] if len(skip_result) > 2 else "continuing"
                # Truncate description for display
                if len(desc) > 60:
                    desc = desc[:57] + "..."
                print(
                    cli.c(f"  ○ {self.name}", cli.Colors.DIM)
                    + cli.c(f" {time_str} ", cli.Colors.DIM)
                    + cli.c(f"{emoji} {desc}", cli.Colors.DIM)
                )
            # Return with had_llm_call=False
            return (*skip_result, False)

        # =====================================================================
        # LLM DECISION - Need to make a new decision
        # =====================================================================
        self._last_prompt_at = curr_time
        (
            accessible_locations,
            valid_sectors,
            valid_arenas,
            valid_objects,
        ) = self._build_accessible_locations(maze)

        plan_failed = False
        if new_day and not self.scratch.act_description:
            # A run's first step in the night: asleep in bed while the plan call is out (live
            # 2026-12-06: Cemal "düşünceli duruyor" at 05:01 read awake to the phone, the lights
            # and the voice). After the plan the night is set again with the plan's wake hour.
            self._sleep_till_wake_up(maze, personas)
        if pending and not cooling:
            plan_failed = await self._plan_the_day()
        if new_day:
            sleep = self._sleep_till_wake_up(maze, personas)
            if sleep:
                # The night is read here too: a bed caption with no sleep word was asleep
                # but not the night (is_night_sleep) and never dreamt or compacted
                # (inceleme-b29 #1); _dream is once a night, compaction has its floor.
                # Not the first midnight of a run: no day was lived (inceleme-b30 #7)
                if new_day == "New day" and not cooling:
                    await self._write_diary()
                    await self.unified_client.compact_for_sleep()
                self._night_from = self.scratch.act_start_time  # (_night_goes_on)
                return (*sleep, False)  # no step call: sleeping on was not asked

        if cooling or plan_failed:
            # The model is not asked (cooling, or the plan call just failed: a second
            # timeout in one step doubles the streak): the current action goes on, the
            # visitor's line waits
            return (*self._keep_current_action(curr_tile, maze), False)

        # Build conversation context if we're in a conversation
        conversation_context = None
        if self.scratch.chatting_with and self.scratch.chat:
            # Pass existing chat lines as context so the LLM knows what was said
            conversation_context = self.scratch.chat

        # Check for nearby conversations we could join
        nearby_conversations = self._get_nearby_conversations(personas)

        # Add encounter context if set by sequential initiative system
        # (a failed call hands it back in _held_encounter: reverie.py drops _encounter_context)
        encounter = getattr(self, "_encounter_context", None) \
            or getattr(self, "_held_encounter", None)
        self._held_encounter = None
        if encounter:
            perceptions = perceptions + [encounter]
        arrived = (getattr(self, "_arrival_context", None) or "").startswith("You have arrived")
        arrival_line = getattr(self, "_arrival_context", None)
        if arrival_line:
            perceptions = perceptions + [arrival_line]
            self._arrival_context = None
        notes = getattr(self, "_notes", None) or []
        if notes:
            perceptions = perceptions + notes
            self._notes = []
        # The line this persona is now being asked to react to (see _has_unheard_dialogue)
        chat = self.scratch.chat or []
        asked_about = tuple(chat[-1][:2]) if chat else None

        try:
            step_response = await self.unified_client.step(
                perceptions=perceptions,
                nearby_personas=self._with_phone_partner(nearby_personas),
                accessible_locations=accessible_locations,
                valid_sectors=valid_sectors,
                valid_arenas=valid_arenas,
                valid_objects=valid_objects,
                conversation_context=conversation_context,
                nearby_conversations=nearby_conversations,
            )
        except BaseException:
            self._unanswered(notes, arrival_line, encounter)
            raise

        if self._call_failed():
            # No answer to act on: the current action, the visitor's lines, the notes and
            # the arrival line all stay for the next step (an empty answer is no action)
            self._unanswered(notes, arrival_line, encounter)
            return (*self._keep_current_action(curr_tile, maze), False)

        if self.scratch.player_heard and not step_response.social.target:
            # A targetless line while a visitor waits is the visitor's answer put in the
            # wrong field: it is no speech to the residents (and never reaches the bill)
            step_response.social = SocialDecision()

        # Update acknowledged nearby after LLM call
        self._acknowledged_nearby = _seen_activity(nearby_personas)
        self._note_seen(nearby_personas, acknowledged=True)
        self._prompted_for = asked_about
        self._note_unheard_asked()

        # A line that would loop the talk is not said (and a repeated one ends it)
        gate = self._speech_gate(step_response.social, only_echo=bool(farewell))

        # Process the step response (with nearby_personas for validation). The goodbye
        # step, and a line to us from the talk we are walking out of, only add a line
        # (run 16, 13:32-13:41: "kütüphane koltuğuna oturup dinleniyor", two goodbyes)
        if farewell or (getattr(self, "_was_walking", False)
                        and getattr(self, "_unheard_left", False)):
            result = self._say_goodbye(step_response, maze, personas, nearby_personas)
        else:
            result = self._process_step_response(
                step_response, maze, personas, nearby_personas
            )
        if gate == "end" and self.scratch.chatting_with:
            self._leaving_talk = True  # the server ends our part of the talk (Step 4b)
        if arrived and (step_response.continuing or not step_response.action):
            result = self._arrived_doing(result)
        step = self._greet_named_on_the_way(step_response, nearby_personas, personas, maze)
        if step is not None:
            s = self.scratch
            result = (step, s.act_pronunciatio or "🚶", f"{s.act_description} @ {s.act_address}")

        visitors = {who for who, _ in self.scratch.player_heard}
        if self.scratch.player_heard:
            # The visitor gets the visitor_reply back (never `social`); they are not on the map
            for _who, line in visitor.settle(self.scratch, step_response.visitor_reply):
                self.note_visitor_unanswered(line)
        present = ({name for name, *_ in nearby_personas} | {self.scratch.chatting_with}) - {None}
        # A line to someone not said this step (walking over to them, the walk spent, the
        # tries out): what it says to them is not felt as done (run 24, 21:25:50 "davet
        # ettim" 40 s early, hakem-kosu24 #3; inceleme-b31 #4)
        social = step_response.social
        to = social.target if social and isinstance(social.target, list) else \
            [social.target] if social and social.target else []
        said_at, said_to = getattr(self, "_said_to", None) or (None, set())
        said_to = said_to if said_at == self.scratch.curr_time else set()
        unsaid = next((t for t in to if t in personas and t not in said_to), None) \
            if social and social.conversation_line else None
        # Read after the talk is synced (feel_after_talk): a feeling about one we spoke to
        # (the line may be held) or about one not answering (the answer may come now)
        feelings = step_response.feelings or []
        later = [f for f in feelings if emotions.waits_for_talk(f, said_to)]
        self._feel_later = (later, present, visitors) if later else None
        now_felt = self._early_ignored([f for f in feelings if not any(f is g for g in later)],
                                       personas, present)
        emotions.feel(self, now_felt, present=present, visitors=visitors, unsaid=unsaid)
        if step_response.social.wants_to_talk and step_response.social.target:
            emotions.acted_on(self, step_response.social.target)

        # Going to bed for the night: dream and compact. A nap is neither: a
        # 15-min lie-down after lunch dreamt, compacted and changed her voice.
        act = step_response.action
        if act and needs.is_night_sleep(
            self.scratch, act.description, getattr(act, "duration_minutes", 0)
        ):
            await self._write_diary()  # before the dream and any compaction
            await self.unified_client.compact_for_sleep()
            self._sleep_the_night()

        # Return with had_llm_call=True
        return (*self._walking_label(result, curr_tile, maze), True)

    def feel_after_talk(self, personas):
        """This step's feelings that waited for the talk (move: _feel_later), read once
        the server has synced it: a line held back (_talked_over) is not said yet, and
        whoever spoke to us this step or within ANSWER_WITHIN has answered.

        Run 26, 11:28:20 Maria's courage about "Hey Klaus!" filed in the step the line
        was held and then dropped; 18:25:40 Klaus's "Isabella hâlâ cevap vermedi" in the
        step her answer came (hakem-kosu26 #4, #5)."""
        dropped = self._check_held()
        later, self._feel_later = getattr(self, "_feel_later", None), None
        if not later:
            return
        items, present, visitors = later
        items = self._early_ignored(items, personas, present)
        queued = getattr(self, "_queued_lines", None)
        held = [to.strip() for e in (queued[1] if queued else [])
                if len(e) > 2 and e[0] == self.name for to in str(e[2] or "").split(",")]
        held += dropped  # said a step ago and dropped: no more said than one held now
        now = self.scratch.curr_time
        answered = set()
        for name, other in (personas or {}).items():
            at, to = getattr(other, "_said_to", None) or (None, set())
            if other is not self and at and now and now - at <= emotions.ANSWER_WITHIN \
                    and (self.name in to or not to and self.scratch.chatting_with == name):
                answered.add(name)
        emotions.feel(self, items, present=present, visitors=visitors,
                      unsaid=next((t for t in held if t), None), answered=answered)

    def _check_held(self):
        """Our line held back a step ago (_talked_over) that is not in the talk now
        (_say_queued dropped it): we are told (_notes) and it is no longer our last line to
        them (emotions._said_last, _said_to). Returns the names it was to.

        Run 28, 11:03 (hakem-kosu28 #8): Maria's "... ölçüm sorumu unutma" and "Ben de
        kurabiye kokusuna geldim" were dropped ("answered afresh", "the talk is over") and
        she went on as if Klaus had heard them."""
        now = self.scratch.curr_time
        watched, queued = getattr(self, "_held_watch", None), getattr(self, "_queued_lines", None)
        if watched and watched[1] == now:
            return []  # (asked twice in a step)
        self._held_watch = (queued, now) if queued else None
        if not watched:
            return []
        (group_id, lines), said_at = watched
        heard = {tuple(e[:2]) for e in self.scratch.chat or [] if len(e) >= 2}
        left = getattr(self, "_left_talk", None)
        if left and left[0] == group_id:
            heard |= set(left[1])  # said as we left (_say_held)
        out = []
        for line in lines:
            if len(line) < 2 or line[0] != self.name or tuple(line[:2]) in heard:
                continue
            to = [n.strip() for n in str(line[2] if len(line) > 2 and line[2] else "").split(",")
                  if n.strip()]
            text = " ".join(str(line[1]).split())
            text = text if len(text) <= 200 else text[:199] + "…"
            who = ", ".join(n.split()[0] for n in to)
            self._notes = (getattr(self, "_notes", None) or []) + [
                f"{who} seni duymadı, araya başkası girdi; şu sözün söylenmedi: \"{text}\""
                if who else f"Şu sözün söylenmedi, araya başkası girdi: \"{text}\""]
            said = emotions._note_said(self)
            times = getattr(self, "_said_times", None) or []
            for name in to:
                times = [(x, n) for x, n in times if not (x == said_at and name in n)]
                before = [x for x, n in times if name in n]
                if said.get(name) == said_at and before:
                    said[name] = max(before)
            self._said_times = times
            if (getattr(self, "_said_to", None) or (None,))[0] == said_at:
                self._said_to = (None, set())  # no answer to anyone (feel_after_talk)
            out += to
        return out

    def _early_ignored(self, items, personas, present=()):
        """`items` without feeling ignored (IGNORED_RE) by someone who has said nothing
        since our last line to them before this step, while it is younger than the silence
        wait (emotions.SILENCE_WAIT_HERE with us, else SILENCE_WAIT). Run 28, 11:03:50: his
        only line after her question was said in the same step as it (hakem-kosu28 #8)."""
        now = self.scratch.curr_time
        if not now:
            return list(items or [])
        kept = []
        for f in items or []:
            target = str(f.get("target") or "") if isinstance(f, dict) else ""
            other = (personas or {}).get(target) if target else None
            ours = [x for x, n in getattr(self, "_said_times", None) or []
                    if target in n and x < now]
            try:
                hurt = float(f.get("valence") or 0) < 0  # not "şakayla geçiştirdi", relieved
            except (TypeError, ValueError):
                hurt = False
            if other is None or not ours or not hurt \
                    or not IGNORED_RE.search(str(f.get("summary") or "")):
                kept.append(f)
                continue
            at = max(ours)
            theirs = (getattr(other, "_said_to", None) or (None, None))[0]
            wait = emotions.SILENCE_WAIT_HERE if target in set(present or ()) \
                else emotions.SILENCE_WAIT
            if (theirs is None or theirs <= at) and now - at < wait:
                emotions._log_dropped(self, f, f"{target.split()[0]} has not spoken since "
                                               f"our line ({at:%H:%M:%S})")
                continue
            kept.append(f)
        return kept

    def _greet_named_on_the_way(self, step_response, nearby_personas, personas, maze):
        """On a walk, someone our caption or our plan slot (under way or due within
        NAMED_AHEAD) names comes into sight and we said nothing: walk over to them, once
        per person and walk (_walk_over_for_line); the first step, or None. Not on a toilet
        trip or asleep, not to someone asleep, in another building or not to be walked in
        on (_may_walk_in).

        Run 23, 17:59: Maria walked to her pub slot "Klaus'la" past Klaus 7 tiles away,
        "Maria has initiative", (continuing), not a word; she waited 20 minutes for him at
        the pub (hakem-kosu23 #5)."""
        s = self.scratch
        desc, address = s.act_description or "", s.act_address or ""
        if (step_response.social and step_response.social.conversation_line) \
                or s.chatting_with or getattr(self, "_approaching", None) or not s.curr_time \
                or maze is None or not hasattr(maze, "address_tiles") or not is_travel(desc) \
                or needs.toilet_trip(desc, address) or needs.is_asleep(s) \
                or self._at_destination(address, maze):
            return None
        greeted = getattr(self, "_greeted_on_way", None) or set()
        self._greeted_on_way = greeted
        for name in sorted({n for n, *_ in nearby_personas or []}):
            other = (personas or {}).get(name)
            # Sight goes through walls: only someone in our building (or out in the
            # street with us), and not walked in on (inceleme-b30 #5)
            if other is None or (name, s.act_start_time) in greeted \
                    or needs.is_asleep(other.scratch) or not self._far_from(name, personas) \
                    or not other.scratch.curr_tile or not s.curr_tile \
                    or self._room(maze, s.curr_tile)[:2] \
                    != self._room(maze, other.scratch.curr_tile)[:2] \
                    or not self._may_walk_in(name, personas):
                continue
            slot = any(p["start"] - NAMED_AHEAD <= s.curr_time
                       for p in planned_with(s, name, s.curr_time))
            if not slot and not re.search(rf"\b{re.escape(_first_name(name))}\b", desc):
                continue
            greeted.add((name, s.act_start_time))
            if not self._may_approach(name, personas):
                continue
            step = self._walk_over_for_line(name, maze, personas)
            if s.planned_path:
                return step
            self._approaching = None
        return None

    def _end_waits_for_present(self):
        """A caption waiting for someone ends once they are here (in our room, or our
        talk partner): it goes back to what we were doing (_without_wait).

        Run 22: Maria's "bilgisayarında oyun oynuyor, Isabella'nın gelmesini bekliyor"
        stayed through Isabella's knock, cookies and "İyi geceler" (20:28-20:31); at 20:41
        she filed "Isabella gelmedi" (hakem-kosu22 #1).

        The end of the wait is stamped (_wait_ended, emotions._came_after_all): someone in
        the room for another reason is no "came after all" (inceleme-b29 #2). A caption
        that was only the wait ("X ile vakit geçiriyor") ends when X leaves the room: it
        outlived Isabella's "İyi geceler" to the end of the slot (inceleme-b29 #4)."""
        s = self.scratch
        here = set(getattr(self, "_in_room", None) or []) | ({s.chatting_with} - {None})
        company = getattr(self, "_company", None)
        if company and company[0] not in here and company[1:] == (
                s.act_description, s.act_start_time) and s.curr_time and s.act_start_time:
            cli.print_info(f"  {self.name} stops '{company[1]}': {company[0]} has left")
            s.act_duration = int((s.curr_time - s.act_start_time).total_seconds() // 60)
            self._ended = s.act_start_time  # over on purpose: no "continuing" brings it back
            self._company = None
        for name in sorted(here):
            first = _first_name(name)
            out = _without_wait(s.act_description or "", first)
            if out and out != s.act_description:
                cli.print_info(f"  {self.name} stops waiting for {name}: they are here")
                if f"{first} ile vakit geçiriyor" in out:
                    self._company = (name, out, s.act_start_time)
                s.act_description = out
                ended = getattr(self, "_wait_ended", None) or {}
                self._wait_ended = {**ended, name: s.curr_time}

    def _say_goodbye(self, step_response, maze, personas, nearby_personas):
        """Only the line of this answer is new: the walk out stays and goes on now.

        A seated action on the goodbye step (or on the step answering the reply to
        it) undid the departure; Maria left the library twice and said the same
        goodbye twice."""
        step_response.continuing = True
        result = self._process_step_response(step_response, maze, personas, nearby_personas)
        s = self.scratch
        if getattr(self, "_farewell_now", False) and s.chatting_with:
            self._leaving_talk = True  # with or without a line, the walk goes on after it
        if hasattr(maze, "address_tiles") and (
                result[0] is None or tuple(result[0]) == tuple(s.curr_tile or ())):
            partner, s.chatting_with = s.chatting_with, None  # not towards them
            try:
                tile = self._resolve_location_to_tile(s.act_address or "", maze, personas)
            finally:
                s.chatting_with = partner
            result = (tile, result[1], result[2])
        if getattr(self, "_leaving_talk", False):
            self._note_departure(maze)
        return result

    def _note_departure(self, maze):
        """The walk out of a talk just set: the next decision keeps its destination."""
        s = self.scratch
        if getattr(self, "_stepping_away", False) or not hasattr(maze, "access_tile") \
                or not s.curr_tile or not s.act_address:
            return
        self._departure = (s.act_address, s.act_start_time, self._room(maze, s.curr_tile),
                           s.curr_time)

    def _kept_departure(self, act_address, toilet, social, maze):
        """The address of a decision right after a goodbye (the departure's action still
        current, still in the room it was said in): where the walk out was going, unless
        the decision goes elsewhere itself, to the toilet or into a new talk.

        Run 17: 18:11 Klaus said "İyi akşamlar" walking home; 18:13 the Lena slot's
        "kafedeki oturma yerinde telefonu alıp ..." turned him round for 17 more minutes.
        The slot's task starts where he was going; the walk keeps its sentence till then
        (_kept_walk)."""
        dep, self._departure = getattr(self, "_departure", None), None
        s = self.scratch
        if not dep or toilet or social.conversation_line or not hasattr(maze, "access_tile"):
            return act_address
        address, started, room, said_at = dep
        if s.act_start_time != started or not s.curr_time or not s.curr_tile \
                or s.curr_time - said_at > DEPARTURE_KEPT \
                or self._room(maze, s.curr_tile) != room or self._leaves_room(act_address, maze):
            return act_address
        return address

    def _kept_toilet_walk(self, action, act_address, social, maze):
        """A walk to the toilet not there yet, re-asked by a line: the walk goes on (its
        sentence and address; `action` is changed in place) under the decision's line or
        its "tuvaletten dönüp". The toilet address, or None (the decision is taken).

        Run 25, 16:48-16:52: Maria's "tuvalete gidiyor" was stopped by Isabella's line;
        "tuvaletten dönüp masasına oturuyor" at bladder 66, and again 17:15-17:19
        (hakem-kosu25 #5). Not a toilet decision itself, a walk that could not get there,
        or with the bladder empty."""
        s = self.scratch
        walk, address = s.act_description or "", s.act_address or ""
        if not address or not hasattr(maze, "access_tile") or not s.curr_tile \
                or not needs.toilet_trip(walk, address) \
                or needs.toilet_trip(action.description, act_address) \
                or not (social.conversation_line or re.search(r"tuvalet|banyo|lavabo",
                                                               action.description or "", re.I)) \
                or getattr(self, "_walk_failed", None) == s.act_start_time \
                or (getattr(s, "needs", None) or {}).get("bladder", 0.0) < 1 or needs._held(s) \
                or self._at_destination(address, maze):
            return None
        cli.print_info(f"  {self.name} keeps walking to the toilet: '{_short_line(walk)}'")
        action.description = walk
        action.emoji = s.act_pronunciatio or action.emoji
        action.event = tuple(s.act_event) if s.act_event and s.act_event[1] else action.event
        return address

    def _kept_walk(self, action, own_address, act_address, toilet, social, maze,
                   nearby_personas=None):
        """A decision asked on the way (its time ran out, a line, someone in sight) that
        stays in the room the walk is leaving keeps the walk: its destination, sentence and
        emoji (`action` is changed in place). Taken as decided: one going elsewhere, to
        the toilet, a relief, sleep, a walk that could not get there (a departure too,
        inceleme-b30 #8), one whose destination is in this room already, one going to
        someone in sight: the walk was stopped for them (inceleme-b30 #3, "Klaus'un
        masasına gidip yanına oturuyor" with Klaus 6 tiles away), one saying it stays
        without a line (STAY_RE), and a line on a walk that stays in the building.
        A line on a walk out of the building is said and the walk goes on, like a toilet
        walk (run 26, 13:24-14:02: each goodbye re-asked Maria's walk to the library and
        she left the cafe three times in 38 minutes, hakem-kosu26 #1).

        Run 23: 10:41:50 Maria's 15-min walk out of the library ran out at (118,23), still
        inside; "kütüphane masasında kitaplarını toplayıp hâlâ oturduğuna kendine kızıyor"
        turned her round, 32 min for a 12-min walk. 17:52:30 Klaus's kept departure walked
        him home 16 min under "kafede masasına dönüp kitabını eline alıyor" (hakem #2)."""
        s = self.scratch
        walk, address = s.act_description or "", s.act_address or ""
        line = bool(social.conversation_line)
        if toilet or not hasattr(maze, "access_tile") \
                or not s.curr_tile or not address or not is_travel(walk) \
                or own_address == address \
                or line and not self._leaves_building(walk, address, maze):
            return act_address
        if getattr(self, "_walk_failed", None) == s.act_start_time \
                or any(_goes_to(n, action.description) or _looks_for(n, action.description)
                       for n, *_ in nearby_personas or []) \
                or not line and STAY_RE.search(action.description or ""):
            return own_address  # not the departure's address either
        departure = act_address == address  # _kept_departure kept the address
        if not departure and (
                self._leaves_room(own_address, maze) or not self._leaves_room(address, maze)
                or self._at_destination(address, maze)
                or needs.is_asleep(s, action.description)
                or any(needs._relieving(n, action.description) for n in needs.RELIEF_WORDS)):
            return act_address
        cli.print_info(f"  {self.name} keeps walking: '{_short_line(walk)}'")
        left = s.act_duration - int((s.curr_time - s.act_start_time).total_seconds() // 60) \
            if s.act_start_time and s.act_duration and s.curr_time else 0
        action.description = walk
        action.emoji = s.act_pronunciatio or action.emoji
        action.event = tuple(s.act_event) if s.act_event and s.act_event[1] else action.event
        action.duration_minutes = max(action.duration_minutes or 0, left)
        return address

    def _leaves_building(self, walk, address, maze) -> bool:
        """A walk (not to the toilet) to another building than the one we stand in."""
        dest = (address or "").split(":")[1:2]
        return bool(dest) and bool(self.scratch.curr_tile) \
            and not needs.toilet_trip(walk, address) \
            and self._room(maze, self.scratch.curr_tile)[1] != dest[0]

    def _said_destination(self, description, act_address, maze):
        """A walk (not to the toilet) whose address is the building we stand in but whose
        words go to another known place ("kafeden çıkıp yurda doğru yürüyor"): that place's
        address (home and one's own room: living_area; else the maze's sector or arena the
        place word names). The first place named in what happens now; else act_address.

        Run 27: 13:40:10, 13:51:10 and 14:09:00 Maria's walks "yurda" carried "Hobbs
        Cafe:cafe:cafe customer seating", arrived where she stood and were re-asked within a
        minute: four exits in 69 minutes (hakem-kosu27 #1)."""
        s = self.scratch
        keys = getattr(maze, "address_tiles", None)
        if not isinstance(keys, dict) or not s.curr_tile or not is_travel(description) \
                or needs.toilet_trip(description, act_address) \
                or self._leaves_building(description, act_address, maze):
            return act_address
        world, here = self._room(maze, s.curr_tile)[:2]
        if not here:
            return act_address
        now = needs._now_part(description)
        home = s.living_area or ""
        named = [(m.start(), home) for m in HOME_TO_RE.finditer(now)
                 if not _OWNER_BEFORE_RE.search(now[:m.start()])]
        if re.search(r"\bdorm\b", home, re.I):
            named += [(m.start(), home) for m in DORM_TO_RE.finditer(now)]
        home_sector = home.split(":")[1:2]
        for at, sector in _places_in(now, walking=True):
            # The town's own words ("fırına", "kıraathaneye"); one's own home is the room
            address = home if home_sector == [sector] else f"{world}:{sector}"
            if address in keys:
                named.append((at, address))
        for word_re, name_re in PLACE_TO:
            for m in word_re.finditer(now):
                places = [k.split(":") for k in keys if k.startswith(f"{world}:")]
                found = next((":".join(p) for depth in (1, 2) for p in sorted(places)
                              if len(p) == depth + 1 and re.search(name_re, p[depth], re.I)),
                             None)
                if found:
                    named.append((m.start(), found))
        named = [(at, address) for at, address in named if not self._others_walk(now, at)]
        for _, address in sorted(named, key=lambda x: x[0]):  # one's home first
            sector = address.split(":")[1:2]
            if sector and sector[0] != here:
                cli.print_info(f"  {self.name} walks where the words go: {address}")
                return address
        return act_address

    def _others_walk(self, text, at) -> bool:
        """The place word at `at` in `text` is someone else's walk (_WITH_AFTER_RE,
        _WALK_NOUN_RE): a townsperson's bare name before it in its clause, or their name's
        genitive before it with the walk made a noun after it."""
        clause = re.split(r"[,;]", text[:at])[-1]
        names = [n.split()[0] for n in _town if n != self.name and n.split()]
        for name in names:
            for m in re.finditer(rf"\b{re.escape(name)}\b", clause):
                rest = clause[m.end():]
                if not rest.startswith(("'", "’")) and not _WITH_AFTER_RE.match(rest):
                    return True
            if re.search(rf"\b{re.escape(name)}['’]n?[ıiuü]n\s+$", clause) \
                    and _WALK_NOUN_RE.match(re.sub(r"^\S+", "", text[at:])):
                return True
        return False

    def _unstick_path(self, maze, personas):
        """A planned path that has not moved for PATH_STUCK_STEPS steps: plan it again
        from here, or drop it (then needs and meals count on site, _walk_is_over)."""
        s = self.scratch
        tile = tuple(s.curr_tile) if s.curr_tile else None
        last, still = getattr(self, "_path_still", (None, 0))
        if not getattr(s, "planned_path", None):
            self._path_still = (tile, 0)
            return
        still = still + 1 if last == tile else 0
        self._path_still = (tile, still)
        if still < PATH_STUCK_STEPS:
            return
        self._path_still = (tile, 0)
        s.planned_path, s.act_path_set = [], False
        if maze is None or not hasattr(maze, "address_tiles") or s.chatting_with \
                or getattr(self, "_approaching", None) or not s.act_address:
            return  # a walk up to someone ends (_approach_is_over), a talk holds us
        self._resolve_location_to_tile(s.act_address, maze, personas or {})  # keeps its 1st tile

    def _walking_label(self, result, curr_tile, maze):
        """(next_tile, emoji, description) with the walk itself as the description.

        On the way, the activity at the destination was published: Klaus
        walked the street labelled "kütüphanedeki masada okuyor" for 31 steps.
        """
        if len(result) != 3 or getattr(self, "_fleeing", None):
            return result  # (a run out of danger keeps its own words)
        next_tile, emoji, description = result
        moving = bool(self.scratch.planned_path) or (
            next_tile is not None and tuple(next_tile) != tuple(curr_tile))
        if not moving or " @ " not in (description or ""):
            return result
        act, address = description.split(" @ ", 1)
        if is_travel(act):
            return result
        up = getattr(self, "_walking_up", None)
        target = getattr(self, "_approaching", None) or (
            up if up and up == self.scratch.chatting_with else None)
        # Labelled by where the path goes: walking out of the room, Klaus was
        # "Maria'nın yanına yürüyor" because she was still his chat partner
        path = self.scratch.planned_path
        end = tuple(path[-1]) if path else tuple(next_tile) if next_tile is not None else None
        to_person = getattr(self, "_walk_to_person", None)
        if target and to_person and to_person != (target, end):
            target = None
        if target:
            label = f"{_genitive(target.split()[0])} yanına yürüyor"
        else:
            parts = address.split(":")
            here = self._room(maze, curr_tile)[1] if hasattr(maze, "access_tile") else ""
            place = parts[1] if len(parts) > 1 and parts[1] != here else (
                parts[2] if len(parts) > 2 and parts[2] else "")
            if not place:
                return result
            label = f"{_dative(place)} yürüyor"
        return (next_tile, emoji, f"{label} @ {address}")

    # =========================================================================
    # SKIP LOGIC
    # =========================================================================

    def _should_skip_llm_call(
        self, new_day, perceptions, nearby_personas, maze, personas
    ):
        """
        Determine if we can skip the LLM call this step.

        Priority order:
        1. New day always needs planning
        2. If walking, continue walking (unless persona nearby)
        3. If action still in progress, continue it (unless persona nearby)
        4. Nearby personas interrupt to allow social interaction
        5. Otherwise, need new decision

        Returns:
            tuple or None: If skipping, return (next_tile, emoji, description).
                          If not skipping, return None.
        """
        # Stopped mid-walk by someone new or by a line, the prompt says "keep
        # walking" by default; an urgent need or a visitor's message is no such stop
        self._was_walking = False

        # Never skip on new day - need fresh planning
        if new_day:
            self._fleeing = None  # a new day's plan is asked first
            return None

        run = self._flee_step()  # danger: the run out of the building is not interrupted
        if run:
            return run

        # A body need just turned critical - let the LLM react to it
        needs.update(self.scratch)
        money.update(self.scratch)
        present = {name for name, *_ in nearby_personas or []}
        urgent = needs.urgent(self.scratch)  # (true once: asked once per critical need)
        due = getattr(self.scratch, "town_due", None)
        due = bool(due and self.scratch.curr_time and due <= self.scratch.curr_time)
        # An awake resident with a shown thing waiting asks the model (a sleeper is not woken:
        # the queue waits). Not one-shot: the queue leaves once the step call came back; after
        # SIGHT_TRIES failed calls it stops asking alone and rides on the next ordinary step.
        sight = bool(sight_waiting(self.scratch) and not needs.is_asleep(self.scratch))
        if not urgent and not due and not sight and not self.scratch.player_inbox and self._night_goes_on():
            # The night sleeps on: only a critical need or a visitor's message asks
            # (hakem-kosu25 #2, inceleme-b31 #6)
            return self._continue_current_action(
                self.scratch.act_pronunciatio or "😴", self.scratch.act_description or "",
                self.scratch.act_address or "")
        if (urgent or emotions.new_urges(self, present=present)
                or self.scratch.player_inbox or money.stream_event_due(self.scratch) or due
                or sight):
            if due:
                self.scratch.town_due = None  # one-shot: this step asks the model
            if getattr(self.scratch, "exhausted_at", None) == self.scratch.curr_time:
                self._notes = (getattr(self, "_notes", None) or []) + [
                    needs.bed_line(self.scratch)]
            if getattr(self.scratch, "breakfast_asked", None) == self.scratch.curr_time:
                self._notes = (getattr(self, "_notes", None) or []) + [
                    needs.breakfast_line(self.scratch)]
            self.scratch.planned_path = []
            self.scratch.act_path_set = False
            return None

        if self._approach_is_over(personas, nearby_personas, maze):
            return None

        if self._appointment_wake():
            return None

        if getattr(self, "_farewell_now", False):
            return None  # leaving a talk: one step to say goodbye (_process_step_response)

        if getattr(self, "_nudge_talk", False):
            # Sitting with someone in silence: say something or get up (once)
            self._nudge_talk = False
            return None

        # Get current action info
        curr_action = self.scratch.act_description or ""
        curr_emoji = self.scratch.act_pronunciatio or "💭"
        curr_address = self.scratch.act_address or ""

        step = self._walk_to_unserved_guest(maze, personas)
        if step is True:
            return None  # next to the guest: the owner is asked where she stands
        if step is not None:
            return (step, curr_emoji, f"{curr_action} @ {curr_address}")

        # === WALKING ===
        # If we have a planned path, continue walking unless:
        # 1. Someone new enters our field of view (potential social interaction)
        # 2. Someone talks to us (dialogue we should respond to)
        if self.scratch.act_path_set and self.scratch.planned_path:
            # Check if anyone nearby has said something we should respond to
            if self._has_unheard_dialogue(nearby_personas, personas):
                self._was_walking = True
                # Clear the old path so LLM's new decision can set a new destination
                # (a walk up to the one we are talking to goes on while we answer)
                # (a line to us from a talk we left does not stop the walk either)
                # ... and a walk to the toilet goes on under a line (run 25, 16:48:40
                # Maria stood 4 min a tile from her table, hakem-kosu25 #5)
                up = getattr(self, "_walking_up", None)
                if (not up or up != self.scratch.chatting_with) \
                        and not getattr(self, "_unheard_left", False) \
                        and not needs.toilet_trip(curr_action, curr_address):
                    self.scratch.planned_path = []
                    self.scratch.act_path_set = False
                return None
            if self._hearing_out():
                # A line to us is still being said: stand and hear it out, the walk waits
                return (self.scratch.curr_tile, curr_emoji, f"{curr_action} @ {curr_address}")

            # Check if there's a NEW person nearby we haven't acknowledged
            # This allows the LLM to decide whether to greet them or keep walking.
            # Someone already met today doing the same thing is no reason to stop:
            # Klaus turned back twice passing Maria's open door.
            if nearby_personas:
                current_nearby = _seen_activity(nearby_personas)
                new_people = {
                    (name, act) for name, act in current_nearby - self._acknowledged_nearby
                    if not self._met_today(name, act)
                }
                # The one we have an appointment with is no one to walk past (17:06)
                # ... nor the one a plan slot of ours names and nobody asked (17:59)
                if new_people or self._appointment_passing_by(nearby_personas) \
                        or self._unasked_passing_by(nearby_personas):
                    # New person detected - stop and let LLM decide
                    self._was_walking = True
                    self.scratch.planned_path = []
                    self.scratch.act_path_set = False
                    return None

            next_tile = self.scratch.planned_path[0]
            self.scratch.planned_path = self.scratch.planned_path[1:]
            return (next_tile, curr_emoji, f"{curr_action} @ {curr_address}")

        # === ARRIVED FOR A NEED ===
        # "tuvalete gidip ihtiyacını gideriyor": at the door the walk becomes the relief
        if self._hold_relief_on_arrival(maze):
            return self._continue_current_action(
                self.scratch.act_pronunciatio or curr_emoji, self.scratch.act_description,
                curr_address)
        # In the toilet nobody new is a reason to decide again; only being spoken to is
        if needs._held(self.scratch) == "bladder" and not self.scratch.planned_path \
                and not self._has_unheard_dialogue(nearby_personas, personas):
            return self._continue_current_action(curr_emoji, curr_action, curr_address)

        # === ACTION IN PROGRESS (including sleep) ===
        # If current action duration hasn't elapsed, continue it
        # Only interrupt for NEW nearby activity (not already acknowledged)
        if self._action_still_in_progress():
            if nearby_personas:
                # Check if there's any NEW activity we haven't seen yet
                current_nearby = _seen_activity(nearby_personas)
                new_activity = current_nearby - self._acknowledged_nearby

                if new_activity:
                    # New activity detected - call LLM to decide response
                    # (After LLM call, we'll update _acknowledged_nearby)
                    return None

                # Check if anyone nearby has said something we should respond to
                # This ensures conversations continue naturally
                if self._has_unheard_dialogue(nearby_personas, personas):
                    return None

                if self._guest_unattended(maze, personas, nearby_personas):
                    return None

                # All nearby activity already acknowledged - continue current action

            # Check if we were interrupted mid-journey (path was cleared during conversation)
            # If so, recalculate path to resume walking to destination
            if self._should_resume_walking(maze):
                result = self._resume_path_to_destination(
                    maze, personas, curr_emoji, curr_action, curr_address
                )
                if self.scratch.planned_path:
                    return result

            step = self._visit_on_arrival(maze, personas)
            if step is not None:
                return (step, curr_emoji, f"{curr_action} @ {curr_address}")

            if self._walk_is_over(maze) or self._waited_long():
                return None

            return self._continue_current_action(curr_emoji, curr_action, curr_address)

        # === NEARBY PERSONAS ===
        # If someone is nearby and we have no current action, consider interaction
        # (This is now only reached if action is NOT in progress)

        # A toilet detour done: back on the walk it interrupted
        step = self._resume_trip(maze, personas)
        if step is not None:
            return step

        # Need to make a new decision
        return None

    def _guest_unattended(self, maze, personas, nearby_personas) -> bool:
        """At your own place, someone is in the room and nobody is talking: look up.

        Once Isabella had seen Klaus eating at a table she was never asked
        again; she stood at the counter for half an hour without a word.
        At most once per OWNER_LOOKS_UP, and never while anyone talks.
        """
        s = self.scratch
        owns = (getattr(s, "job", None) or {}).get("owns") or []
        if s.chatting_with or not owns or not s.curr_time or not s.curr_tile:
            return False
        room = self._room(maze, s.curr_tile)
        if room[1] not in owns:
            return False
        guests = sorted(
            name for name, *_ in nearby_personas
            if name in personas and personas[name].scratch.curr_tile
            and not personas[name].scratch.chatting_with
            and not needs.is_asleep(personas[name].scratch)
            and self._room(maze, personas[name].scratch.curr_tile) == room
        )
        if not guests:
            return False
        last = getattr(self, "_last_prompt_at", None)
        if last and s.curr_time - last < OWNER_LOOKS_UP:
            return False
        notes = getattr(self, "_notes", None) or []
        verb = "is" if len(guests) == 1 else "are"
        notes.append(f"{' and '.join(guests)} {verb} still here in {room[2] or room[1]}, "
                     f"and nobody is talking.")
        self._notes = notes
        return True

    def _walk_to_unserved_guest(self, maze, personas):
        """An owner walks over to a guest left unserved SERVE_WALK_UP minutes; first step.
        True when already next to them: the LLM is asked now (_arrival_context).

        Maria sat 27 minutes at a table before her order was taken. Once per
        guest and visit; arriving next to them asks the LLM (_approach_is_over).
        """
        s = self.scratch
        if s.chatting_with or s.planned_path or getattr(self, "_approaching", None) \
                or not s.curr_time or not (getattr(s, "job", None) or {}).get("owns") \
                or needs._held(s):
            return None  # a relief hold (lunch, the toilet) is not cut short for a guest
        walked = getattr(self, "_guest_walks", set())
        self._guest_walks = walked
        in_room = set(getattr(self, "_in_room", None) or [])
        for guest, since in money.unserved(s):
            if guest not in in_room or guest not in (personas or {}) or (guest, since) in walked \
                    or s.curr_time - since < datetime.timedelta(minutes=money.SERVE_WALK_UP):
                continue
            walked.add((guest, since))
            if not self._far_from(guest, personas):
                # Next to them already: asked now with the open order, no walk (B33a: the
                # owner within WALK_UP_RANGE was never asked)
                asked = ordered_at(s, guest)
                self._arrival_context = (
                    f"{_first_name(guest)} hemen yanında; "
                    + (f"{asked}, ona henüz servis etmedin." if asked
                       else "ona henüz servis etmedin, siparişini sor."))
                return True
            step = self._approach(guest, maze, personas)
            if s.planned_path:
                return step
            self._approaching = None
        return None

    def _hearing_out(self) -> bool:
        """Hushed while a line said to us is still being said (ReverieServer._give_the_floor,
        LINE_TIME) and not yet asked about: a walker stops for it.

        Run 22, 19:23:40: Klaus walked on to the kitchen under Maria's line, was out of
        earshot the next step, the talk was dropped and he answered from his desk 33
        minutes later (hakem-kosu22 #2). Walking up to the speaker goes on."""
        s = self.scratch
        if not getattr(self, "_hushed", False) or not s.chatting_with or not s.chat:
            return False
        last = s.chat[-1]
        if not isinstance(last, (list, tuple)) or len(last) < 3 or last[0] == self.name \
                or self.name not in str(last[2] or ""):
            return False
        if tuple(last[:2]) == getattr(self, "_prompted_for", None):
            return False
        return last[0] not in (getattr(self, "_walking_up", None),
                               getattr(self, "_approaching", None))

    def _visit_on_arrival(self, maze, personas):
        """At the end of a trip whose purpose is people, the walk goes on to the nearest
        awake one in the building (the ones it names first); the first step, or None.
        Once per action; not on one's own toilet or bed trip, not to someone in the toilet,
        late or in bed unless they invited us (_may_walk_in). Named with "X'in yanında" or
        a wait for X too (_keeps_company, hakem-kosu24 #2).

        Run 22, 15:00-15:17: Isabella went to the dorm "partiyi duyurmak amacıyla", sat at
        the common room table "kimse gelir mi diye" with Maria streaming three doors away
        (hakem-kosu22 #5). The trip's address becomes their room: arrived there, the walk
        back to the common room table is no destination left to resume."""
        s = self.scratch
        desc = s.act_description or ""
        if s.planned_path or s.chatting_with or getattr(self, "_approaching", None) \
                or maze is None or not hasattr(maze, "address_tiles") or not s.curr_tile \
                or not is_travel(desc) or getattr(self, "_visit_for", None) == s.act_start_time \
                or needs.toilet_trip(desc, s.act_address or "") or needs.is_asleep(s, desc) \
                or not self._at_destination(s.act_address or "", maze):
            return None
        here = [n for n in getattr(self, "_in_building", None) or [] if n in (personas or {})]
        named = [n for n in here if re.search(rf"\b{re.escape(_first_name(n))}['’]", desc)
                 and (_looks_for(n, desc) or VISIT_PURPOSE_RE.search(desc)
                      or _keeps_company(n, desc))]
        people = PEOPLE_PURPOSE_RE.search(desc) and not POSTING_RE.search(desc)
        targets = [n for n in named or (here if people else [])
                   if self._far_from(n, personas) and self._may_walk_in(n, personas)]
        if not targets:
            return None
        self._visit_for = s.act_start_time
        me = s.curr_tile

        def gap(name):
            t = personas[name].scratch.curr_tile
            return max(abs(me[0] - t[0]), abs(me[1] - t[1]))

        target = self._may_approach(min(targets, key=gap), personas)
        if not target:
            return None
        step = self._approach(target, maze, personas)
        if not s.planned_path:
            self._approaching = None
            return None
        room = self._room(maze, personas[target].scratch.curr_tile)
        if room[2]:
            s.act_address = ":".join(room)
        self._walk_over_for = s.act_start_time  # the arrival is next to them
        return step

    def _may_walk_in(self, name, personas) -> bool:
        """`name` may be walked up to where they are: not in the toilet, and neither late
        (from VISIT_UNTIL, before EARLY_MORNING_HOUR) nor in bed unless they invited us
        today (run 24, 21:40: Klaus invited to Maria's room, hakem-kosu24 #2)."""
        other = (personas or {}).get(name)
        s = self.scratch
        if other is None or self._toilet_note(name, personas, note=False):
            return False
        inv = (getattr(s, "invited_by", None) or {}).get(name)
        if inv and s.curr_time and inv["at"].date() == s.curr_time.date() \
                and not DECLINE_RE.search(inv.get("reply") or ""):
            return True
        late = s.curr_time and (s.curr_time.time() >= VISIT_UNTIL
                                or s.curr_time.hour < needs.EARLY_MORNING_HOUR)
        return not late and not self._in_bed(other.scratch)

    @staticmethod
    def _bed_address(s) -> str:
        """The bed of one's own room (the town's object name, else "bed"); with no home
        the address of the current action."""
        if not s.living_area:
            return s.act_address or ""
        return f"{s.living_area}:{town_places.active().bed_object() or 'bed'}"

    @staticmethod
    def _in_bed(scratch) -> bool:
        """In bed (the bed object, or a bed in the caption), or in their bedroom in their
        sleep hours: nobody to walk in on."""
        address = scratch.act_address or ""
        if _on_object(address, "bed") or needs.IN_BED_RE.search(scratch.act_description or ""):
            return True
        bedroom = _arena_flag(address, "bedroom")
        if bedroom is None:
            arena = (address.split(":") + ["", "", ""])[2].lower()
            bedroom = "'s room" in arena or "bedroom" in arena
        return bedroom and needs.in_sleep_hours(scratch)

    def _keep_going(self, action):
        """A "continuing" answer when the action's time is up: CONTINUE_MIN..CONTINUE_MAX more.
        Not an action ended on purpose (the company left, the talk that was the action ended)."""
        s = self.scratch
        if not s.act_start_time or not s.curr_time or self._action_still_in_progress() \
                or getattr(self, "_ended", None) == s.act_start_time:
            return
        asked = getattr(action, "duration_minutes", 0) or 0
        elapsed = int((s.curr_time - s.act_start_time).total_seconds() // 60)
        s.act_duration = elapsed + max(CONTINUE_MIN, min(int(asked), CONTINUE_MAX))

    def _action_still_in_progress(self) -> bool:
        """Check if current action duration hasn't elapsed."""
        if not self.scratch.act_start_time or not self.scratch.act_duration:
            return False

        elapsed = (
            self.scratch.curr_time - self.scratch.act_start_time
        ).total_seconds() / 60
        return elapsed < self.scratch.act_duration

    def _walk_is_over(self, maze=None) -> bool:
        """True once per walking action, when its walk has ended.

        The LLM often makes the walk itself the action ("Hobbs Cafe'ye
        yürüyor", 15 min) and arrives within a minute; without this the
        persona stood at the destination "walking" until the 15 min ran out.
        An empty path can also mean there was no way there: then say so.
        """
        s = self.scratch
        if s.planned_path or s.chatting_with:
            return False
        if not is_travel(s.act_description or ""):
            return False
        if getattr(self, "_walk_over_for", None) == s.act_start_time:
            return False  # already asked once; the LLM chose to continue
        asked = getattr(self, "_walk_over_asked", None)
        if asked and asked[:2] == (s.act_description, s.act_address) and s.act_start_time \
                and datetime.timedelta(0) <= s.act_start_time - asked[2] <= ARRIVAL_ECHO:
            # Asked on arrival, the model wrote the same walk again: that is its "continue",
            # not a new walk to ask about at the next step (run n6: three calls a step apart)
            self._walk_over_for = s.act_start_time
            return False
        self._walk_over_for = s.act_start_time
        self._walk_over_asked = (s.act_description, s.act_address, s.curr_time)
        if maze is None or self._at_destination(s.act_address or "", maze):
            self._arrival_context = (
                "You have arrived; your walk is over. Decide what you do here now "
                "with a new action instead of continuing to walk."
            )
        else:
            self._walk_failed = s.act_start_time  # what is decided here stays (_kept_walk)
            self._arrival_context = (
                "You could not get where you were walking to; you are still where "
                "you are now. Decide what you do instead with a new action."
            )
        return True

    def _arrived_doing(self, result):
        """After "you have arrived", "(no action)" or continuing: do what the walk was for.

        Maria sat 18 minutes in the cafe under "Hobbs Cafe'ye gidip... yiyor" and
        was never a guest: the walk label stayed, she was never on site.
        """
        s = self.scratch
        later = needs.after_walk(s.act_description)
        if not later and is_travel(s.act_description or "") \
                and EXIT_RE.search(s.act_description or "") and s.act_start_time and s.curr_time:
            # A way out with nothing after it is over soon: "tuvaletten çıkıp tezgah
            # arkasına dönüyor" lasted 18 min after arriving (run 24, hakem-kosu24 #6)
            elapsed = int((s.curr_time - s.act_start_time).total_seconds() // 60)
            s.act_duration = min(s.act_duration or 0, elapsed + EXIT_DONE_MIN)
        if not later or not is_travel(s.act_description or ""):
            return result
        s.act_description = later
        s.on_site = True
        tile = result[0] if result and result[0] is not None else s.curr_tile
        return (tile, s.act_pronunciatio or "💭", f"{later} @ {s.act_address or ''}")

    def _wake_hour(self) -> int:
        """Today's planned wake_up_hour, else temperament's sleep_hours end, else the
        lifestyle's "awakes up around 9am", else DEFAULT_WAKE_HOUR. Bootstrap scratch has
        a null wake_up_hour: 0 put a 01:30 bed's end at the next midnight (inceleme-b31 #5)."""
        s = self.scratch
        hour = getattr(s, "wake_up_hour", None)
        if isinstance(hour, int) and not isinstance(hour, bool) and 0 <= hour <= 23:
            return hour
        hours = (getattr(s, "temperament", None) or {}).get("sleep_hours")
        if hours and len(hours) == 2:
            return int(hours[1]) % 24
        m = WAKE_HOUR_RE.search(getattr(s, "lifestyle", None) or "")
        if m:
            hour = int(m.group(1)) % 12
            return hour + 12 if (m.group(2) or "am").lower() == "pm" else hour
        return DEFAULT_WAKE_HOUR

    def _wake_time(self):
        """The next wake-up hour from now (tomorrow's once it has passed today)."""
        s = self.scratch
        wake = s.curr_time.replace(hour=self._wake_hour(), minute=0, second=0, microsecond=0)
        return wake if wake > s.curr_time else wake + datetime.timedelta(days=1)

    def _entries(self):
        """persona.diary_entries (a persona built without __init__ starts an empty diary)."""
        return self.__dict__.setdefault("diary_entries", [])

    def _store_diary(self, night, text, notes=(), verdicts=None, doubted=()):
        """Put the night's entry in the diary and save it; the entry is no longer owed.
        notes/verdicts (persona/reflect.py) become memory only for a night with no entry yet."""
        when = self.scratch.curr_time
        first = diary.entry_for(self._entries(), night) is None
        diary.add(self._entries(), night, when, text)
        # An entry written after midnight is already "yesterday's" (the midnight refresh
        # ran before it existed)
        self.scratch.diary_yesterday = diary.yesterday_text(self._entries(), when)
        self.scratch.diary_pending = None
        if first and (notes or verdicts):
            self._reflect_night(notes, verdicts or {}, list(doubted))

    def _known_names(self):
        """Full names of the people this resident knows of: limbic relationships and the
        subjects and sources of their memories (the roster is not in reach of a persona)."""
        names = set()
        try:
            names.update(emotions.mind(self).state.relationships)
        except Exception:
            pass
        for n in recall.all_nodes(self):
            names.update(x for x in (getattr(n, "subject", None), getattr(n, "source", None))
                         if isinstance(x, str) and x)
        return sorted(names - {self.scratch.name, getattr(self, "name", None)} - {None})

    def _reflect_night(self, notes, verdicts, doubted):
        """The night's notes become thought nodes (poignancy 8, found again by the names they
        mention); each verdict on a numbered doubt moves that node's certainty and is kept as
        a thought saying why. A number that names no doubt is ignored."""
        a_mem = getattr(self, "a_mem", None)
        if a_mem is None:
            return
        now = self.scratch.curr_time
        expires = now + datetime.timedelta(days=belief.HEARD_KEEP_DAYS)
        names = self._known_names()

        def keys(text, *extra):
            found = belief.mentions(text, names)
            return ({n.lower() for n in found} | {n.split()[0].lower() for n in found}
                    | {e.lower() for e in extra if e}
                    | {e.split()[0].lower() for e in extra if e and e.split()})

        me = self.scratch.name
        for text, sure in notes:
            text = belief._cut(text)
            if character.breaks(text):
                continue  # a note in assistant mode is not what this person learned
            a_mem.add_thought(
                created=now, expiration=expires, s=me, p="çıkardı", o="gün",
                description=text, keywords=keys(text), poignancy=reflect.NOTE_POIGNANCY,
                embedding_key=text, filling=[], source=None,
                certainty=reflect.SURE if sure and not reflect.rests_on_hearsay(
                    text, me, doubted) else reflect.UNSURE)
        for number, (verdict, reason) in sorted(verdicts.items()):
            if not 1 <= number <= len(doubted):
                continue
            node = doubted[number - 1]
            node.certainty = reflect.reweigh(node.certainty, verdict)
            said = {"dogru": "doğru görünüyor", "yanlis": "yanlış görünüyor",
                    "bilemiyorum": "bilemiyorsun"}[verdict]
            who = belief.label(node.source, 1.0).split(",")[0]
            reason = belief._cut(reason) if reason else ""
            text = (f"{who}; bugün yaşadıklarına bakıp tarttın: {said}"
                    + (f" — {reason}" if reason else ""))
            a_mem.add_thought(
                created=now, expiration=expires, s=self.scratch.name, p="tarttı", o="duyum",
                description=text, keywords=keys(node.description, str(node.source),
                                                getattr(node, "subject", "")),
                poignancy=6, embedding_key=text, filling=[])

    async def _write_diary(self, bedtime=True):
        """Tonight's diary entry, asked when the night's sleep begins (before the dream and
        any compaction) through the client's plain-text call. scratch.diary_pending
        {night, tries} is owed until a usable answer (or, after MAX_TRIES, the code-built
        line) is stored: a failed call is asked again on a later step. Once a night."""
        s = self.scratch
        if not s.curr_time:
            return
        night = diary.night_key(s.curr_time)
        owed = getattr(s, "diary_pending", None)
        if isinstance(owed, dict) and owed.get("night") != night:
            # A night that never got its entry (the model stayed down): no day is missing
            self._store_diary(owed.get("night"), diary.FALLBACK)
            owed = None
        if not bedtime and not owed:
            return  # a retry past the night asks nothing
        if diary.entry_for(self._entries(), night):
            s.diary_pending = None
            return
        if not isinstance(owed, dict):
            owed = s.diary_pending = {"night": night, "tries": 0}
        owed["tries"] = owed.get("tries", 0) + 1  # counted first: a raise is a try
        text, notes, verdicts, doubted, carry = None, [], {}, [], None
        try:
            doubted = diary.doubts(self)
            prompt = diary.build_diary_prompt(self, doubted)
            raw, _ = await self.unified_client._send_prompt(prompt, kind="diary")
            if not getattr(self.unified_client, "last_error", None):
                body, notes, verdicts = reflect.split(raw)
                carry = reflect.carry(raw)
                text = diary.usable(body, prompt)
        except BudgetExceeded:
            raise
        except Exception:
            text = None
        if text is None:
            notes, verdicts = [], {}
        if text is None and owed["tries"] >= diary.MAX_TRIES:
            text = diary.FALLBACK
        if text is not None:
            self._store_diary(night, text, notes, verdicts, doubted)
            if carry:  # the feeling the night hands on (heart.tick files it in the morning)
                s.night_feeling = {"night": night, "text": carry[0], "valence": carry[1]}

    def _sleep_the_night(self):
        """The night just begun (dreamt) lasts to the wake-up hour, not the model's minute:
        run 25, Isabella's 21:47 "yatağa uzanıp uyumaya çalışıyor" ran out at 22:47 and the
        fresh session got up to write the party list (hakem-kosu25 #2). Only a night begun
        late or in the sleep hours: an 18:12 bed from a squeezed plan is not stretched."""
        s = self.scratch
        if not s.curr_time or not s.act_start_time or not needs.is_asleep(s) \
                or not (needs._late(s) or needs.in_sleep_hours(s)):
            return
        night = min(self._wake_time() - s.act_start_time, NIGHT_MAX)
        minutes = -int(-night.total_seconds() // 60)  # ceil
        s.act_duration = max(s.act_duration or 0, minutes)
        self._night_from = s.act_start_time

    def _night_goes_on(self) -> bool:
        """Asleep in the night (_sleep_the_night, _sleep_till_wake_up) and not yet at its
        end: nothing but a critical need asks again."""
        s = self.scratch
        return bool(getattr(self, "_night_from", None)) and self._night_from == s.act_start_time \
            and not s.planned_path and not is_travel(s.act_description or "") \
            and needs.is_asleep(s) and self._action_still_in_progress()

    def _sleep_till_wake_up(self, maze, personas):
        """A new day in the sleep hours, before the wake-up hour: sleep on, unasked.

        At 05:00 everyone was asked for an action; Klaus (fatigue 10) chose
        "uykusu kaçmış" and was up from 05:00. Not when a need is critical, and
        not for someone who is awake at midnight.
        """
        s = self.scratch
        now = s.curr_time
        wake = now.replace(hour=self._wake_hour(), minute=0, second=0, microsecond=0)
        if wake <= now or not needs.in_sleep_hours(s) or s.player_inbox:
            return None  # (a visitor's message is answered: inceleme-b31 #6)
        if s.act_description and not needs.is_asleep(s):
            return None
        needs.update(s)
        # A full bladder alone is no reason to ask at 05:00 (rises slowly asleep)
        if any(level >= needs.CRITICAL for need, level in (s.needs or {}).items()
               if need != "bladder"):
            return None
        address = s.act_address if s.act_description and s.act_address else \
            self._bed_address(s)
        description = "yatakta uyuyor"
        s.add_new_action(
            action_address=address,
            action_duration=int((wake - now).total_seconds() // 60),
            action_description=description,
            action_pronunciatio="😴",
            action_event=(self.name, "is", "sleeping"),
            chatting_with=None,
            chat=None,
            chatting_with_buffer=None,
            chatting_end_time=None,
            act_obj_description=None,
            act_obj_pronunciatio=None,
            act_obj_event=(None, None, None),
        )
        tile = self._resolve_location_to_tile(address, maze, personas) if address else None
        return (tile or s.curr_tile, "😴", f"{description} @ {address}")

    def _hold_relief_on_arrival(self, maze=None) -> bool:
        """At the end of a walk that names a relief, do it there without asking.

        "tuvalete gidip ihtiyacını gideriyor" was asked "decide what you do
        here" at the toilet door and went to dinner; the bladder never emptied.
        The action becomes the clause after the walk. The toilet and a meal
        last as long as the need takes to go (needs.RELIEF), never longer than
        the action itself; then the persona decides again. Sleep keeps the
        length the persona gave it: a 15-min nap became 210 min, and a night's
        sleep ended at 04:20 once fatigue was gone.
        """
        s = self.scratch
        # An open talk does not keep the bladder full: Klaus sat 36 min at 85-91
        # five tiles from the toilet while the talk held him.
        if s.planned_path:
            return False
        if not is_travel(s.act_description or ""):
            return self._hold_in_toilet(maze)
        found = needs.relief_after_walk(s.act_description)
        if not found and _on_object(s.act_address, "toilet"):
            # "Yurttaki erkek banyosuna gidiyor" names no later clause; the place does
            found = ("bladder", needs.TOILET_ACTION)
        if not found:
            return False
        if maze is not None and not self._at_destination(s.act_address or "", maze):
            return False
        need, clause = found
        if need not in ("bladder", "hunger"):
            s.act_description = clause
            return True
        level = (getattr(s, "needs", None) or {}).get(need, 0.0)
        if need == "hunger":  # a snack only takes the edge off (needs.HUNGER_CAP)
            level = min(level, needs.HUNGER_CAP.get(needs.hunger_kind(clause), level))
        # As long as the need takes to go, not the walk's act_duration: Maria's
        # toilet was cut to 2 minutes by the next action
        minutes = max(1, -int(-level // needs.RELIEF[need]))  # ceil
        s.act_description = clause
        s.act_start_time = s.curr_time
        s.act_duration = minutes
        s.relief_hold = (need, s.curr_time + datetime.timedelta(minutes=minutes), clause,
                         s.act_address)
        return True

    def _hold_in_toilet(self, maze) -> bool:
        """In the toilet's room with a toilet action: hold until the bladder is empty.

        "Hobbs Cafe'nin tuvaletine girip ihtiyacını gideriyor" is no walk, so it had
        no hold: the next call cut it after 2 minutes and one trip took three toilet
        actions (run 13). A hold already running is kept, not restarted.
        """
        s = self.scratch
        address = s.act_address or ""
        level = (getattr(s, "needs", None) or {}).get("bladder", 0.0)
        if maze is None or not s.curr_tile or not _on_object(address, "toilet") \
                or needs._held(s) or level < 1:
            return False
        act = (s.act_description or "").lower()
        if needs.NOT_TOILET_RE.search(act) and not needs.TOILET_RE.search(act):
            return False  # "tuvaletten çıkıp masasına dönüyor"
        if list(self._room(maze, s.curr_tile)) != address.split(":")[:3]:
            return False
        minutes = max(1, -int(-level // needs.RELIEF["bladder"]))  # ceil
        s.act_start_time = s.curr_time
        s.act_duration = minutes
        s.relief_hold = ("bladder", s.curr_time + datetime.timedelta(minutes=minutes),
                         s.act_description, address)
        return True

    def _waited_long(self) -> bool:
        """True once per waiting action, WAIT_CHECK_MIN minutes in (see the REALITY CHECK)."""
        s = self.scratch
        if not s.act_start_time or not WAITING_RE.search(s.act_description or ""):
            return False
        if (s.curr_time - s.act_start_time).total_seconds() < WAIT_CHECK_MIN * 60:
            return False
        if getattr(self, "_wait_checked", None) == s.act_start_time:
            return False
        self._wait_checked = s.act_start_time
        return True

    def _appointment_wake(self) -> bool:
        """Every step: whether we came to a due appointment's place and whether we met
        (appointment_state). True once APPOINTMENT_AHEAD before it (an action under way
        never saw the reminder) and once APPOINTMENT_LATE after it unmet, with the moment
        of the no-show: run 18, Maria waited 17:37-17:52 for the six o'clock dinner and
        neither of them felt a thing. Not asleep, not mid-walk (asked on arrival)."""
        s = self.scratch
        now = s.curr_time
        if not now:
            return False
        for a in appointments_due(s):
            state = appointment_state(self, a)
            if state == "met":
                a["met"] = True
            elif state == "there":
                a["came"] = True
        if needs.is_asleep(s) or getattr(s, "planned_path", None):
            return False
        for a in getattr(s, "appointments", None) or []:
            if a.get("met") or a.get("cancelled") or a["at"].date() != now.date():
                continue
            if not a.get("reminded") and a["at"] - APPOINTMENT_AHEAD <= now \
                    <= a["at"] + APPOINTMENT_LATE:
                a["reminded"] = True
                return True
            if not a.get("missed") and now > a["at"] + APPOINTMENT_LATE:
                a["missed"] = now
                who, when = _first_name(a["with"]), f"{a['at']:%H:%M}"
                emotions.note_moment(self, f"{who} saat {when} randevusuna gelmedi"
                                     if a.get("came") else
                                     f"{who} ile saat {when} randevusuna gitmedin")
                heart.seed_promise(self, a["with"], came=bool(a.get("came")))
                return True
        return False

    def _appointment_passing_by(self, nearby_personas):
        """The partner of an appointment due soon comes into sight on a walk: once each."""
        names = {name for name, *_ in nearby_personas or []}
        for appointment in appointments_due(self.scratch):
            if appointment["with"] in names and not appointment["passed"]:
                appointment["passed"] = True
                self._appointment_passing = appointment
                return appointment
        return None

    def _unasked_passing_by(self, nearby_personas):
        """Someone our plan has a slot with, not asked yet, comes into sight: once a day."""
        now = self.scratch.curr_time
        names = sorted({name for name, *_ in nearby_personas or []})
        passed = getattr(self, "_unasked_passed", None) or set()
        self._unasked_passed = passed
        for plan in unasked_plans(self.scratch, names):
            key = (plan["with"], now.date())
            if key not in passed:
                passed.add(key)
                return plan["with"]
        return None

    def _seen_people_today(self):
        today = self.scratch.curr_time.date() if self.scratch.curr_time else None
        if getattr(self, "_seen_day", None) != today:
            self._seen_day, self._seen_people = today, {}
        return self._seen_people

    def _note_seen(self, nearby_personas, acknowledged=False):
        """Who was in sight today and when (for the ledger); acknowledged: the LLM
        has just seen them doing this, so it is no news on a later walk."""
        now = self.scratch.curr_time
        if not now:
            return
        seen = self._seen_people_today()
        for name, activity, *_ in nearby_personas or []:
            entry = seen.setdefault(name, {"first": now, "last": now, "activity": None})
            entry["last"] = now
            # Each stretch in sight; unseen longer than VISIT_GAP starts a new one
            visits = entry.setdefault("visits", [])
            if visits and now - visits[-1][1] <= VISIT_GAP:
                visits[-1][1] = now
            else:
                entry["visits"] = (visits + [[now, now]])[-VISITS_KEPT:]
            if acknowledged:
                entry["activity"] = activity

    def _met_today(self, name, activity) -> bool:
        if not self.scratch.curr_time:
            return False
        return self._seen_people_today().get(name, {}).get("activity") == activity

    def _note_place(self, maze):
        """scratch.on_site: standing in the room (or building) the action is in.

        Needs are only relieved and meals only paid there, not on the way.
        """
        s = self.scratch
        s.on_site = True
        if not isinstance(getattr(maze, "address_tiles", None), dict) or not s.act_address:
            return
        tiles, matched = self._destination_tiles(s.act_address, maze)
        want = matched.split(":")[:3]
        toilet = town_places.active().toilet_object() or "toilet"
        if s.act_address.endswith(f":{toilet}") and matched != s.act_address:
            # A toilet the map does not have is nowhere: not the room it names (Selin was
            # relieved at her library desk, run 2026-12-09)
            s.on_site = False
            return
        if tiles and len(want) >= 2 and s.curr_tile:
            s.on_site = list(self._room(maze, s.curr_tile)[:len(want)]) == want

    def _note_no_way(self, maze):
        """NO_WAY_STEPS steps away from the action's place with no path to it: the action is
        now waiting here for NO_WAY_WAIT_MIN minutes, at the address one really stands on,
        and scratch.no_way names the place for the next decision (build_step_prompt). It is
        dropped once one stands somewhere else."""
        s = self.scratch
        tile = tuple(s.curr_tile) if s.curr_tile else None
        if getattr(s, "no_way", None) and getattr(self, "_no_way_at", None) != tile:
            s.no_way = None
        here = maze.place_address(tile) if tile and hasattr(maze, "place_address") else None
        if here is None or s.act_address == here:
            if here is not None:
                s.on_site = True
            self._no_way_steps = 0
            return
        if getattr(s, "on_site", True) or getattr(s, "planned_path", None) \
                or getattr(s, "chatting_with", None) or getattr(self, "_approaching", None):
            self._no_way_steps = 0
            return
        self._no_way_steps = getattr(self, "_no_way_steps", 0) + 1
        if self._no_way_steps < NO_WAY_STEPS:
            return
        self._no_way_steps = 0
        parts = (s.act_address or "").split(":")
        s.no_way = parts[2] if len(parts) > 2 and parts[2] else \
            parts[1] if len(parts) > 1 and parts[1] else "gitmek istediğin yer"
        self._no_way_at = tile
        s.add_new_action(here, NO_WAY_WAIT_MIN, "yol bulamıyor, olduğu yerde bekliyor", "🤷",
                         (self.name, "is", "waiting"), None, None, None, None, None, None,
                         (None, None, None))
        s.on_site = True

    def _approach_is_over(self, personas, nearby_personas=(), maze=None) -> bool:
        """True once we stand next to the person we walked towards (or the walk ended).

        "Can hear" is the same test the talk itself uses (in sight, same room,
        within talking range): distance alone said "they can hear you now"
        through a wall. Stopping at 4 tiles left people talking across a room.
        """
        target = getattr(self, "_approaching", None)
        if not target:
            return False
        toilet = self._toilet_note(target, personas, note=False)
        if toilet:
            # Run 19, 22:07: Klaus walked on to Maria's women's bathroom door
            caption = getattr(self, "_approach_caption", None)
            if caption and self.scratch.act_description == caption[0]:
                self.scratch.act_description, self.scratch.act_pronunciatio = caption[1:]
            self._approaching = self._repathed_to = self._approach_caption = None
            self.scratch.planned_path, self.scratch.act_path_set = [], False
            self._arrival_context = toilet
            return True
        hears = target in self._in_earshot(nearby_personas, maze, personas)
        near = hears and any(name == target and (rest[1] if len(rest) > 1 else 0) <= WALK_UP_RANGE
                             for name, *rest in nearby_personas or [])
        if near and self.scratch.planned_path and not self._same_room(maze, personas, target):
            # Across the corridor's edge is in earshot only where the walk ends: run 22,
            # 19:23 Maria stopped in her doorway 2 tiles from Klaus walking on, his next
            # step took him out of earshot and the talk was dropped (hakem-kosu22 #2)
            near = False
        if not near and self.scratch.planned_path:
            return False
        repathed = getattr(self, "_repathed_to", None)
        tile = tuple(personas[target].scratch.curr_tile or ()) if personas \
            and target in personas else None
        if not hears and maze is not None and tile and (
                not repathed or repathed[0] != target
                or repathed[2] != tile and repathed[1] < APPROACH_REPATHS):
            # They moved on while we walked: follow once, and again while they keep
            # moving (run 18, 21:02: Maria gave up a tile short of Klaus in the corridor)
            count = repathed[1] + 1 if repathed and repathed[0] == target else 1
            self._repathed_to = (target, count, tile)
            self._path_next_to(target, maze, personas)
            if self.scratch.planned_path:
                return False
        self._repathed_to = None
        self._approaching = None
        self.scratch.planned_path = []
        self.scratch.act_path_set = False
        caption = getattr(self, "_approach_caption", None)
        self._approach_caption = None
        if caption and self.scratch.act_description == caption[0]:
            # The walk's caption ends with the walk (_walk_over_for_line)
            self.scratch.act_description, self.scratch.act_pronunciatio = caption[1:]
        self._arrival_context = (
            f"You have walked up to {target}; they can hear you now." if hears else
            f"You got to where {target} was, but they are not within earshot."
        )
        if hears and in_talk_with(self.scratch, target) \
                and target in {guest for guest, _ in money.unserved(self.scratch)}:
            # Run 17, 09:45: the walk-up to a guest five lines into the talk, "Hoş geldin";
            # an order already taken is no "not asked" (inceleme-b20 #4)
            asked = ordered_at(self.scratch, target)
            self._arrival_context += (
                f" {_first_name(target)} ile zaten konuşuyorsunuz, selamlaştınız; "
                + (f"{asked}, ona henüz servis etmedin." if asked
                   else "siparişini henüz sormadın."))
        question = getattr(self, "_seek_question", None)
        self._seek_question = None
        if hears and question and question[0] == target:
            # 19:02 Maria knocked and asked "Oyun hâlâ geçerli mi?" about a game
            # night Klaus had never been told of (_named_nearby)
            first = target.split()[0]
            self._arrival_context += (
                f' {_genitive(first)} yanına planındaki "{question[1][:60]}" için sormaya '
                f"geldin; {first} bundan habersiz, henüz bir şey kabul etmedi: önce sor.")
        return True

    def _leaves_room(self, act_address, maze) -> bool:
        """The action's place (sector, arena) is not the room we stand in."""
        if maze is None or not self.scratch.curr_tile:
            return False
        dest = [x for x in (act_address or "").split(":")[1:3] if x]
        here = list(self._room(maze, self.scratch.curr_tile)[1:3])
        return bool(dest) and dest != here[:len(dest)]

    def _same_room(self, maze, personas, name) -> bool:
        other = personas.get(name) if personas else None
        if maze is None or other is None or not other.scratch.curr_tile:
            return True  # nothing to compare with
        return self._room(maze, self.scratch.curr_tile) == self._room(maze, other.scratch.curr_tile)

    def flee_path(self, maze, avoid=()):
        """The way out of the building to the nearest open ground (a street or an open-air
        sector, clear of every building by FLEE_CLEAR tiles, not in `avoid`) as a list of
        tiles from here, or None when there is none."""
        s = self.scratch
        start = tuple(s.curr_tile) if s.curr_tile else None
        if start is None or not hasattr(maze, "access_tile") or not hasattr(maze, "walkable"):
            return None
        registry = town_places.active()

        def indoors(tile):
            try:
                sector = maze.access_tile(tile)["sector"]
            except (IndexError, KeyError, TypeError):
                return False
            return bool(sector) and not registry.is_outdoor(sector)

        def open_ground(tile):
            r = FLEE_CLEAR
            return tile not in avoid and not any(
                indoors((tile[0] + dx, tile[1] + dy))
                for dx in range(-r, r + 1) for dy in range(-r, r + 1)
                if maze.walkable((tile[0] + dx, tile[1] + dy)))

        came, queue = {start: None}, [start]
        for tile in queue:
            if tile != start and open_ground(tile):
                path = []
                while tile is not None:
                    path.append(tile)
                    tile = came[tile]
                path.reverse()
                return path
            if len(queue) > FLEE_SEARCH:
                break
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nxt = (tile[0] + dx, tile[1] + dy)
                if nxt not in came and maze.walkable(nxt):
                    came[nxt] = tile
                    queue.append(nxt)
        return None

    def start_flee(self, maze, path):
        """Run the way flee_path found: the current action for FLEE_MIN minutes, no model call."""
        s = self.scratch
        try:
            address = maze.place_address(path[-1])
        except (IndexError, KeyError, TypeError, AttributeError):
            address = s.act_address or ""
        s.add_new_action(address, FLEE_MIN, FLEE_TEXT, "🏃", (self.name, "is", "fleeing"),
                         None, None, None, None, None, None, (None, None, None))
        s.planned_path, s.act_path_set = [tuple(t) for t in path[1:]], True
        self._walking_up = self._approaching = None
        self._fleeing = s.curr_time + datetime.timedelta(minutes=FLEE_MIN)

    def _flee_step(self):
        """The next tile of the run out (no model call), or None when it is over."""
        until = getattr(self, "_fleeing", None)
        s = self.scratch
        if until and s.curr_time < until and s.planned_path and s.act_path_set:
            tile, s.planned_path = s.planned_path[0], s.planned_path[1:]
            return (tile, s.act_pronunciatio or "🏃", f"{s.act_description} @ {s.act_address}")
        self._fleeing = None
        return None

    def _far_from(self, name, personas) -> bool:
        """More than WALK_UP_RANGE tiles from someone (and they are not coming over)."""
        other = personas.get(name) if personas else None
        if other is None or not other.scratch.curr_tile or not self.scratch.curr_tile:
            return False
        if getattr(other, "_walking_up", None) == self.name:
            return False
        a, b = self.scratch.curr_tile, other.scratch.curr_tile
        return max(abs(a[0] - b[0]), abs(a[1] - b[1])) > WALK_UP_RANGE

    def _walk_up(self, target, maze, personas):
        """Start a talk from across the room by walking up next to them."""
        if self._toilet_note(target, personas):
            self._walking_up = None
            self.scratch.planned_path, self.scratch.act_path_set = [], False
            return self.scratch.curr_tile
        step = self._path_next_to(target, maze, personas)
        self._walking_up = target if self.scratch.planned_path else None
        return step

    def _walk_up_step(self):
        """Next tile of a walk up to the person we are talking to, or None."""
        s = self.scratch
        if getattr(self, "_walking_up", None) and s.chatting_with == self._walking_up \
                and s.planned_path:
            step, s.planned_path = s.planned_path[0], s.planned_path[1:]
            return step
        self._walking_up = None
        return None

    def _phoning(self):
        """The one we are on the phone with now (the call lasts as long as the talk), or None."""
        partner = getattr(self, "_phone_with", None)
        return partner if partner and self.scratch.chatting_with == partner else None

    def _with_phone_partner(self, nearby_personas):
        """The step prompt's people: the one on the phone with us is listed too, marked, so
        we can answer them (local schema: a talk target is one of these names)."""
        partner = self._phoning()
        if not partner or partner in {n for n, *_ in nearby_personas or []}:
            return list(nearby_personas or [])
        return list(nearby_personas or []) + [
            (partner, "seninle telefonda konuşuyor, yanında değil (telefonda)", 0)]

    def _calls(self, target, personas):
        """A line to `target` out of earshot is phoned (no model call): we are on shift and
        cannot walk off, or they are farther than PHONE_FAR_TILES."""
        s = self.scratch
        try:
            busy = any(a <= s.curr_time < b for a, b, _ in heart.shifts_today(s))
        except (AttributeError, TypeError, ValueError):
            busy = False
        other = (personas or {}).get(target)
        there, here = getattr(getattr(other, "scratch", None), "curr_tile", None), s.curr_tile
        far = bool(there and here) and max(abs(there[0] - here[0]),
                                           abs(there[1] - here[1])) > PHONE_FAR_TILES
        return busy or far

    def _picks_up(self, target, personas):
        """`target` answers our call: awake and in no other talk or call. If not, we are
        told (a note) and nobody walks over."""
        other = (personas or {}).get(target)
        o = getattr(other, "scratch", None)
        if o is not None and not needs.is_asleep(o) and o.chatting_with in (None, self.name) \
                and getattr(other, "_phoning", lambda: None)() in (None, self.name):
            return True
        if getattr(other, "_phone_with", None) == self.name:
            other._phone_with = None  # asleep mid-call: the call is over on both ends
        line = f"{_first_name(target)} telefonu açmadı."
        notes = getattr(self, "_notes", None) or []
        self._notes = notes + [line] if line not in notes else notes
        return False

    def _phone_line(self, social, targets, nearby_targets, personas):
        """(callee, missed) for a talk line to nobody in earshot: the one the line goes to by
        phone (the call goes on, or a new one is picked up), missed=True when the call is not
        picked up; (None, False) when we walk over instead (or nobody is out of earshot)."""
        if nearby_targets or not (social.wants_to_talk and targets and social.conversation_line):
            return None, False
        # the one on the call with us, if named, is the one the line goes to (review B2:
        # [Nermin, Osman] on a call with Osman hung up on him)
        on_call = self._phoning()
        callee = on_call if on_call in targets and on_call in (personas or {}) else \
            next((t for t in targets if t in (personas or {})), None)
        if not callee:
            return None, False
        if on_call and callee != on_call:
            return None, True  # on a call: no second call (a third would join the first)
        if callee != on_call and not self._calls(callee, personas):
            return None, False  # an ongoing call is not decided again, only picked up again
        return (callee, False) if self._picks_up(callee, personas) else (None, True)

    def _phone_caption(self, callee, was_with):
        """The action while on the phone: "Klaus'u telefonla arıyor", then "... ile telefonda
        konuşuyor"."""
        first = _first_name(callee)
        return (f"{first} ile telefonda konuşuyor" if was_with == callee
                else f"{turkce.accusative(first)} telefonla arıyor")

    def _may_approach(self, target, personas=None):
        """target, unless the last APPROACH_TRIES walks to them never got in earshot or
        they are in the toilet (not counted: tried again once they are out)."""
        if not target or self._toilet_note(target, personas):
            return None
        if heart.keeps_away(self, target):  # a grudge: not now (persona/heart.py)
            notes = getattr(self, "_notes", None) or []
            if heart.away_note(target) not in notes:
                self._notes = notes + [heart.away_note(target)]
            return None
        tries = getattr(self, "_approach_tries", {})
        self._approach_tries = tries
        count, since = tries.get(target, (0, self.scratch.curr_time))
        if self.scratch.curr_time - since > APPROACH_RETRY_AFTER:
            count, since = 0, self.scratch.curr_time
        if count >= APPROACH_TRIES:
            notes = getattr(self, "_notes", None) or []
            notes.append(f"You tried to get to {target} but cannot reach them from here.")
            self._notes = notes
            return None
        tries[target] = (count + 1, since)
        return target

    def _walk_over_for_line(self, target, maze, personas):
        """A line (while continuing) to someone out of earshot: one walk over to them,
        captioned as the walk; None once already walked over for it.

        13:01 Isabella crossed town as "müşteri koltuğuna oturup mola veriyor";
        19:02-19:04 every new line of Klaus to Maria stepping out walked him over
        again (three walks, four caption flips). One walk per target and action
        within APPROACH_RETRY_AFTER; the action's caption comes back on arrival.
        """
        s = self.scratch
        if getattr(self, "_approaching", None) == target and s.planned_path:
            step, s.planned_path = s.planned_path[0], s.planned_path[1:]
            return step
        if self._toilet_note(target, personas):
            return None  # not spent: walked over to once they are out
        walks = getattr(self, "_line_walks", None) or {}
        self._line_walks = walks
        last = walks.get(target)
        if last and last[0] == s.act_start_time and s.curr_time - last[1] < APPROACH_RETRY_AFTER:
            self._notes = (getattr(self, "_notes", None) or []) + [
                f"{target} is not within earshot; you already walked over to them for this."]
            return None
        walks[target] = (s.act_start_time, s.curr_time)
        step = self._approach(target, maze, personas)
        caption = f"{_genitive(target.split()[0])} yanına gidiyor"
        if s.planned_path and s.act_description != caption:
            self._approach_caption = (caption, s.act_description, s.act_pronunciatio)
            s.act_description, s.act_pronunciatio = caption, "🚶"
        return step

    def _approach(self, target, maze, personas):
        """Walk to a free tile next to someone; returns the first step (not to someone in
        the toilet: our own tile)."""
        if self._toilet_note(target, personas):
            self._approaching = None
            self.scratch.planned_path, self.scratch.act_path_set = [], False
            return self.scratch.curr_tile
        self._approaching = target
        cli.print_info(f"  {self.name} walks over to {target} to talk")
        return self._path_next_to(target, maze, personas)

    def _toilet_note(self, target, personas=None, note=True):
        """`target` is in (or on the way to) a toilet or bathroom: no walk up to them.
        The line saying so (added to the notes once unless note=False), else None."""
        other = (personas or {}).get(target) or _town.get(target)
        s = getattr(other, "scratch", None)
        if s is None:
            return None
        address = s.act_address or ""
        if not (BATHROOM_RE.search(":".join(address.split(":")[2:]))
                or _arena_flag(address, "wc")
                or needs.toilet_trip(s.act_description or "", address)):
            return None
        line = (f"{_first_name(target)} şu an tuvalette/banyoda; yanına gitme, çıkınca "
                f"konuşabilirsin.")
        notes = getattr(self, "_notes", None) or []
        self._notes = notes + [line] if note and line not in notes else notes
        return line

    def _path_next_to(self, target, maze, personas):
        """Plan a path to a free tile next to someone, in their room; first step."""
        goal = tuple(personas[target].scratch.curr_tile)
        others = {
            tuple(p.scratch.curr_tile) for n, p in personas.items()
            if n != self.name and p.scratch.curr_tile
        }
        spots = [t for t in self._adjacent_walkable({goal}, maze) if t not in others]
        room = self._room(maze, goal)
        spots = [t for t in spots if self._room(maze, t) == room] or spots
        path, _ = PathFinder(maze.collision_maze, collision_block_id, others).find_path_to_nearest(
            self.scratch.curr_tile, spots or [goal]
        )
        if path and len(path) > 1:
            self.scratch.planned_path = path[1:]
            self.scratch.act_path_set = True
            self._walk_to_person = (target, tuple(path[-1]))  # see _walking_label
            return path[1]
        return self.scratch.curr_tile

    def _in_earshot(self, nearby_personas, maze=None, personas=None):
        """Names a line reaches: in sight and in the same room (vision alone is
        not enough: a wall may be between)."""
        return {name for name, *_ in nearby_personas or []
                if self._same_room(maze, personas, name) or self._across_edge(maze, personas, name)}

    def _across_edge(self, maze, personas, name) -> bool:
        """`name` is a step past the corridor's open edge from us (_open_edge)."""
        other = personas.get(name) if personas else None
        if maze is None or other is None or not other.scratch.curr_tile \
                or not self.scratch.curr_tile:
            return False
        return Persona._open_edge(maze, self.scratch.curr_tile, other.scratch.curr_tile)

    def _keep_talking(self):
        """A spoken line keeps the conversation going a little longer."""
        s = self.scratch
        at_least = s.curr_time + LINE_KEEPS_TALK
        if not s.chatting_end_time or s.chatting_end_time < at_least:
            s.chatting_end_time = at_least

    def conversation_ended(self, partner, lines, reason):
        """Someone else ended our conversation: notice it and stop 'talking'."""
        self._phone_with = None  # a call ends with the talk
        notes =getattr(self, "_notes", None) or []
        notes.append(f"Your conversation with {partner} is over: {reason}.")
        self._notes = notes
        last = lines[-1] if lines else None
        if last and last[0] == self.name and ASKS_RE.search(str(last[1])):
            emotions.unanswered(self, partner, last[1])
        self.end_talk_action()

    def end_talk_action(self):
        """The action was the talk itself ("Maria ile konuşuyor"): it is over."""
        s = self.scratch
        if getattr(self, "_chat_action", None) == s.act_start_time and s.act_start_time:
            s.act_duration = int((s.curr_time - s.act_start_time).total_seconds() // 60)
            self._ended = s.act_start_time  # (_keep_going)

    def _hear_new_lines(self):
        """Each line someone else said in our conversation reaches limbic once.

        The set is the talk's (conversation_group_id): an empty chat (stepped out to the
        toilet) keeps it, the talk handed back on return is not heard again (run 25, Klaus
        11:12 and 11:20, hakem-kosu25 #6); a new talk starts a new one."""
        chat = self.scratch.chat or []
        if not chat:
            return
        group = getattr(self.scratch, "conversation_group_id", None)
        if group != getattr(self, "_heard_group", None):
            self._heard_group, self._heard_lines = group, set()
        heard = getattr(self, "_heard_lines", set())
        new = []
        entries = []
        for entry in chat:
            if not isinstance(entry, (list, tuple)) or len(entry) < 2:
                continue
            key = (entry[0], entry[1])
            if entry[0] != self.name and key not in heard:
                heard.add(key)
                new.append(key)
                entries.append(entry)
        self._heard_lines = heard
        if new:
            self._last_line_at = self.scratch.curr_time  # a talk still going (compaction waits)
            self._hear_social(entries)
            emotions.hear(self, new)

    def joined_talk(self, group_id, before):
        """Joining talk `group_id`: its lines `before` ((speaker, line) said before we
        came) were not heard (ReverieServer hands us the whole talk). A talk we were in
        already, stepping back in, keeps what we heard."""
        if getattr(self, "_heard_group", None) != group_id:
            self._heard_group, self._heard_lines = group_id, set(before)

    def _has_unheard_dialogue(self, nearby_personas, personas) -> bool:
        """
        Check if any nearby persona has said something we should respond to.

        Returns True if:
        1. There's dialogue we haven't heard yet, OR
        2. The last message in our conversation was from someone else (it's our turn)

        Args:
            nearby_personas: List of (name, activity) tuples for currently nearby personas
            personas: Dict of all personas
        """
        # Someone else in our talk has the floor this step (ReverieServer._give_the_floor):
        # three people answering the same line at once sounded like a chat room
        self._unheard_left = False
        if getattr(self, "_hushed", False):
            return False
        # Not yet: our own last line still takes its time
        now = self.scratch.curr_time
        spoke = getattr(self, "_last_spoke_at", None)
        if now and spoke and now - spoke < LINE_GAP:
            return False

        # Get our current chat
        my_chat = self.scratch.chat or []

        # Check if it's our turn to respond (last message wasn't from us).
        # Once we were asked about that line and chose silence, staying silent
        # is our answer: asking again every step cost a call per 10 s and made
        # the silence look like 5 "inactive" steps.
        if my_chat:
            last_entry = my_chat[-1]
            if isinstance(last_entry, (list, tuple)) and len(last_entry) >= 2:
                last_speaker = last_entry[0]
                asked = getattr(self, "_prompted_for", None)
                if last_speaker != self.name and tuple(last_entry[:2]) != asked:
                    # Someone else spoke last - it's our turn to respond
                    return True

        # Also check for completely new dialogue we haven't heard. What was said in
        # a talk we left was heard (Klaus left the cafe talk at 17:06: his chat was
        # cleared, theirs still named him, and he was asked 44 times in 7 minutes).
        left_id, left_lines = getattr(self, "_left_talk", None) or (None, set())
        if left_id and left_id == self.scratch.conversation_group_id:
            left_id, left_lines = None, set()  # back in that talk
        my_chat_set = set(left_lines)
        for entry in my_chat:
            if isinstance(entry, (list, tuple)) and len(entry) >= 2:
                my_chat_set.add((entry[0], entry[1]))
        asks = getattr(self, "_unheard_asks", None) or {}

        # Check each nearby persona for new dialogue
        for name, *_ in nearby_personas:
            if name not in personas or name == self.name:
                continue

            other_scratch = personas[name].scratch
            other_chat = other_scratch.chat or []

            # Bystanders are not owed a reply; joining is offered separately
            # via _get_nearby_conversations.
            if not other_chat or (
                other_scratch.chatting_with != self.name
                and self.name not in other_scratch.get_conversation_participants()
            ):
                continue
            # In the talk we left only a line said to us is owed a reply
            left = bool(left_id) and other_scratch.conversation_group_id == left_id

            # Asked twice about the same lines and silent both times: that is the answer
            new = {(e[0], e[1]) for e in other_chat
                   if isinstance(e, (list, tuple)) and len(e) >= 2 and e[0] != self.name
                   and (e[0], e[1]) not in my_chat_set
                   and asks.get((e[0], e[1]), 0) < UNHEARD_ASKS
                   and (not left or self.name in str(e[2] if len(e) > 2 else ""))}
            if new:
                self._unheard_keys = new
                self._unheard_left = left
                return True

        return False

    def _talked_lately(self, names) -> bool:
        """Every one of `names` had a talk with us that ended less than TALK_GAP ago (the end of a
        talk is its chat node in memory, so this also holds after a restart)."""
        now = getattr(self.scratch, "curr_time", None)
        if not names or not now:
            return False
        chats = getattr(getattr(self, "a_mem", None), "seq_chat", None)
        chats = chats if isinstance(chats, list) else []
        lately = {getattr(n, "object", None) for n in chats
                  if getattr(n, "created", None) and datetime.timedelta(0) <= now - n.created < TALK_GAP}
        return all(name in lately for name in names)

    def _echo(self, line):
        """`line` is not ours: a near copy of the newest line someone else said in this talk,
        or it calls us by our own first name with a title in its first SELF_TITLE_WORDS words.
        Live run 2026-12-08: Cemal's "İyi çalışmalar Zehra Hanım, ..." came back word for
        word from Zehra, who seemed to talk to herself."""
        theirs = next((e[1] for e in reversed(self.scratch.chat or [])
                       if len(e) >= 2 and e[0] != self.name), None)
        if theirs and len(line.split()) >= ECHO_MIN_WORDS and recall.near_copy(line, theirs):
            return True
        head = " ".join(_fold(line).split()[:SELF_TITLE_WORDS])
        first = re.escape(_fold(_first_name(self.name)))
        return bool(re.search(rf"(?<!\w){first}\W+(?:hanim|bey|abla|abi)\b", head))

    def _lines_to_today(self, people, within=None):
        """Our own lines in the talks we had today (memory: the chat nodes) with each of
        `people`, oldest first, as a list per person; `within`: instead of today, the talks
        that long ago or later (over midnight too)."""
        now = getattr(self.scratch, "curr_time", None)
        chats = getattr(getattr(self, "a_mem", None), "seq_chat", None)
        chats = chats if isinstance(chats, list) else []
        # a node made while this talk runs may hold its lines: those are the talk loop check's
        now_said = {e[1] for e in (self.scratch.chat or []) if len(e) >= 2 and e[0] == self.name}
        out = []
        for who in people:
            lines = []
            for n in reversed(chats):  # seq_chat is newest-first
                created = getattr(n, "created", None)
                # the greeting rule looks at today, the repeat rule at its window only
                if not now or not created or getattr(n, "object", None) != who \
                        or (created.date() != now.date() if within is None else now - created > within):
                    continue
                lines += [e[1] for e in (getattr(n, "filling", None) or [])
                          if isinstance(e, (list, tuple)) and len(e) >= 2 and e[0] == self.name
                          and e[1] not in now_said]
            out.append(lines)
        return out

    def _greeted_today(self, people):
        """Every one of `people` was greeted by us in an earlier talk today."""
        past = self._lines_to_today(people)
        return bool(past) and all(any(LEADING_GREETING_RE.match(_fold(x)) for x in lines)
                                  for lines in past)

    def _said_to_them_today(self, line, people):
        """`line` is a near copy of one we said to every one of `people` in a talk within the last
        REPEAT_WINDOW_MIN minutes (the talk loop check sees only this talk)."""
        if len(line.split()) < ECHO_MIN_WORDS:
            return False
        past = self._lines_to_today(people, datetime.timedelta(minutes=REPEAT_WINDOW_MIN))
        return bool(past) and all(any(recall.near_copy(line, x) for x in lines)
                                  for lines in past)

    def _speech_gate(self, social, only_echo=False):
        """The talk line of this answer, held against the loop it could start (hiz). Mutates the
        decision (no line, no wish to talk). Returns "end" when the talk should end now, else None.

        - an echo of the other's newest line, or our own name with a title (_echo): not said,
          a goodbye neither (only_echo: the goodbye step checks only this)
        - a line that is a near copy of one of our last two lines in this talk: said again, it
          ends the talk (nothing new is left to say); not said
        - a second line in a row, with nobody having answered: not said (the turn is theirs)
        - a new talk with someone we talked with less than TALK_GAP ago: not started
        A goodbye of our own always goes through."""
        line = getattr(social, "conversation_line", None)
        if not isinstance(line, str) or not line.strip():
            return None
        s = self.scratch
        was_with = s.chatting_with
        chat = [e for e in (s.chat or []) if len(e) >= 2]
        targets = social.target if isinstance(social.target, list) else \
            [social.target] if social.target else []
        listeners = [was_with] if was_with else targets
        if self._echo(line) or self._said_to_them_today(line, listeners):
            cli.print_info(f"  {self.name}: line held back (echo): {line[:40]}")
            social.conversation_line = None
            social.wants_to_talk = False
            return None
        if only_echo or emotions.is_farewell(line):
            return None
        if listeners and LEADING_GREETING_RE.match(_fold(line)) \
                and (any(e[0] == self.name for e in chat) or self._greeted_today(listeners)):
            line = strip_late_greeting(line, listeners)
            if not line:
                cli.print_info(f"  {self.name}: late greeting held back")
                social.conversation_line = None
                social.wants_to_talk = False
                return None
            social.conversation_line = line
        verdict = None
        if was_with:
            own = [e[1] for e in chat if e[0] == self.name][-2:]
            if any(recall.near_copy(line, said) for said in own):
                verdict = "end"
            elif chat and chat[-1][0] == self.name:
                verdict = "wait"
        elif social.wants_to_talk and self._talked_lately(targets):
            verdict = "wait"
        if verdict:
            cli.print_info(f"  {self.name}: line held back ({verdict}): {line[:40]}")
            social.conversation_line = None
            social.wants_to_talk = False
        return "end" if verdict == "end" else None

    def _note_unheard_asked(self):
        """The lines of others this call was about were asked about once more."""
        keys = getattr(self, "_unheard_keys", None)
        if not keys:
            return
        asks = getattr(self, "_unheard_asks", None) or {}
        for key in keys:
            asks[key] = asks.get(key, 0) + 1
        self._unheard_asks = dict(list(asks.items())[-UNHEARD_KEPT:])
        self._unheard_keys = set()

    def left_talk(self, group_id, lines):
        """We left talk `group_id` having heard `lines` (ReverieServer)."""
        heard = {(e[0], e[1]) for e in lines or [] if isinstance(e, (list, tuple)) and len(e) >= 2}
        self._left_talk = (group_id, heard)
        last = next((e for e in reversed(lines or []) if len(e) >= 2), None)
        if last and last[0] != self.name:
            self._prompted_for = tuple(last[:2])

    def _continue_current_action(self, emoji, description, address):
        """Return execution tuple for continuing current action without LLM call."""
        # Print skip message for visibility
        self._print_skip_message(description)
        return (self.scratch.curr_tile, emoji, f"{description} @ {address}")

    def _print_skip_message(self, description):
        """Print a dim message indicating we skipped the LLM call.

        NOTE: Only prints at verbosity level 2+ to reduce noise.
        New actions are always printed at level 1+.
        """
        from persona.prompt_template.claude_structure import DEBUG_VERBOSITY

        # Only print continuing messages at verbosity level 2+
        if DEBUG_VERBOSITY >= 2:
            color = self._get_persona_color()
            time_str = (
                self.scratch.curr_time.strftime("%H:%M")
                if self.scratch.curr_time
                else ""
            )
            short_desc = (
                description[:50] + "..." if len(description) > 50 else description
            )
            print(
                cli.c(f"  ○ {self.name}", color)
                + cli.c(f" {time_str} ", cli.Colors.DIM)
                + cli.c(f"(continuing) {short_desc}", cli.Colors.DIM)
            )

    def _get_persona_color(self) -> str:
        """Get unique color for this persona."""
        from persona.prompt_template.claude_structure import get_persona_color

        return get_persona_color(self.name)

    def _should_resume_walking(self, maze) -> bool:
        """
        Check if we need to resume walking after a conversation interrupted us.

        Returns True if:
        - We have a destination (act_address) that's not our current location
        - We have no path set (was cleared during conversation)
        - We're not currently in a conversation
        """
        # Still in conversation, don't try to walk away
        if self.scratch.chatting_with:
            return False

        # No path to follow
        if self.scratch.act_path_set or self.scratch.planned_path:
            return False

        # Check if act_address indicates we should be somewhere else
        target_address = self.scratch.act_address
        if not target_address:
            return False

        # Skip if address suggests we're waiting or doing something in place
        if "<waiting>" in target_address or "<random>" in target_address:
            return False

        # Already there: on the object, or next to it for things you stand at.
        # (Comparing address strings never matched next to a counter or desk, so
        # every cleared path re-walked; a sleeper wandered off.)
        if self._at_destination(target_address, maze):
            return False

        # We have a destination and no path - need to resume walking
        return True

    def _resume_path_to_destination(self, maze, personas, emoji, description, address):
        """
        Recalculate path to destination and start walking.

        Called when a conversation ended mid-journey and we need to resume.
        """
        # Same resolution as the original walk (partial address matching), so
        # an object name that isn't a verbatim map key still resolves.
        next_tile = self._resolve_location_to_tile(address, maze, personas)
        if self.scratch.act_path_set and next_tile != self.scratch.curr_tile:
            return (next_tile, emoji, f"{description} @ {address}")

        # Already there or no path: stay in place
        return self._continue_current_action(emoji, description, address)

    # =========================================================================
    # PERCEPTION HELPERS
    # =========================================================================

    def _build_perception_strings(self, maze, perceived_nodes):
        """
        Build list of perception strings from perceived ConceptNodes and environment.

        Returns a list of strings describing what the persona perceives.
        """
        perceptions = []

        # Add perceptions from ConceptNodes
        for node in perceived_nodes:
            if hasattr(node, "description") and node.description:
                # Skip self-observations
                if not node.description.startswith(self.name):
                    perceptions.append(node.description)

        # Add current location context
        tile_info = maze.access_tile(self.scratch.curr_tile)
        if tile_info.get("arena"):
            loc_str = f"You are in {tile_info.get('arena', 'unknown')}"
            if tile_info.get("sector"):
                loc_str += f" ({tile_info.get('sector')})"
            perceptions.append(loc_str)

        return perceptions

    def _get_nearby_personas(self, maze, personas, personas_tile):
        """
        Get list of (name, activity_key, distance) tuples for nearby personas.

        Only includes personas that are:
        1. Within vision range (vision_r tiles)
        2. Have clear line of sight (no walls blocking)

        Uses personas_tile dict for authoritative positions (not stale maze events).

        Returns:
            List of (name, activity_key, distance) tuples where distance is
            the Chebyshev distance (max of x/y difference) in tiles.
        """
        nearby = []
        my_tile = self.scratch.curr_tile

        for name, persona in personas.items():
            if name == self.name:
                continue

            # Use authoritative position from personas_tile
            other_tile = personas_tile.get(name)
            if not other_tile:
                continue

            # Calculate Chebyshev distance
            distance = max(
                abs(other_tile[0] - my_tile[0]), abs(other_tile[1] - my_tile[1])
            )

            # Check if within vision range
            if distance > self.scratch.vision_r:
                continue

            # Check line of sight
            if not maze.has_line_of_sight(my_tile, other_tile):
                continue

            # Get activity from their scratch (current action)
            act_event = persona.scratch.act_event
            if act_event and len(act_event) >= 3:
                predicate = act_event[1] if act_event[1] else "is"
                obj = act_event[2] if act_event[2] else "idle"
            else:
                predicate = "is"
                obj = "idle"
            activity_key = (predicate, obj)
            nearby.append((name, activity_key, distance))

        return nearby

    def _get_nearby_conversations(self, personas) -> list[dict]:
        """
        Get list of nearby conversations that this persona could join.

        Checks if any nearby personas are in an active conversation
        that this persona is NOT part of.

        Returns:
            list of dicts: [{"participants": ["A", "B"], "chat": [("A", "Hi"), ...]}]

        Those in earshot now (move: _earshot). Run 27, 13:08:10: Klaus in the library was
        offered the cafe talk he had walked out of at 12:56 (_acknowledged_nearby is only
        renewed after a call) and felt rejected by a line said 50 tiles away (hakem-kosu27 #3).
        """
        nearby_convos = []
        seen_groups = set()

        for name in sorted(getattr(self, "_earshot", None) or ()):
            if name not in personas:
                continue

            other_persona = personas[name]
            other_scratch = other_persona.scratch

            # Check if this persona is in a conversation
            if other_scratch.chatting_with and other_scratch.chat:
                # Make sure we're not already in this conversation
                participants = other_scratch.get_conversation_participants()
                if self.name in participants:
                    continue

                # Create a unique key for this conversation group
                group_key = tuple(sorted(participants))
                if group_key in seen_groups:
                    continue
                seen_groups.add(group_key)

                nearby_convos.append(
                    {
                        "participants": participants,
                        "chat": other_scratch.chat[:10],  # Limit to last 10 lines
                        "group_id": other_scratch.conversation_group_id,
                    }
                )

        return nearby_convos

    def _build_accessible_locations(self, maze):
        """
        Build the accessible locations structure from spatial memory.

        Returns:
          accessible_locations: dict of {sector: {arena: [objects]}}
          valid_sectors: list of valid sector names
          valid_arenas: dict of {sector: [arena_names]}
          valid_objects: dict of {sector: {arena: [object_names]}}
        """
        accessible_locations = {}
        valid_sectors = []
        valid_arenas = {}
        valid_objects = {}

        # Get current world from tile
        tile_info = maze.access_tile(self.scratch.curr_tile)
        curr_world = tile_info.get("world", "")

        if not curr_world or curr_world not in self.s_mem.tree:
            return accessible_locations, valid_sectors, valid_arenas, valid_objects

        # Build from spatial memory tree
        for sector, arenas in self.s_mem.tree[curr_world].items():
            if not sector:
                continue
            valid_sectors.append(sector)
            accessible_locations[sector] = {}
            valid_arenas[sector] = []
            valid_objects[sector] = {}

            if isinstance(arenas, dict):
                for arena, objects in arenas.items():
                    if not arena:
                        continue
                    valid_arenas[sector].append(arena)
                    obj_list = objects if isinstance(objects, list) else []
                    accessible_locations[sector][arena] = obj_list
                    valid_objects[sector][arena] = obj_list

        return accessible_locations, valid_sectors, valid_arenas, valid_objects

    def _unanswered(self, notes, arrival_line, encounter=None):
        """What this step's prompt used up, given back: the visitor's lines (the prompt
        builder moved inbox -> heard; ahead of newer ones), the notes, the arrival line,
        the encounter (offered again by the next step)."""
        if encounter:
            self._held_encounter = encounter
        if self.scratch.player_heard:
            self.scratch.player_inbox = self.scratch.player_heard + self.scratch.player_inbox
            self.scratch.player_heard = []
        if notes:
            self._notes = notes + (getattr(self, "_notes", None) or [])
        if arrival_line and not getattr(self, "_arrival_context", None):
            self._arrival_context = arrival_line

    def note_visitor_unanswered(self, line):
        """One thought node for a visitor line the resident did not answer (the answer was
        given up, or the visitor left): the resident remembers having been spoken to."""
        now = self.scratch.curr_time
        text = visitor.unanswered_text(self.scratch, line)
        self.a_mem.add_thought(now, now + datetime.timedelta(days=30), self.scratch.name,
                               "thought", text[:50], text, {"thought", "visitor"}, 3, text, None)

    def _keep_current_action(self, curr_tile, maze):
        """The execution tuple of the current action going on (no model asked)."""
        s = self.scratch
        result = self._continue_current_action(
            s.act_pronunciatio or "💭", s.act_description or turkce.idle_text(self.name),
            s.act_address or "")
        return self._walking_label(result, curr_tile, maze)

    def _call_failed(self) -> bool:
        """Whether the latest model call failed (client.last_error); counts the streak."""
        error = getattr(self.unified_client, "last_error", None)
        if not isinstance(error, str) or not error:
            self._llm_fails = 0
            return False
        self._llm_fails = getattr(self, "_llm_fails", 0) + 1
        if self._llm_fails >= FAIL_STREAK:
            self._llm_fails = 0
            self._llm_cooldown = COOLDOWN_STEPS
        return True

    async def _plan_the_day(self):
        """Ask for the pending day plan (scratch.day_plan_pending). It is cleared when the
        call ended without an error or after PLAN_TRIES; an error keeps it for the next step.
        Returns whether the call failed (this move then asks no step call)."""
        pending = self.scratch.day_plan_pending
        pending["tries"] = pending.get("tries", 0) + 1  # counted first: a raise is a try
        await self._handle_new_day(pending.get("kind"), first_try=pending["tries"] == 1)
        failed = self._call_failed()
        if not failed or pending["tries"] >= PLAN_TRIES:
            del self.scratch.day_plan_pending
        return failed

    async def _handle_new_day(self, new_day, first_try=True):
        """
        Handle new day initialization - generate wake up hour and daily schedule.

        Uses LLM to generate personalized schedule based on persona's
        lifestyle, traits, and current focus.
        """
        date_str = turkce.date_text(self.scratch.curr_time, year=True)

        # Call LLM to generate personalized daily plan
        day_plan = await self.unified_client.plan_day(date_str)

        error = getattr(self.unified_client, "last_error", None)
        if isinstance(error, str) and error:
            # The call failed: no plan to remember. The default program is set once, on
            # the first try; a later failed try must not reset what the day has become.
            if first_try:
                self._set_default_schedule()
            return

        errand = town_errand(self.scratch) if town_places.active().sectors else None
        if day_plan.parse_errors or not day_plan.schedule:
            self._set_default_schedule()
            # The plan's own goals are still the persona's (an empty list
            # left them with nothing to do but the template)
            self.scratch.daily_req = list(day_plan.daily_goals or [])
        else:
            self.scratch.wake_up_hour = day_plan.wake_up_hour
            self.scratch.daily_req = day_plan.daily_goals
            schedule = [
                [activity, duration] for activity, duration in day_plan.schedule
            ]
            self.scratch.f_daily_schedule = schedule
            self.scratch.f_daily_schedule_hourly_org = schedule[:]
        if errand:
            # A town resident's errand is part of every day, the model's goals or not
            goals = list(self.scratch.daily_req or [])
            if _fold(errand) not in {_fold(g) for g in goals}:
                self.scratch.daily_req = goals + [errand]

        # Add plan to memory
        thought = f"Bugünkü planım ({date_str})"
        if self.scratch.daily_req:
            goals_summary = ", ".join(self.scratch.daily_req[:3])
            thought += f": {goals_summary}"

        created = self.scratch.curr_time
        expiration = self.scratch.curr_time + datetime.timedelta(days=30)
        s, p, o = (
            self.scratch.name,
            "plan",
            turkce.date_text(self.scratch.curr_time),
        )
        keywords = set(["plan", "daily", "schedule"])
        self.a_mem.add_thought(
            created, expiration, s, p, o, thought, keywords, 5, thought, None
        )

    def _set_default_schedule(self):
        """Set a default schedule when LLM planning fails. A town resident's is built in
        code from the shifts and the errand (town_schedule); the errand stays a goal."""
        town = town_schedule(self.scratch)
        if town is not None:
            self.scratch.f_daily_schedule = town
            self.scratch.f_daily_schedule_hourly_org = [list(x) for x in town]
            return
        # Turkish like every other plan; English labels leaked into speech
        default_schedule = [
            ["uyku", 420],  # Until 7am
            ["uyanıp hazırlanma", 60],
            ["kahvaltı", 30],
            ["kendi işleri", 180],
            ["öğle yemeği", 60],
            ["öğleden sonra kendi işleri", 180],
            ["dinlenme", 120],
            ["akşam yemeği", 60],
            ["akşam vakti", 120],
            ["yatmaya hazırlık", 30],
            ["uyku", 180],
        ]
        self.scratch.f_daily_schedule = default_schedule
        self.scratch.f_daily_schedule_hourly_org = default_schedule[:]
        self.scratch.daily_req = []

    def _process_step_response(
        self, step_response: StepResponse, maze, personas, nearby_personas=None
    ):
        """
        Process the StepResponse from unified_client.step() and return execution tuple.

        This handles:
        - Updating scratch with new action details
        - Processing social decisions (conversations)
        - Resolving location names to tile coordinates
        - Storing any thoughts in memory
        - Returning the execution tuple (next_tile, pronunciatio, description)

        Args:
            nearby_personas: List of (name, activity_key) tuples of personas actually nearby.
                            Used to validate social targets.
        """
        social = step_response.social
        self._stance_now = self._settle_stance(social)
        self._stance_text = social.conversation_line if self._stance_now else None
        self._left_conversation = None  # stored by this step's sync or never
        self._leaving_talk = self._stepping_away = False

        # Handle "continuing" flag - stay in place, keep doing what we're doing
        if step_response.continuing:
            # Store any thoughts from the response
            self._store_thoughts(step_response.thoughts)
            self._keep_going(step_response.action)

            # Handle social even when continuing (might want to respond to someone)
            next_tile = self._process_continuing_social(
                social, nearby_personas, personas, maze
            ) or self._walk_up_step()

            # Return current position with current action
            curr_emoji = self.scratch.act_pronunciatio or "💭"
            curr_desc = self.scratch.act_description or turkce.idle_text(self.name)
            curr_address = self.scratch.act_address or ""
            return (next_tile or self.scratch.curr_tile, curr_emoji,
                    f"{curr_desc} @ {curr_address}")

        # Handle parse errors - fall back to idle if we got nothing useful
        if not step_response.action:
            return self._create_idle_execution()

        action = step_response.action

        # Get current world for address construction
        tile_info = maze.access_tile(self.scratch.curr_tile)
        curr_world = tile_info.get("world", "")

        # Build the action address (world:sector:arena:object)
        act_address = (
            f"{curr_world}:{action.sector}:{action.arena}:{action.game_object}"
        )
        act_address = self._said_destination(action.description, act_address, maze)
        act_address, action.description = work.closed_door(
            self.scratch, act_address, action.description)
        action.description = self._empty_shop_caption(action.description, act_address, personas)
        kept_toilet = self._kept_toilet_walk(action, act_address, social, maze)
        toilet = bool(kept_toilet) or needs.toilet_trip(action.description, act_address)
        if kept_toilet:
            act_address = kept_toilet
        elif toilet:
            nearest = self._nearest_toilet(act_address, maze, action.description)
            # The words follow the address (run 18: "yurttaki doğu tuvaletine" to the cafe's)
            action.description = needs.toilet_caption(action.description, act_address, nearest)
            if nearest.split(":")[1:2] != act_address.split(":")[1:2]:
                # "yurda varıp" is not written for the cafe's toilet (hakem-kosu24 #4)
                action.description = ARRIVE_FIRST_RE.sub("", action.description, count=1)
            self._note_trip(action.description, nearest, maze)
            act_address = nearest
        if self._slot_waits(social, toilet, action, act_address, maze,
                            self._in_earshot(nearby_personas, maze, personas)):
            self._store_thoughts(step_response.thoughts)
            s = self.scratch
            return (s.curr_tile, s.act_pronunciatio or "💭",
                    f"{s.act_description or ''} @ {s.act_address or ''}")
        own_address = act_address
        act_address = self._kept_departure(act_address, toilet, social, maze)
        act_address = self._kept_walk(action, own_address, act_address, toilet, social, maze,
                                      nearby_personas)
        self._keep_promises(action.description)

        # Validate social target is actually within earshot (seeing someone 8
        # tiles away is not enough: such lines were dropped after the move)
        nearby_names = self._in_earshot(nearby_personas, maze, personas)
        self._approaching = None  # a new decision replaces any walk towards someone
        was_with = self.scratch.chatting_with

        # Process social decisions - build chat data if conversation is happening
        chatting_with = None
        chat = None
        chatting_with_buffer = None
        chatting_end_time = None
        approach = None

        # Normalize target to a list for uniform handling
        targets = []
        if social.target:
            if isinstance(social.target, list):
                targets = social.target
            else:
                targets = [social.target]

        # Check which targets are actually nearby
        nearby_targets = [
            t for t in targets if t in nearby_names
            or (self.scratch.chatting_with == t and self._same_room(maze, personas, t))
            or (self.scratch.chatting_with == t and self._stepped_out(t, maze, personas))
        ]
        # Out of earshot: a call (on shift, or far) or a walk over (persona._calls)
        on_call = self._phoning()
        phone_to, missed = self._phone_line(social, targets, nearby_targets, personas)
        # face to face, or no talk, ends a call; a refused second call does not
        self._phone_with = phone_to or (on_call if missed and on_call not in targets else None)
        if phone_to:
            nearby_targets = [phone_to]
        missing_targets = [t for t in targets if t not in nearby_targets]

        if social.wants_to_talk and targets and social.conversation_line:
            if not nearby_targets:
                # Too far to be heard: walk over to them first (not after a missed call)
                approach = None if missed else \
                    self._may_approach(next((t for t in targets if t in personas), None))
                if not approach:
                    cli.print_info(
                        f"  {self.name} wanted to talk to {targets} "
                        f"but none are nearby (ignoring)"
                    )
            else:
                if missing_targets:
                    # Some targets missing - log but continue with those present
                    cli.print_info(
                        f"  {self.name} addressing {nearby_targets} "
                        f"(missing: {missing_targets})"
                    )

                # CRITICAL: Stop walking when starting a conversation!
                # Otherwise we might walk out of range before message is delivered
                if self.scratch.planned_path:
                    self.scratch.planned_path = []
                    self.scratch.act_path_set = False

                # Starting or continuing a conversation
                # For chatting_with, use first target (primary addressee)
                chatting_with = nearby_targets[0]
                for t in nearby_targets:
                    getattr(self, "_approach_tries", {}).pop(t, None)

                # Build chat list - either append to existing or start new
                if self.scratch.chat:
                    chat = self.scratch.chat.copy()
                else:
                    chat = []

                # Add our line to the conversation
                chat.append(self._line(social.conversation_line, nearby_targets))

                # Set chatting buffer for ALL nearby targets (for vision tracking)
                chatting_with_buffer = {
                    t: self.scratch.vision_r for t in nearby_targets
                }

                # Set conversation end time based on action duration
                chatting_end_time = self.scratch.curr_time + max(
                    datetime.timedelta(minutes=action.duration_minutes), LINE_KEEPS_TALK
                )
                began = {x for x in nearby_targets if x != was_with}  # not a talk under way
                if heart.talk_short(self, nearby_targets, began) or \
                        self._stance_now in stance.CLOSES:  # a grudge, a no: the line ends it
                    chatting_end_time = self.scratch.curr_time + LINE_KEEPS_TALK

                # Print conversation to CLI
                cli.print_conversation_line(self.name, social.conversation_line)

        elif social.conversation_line and not social.wants_to_talk:
            # Just saying something (no formal conversation)
            if self.scratch.chat:
                chat = self.scratch.chat.copy()
            else:
                chat = []
            chat.append(self._line(social.conversation_line, targets or self.scratch.chatting_with))
            cli.print_conversation_line(self.name, social.conversation_line)

        if kept_toilet:
            approach = None  # the toilet first; the line waits for earshot
        farewell = self._farewell_slot(was_with, chatting_with, social, toilet, action,
                                       act_address, maze, nearby_names)
        if farewell:
            # Walking out of a talk without a word: first one step to say goodbye
            # (17:06 Klaus walked out of a three-person scene mid-line)
            # Without a talk (a guest leaving the owner's place) only the step is held
            chatting_with = was_with
            chat = list(self.scratch.chat or []) if was_with else None
            chatting_with_buffer = dict(self.scratch.chatting_with_buffer or {was_with: 1}) \
                if was_with else None
            chatting_end_time = self.scratch.curr_time + LINE_KEEPS_TALK if was_with else None
        if chatting_with is None and was_with and self._phoning() == was_with and not nearby_targets:
            # A line to a third was refused (no second call): the call we are on goes on
            chatting_with = was_with
            chat = list(self.scratch.chat or [])
            chatting_with_buffer = dict(self.scratch.chatting_with_buffer or {was_with: 1})
            chatting_end_time = self.scratch.chatting_end_time
        if chatting_with is None:
            if self.scratch.chatting_with:
                # Walking off: add_new_action wipes the chat before the server
                # could store it, so the leaver forgot the whole conversation
                self._left_conversation = (
                    self.scratch.chatting_with,
                    [list(line) for line in (self.scratch.chat or [])],
                )
            # Leaving (or not in) a conversation: drop old partners, otherwise
            # add_new_action merges them into the next chat's buffer.
            self.scratch.chatting_with_buffer = {}

        if phone_to and chatting_with == phone_to:
            action.description, action.emoji = self._phone_caption(phone_to, was_with), "📱"
        # Update scratch with the new action
        self.scratch.add_new_action(
            action_address=act_address,
            action_duration=action.duration_minutes,
            action_description=action.description,
            action_pronunciatio=action.emoji,
            action_event=action.event,
            chatting_with=chatting_with,
            chat=chat,
            chatting_with_buffer=chatting_with_buffer,
            chatting_end_time=chatting_end_time,
            act_obj_description=None,
            act_obj_pronunciatio=None,
            act_obj_event=(None, None, None),
        )
        # add_new_action only resets act_path_set: the old walk's path stayed and pinned
        # Maria to [76,26] with nothing to walk (run 16, 17:00-17:21)
        self.scratch.planned_path = []

        # Store any thoughts from the response
        self._store_thoughts(step_response.thoughts)

        # If starting a conversation, stay in place instead of walking away
        # The conversation takes priority over the action destination
        goes_to = None if chatting_with or approach or social.conversation_line else \
            self._named_nearby(action.description, nearby_personas, personas)
        # A walk to the toilet with a line ("Bir dakika, tuvalete gideceğim") is
        # a short leave: Klaus said it three times and moved zero tiles.
        stepping_away = bool(chatting_with) and toilet and not self._leaving_talk \
            and not self._at_destination(act_address, maze)
        if stepping_away:
            self._leaving_talk = self._stepping_away = True
        if chatting_with and not farewell and not toilet and is_travel(action.description) \
                and self._leaves_room(act_address, maze) \
                and not any(_goes_to(t, action.description) for t in nearby_targets):
            # "Teşekkürler Isabella!" with "kafeden çıkıp yurda dönüyor" is a
            # goodbye too: Maria sat pinned to her table for 41 minutes. "Odamdan
            # kitabı alıp hemen geliyorum" is a short leave, like the toilet.
            back = not self._leaving_talk and emotions.coming_back(social.conversation_line)
            self._leaving_talk = True
            self._stepping_away = self._stepping_away or back
        if farewell:
            self.scratch.planned_path = []
            self.scratch.act_path_set = False
            next_tile = self.scratch.curr_tile
        elif chatting_with and self._leaving_talk:
            # A goodbye: the line is delivered this step, then the speaker
            # walks off (Klaus said goodbye and sat pinned for 15 minutes)
            self._walking_up = None
            self.scratch.chatting_with = None
            next_tile = self._resolve_location_to_tile(act_address, maze, personas)
            self.scratch.chatting_with = chatting_with
            self._note_departure(maze)
        elif chatting_with:
            self._chat_action = self.scratch.act_start_time  # this action is the talk
            # Whoever starts a talk from across the room walks up next to the
            # other one; talkers stood 3-5 tiles apart in 4 of 6 talks.
            walking_on = getattr(self, "_walking_up", None) == chatting_with
            if (was_with != chatting_with or walking_on) and not phone_to \
                    and self._far_from(chatting_with, personas):
                next_tile = self._walk_up(chatting_with, maze, personas)
            else:
                self._walking_up = None
                next_tile = self.scratch.curr_tile
        elif approach:
            next_tile = self._approach(approach, maze, personas)
        elif goes_to:
            next_tile = self._approach(goes_to, maze, personas)
        else:
            # Resolve location to tile coordinates (adapted from execute.py)
            next_tile = self._resolve_location_to_tile(act_address, maze, personas)

        # Build description string
        description = f"{action.description} @ {act_address}"

        return (next_tile, action.emoji, description)

    def _settle_stance(self, social):
        """The declared stance of this answer's line, made consistent with the bond to the one
        spoken to and the temperament (persona/stance.py); None without a line or a stance."""
        raw = getattr(social, "stance", None)
        if not raw or not social.conversation_line:
            return None
        target = social.target[0] if isinstance(social.target, list) and social.target \
            else social.target if isinstance(social.target, str) else self.scratch.chatting_with
        try:
            rel = emotions.relation(self, target) if target else None
        except (AttributeError, KeyError, TypeError):
            rel = None
        rel = rel or {}
        touchy = (getattr(self.scratch, "temperament", None) or {}).get("negative_sensitivity", 1.0)
        social.stance = stance.settle(
            raw, float(rel.get("resentment") or 0.0), float(rel.get("affection") or 0.0),
            float(touchy), almanac._draw("stance", self.name, target, self.scratch.curr_time))
        return social.stance

    def _line(self, text, to=None):
        """Our own chat line: [speaker, line, addressee]; starts the LINE_GAP.

        The addressee is kept so a group talk is labelled by who was spoken
        to, not by whoever the speaker first talked with. A goodbye marks
        the speaker as leaving (ReverieServer ends their part of the talk).
        """
        self._last_spoke_at = self._last_line_at = self.scratch.curr_time
        if isinstance(to, (list, tuple, set)):
            to = ", ".join(t for t in to if t)
        self._note_own_line(text or "", to or self.scratch.chatting_with)
        money.served(self.scratch, text or "", to or self.scratch.chatting_with)
        money.ordered(self.scratch, text or "", to or self.scratch.chatting_with)
        self._note_order(text)
        money.declined(self.scratch, text or "", to or self.scratch.chatting_with)
        # "İyi akşamlar" opening a talk is a greeting, not a goodbye: only those
        # who have spoken in this talk can be said goodbye to ("İyi günler
        # Klaus, hoş geldin!" in Isabella's talk with Maria ended that talk)
        speakers = {e[0] for e in self.scratch.chat or [] if e and e[0] != self.name}
        addressees = [t.strip() for t in (to or "").split(",") if t.strip()]
        self._said_to = (self.scratch.curr_time, set(addressees))  # (move: unsaid)
        heard_by = set(addressees) or {self.scratch.chatting_with} - {None}  # (_note_said)
        self._said_times = (getattr(self, "_said_times", None) or [])[-SAID_TIMES_KEPT:] + [
            (self.scratch.curr_time, heard_by)]
        answered = all(a in speakers for a in addressees) if addressees else bool(speakers)
        if emotions.is_farewell(text):
            self._said_bye_at = self.scratch.curr_time  # no second goodbye slot (_farewell_slot)
            if answered:
                self._leaving_talk = True
        if text and text == getattr(self, "_stance_text", None):  # for the conversation record
            self._stances = {**dict(list((getattr(self, "_stances", None) or {}).items())[
                -STANCES_KEPT + 1:]), text: self._stance_now}
        return [self.name, text, to] if to else [self.name, text]

    def _note_order(self, text):
        """Our line just became our order in someone's place: scratch.orders [(at, owner,
        text)], for both sides' day ledger ("sütsüz latte" survives a compaction)."""
        s = self.scratch
        for place, guests in money._guests.items():
            entry = guests.get(self.name)
            owner = money.OWNERS.get(place)
            if entry and owner and text and entry.get("order") == text and s.curr_time:
                s.orders = ((getattr(s, "orders", None) or [])
                            + [(s.curr_time, owner, " ".join(text.split()))])[-money.LEDGER_MAX:]
                return

    def _note_own_line(self, text, to):
        """Promises, invitations and answers to an invitation in our own line.

        scratch.promises: [{what, to, at, done, reminded}]; scratch.invites:
        {name: {at, answer, heard}} (who we invited); scratch.invited_by: {name: {at,
        line, reply}} (who invited us). The prompt shows them (TODAY SO FAR).
        """
        s = self.scratch
        now = s.curr_time
        if not now or not text:
            return
        names = [t.strip() for t in str(to or "").split(",") if t.strip()]
        invited_by = getattr(s, "invited_by", None) or {}
        answering = set()  # a line that answers an invitation is not one
        for who, inv in invited_by.items():
            if inv.get("reply") is None and (not names or who in names):
                inv["reply"] = " ".join(text.split())[:60]
                answering.add(who)
        s.invited_by = invited_by
        for who in names:
            if self._cancel_appointment(text, who):
                self._tell_cancelled(who, text)
            self._note_appointment(text, self.name, who)
        note_told(s, text, names)
        bed = next((x.strip() for x in re.findall(r"[^.!?]+[.!?]*", text) if BED_RE.search(x)),
                   None)
        if bed:
            s.said_bed = (now, " ".join(bed.split()))
        if HAND_OVER_RE.search(text):
            self._keep_promises(text, names, HAND_OVER_RE)
        invited = [w for w in names if w not in answering and _invites(text, w)]
        if invited:
            invites = getattr(s, "invites", None) or {}
            # Each invite counts from its own time: the 11:14 coffee kept the 19:05 game
            # evening "unasked" all evening (inceleme-b18 #1)
            for who in invited:
                # An answer given just before (INVITE_EARLIER) stays until a new one: run 27,
                # Isabella's 09:56 "Gelirsen kekin yarısı hâlâ senin" wiped Maria's 09:55
                # reply, TODAY said "henüz cevap vermedi" and she felt unanswered at 10:05.
                # The 11:14 coffee's yes is no answer to the 19:05 game (inceleme-b18 #1).
                prev = invites.get(who) or {}
                kept = {k: prev[k] for k in ("answer", "reply", "replied_at") if k in prev} \
                    if prev.get("replied_at") and now - prev["replied_at"] <= INVITE_EARLIER \
                    else {}
                invites[who] = {"at": now, "answer": None, "heard": 0, **kept}
            s.invites = invites
        elif INVITE_WORD_RE.search(text) or INVITE_YOU_RE.search(text):
            pass  # about an invitation, not a promise ("Davetin için sağ ol, getiririm")
        elif (_promises(text) and not LATER_DAY_RE.search(text)
              and not (MAYBE_RE.search(text) or DECLINE_RE.search(text)
                       or NOT_PROMISE_RE.search(text))
              # "Tamam, uğrarım" to an invitation is its answer (invited_by), no errand now
              and not (answering and not _promises(TELL_OR_VISIT_RE.sub(" ", text)))):
            to = names[0] if names else None
            kept = getattr(s, "promises", None) or []
            # One open promise a person: the cookies were promised again and again
            if any(not p["done"] and p.get("to") == to and p["at"].date() == now.date()
                   for p in kept):
                return
            promise = {"what": " ".join(text.split())[:80], "to": to,
                       "at": now, "done": False, "reminded": False}
            s.promises = (kept + [promise])[-10:]

    def _hear_social(self, entries):
        """Invitations to us, and answers to our invitations, in lines we just heard."""
        s = self.scratch
        now = s.curr_time
        if not now:
            return
        invites = getattr(s, "invites", None) or {}
        invited_by = getattr(s, "invited_by", None) or {}
        for entry in entries:
            speaker, text = entry[0], str(entry[1])
            to = str(entry[2]) if len(entry) > 2 and entry[2] else ""
            # The answer is the invitee's own line among the next few: "Hayır, kahve
            # istemem" ten lines later read as a refusal
            answering = False
            for who, inv in invites.items():
                # An answer kept from before a second invitation (_note_own_line) is not
                # this one's
                answered = inv["answer"] is not None \
                    and inv.get("replied_at", inv["at"]) >= inv["at"]
                if answered or inv.get("heard", 0) >= INVITE_ANSWER_LINES:
                    continue
                inv["heard"] = inv.get("heard", 0) + 1
                if who == speaker:
                    inv["answer"] = _answer(text) or inv["answer"]
                    # What they said, for the day's ledger ("Yarın geleceğim")
                    inv["reply"], inv["replied_at"] = " ".join(text.split()), now
                    answering = True
            if self.name in to:  # a line to the group calls off nobody's (inceleme-b20 #10)
                self._cancel_appointment(text, speaker)
            if not to or self.name in to:
                self._note_appointment(text, speaker, speaker)
            if (not to or self.name in to) and THANKS_RE.search(text):
                self._keep_promises(text, [speaker], THANKS_RE)
            if not answering and (not to or self.name in to) and _invites(text, self.name):
                invited_by[speaker] = {"at": now, "line": text, "reply": None}
        s.invites, s.invited_by = invites, invited_by

    def _keep_promises(self, description, to=None, pattern=GIVE_RE):
        """An action handing over what a promise named keeps that promise.

        Within PROMISE_KEPT_WITHIN, handing anything to the one promised keeps
        it too: "Hemen getireceğim" names no thing, "Bu benden ikram" another.
        to: only promises made to these people (a line handing it over, or
        their thanks for it); pattern: what the text must say.
        """
        if not pattern.search(description or ""):
            return
        now = self.scratch.curr_time
        for promise in getattr(self.scratch, "promises", None) or []:
            if promise["done"] or (to and promise.get("to") not in to):
                continue
            words = (promise.get("to") or "").split()
            first = words[0] if words else ""
            skip = {_low(first)[:4]} if first else set()
            things = _things(promise["what"], skip)
            soon = bool(now) and now - promise["at"] <= PROMISE_KEPT_WITHIN
            to_them = bool(first) and re.search(rf"\b{re.escape(first)}", description, re.I)
            if things & _things(description, skip) or (soon and (to_them or not things)):
                promise["done"], promise["done_at"] = True, now  # the ledger's "gave"

    def _note_appointment(self, text, speaker, other):
        """A time and place said by one of us and taken up by the other: an appointment.

        `speaker` said `text`; `other` is the one we would meet. An offer
        ("beşte Hobbs'ta... istersen") waits APPOINTMENT_ANSWER for the other to
        name it too or agree; an agreeing line that names it is one by itself.
        scratch.appointments: [{at, place, with, made, met, passed}].
        """
        s = self.scratch
        now = s.curr_time
        if not now or not other or other == self.name:
            return
        tree = getattr(getattr(self, "s_mem", None), "tree", None) or {}
        sectors = [sector for world in tree.values() if isinstance(world, dict)
                   for sector in world if sector]
        here = self._sector_of(speaker)
        found = _appointment(text, now, sectors, here) \
            or self._plan_offer(text, speaker, other, sectors)
        # Unanswered offers go stale for everyone: an unrelated "tamam" took one up
        offers = {k: o for k, o in (getattr(s, "appointment_offers", None) or {}).items()
                  if now - o["made"] <= APPOINTMENT_ANSWER}
        offer = offers.get(other)
        if not found and offer and offer["by"] != speaker:
            # Run 18: "Altıda mı? Tamam." names an hour, the invitation named the place
            found = _appointment(text, now, sectors, here, place=offer["place"])
        known = None
        # The partner's last line was about the plan: "Bu akşam oyun hâlâ var mı?" and
        # "Dokuzdan sonra olur" is its answer. scratch.plan_lines: {other: {speaker: (at,
        # about the plan)}}, each one's last line in our talk with `other`
        lines = (getattr(s, "plan_lines", None) or {}).get(other) or {}
        answers_plan = any(by != speaker and plan and now - at <= APPOINTMENT_ANSWER
                           for by, (at, plan) in lines.items())
        s.plan_lines = {**(getattr(s, "plan_lines", None) or {}),
                        other: {**lines, speaker: (now, _about_plan(text))}}
        if not found:
            # Run 19, 16:52: "Oyun için belki dokuzdan sonra" moves today's game: the
            # hour without a place takes the booked one's place, as an offer only. Only
            # an hour in a sentence about the plan, or in an answer to one (inceleme-b24 #1)
            known = next((a["place"] for a in getattr(s, "appointments", None) or []
                          if a["with"] == other and not a.get("cancelled")
                          and a["at"].date() == now.date()), None)
            about = text if answers_plan else " ".join(
                x for x in re.findall(r"[^.!?]+[.!?]*", text) if _about_plan(x))
            found = known and about and _appointment(about, now, sectors, here, place=known)
        maybe = MAYBE_RE.search(text)
        if DECLINE_RE.search(text):
            offers.pop(other, None)
        elif maybe and not found:
            # Run 19, 11:15: "belki bir tur atarız" and four minutes later "Tamam, bir
            # tur": a maybe keeps the offer open for its yes
            pass
        elif offer and offer["by"] != speaker and not maybe \
                and (found or ACCEPT_RE.search(text)):
            when, place = found or (offer["at"], offer["place"])
            offers.pop(other, None)
            # "Akşam Lena'yı arayacağım, ondan önce bitirirsek olur": yes, on a condition
            condition = _condition(text)
            self._add_appointment(when, place, other, asked_by=offer["by"],
                                  part=offer.get("part") or _day_part(text),
                                  condition=condition, cond_by=speaker if condition else None)
        elif found and ACCEPT_RE.search(text) and "?" not in text and not maybe and not known:
            self._add_appointment(*found, other, asked_by=speaker, part=_day_part(text))
        elif found:
            offers[other] = {"at": found[0], "place": found[1], "by": speaker, "made": now,
                             "part": _day_part(text) if not APPOINTMENT_RE.search(text)
                             else None}
        s.appointment_offers = offers

    def _sector_of(self, name):
        """The sector `name` (we, or someone in town) is in by their action's address:
        "burada" in their line ("bu akşam altı gibi burada", run 18), or None."""
        who = self if name == self.name else _town.get(name)
        parts = (getattr(getattr(who, "scratch", None), "act_address", None) or "").split(":")
        return parts[1] if len(parts) > 1 and parts[1] else None

    def _plan_offer(self, text, speaker, other, sectors=()):
        """(when, place) of the inviter's plan slot with the invitee that `text` asks
        about, or None: "Klaus, bu akşam oyun gecesine gelir misin?" against Maria's
        17:45 "Klaus ve arkadaşlarıyla oyun gecesi" (run 14: no hour, no place, so no
        appointment; she waited alone). Read on both sides: the hearer reads the
        speaker's plan.

        Only an invitation, and only one that fits the slot by its day part or by a
        word other than a place: "Maria, kafede bir şey daha ister misin?" against
        "Maria ve Klaus'la kafede sohbet etmek" and a "Tamam" booked the evening
        (inceleme-b14 #4)."""
        now = self.scratch.curr_time
        mine = speaker == self.name
        invitee = other if mine else self.name
        inviter = self if mine else _town.get(speaker)
        s = getattr(inviter, "scratch", None)
        if s is None or not _invites(text, invitee):
            return None
        skip = {_low(n.split()[0])[:4] for n in (speaker, other, self.name) if n}
        skip |= {_low(w)[:4] for place in (*PLACE_KINDS, *sectors) for w in place.split()}
        part = _day_part(text)
        # ... or the inviter's own evening slot to share (run 16: nobody met after 17:26)
        for plan in planned_with(s, invitee, now) + open_evening(s, invitee, now):
            hour = plan["start"].hour
            fits = (part == "akşam" and hour >= 17) or (part == "sabah" and hour < 12) \
                or (part in ("öğlen", "öğleyin") and 11 <= hour < 15)
            if not fits and not (_things(text, skip) & _things(plan["task"], skip)):
                continue
            place = (_place(text, sectors) or _place(plan["task"], sectors)
                     or _place_of(getattr(s, "living_area", None))
                     or _place_of(getattr(s, "act_address", None)))
            if place:
                return max(plan["start"], now.replace(second=0, microsecond=0)), place
        return None

    def _add_appointment(self, when, place, other, asked_by=None, part=None, condition=None,
                         cond_by=None, mirror=True):
        """scratch.appointments: [{at, place, with, made, met, passed, asked_by, part,
        condition, cond_by, cond_keys, cond_seen, cond_met}] (condition: a yes on it).

        Written on `other` too when they are in town (mirror): run 19, Maria's 11:14 game
        was hers and never Klaus's. The same one already there is left as it is."""
        partner = _town.get(other) if mirror else None
        if partner is not None and partner is not self and hasattr(partner, "_add_appointment") \
                and getattr(partner, "scratch", None) is not None:
            same = any(a["with"] == self.name and a["at"] == when and a["place"] == place
                       and not a.get("cancelled")
                       for a in getattr(partner.scratch, "appointments", None) or [])
            if not same:
                partner._add_appointment(when, place, self.name, asked_by=asked_by, part=part,
                                         condition=condition, cond_by=cond_by, mirror=False)
        s = self.scratch
        kept = [a for a in getattr(s, "appointments", None) or []
                if a["at"].date() == when.date() and a["with"] != other]
        kept.append({"at": when, "place": place, "with": other, "made": s.curr_time,
                     "met": False, "passed": False, "asked_by": asked_by, "part": part,
                     "condition": condition, "cond_by": cond_by,
                     "cond_keys": _condition_keys(condition, (self.name, other))
                     if condition else set(), "cond_seen": None, "cond_met": None})
        s.appointments = kept[-APPOINTMENTS_KEPT:]

    def _cancel_appointment(self, text, other):
        """A line calling off today's meeting with `other` ("Bu gece oyun yok, belki
        yarın"): it is cancelled (still asked: _asked_for). The cancelled one, or None.
        Not a question ("oyun yok mu?"), not a sentence only about another day."""
        s = self.scratch
        now = s.curr_time
        if not now or not other or not text:
            return None
        def cancels(x):
            hit = CANCEL_RE.search(x) or (
                (TODAY_RE.search(x) or APPOINTMENT_RE.search(x) or DAY_PART_RE.search(x))
                and CANT_COME_RE.search(x))
            return hit and not QUESTION_RE.search(x) and (
                TODAY_RE.search(x) or not LATER_DAY_RE.search(x[:hit.start()]))

        said = [x for x in re.findall(r"[^.!?]+[.!?]*", text) if cancels(x)]
        if not said:
            return None
        found = None
        for a in getattr(s, "appointments", None) or []:
            if a["with"] == other and not a.get("cancelled") and a["at"].date() == now.date() \
                    and now <= a["at"] + APPOINTMENT_LATE:
                a["cancelled"], a["cancelled_at"] = True, now
                a["cancel_line"] = " ".join(said[0].split())
                found = a
        return found

    def _tell_cancelled(self, other, text):
        """Once per cancellation: someone else with a meeting today with either of us
        hears of it, with their own meeting (run 17: Isabella's 20:00 door with Maria;
        Maria never told her the game was off)."""
        now = self.scratch.curr_time
        cancelled = [a for a in getattr(self.scratch, "appointments", None) or []
                     if a.get("cancelled_at") == now and a["with"] == other]
        if not cancelled:
            return
        a = cancelled[0]
        line = _short_line(a.get("cancel_line") or text)
        for name, third in _town.items():
            if name in (self.name, other) or getattr(third, "scratch", None) is None:
                continue
            own = [b for b in getattr(third.scratch, "appointments", None) or []
                   if b["with"] in (self.name, other) and not b.get("cancelled")
                   and b["at"].date() == now.date() and now <= b["at"] + APPOINTMENT_LATE]
            if not own:
                continue
            b = min(own, key=lambda x: x["at"])
            partner = _first_name(b["with"])
            pair = _first_name(other if b["with"] == self.name else self.name)
            note = (f"{_genitive(partner)} {pair} ile {a['at']:%H:%M} buluşması iptal oldu "
                    f"({_first_name(self.name)}: \"{line}\"). Senin {partner} ile saat "
                    f"{b['at']:%H:%M} {_locative(b['place'])} randevun var.")
            told = getattr(third, "_cancel_told", None) or set()
            key = (self.name, other, a["at"])
            if key in told:
                continue
            third._cancel_told = told | {key}
            third._notes = (getattr(third, "_notes", None) or []) + [note]

    def _check_conditions(self):
        """Our own condition on an appointment ("Lena'yı arayacağım") is met once an
        action doing it has ended: run 13, Klaus called Lena at 18:12 and nobody moved."""
        s = self.scratch
        now, act = s.curr_time, getattr(s, "act_description", None) or ""
        for a in getattr(s, "appointments", None) or []:
            if a.get("cond_by") != self.name or a.get("cond_met") or a.get("met") \
                    or not a.get("cond_keys") or not now or a["at"].date() != now.date():
                continue
            if _things(act) & a["cond_keys"]:
                a["cond_seen"] = s.act_start_time or now
            elif a.get("cond_seen"):
                a["cond_met"] = now

    def _farewell_slot(self, was_with, chatting_with, social, toilet, action, act_address,
                       maze, in_earshot) -> bool:
        """Leaving a talk for elsewhere without a line while they still hear us: one
        step's goodbye first (once per talk). Sets the note and _farewell_due."""
        s = self.scratch
        if chatting_with or social.conversation_line or toilet \
                or not is_travel(action.description) or not self._leaves_room(act_address, maze):
            return False
        # Everyone still in earshot of a talk within COMPANY_TALK_WITHIN, and the owner
        # of the place a guest walks out of (run 14: Maria's goodbye went to Isabella
        # only; Klaus left the cafe at 17:48 without a word after 27 silent minutes)
        recent, since = self._recent_talkers()
        sector = (s.act_address or "").split(":")[1:2]
        owner = money.OWNERS.get(sector[0]) if sector else None
        host = {owner} if owner and owner != self.name else set()
        others = sorted(({e[0] for e in s.chat or [] if e and e[0] != self.name} | recent | host)
                        & set(in_earshot or ()) | ({was_with} if was_with else set()))
        if was_with and was_with not in in_earshot or not others:
            return False
        bye = getattr(self, "_said_bye_at", None)
        if not was_with and bye and s.curr_time and s.curr_time - bye < COMPANY_TALK_WITHIN:
            return False  # already said goodbye on the way out
        talk = (was_with, s.conversation_group_id) if was_with else \
            ("left", sector[0] if sector else None, since or getattr(s, "money_visit", None))
        if getattr(self, "_farewell_for", None) == talk:
            return False
        self._farewell_for = talk
        self._farewell_due = True
        names = " ve ".join(n.split()[0] for n in others)
        spoke = {e[0] for e in s.chat or [] if e and e[0] != self.name} | recent
        if was_with or set(others) & spoke:
            note = f"Yola çıkmadan önce: {names} ile hâlâ konuşuyordun. Tek satırla vedalaş "
        else:
            # Only the owner, never spoken to: no "still talking" (inceleme-b14 #9)
            note = (f"Yola çıkmadan önce: {_genitive(names)} yerinden çıkıyorsun; istersen "
                    "ona tek satırla bir şey söyle ")
        self._notes = (getattr(self, "_notes", None) or []) + [
            note + "(social.conversation_line, continuing: true), sonra yürü."]
        return True

    def _slot_waits(self, social, toilet, action, act_address, maze, in_earshot) -> bool:
        """Walking out of a live talk, without a word, for the plan's slot: not yet. The
        decision is dropped once for each line said to us; the next one walks (with a
        goodbye, _farewell_slot). Not past the talk's time, nor with a critical need.

        Run 21, 18:45:20: Maria's "bu atış benim" was still unanswered when Klaus left the
        game for his "odasında kitap okuyor" slot (hakem-kosu21 #7)."""
        s = self.scratch
        partner, chat = s.chatting_with, s.chat or []
        if not partner or partner not in (in_earshot or ()) or not chat or toilet \
                or social.conversation_line or not is_travel(action.description) \
                or not self._leaves_room(act_address, maze):
            return False
        last = chat[-1]
        to = str(last[2]) if len(last) > 2 and last[2] else ""
        if last[0] == self.name or (to and self.name not in to):
            return False
        if s.chatting_end_time and s.curr_time and s.curr_time >= s.chatting_end_time:
            return False
        if any(level >= needs.CRITICAL for level in (getattr(s, "needs", None) or {}).values()):
            return False
        if len(_things(action.description) & _things(self._next_slots())) < 2:
            return False
        key = (partner, s.conversation_group_id, tuple(last[:2]))
        if getattr(self, "_slot_held_for", None) == key:
            return False
        self._slot_held_for = key
        first = partner.split()[0]
        self._notes = (getattr(self, "_notes", None) or []) + [
            f"{first} sana az önce bir şey söyledi ve hâlâ birliktesiniz; planındaki sıradaki "
            "iş konuşma bitince de olur. Önce ona cevap ver; gerçekten gideceksen tek satırla "
            "vedalaş (social.conversation_line), sonra yürü."]
        cli.print_info(f"  {self.name} stays in the talk with {partner}: the plan's next "
                       "slot waits")
        return True

    def _recent_talkers(self):
        """({names}, created) of our last stored talk if within COMPANY_TALK_WITHIN."""
        chats = getattr(getattr(self, "a_mem", None), "seq_chat", None)
        now = self.scratch.curr_time
        if not isinstance(chats, list) or not chats or not now:
            return set(), None
        last = chats[0]  # newest first
        created = getattr(last, "created", None)
        if not isinstance(created, datetime.datetime) or now - created > COMPANY_TALK_WITHIN:
            return set(), None
        filling = getattr(last, "filling", None)
        names = {getattr(last, "object", None)} | {
            e[0] for e in (filling if isinstance(filling, list) else []) if e}
        return {n for n in names if isinstance(n, str) and n != self.name}, created

    def _stepped_out(self, name, maze=None, personas=None) -> bool:
        """`name` has gone to the toilet next door (same building): a line can wait."""
        other = personas.get(name) if personas else None
        if maze is None or other is None or not other.scratch.curr_tile \
                or not self.scratch.curr_tile:
            return False
        o = other.scratch
        if not needs.toilet_trip(o.act_description or "", o.act_address or ""):
            return False
        return self._room(maze, self.scratch.curr_tile)[:2] == self._room(maze, o.curr_tile)[:2]

    def _empty_shop_caption(self, description, address, personas):
        """`description` without the customers it serves when we stay in our own place of work
        and none is there (2026-12-08 run: "ilk müşterileri karşılıyor" in empty shops). The
        visitor standing here is a customer (work.shop_state)."""
        s = self.scratch
        here = getattr(self, "_in_building", None)
        if here is None or (address or "").split(":")[1:2] != (s.act_address or "").split(":")[1:2]:
            return description
        state = work.shop_state(s, here, lambda n: getattr((personas or {}).get(n), "scratch", None))
        out = work.empty_shop_caption(description) if state and not state[1] else description
        if out != description:
            _coerced([], "empty_shop_customers")
            cli.print_info(f"  {self.name}: customers in an empty shop dropped: {description[:50]}")
        return out

    def _people_in_room(self, maze, personas, personas_tile, building=False):
        """Others awake in our room now; the vision radius misses the far end of a cafe.
        building: in our building (sector) instead."""
        if not self.scratch.curr_tile or not hasattr(maze, "access_tile"):
            return []
        size = 2 if building else 3
        room = self._room(maze, self.scratch.curr_tile)[:size]
        if not room[size - 1]:
            return []
        out = []
        for name, other in (personas or {}).items():
            tile = (personas_tile or {}).get(name)
            if name != self.name and tile and self._room(maze, tile)[:size] == room \
                    and not needs.is_asleep(other.scratch):
                out.append(name)
        return sorted(out)

    def _note_trip(self, description, toilet, maze):
        """A toilet decided on a walk to another building, not at its end: the walk is
        kept for after it (_resume_trip). Run 24, 16:32: Klaus's walk to the dorm ended
        in the cafe's toilet and nothing took him home (hakem-kosu24 #4)."""
        s = self.scratch
        self._trip_after_toilet = None
        walk, address = s.act_description or "", s.act_address or ""
        if not is_travel(walk) or not address or ARRIVE_FIRST_RE.search(description or "") \
                or needs.toilet_trip(walk, address) or not s.curr_time \
                or address.split(":")[1:2] == toilet.split(":")[1:2] \
                or self._at_destination(address, maze):
            return
        self._trip_after_toilet = (address, s.act_pronunciatio, s.act_event, toilet,
                                   s.curr_time, s.act_duration)

    def _resume_trip(self, maze, personas):
        """The toilet of a detour done: the walk it was taken off goes on, unasked; the
        first step, or None."""
        trip = getattr(self, "_trip_after_toilet", None)
        s = self.scratch
        if not trip:
            return None
        address, emoji, event, toilet, since, minutes = trip
        if s.act_address != toilet or not s.curr_time or s.curr_time - since > TRIP_KEPT:
            self._trip_after_toilet = None  # another decision, or long ago
            return None
        if s.chatting_with or needs._held(s) \
                or (getattr(s, "needs", None) or {}).get("bladder", 0.0) >= 1:
            return None  # not done there yet
        self._trip_after_toilet = None
        sector = address.split(":")[1]
        description = f"yoluna devam edip {_dative(sector)} yürüyor"
        cli.print_info(f"  {self.name} walks on after the toilet: {sector}")
        s.add_new_action(
            action_address=address,
            action_duration=max(minutes or 0, 10),
            action_description=description,
            action_pronunciatio=emoji or "🚶",
            action_event=tuple(event) if event else (self.name, "is", "walking"),
            chatting_with=None,
            chat=None,
            chatting_with_buffer=None,
            chatting_end_time=None,
            act_obj_description=None,
            act_obj_pronunciatio=None,
            act_obj_event=(None, None, None),
        )
        s.planned_path, s.act_path_set = [], False
        tile = self._resolve_location_to_tile(address, maze, personas)
        return (tile or s.curr_tile, s.act_pronunciatio, f"{description} @ {address}")

    def _nearest_toilet(self, act_address, maze, description=""):
        """The known toilet nearest by path from here, in any building we know.

        Klaus walked 7 minutes to the "man's bathroom" with the east bathroom 8
        tiles from his bed, and 18 minutes from the library past the dorm's toilet
        to the cafe's (run 14). The chosen building stays when the plan goes
        there next, or when the decision gets there first ("yurda varıp erkek
        banyosuna gidiyor": run 24, 16:32, the cafe's was 51 tiles to the dorm's 54
        and his walk home ended in the cafe, hakem-kosu24 #4). Not in someone else's
        home. A man's/woman's bathroom is only swapped for one of the same kind or an
        unmarked one.
        """
        tiles_of = getattr(maze, "address_tiles", None)
        curr = self.scratch.curr_tile
        if not isinstance(tiles_of, dict) or not curr:
            return act_address
        parts = act_address.split(":")
        world = parts[0]
        here = self._room(maze, curr)
        tree = (getattr(getattr(self, "s_mem", None), "tree", None) or {}).get(world) or {}

        def kind(arena):
            found = re.search(r"\b(wo)?man's\b", arena or "", re.I)
            return found.group(0).lower() if found else None

        want = kind(parts[2] if len(parts) > 2 else "")
        chosen = parts[1] if len(parts) > 1 else ""
        home = (self.scratch.living_area or "").split(":")[1:2]
        private = re.compile(r"'s (house|apartment|home|room)\b|\bfamily\b|co-living", re.I)
        registry = town_places.active()

        def someone_elses(sector):
            known = registry.is_private(sector)  # None: not in the town's registry
            return bool(private.search(sector)) if known is None else known
        anywhere = [x for x in tree if x in home or not someone_elses(x)]
        toilet_obj = registry.toilet_object() or "toilet"

        def toilets(sectors):
            out = []
            for sector in dict.fromkeys(x for x in sectors if x):
                for arena, objects in (tree.get(sector) or {}).items():
                    address = f"{world}:{sector}:{arena}:{toilet_obj}"
                    if isinstance(objects, list) and toilet_obj in objects \
                            and address in tiles_of and kind(arena) in (None, want):
                        out.append(address)
            return out

        if chosen and ARRIVE_FIRST_RE.search(description or ""):
            options = toilets([chosen]) or toilets([chosen, here[1]] + anywhere)
        elif chosen and chosen.lower() in self._next_slots().lower():
            options = toilets([chosen, here[1]]) or toilets([chosen, here[1]] + anywhere)
        else:
            options = toilets([chosen, here[1]] + anywhere)
        if not options:
            return act_address
        # A toilet the map does not have ("Çınarlı Okulu:kütüphane:tuvalet", run 2026-12-09:
        # Selin was relieved at her library desk) is never kept: a real one, even unreached
        real = act_address in tiles_of and act_address.endswith(f":{toilet_obj}")
        best, best_len = (act_address if real else options[0]), None
        for address in options:
            tiles = set(tiles_of[address])
            spots = self._get_adjacent_walkable_tiles(tiles, maze) or list(tiles)
            path, _ = PathFinder(maze.collision_maze, collision_block_id, tiles) \
                .find_path_to_nearest(curr, spots)
            if path and (best_len is None or len(path) < best_len):
                best, best_len = address, len(path)
        return best

    def _next_slots(self) -> str:
        """The plan slot in progress and the next one, as one text ('' without a plan)."""
        s = self.scratch
        now = s.curr_time
        if not now:
            return ""
        minute, end, out = now.hour * 60 + now.minute, 0, []
        for item in getattr(s, "f_daily_schedule", None) or []:
            if not isinstance(item, (list, tuple)) or len(item) < 2:
                continue
            end += item[1]
            if end > minute:
                out.append(str(item[0]))
                if len(out) == 2:
                    break
        return " ".join(out)

    def _named_nearby(self, description, nearby_personas, personas):
        """Someone in sight the action goes to by name, out of talking distance, or None."""
        self._seek_question = None
        if not description:
            return None
        for name, *_ in nearby_personas or []:
            if (name in (personas or {}) and _goes_to(name, description)
                    and self._far_from(name, personas)):
                return self._may_approach(name)
        # "Yusuf'a paraları toplamasını söylüyor": said to someone in sight across the room, so
        # the walk to them comes first (no model call; the page showed it said from afar)
        for name, *_ in nearby_personas or []:
            if (name in (personas or {}) and not PHONE_RE.search(description)
                    and _addressed(name, description) and self._far_from(name, personas)):
                return self._may_approach(name, personas)
        # Someone our plan has an unasked slot with, in the building out of sight: "Klaus'un
        # odasına gidip oyun gecesini soruyor" (run 14: Maria never crossed the corridor)
        here = [n for n in getattr(self, "_in_building", None) or [] if n in (personas or {})]
        if PHONE_RE.search(description):
            return None  # a call is no walk
        for plan in unasked_plans(self.scratch, here):
            name = plan["with"]
            if _seeks(name, description) and self._far_from(name, personas):
                if self._may_approach(name):
                    # The walk is to ask: the arrival says so (_approach_is_over)
                    self._seek_question = (name, str(plan["task"]))
                    return name
                return None
        # Anyone else the action looks for in the building: to them, not to the room the
        # action names (run 17: Klaus on the sofa, Maria in the kitchen 10 tiles away)
        for name in here:
            if _looks_for(name, description) and self._far_from(name, personas):
                return self._may_approach(name)
        # ... or keeps them company or waits for them: to them, if they may be walked in
        # on (run 24, 21:43 "kanepeye oturup Maria'yı bekliyor", her two doors away)
        for name in here:
            other = personas[name]
            if _keeps_company(name, description) and self._far_from(name, personas) \
                    and getattr(other, "_approaching", None) != self.name \
                    and self._may_walk_in(name, personas):
                return self._may_approach(name, personas)
        return None

    def _is_occupiable_object(self, object_name):
        """Check if an object is one that personas should stand/sit/lie ON."""
        if not object_name:
            return False
        obj_lower = object_name.lower().strip()
        # Check exact match first
        if obj_lower in OCCUPIABLE_OBJECTS:
            return True
        # Check if any occupiable keyword is in the object name
        for occupiable in OCCUPIABLE_OBJECTS:
            if occupiable in obj_lower:
                return True
        return False

    def _get_center_tile(self, tiles):
        """Get the center tile from a set of tiles."""
        if not tiles:
            return None
        tiles_list = list(tiles)
        if len(tiles_list) == 1:
            return tiles_list[0]
        # Calculate center
        avg_x = sum(t[0] for t in tiles_list) / len(tiles_list)
        avg_y = sum(t[1] for t in tiles_list) / len(tiles_list)
        # Find the tile closest to the center
        return min(tiles_list, key=lambda t: (t[0] - avg_x) ** 2 + (t[1] - avg_y) ** 2)

    def _get_adjacent_walkable_tiles(self, object_tiles, maze):
        """
        Get walkable tiles adjacent to the object tiles.
        Returns tiles where a persona can stand to interact with the object.

        Neighbours in another room are dropped when the object's own room has
        some: Hobbs Cafe's counter borders Isabella's flat, and standing there
        put her "at the counter" inside her apartment.
        """
        adjacent = self._adjacent_walkable(object_tiles, maze)
        room = {self._room(maze, t) for t in object_tiles}
        doorways = getattr(maze, "doorways", set())  # standing there blocks the way in
        same_room = [t for t in adjacent if self._room(maze, t) in room and t not in doorways]
        return same_room or adjacent

    @staticmethod
    def _room(maze, tile):
        info = maze.access_tile(tile) or {}
        return (info.get("world", ""), info.get("sector", ""), info.get("arena", ""))

    @staticmethod
    def _open_edge(maze, tile1, tile2) -> bool:
        """Within WALK_UP_RANGE and in sight across the open edge of a building's corridor
        (a tile of no room): one space to talk in. Run 19, 20:39: Maria in the dorm
        corridor (125,51), Klaus a step into the common room (123,50), "distance: 2 tiles
        - ignoring" (run 18, 21:01 the same)."""
        a, b = Persona._room(maze, tile1), Persona._room(maze, tile2)
        if not a[1] or a[:2] != b[:2] or a == b or (a[2] and b[2]):
            return False
        if max(abs(tile1[0] - tile2[0]), abs(tile1[1] - tile2[1])) > WALK_UP_RANGE:
            return False
        sight = getattr(maze, "has_line_of_sight", None)
        return bool(sight is None or sight(tuple(tile1), tuple(tile2)))

    def _destination_tiles(self, act_address, maze):
        """(tiles, matched_address) for an address; partial matches drop the tail."""
        parts = act_address.split(":")
        for i in range(len(parts), 0, -1):
            partial = ":".join(parts[:i])
            if partial in maze.address_tiles:
                return set(maze.address_tiles[partial]), partial
        return set(), ""

    def _at_destination(self, act_address, maze):
        """Is the persona where this action happens (on/next to its object)?"""
        tiles, matched = self._destination_tiles(act_address, maze)
        if not tiles:
            return True  # nowhere to walk to
        curr = tuple(self.scratch.curr_tile)
        if curr in tiles or getattr(self, "_near_spot", None) == (act_address, curr):
            return True
        parts = matched.split(":")
        if len(parts) >= 4 and parts[3] and not self._is_occupiable_object(parts[3]):
            return curr in self._get_adjacent_walkable_tiles(tiles, maze)
        return False

    def _adjacent_walkable(self, object_tiles, maze):
        adjacent = set()
        for tile in object_tiles:
            x, y = tile
            # Check 4 cardinal directions (not diagonals)
            for dx, dy in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
                adj_x, adj_y = x + dx, y + dy
                # Check bounds
                if 0 <= adj_y < len(maze.collision_maze) and 0 <= adj_x < len(
                    maze.collision_maze[0]
                ):
                    # Check if walkable (no collision)
                    if maze.collision_maze[adj_y][adj_x] == "0":
                        # Don't include tiles that are part of the object itself
                        if (adj_x, adj_y) not in object_tiles:
                            adjacent.add((adj_x, adj_y))
        return list(adjacent)

    def _resolve_location_to_tile(self, act_address, maze, personas):
        """
        Resolve an action address to tile coordinates.

        Adapted from execute.py logic.
        """
        # If path is already set and valid, use the planned path
        if self.scratch.act_path_set and self.scratch.planned_path:
            ret = self.scratch.planned_path[0]
            self.scratch.planned_path = self.scratch.planned_path[1:]
            return ret
        self.scratch.planned_path = []  # not set for this action: an earlier one's

        # If in conversation, move towards conversation partner if not nearby
        if self.scratch.chatting_with and self.scratch.chatting_with in personas:
            partner = personas[self.scratch.chatting_with]
            partner_tile = partner.scratch.curr_tile
            dist = max(
                abs(self.scratch.curr_tile[0] - partner_tile[0]),
                abs(self.scratch.curr_tile[1] - partner_tile[1]),
            )
            # If more than 2 tiles away, move towards partner
            if dist > 2:
                path_finder = PathFinder(maze.collision_maze, collision_block_id)
                path = path_finder.find_path(self.scratch.curr_tile, partner_tile)
                if path and len(path) > 1:
                    self.scratch.planned_path = path[1:]
                    self.scratch.act_path_set = True
                    return path[1]

        # Check if we're already at the target location - stay in place
        # This prevents unnecessary movement when doing the same activity
        from persona.prompt_template.claude_structure import DEBUG_VERBOSITY

        if DEBUG_VERBOSITY >= 2:
            print(f"    [LOC] {self.name}: tile={self.scratch.curr_tile} target='{act_address}'")

        if self._at_destination(act_address, maze):
            # Already at the target location - stay in place
            if DEBUG_VERBOSITY >= 2:
                print(f"    [LOC] {self.name}: Already at target, staying in place")
            return self.scratch.curr_tile

        # Check for special address types (these use basic pathfinding)
        if "<persona>" in act_address:
            # Moving to interact with another persona
            target_name = act_address.split("<persona>")[-1].strip()
            if target_name in personas:
                target_tile = personas[target_name].scratch.curr_tile
                pf = PathFinder(maze.collision_maze, collision_block_id)
                path = pf.find_path(self.scratch.curr_tile, target_tile)
                if len(path) > 1:
                    self.scratch.planned_path = path[1:]
                    self.scratch.act_path_set = True
                    return path[1] if len(path) > 1 else path[0]
            return self.scratch.curr_tile

        if "<waiting>" in act_address:
            # Waiting in place
            return self.scratch.curr_tile

        if "<random>" in act_address:
            # Random location within area
            clean_address = ":".join(act_address.split(":")[:-1])
            act_address = clean_address

        # Standard location resolution (partial matching drops an unknown object)
        object_tiles, matched = self._destination_tiles(act_address, maze)

        if not object_tiles:
            # Fallback: stay in place
            return self.scratch.curr_tile

        # Object name from the address that matched: an unknown object
        # ("...:room:yatak") means "somewhere in the room", not next to it.
        parts = matched.split(":")
        object_name = parts[3] if len(parts) >= 4 else ""

        # Determine target tiles and pathfinding strategy based on object type
        is_occupiable = self._is_occupiable_object(object_name)

        doorways = getattr(maze, "doorways", set())
        if not object_name:
            # A room (or bigger): any walkable tile inside it, not its doorway
            target_tiles = [
                t for t in object_tiles
                if maze.collision_maze[t[1]][t[0]] == "0" and t not in doorways
            ] or list(object_tiles)
            extra_blocked = set()
        elif is_occupiable:
            # For beds, sofas, etc. - every object tile is a spot (a shared
            # bed has room for two); prefer the center, then nearby tiles
            center = self._get_center_tile(object_tiles)
            target_tiles = sorted(
                object_tiles,
                key=lambda t: (abs(t[0] - center[0]) + abs(t[1] - center[1]), t),
            )
            # No extra blocked tiles - can walk onto the object
            extra_blocked = set()
        else:
            # For other objects - find adjacent walkable tiles
            adjacent_tiles = self._get_adjacent_walkable_tiles(object_tiles, maze)
            if adjacent_tiles:
                target_tiles = adjacent_tiles
                # Block the object tiles so we don't path through them
                extra_blocked = object_tiles
            else:
                # Fallback to object tiles if no adjacent walkable tiles found
                target_tiles = list(object_tiles)
                extra_blocked = set()

        # Collect other personas' current positions to avoid
        other_persona_tiles = set()
        for name, persona in personas.items():
            if name != self.name and persona.scratch.curr_tile:
                other_persona_tiles.add(tuple(persona.scratch.curr_tile))

        if is_occupiable:
            # Occupied spots are blocked below, so drop them before choosing
            target_tiles = [
                t for t in target_tiles if tuple(t) not in other_persona_tiles
            ][:4]
        elif len(target_tiles) > 4:
            # Sample a few target tiles and pick the closest unoccupied one
            target_tiles = random.sample(target_tiles, 4)

        # Filter out tiles occupied by other personas
        unoccupied_tiles = [
            t for t in target_tiles if tuple(t) not in other_persona_tiles
        ]
        if unoccupied_tiles:
            target_tiles = unoccupied_tiles

        def plan(people):
            """Path with `people` tiles blocked (and the object's, unless that cuts it off)."""
            if is_occupiable:
                # Take the first reachable spot in center-first order
                finder = PathFinder(maze.collision_maze, collision_block_id,
                                    extra_blocked | people)
                for tile in target_tiles:
                    found = finder.find_path(self.scratch.curr_tile, tile)
                    if found:
                        return found
                return []
            # Find path to nearest target tile
            found, _ = PathFinder(maze.collision_maze, collision_block_id,
                                  extra_blocked | people).find_path_to_nearest(
                self.scratch.curr_tile, target_tiles)
            if not found and extra_blocked:
                # The object's tiles are floor and the only way in (the stairs
                # from Isabella's flat land on the cafe counter): cross them.
                found, _ = PathFinder(maze.collision_maze, collision_block_id, people) \
                    .find_path_to_nearest(self.scratch.curr_tile, target_tiles)
            return found

        # Other personas are blocked so we don't path through them ...
        path = plan(other_persona_tiles)
        if not path and other_persona_tiles:
            # ... unless they cut the way off: run 2026-12-09, Yusuf stood on the one-tile
            # corridor of the bakery and Hasan could not reach its toilet for 32 minutes.
            # People pass each other there; only a spot someone stands on stays taken.
            path = plan(other_persona_tiles & {tuple(t) for t in target_tiles})

        if not path and object_name:
            # Every spot next to the object is taken or cut off (Isabella stood
            # on the only tile in front of the counter, so Maria never left her
            # table): go as near to it as the room allows.
            path = self._path_near(object_tiles, matched, maze, other_persona_tiles)
            if path:
                self._near_spot = (act_address, tuple(path[-1]))

        if path and len(path) > 1:
            self.scratch.planned_path = path[1:]
            self.scratch.act_path_set = True
            # A new walk (also a resumed one) ends in its own arrival: Klaus sat
            # 10 minutes under a walk label after an interrupted walk (_walk_is_over)
            self._walk_over_for = self._walk_over_asked = None
            return path[1]

        return self.scratch.curr_tile

    def _path_near(self, object_tiles, matched, maze, blocked):
        """Path to the reachable free tile of the object's room nearest to the object."""
        room = maze.address_tiles.get(":".join(matched.split(":")[:3])) or set()
        doorways = getattr(maze, "doorways", set())
        free = [t for t in room if maze.collision_maze[t[1]][t[0]] == "0"
                and t not in object_tiles and t not in doorways and tuple(t) not in blocked]

        def gap(t):
            return min(max(abs(t[0] - o[0]), abs(t[1] - o[1])) for o in object_tiles)

        finder = PathFinder(maze.collision_maze, collision_block_id, set(blocked) | set(object_tiles))
        for d in sorted({gap(t) for t in free})[:4]:
            path, _ = finder.find_path_to_nearest(self.scratch.curr_tile,
                                                  [t for t in free if gap(t) == d])
            if path:
                return path
        return []

    def _store_thoughts(self, thoughts):
        """
        Store thoughts from StepResponse into associative memory.
        """
        for thought in thoughts:
            if not thought.content:
                continue
            if recall.refresh_near_copy(self, thought.content, thought.importance):
                continue

            created = self.scratch.curr_time
            expiration = self.scratch.curr_time + datetime.timedelta(days=30)
            s, p, o = self.scratch.name, "thought", thought.content[:50]
            keywords = set(["thought", "reflection"])

            self.a_mem.add_thought(
                created,
                expiration,
                s,
                p,
                o,
                thought.content,
                keywords,
                thought.importance,
                thought.content,
                None,
            )

    def _process_continuing_social(self, social, nearby_personas, personas, maze=None):
        """
        Process social decisions when persona is continuing their current activity.

        This allows the persona to respond in conversation even while staying in place.
        Returns the next tile when the persona walks over to someone, else None.
        """
        if not social or not social.conversation_line:
            return None

        # Validate social target is actually within earshot
        nearby_names = self._in_earshot(nearby_personas, maze, personas)

        # Normalize target to a list for uniform handling
        targets = []
        if social.target:
            if isinstance(social.target, list):
                targets = social.target
            else:
                targets = [social.target]

        # Check which targets are actually nearby
        nearby_targets = [
            t for t in targets if t in nearby_names
            or (self.scratch.chatting_with == t and self._same_room(maze, personas, t))
            or (self.scratch.chatting_with == t and self._stepped_out(t, maze, personas))
        ]

        on_call = self._phoning()
        phone_to, missed = self._phone_line(social, targets, nearby_targets, personas)
        if social.wants_to_talk and targets:
            self._phone_with = phone_to or (on_call if missed and on_call not in targets else None)
        if phone_to:
            nearby_targets = [phone_to]

        if social.wants_to_talk and targets and social.conversation_line:
            if not nearby_targets:
                far = next((t for t in targets if t in personas), None)
                if far and maze is not None and not missed:
                    return self._walk_over_for_line(far, maze, personas)
                cli.print_info(
                    f"  {self.name} wanted to talk to {targets} "
                    f"but none are nearby (ignoring)"
                )
            else:
                # Add line to existing conversation
                line = self._line(social.conversation_line, nearby_targets)
                if self.scratch.chat:
                    self.scratch.chat.append(line)
                else:
                    self.scratch.chat = [line]

                # Update chatting_with if starting new conversation
                starting = not self.scratch.chatting_with
                if starting and phone_to:
                    self.scratch.act_description = self._phone_caption(phone_to, None)
                    self.scratch.act_pronunciatio = "📱"
                if starting:
                    self.scratch.chatting_with = nearby_targets[0]
                    self.scratch.chatting_with_buffer = {
                        t: self.scratch.vision_r for t in nearby_targets
                    }
                self._keep_talking()

                cli.print_conversation_line(self.name, social.conversation_line)
                partner = self.scratch.chatting_with
                # A goodbye on the walk out of the building is said on the way: run 26,
                # 13:24:30 Maria's "ben laboratuvara kaçıyorum" walked her up to the
                # counter and the library walk "could not get there" (hakem-kosu26 #1)
                s = self.scratch
                leaving = maze is not None and hasattr(maze, "access_tile") \
                    and is_travel(s.act_description or "") \
                    and self._leaves_building(s.act_description, s.act_address, maze)
                if starting and maze is not None and not leaving and not phone_to \
                        and self._far_from(partner, personas):
                    return self._walk_up(partner, maze, personas)

        elif social.conversation_line and not social.wants_to_talk:
            # Just saying something (no formal conversation)
            line = self._line(social.conversation_line, targets or self.scratch.chatting_with)
            if self.scratch.chat:
                self.scratch.chat.append(line)
            else:
                self.scratch.chat = [line]
            cli.print_conversation_line(self.name, social.conversation_line)

    def _create_idle_execution(self):
        """
        An answer with no action goes on with the action before (what the page shows stays
        true); only a resident with none yet stands thinking.
        """
        s = self.scratch
        if s.act_description:
            return (s.curr_tile, s.act_pronunciatio or "💭",
                    f"{s.act_description} @ {s.act_address or ''}")
        return (s.curr_tile, "💭", turkce.idle_text(self.name))
