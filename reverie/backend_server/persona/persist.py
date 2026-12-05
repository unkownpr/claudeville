"""Names of the dynamic scratch fields that must survive a restart.

Scratch.save() writes a fixed list of fields; the money, needs, appointment and
promise fields below are created lazily on the scratch object (getattr/setattr in
money.py, needs.py, persona.py and claude_structure.py) and are lost on reload.
Only the names live here; the codec (datetimes, sets, tuples to JSON and back)
comes with the resume work.

Left out on purpose, the code says they are not state: needs_time, money_time,
on_site (rebuilt each step), money_note, money_spent (one-step notes),
player_heard, player_reply (a visitor's last exchange).
"""

STATE_KEYS = (
    # money (persona/money.py)
    "money_ledger", "money_shown", "money_visit", "money_visit_left", "money_shop_goods",
    "money_goods_left", "money_left_entry", "money_payers_named", "money_took", "purchases",
    "place_opened", "stream_since", "stream_told", "stream_told_at", "stream_off",
    "stream_last", "stream_paid",
    # needs (persona/needs.py, persona.py)
    "needs_alerted", "last_meal", "last_meal_kind", "meals_eaten", "hunger_high_since",
    "hunger_relief", "relief_hold", "asleep_seen", "bed_sleep", "breakfast_asked",
    "exhausted_at", "starving_told", "starving_woke", "done_today",
    # appointments, invitations, promises and what was said (persona.py, claude_structure.py)
    "appointments", "appointment_offers", "promises", "invites", "invited_by", "plan_lines",
    "orders", "said_bed", "said_done", "said_words", "told",
    # new: a day plan still owed, the visitor channel, the diary
    "day_plan_pending", "player_talk", "player_tries", "player_inbox", "diary_pending",
)
