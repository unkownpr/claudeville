"""
Money: wages while working, a daily allowance, nightly rent and paying for
what you eat out or buy in a shop. What is paid at a place someone owns
becomes that owner's income, and the owner is told who paid.
The persona sees the balance and a worry line, never the rules.
"""

import random
import re

from persona.needs import (
    DRINK_WORDS,
    EATING_NOW_RE,
    FOOD_WORDS,
    MEAL_WORDS,
    SNACK_WORDS,
    _on_site,
    hunger_kind,
    is_travel,
)
from persona.needs import matches as _matches

MEAL_PRICE = 60  # TL for a meal eaten out
DRINK_PRICE = 25  # TL for a coffee or another drink on its own
PURCHASE_PRICE = 150  # TL for a shopping trip (party things, groceries)
COFFEE_WORDS = ("coffee", "kahve(?!rengi)")  # not "kahverengi" (brown)
BUY_WORDS = ("buy", "purchas", "satın al", "alışveriş", "ödüyor", "ödeme yap", r"öde(yip|yerek)")
SHOP_RE = re.compile(r"market|store|shop|pharmacy|supply|bakery|mağaza|dükkan", re.I)
# "Isabella'nın ikram ettiği tost": a treat costs the guest nothing
GIFT_RE = re.compile(r"ikram|hediye|bedava|on the house|for free", re.I)
# A meal is paid when it is eaten (needs.EATING_NOW_RE), not when a seat is found
# for it or it is waited for ("akşam yemeği için yer buluyor" paid for a dinner
# never served).
COFFEE_DRINKS = COFFEE_WORDS + ("americano", "latte", "espresso")
DRINKS = ("coffee", "a drink")  # what a served drink is called
# The owner hands it over ("Maria'ya sandviçini getiriyor", "Buyur Maria, kahven
# hazır"). An offer, an order being taken or a promise is not serving yet.
SERVE_RE = re.compile(r"getir|uzat|servis|ikram|afiyet|\bserv(e|es|ing)\b"
                      r"|\bbring|\bhand(s|ing)?\b|here you go", re.I)
# "Buyur" alone offers anything: "Klaus, tuvalet boş artık, buyur" and "Hoş geldin,
# buyur otur" charged 60 TL. Serving only with something to eat or drink in it.
BUYUR_RE = re.compile(r"\bbuyr?u", re.I)
FOOD_THING_RE = re.compile(
    r"kahve|coffee|çay|\bsu\b|suyu|süt|americano|latte|espresso|kakao|meyve|tost|sandviç"
    r"|yoğurt|çorba|simit|börek|omlet|salata|makarna|kurabiye|kek|pasta|tatlı|yemeğ|yemek"
    r"|kahvalt|tabak|fincan|bardak", re.I)
SERVED_THING_RE = re.compile(FOOD_THING_RE.pattern + "|hazır", re.I)
# "Az sütlü kahven hazır", "Tost ve sıcak sütün geldi": served, with a thing in it
READY_RE = re.compile(r"\b(geldi|hazır)\b", re.I)
NOT_SERVED_YET_RE = re.compile(
    r"\?|[ae]y[iı]m\b|[ae]c[ae](ğ|k)|[ıiuü]yorum\b|(mek|mak) için|sipariş|soru|menü|menu"
    r"|\botur(un|sana)?\b|\bgeç(in)?\b|tuvalet|banyo|olunca|olduğunda|birazdan"
    r"|\bwill\b|\bshall\b|\border", re.I)
# A line is read sentence by sentence: "Az sütlü kahven hazır. Sırtına bir yastık da
# getireyim mi?" was no service because of the question after it. In a question
# only its last clause asks ("Kahven hazır, başka bir şey ister misin?").
_SENTENCE_RE = re.compile(r"(?<=[.!?…])\s+")
# A guest telling the owner they want nothing: "Teşekkürler, bir şey istemiyorum"
# was nudged at for the whole visit. Not "rahatsız etmek istemiyorum".
DECLINE_RE = re.compile(
    r"(?<!mek )(?<!mak )\bistemiyorum|\bistemem\b|almayayım|almayacağım|sadece uğradım",
    re.I)

# Getting ready for work, checking things or walking there is not paid work
# (Maria's Twitch wage ran while she set up, walked and went to the toilet).
# Word starts only: "bilgisayarın başına oturup yayına başlıyor" is work, not "ayar".
NOT_WORK_RE = re.compile(r"\b(hazırl|ayar|kontrol|yürü|gidiyor)", re.I)
LEDGER_MAX = 30  # payments kept for the day's ledger (compaction)

OWNERS: dict[str, str] = {}  # place name -> owner, filled by ReverieServer
_pending_income: dict[str, list] = {}  # owner name -> [(payer, TL, place)] not yet credited
# Guests in an owned place now: place -> {guest: {"since": arrival, "served": None |
# {"what", "gift"}, "who": their scratch}}. The owner is told who waits unserved;
# serving charges the guest.
_guests: dict[str, dict[str, dict]] = {}
SERVE_WALK_UP = 5  # minutes unserved before the owner walks over by themselves


def _working(scratch, job, action):
    """Doing the paid job right now: its words, on site, not on the way or setting up."""
    return bool(job.get("words") and _matches(job["words"], action) and _on_site(scratch)
                and not is_travel(action) and not NOT_WORK_RE.search(action))


def _ledger(scratch, text):
    """One machine-known payment for the day's ledger (scratch.money_ledger)."""
    now = getattr(scratch, "curr_time", None)
    if now:
        kept = getattr(scratch, "money_ledger", None) or []
        scratch.money_ledger = (kept + [(now, text)])[-LEDGER_MAX:]


def update(scratch, owners=None):
    """Advance scratch.money to scratch.curr_time. owners maps place name -> owner."""
    owners = OWNERS if owners is None else owners
    job = scratch.job or {}
    if scratch.curr_time and scratch.money_time:
        minutes = (scratch.curr_time - scratch.money_time).total_seconds() / 60
        action = (scratch.act_description or "").lower()
        if _working(scratch, job, action):
            scratch.money += job.get("wage_per_hour", 0) * minutes / 60
        days = (scratch.curr_time.date() - scratch.money_time.date()).days
        scratch.money += days * (job.get("daily_income", 0) - job.get("rent_per_day", 0))
        _pay(scratch, action, owners)
        served(scratch, action, None, owners)
    _note_stream(scratch)
    if scratch.curr_time:
        scratch.money_time = scratch.curr_time
    income = _pending_income.pop(scratch.name, [])
    if income:
        total = sum(amount for _, amount, _ in income)
        scratch.money += total
        notes = []
        for payer, amount, place in income:
            _ledger(scratch, f"{payer} paid you {amount} TL at {place}")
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


def _income_note(scratch, payer, amount, place):
    """Who paid, the first time each payer pays that day; later nothing."""
    day = scratch.curr_time.date() if scratch.curr_time else None
    named = getattr(scratch, "money_payers_named", None) or set()
    if (day, payer) in named:
        return None
    scratch.money_payers_named = {k for k in named if k[0] == day} | {(day, payer)}
    return f"{payer} paid you {amount} TL at {place}"


def _named(text):
    """What a line or an action names: "a meal", "coffee", "a drink" or None (words only)."""
    low = (text or "").lower()
    if _matches(MEAL_WORDS + FOOD_WORDS + SNACK_WORDS, low):
        return "a meal"
    if _matches(COFFEE_DRINKS, low):
        return "coffee"
    return "a drink" if _matches(DRINK_WORDS, low) else None


def _price_of(what):
    return DRINK_PRICE if what in DRINKS else MEAL_PRICE


def _price(action, address):
    """What this action costs where it happens, or 0."""
    kind = hunger_kind(action) or ("drink" if _matches(COFFEE_WORDS, action) else None)
    if kind:
        return 0 if GIFT_RE.search(action) else (DRINK_PRICE if kind == "drink" else MEAL_PRICE)
    sector = address.split(":")[1] if address.count(":") >= 1 else ""
    if _matches(BUY_WORDS, action) and SHOP_RE.search(sector):
        return PURCHASE_PRICE
    return 0


def _visit(scratch, action, address):
    """(venue, arrival) of the stay at a place: what is paid there is paid once.

    Keyed by the action, "öğle yemeğini bekliyor" and then "siparişi veriyor"
    were two lunches. A visit ends when the action is in another building, not
    with a walk inside it: "oturma alanına geçiyor" was a new visit and a
    second charge for the same sandwich.
    """
    venue = address.split(":")[1] if address.count(":") >= 1 else ""
    visit = getattr(scratch, "money_visit", None)
    if visit and visit[0] != venue:
        visit = None
    if visit is None and venue and _on_site(scratch) and not is_travel(action):
        visit = (venue, getattr(scratch, "curr_time", None))
    scratch.money_visit = visit
    return visit


def _note_guest(scratch, visit, address, owners):
    """Keep _guests up to date with this persona's stay (guest of someone else's place)."""
    here = None
    if visit and _on_site(scratch):
        here = next((place for place, owner in owners.items()
                     if place in address and owner != scratch.name), None)
    for place, guests in list(_guests.items()):
        entry = guests.get(scratch.name)
        if entry and (place != here or entry["since"] != visit[1] or entry["who"] is not scratch):
            del guests[scratch.name]
    if here and scratch.name not in _guests.get(here, {}):
        _guests.setdefault(here, {})[scratch.name] = {"since": visit[1], "served": None,
                                                     "who": scratch}
    entry = _guests.get(here, {}).get(scratch.name) if here else None
    if entry and not entry.get("came_for"):
        entry["came_for"] = _came_for(getattr(scratch, "act_description", None))
    return entry


def _came_for(action):
    """ "akşam yemeği" when the guest's action says they came to eat, else None."""
    low = (action or "").lower()
    if not _matches(MEAL_WORDS, low):
        return None
    for stem, label in (("akşam", "akşam yemeği"), ("öğle", "öğle yemeği"),
                        ("kahvalt", "kahvaltı")):
        if stem in low:
            return label
    return "yemek"


def _serving(text):
    """The clause of a line or an action that hands something over, or ''."""
    for clause in _SENTENCE_RE.split(text or ""):
        if clause.rstrip().endswith("?"):
            clause = clause.rsplit(",", 1)[0] if "," in clause else ""
        if not clause.strip() or NOT_SERVED_YET_RE.search(clause):
            continue
        if SERVE_RE.search(clause) or (BUYUR_RE.search(clause) and SERVED_THING_RE.search(clause)) \
                or (READY_RE.search(clause) and FOOD_THING_RE.search(clause)):
            return clause
    return ""


def served(scratch, text, to=None, owners=None):
    """The owner's action or line hands something to a guest: they are served.

    to: whom a line was said to ("Buyurun, afiyet olsun" names nobody).
    """
    owners = OWNERS if owners is None else owners
    clause = _serving(text)
    if not clause:
        return
    address = getattr(scratch, "act_address", None) or ""
    for place, owner in owners.items():
        if owner != scratch.name or place not in address:
            continue
        for guest, entry in (_guests.get(place) or {}).items():
            first = re.escape(guest.split()[0])
            if not (re.search(rf"\b{first}", text, re.I) or guest in str(to or "")):
                continue
            # What was served: named here, else what the guest ordered (a meal by default)
            what = _named(clause) or _named(entry.get("order")) or "a meal"
            before = entry["served"]
            if before is None or (before["what"] in DRINKS and what == "a meal"):
                entry["served"] = {"what": what, "gift": bool(GIFT_RE.search(text))}
                _note_serving(scratch, guest, entry, text)


def ordered(scratch, text, to=None, owners=None):
    """A guest's line naming food or drink to the owner is their order (priced from it)."""
    owners = OWNERS if owners is None else owners
    if not text or not _named(text):
        return
    for place, guests in _guests.items():
        entry, owner = guests.get(scratch.name), owners.get(place)
        if entry and owner and (not to or owner in str(to)):
            entry["order"] = text


def only_drinks(scratch, owners=None):
    """[(guest, came_for, drink)] in this owner's place: came to eat, got only a drink."""
    owners = OWNERS if owners is None else owners
    address = getattr(scratch, "act_address", None) or ""
    out = []
    for place, owner in owners.items():
        if owner == scratch.name and place in address:
            for guest, entry in (_guests.get(place) or {}).items():
                served = entry["served"]
                if served and served["what"] in DRINKS and entry.get("came_for"):
                    out.append((guest, entry["came_for"],
                                "kahve" if served["what"] == "coffee" else "bir içecek"))
    return out


def _note_serving(owner, guest, entry, text):
    """A serving for both sides' day ledger: owner.servings [(at, guest, text, gift)],
    guest.served_by [(at, owner, text)]. A compaction made Isabella serve twice."""
    now = getattr(owner, "curr_time", None)
    if not now:
        return
    text = " ".join(str(text).split())
    entry["served"]["at"] = now
    owner.servings = ((getattr(owner, "servings", None) or [])
                      + [(now, guest, text, entry["served"]["gift"])])[-LEDGER_MAX:]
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
    if not text or not DECLINE_RE.search(text):
        return
    for place, guests in _guests.items():
        entry, owner = guests.get(scratch.name), owners.get(place)
        if entry and owner and entry["served"] is None and (not to or owner in str(to)):
            entry["served"] = {"what": "nothing", "gift": True}


def unserved(scratch, owners=None):
    """[(guest, since)] waiting unserved in a place this owner is standing in."""
    owners = OWNERS if owners is None else owners
    address = getattr(scratch, "act_address", None) or ""
    out = []
    for place, owner in owners.items():
        if owner == scratch.name and place in address:
            out += [(guest, entry["since"]) for guest, entry in (_guests.get(place) or {}).items()
                    if entry["served"] is None and entry["since"]]
    return sorted(out, key=lambda x: x[1])


def _pay(scratch, action, owners):
    """Pay for a meal or a purchase, once per visit, standing inside the place.

    A meal is paid when the owner serves it or the guest starts eating, not
    when a seat is found for it.
    """
    address = scratch.act_address or ""
    visit = _visit(scratch, action, address)
    guest = _note_guest(scratch, visit, address, owners)
    if not _on_site(scratch) or is_travel(action):
        # Still on the way: "Kahvesini alıp Hobbs Cafe'ye yürüyor" is a coffee
        # carried from home, not a meal bought at the cafe
        return
    # Home is the building (world:sector), not just the room you sleep in
    home = ":".join((scratch.living_area or "").split(":")[:2])
    if home and address.startswith(home):
        return
    price = _price(action, address)
    service = guest and guest["served"] if price != PURCHASE_PRICE else None
    if price in (MEAL_PRICE, DRINK_PRICE) and not EATING_NOW_RE.search(action):
        price = 0
    eaten = "a meal" if price == MEAL_PRICE else None
    if price == DRINK_PRICE:
        eaten = _named(action) if _named(action) in DRINKS else "coffee"
    if service and price > _price_of(service["what"]):
        guest["served"] = service = {"what": "a meal", "gift": False}  # ate more than served
    if service and service["gift"]:
        price = 0
    elif service:
        price = _price_of(service["what"])
    elif guest and eaten:
        guest["served"] = service = {"what": eaten, "gift": False}  # helped themselves
    key = f"{visit[0]}@{visit[1]}" if visit else f"{action}@{scratch.act_start_time}"
    # One drink and one meal per visit at most: a coffee, then dinner, is two bills;
    # the sandwich at the counter and again at the table is one.
    full = f"{key}+meal"
    if service and service["gift"]:
        # A treat: nothing more of it to pay this visit (a treated coffee is no free dinner)
        scratch.money_last_paid = key if service["what"] in DRINKS else full
    if not price:
        return
    if any(place in address and owner == scratch.name for place, owner in owners.items()):
        return  # your own cafe is free
    if scratch.money_last_paid == full or (price == DRINK_PRICE and scratch.money_last_paid == key):
        return
    scratch.money_last_paid = key if price == DRINK_PRICE else full
    scratch.money -= price
    what = "your shopping" if price == PURCHASE_PRICE else (
        service["what"] if service else eaten or "a meal")
    # "you now have 440 TL" right after paying read as good news ("relief")
    scratch.money_spent = f"you just paid {price} TL for {what} at {visit[0] if visit else 'the place'}"
    _ledger(scratch, scratch.money_spent.replace("you just paid", "you paid"))
    if price == PURCHASE_PRICE:
        # What was bought, for "you already shopped here today" (the same
        # balloons were bought at 09:47 and again at 14:12)
        kept = getattr(scratch, "purchases", None) or []
        scratch.purchases = (kept + [(scratch.curr_time, visit[0] if visit else "",
                                      scratch.act_description or "")])[-10:]
    for place, owner in owners.items():
        if place in address and owner != scratch.name:
            _pending_income.setdefault(owner, []).append((scratch.name, price, place))


# A stream is not seven silent hours: every STREAM_EVENT_MIN of streaming one
# small thing happens (seeded per stretch, so a replay sees the same events).
STREAM_WORDS = ("stream", "yayın")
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
    action = (getattr(scratch, "act_description", None) or "").lower()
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
    rng = random.Random(f"{scratch.name}|{scratch.stream_since:%Y%m%d%H%M}|{slot}")
    kind = rng.choice(STREAM_EVENTS)
    if kind == "donation":
        amount = rng.choice(STREAM_DONATIONS)
        scratch.money += amount
        _ledger(scratch, f"a viewer donated {amount} TL on your stream")
        return f"bir izleyici {amount} TL bağış yaptı ve sohbete teşekkür bekleyen bir not yazdı"
    return rng.choice(STREAM_QUESTIONS if kind == "question" else STREAM_REGULARS)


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
