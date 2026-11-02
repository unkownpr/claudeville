"""
Money: wages while working, a daily allowance, nightly rent and paying for
what you eat out or buy in a shop. What is paid at a place someone owns
becomes that owner's income, and the owner is told who paid.
The persona sees the balance and a worry line, never the rules.
"""

import re

from persona.needs import _on_site, _relieving, is_travel
from persona.needs import matches as _matches

MEAL_PRICE = 60  # TL for a meal or coffee eaten out
PURCHASE_PRICE = 150  # TL for a shopping trip (party things, groceries)
COFFEE_WORDS = ("coffee", "kahve(?!rengi)")  # not "kahverengi" (brown)
BUY_WORDS = ("buy", "purchas", "satın al", "alışveriş", "ödüyor", "ödeme yap", r"öde(yip|yerek)")
SHOP_RE = re.compile(r"market|store|shop|pharmacy|supply|bakery|mağaza|dükkan", re.I)
# "Isabella'nın ikram ettiği tost": a treat costs the guest nothing
GIFT_RE = re.compile(r"ikram|hediye|bedava|on the house|for free", re.I)

OWNERS: dict[str, str] = {}  # place name -> owner, filled by ReverieServer
_pending_income: dict[str, list] = {}  # owner name -> [(payer, TL, place)] not yet credited


def update(scratch, owners=None):
    """Advance scratch.money to scratch.curr_time. owners maps place name -> owner."""
    owners = OWNERS if owners is None else owners
    job = scratch.job or {}
    if scratch.curr_time and scratch.money_time:
        minutes = (scratch.curr_time - scratch.money_time).total_seconds() / 60
        action = (scratch.act_description or "").lower()
        if job.get("words") and _matches(job["words"], action):
            scratch.money += job.get("wage_per_hour", 0) * minutes / 60
        days = (scratch.curr_time.date() - scratch.money_time.date()).days
        scratch.money += days * (job.get("daily_income", 0) - job.get("rent_per_day", 0))
        _pay(scratch, action, owners)
    if scratch.curr_time:
        scratch.money_time = scratch.curr_time
    income = _pending_income.pop(scratch.name, [])
    if income:
        scratch.money += sum(amount for _, amount, _ in income)
        # "60 TL more in the till, no idea from where" became a worry
        scratch.money_note = "; ".join(
            f"{payer} paid you {amount} TL at {place}" for payer, amount, place in income)


def _price(action, address):
    """What this action costs where it happens, or 0."""
    if _relieving("hunger", action) or _matches(COFFEE_WORDS, action):
        return 0 if GIFT_RE.search(action) else MEAL_PRICE
    sector = address.split(":")[1] if address.count(":") >= 1 else ""
    if _matches(BUY_WORDS, action) and SHOP_RE.search(sector):
        return PURCHASE_PRICE
    return 0


def _pay(scratch, action, owners):
    """Pay for a meal or a purchase, once, standing inside the place."""
    if not _on_site(scratch) or is_travel(action):
        # Still on the way: "Kahvesini alıp Hobbs Cafe'ye yürüyor" is a coffee
        # carried from home, not a meal bought at the cafe
        return
    address = scratch.act_address or ""
    # Home is the building (world:sector), not just the room you sleep in
    home = ":".join((scratch.living_area or "").split(":")[:2])
    if home and address.startswith(home):
        return
    price = _price(action, address)
    if not price:
        return
    if any(place in address and owner == scratch.name for place, owner in owners.items()):
        return  # your own cafe is free
    key = f"{scratch.act_description}@{scratch.act_start_time}"
    if scratch.money_last_paid == key:
        return
    scratch.money_last_paid = key
    scratch.money -= price
    for place, owner in owners.items():
        if place in address and owner != scratch.name:
            _pending_income.setdefault(owner, []).append((scratch.name, price, place))


def describe(scratch):
    """How the persona feels about money; the exact amount only when it changed.

    Repeating "you have 1620 TL" every step made personas recite the number.
    """
    job = scratch.job or {}
    rent = job.get("rent_per_day", 0)
    amount = round(scratch.money)
    if amount != getattr(scratch, "money_shown", None):
        scratch.money_shown = amount
        text = f"you now have {amount} TL"
        if getattr(scratch, "money_note", None):
            text += f" ({scratch.money_note})"
    elif scratch.money < 0:
        text = "you owe money"
    elif rent and scratch.money < rent * 3:
        text = "money is low"
    else:
        text = "you have enough for now"
    scratch.money_note = None
    if rent:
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
