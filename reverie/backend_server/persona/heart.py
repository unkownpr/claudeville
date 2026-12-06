"""Heart (W8b): the world feeds feelings, and the bond with a person drives what one does.

No model call. Two halves, both in code:

- Seeds (tick): events of the town day (late for a shift, cold or rain outdoors, a promise not
  kept, a hurtful talk, a long silence, a gift, a warm talk, a fine day) are filed as feelings
  through emotions.feel, as if the persona had named them. limbic scales them by the
  persona's temperament (reactivity, negative_sensitivity), so the same day moves a touchy
  resident more than a calm one. A day holds at most NEG_PER_DAY bad and POS_PER_DAY good
  seeds, each kind once: a day of seeds is a mixed one, not a grey one.
- Bond (keeps_away, talk_short, amends_lines): resentment above RESENT_AT keeps a persona from
  walking up to the person for part of the day, and cuts a talk short. It is never a lock:
  limbic lets a grudge fade in days and a warm contact lowers it, and the draw below changes
  every few hours.

Only for a resident of a town (a place registry is active); the old Smallville clusters have
neither. The seed book lives on the scratch (scratch.heart_book, saved by persist.STATE_KEYS)
and persona._heart points at the same dict, so a resumed run does not file a kind twice a day.
Also seeded: the body (an illness begins, is at its worst, ends; someone close is ill) and the
goals (reached, given up).
"""

import datetime

from persona import almanac, emotions, health, money, needs, places
from persona import turkce, visitor
from persona.turkce import fold

NEG_PER_DAY = 2
POS_PER_DAY = 3
LATE_MIN = 20            # minutes into a shift before "late" is felt
LATE_STOP = datetime.timedelta(minutes=30)  # no point feeling late in a shift's last half hour
OUTDOOR_MIN = 15         # minutes outdoors before the weather is felt
LONELY_HOURS = (14, 21)  # a quiet morning is no loneliness
MISS_AFTER = datetime.timedelta(days=2)
MISS_AFFECTION = 0.25
HURT_JUMP = 0.15         # a rise of resentment since the last tick that nobody named
HURT_QUIET = datetime.timedelta(minutes=10)
WARM_AFFECTION = 0.2
RESENT_AT = 0.2          # the same line belief.relation_phrase draws for "ona kırgınsın"
AWAY_BLOCK_H = 3         # the keep-away draw is made again every few hours
CARRY_SHOWN = datetime.timedelta(hours=3)
DARK_BOLD = 0.9         # negative_sensitivity under this: the dark does not frighten
AMENDS_KEPT = datetime.timedelta(hours=3)  # after an amends line the grudge rules leave the pair be

BAD_WEATHER = {"yağmurlu": "Yağmurda dışarıdasın, ıslandın.",
               "karlı": "Karda dışarıdasın, donuyorsun.",
               "rüzgârlı": "Rüzgârda dışarıdasın, savruluyorsun.",
               "fırtınalı": "Fırtınada dışarıdasın, sırılsıklam oldun."}


def _first(name):
    return str(name).split()[0] if name else ""


def _st(persona):
    """Today's seed book: kinds done, bad and good counts. `res` (last resentments) and `body`
    (the illness last seen) carry over from day to day."""
    s = persona.scratch
    now = s.curr_time
    st = getattr(persona, "_heart", None) or getattr(s, "heart_book", None)
    if not isinstance(st, dict) or st.get("day") != now.date():
        prev = st if isinstance(st, dict) else {}
        st = {"day": now.date(), "done": set(), "neg": 0, "pos": 0,
              "outdoor_since": None, "res": prev.get("res", {}), "worked": set(),
              "body": prev.get("body", "")}
    persona._heart = s.heart_book = st
    return st


def _item(event, summary, valence, intensity, target=None, agency="circumstance"):
    return {"event": event, "summary": summary, "valence": valence, "intensity": intensity,
            "agency": agency, "target": target, "relevance": 0.6}


def seed(persona, key, item, present=()):
    """File one world feeling, once per `key` a day and within the day's caps. True when filed
    (emotions.feel may still drop it as a repeat of something just felt)."""
    st = _st(persona)
    bad = item["valence"] < 0
    if key in st["done"] or (st["neg"] >= NEG_PER_DAY if bad else st["pos"] >= POS_PER_DAY):
        return False
    st["done"].add(key)
    st["neg" if bad else "pos"] += 1
    emotions.feel(persona, [item], present=present)
    return True


def seed_promise(persona, who, came=False):
    """An appointment was not kept: by them (they were not there; came: they were once) or by
    the persona (did not go). The caller is Persona's appointment check."""
    if not places.active().sectors:
        return False
    first = _first(who)
    if came:
        item = _item("disappointment", f"{first} randevuya gelmedi", -0.5, 0.5, who, "other")
    else:
        item = _item("guilt", f"{first} ile randevuya gitmedin", -0.35, 0.4, who, "self")
    return seed(persona, f"promise@{who}", item)


def seed_gift(persona, amount):
    """The owner gave the resident money: good news."""
    if not places.active().sectors or not persona.scratch.curr_time:
        return False
    return seed(persona, f"gift@{persona.scratch.curr_time:%H%M}",
                _item("kindness", f"Tanımadığın biri sana {amount} TL verdi", 0.6, 0.5,
                      agency="other"))


# A voice with nobody to be seen, felt by the temper toward the unknown (persona/soul.py)
_VOICE_FEEL = {"ürkek": ("fear", -0.5, 0.55), "meraklı": ("curiosity", 0.15, 0.45),
               "şüpheci": ("confusion", -0.2, 0.4), "kaderci": ("awe", 0.1, 0.4)}


def seed_voice(persona, temper, count):
    """An unseen voice spoke to the resident: felt by temper, stronger each time it comes back
    (count: the voices heard so far, this one included)."""
    if not places.active().sectors or not persona.scratch.curr_time:
        return False
    event, valence, intensity = _VOICE_FEEL.get(temper, ("surprise", -0.25, 0.45))
    intensity = min(0.9, intensity + 0.1 * (max(int(count or 1), 1) - 1))
    text = "Kaynağını göremediğin bir ses duydun" + (f"; bu {count}. kez" if count and count > 1 else "")
    return seed(persona, f"voice@{persona.scratch.curr_time:%H%M}", _item(event, text, valence, intensity))


def seed_moved(persona, where):
    """The owner picked the resident up and put them down elsewhere: startled, uneasy."""
    if not places.active().sectors or not persona.scratch.curr_time:
        return False
    return seed(persona, f"moved@{persona.scratch.curr_time:%H%M}",
                _item("surprise", f"Birden {where} bulundun; buraya nasıl geldiğini bilmiyorsun",
                      -0.35, 0.55))


def seed_dark(persona):
    """Night with no light near (outside.py decides): uneasy, by temperament. A bold resident
    (negative_sensitivity under DARK_BOLD) is not frightened; a touchy one more."""
    s = persona.scratch
    if not places.active().sectors or not s.curr_time or not dark_uneasy(s):
        return False
    return seed(persona, "dark", _item("fear", "Etraf karanlık, tedirginsin", -0.25,
                                       min(0.5, 0.25 * _touchy(s))))


def _touchy(scratch):
    return float((getattr(scratch, "temperament", None) or {}).get("negative_sensitivity") or 1.0)


def dark_uneasy(scratch):
    """The dark frightens this resident (seed_dark; the card names it as the mood's reason)."""
    return _touchy(scratch) >= DARK_BOLD


def _sector(scratch):
    parts = (getattr(scratch, "act_address", None) or "").split(":")
    return parts[1] if len(parts) > 1 else ""


def shifts_today(scratch):
    """[(start, end, place)] of the resident's shifts touching today: the one shift logic of the
    town (money._shift_windows: days, holidays, a shift past midnight)."""
    now = scratch.curr_time
    job = getattr(scratch, "job", None) or {}
    day0 = datetime.datetime.combine(now.date(), datetime.time())
    ends = day0 + datetime.timedelta(days=1) - datetime.timedelta(microseconds=1)
    places_ = dict.fromkeys(str(s.get("at") or "") for s in job.get("shifts") or []
                            if isinstance(s, dict))
    return [(a, b, at) for at in places_ for a, b, _ in money._shift_windows(job, at, day0, ends)]


def late_for_shift(scratch):
    """(minutes, place) when a shift began LATE_MIN or more minutes ago, is not over (bar its
    last half hour) and the resident is not at its place (an address in it counts as there,
    the walk to it too); None otherwise. Own helper: Persona's shift state is not read."""
    now = scratch.curr_time
    here = fold(_sector(scratch))
    if health.stays_home(scratch):
        return None  # too ill to leave the house is no lateness
    for start, end, place in shifts_today(scratch):
        late = (now - start).total_seconds() / 60
        if late >= LATE_MIN and now < end - LATE_STOP and here != fold(place):
            return int(late), place
    return None


def _outdoors(scratch):
    reg = places.active()
    return bool(_sector(scratch)) and bool(reg.is_outdoor(_sector(scratch)))


def _weather_seed(persona, st, now, present):
    """Cold, rain or snow outdoors for OUTDOOR_MIN: bad; a mild clear day there: good."""
    s = persona.scratch
    if not _outdoors(s):
        st["outdoor_since"] = None
        return
    st["outdoor_since"] = st["outdoor_since"] or now
    if (now - st["outdoor_since"]).total_seconds() < OUTDOOR_MIN * 60:
        return
    weather, feel = almanac.weather_of(now.date(), places.active().town)
    if weather in BAD_WEATHER or feel == "ayaz":
        text = BAD_WEATHER.get(weather) or "Ayazda dışarıdasın, üşüyorsun."
        seed(persona, "weather", _item("annoyance", text, -0.35, 0.3), present)
    elif weather == "açık" and feel == "ılık":
        seed(persona, "fine", _item("pleasure", "Güzel, ılık bir günde dışarıdasın.", 0.3, 0.25),
             present)


def _bond_seeds(persona, st, now, present):
    """Seeds from limbic's relationships: a rise of resentment nobody named, a long absence."""
    m = emotions.mind(persona)
    rels = m.state.relationships
    felt = getattr(persona, "_last_felt", None)
    quiet = not (felt and felt[0] and now - felt[0] < HURT_QUIET)
    seen = st["res"]
    for who, rel in sorted(rels.items()):
        res = float(rel.get("resentment") or 0.0)
        if quiet and who in seen and res - seen[who] >= HURT_JUMP:
            seed(persona, f"hurt@{who}", _item(
                "insult", f"{_first(who)} seni kırdı", -0.5, 0.45, who, "other"), present)
        seen[who] = res
    t = now.timestamp()
    for who, rel in sorted(rels.items()):
        if who in present or not rel.get("is_person", True):
            continue
        if float(rel.get("affection") or 0) >= MISS_AFFECTION \
                and float(rel.get("resentment") or 0) < RESENT_AT \
                and t - float(rel.get("last_seen") or t) >= MISS_AFTER.total_seconds():
            if seed(persona, "miss", _item("longing", f"{turkce.accusative(_first(who))} özledin", -0.25, 0.35,
                                           who), present):
                break
    for who, lines in sorted((getattr(persona, "_heard_from", None) or {}).items()):
        rel = emotions.relation(persona, who)
        if rel and rel["affection"] >= WARM_AFFECTION and rel["resentment"] < RESENT_AT \
                and any(now - when <= HURT_QUIET for when, _ in lines):
            if seed(persona, f"warm@{who}", _item(
                    "joy", f"{_first(who)} ile sohbet iyi geldi", 0.5, 0.35, who, "other"),
                    present):
                break


def _shift_seeds(persona, st, now, present):
    """Late for a shift: bad. A shift that ended after the resident was at its place: good."""
    s = persona.scratch
    late = late_for_shift(s)
    if late:
        seed(persona, "late", _item("worry", f"Vardiyana {late[0]} dakika geç kaldın", -0.5,
                                    0.45, agency="self"), present)
    for start, end, place in shifts_today(s):
        if start <= now < end and fold(_sector(s)) == fold(place):
            st["worked"].add(place)
        if now >= end and place in st["worked"] and "late" not in st["done"]:
            seed(persona, f"done@{place}", _item(
                "success", "İş günün yolunda geçti", 0.35, 0.3), present)


def _body_seeds(persona, st, now, present):
    """An illness begins (worry), is at its worst (sadness), the body mends or it is over
    (relief): filed once per change of the body's state. Someone close who is ill (health.refresh
    names who the resident has seen ill): worry, by how close they are (affection, or a shared
    home)."""
    s = persona.scratch
    cur = health.body_mark(s)
    if cur != st.get("body"):
        prev, st["body"] = st.get("body"), cur
        stage = cur.split("|")[1] if cur else ""
        if stage == "belirti":
            seed(persona, f"body@{cur}", _item(
                "worry", "Kendini rahatsız hissetmeye başladın", -0.3, 0.3), present)
        elif stage == "hasta":
            seed(persona, f"body@{cur}", _item(
                "sadness", "Hastasın, kendini kötü hissediyorsun", -0.45, 0.45), present)
        elif stage == "nekahet" or (not cur and prev and prev.split("|")[1] != "nekahet"):
            seed(persona, f"body-end@{cur or prev}", _item(
                "relief", "Hastalığı atlattın, kendini daha iyi hissediyorsun", 0.4, 0.35), present)
    for who, household in getattr(s, "health_sick_seen", None) or []:
        rel = emotions.relation(persona, who)
        close = max(rel["affection"] if rel else 0.0, 0.3 if household else 0.0)
        if close >= WARM_AFFECTION:
            close = min(close, 1.0)
            seed(persona, f"sick@{who}", _item(
                "worry", f"{_first(who)} hasta, içini bir endişe sardı", -(0.2 + 0.3 * close),
                0.25 + 0.3 * close, who), present)


def seed_goal(persona, reached):
    """A long-term goal was reached (pride) or given up (sadness). Caller: goals._record."""
    if not places.active().sectors or not persona.scratch.curr_time:
        return False
    if reached:
        item = _item("pride", "Uzun zamandır istediğin bir hedefe ulaştın", 0.6, 0.5,
                     agency="self")
    else:
        item = _item("sadness", "Uzun zamandır peşinde olduğun bir hedeften vazgeçtin", -0.3,
                     0.35, agency="self")
    return seed(persona, "goal@done" if reached else "goal@gaveup", item)


def _carry(persona, now, present):
    """The feeling the night's diary handed on (scratch.night_feeling), filed once the next
    morning; its line stays in ON YOUR MIND for CARRY_SHOWN."""
    nf = getattr(persona.scratch, "night_feeling", None)
    if not isinstance(nf, dict):
        return []
    try:
        night = datetime.date.fromisoformat(nf["night"])
    except (KeyError, ValueError, TypeError):
        persona.scratch.night_feeling = None
        return []
    if now.date() <= night:
        return []
    if (now.date() - night).days > 1:
        persona.scratch.night_feeling = None
        return []
    if not nf.get("applied"):
        good = nf.get("valence", 0) > 0
        text = visitor.plain(nf.get("text") or "")
        nf["applied"] = now.isoformat()
        emotions.feel(persona, [_item("relief" if good else "sadness", text,
                                      0.4 if good else -0.4, 0.35)], present=present)
    try:
        since = datetime.datetime.fromisoformat(nf["applied"])
    except (KeyError, ValueError, TypeError):
        return []
    # the night's line may hold a visitor's words: quoted as data, quotes neutralised
    return [f'Dünden kalan his: "{visitor.plain(nf.get("text") or "")}"'] \
        if now - since <= CARRY_SHOWN else []


def tick(persona, present=()):
    """File what the town day did to the persona now; the lines for ON YOUR MIND (the carried
    night feeling). Asleep, or without a town: nothing."""
    s = persona.scratch
    now = s.curr_time
    if not now or not places.active().sectors or needs.is_asleep(s):
        return []
    st = _st(persona)
    lines = _carry(persona, now, present)
    _shift_seeds(persona, st, now, present)
    _body_seeds(persona, st, now, present)
    _weather_seed(persona, st, now, present)
    _bond_seeds(persona, st, now, present)
    social = emotions.mind(persona).state.drives.get("social", 0.0)
    if LONELY_HOURS[0] <= now.hour < LONELY_HOURS[1] and social >= emotions.LONELY_AT:
        seed(persona, "lonely", _item("loneliness", "Saatlerdir kimseyle konuşmadın", -0.35,
                                      0.35), present)
    st["res"] = {who: float(r.get("resentment") or 0.0)
                 for who, r in emotions.mind(persona).state.relationships.items()}
    return lines


# --- the bond drives behaviour ---------------------------------------------------------------

def _resentment(persona, who):
    rel = emotions.relation(persona, who)
    return (rel["resentment"], rel["affection"]) if rel else (0.0, 0.0)


def keeps_away(persona, who):
    """The persona does not walk up to `who` now: they hold a grudge (RESENT_AT) and today's
    draw for this AWAY_BLOCK_H-hour block says so. The odds rise with the grudge and fall with
    affection (never above 0.9: some blocks let them through, and a grudge fades by itself).
    Missing them (a pending reach_out) wins over the grudge."""
    now = persona.scratch.curr_time
    if not now or not places.active().sectors or _amends_open(persona, who):
        return False
    res, aff = _resentment(persona, who)
    if res < RESENT_AT:
        return False
    if any(it["kind"] == "reach_out" and it["target"] == who and it["status"] == "pending"
           for it in emotions.mind(persona).intents()):
        return False
    odds = max(0.0, min(0.9, 0.3 + res - 0.5 * aff))
    return almanac._draw("away", persona.scratch.name, who, now.date(),
                         now.hour // AWAY_BLOCK_H) < odds


def away_note(who):
    return f"{turkce.dative(_first(who))} kırgınsın; şu an yanına gitmek içinden gelmiyor."


def _amends_open(persona, who):
    """An amends line about `who` was shown a moment ago: the pair is let make up."""
    shown = (getattr(persona, "_amends", None) or {}).get(who)
    now = persona.scratch.curr_time
    return bool(shown and now and now - shown <= AMENDS_KEPT)


def talk_short(persona, names, started=()):
    """A talk with someone the persona holds a grudge against ends with the last line, not with
    the action's length. Not when the persona was shown the chance to make up with them, nor in
    a talk they began themselves (`started`): making up needs more than one line."""
    return bool(places.active().sectors) and any(
        _resentment(persona, n)[0] >= RESENT_AT and n not in started
        and not _amends_open(persona, n) for n in names or [])


def amends_lines(persona, names, town):
    """Chances to make up with someone here, as ON YOUR MIND lines: they hold a grudge against
    the persona (read off how they treat them), or the persona against them though the bond
    was warm. `town`: name -> persona."""
    if not places.active().sectors:
        return []
    me = persona.scratch.name
    out = []
    pairs = []
    for who in dict.fromkeys(n for n in names if n and n != me):
        theirs = emotions.relation(town[who], me) if who in town else None
        res, aff = _resentment(persona, who)
        if theirs and theirs["resentment"] >= RESENT_AT:
            pairs.append(who)
            out.append(f"{_first(who)} sana kırgın görünüyor; gönlünü almak için bir şey "
                       f"diyebilirsin.")
        elif res >= RESENT_AT and aff >= WARM_AFFECTION:
            pairs.append(who)
            out.append(f"{_first(who)} ile aranız eskiden iyiydi; ilk adımı atıp barışabilirsin.")
    # only the lines shown let a pair make up (talk_short, keeps_away)
    persona._amends = {**(getattr(persona, "_amends", None) or {}),
                       **dict.fromkeys(pairs[:2], persona.scratch.curr_time)}
    return out[:2]
