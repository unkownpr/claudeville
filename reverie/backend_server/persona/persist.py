"""Names of the dynamic scratch fields that must survive a restart.

Scratch.save() writes a fixed list of fields; the money, needs, appointment and
promise fields below are created lazily on the scratch object (getattr/setattr in
money.py, needs.py, persona.py and claude_structure.py) and are lost on reload.
The names live here with the codec (datetimes, sets, tuples to JSON and back)
and the world state (money's pending income and guests).

Left out on purpose, the code says they are not state: on_site (rebuilt each step), money_note, money_spent (one-step notes),
player_heard, player_reply (a visitor's last exchange), _slot_deferred (a one-time
talk delay that is re-derived). needs_time and money_time stay unsaved on purpose: a
reload resumes from the saved levels without a time jump.
"""

import datetime
import json
import os
from collections import Counter

from utils.file_utils import atomic_write_json

STATE_KEYS = (
    # money (persona/money.py)
    "money_ledger", "money_shown", "money_visit", "money_visit_left", "money_shop_goods",
    "money_goods_left", "money_left_entry", "money_payers_named", "money_took", "purchases",
    "place_opened", "stream_since", "stream_told", "stream_told_at", "stream_off",
    "stream_last", "stream_paid", "shift_attend",
    # needs (persona/needs.py, persona.py)
    "needs_alerted", "last_meal", "last_meal_kind", "meals_eaten", "hunger_high_since",
    "hunger_relief", "relief_hold", "asleep_seen", "bed_sleep", "breakfast_asked",
    "exhausted_at", "starving_told", "starving_woke", "done_today", "needs_asked_at",
    # appointments, invitations, promises and what was said (persona.py, claude_structure.py)
    "appointments", "appointment_offers", "promises", "invites", "invited_by", "plan_lines",
    "orders", "said_bed", "said_done", "said_words", "told",
    # who served what today, both sides' day ledger (money._note_serving)
    "servings", "served_by",
    # new: a day plan still owed, the visitor channel, the diary
    "day_plan_pending", "player_talk", "player_tries", "player_inbox", "diary_pending",
    # the visitor's channel, phone messages not read yet, what the resident learned of them
    "player_channel", "phone_inbox", "visitor_name", "visitor_name_from", "voice_count",
    # what the visitor showed, waiting to be taken in (outside.py show, claude_structure)
    "sightings",
    # illness and the body (persona/health.py)
    "health",
    # long-term goal progress (persona/goals.py)
    "goals_state",
    # the world's feelings filed today, so a resumed run does not file them twice (heart.py)
    "heart_book",
)

skipped: Counter = Counter()  # field name -> times a value of an unknown type was left out

_TAGS = ("__dt", "__d", "__t", "__s", "__m")


class _Unknown(Exception):
    pass


def _enc(v):
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, datetime.datetime):  # before date: datetime is a date
        return {"__dt": v.isoformat()}
    if isinstance(v, datetime.date):
        return {"__d": v.isoformat()}
    if isinstance(v, tuple):
        return {"__t": [_enc(x) for x in v]}
    if isinstance(v, (set, frozenset)):
        return {"__s": sorted((_enc(x) for x in v), key=json.dumps)}
    if isinstance(v, list):
        return [_enc(x) for x in v]
    if isinstance(v, dict):
        if all(isinstance(k, str) and k not in _TAGS for k in v):
            return {k: _enc(x) for k, x in v.items()}
        return {"__m": [[_enc(k), _enc(x)] for k, x in v.items()]}
    raise _Unknown(type(v).__name__)


def _dec(v):
    if isinstance(v, list):
        return [_dec(x) for x in v]
    if isinstance(v, dict):
        if len(v) == 1:
            (tag, val), = v.items()
            if tag == "__dt":
                return datetime.datetime.fromisoformat(val)
            if tag == "__d":
                return datetime.date.fromisoformat(val)
            if tag == "__t":
                return tuple(_dec(x) for x in val)
            if tag == "__s":
                return {_dec(x) for x in val}
            if tag == "__m":
                return {_dec(k): _dec(x) for k, x in val}
        return {k: _dec(x) for k, x in v.items()}
    return v


def dump_state(scratch) -> dict:
    """STATE_KEYS fields the scratch has, as JSON-safe values. A field holding a value of
    an unknown type is left out whole and counted in `skipped`."""
    out = {}
    for key in STATE_KEYS:
        if not hasattr(scratch, key):
            continue
        try:
            out[key] = _enc(getattr(scratch, key))
        except _Unknown:
            skipped[key] += 1
    return out


def load_state(scratch, state) -> None:
    """Put dump_state's fields back on the scratch. No state (an old save) changes nothing;
    a field that does not decode is left at its default."""
    if not isinstance(state, dict):
        return
    for key in STATE_KEYS:
        if key in state:
            try:
                setattr(scratch, key, _dec(state[key]))
            except (ValueError, TypeError):
                skipped[key] += 1


def _world_path(run_dir):
    return os.path.join(run_dir, "reverie", "world.json")


def save_world(run_dir, money_module) -> None:
    """money's pending income and guests by name to <run>/reverie/world.json. A guest's
    live `who` (their scratch) is not saved; load_world relinks it."""
    guests = {}
    for place, by_name in money_module._guests.items():
        guests[place] = {}
        for name, entry in by_name.items():
            kept = {}
            for k, v in entry.items():
                if k == "who":
                    continue
                try:
                    kept[k] = _enc(v)
                except _Unknown:
                    skipped["guest." + k] += 1
            guests[place][name] = kept
    world = {"pending_income": _enc(money_module._pending_income), "guests": guests}
    os.makedirs(os.path.dirname(_world_path(run_dir)), exist_ok=True)
    atomic_write_json(_world_path(run_dir), world)


def load_world(run_dir, money_module, people=None) -> bool:
    """Fill money's _pending_income and _guests in place from world.json. people maps a
    name to their scratch so guests get their `who` back (else None; the next step of that
    guest starts a fresh entry). False when there is no readable file."""
    try:
        with open(_world_path(run_dir)) as f:
            world = json.load(f)
        income = _dec(world["pending_income"])
        guests = {place: {name: _dec(entry) for name, entry in by_name.items()}
                  for place, by_name in world["guests"].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False
    people = people or {}
    for by_name in guests.values():
        for name, entry in by_name.items():
            entry["who"] = people.get(name)
    money_module._pending_income.clear()
    money_module._pending_income.update(income)
    money_module._guests.clear()
    money_module._guests.update(guests)
    return True
