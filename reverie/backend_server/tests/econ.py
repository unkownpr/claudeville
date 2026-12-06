"""The town's own economy, run by the real money code (R6 #1, #6).

No model, no map: each resident of a start base is a real `Scratch` read from the base's files,
put where their shifts say at the right minutes, and `money.update` (shift wage, daily income,
rent, income lost for a shop that stood shut, illness from `health.day_roll`, the owners'
takings) does the arithmetic. Only the SPENDING is a scenario, because the scripted model never
buys anything: each day a resident has a seeded chance to buy a meal, a drink, a snack or goods
at a venue that is open (`money.shop_open`); the price and the owner's credit are the real
`money._charge`. The assumptions are the constants below; nothing here reads the goals.

    rows = table("cinarli_n6", seeds=range(12))   # {(name, target): {median, by21, by70}}
"""

import contextlib
import datetime
import json
import random
import statistics
from pathlib import Path

from persona import health, money, places
from persona.memory_structures.scratch import Scratch

ROOT = Path(__file__).resolve().parents[3]
BASES = ROOT / "environment/frontend_server/storage/base"
TOWN = json.loads((ROOT / "reverie/towns/cinarli.json").read_text("utf-8"))
START = datetime.date(2026, 12, 7)  # a Monday
HORIZON = 100  # days a run lasts

# Assumptions of the scenario (the scripted model buys nothing, so the spending is stated here).
# kind -> the places that sell it; the chance a resident buys one on a day (most meals are at home)
VENUES = {"meal": ["Gül Lokanta", "Çınaraltı Kıraathane", "Has Fırın"],
          "drink": ["Çınaraltı Kıraathane", "Gül Lokanta", "Has Fırın"],
          "snack": ["Has Fırın", "Şen Bakkal", "Çınaraltı Kıraathane"],
          "purchase": ["Şen Bakkal", "Ak Eczane", "Öz Nalbur", "Has Fırın"]}
DAILY_CHANCE = {"meal": 0.25, "drink": 0.4, "snack": 0.2, "purchase": 1 / 10}
WHAT = {"meal": "a meal", "drink": "coffee", "snack": "a snack", "purchase": "shopping"}
SHOCK_CHANCE, SHOCK_TL = 0.04, (100, 400)  # a repair, a medicine, a gift
WALK_MIN = 40  # minutes of a shift the resident is on the road (measured: a TownRun day, 30 s a step)
BUY_HOURS = (8, 21)


def _cast(base):
    names = json.loads((BASES / base / "reverie/meta.json").read_text("utf-8"))["persona_names"]
    return [(n, Scratch(str(BASES / base / "personas" / n / "bootstrap_memory/scratch.json")))
            for n in names]


def _arrive(scratch, home, day):
    scratch.curr_time = datetime.datetime.combine(day, datetime.time())
    scratch.money_time = scratch.curr_time
    scratch.act_address = f"world:{home}:oda:yatak"
    scratch.act_description = "evinde dinleniyor"
    scratch.on_site, scratch.planned_path = True, []


@contextlib.contextmanager
def _town(base):
    """The module state a run fills (owners, tills, who is where, the registry), put back after."""
    saved = (dict(money.OWNERS), dict(money.TILLS), dict(money._people),
             dict(money._pending_income), dict(money._guests), places.active())
    try:
        yield _setup(base)
    finally:
        money.OWNERS.clear()
        money.OWNERS.update(saved[0])
        money.set_tills(saved[1])
        for table, was in ((money._people, saved[2]), (money._pending_income, saved[3]),
                           (money._guests, saved[4])):
            table.clear()
            table.update(was)
        places.set_active(saved[5])


def _setup(base):
    reg = places.load(ROOT / "environment/frontend_server/static_dirs/assets/cinarli")
    places.set_active(reg)
    money.OWNERS.clear()
    money.TILLS.clear()
    money._people.clear()
    money._pending_income.clear()
    money._guests.clear()
    cast = _cast(base)
    for name, s in cast:
        for place in s.job.get("owns", []):
            money.OWNERS[place] = name
    money.set_tills({p: n for n, s in cast for p in s.job.get("owns", [])
                     if reg.service(p) == "counter"})
    return cast


def _place_at(scratch, when):
    """(sector, walking) where the resident's shift has them at `when`; (None, False) off shift."""
    for at in dict.fromkeys(s["at"] for s in scratch.job.get("shifts") or []):
        for w_from, w_to, _ in money._shift_windows(scratch.job, at, when, when + datetime.timedelta(seconds=1)):
            if w_from <= when < w_to:
                return at, (when - w_from) < datetime.timedelta(minutes=WALK_MIN)
    return None, False


def _go(scratch, when, home, spend=None):
    """Bring the resident's clock to `when` as the town would: where they stand until then
    counts, then `money.update`."""
    scratch.curr_time = when
    money.update(scratch)
    sector, walking = _place_at(scratch, when)
    if sector:
        scratch.act_address = f"world:{sector}:salon:tezgâh"
        scratch.act_description = f"{sector}'a yürüyor" if walking else f"{sector} içinde çalışıyor"
    else:
        scratch.act_address = f"world:{home}:oda:masa"
        scratch.act_description = "evinde dinleniyor"
    scratch.on_site, scratch.planned_path = True, []


def run(base, seed, days=HORIZON, spend=True):
    """One seeded run of the town: {(name, target): first day the purse held the target} and each
    resident's purse at the end of every day. The day's clock stops at each shift's start, WALK_MIN
    minutes later, its end and at the minute of each purchase, so the real code sees the same
    minutes the town does."""
    with _town(base) as cast:
        return _run(cast, seed, days, spend)


def _run(cast, seed, days, spend):
    """run() inside the town's module state."""
    rng = random.Random(seed)
    homes = {n: s.living_area.split(":")[1] for n, s in cast}
    for n, s in cast:
        _arrive(s, homes[n], START)
    goals = {(n, g["target"]): None for n, s in cast for g in (getattr(s, "goals", None) or [])
             if g["kind"] == "money"}
    trace = {n: [] for n, _ in cast}
    for i in range(days):
        day = START + datetime.timedelta(days=i)
        midnight = datetime.datetime.combine(day, datetime.time())
        for n, s in cast:
            s.curr_time = midnight
            money.update(s)  # the day's roll: income, rent, the shop that stood shut
            health.day_roll(s, day, "Çınarlı", "calib", n)
        marks = {n: {midnight + datetime.timedelta(hours=h) for h in (0, 24)} for n, _ in cast}
        for n, s in cast:
            for at in dict.fromkeys(x["at"] for x in s.job.get("shifts") or []):
                for w_from, w_to, _ in money._shift_windows(s.job, at, midnight,
                                                            midnight + datetime.timedelta(days=1)):
                    marks[n] |= {w_from, w_from + datetime.timedelta(minutes=WALK_MIN), w_to}
        plan = {}
        if spend:
            for n, s in cast:
                for kind, chance in DAILY_CHANCE.items():
                    if rng.random() < chance:
                        hour = rng.randint(*BUY_HOURS)
                        plan.setdefault(n, []).append((midnight + datetime.timedelta(
                            hours=hour, minutes=rng.choice((0, 15, 40))), kind))
                        marks[n].add(plan[n][-1][0])
                if rng.random() < SHOCK_CHANCE:
                    s.money -= rng.randint(*SHOCK_TL)
        # every resident's marks together, in time order, so what one pays another is paid by then
        for when in sorted({m for ms in marks.values() for m in ms if m > midnight}):
            for n, s in cast:
                if when in marks[n] and when < midnight + datetime.timedelta(days=1):
                    _go(s, when, homes[n])
                    for at, kind in plan.get(n, ()):
                        if at == when:
                            _buy(rng, s, kind, when)
        for n, s in cast:
            trace[n].append(s.money)
            for key in goals:
                if key[0] == n and goals[key] is None and s.money >= key[1]:
                    goals[key] = i + 1
    return goals, trace


def _buy(rng, scratch, kind, when):
    """One purchase at a venue that is open and not the buyer's own, through the real bill."""
    if health.stays_home(scratch):
        return
    town = places.active().town
    # a venue nobody keeps (the set has no Fatma, no Nermin) sells nothing: nobody serves there
    open_ = [p for p in VENUES[kind] if money.shop_open(town, p, when, True)
             and money._owner_of(p) not in (None, scratch.name)]
    if not open_:
        return
    place = rng.choice(open_)
    money._charge(scratch, kind, WHAT[kind], place, money._owner_of(place))


def table(base, seeds):
    """{(name, target): {median, by21, by70}} over the seeds; median None when fewer than half
    the runs reached it within HORIZON days."""
    runs = [run(base, seed)[0] for seed in seeds]
    out = {}
    for key in runs[0]:
        days = sorted(r[key] for r in runs if r[key] is not None)
        out[key] = {"median": statistics.median(days) if len(days) > len(runs) / 2 else None,
                    "by21": sum(1 for d in days if d <= 21) / len(runs),
                    "by70": sum(1 for d in days if d <= 70) / len(runs)}
    return out
