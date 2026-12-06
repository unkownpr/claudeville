"""
Money: wages while working, a daily allowance, nightly rent and paying for
what you eat out or buy in a shop. What is paid at a place someone owns
becomes that owner's income, and the owner is told who paid.
The persona sees the balance and a worry line, never the rules.
"""

import datetime
import random
import re

from persona import almanac, health, places
from persona.turkce import at_clock
from persona.turkce import fold as _fold
from persona.turkce import low as _low
from persona.needs import (
    COFFEE_NOT,
    DRINK_WORDS,
    EATING_NOW_RE,
    FOOD_WORDS,
    MEAL_GAP_MIN,
    MEAL_WORDS,
    SNACK_WORDS,
    WATER_WORDS,
    _on_site,
    after_walk,
    toilet_trip,
    fed_served,
    hunger_kind,
    is_asleep,
    is_travel,
    object_kind,
    untimed,
)
from persona.needs import matches as _matches

MEAL_PRICE = 60  # TL for a meal eaten out
DRINK_PRICE = 25  # TL for a coffee or another drink on its own
SNACK_PRICE = 20  # TL for a cookie or a slice of cake (a cookie was billed as a 60 TL meal)
PURCHASE_PRICE = 150  # TL for a shopping trip (party things, groceries)
# A glass of water is free (run 20: "Buyur suyun" was a 25 TL coffee twice)
PRICES = {"meal": MEAL_PRICE, "snack": SNACK_PRICE, "drink": DRINK_PRICE,
          "purchase": PURCHASE_PRICE, "water": 0}
COFFEE_WORDS = ("coffee", "kahve" + COFFEE_NOT)  # not "kahverengi" (brown), "kahvehane"
# "kasada ödemesini yapıyor" (run 19, three balloon trips for 0 TL)
# "balonları ... seçip ödemeye geçiyor", "aldığı balon ve kurdeleyle ... dönüyor" (run 25
# 08:39, 14:36: the balloons bought three times, paid once; hakem-kosu25 #4)
BUY_WORDS = ("buy", "purchas", "satın al", "alışveriş", "ödüyor", r"ödeme\w* yap",
             r"öde(yip|yerek)", r"ödeme\w* geç",
             # not one's own fridge or book: "buzdolabından aldığı ekmekle kahvaltı yapıyor"
             r"(?<!dolabından )(?<!dolaptan )(?<!kitaptan )\baldığı\s+[^,;.]*?\w(?:y?l[ae])\b")
# The goods a shopping trip is for (claude_structure.ERRAND_THINGS): a visit that names
# them is remembered in scratch.purchases even unbilled (_remember_goods)
GOODS_RE = re.compile(r"balon|balloon|süs|dekor|decorat|kurdele|malzeme|supplies|material",
                      re.I)
# In a shop, taking the goods is buying them: "Harvey Oak Supply Store'da ... balon ve kalp
# süsleri alıyor", "süslerini tezgâhtan alıyor" (run 19). Not a breath, a note, a choice
# still thought about, nor a queue. Nor advice, help, a basket, one's own phone or card,
# nor picking it up to look at ("eline alıp inceliyor"), inceleme-b24 #3. Nor what one
# wears or carries ("çantasını alıp kafeye geri yürüyor", "montunu alıp dışarı çıkıyor"
# were 150 TL each, inceleme-b28 #3); a book, a notebook, a laptop or one's things only
# as one's own ("defterini alıp"), "yeni bir defter alıyor" and "parti eşyaları" are bought.
SHOP_TAKE_RE = re.compile(r"\bal(ıyor|ıp|arak)\b", re.I)
NOT_BOUGHT_RE = re.compile(r"\b(nefes|not|karar|ilham|fikir|bilgi|soluk|mola|fiyat|duş|hava"
                           r"|sipariş|tavsiye|yardım|izin|cevap|haber|onay|teklif|öneri"
                           r"|eline|telefonu|kartın|sepet)\w*\s+(geri\s+)?al"
                           # Worn or carried only as one's own: "yeni bir çanta alıyor" in a
                           # shop is bought (inceleme-b29 #3), "çantasını alıp" is not
                           r"|\b(kita[pb]|defter|laptop|bilgisayar|eşya|çanta|mont|ceket|palto"
                           r"|kaban|hırka|cüzdan|şemsiye|anahtar|gözlü[kğ]|telefon)"
                           r"\w*n[ıiuü]\s+(geri\s+)?al"
                           r"|düşün|\bbekl|\bwait", re.I)
SHOP_RE = re.compile(r"market|store|shop|pharmacy|supply|bakery|mağaza|dükkan", re.I)
# Food is paid for only where it is sold: an owned place, a shop, a cafe or a pub.
# Klaus paid 60 TL in the library (run 13); his own food in the dorm or the library is free.
FOOD_SOLD_RE = re.compile(SHOP_RE.pattern + r"|cafe|kafe|\bpub\b|restaurant|lokanta", re.I)


def _is_shop(name):
    """A shop: the place registry knows the name, else SHOP_RE (a name it does not know)."""
    known = places.active().is_shop(name or "")
    return known if known is not None else bool(SHOP_RE.search(name or ""))


def _food_sold(name):
    """Food is paid for here: a shop, or a place that serves it (registry, else FOOD_SOLD_RE)."""
    reg = places.active()
    shop, food = reg.is_shop(name or ""), reg.is_food(name or "")
    if shop is None:
        return bool(FOOD_SOLD_RE.search(name or ""))
    return shop or food
# "Isabella'nın ikram ettiği tost": a treat costs the guest nothing. "ısmarla" only as the
# one treating ("kahve ısmarladım" is an order). Not someone else treating: "Klaus'un
# ısmarladığı kahve" was paid by nobody (inceleme-b30 #9); the guest still pays.
GIFT_RE = re.compile(r"ikram|hediye|bedava|ücretsiz(?!\s+değil)|on the house|for free|ısmarlıyorum|ısmarlayayım"
                     r"|ısmarladığım|ısmarlamıştım", re.I)
# A free thing that is no food, or a free denied, is no treat: run 26 12:39, "Sabır bu
# kafede bedava Maria, sandviç de birazdan hazır." made the 12:46 sandwich free
# (hakem-kosu26 #2); "bedava değil bu", "sosyoloji dersini ücretsiz veririz" (run logs).
NOT_GIFT_RE = re.compile(r"\b(?:bedava|ücretsiz)\s+değil|\bsab[ıi]r|\bsabr|\bders|\bsohbet"
                         r"|\btavsiye|\bgülümse|\bmoral|\bnasihat|\bfikir|\bkısm[ıi]", re.I)


def _gift(text):
    """A treat word (GIFT_RE) in a part of the text (_NEG_PART_RE) that frees no other thing
    and does not deny it (NOT_GIFT_RE)."""
    return any(GIFT_RE.search(part) and not NOT_GIFT_RE.search(part)
               for part in _NEG_PART_RE.split(text or ""))


# A treat said before the serving ("ödülün tezgâhta", then "Buyur Maria, kahven") holds
# for the next serving to that guest this long (entry["treat"], _note_treat)
TREAT_KEPT = datetime.timedelta(minutes=30)
# A meal is paid when it is eaten (needs.EATING_NOW_RE), not when a seat is found
# for it or it is waited for ("akşam yemeği için yer buluyor" paid for a dinner
# never served).
COFFEE_DRINKS = COFFEE_WORDS + ("americano", "latte", "espresso")
# How a coffee is had, when nothing else is named: "Buyur Klaus, yumuşak filtre" billed
# a 60 TL meal (run 18 16:15). Not "filtreliyor", "sadece", "şekerli kurabiye".
COFFEE_WAY_RE = re.compile(r"\bfiltre(?!le)|\bsade\b|\bsütlü\b|\bşekerli\b", re.I)
DRINKS = ("coffee", "a drink")  # what a served drink is called
# The owner hands it over ("Maria'ya sandviçini getiriyor", "Buyur Maria, kahven
# hazır"). An offer, an order being taken or a promise is not serving yet.
SERVE_RE = re.compile(r"getir|uzat|servis|ikram|afiyet|götür|\bserv(e|es|ing)\b"
                      r"|\bbring|\bhand(s|ing)?\b|here you go", re.I)
# Someone else brings it, not the owner: "Bardağı getirdin, sağ ol Klaus" (run 18 12:28,
# Klaus returning his cup, billed 60 TL), "bu sefer bardağı da getir". Not "getirdim".
GUEST_BROUGHT_RE = re.compile(r"\b(getir|uzat|götür)((d[ıiuü]|t[ıiuü]|m[ıiuü]ş)"
                              r"(n|n[ıiuü]z|s[ıiuü]n|s[ıiuü]n[ıiuü]z)?|in)?\b", re.I)
# "Buyur" alone offers anything: "Klaus, tuvalet boş artık, buyur" and "Hoş geldin,
# buyur otur" charged 60 TL. Serving only with something to eat or drink in it; so
# are the handovers "Bu kahve senin", "İşte kahven", "Al, kurabiyen" and "... tat".
BUYUR_RE = re.compile(r"\bbuyr?u", re.I)
# Not a bare "X senin": "Kek senin için pişti Maria" (still in the oven) was served
HANDOVER_RE = re.compile(r"\b(bu|işte|al)\b[^.!?]*\bsenin\b|\bişte\b|\bal\b|\btat\b"
                         r"|\btad(ın|ına bak)\b", re.I)
# Right after a serving in the same line, "Pasta da yanında" is handed over with it (run 19
# 16:40). Alone it is not: "Gel, kafede bir köşeye otur, kahve de yanında" invites,
# "ödevlerini de yanında getir, tatlı yersin" asks.
WITH_IT_RE = re.compile(r"\bd[ae] yanın(a|da)\b", re.I)  # "Kurabiyeyi de yanına bıraktım"
# Every food or drink the body knows (needs' lists: what is billed and eaten is what is
# served), and the vessels. Run 19: "pasta" was served here and unknown to _things.
# Not the verb "atıştır" (a caption waits for a thing, not "atıştırını").
FOOD_THING_RE = re.compile(
    r"\b(?:" + "|".join(w for w in MEAL_WORDS + FOOD_WORDS + SNACK_WORDS + DRINK_WORDS
                        + WATER_WORDS if w != "atıştır")
    + r"|tabak|fincan|bardak)", re.I)
# A negated part hands nothing over: run 20, "Dolapta biraz peynir ve ekmek var, onu al, ama
# kurabiye kalıplarına dokunma" billed Maria 20 TL for the cookie. "yok", "değil", "sakın"
# and an order not to ("dokunma", "yeme", "dokunmayın") as the part's last word. Only that
# part: "Kahven hazır, soğuk değil" still serves the coffee. Not an idiom ("Sorun yok buyur
# kahven", "Dert değil") nor an opening word ("Yok Klaus bu kahve senin"), inceleme-b26 #6;
# an order not to stays one there ("Sakın kurabiyeye dokunma").
NEGATED_RE = re.compile(r"(?<=\s)(?<!sorun\s)(?<!dert\s)(?<!problem\s)(?<!mesele\s)"
                        r"(?<!önemli\s)(?<!zahmet\s)(?:yok(?:tu|muş)?|değil\w*|sakın)\b"
                        r"|\w{3,}m[ae](?:y[ıi]n(?:ız|iz)?)?$", re.I)
_NEG_PART_RE = re.compile(r"\s*[,;]\s*|\s+(?:ama|ancak|fakat|ve)\s+", re.I)
# Leave to take it oneself is not handing it over: "Dolapta biraz peynir ve ekmek var, onu
# al" (run 20), "Git ekmeğini al" (kosu logs). What the guest's next action names is taken
# at the counter (_counter_take).
# "Son kutu tezgâhın arkasında duruyor. Gel, kendin al" (run 23 11:51) was neither.
PERMIT_RE = re.compile(r"\b(?:dolap|buzdolab|tezg[âa]h|vitrin|raf|mutfa[kğ]|ora|şura)\w*?"
                       r"(?:\s+arkas[ıi]n)?[dt][ae]n?\b[^.!?]*\b(?:al|alabilirsin\w*|alıver)\b"
                       r"|\bgit\b[^.!?]*\bal\b|\bkendin(?:iz)?\s+(?:al|alabilirsin\w*|alıver)\b",
                       re.I)
PERMIT_TAKE_RE = re.compile(r"\bal(ıyor|ıp|arak|dığı)\b", re.I)
# A plate, a lid or a cup is the thing too: "Buyur Maria, kapağı sıkı" (her coffee to go
# was free, run 16). Never a food on its own (_things): "Bardağı getirdin" billed a meal.
VESSEL_WORDS = r"|tabağ|kapağ|bardağ"
# "Buyurun, Maria şekerli, Klaus sade." (run 13): how a coffee is had names it too
SERVED_THING_RE = re.compile(FOOD_THING_RE.pattern + VESSEL_WORDS
                             + r"|hazır|sütlü|şekerli|\bsade\b|filtre", re.I)
# "Tost ve sıcak sütün geldi": served, with a thing in it
READY_RE = re.compile(r"\bgeldi\b", re.I)
# "Klaus, tabağın masada" (run 16 17:03, unserved: Isabella walked over to serve again).
# Yours on the table, not "Masada kek var" nor "Fincanını masada unutmuşsun".
ON_TABLE_RE = re.compile(rf"(?:{FOOD_THING_RE.pattern}{VESSEL_WORDS})\w*n\s+masa(n)?da\b",
                         re.I)
# A thing that is not food or drink: "Maria'ya tuzu götürüyor" billed her sandwich (run 16)
NOT_FOOD_RE = re.compile(r"\btuz|peçete|kaşı[kğ]|çatal|bıça[kğ]|battaniye|yastı[kğ]|şarj"
                         r"|\bsalt\b|napkin|spoon|\bfork|knife|blanket", re.I)
# A question's own clause: "Sandviç kendi getirdiğin mi" (run 16 16:52, billed 60 TL)
QUESTION_WORD_RE = re.compile(r"\bm[ıiuü](s[ıiuü]n|y[ıiuü]m|s[ıiuü]n[ıiuü]z|y[ıiuü]z)?\b",
                              re.I)
# "hazır" alone is ready at the counter, not handed over: "Bir dakika sabret, fincanın
# hazır" (Isabella still making it) billed 25 TL four minutes before "Buyur Klaus,
# küçük kahven hazır" (run 15). It serves with "buyur"/a handover word, or while the
# owner's own action hands it over ("... masasına götürüyor").
READY_HERE_RE = re.compile(r"\bhazır\b", re.I)
NOT_SERVED_YET_RE = re.compile(
    # Not "sorun" (a problem): "Sorun yok buyur kahven" served nothing (inceleme-b26 #6)
    r"\?|[ae]y[iı]m\b|[ae]c[ae](ğ|k)|[ıiuü]yorum\b|(mek|mak) için|sipariş|soru(?!n\b)|menü|menu"
    r"|\botur(un|sana)?\b|\bgeç(in)?\b|tuvalet|banyo|olunca|olduğunda|birazdan"
    # "Maria, kek hazır, şimdi gelir." and "kahveni galiba hiç getirememişim" (run 13)
    r"|\bşimdi\b|\bhemen\b|\bgel(ir|iyor)\b|getirem|getirmem|getirmedi"
    # The aorist is a promise too: "Maria, kekten bir dilim getiririm." billed 20 TL
    r"|getirir(im|iz)\b"
    # ... and any handing verb's: "Yiyecek için de bir kurabiye çıkarırım, ..., bugünkü
    # ikramdan" served and fed Klaus at 11:01:10 (run 28, hakem-kosu28 #5)
    r"|\b(çıkar|ver|koy|yap|ısıt|pişir|uzat|götür)(ır|ir|ar|er|ur|ür)(ım|im|ız|iz|um|üm)\b"
    # "Maria gelirse ona da bir kahve hazır ederim" billed Klaus (inceleme-b18 #7)
    r"|\bhazır eder(im|iz)\b|\bhazırlar(ım|ız)\b"
    # Still to wait: "Bir dakika sabret", "biraz bekle" (not "beklettiğim için")
    r"|\bsabr(et|edin)\b|\bbekle(\b|yin\b|sene\b)|\bbir (dakika|saniye)\b"
    # Ready later: "Kahve dönünce hazır olur", "Sandviç iki dakikaya hazır" (run 15,
    # served while Isabella carried a coffee over; inceleme-b16 #4). Still being made:
    # "Tamam Maria, yemeğin hazırlanıyor" (run 19)
    r"|\bdönünce\b|\b(iki|üç|beş|on|birkaç) dakika(ya)?\b|\bdakikaya\b|\bhazır olur\b"
    r"|\bhazırl(an)?ıyor\b"
    # "Kahve neredeyse hazır, ... bir yudum al" was a 25 TL coffee (hakem-kosu23 #7)
    r"|\bneredeyse\b|\baz kaldı\b"
    # A reminder, not a handover: "fizik notlarını da getirmeyi unutma" (run 13)
    r"|getirme(y[iı]|k)\b|\bunutma\b"
    # Setting it aside for later: "Kekten bir dilim ayırabilirim, yarısı senin sonuçta"
    # (run 14 billed 20 TL), "yarına saklarım", "bir tane bırakabilirim"
    r"|\b(ayır|bırak|sakla)\w*?([ae]bil|[ae]c[ae][kğ]|[ae]y[iı]m\b|r[ıi]m\b|r[ıi]z\b)"
    r"|\bwill\b|\bshall\b|\border", re.I)
# A promise about the thing itself (set aside, ready later, still coming, future):
# "Bu kek senin, yarına saklarım" stays a promise even with a handover word in it.
# Other promise parts beside a handover are asides ("sakın şimdi kâğıda dönüşme").
THING_PROMISE_RE = re.compile(
    r"[ae]y[iı]m\b|[ae]c[ae](ğ|k)|olunca|olduğunda|birazdan|\bgel(ir|iyor)\b|getir"
    r"|\bsabr(et|edin)\b|\bbekle|dakika|saniye|\bdönünce\b|\bhazır\b"
    r"|\b(ayır|bırak|sakla)\w*?([ae]bil|[ae]c[ae][kğ]|[ae]y[iı]m\b|r[ıi]m\b|r[ıi]z\b)"
    r"|\bwill\b|\bshall\b", re.I)
# A guest taking it themselves at the counter ("tezgâhtan bir kurabiye alıyor",
# "dolaptan bir sandviç alıp yiyor", "kendine bir kahve alıyor"), or eating there
# ("tezgâhta sandviçini yiyor")
# ... or behind it: "Tezgâhın arkasına geçip son kurabiyeyi ve bir kahveyi alıyor" (run 23)
COUNTER_TAKE_RE = re.compile(r"\b(tezg[âa]h|dolap|vitrin|buzdolab)\w*?(\s+arkas[ıi]n)?[dt][ae]n\b"
                             r"[^,;.]*\bal(ıyor|ıp|arak|ır)\b"
                             r"|\btezg[âa]h\w*\s+arkas[ıi]na\s+geç\w*[^,;.]*\bal(ıyor|ıp|arak|ır)\b"
                             r"|\bkendine\b[^,;.]*\bal(ıyor|ıp|arak|ır)\b"
                             r"|\b(takes?|taking|grabs?|grabbing|gets?)\b[^,;.]*\bfrom the counter",
                             re.I)
AT_COUNTER_RE = re.compile(r"tezg[âa]hta\b|\bat the counter\b", re.I)
NOT_TAKEN_RE = re.compile(r"\bbekl|sipariş|düşün|\bizl|\bwait|\border", re.I)
# A line is read sentence by sentence: "Az sütlü kahven hazır. Sırtına bir yastık da
# getireyim mi?" was no service because of the question after it. In a question
# only its last clause asks ("Kahven hazır, başka bir şey ister misin?").
_SENTENCE_RE = re.compile(r"(?<=[.!?…])\s+")
# Within a sentence a promise naming its own thing is dropped alone: "Buyur Klaus,
# kahven, kek de birazdan gelir." serves the coffee (inceleme-b14 #6).
_PART_RE = re.compile(r"\s*[,;]\s*")
# A guest telling the owner they want nothing: "Teşekkürler, bir şey istemiyorum"
# was nudged at for the whole visit. Not "rahatsız etmek istemiyorum".
# Not now is no too: "Tok olmasam hemen kabul ederim ... bir dahakine kesin" (run 25 12:16,
# an offered hot chocolate) was her order (hakem-kosu25 #3)
# Not "kalmayacağım" (a word end: "Bu sefer sessiz kalmayacağım" declined a dinner order)
DECLINE_RE = re.compile(
    r"(?<!mek )(?<!mak )\bistemiyorum|\bistemem\b|\balmayayım|\balmayacağım|sadece uğradım",
    re.I)
# ... but only with no ask in the line: "Sandviç olsun. ... pastayı da sonraya bırakayım"
# orders the sandwich (_refuses). A deferral's own verb goes with it ("bir dahakine alırım",
# "birazdan alırım", inceleme-b32 #2: first, so _refuses strips it whole); having eaten is
# not now ("Tost mu? Harika ama yedim", inceleme-b32 #3).
NOT_NOW_RE = re.compile(r"\b(?:sonra|birazdan|bir dahakine|bir dahaki sefere|başka (?:bir )?zaman)"
                        r"\s+(?:alırım|isterim|bakarım|yerim|içerim)\b"
                        r"|bir dahakine|bir dahaki sefere|\btokum\b|\btok olmasam|şimdilik kalsın"
                        r"|\bsonraya\b|\b(?:yedim|içtim|doydum|karnım (?:tok|dolu))\b", re.I)
# A guest's ask: what makes a line naming food an order. A line only echoing the offer
# ("Sıcak çikolata mı?") asks for nothing. Beside a no it wins: "Tokum ama kahve alırım.",
# "Tokum, sadece kahve.", "Kahveyi sonraya bırakayım, şimdi tost." (inceleme-b31 #2); a
# deferral's own verb ("sonra alırım") is no ask (_refuses), nor paying for one ("Bir sonraki
# kahveyi ben alırım", run logs 1-26).
ASK_RE = re.compile(r"alabilir|\balır m|(?<!ben )\balır[ıi]m\b|\balay[ıi]m|\bister|istiyorum|\bvar m"
                    r"|\bolur m|yapar m|getir|\bver(?:ir|ebilir|sene)|lütfen|sipariş|rica|\bolsun\b"
                    r"|lazım|\bsöyle|kabul ediyorum|\bevet\b|\bcan i\b|i'd like|please", re.I)
# "Tokum, sadece kahve.", "şimdi tost": an ask only in a sentence with no no of its own
# ("Şimdi kahve istemiyorum, tokum", "Sadece su, bir şey istemiyorum", inceleme-b32 #1)
ONLY_ASK_RE = re.compile(rf"\b(?:sadece|şimdi)\s+(?:bir\s+)?(?:{FOOD_THING_RE.pattern})", re.I)


def _asks(text):
    """The line asks for something (ASK_RE, or ONLY_ASK_RE in a sentence without a no)."""
    text = text or ""
    return bool(ASK_RE.search(text) or any(
        ONLY_ASK_RE.search(s) and not DECLINE_RE.search(s) for s in _SENTENCE_RE.split(text)))
# A yes to the offer after its echo: "Tost mu? Harika olur!", "Kahve mi? Tabii ki!", "Tost
# mu? Sen benim kurtarıcımsın." (inceleme-b31 #1). Only after an echo (_echoes_offer): in
# a no it is praise ("Kurabiye harika görünüyor ama tokum").
ACCEPT_RE = re.compile(r"\bolur\b|\btabii|\bharika|\bmemnuniyetle|\bsüper|\bsevinirim|\biyi gelir"
                       r"|\bneden olmasın|kurtarıcı|\bseve seve|\bmükemmel|\bnefis", re.I)
# A bare echo of the offer: "Sıcak çikolata mı?", "Kahve de mi?" (not "Kahve gelmeyecek mi?")
ECHO_RE = re.compile(r"^(?:\w+[,!]\s+)?((?:\w+\s+){0,2}\w+?)(?:\s+d[ae])?\s+m[ıiuü]\?$", re.I)

# What the owner calls hers, a taste or a prize is on the house too (run 23: "bir kurabiye
# tadına bak bakalım" cost Maria 20 TL, the coffee after "ödülün tezgâhta" 25 TL). "benden"
# only after the thing ("Bu kahve benden!"; not "karışıklık benden", "benden daha iyi"). A
# taste or a prize is no treat of what was ordered ("Buyur, sütlü az şekerli ... tadına
# bak"), nor any of them said for later ("yarın partide pasta benden").
# "Bu kahve benden olsun." too (inceleme-b30 #9). A prize is a treat; a taste only of the
# thing its sentence names (_note_treat).
ON_ME_RE = re.compile(rf"(?:{FOOD_THING_RE.pattern})\w*(?:\s+(?:de|da))?\s+benden\b"
                      r"(?:\s+olsun)?(?=\s*(?:[.!,;]|$))", re.I)
TASTE_RE = re.compile(r"tadına bak", re.I)
PRIZE_RE = re.compile(r"\bödül(?!lendir)", re.I)
# Not "yarınki" (tomorrow's): "yarınkilerden değil, bugünkü ikramdan" is today's (run 28)
LATER_TREAT_RE = re.compile(r"\byarın(?!k[iı])|dahaki|başka (sefer|zaman)|haftaya", re.I)
# The owner says a thing is not there yet: run 28, Klaus's counter take at 11:05:20 was fed
# while "Fırında değil, hamuru yeni yoğuruyorum" (11:14:50) and "Kurabiye hâlâ fırında mı?"
# were the talk (hakem-kosu28 #5). Per part of a sentence; a part naming no food but the
# baking is about a baked thing (a snack). A take of that kind is no take until the owner
# says it is ready or serves it (or NOT_READY_KEPT): not fed, not billed.
NOT_READY_RE = re.compile(
    r"\bhenüz\s+(?:yok|pişmedi|hazır değil|çıkmadı|olmadı)\b|\bpişmedi\b|\bhazır değil\b"
    r"|\bfırında\b|fırından\s+(?:henüz\s+|daha\s+)?çıkmadı|\bhamur\w*\s+(?:yeni|daha|henüz)\b"
    r"|\byoğuruyorum\b", re.I)
BAKING_RE = re.compile(r"hamur|fırın|yoğur|pişir|pişm", re.I)
NOT_READY_KEPT = datetime.timedelta(minutes=45)

# Getting ready for work, checking things or walking there is not paid work
# (Maria's Twitch wage ran while she set up, walked and went to the toilet).
# Word starts only: "bilgisayarın başına oturup yayına başlıyor" is work, not "ayar".
# "yatakta uzanıp ... yayın öncesi enerjisini topluyor" was paid 40 TL (run 13).
NOT_WORK_RE = re.compile(r"\b(hazırl|ayar|kontrol|yürü|gidiyor|öncesi|kurulum|dinlen|uzan)",
                         re.I)
LEDGER_MAX = 30  # payments kept for the day's ledger (compaction)

OWNERS: dict[str, str] = {}  # place name -> owner, filled by ReverieServer
_pending_income: dict[str, list] = {}  # owner name -> [(payer, TL, place)] not yet credited
# Guests in an owned place now: place -> {guest: {"since": arrival, "served": None |
# {"what", "gift"}, "who": their scratch}}. The owner is told who waits unserved;
# serving charges the guest.
_guests: dict[str, dict[str, dict]] = {}
# Everyone as of their last update(): name -> scratch (where an owner is now)
_people: dict[str, object] = {}
# Tills: sector -> owner. A guest's own eating or buying in a registry sector with service
# 'counter' is billed at that sector's price and credited to the owner (set_tills, WP10)
TILLS: dict[str, str] = {}
SERVE_WALK_UP = 5  # minutes unserved before the owner walks over by themselves


def set_tills(mapping):
    """Replace TILLS (sector -> owner); None or empty clears it."""
    TILLS.clear()
    TILLS.update(mapping or {})


def _till_owner(sector):
    """The owner of the till at this sector, or None: it must be in TILLS and the place
    registry must call it a counter."""
    if not TILLS or places.active().service(sector or "") != "counter":
        return None
    return next((owner for name, owner in TILLS.items() if _fold(name) == _fold(sector)), None)


def _shift_windows(job, at, start, end):
    """(from, to) datetimes of the job's shifts at sector `at` that touch [start, end].
    A shift past midnight (to <= from) runs into the next day; days count from its start.
    No shift starts on a public holiday (almanac.HOLIDAYS): no work, no wage, shops shut,
    except at a place whose town entry says `holiday_open` (a tradesman keeps his shop)."""
    out = []
    for shift in job.get("shifts") or []:
        if _fold(shift.get("at") or "") != _fold(at or ""):
            continue
        t_from = datetime.time.fromisoformat(shift["from"])
        t_to = datetime.time.fromisoformat(shift["to"])
        keeps_open = places.active().holiday_open(at)
        for back in (1, 0):
            day = end.date() - datetime.timedelta(days=back)
            if day.weekday() not in shift.get("days", range(7)) \
                    or ((day.month, day.day) in almanac.HOLIDAYS and not keeps_open):
                continue
            w_from = datetime.datetime.combine(day, t_from)
            w_to = datetime.datetime.combine(day, t_to)
            if w_to <= w_from:
                w_to += datetime.timedelta(days=1)
            if w_to > start and w_from < end:
                out.append((w_from, w_to, shift))
    return out


LATE_FLOOR = 0.3  # share of daily_income an owner keeps when their place stood shut all shift
ATTEND_MIN = 5  # minutes late before an owner counts as absent from the place


def _at_post(scratch, place):
    """Standing in `place` (a sector) now: not on the way, not asleep."""
    address = getattr(scratch, "act_address", None) or ""
    sector = address.split(":")[1] if address.count(":") >= 1 else ""
    return bool(sector and _fold(sector) == _fold(place) and _on_site(scratch)
                and not is_asleep(scratch, _low(getattr(scratch, "act_description", None))))


def _owner_of(shop):
    return next((o for place, o in OWNERS.items() if _fold(place) == _fold(shop or "")), None)


# What a neighbour's action says when they mind a sick owner's shop ("Recep'in yerine
# dükkânı açıyor"); they must also be standing in it (stand_in).
STAND_IN_RE = re.compile(r"yerine|vekil|nöbet|\baç(ıyor|ıp|ar|tı|mış|maya)\b|kasada|işletiyor",
                         re.I)


def stand_in_text(description):
    """The action says it minds someone else's shop ("Recep'in yerine dükkânı açmaya gidiyor")."""
    return bool(STAND_IN_RE.search(_low(description)))


def stand_in(shop):
    """The resident (not the owner) who stands in `shop` and minds it, else None. The one way a
    shop whose owner is too ill to come is open: a relative or a neighbour opens it for them."""
    owner = _owner_of(shop)
    return next((p for name, p in _people.items()
                 if name != owner and _at_post(p, shop) and stand_in_text(p.act_description)
                 and not is_travel(_low(p.act_description))), None)


def shop_open(town, shop, now, present=None):
    """Is the shop (a sector) open at `now`? The one place that says it.

    Open when its owner is within a shift of theirs at that sector and actually there:
    `present` None looks where the owner was last seen, True/False is the caller's word
    (the illness branch passes False for a sick owner). A holiday has no shift, so no
    shop. A sick owner's shop is shut unless someone stands in for them (stand_in), and then
    its takings are the owner's. Open without a question where nothing says otherwise: no
    town (old maps), no owner, an owner never seen, or an owner with no shift at that sector.
    """
    owner = _owner_of(shop)
    seen = _people.get(owner) if owner else None
    job = getattr(seen, "job", None) or {}
    if not town or not now or seen is None \
            or not any(_fold(x.get("at") or "") == _fold(shop) for x in job.get("shifts") or []):
        return True
    if not _shift_windows(job, shop, now, now + datetime.timedelta(microseconds=1)):
        return False
    if health.stays_home(seen):  # an owner too ill to leave the house keeps it shut ...
        return stand_in(shop) is not None  # ... unless someone minds it for them
    return _at_post(seen, shop) if present is None else bool(present)


def shop_closed_note(shop, now):
    """Why the shop is shut and when it opens, in Turkish: "08:00'de açılır", "bugün tatil",
    "sahibi henüz gelmedi", "sahibi hasta"; "" while it is open (or nothing is known of it)."""
    owner = _owner_of(shop)
    seen = _people.get(owner) if owner else None
    if seen is None or shop_open(places.active().town, shop, now):
        return ""
    job = seen.job or {}
    if health.stays_home(seen):
        return "sahibi hasta"
    if _shift_windows(job, shop, now, now + datetime.timedelta(microseconds=1)):
        return "sahibi henüz gelmedi"
    ahead = []
    for offset in range(3):  # a window query looks around its end: ask day by day
        midnight = datetime.datetime.combine(now.date() + datetime.timedelta(days=offset),
                                             datetime.time())
        ahead += [w_from for w_from, _, _ in
                  _shift_windows(job, shop, midnight, midnight + datetime.timedelta(days=1))
                  if w_from > now]
    ahead.sort()
    if (now.month, now.day) in almanac.HOLIDAYS and (not ahead or ahead[0].date() != now.date()):
        return "bugün tatil"
    if not ahead:
        return "bugün açılmaz"
    when = ahead[0]
    opens = f"{at_clock(when)} açılır"
    return opens if when.date() == now.date() else f"yarın {opens}"


def _note_attend(scratch, job, start, end, action):
    """scratch.shift_attend (day, minutes due, minutes there): an owner's shift minutes at
    their own places; the day's rollover pays less income for the minutes the place stood shut."""
    owned = job.get("owns") or []
    if not owned or end <= start:
        return
    due = here = 0.0
    for place in owned:
        for w_from, w_to, _ in _shift_windows(job, place, start, end):
            minutes = max((min(end, w_to) - max(start, w_from)).total_seconds() / 60, 0)
            due += minutes
            if _at_post(scratch, place) and not is_travel(action):
                here += minutes
    day, was_due, was_here = getattr(scratch, "shift_attend", None) or (start.date(), 0.0, 0.0)
    if day != start.date():
        day, was_due, was_here = start.date(), 0.0, 0.0
    scratch.shift_attend = (day, was_due + due, was_here + here)


def _income_lost(scratch, job, day):
    """(TL, shut minutes) of `day`'s daily_income an owner loses for not being at their
    place during their shifts; LATE_FLOOR of it stays."""
    attend = getattr(scratch, "shift_attend", None)
    if not job.get("owns") or not attend or attend[0] != day or attend[1] <= 0:
        return 0.0, 0
    shut = max(attend[1] - attend[2], 0.0)
    if shut < ATTEND_MIN:
        return 0.0, 0
    kept = LATE_FLOOR + (1 - LATE_FLOOR) * attend[2] / attend[1]
    return job.get("daily_income", 0) * (1 - kept), round(shut)


def _on_shift(scratch, sector):
    """The resident's own shift at this sector covers curr_time."""
    now = getattr(scratch, "curr_time", None)
    job = getattr(scratch, "job", None) or {}
    if not now or not job.get("shifts"):
        return False
    return any(w_from <= now < w_to for w_from, w_to, _ in
               _shift_windows(job, sector, now, now + datetime.timedelta(microseconds=1)))


def _shift_wage(scratch, job, action):
    """TL earned for the minutes since money_time spent in a shift's window while present:
    at the shift's sector, awake, standing there (not walking), not on a toilet trip."""
    start, end = scratch.money_time, scratch.curr_time
    address = scratch.act_address or ""
    sector = address.split(":")[1] if address.count(":") >= 1 else ""
    if end <= start or not sector or not _on_site(scratch) or is_travel(action) \
            or health.stays_home(scratch) \
            or toilet_trip(scratch.act_description or "", address) \
            or is_asleep(scratch, action):
        return 0
    total = 0.0
    for w_from, w_to, shift in _shift_windows(job, sector, start, end):
        minutes = (min(end, w_to) - max(start, w_from)).total_seconds() / 60
        total += max(minutes, 0) * shift.get("wage", 0) / 60
    return total * weather_trade(sector, end)


WEATHER_TRADE = {"yağmurlu": 0.5, "karlı": 0.5, "fırtınalı": 0.0}  # share of trade left outdoors


def weather_trade(sector, now):
    """The share of an open-air place's trade the weather leaves (a barber under the plane tree
    in a storm has no customer); 1.0 indoors, off-town or in fine weather."""
    reg = places.active()
    if not (now and sector and reg.is_outdoor(sector)):
        return 1.0
    return WEATHER_TRADE.get(almanac.weather_of(now.date(), reg.town)[0], 1.0)


def _working(scratch, job, action):
    """Doing the paid job right now: its words, on site, not on the way or setting up.

    A stream is work only while live: "yayın" alone ("yayın hakkında düşünüyor") is not.
    """
    words = job.get("words") or []
    other = [w for w in words if w not in STREAM_WORDS]
    if not (words and _matches(words, action) and _on_site(scratch)
            and not is_travel(action) and not NOT_WORK_RE.search(action)):
        return False
    said = [w for w in words if _matches([w], action)]
    if all(_matches(WITH_SOMEONE_WORDS, w) for w in said) and not _in_talk(scratch):
        return False  # a lesson with nobody to teach
    return bool(_matches(other, action) or STREAMING_RE.search(action)
                or not _matches(STREAM_WORDS, action))


# Work done with someone: paid only while talking with them. Run 16: "özel dersi için
# ödevini gözden geçiriyor" paid Klaus 38 TL for a student who never came.
WITH_SOMEONE_WORDS = ("tutor", "özel ders", "ders ver", "lesson", "teach", "öğret")


def _in_talk(scratch):
    return bool(getattr(scratch, "chatting_with", None)
                or getattr(scratch, "conversation_group_id", None))


# The day ledger and the till note are read by the resident (and the diary): Turkish. The old
# English lines of a saved run are still read (the parsers below take both).
_WHAT_TR = {"a meal": "yemek", "a snack": "atıştırmalık", "a drink": "içecek",
            "coffee": "kahve", "your shopping": "alışveriş"}
_PAID_YOU_RE = re.compile(r"(.+?) (?:paid you (\d+) TL(?: at (.+))?|sana (\d+) TL ödedi(?: \((.+)\))?)")
_YOU_PAID_RE = re.compile(r"you paid (\d+) TL for (.+) at (.+)$|(.+?): (.+) için (\d+) TL ödedin$")


def paid_you_text(payer, amount, place):
    return f"{payer} sana {amount} TL ödedi ({place})"


def parse_paid_you(text):
    """(payer, amount, place) of a "paid you" ledger line, new or old wording; None otherwise."""
    m = _PAID_YOU_RE.match(text or "")
    if not m:
        return None
    return m.group(1), int(m.group(2) or m.group(4)), m.group(3) or m.group(5) or ""


def you_paid_text(price, what, place):
    return f"{place or 'burada'}: {_WHAT_TR.get(what, what)} için {price} TL ödedin"


def parse_you_paid(text):
    """(amount, what, place) of a "you paid" ledger line, new or old wording; None otherwise."""
    m = _YOU_PAID_RE.match(text or "")
    if not m:
        return None
    if m.group(1):
        return int(m.group(1)), m.group(2), m.group(3)
    return int(m.group(6)), m.group(5), m.group(4)


def _ledger(scratch, text):
    """One machine-known payment for the day's ledger (scratch.money_ledger)."""
    now = getattr(scratch, "curr_time", None)
    if now:
        kept = getattr(scratch, "money_ledger", None) or []
        scratch.money_ledger = (kept + [(now, text)])[-LEDGER_MAX:]


def update(scratch, owners=None):
    """Advance scratch.money to scratch.curr_time. owners maps place name -> owner."""
    owners = OWNERS if owners is None else owners
    _people[scratch.name] = scratch
    job = scratch.job or {}
    lost = shut = 0
    if scratch.curr_time and scratch.money_time:
        minutes = (scratch.curr_time - scratch.money_time).total_seconds() / 60
        action = _low(scratch.act_description)
        if job.get("shifts"):
            scratch.money += _shift_wage(scratch, job, action)  # silent: no ledger line
        elif _working(scratch, job, action):
            scratch.money += job.get("wage_per_hour", 0) * minutes / 60
        _note_attend(scratch, job, scratch.money_time, scratch.curr_time, action)
        days = (scratch.curr_time.date() - scratch.money_time.date()).days
        scratch.money += days * (job.get("daily_income", 0) - job.get("rent_per_day", 0))
        lost, shut = _income_lost(scratch, job, scratch.money_time.date()) if days > 0 else (0, 0)
        scratch.money -= lost
        _pay(scratch, action, owners)
        if _on_site(scratch):
            # Walking it over is not handing it over: run 19, "Maria'ya akşam yemeğini
            # masasına götürüp servis ediyor" billed and fed her at 16:52:30, the serve
            # caption came at 16:54:20
            served(scratch, action, None, owners)
    _note_open(scratch, owners)
    _note_stream(scratch)
    if scratch.curr_time:
        scratch.money_time = scratch.curr_time
    income = _pending_income.pop(scratch.name, [])
    if income:
        total = sum(amount for _, amount, _ in income)
        scratch.money += total
        notes = []
        for payer, amount, place in income:
            _ledger(scratch, paid_you_text(payer, amount, place))
            notes.append(_income_note(scratch, payer, amount, place))
        notes = [n for n in notes if n]
        # "60 TL more in the till, no idea from where" became a worry; naming
        # every payer every time became four "X paid" feelings a day, and "the
        # till is up 60 TL" was read as a second payment (17 till recounts).
        # A payer already named today is credited without a word.
        scratch.money_note = "; ".join(notes) or None
        shown = getattr(scratch, "money_shown", None)
        if not notes and shown is not None:
            scratch.money_shown = shown + round(total)
    if shut and lost:
        note = f"Kasa {round(lost)} TL eksik: dün çalışma saatlerinde yerin {shut} dk kapalı kaldı"
        kept = getattr(scratch, "money_note", None)
        scratch.money_note = f"{kept}; {note}" if kept else note


def _note_open(scratch, owners):
    """scratch.place_opened: when the owner was first on site in their place today (its
    opening; the first hour is no empty morning, hakem-kosu26 #6)."""
    now = getattr(scratch, "curr_time", None)
    address = getattr(scratch, "act_address", None) or ""
    opened = getattr(scratch, "place_opened", None)
    if not now or (opened and opened.date() == now.date()) or not _on_site(scratch) \
            or is_travel(getattr(scratch, "act_description", None) or ""):
        return
    if any(owner == scratch.name and place in address for place, owner in owners.items()):
        scratch.place_opened = now


def _income_note(scratch, payer, amount, place):
    """Who paid, the first time each payer pays that day; later nothing."""
    day = scratch.curr_time.date() if scratch.curr_time else None
    named = getattr(scratch, "money_payers_named", None) or set()
    if (day, payer) in named:
        return None
    scratch.money_payers_named = {k for k in named if k[0] == day} | {(day, payer)}
    return paid_you_text(payer, amount, place)


def _drink(low):
    if _matches(COFFEE_DRINKS, low):
        return "coffee"
    return "a drink" if _matches(DRINK_WORDS, low) else None


def _things(text):
    """What a line or an action names, as served: ["a meal"] (a meal comes with its
    drink), else "a snack" and/or "coffee"/"a drink", else ["water"]; [] if nothing.

    A meal word of time is none ("akşam yemeğine kadar ... atıştırmalık alıyor", run 20),
    and the thing taken or eaten wins over a meal word elsewhere (needs.object_kind). Not
    in a handover: there the owner's own "alıp" is no eating ("Buyur Maria, tostun ve
    kahven; kurabiyeyi de alıp götürebilirsin" lost the toast, inceleme-b26 #1)."""
    low = untimed(_low(text))
    obj = None if BUYUR_RE.search(low) or SERVE_RE.search(low) else object_kind(low)
    if obj == "meal" or (obj is None and _matches(MEAL_WORDS + FOOD_WORDS, low)):
        return ["a meal"]
    things = [w for w in ("a snack" if _matches(SNACK_WORDS, low) else None, _drink(low)) if w]
    if things in ([], ["a drink"]) and COFFEE_WAY_RE.search(low) \
            and not _matches(DRINK_WORDS, COFFEE_WAY_RE.sub("", low)):
        return ["coffee"]  # "az sütlü" is a coffee here, "sütlü çay" a tea
    if not things and _matches(WATER_WORDS, low):
        return ["water"]
    return things


def _named(text):
    """The main thing a line or an action names ("a meal", "a snack", "coffee"...) or None."""
    things = _things(text)
    return things[0] if things else None


def _kind_of(what):
    """'meal', 'snack', 'drink' or 'water' for what was served or eaten."""
    return "drink" if what in DRINKS else "snack" if what == "a snack" \
        else "water" if what == "water" else "meal"


_RANK = {"water": -1, "drink": 0, "snack": 1, "meal": 2}


def _affirmed(clause):
    """The clause without its negated parts (NEGATED_RE); unchanged when none is."""
    parts = _NEG_PART_RE.split(clause or "")
    kept = [p for p in parts if not NEGATED_RE.search(p.strip(" .!…"))]
    return clause if len(kept) == len(parts) else ", ".join(p for p in kept if p.strip())
# Out and back to the same building this soon is the same visit: run 18, Klaus walked out
# at 11:52:00, was back at 11:52:40 and was a new guest with nothing served
VISIT_GRACE_MIN = 5


def _visit(scratch, action, address):
    """(venue, arrival) of the stay at a place: what is paid there is paid once.

    Keyed by the action, "öğle yemeğini bekliyor" and then "siparişi veriyor"
    were two lunches. A visit ends when the action is in another building, not
    with a walk inside it: "oturma alanına geçiyor" was a new visit and a
    second charge for the same sandwich. Back within VISIT_GRACE_MIN it goes on.
    """
    venue = address.split(":")[1] if address.count(":") >= 1 else ""
    now = getattr(scratch, "curr_time", None)
    visit = getattr(scratch, "money_visit", None)
    if visit and visit[0] != venue:
        scratch.money_visit_left = (visit, now)
        goods = getattr(scratch, "money_shop_goods", None)
        if goods and goods[0] == visit:
            scratch.money_goods_left, scratch.money_shop_goods = goods, None
        visit = None
    if visit is None and venue:
        left = getattr(scratch, "money_visit_left", None)
        # On the street back to it ("kafeye geri dönüyor") he is not there yet: the
        # owner saw him "masada oturuyor" outside (inceleme-b22 #5)
        if left and left[0][0] == venue and now and left[1] and _on_site(scratch) \
                and (now - left[1]).total_seconds() <= VISIT_GRACE_MIN * 60:
            visit = left[0]
        elif _on_site(scratch) and (not is_travel(action) or _is_shop(venue)):
            # In a shop on arriving: "balon ve kurdele almaya Harvey Oak Supply Store'a
            # gidiyor" was the only caption there, and the walk out bought nothing
            visit = (venue, now)
        if visit:
            scratch.money_visit_left = None
    # Taking or paying, not looking: "balon fiyatlarına bakıp pahalı bulup almıyor" was
    # kept as bought, "zaten aldın" and no balloons (inceleme-b31 #7)
    if visit and _is_shop(visit[0]) and GOODS_RE.search(action or "") \
            and _buying(action or ""):
        scratch.money_shop_goods = (visit, action)
    scratch.money_visit = visit
    return visit


def _remember_goods(scratch):
    """A shop visit just left that took the goods (_visit) and billed nothing is remembered
    in scratch.purchases, so the plan says "zaten aldın" (run 25: three trips for balloons)."""
    left = getattr(scratch, "money_goods_left", None)
    if not left:
        return
    scratch.money_goods_left = None
    visit, action = left
    if "purchase" in _paid(scratch, visit):
        return
    kept = getattr(scratch, "purchases", None) or []
    # The fourth field marks it unbilled: no price is quoted for it (_shopped_here)
    scratch.purchases = (kept + [(getattr(scratch, "curr_time", None), visit[0], action,
                                  "unbilled")])[-10:]


def _note_guest(scratch, visit, address, owners):
    """Keep _guests up to date with this persona's stay (guest of someone else's place).

    The entry lasts as long as the visit: a walk to the toilet or the counter inside
    the place kept nothing of the serving, and the served coffee could not be drunk
    (inceleme-b14 #1). Walking out it is put aside, and back when the visit goes on
    (_visit, VISIT_GRACE_MIN); the owner does not see a guest who is out.
    """
    here = None
    sector = address.split(":")[1] if address.count(":") >= 1 else ""
    if visit and not _on_shift(scratch, sector):  # staff on shift are not the owner's guests
        here = next((place for place, owner in owners.items()
                     if place in address and owner != scratch.name), None)
    for place, guests in list(_guests.items()):
        entry = guests.get(scratch.name)
        if entry and (place != here or entry["since"] != visit[1] or entry["who"] is not scratch):
            del guests[scratch.name]
            if place != here:
                scratch.money_left_entry = (place, entry)
    if here and scratch.name not in _guests.get(here, {}):
        left = getattr(scratch, "money_left_entry", None)
        entry = left[1] if left and left[0] == here and left[1]["since"] == visit[1] else None
        entry = entry or {"since": visit[1], "served": None}
        entry["who"] = scratch
        _guests.setdefault(here, {})[scratch.name] = entry
        scratch.money_left_entry = None
    entry = _guests.get(here, {}).get(scratch.name) if here else None
    if entry and not entry.get("came_for"):
        entry["came_for"] = _came_for(getattr(scratch, "act_description", None))
    return entry


def _came_for(action):
    """ "akşam yemeği" when the guest's action says they came to eat, else None."""
    low = _low(action)
    if not _matches(MEAL_WORDS, low):
        return None
    for stem, label in (("akşam", "akşam yemeği"), ("öğle", "öğle yemeği"),
                        ("kahvalt", "kahvaltı")):
        if stem in low:
            return label
    return "yemek"


def _unpromised(clause, handed=False):
    """The clause without its promise parts, or '' when a promise in it names no thing
    of its own (it is about the rest: "Maria, kek hazır, şimdi gelir"). Beside a part
    handing it over, a promise part not about the thing is an aside and only it is
    dropped ("Buyur Klaus, sandviçin hazır, sakın şimdi kâğıda dönüşme" was thrown
    away whole, inceleme-b16 #2). handed: an earlier sentence of the line served
    (WITH_IT_RE hands over then)."""
    if not NOT_SERVED_YET_RE.search(clause):
        return clause
    parts = [(part, bool(NOT_SERVED_YET_RE.search(part))) for part in _PART_RE.split(clause)]
    # A treat word is no handover: "Sandviç ikram, birazdan gelir" is still coming
    handing = any(not promise and (BUYUR_RE.search(part) or HANDOVER_RE.search(part)
                                   or (handed and WITH_IT_RE.search(part))
                                   or (SERVE_RE.search(part) and not GIFT_RE.search(part)))
                  for part, promise in parts)
    kept, thing_promised = [], False
    for part, promise in parts:
        if promise:
            if not FOOD_THING_RE.search(part) \
                    and (not handing or THING_PROMISE_RE.search(part)):
                return ""
            thing_promised = True
            continue
        kept.append(part)
    # With no handover and no thing of its own, the rest is about the promised thing:
    # "bir kurabiye çıkarırım, yarınkilerden değil, bugünkü ikramdan" (run 28, 11:01:10)
    if thing_promised and not handing and not any(FOOD_THING_RE.search(p) for p in kept):
        return ""
    return ", ".join(p for p in kept if p.strip())


def _serving(text, handing=False):
    """The clauses of a line or an action that hand something over ([] if none).

    handing: the speaker's own action hands something over; then "hazır" and "geldi"
    serve too. "Tamam, sandviçin geldi ya" from behind the counter billed 60 TL (run 17).
    None: the speaker's action is not known; "geldi" alone serves.
    """
    out = []
    for clause in _SENTENCE_RE.split(text or ""):
        if clause.rstrip().endswith("?"):
            # Only a handover before the question serves ("Buyur Klaus, sandviçin, başka
            # bir şey ister misin?"), not the question's own first half
            clause = clause.rsplit(",", 1)[0] if "," in clause else ""
            if not (BUYUR_RE.search(clause) or HANDOVER_RE.search(clause)) \
                    or QUESTION_WORD_RE.search(clause):
                clause = ""
        clause = _unpromised(_affirmed(clause), handed=bool(out))
        if not clause.strip() or PERMIT_RE.search(clause):
            continue  # nothing, or leave to take it (_note_ready)
        if NOT_FOOD_RE.search(clause) and not FOOD_THING_RE.search(clause):
            continue  # the salt, a napkin, a spoon
        ready = (handing is not False and READY_RE.search(clause)) \
            or (handing and READY_HERE_RE.search(clause))
        with_it = bool(out) and WITH_IT_RE.search(clause)
        if SERVE_RE.search(GUEST_BROUGHT_RE.sub("", clause)) \
                or (BUYUR_RE.search(clause) and SERVED_THING_RE.search(clause)) \
                or ((ready or with_it or HANDOVER_RE.search(clause))
                    and FOOD_THING_RE.search(clause)) \
                or ON_TABLE_RE.search(clause):
            out.append(clause)
    return out


# A price the owner names: "Sandviç 25 lira" (run 17: said twice, the till took 60 twice,
# "60 lira mı verdin?"). Kept for this visit's guest and billed instead of PRICES when
# within PRICE_RANGE of the usual price.
PRICE_RE = re.compile(r"\b(\d{1,4})\s*(?:lira\w*|tl\b|₺)", re.I)  # "25 liraya", "25 lirayı"
PRICE_RANGE = (0.3, 2.0)


def _note_price(scratch, text, to, owners):
    """The owner names a price in their place: entry["prices"][kind] for that guest.

    The thing is named beside the price, else in its sentence, else it is the order.
    The guest is the one named in the sentence, else whom it was said to. Not in a
    question ("60 lira mı verdin?").
    """
    address = getattr(scratch, "act_address", None) or ""
    for place, owner in owners.items():
        if owner != scratch.name or place not in address:
            continue
        guests = _guests.get(place) or {}
        for sentence in _SENTENCE_RE.split(text or ""):
            if "?" in sentence or not PRICE_RE.search(sentence):
                continue
            named = [g for g in guests if _named_in(g, [sentence])]
            for guest in named or [g for g in guests if g in str(to or "")]:
                entry = guests[guest]
                for part in _PART_RE.split(sentence):
                    price = PRICE_RE.search(part)
                    what = price and (_named(part) or _named(sentence)
                                      or _named(entry.get("order")))
                    if not what:
                        continue
                    kind, amount = _kind_of(what), int(price.group(1))
                    low, high = PRICE_RANGE
                    if low * PRICES[kind] <= amount <= high * PRICES[kind]:
                        entry.setdefault("prices", {})[kind] = amount


def _named_in(guest, clauses):
    """The first clause naming the guest by first name, or None."""
    first = re.escape(guest.split()[0])
    return next((c for c in clauses if re.search(rf"\b{first}", c, re.I)), None)


def served(scratch, text, to=None, owners=None):
    """The owner's action or line hands something to a guest: they are served and billed.

    The guest is the one named in the serving clause; "Maria, kek hazır, şimdi gelir.
    Klaus, ... çorban geliyor." served Klaus for Maria's cake (run 13). Only when no
    guest is named there is it whom the line was said to (to: "Buyurun, afiyet olsun").
    """
    owners = OWNERS if owners is None else owners
    _note_price(scratch, text, to, owners)
    _note_not_ready(scratch, text, owners)
    _note_ready(scratch, text, to, owners)
    _note_treat(scratch, text, to, owners)
    action = getattr(scratch, "act_description", None)
    clauses = _serving(text, handing=bool(_serving(action)) if action else None)
    if not clauses:
        return
    address = getattr(scratch, "act_address", None) or ""
    gift = _gift(text)
    for place, owner in owners.items():
        if owner != scratch.name or place not in address:
            continue
        guests = _guests.get(place) or {}
        named = {guest: _clauses_for(guest, clauses, guests) for guest in guests}
        anyone = any(named.values())
        for guest, entry in list(guests.items()):
            clause = named[guest] or (None if anyone or guest not in str(to or "")
                                      else " ".join(clauses))
            if clause:
                # What was served: named here, else what the guest ordered, else what
                # the guest came for ("Buyur Klaus, afiyet olsun" to "öğle yemeğini
                # bekliyor", inceleme-b22 #3). Nothing named is nothing billed: "a meal"
                # by default billed a thanks (run 18 12:28)
                # Every food FOOD_THING_RE serves is one _things classes (one vocabulary,
                # test_every_food_word_is_a_thing_and_classed): a named pasta never falls
                # back to the paid coffee (run 19)
                whats = _things(clause) or _vessel_things(clause) \
                    or _things(entry.get("order")) or _things(entry.get("came_for"))
                if not whats:
                    print(f"  🧾 {scratch.name} -> {guest}: serving names nothing, "
                          "not billed", flush=True)
                    continue
                _serve(scratch, guest, entry, whats, gift, text, place)


def _foods_named(text):
    """The food or drink words a text names (FOOD_THING_RE, not the vessels)."""
    found = [_low(m.group(0)) for m in FOOD_THING_RE.finditer(text or "")]
    return [f for f in found if f not in _VESSELS]


# A cup names its drink when nothing else is named: run 29, 11:17 "Buyur, ikinci fincanın
# kefaretini ödedin" served Klaus's lunch order free (the treat "ikinci fincanı bedava")
# and the coffee carried over was billed 25 TL; the toast at 11:24 was free
# (hakem-kosu29 #4). A plate names no one thing.
CUP_RE = re.compile(r"\bfincan", re.I)
GLASS_RE = re.compile(r"\bbarda[kğ]", re.I)


def _vessel_things(text):
    """["coffee"] for a cup, ["a drink"] for a glass, else []."""
    return ["coffee"] if CUP_RE.search(text or "") else \
        ["a drink"] if GLASS_RE.search(text or "") else []


def _clauses_for(guest, clauses, guests):
    """The guest's serving clauses: the first naming them and the unnamed ones after it,
    up to one naming another guest. "Buyur Klaus, kahven hazır. Pasta da yanında" is the
    coffee and the pasta (run 19 16:40)."""
    out = []
    for clause in clauses:
        names = [g for g in guests if _named_in(g, [clause])]
        if names:
            if out:
                break
            if guest in names:
                out.append(clause)
        elif out:
            out.append(clause)
    return " ".join(out) or None


def _note_ready(scratch, text, to, owners):
    """The owner says a guest's thing is ready ("Klaus, pastan hazır"): entry["ready"],
    the things, so the guest taking it himself is served (_counter_take). Not handed
    over, so nothing is billed yet. Not in a question, not a promise.

    Leave to take it ("Dolapta peynir ve ekmek var, onu al", PERMIT_RE) is entry["permit"]
    too: whatever the guest's next action names is taken (run 20: held 2.5 h as waiting)."""
    address = getattr(scratch, "act_address", None) or ""
    for place, owner in owners.items():
        if owner != scratch.name or place not in address:
            continue
        guests = _guests.get(place) or {}
        for sentence in _SENTENCE_RE.split(text or ""):
            clause = "" if "?" in sentence else _unpromised(_affirmed(sentence))
            permit = bool(PERMIT_RE.search(clause))
            whats = (READY_HERE_RE.search(clause) or permit) and _foods_named(clause) \
                and _things(clause)
            if permit:
                whats = whats or ["a meal", "a snack", "coffee"]
            if not whats:
                continue
            named = [g for g in guests if _named_in(g, [clause])]
            for guest in named or [g for g in guests if g in str(to or "")]:
                guests[guest]["ready"] = whats
                for what in whats:
                    (guests[guest].get("not_ready") or {}).pop(_kind_of(what), None)
                if permit:
                    guests[guest]["permit"] = True


def _note_not_ready(scratch, text, owners):
    """The owner says a thing is not there yet (NOT_READY_RE) in her place: each guest
    there gets entry["not_ready"][kind] = now (a counter take of it is no take)."""
    now = getattr(scratch, "curr_time", None)
    address = getattr(scratch, "act_address", None) or ""
    if not now or not text:
        return
    kinds = set()
    for sentence in _SENTENCE_RE.split(text):
        if sentence.rstrip().endswith("?"):
            continue
        for part in _PART_RE.split(sentence):
            if not NOT_READY_RE.search(part):
                continue
            named = _things(part) if _foods_named(part) else []
            kinds |= {_kind_of(w) for w in named} or ({"snack"} if BAKING_RE.search(part)
                                                       else set())
    if not kinds:
        return
    for place, owner in owners.items():
        if owner != scratch.name or place not in address:
            continue
        for entry in (_guests.get(place) or {}).values():
            entry.setdefault("not_ready", {}).update({kind: now for kind in kinds})


def _not_ready(entry, kind, now):
    """The owner said `kind` is not there yet (_note_not_ready) within NOT_READY_KEPT."""
    at = ((entry or {}).get("not_ready") or {}).get(kind)
    return bool(at and now and datetime.timedelta(0) <= now - at <= NOT_READY_KEPT)


def _note_treat(scratch, text, to, owners):
    """The owner's sentence with a treat (GIFT_RE, ON_ME_RE, PRIZE_RE) or a taste (TASTE_RE),
    not for later, naming a guest, else said to them: entry["treat"] = {"at", "all", "firm",
    "taste"}. The next serving to them within TREAT_KEPT has it free (_treated): run 23,
    "Tamam, ödülün tezgâhta" at 11:50, the coffee billed at 11:55.

    A treat naming its thing is that thing ("Kahve benden": the sandwich is paid); one
    naming none is the next serving. A taste is only of the thing its sentence names and
    not yet served this visit: "Yanına bir kurabiye koydum, tadına bak" with the ordered
    coffee billed both, "Nasıl, tadına bak bakalım?" after the coffee made the sandwich
    20 minutes later free (inceleme-b30 #4)."""
    now = getattr(scratch, "curr_time", None)
    address = getattr(scratch, "act_address", None) or ""
    if not now or not text:
        return
    for place, owner in owners.items():
        if owner != scratch.name or place not in address:
            continue
        guests = _guests.get(place) or {}
        for sentence in _SENTENCE_RE.split(text):
            firm = bool(_gift(sentence) or ON_ME_RE.search(sentence)
                        or PRIZE_RE.search(sentence))
            if not (firm or TASTE_RE.search(sentence)) or LATER_TREAT_RE.search(sentence):
                continue
            kinds = {_kind_of(w) for w in (_things(sentence) if _foods_named(sentence)
                                            else _vessel_things(sentence))}
            named = [g for g in guests if _named_in(g, [sentence])]
            for guest in named or [g for g in guests if g in str(to or "")]:
                entry = guests[guest]
                taste = set() if firm else kinds - _had_kinds(entry)
                if not firm and not taste:
                    continue  # a taste of what was served, or of nothing named
                held = entry.get("treat")
                if held and now - held["at"] > TREAT_KEPT:
                    held = None
                held = held or {"all": False, "firm": set(), "taste": set()}
                entry["treat"] = {"at": now, "all": held["all"] or (firm and not kinds),
                                  "firm": held["firm"] | (kinds if firm else set()),
                                  "taste": held["taste"] | taste}


def _had_kinds(entry):
    """The kinds served to or paid by this visit's guest so far."""
    served, who = entry.get("served"), entry.get("who")
    had = {_kind_of(served["what"])} if served and served["what"] != "nothing" else set()
    return had | (_paid(who) if who is not None else set())


def _treated(entry, now, whats):
    """The things of this serving a treat said to this guest within TREAT_KEPT makes free
    (_note_treat), or None when there is none. A treat naming nothing is spent by this
    serving; a named one by the serving of its thing. A taste is free only when not
    ordered or come for."""
    said = entry.get("treat")
    if not said or not now or now - said["at"] > TREAT_KEPT:
        entry.pop("treat", None)
        return None
    ordered = {_kind_of(w) for w in _things(entry.get("order")) + _things(entry.get("came_for"))}
    if said["all"]:
        entry.pop("treat")
        return set(whats)
    free = {w for w in whats if _kind_of(w) in said["firm"]
            or (_kind_of(w) in said["taste"] and _kind_of(w) not in ordered)}
    kinds = {_kind_of(w) for w in whats}
    said["firm"], said["taste"] = said["firm"] - kinds, said["taste"] - kinds
    if not said["firm"] | said["taste"]:
        entry.pop("treat")
    return free


def _serve(owner, guest, entry, whats, gift, text, place):
    """One serving: the entry's state, both ledgers, and the bill for what is new.

    What is free is per thing (_treated); gift (a treat word anywhere in the line) frees
    the whole serving only when no treat was noted for the guest."""
    who = entry.get("who")
    now = getattr(owner, "curr_time", None)
    new = [w for w in whats if who is None or _kind_of(w) not in _paid(who)]
    before = entry["served"]
    again = False
    if before is not None and before["what"] != "nothing" and not new:
        if not _handed_again(owner, guest, entry, whats, text):
            return  # served again (after a compaction): nothing new, no second bill
        again = True
    for what in whats:
        (entry.get("not_ready") or {}).pop(_kind_of(what), None)
    free = _treated(entry, now, whats)
    free = (set(whats) if gift else set()) if free is None else free
    gift = set(whats) <= free
    main = max(whats, key=lambda w: _RANK[_kind_of(w)])
    if before is None or before["what"] == "nothing" \
            or _RANK[_kind_of(main)] > _RANK[_kind_of(before["what"])]:
        entry["served"] = {"what": main, "gift": gift}
    _note_serving(owner, guest, entry, text, gift)
    _note_had(entry, whats, now)
    # At a till the one bill is _pay_at_till's: a serving line adds none (kept apart from
    # the guest's own eating, it billed the same meal twice)
    billed = who is not None and _till_owner(place) is None
    if who is not None:
        for what in new if billed else ():
            _bill(who, _kind_of(what), what, what in free, place, owner.name)
        if again:
            # A second one handed over is eaten too: run 24 13:47, "tezgah arkasından bir
            # kurabiye alıp Maria'ya uzatıyor" after the 11:48 cookie fed nobody and
            # "kurabiyesini bitirip" relieved nothing (hakem-kosu24 #5). And it is a sale:
            # run 26, the cookie two hours after the first was billed 0 (hakem-kosu26 #7);
            # a second coffee too (run 28, Maria's 17:49 after 17:03, hakem-kosu28 #5)
            kinds = {_kind_of(w) for w in whats} & AGAIN_KINDS
            for kind in kinds:
                what = next(w for w in whats if _kind_of(w) == kind)
                if billed and what not in new and what not in free:
                    _charge(who, kind, what, place, owner.name)
            entry.get("fed", set()).difference_update(kinds)
        _feed_seated(who, entry, whats if again else new, text)


def _note_had(entry, whats, now):
    """entry["had_at"][kind]: when the guest last got a thing of each kind this visit (a
    serving or a counter take), so a second one a sitting later is told from the same one."""
    if now:
        had = entry.setdefault("had_at", {})
        for what in whats:
            had[_kind_of(what)] = now


AGAIN_KINDS = {"meal", "snack", "drink"}  # what is had again a sitting later (_handed_again)


def _handed_again(owner, guest, entry, whats, text):
    """Another food or drink handed over to a guest who had it this visit: a new serving
    (not billed) when the owner's words are new and the last serving was a sitting ago
    (needs.MEAL_GAP_MIN). The same action on every step, or a compaction's repeat of the
    line, is the same serving."""
    kinds = {_kind_of(w) for w in whats} & AGAIN_KINDS
    if not kinds:
        return False
    # The last of these kinds the guest got, served or taken at the counter (_note_had)
    had = [t for k, t in (entry.get("had_at") or {}).items() if k in kinds and t]
    now = getattr(owner, "curr_time", None)
    last = max(had) if had else (entry.get("served") or {}).get("at")
    if not now or (last and (now - last).total_seconds() < MEAL_GAP_MIN * 60):
        return False
    said = " ".join(str(text).split())
    return not any(g == guest and x == said and t.date() == now.date()
                   for t, g, x, _gift in getattr(owner, "servings", None) or [])


def _feed_seated(who, entry, whats, text):
    """A guest seated at the table eats what is handed over: the bill implies the meal.
    Run 21, 17:31:30: Klaus paid 60 TL for the soup under his own "akşam yemeğini
    bekliyor", and "çorbasını bitirip yurda dönüyor" was a walk; hunger 84 -> 98.
    Once per kind and visit (entry["fed"]); eating it later goes on at the sitting's
    pace (fed_at_serving). Not on the way: the eating caption feeds then. Seated after the
    walk its caption names is seated: run 26, Klaus sat 11:28-11:46 under "tuvaletten çıkıp
    kafe masasına oturuyor, ..." and the served cookie fed nothing (hakem-kosu26 #7)."""
    action = getattr(who, "act_description", None) or ""
    if not _on_site(who) or (is_travel(action) and not after_walk(action)):
        return
    fed = entry.setdefault("fed", set())
    for kind in ("meal", "snack"):
        if kind in fed or kind not in {_kind_of(w) for w in whats}:
            continue
        fed.add(kind)
        named = [t for t in _foods_named(text) if _kind_of(_named(t) or "") == kind]
        ate = f"{_his(named[0])} yiyor" if named else \
            {"meal": "servis edilen yemeği yiyor", "snack": "servis edilen atıştırmalığı yiyor"}[kind]
        fed_served(who, kind, ate)


def fed_at_serving(scratch, kind, owners=None):
    """This guest was fed `kind` when it was served this visit (_feed_seated)."""
    place, _owner = _host(scratch, owners)
    entry = (_guests.get(place) or {}).get(scratch.name) if place else None
    return bool(entry and kind in (entry.get("fed") or ()))


def ordered(scratch, text, to=None, owners=None):
    """A guest's line naming food or drink to the owner is their order (priced from it)."""
    owners = OWNERS if owners is None else owners
    if not text or not _named(text) or _refuses(text) or _echoes_offer(text):
        return
    for place, guests in _guests.items():
        entry, owner = guests.get(scratch.name), owners.get(place)
        if entry and owner and (not to or owner in str(to)):
            asked_before = entry.get("order_at")
            entry["order"] = text
            # When it was first asked for: "Benim sandviç nerede?" is no new order. After
            # a serving, a thing not had yet is a new ask (hakem-kosu26 #2)
            served_at = (entry.get("served") or {}).get("at")
            now = getattr(scratch, "curr_time", None)
            if asked_before and served_at and asked_before <= served_at and now \
                    and _wanted_unhad(entry):
                entry["order_at"] = now
            entry.setdefault("order_at", now)


def _wanted_unhad(entry):
    """The food or drink kinds the entry's order names that this visit has not had."""
    wanted = {_kind_of(w) for w in _things(entry.get("order"))} & {"meal", "snack", "drink"}
    return wanted - _had_kinds(entry)


def _waiting_since(entry):
    """Since when the guest waits to be served: their arrival while served nothing, or an
    order asked after the last serving for a thing not had yet (a held eating caption,
    _hold_caption; a new ask, ordered()); None when not waiting.

    Run 26: Maria's own "erken öğle yemeği yiyor" (12:14) after the 09:43 latte was her
    order, and the owner's walk-up and "go over" never came (hakem-kosu26 #2)."""
    served = entry.get("served")
    if served is None:
        return entry.get("since")
    asked, at = entry.get("order_at"), served.get("at")
    if not asked or not at or asked <= at or not _wanted_unhad(entry):
        return None
    return asked


def _refuses(text):
    """No or not now (DECLINE_RE, NOT_NOW_RE) with nothing asked for in the line; the
    deferral itself ("sonra alırım") asks for nothing."""
    text = text or ""
    return bool((DECLINE_RE.search(text) or NOT_NOW_RE.search(text))
                and not _asks(NOT_NOW_RE.sub(" ", text)))


def _echoes_offer(text):
    """Every sentence naming food only echoes an offer (ECHO_RE), nothing is asked for and
    no yes said (ACCEPT_RE): "Sıcak çikolata mı? Tok olmasam ..." (run 25). "Kahve
    gelmeyecek mi?" is no echo; "Tost mu? Harika olur!" is an order."""
    food = [s.strip() for s in _SENTENCE_RE.split(text or "") if _named(s)]
    echo = [ECHO_RE.search(s) for s in food]
    return bool(food) and all(m and FOOD_THING_RE.search(m.group(1).split()[-1]) for m in echo) \
        and not (_asks(text) or ACCEPT_RE.search(text))


def only_drinks(scratch, owners=None):
    """[(guest, came_for, drink)] in this owner's place: came to eat, got only a drink."""
    owners = OWNERS if owners is None else owners
    address = getattr(scratch, "act_address", None) or ""
    out = []
    for place, owner in owners.items():
        if owner == scratch.name and place in address:
            for guest, entry in (_guests.get(place) or {}).items():
                served = entry["served"]
                if served and served["what"] in DRINKS + ("water",) and entry.get("came_for"):
                    out.append((guest, entry["came_for"],
                                {"coffee": "kahve", "water": "su"}.get(served["what"],
                                                                     "bir içecek")))
    return out


def _note_serving(owner, guest, entry, text, gift):
    """A serving for both sides' day ledger: owner.servings [(at, guest, text, gift)],
    guest.served_by [(at, owner, text)]. A compaction made Isabella serve twice."""
    now = getattr(owner, "curr_time", None)
    if not now:
        return
    text = " ".join(str(text).split())
    entry["served"]["at"] = now
    owner.servings = ((getattr(owner, "servings", None) or [])
                      + [(now, guest, text, gift)])[-LEDGER_MAX:]
    who = entry.get("who")
    if who is not None:
        who.served_by = ((getattr(who, "served_by", None) or [])
                         + [(now, owner.name, text)])[-LEDGER_MAX:]


def guests_here(scratch, owners=None):
    """{guest: their entry} in the owned place this owner is standing in, served or not."""
    owners = OWNERS if owners is None else owners
    address = getattr(scratch, "act_address", None) or ""
    out = {}
    for place, owner in owners.items():
        if owner == scratch.name and place in address:
            out.update(_guests.get(place) or {})
    return out


def declined(scratch, text, to=None, owners=None):
    """A guest's line to the owner wanting nothing: no longer waiting, nothing to pay."""
    owners = OWNERS if owners is None else owners
    if not text or not (DECLINE_RE.search(text) or _refuses(text)):
        return
    for place, guests in _guests.items():
        entry, owner = guests.get(scratch.name), owners.get(place)
        if entry and owner and entry["served"] is None and (not to or owner in str(to)):
            entry["served"] = {"what": "nothing", "gift": True}


def unserved(scratch, owners=None):
    """[(guest, since)] waiting unserved in a place this owner is standing in (since: the
    arrival, or the open order's ask, _waiting_since)."""
    owners = OWNERS if owners is None else owners
    address = getattr(scratch, "act_address", None) or ""
    out = []
    for place, owner in owners.items():
        if owner == scratch.name and place in address:
            for guest, entry in (_guests.get(place) or {}).items():
                since = _waiting_since(entry)
                if since:
                    out.append((guest, since))
    return sorted(out, key=lambda x: x[1])


def _visit_key(scratch, visit=None):
    visit = visit or getattr(scratch, "money_visit", None)
    if visit:
        return f"{visit[0]}@{visit[1]}"
    return f"{scratch.act_description or ''}@{getattr(scratch, 'act_start_time', None)}"


def _paid(scratch, visit=None):
    """Kinds paid for (or treated to) this visit: {"meal", "snack", "drink", "purchase"}.

    money_last_paid is "<visit>#meal+drink"; the old "<visit>" (a drink) and
    "<visit>+meal" (everything) are still read. visit: another than the current one.
    """
    key, last = _visit_key(scratch, visit), getattr(scratch, "money_last_paid", None) or ""
    if last == key:
        return {"drink"}
    if last == f"{key}+meal":
        return set(PRICES)
    return set(last[len(key) + 1:].split("+")) if last.startswith(f"{key}#") else set()


def _bill(scratch, kind, what, gift, place, owner, visit=None):
    """Charge one kind once per visit (a treat marks it paid); credit the place's owner.

    A coffee and then dinner are two bills, and so is a coffee served after the
    meal; the same sandwich at the counter and at the table is one.
    """
    paid = _paid(scratch, visit)
    if kind in paid:
        return
    # A treat is that one thing: a treated sandwich at 11:13 made Maria's 12:36 coffee
    # and her 13:04 lunch from the fridge free (run 15)
    _mark_paid(scratch, paid | {kind}, visit)
    if gift:
        return
    _charge(scratch, kind, what, place, owner)


def _mark_paid(scratch, kinds, visit=None):
    scratch.money_last_paid = f"{_visit_key(scratch, visit)}#" + "+".join(sorted(kinds))


def _charge(scratch, kind, what, place, owner):
    """Take the price of `kind` from the persona; the place's owner is credited.

    The price the owner named for it this visit, if any (_note_price)."""
    entry = (_guests.get(place) or {}).get(scratch.name) or {}
    usual = PRICES[kind]
    if _till_owner(place) is not None:
        usual = places.active().price(place, kind)
        usual = PRICES[kind] if usual is None else usual
    price = (entry.get("prices") or {}).get(kind, usual)
    if price <= 0:
        return  # water: free, nothing to pay or to tell
    scratch.money -= price
    # "you now have 440 TL" right after paying read as good news ("relief")
    scratch.money_spent = f"you just paid {price} TL for {what} at {place or 'the place'}"
    _ledger(scratch, you_paid_text(price, what, place))
    if owner and owner != scratch.name:
        _pending_income.setdefault(owner, []).append((scratch.name, price, place))


def _host(scratch, owners=None):
    """(place, owner) of someone else's place this persona stands in, else (None, None)."""
    owners = OWNERS if owners is None else owners
    address = getattr(scratch, "act_address", None) or ""
    home = ":".join((getattr(scratch, "living_area", None) or "").split(":")[:2])
    if home and address.startswith(home):
        return None, None
    for place, owner in owners.items():
        if place in address:
            return (None, None) if owner == scratch.name else (place, owner)
    return None, None


def _owner_away(owner, place):
    """The owner was last seen outside `place` (not known: in)."""
    seen = _people.get(owner) if owner else None
    return bool(seen is not None and place
                and place not in (getattr(seen, "act_address", None) or ""))


def _counter_take(action, kind, entry=None):
    """The guest takes it themselves at the counter (named by the action), or takes what
    the owner said is ready for them (entry["ready"], _note_ready): run 19, "pastasını
    alıp müşteri koltuğuna oturarak yiyor" after "pastan hazır"."""
    if not action or NOT_TAKEN_RE.search(action):
        return False
    if COUNTER_TAKE_RE.search(action) or (kind and AT_COUNTER_RE.search(action)):
        return True
    ready = (entry or {}).get("ready")
    permit = bool((entry or {}).get("permit"))
    if not ready or not (permit or SHOP_TAKE_RE.search(action)):
        return False
    # Taken now, had later: "kahvesini alıp masasına oturuyor" eats nothing yet; what it
    # names is the kind (inceleme-b24 #2)
    what = _named(action)
    kind = kind or (_kind_of(what) if what else None)
    if permit:
        # Told to take it herself: what she then eats, drinks or takes is taken ("aldığı
        # peynir ve ekmeği yiyor", run 20), whatever the permission named
        return bool(hunger_kind(action) or (what and PERMIT_TAKE_RE.search(action)))
    return bool(kind and kind in {_kind_of(w) for w in ready})


def _ordered_kinds(entry):
    """The kinds this visit's guest asked for, came for or was told are ready."""
    whats = _things(entry.get("order")) + _things(entry.get("came_for")) \
        + list(entry.get("ready") or [])
    return {_kind_of(w) for w in whats}


# Food the guest brought is their own: eaten, never billed, never "waiting" for it
# (inceleme-b20 #5: "evden getirdiği sandviçi yiyor" became "sandviçini bekliyor")
BROUGHT_RE = re.compile(r"\bevden\b|termos|(yanında|kendi) getirdiği|çantasından", re.I)


def may_eat(scratch, kind, action=None, owners=None):
    """Eating or drinking `kind` here relieves hunger and is billed.

    In someone else's place only what was handed over (served()) or taken at the
    counter: Klaus ate a dinner nobody brought while Isabella was still asking
    "bir şey ister misin?", was billed 60 TL and fed 100->50 (run 14).
    """
    place, _owner = _host(scratch, owners)
    if not place or not kind:
        return True
    action = getattr(scratch, "act_description", None) if action is None else action
    # A shut place sells nothing (the door is shut to those outside, closed_door); one who is
    # still inside after closing eats only what they brought
    if shop_open(places.active().town, place, getattr(scratch, "curr_time", None), True) is False \
            and not BROUGHT_RE.search(action or "") and stand_in(place) is not scratch:
        return False
    entry = (_guests.get(place) or {}).get(scratch.name)
    taken = _counter_take(_low(action), kind, entry) \
        and not _not_ready(entry, kind, getattr(scratch, "curr_time", None))
    if taken or kind in _paid(scratch) or BROUGHT_RE.search(action or ""):
        return True  # paid this visit (served, whatever the entry says now), or brought
    # What was served, or anything with a served meal ("a meal comes with its drink"). A
    # served snack is no coffee: a counter cookie let an unserved drink through (B27a)
    served = entry and entry.get("served")
    return bool(served and served["what"] != "nothing"
                and (_kind_of(served["what"]) in (kind, "meal")
                     or kind in (served.get("kinds") or ())))


# What a guest eats that nobody served is what they wait for: run 17, 12:05-12:16 Klaus
# "Isabella'nın hazırladığı sandviçi alıp ... yavaş yavaş yiyor" was fed nothing, but
# Isabella read it in NEARBY and said "Sandviçi sen aldın ya".
_POSSESSIVE = {"su": "suyunu", "suyu": "suyunu", "simit": "simidini",
               "yoğurt": "yoğurdunu", "yemeğ": "yemeğini", "kahvalt": "kahvaltısını"}
_HARMONY = {"a": "ı", "ı": "ı", "e": "i", "i": "i", "o": "u", "u": "u", "ö": "ü", "ü": "ü"}
_VESSELS = ("tabak", "fincan", "bardak")


def _his(word):
    """ "sandviç" -> "sandviçini", "çorba" -> "çorbasını", "yemek" -> "yemeğini"."""
    if word in _POSSESSIVE:
        return _POSSESSIVE[word]
    vowels = [c for c in word if c in _HARMONY]
    v = _HARMONY[vowels[-1]] if vowels else "i"
    if word[-1] in _HARMONY:
        return f"{word}s{v}n{v}"
    if word.endswith("k") and len(vowels) > 1:
        word = word[:-1] + "ğ"
    return f"{word}{v}n{v}"


def _waiting_for(action, kind):
    """ "sandviçini bekliyor": the thing of `kind` the action names (else the first)."""
    things = [_low(m.group(0)) for m in FOOD_THING_RE.finditer(action or "")]
    things = [t for t in things if t not in _VESSELS]
    pick = next((t for t in things if _kind_of(_named(t) or "") == kind),
                things[0] if things else None)
    return f"{_his(pick)} bekliyor" if pick else "siparişini bekliyor"


def _unserved_kind(scratch, owners):
    """The kind a guest's action eats or drinks that may not be eaten here, else None.

    In someone else's place, on site and not on the way, not taken at the counter.
    """
    action = getattr(scratch, "act_description", None) or ""
    place = _host(scratch, owners)[0]
    if not place or not _on_site(scratch) or is_travel(action):
        return None
    low = _low(action)
    kind = hunger_kind(action) or (
        "drink" if _matches(COFFEE_WORDS, low) and EATING_NOW_RE.search(low) else None)
    entry = (_guests.get(place) or {}).get(scratch.name)
    if not kind or _counter_take(low, kind, entry) or may_eat(scratch, kind, low, owners):
        return None
    return kind


def waiting_caption(scratch, owners=None):
    """ "sandviçini bekliyor" while a guest's action eats what was not served, else None."""
    kind = _unserved_kind(scratch, owners)
    return _waiting_for(scratch.act_description, kind) if kind else None


def _hold_caption(scratch, guest, owners):
    """Rewrite an unserved guest's eating caption to waiting; back once it is served.

    guest["held_caption"]: (waiting, the action as decided, kind); guest["blocked"] as
    for any meal nobody brought (nothing_brought).
    """
    held = guest.get("held_caption")
    if held and scratch.act_description == held[0]:
        if may_eat(scratch, held[2], _low(held[1]), owners):
            scratch.act_description = held[1]  # served now: the meal as decided
            guest.pop("held_caption")
        return
    if held and (is_travel(scratch.act_description or "") or not _on_site(scratch)):
        return  # a walk in between: the wait comes back on arrival (inceleme-b20 #6)
    guest.pop("held_caption", None)
    if toilet_trip(scratch.act_description or "", getattr(scratch, "act_address", None) or ""):
        # The toilet first: run 29, 17:22 "Hobbs Cafe'ye yürüyor, orada yemek yiyip tuvalete
        # gidecek" became "yemeğini bekliyor" on the toilet tile, bladder 70 -> 77 for 20 min
        # (hakem-kosu29 #3)
        return
    kind = _unserved_kind(scratch, owners)
    if kind:
        if _unasked(scratch.act_description, kind, guest):
            # Nothing named, nothing of it asked for, come for or ready: no wait to write
            # (a named thing is still what is waited for, run 17). Run 21 12:25,
            # Maria's own "hafif bir şeyler atıştırıyor" became "siparişini bekliyor", the
            # invented order was served and billed ("bir şey istemiştim sanki, unuttun mu?").
            # Nothing waited for is nothing missing either: "Önünde yiyecek yok, sana henüz
            # bir şey getirilmedi" under it nudged the invented order (inceleme-b28 #5)
            guest.pop("blocked", None)
            return
        guest["blocked"] = kind  # not fed, not billed; the owner serves here
        if kind not in {_kind_of(w) for w in _things(guest.get("order"))}:
            # Sitting down to eat it here is ordering it now: run 22 11:13, Maria's slot
            # "Hobbs Cafe'de öğle yemeğini yiyor" with only a coffee served waited 34 min
            # as "yemeğini bekliyor", and Isabella, never told, said "Yemeğin tam önünde"
            old = guest.get("order")
            guest["order"] = " ".join(filter(None, (scratch.act_description, old)))
            if not old or guest.get("served"):
                guest["order_at"] = getattr(scratch, "curr_time", None)
        waiting = _waiting_for(scratch.act_description, kind)
        guest["held_caption"] = (waiting, scratch.act_description, kind)
        scratch.act_description = waiting


def _unasked(action, kind, guest):
    """Eating `kind` names no food, and none of it was asked for, come for or is ready."""
    return not _foods_named(action) and not {kind, "meal"} & _ordered_kinds(guest)


def served_here(scratch, kind, owners=None):
    """In someone else's place and `kind` was handed over, paid or taken there (may_eat)."""
    place, _owner = _host(scratch, owners)
    return bool(place) and may_eat(scratch, kind, owners=owners)


def nothing_brought(scratch, owners=None):
    """The owner's first name when this guest tried to eat what nobody brought, else None."""
    place, owner = _host(scratch, owners)
    entry = (_guests.get(place) or {}).get(scratch.name) if place else None
    blocked = entry and entry.get("blocked")
    if not blocked or may_eat(scratch, blocked, "", owners):
        return None
    return owner.split()[0]


def _taken_on_the_way(scratch, guest, action):
    """ "tezgâhtan bir filtre kahve alıp masasına dönüyor": taken at the counter on the
    way to the table is served (billed when had). Run 18 held it as "kahvesini bekliyor"."""
    now = getattr(scratch, "curr_time", None)
    whats = [w for w in _things(action) if not _not_ready(guest, _kind_of(w), now)]
    if not whats or not _counter_take(action, None, guest):
        return
    # Every thing it names: "Tezgâhın arkasına geçip son kurabiyeyi ve bir kahveyi alıyor"
    # (run 23) took the cookie only, and the coffee was "kahvesini bekliyor"
    what = max(whats, key=lambda w: _RANK[_kind_of(w)])
    kind, served = _kind_of(what), guest["served"]
    if served is None or served["what"] == "nothing" \
            or _RANK[kind] > _RANK[_kind_of(served["what"])]:
        guest["served"] = served = {"what": what, "gift": False, "counter": True,
                                    "at": getattr(scratch, "curr_time", None)}
    served.setdefault("kinds", set()).update(_kind_of(w) for w in whats)
    took = (_visit_key(scratch), getattr(scratch, "act_start_time", None))
    if guest.get("took") != took:
        guest["took"] = took
        _note_had(guest, whats, getattr(scratch, "curr_time", None))
    guest.pop("blocked", None)
    # One leave to take it is one take: kept, every later eating caption of the visit was
    # a take and a bill, nothing served (inceleme-b26 #2)
    guest.pop("permit", None)


# The rest of what was had is no new one: "tezgâhtan sandviçinin kalanını alıp yiyor"
LEFTOVER_RE = re.compile(r"\bkalan|\bartan|\byarım kalan|\bthe rest\b|\bleftover", re.I)


def _taken_again(guest, taken, took, now, paid, action=""):
    """The things of a new counter take (took: its visit and action start) of a meal or a
    snack this visit already paid and had a sitting ago (MEAL_GAP_MIN): one more, billed and
    eaten again (entry["fed"] cleared). Run 26 11:42, "tezgâhtan bir kurabiye alıp masasında
    yemeye başlıyor" two hours after the 09:43 cookies: billed 0, hunger 53 -> 58."""
    if guest.get("took") == took or not now or LEFTOVER_RE.search(action or ""):
        return []
    had = guest.get("had_at") or {}
    out = []
    for what in taken:
        kind = _kind_of(what)
        last = had.get(kind)
        if kind in ("meal", "snack") and kind in paid and last \
                and (now - last).total_seconds() >= MEAL_GAP_MIN * 60 \
                and kind not in {_kind_of(w) for w in out}:
            out.append(what)
    guest.get("fed", set()).difference_update(_kind_of(w) for w in out)
    return out


def _buying(action):
    """A shopping action: a buy word, or taking the goods (in a shop, see _pay)."""
    return bool(_matches(BUY_WORDS, action)
                or (SHOP_TAKE_RE.search(action) and not NOT_BOUGHT_RE.search(action)))


def _pay(scratch, action, owners):
    """Pay for what is eaten where food is sold, or a purchase, once per visit, on site.

    A serving is billed by served() when it is handed over. In someone else's
    place a guest pays (and eats) only what was served or taken at the counter
    (may_eat); elsewhere where food is sold, what is eaten.
    """
    address = scratch.act_address or ""
    visit = _visit(scratch, action, address)
    guest = _note_guest(scratch, visit, address, owners)
    if guest is not None:
        _hold_caption(scratch, guest, owners)
        action = _low(scratch.act_description)
        if not _on_site(scratch) or is_travel(action):
            _taken_on_the_way(scratch, guest, action)
    if not _on_site(scratch) or is_travel(action):
        # Still on the way: "Kahvesini alıp Hobbs Cafe'ye yürüyor" is a coffee
        # carried from home, not a meal bought at the cafe; from a shop it is goods
        _walk_out_purchase(scratch, action, owners)
        _remember_goods(scratch)
        _finished_on_the_way(scratch, guest, action)
        return
    _remember_goods(scratch)
    # Home is the building (world:sector), not just the room you sleep in
    home = ":".join((scratch.living_area or "").split(":")[:2])
    if home and address.startswith(home):
        return
    owner = next((o for place, o in owners.items() if place in address), None)
    if owner == scratch.name:
        return  # your own cafe is free
    place = visit[0] if visit else ""
    sector = address.split(":")[1] if address.count(":") >= 1 else ""
    till = _till_owner(sector)
    if till is not None:
        _pay_at_till(scratch, action, sector, till, place or sector)
        return
    # As written: a name before "yerken" is someone else's meal (needs._own_meal)
    kind = hunger_kind(scratch.act_description or action) or (
        "drink" if _matches(COFFEE_WORDS, action) and EATING_NOW_RE.search(action) else None)
    if kind and BROUGHT_RE.search(action):
        return  # brought from home: their own, not billed
    if guest is not None and _counter_take(action, kind, guest):
        # "tezgâhtan bir kurabiye alıyor": bought at the counter, then eaten. Every thing
        # named is taken: "son kurabiyeyi ve bir kahveyi alıyor" billed the cookie only
        guest.pop("permit", None)  # the leave to take it is spent (_taken_on_the_way)
        whats = _things(action)
        if kind and kind not in {_kind_of(w) for w in whats}:
            whats.append({"meal": "a meal", "snack": "a snack"}.get(kind) or "coffee")
        kind = kind or (_kind_of(whats[0]) if whats else None)
        away = bool(kind) and _owner_away(owner, place)
        paid = _paid(scratch)
        now = getattr(scratch, "curr_time", None)
        taken = [w for w in whats
                 if (away or _kind_of(w) == "meal" or "meal" not in paid)
                 and not _not_ready(guest, _kind_of(w), now)]
        if kind and _not_ready(guest, kind, now):
            guest["blocked"] = kind  # what she said is not there yet: not fed, not billed
        if taken:
            what = max(taken, key=lambda w: _RANK[_kind_of(w)])
            served = guest["served"]
            if served is None or served["what"] == "nothing" \
                    or _RANK[_kind_of(what)] > _RANK[_kind_of(served["what"])]:
                guest["served"] = {"what": what, "gift": False, "counter": True,
                                   "at": getattr(scratch, "curr_time", None)}
            if not (kind and _not_ready(guest, kind, now)):
                guest.pop("blocked", None)
            took = (_visit_key(scratch), getattr(scratch, "act_start_time", None))
            again = _taken_again(guest, taken, took, now, paid, action)
            if again:
                # A new sitting: needs ran first this step and closed it on the old one
                scratch.hunger_relief = None
            if guest.get("took") != took:
                guest["took"] = took
                _note_had(guest, taken, now)
            if not away:
                free = _treated(guest, now, taken) or set()
                for w in taken:
                    _bill(scratch, _kind_of(w), w, w in free, place, owner)
                for w in again:
                    if w not in free:
                        _charge(scratch, _kind_of(w), w, place, owner)
            elif getattr(scratch, "money_took", None) != took:
                # The owner is out: what is taken from her fridge is bought, its kinds,
                # once per take, whatever was treated or paid before in the visit
                scratch.money_took = took
                _mark_paid(scratch, _paid(scratch) | {_kind_of(w) for w in taken})
                for w in taken:
                    _charge(scratch, _kind_of(w), w, place, owner)
        return
    if kind:
        if not (owner or _food_sold(sector)):
            return  # own food in the library or the dorm kitchen
        if not may_eat(scratch, kind, action, owners):
            if guest is not None and not _unasked(scratch.act_description, kind, guest):
                guest["blocked"] = kind  # nothing brought yet: not fed, not billed
            return
        if kind != "meal" and "meal" in _paid(scratch):
            return  # the coffee with the meal is part of it
        what = {"meal": "a meal", "snack": "a snack"}.get(kind) or _drink(action) or "coffee"
        _bill(scratch, kind, what, _gift(action), place, owner)
    elif _buying(action) and _is_shop(sector):
        _purchase(scratch, place, owner)


def _pay_at_till(scratch, action, sector, owner, place):
    """A guest's own eating or buying at a till is billed at the venue's price, once per
    kind per visit, and credited to the owner. The owner and the shift staff eat free."""
    if owner == scratch.name or _on_shift(scratch, sector) \
            or (stand_in(sector) is scratch):
        return
    if not shop_open(places.active().town, sector, getattr(scratch, "curr_time", None), True):
        return  # outside its hours or a holiday: nothing is sold (no flapping on the owner's walks)
    kind = hunger_kind(scratch.act_description or action) or (
        "drink" if _matches(COFFEE_WORDS, action) and EATING_NOW_RE.search(action) else None)
    if kind:
        if BROUGHT_RE.search(action) or (kind != "meal" and "meal" in _paid(scratch)):
            return
        what = {"meal": "a meal", "snack": "a snack"}.get(kind) or _drink(action) or "coffee"
        _bill(scratch, kind, what, False, place, owner)
    elif _buying(action) and _is_shop(sector):
        _purchase(scratch, place, owner)


def _purchase(scratch, place, owner, visit=None):
    """Bill the shopping once per visit, and keep what was bought."""
    if "purchase" in _paid(scratch, visit):
        return
    # What was bought goes into the ledger a compaction keeps (run 19: the balloons
    # were bought three times)
    bought = " ".join((scratch.act_description or "").split())
    bought = bought if len(bought) <= 50 else bought[:49] + "…"
    _bill(scratch, "purchase", f'your shopping ("{bought}")', False, place, owner, visit)
    # What was bought, for "you already shopped here today" (the same
    # balloons were bought at 09:47 and again at 14:12)
    kept = getattr(scratch, "purchases", None) or []
    scratch.purchases = (kept + [(scratch.curr_time, place, scratch.act_description or "")])[-10:]


def _walk_out_purchase(scratch, action, owners):
    """Goods taken on the walk out of a shop are bought there: run 21 08:46:20, "balonları
    ve süsleri alıp kafeye geri yürüyor" (its address already the cafe) left 1500 TL
    unchanged, scratch.purchases empty, and the balloons were bought again at 15:07.
    The shop is the visit still under way, or the one just left (VISIT_GRACE_MIN)."""
    if not is_travel(action) or not _buying(action):
        return
    now = getattr(scratch, "curr_time", None)
    visit, left = getattr(scratch, "money_visit", None), getattr(scratch, "money_visit_left", None)
    if not (visit and _is_shop(visit[0])):
        visit = left[0] if left and left[0] and _is_shop(left[0][0]) and now \
            and left[1] and (now - left[1]).total_seconds() <= VISIT_GRACE_MIN * 60 else None
    if not visit:
        return
    # On the way to another shop, what the walk names is bought there: "Harvey Oak Supply
    # Store'a gidip balon alıyor" out of the market was billed at both (inceleme-b28 #2)
    dest = (getattr(scratch, "act_address", None) or "").split(":")[1:2]
    if dest and dest[0] != visit[0] and _is_shop(dest[0]):
        return
    owner = next((o for place, o in owners.items() if place in visit[0]), None)
    if owner != scratch.name:
        _purchase(scratch, visit[0], owner, visit)


FINISHED_RE = re.compile(r"\bbitir(ip|erek|dikten)\b", re.I)


def _finished_on_the_way(scratch, guest, action):
    """ "çorbasını bitirip yurda dönüyor": the served thing the walk names as finished is
    eaten, once (entry["fed"]). The serve on the guest's arrival step fed nothing
    (_feed_seated waits for the seat), and the walk out relieved nothing (inceleme-b28 #7).
    guest: this visit's entry, else the one just left (money_left_entry)."""
    if not FINISHED_RE.search(action or ""):
        return
    left = getattr(scratch, "money_left_entry", None)
    entry = guest if guest is not None else (left[1] if left else None)
    served = (entry or {}).get("served")
    if not served or served.get("what") == "nothing":
        return
    visit_left = getattr(scratch, "money_visit_left", None)
    visit = getattr(scratch, "money_visit", None) or (visit_left[0] if visit_left else None)
    had = {_kind_of(served["what"])} | _paid(scratch, visit)
    fed = entry.setdefault("fed", set())
    for word in _foods_named(action[:FINISHED_RE.search(action).start()]):
        kind = _kind_of(_named(word) or "")
        if kind in ("meal", "snack") and kind in had and kind not in fed:
            fed.add(kind)
            fed_served(scratch, kind, f"{_his(word)} yiyor")


# A stream is not seven silent hours: every STREAM_EVENT_MIN of streaming one
# small thing happens (seeded per stretch, so a replay sees the same events).
STREAM_WORDS = ("stream", "yayın")
# Live now: "Twitch yayını yapıyor", "yayınını açıp", "yayınına devam ediyor", "yayında"
STREAMING_RE = re.compile(r"\byayın\w* (yap|aç|başl|devam|sürdür)|\byayında\b|canlı yayın"
                          # "yayınının ikinci bölümünü yapıyor" (run 16: 2 h, 0 TL); not
                          # "yayından sonra ödev yapıyor", "yayın planı yapıyor" nor the
                          # set-up "yayın ayarlarını yapıyor" (inceleme-b18 #4)
                          r"|\byayın\w*(?:\s+(?!sonra|önce|için|hakkında|plan|ayar|kurulum"
                          r"|hazırlı)\w+){1,3}"
                          r"\s+yap(ıyor|ıp|arak|maya)\b"
                          r"|\bstream(s|ing)\b|\blive\b", re.I)
STREAM_FIRST_EVENT_MIN = 30  # a 213-min stream had no event at all with 90 for the first
STREAM_EVENT_MIN = 90
STREAM_GAP_MIN = 30  # off stream longer than this and the next stream is a new stretch
STREAM_EVENTS = ("question", "donation", "regular")
STREAM_DONATIONS = (20, 50, 100)
STREAM_QUESTIONS = (
    "bir izleyici sohbetten bu oyunu ilk kez mi oynadığını soruyor",
    "bir izleyici fizik okumanın zor olup olmadığını soruyor",
    "bir izleyici yayının kaçta biteceğini soruyor",
    "bir izleyici en sevdiğin oyunun hangisi olduğunu soruyor",
)
STREAM_REGULARS = (
    "her yayına gelen bir izleyici sohbete selam yazıyor",
    "sohbette biri arkadaşlarını da yayına çağırdığını yazıyor",
    "sohbette biri az önceki esprine kahkaha emojileri yağdırıyor",
)


def _streaming(scratch):
    action = _low(getattr(scratch, "act_description", None))
    job = getattr(scratch, "job", None) or {}
    return _matches(STREAM_WORDS, action) and _working(scratch, job, action)


def _note_stream(scratch):
    """scratch.stream_since: start of the current streaming stretch (None off stream)."""
    now = getattr(scratch, "curr_time", None)
    if not now:
        return
    off = getattr(scratch, "stream_off", None)
    if _streaming(scratch):
        if not getattr(scratch, "stream_since", None) or (
                off and (now - off).total_seconds() > STREAM_GAP_MIN * 60):
            scratch.stream_since, scratch.stream_told = now, 0
        scratch.stream_last, scratch.stream_off = now, None
    elif getattr(scratch, "stream_since", None) and not off:
        scratch.stream_off = now  # a toilet break does not start a new stream


def _stream_slot(scratch):
    since = getattr(scratch, "stream_since", None)
    last = getattr(scratch, "stream_last", None)
    if not since or not last or last != getattr(scratch, "curr_time", None):
        return 0  # not streaming right now
    minutes = (last - since).total_seconds() / 60
    if minutes < STREAM_FIRST_EVENT_MIN:
        return 0
    return 1 + int((minutes - STREAM_FIRST_EVENT_MIN) // STREAM_EVENT_MIN)


def stream_event_due(scratch):
    """A stream event is waiting to be told (wakes the persona once)."""
    return _stream_slot(scratch) > (getattr(scratch, "stream_told", 0) or 0)


def stream_event(scratch):
    """The stream event that is due, as a Turkish line for the prompt, or ''.

    A donation is income at once (and in the day's ledger).
    """
    slot = _stream_slot(scratch)
    if slot <= (getattr(scratch, "stream_told", 0) or 0):
        return ""
    scratch.stream_told = slot
    scratch.stream_told_at = scratch.curr_time
    rng = random.Random(f"{scratch.name}|{scratch.stream_since:%Y%m%d%H%M}|{slot}")
    kind = rng.choice(STREAM_EVENTS)
    if kind == "donation":
        amount = rng.choice(STREAM_DONATIONS)
        if getattr(scratch, "stream_paid", None) != (scratch.stream_since, slot):
            scratch.stream_paid = (scratch.stream_since, slot)  # told again: paid once
            scratch.money += amount
            _ledger(scratch, f"Yayında bir izleyici {amount} TL bağış yaptı")
        line = f"bir izleyici {amount} TL bağış yaptı ve sohbete teşekkür bekleyen bir not yazdı"
    else:
        line = rng.choice(STREAM_QUESTIONS if kind == "question" else STREAM_REGULARS)
    # Run 13: no stream event was ever visible in the log
    print(f"  📺 {scratch.name} Yayında: {line}", flush=True)
    return line


def stream_untold(scratch):
    """The stream event told in this step went into a compaction: tell it again next step."""
    now = getattr(scratch, "curr_time", None)
    if now and getattr(scratch, "stream_told_at", None) == now \
            and (getattr(scratch, "stream_told", 0) or 0) > 0:
        scratch.stream_told -= 1
        scratch.stream_told_at = None


def describe(scratch):
    """How the persona feels about money; the exact amount only when it changed.

    Repeating "you have 1620 TL" every step made personas recite the number.
    """
    job = scratch.job or {}
    rent = job.get("rent_per_day", 0)
    amount = round(scratch.money)
    before = getattr(scratch, "money_shown", None)
    spent = getattr(scratch, "money_spent", None)
    if amount != before:
        scratch.money_shown = amount
        if spent:
            text = f"{spent}; {amount} TL left"
        elif before is not None:
            text = f"you now have {amount} TL ({'up' if amount > before else 'down'} from {before})"
        else:
            text = f"you now have {amount} TL"
        if getattr(scratch, "money_note", None):
            text += f" ({scratch.money_note})"
    elif scratch.money < 0:
        text = "you owe money"
    elif rent and scratch.money < rent * 3:
        text = "money is low"
    else:
        text = "you have enough for now"
    scratch.money_note = scratch.money_spent = None
    if rent and scratch.money < rent * 3:
        # Isabella with 1590 TL was reminded of rent every step and recited it
        text += f"; {rent} TL rent and bills are due every night"
    if scratch.money < 0:
        text += ". You are in debt and it scares you"
    elif rent and scratch.money < rent * 3:
        text += ". Money is tight and you worry about it"
    return text


if __name__ == "__main__":
    import datetime
    from types import SimpleNamespace as N

    t0 = datetime.datetime(2023, 2, 13, 9, 0)
    owners = {"Hobbs Cafe": "Isabella"}
    maria = N(name="Maria", money=100.0, money_time=None, money_last_paid=None,
              curr_time=t0, act_description="streaming a game", act_address="w:home:room",
              act_start_time=t0, living_area="w:home:bedroom",
              job={"words": ["stream"], "wage_per_hour": 40, "daily_income": 0, "rent_per_day": 100})
    isa = N(name="Isabella", money=0.0, money_time=None, money_last_paid=None,
            curr_time=t0, act_description="serving", act_address="the Ville:Hobbs Cafe:cafe",
            act_start_time=t0, living_area="apt", job={"rent_per_day": 300})
    update(maria, owners)
    maria.curr_time += datetime.timedelta(hours=2)
    update(maria, owners)
    assert round(maria.money) == 180  # 2h of streaming
    maria.act_description, maria.act_address = "eating breakfast", "w:home:kitchen"
    update(maria, owners)
    assert round(maria.money) == 180  # eating in your own kitchen is free
    maria.act_description, maria.act_address = "eating lunch", "the Ville:Hobbs Cafe:cafe"
    update(maria, owners)
    assert round(maria.money) == 180  # nothing served yet: nothing eaten, nothing paid
    served(isa, "Buyur Maria, yemeğin, afiyet olsun", "Maria", owners)
    update(maria, owners)  # same meal is paid once
    assert round(maria.money) == 120
    update(isa, owners)
    assert isa.money == 60  # the cafe earned the meal
    isa.act_description = "drinking coffee"
    update(isa, owners)
    assert isa.money == 60  # her own coffee is free
    maria.curr_time += datetime.timedelta(days=1)
    maria.act_description = "sleeping"
    update(maria, owners)
    assert round(maria.money) == 20 and "worry" in describe(maria)
    maria.act_address = "the Ville:Hobbs Cafe:cafe"
    for lookalike in ("öğleden sonra ders çalışıyor", "kahverengi deftere not alıyor"):
        maria.act_description = lookalike
        update(maria, owners)
    assert round(maria.money) == 20  # neither is a meal
    print("money ok")
