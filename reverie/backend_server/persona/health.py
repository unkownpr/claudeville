"""Illness and the body (wave 7b): a resident catches a cold, stays home, recovers; others see it.

Code decides everything about the illness (no model call, no global random state):
  * once a day (first step of a date) each healthy resident draws against a risk built from
    season, weather, age, exhaustion and time spent in a room with someone contagious;
  * a sick resident walks the stages belirti -> hasta -> nekahet -> iyi, whole days each;
  * while sick the body tires faster, the prompts name the state, and "hasta" at home-bound
    kinds is a fixed plan input: the resident cannot go to work that day;
  * a resident who has the sick one in sight takes it in as a first-hand sighting (the
    visitor-show queue, `scratch.sightings`), so the memory node says "Kendi gözünle gördün";
    what others hear is ordinary gossip (belief.py), the model's business.
No death, no epidemic, no serious illness: four light kinds. State lives on the scratch
(`scratch.health`, in persist.STATE_KEYS), so it is saved and loaded with the run.
"""

import datetime
import random
import traceback

from persona import almanac, needs, places

# Expected onsets: 6 residents x BASE_RISK x factors ~ 1 a week in a cold month. One place.
BASE_RISK = 0.014
RISK_CAP = 0.2
FREE_DAYS = 7              # after an illness nothing new for a week
SEASON = {"kış": 1.6, "sonbahar": 1.2, "ilkbahar": 1.0, "yaz": 0.6}
WEATHER = {"karlı": 1.25, "yağmurlu": 1.15, "sisli": 1.1}
FEEL_AYAZ = 1.15
OLD_AT, VERY_OLD_AT = 55, 65
OLD, VERY_OLD = 1.2, 1.5
TIRED_AT, TIRED = 85, 1.4    # fatigue level
HUNGRY_AT, HUNGRY = 85, 1.15
EXPOSURE_GAIN = 0.8          # per hour in a room with a contagious sick one ...
EXPOSURE_HOURS_MAX = 3       # ... up to this many hours
SIGHTS_MAX = 3               # same cap as outside.SIGHTS_MAX (the queue is shared)

STAGES = ("belirti", "hasta", "nekahet")
# kind: weights by season, days per stage (lo, hi; 0 skips the stage), contagious, bound to
# home on the "hasta" day, extra fatigue/bladder per awake hour at full strength, texts.
KINDS = {
    "soğuk algınlığı": {
        "weight": {"kış": 5, "sonbahar": 4, "ilkbahar": 3, "yaz": 1}, "min_age": 0,
        "days": {"belirti": (1, 1), "hasta": (2, 3), "nekahet": (1, 2)},
        "contagious": True, "home": True, "extra": {"fatigue": 3.0},
        "text": {"belirti": "Boğazın ağrımaya, burnun tıkanmaya başladı",
                 "hasta": "Bugün ateşin var, boğazın ağrıyor, öksürüyorsun",
                 "nekahet": "Üşütmeyi atlattın ama hâlâ halsizsin"},
        "seen": "öksürüp duruyor, burnunu çekiyor, yüzü solgun"},
    "mide üşütmesi": {
        "weight": {"kış": 3, "sonbahar": 3, "ilkbahar": 3, "yaz": 3}, "min_age": 0,
        "days": {"belirti": (0, 0), "hasta": (1, 2), "nekahet": (1, 1)},
        "contagious": False, "home": True, "extra": {"fatigue": 2.0, "bladder": 4.0},
        "text": {"hasta": "Midene bir şey oturmuş, karnın ağrıyor, bulantın var",
                 "nekahet": "Karın ağrın geçti ama kendini zayıf hissediyorsun"},
        "seen": "karnını tutuyor, yüzü sapsarı"},
    "baş ağrısı": {
        "weight": {"kış": 3, "sonbahar": 3, "ilkbahar": 3, "yaz": 3}, "min_age": 0,
        "days": {"belirti": (0, 0), "hasta": (1, 1), "nekahet": (0, 0)},
        "contagious": False, "home": False, "extra": {"fatigue": 1.5},
        "text": {"hasta": "Başın zonkluyor, ışık bile rahatsız ediyor"},
        "seen": "şakağını ovuşturuyor, gözlerini kısıyor"},
    "bel tutulması": {
        "weight": {"kış": 3, "sonbahar": 2, "ilkbahar": 2, "yaz": 2}, "min_age": 0,
        "days": {"belirti": (0, 0), "hasta": (1, 2), "nekahet": (0, 0)},
        "contagious": False, "home": False, "extra": {"fatigue": 1.5},
        "text": {"hasta": "Belin tutulmuş, eğilmek ve kalkmak zor"},
        "seen": "beline elini koymuş, zor hareket ediyor"},
    "kronik şikâyet": {
        "weight": {"kış": 4, "sonbahar": 3, "ilkbahar": 2, "yaz": 1}, "min_age": 60,
        "days": {"belirti": (0, 0), "hasta": (2, 2), "nekahet": (1, 2)},
        "contagious": False, "home": True, "extra": {"fatigue": 2.0},
        "text": {"hasta": "Eski diz ve bel ağrıların azdı, her adım zor",
                 "nekahet": "Ağrılar hafifledi ama hâlâ yavaş yürüyorsun"},
        "seen": "yürürken yüzünü buruşturuyor, bir yere tutunuyor"},
}
STAGE_STRENGTH = {"belirti": 0.5, "hasta": 1.0, "nekahet": 0.5}
CARD = {"belirti": "🤧 rahatsız", "hasta": "🤒 hasta", "nekahet": "😷 toparlanıyor"}


def _blank(day):
    return {"day": day.isoformat(), "kind": None, "stage": None, "left": 0, "since": None,
            "free_until": None, "exp": 0.0, "exp_kind": None, "saw": [], "tick": None,
            "rolled": None}


def state(scratch, day):
    """The scratch's health dict (made on first use). `day` is today's date."""
    h = getattr(scratch, "health", None)
    if not isinstance(h, dict) or "day" not in h:
        h = scratch.health = _blank(day)
    return h


def _rng(run, name, day, salt=""):
    # random.Random(str) seeds from sha512 of the text: the same in every process
    return random.Random(f"health|{run}|{name}|{day.isoformat()}|{salt}")


def risk(age, day, town, fatigue=0.0, hunger=0.0, exposure_min=0.0):
    """The chance a healthy resident falls ill on `day` (before the cap: min with RISK_CAP)."""
    weather, feel = almanac.weather_of(day, town or "")
    p = BASE_RISK * SEASON[almanac.SEASONS[day.month]] * WEATHER.get(weather, 1.0)
    if feel == "ayaz":
        p *= FEEL_AYAZ
    age = age if isinstance(age, (int, float)) else 0
    p *= VERY_OLD if age >= VERY_OLD_AT else OLD if age >= OLD_AT else 1.0
    p *= TIRED if fatigue >= TIRED_AT else 1.0
    p *= HUNGRY if hunger >= HUNGRY_AT else 1.0
    p *= 1 + EXPOSURE_GAIN * min(exposure_min / 60.0, EXPOSURE_HOURS_MAX)
    return min(p, RISK_CAP)


def _next_stage(h, rng, from_index):
    """Move to the first later stage of the kind with days > 0, else healthy."""
    days = KINDS[h["kind"]]["days"]
    for stage in STAGES[from_index:]:
        lo, hi = days[stage]
        if hi > 0:
            h["stage"], h["left"] = stage, rng.randint(lo, hi)
            return
    h.update(kind=None, stage=None, left=0, since=None)


def _start(h, day, rng, age, exp_kind):
    """Pick the kind (a contagious one is likelier after exposure) and enter its first stage."""
    season = almanac.SEASONS[day.month]
    pool = [(k, v["weight"][season] * (4 if exp_kind == k else 1))
            for k, v in KINDS.items() if age >= v["min_age"]]
    point = rng.random() * sum(w for _, w in pool)
    kind = pool[-1][0]
    for k, w in pool:
        point -= w
        if point < 0:
            kind = k
            break
    h.update(kind=kind, since=day.isoformat())
    _next_stage(h, rng, 0)


def day_roll(scratch, day, town, run, name=None):
    """Advance one resident to `day` (once per date): the stage clock, then maybe a new onset.
    Idempotent per date. Returns the state."""
    h = state(scratch, day)
    if h["day"] == day.isoformat() and h.get("rolled") == day.isoformat():
        return h
    rng = _rng(run, name or scratch.name, day)
    if h["kind"]:
        h["left"] -= 1
        if h["left"] <= 0:
            _next_stage(h, rng, STAGES.index(h["stage"]) + 1)
            if not h["kind"]:
                h["free_until"] = (day + datetime.timedelta(days=FREE_DAYS)).isoformat()
    elif not (h.get("free_until") and day.isoformat() < h["free_until"]):
        levels = getattr(scratch, "needs", None) or {}
        p = risk(getattr(scratch, "age", 0), day, town, levels.get("fatigue", 0.0),
                 levels.get("hunger", 0.0), h.get("exp", 0.0))
        if rng.random() < p:
            _start(h, day, rng, getattr(scratch, "age", 0) or 0, h.get("exp_kind"))
    h["exp"], h["exp_kind"] = 0.0, None
    h["day"] = h["rolled"] = day.isoformat()
    return h


# -- what the prompts say ------------------------------------------------------------------
def _sick(scratch):
    h = getattr(scratch, "health", None)
    return h if isinstance(h, dict) and h.get("kind") and h.get("stage") else None


def stays_home(scratch):
    """True when the resident is too ill to go to work today (a home-bound kind, stage hasta)."""
    h = _sick(scratch)
    return bool(h and h["stage"] == "hasta" and KINDS[h["kind"]]["home"])


def body_mark(scratch):
    """'kind|stage|since' of the illness now, '' when healthy: what heart's seeds compare."""
    h = _sick(scratch)
    return f"{h['kind']}|{h['stage']}|{h['since']}" if h else ""


def kind_of(scratch):
    h = _sick(scratch)
    return h["kind"] if h else None


def line(scratch):
    """One short Turkish line for the body section of a prompt; '' when healthy."""
    h = _sick(scratch)
    if not h:
        return ""
    text = KINDS[h["kind"]]["text"][h["stage"]]
    if stays_home(scratch):
        return f"{text}. Bugün işe gidemezsin, evde dinlenmen gerek."
    if h["stage"] == "hasta":
        return f"{text}. İşe gidebilirsin ama zorlanırsan erken bırakıp dinlenmen doğal."
    if h["stage"] == "belirti":
        return f"{text}. Gün ilerledikçe kötüleşebilir, işi erken bırakman gerekebilir."
    return f"{text}. Kendini yorma."


def _pharmacy():
    """'eczaneye' from the town's own place registry (its travel form), else ''."""
    reg = places.active()
    for word in ("eczane", "sağlık ocağı", "revir"):
        name = reg.match_place(word)
        if name:
            travel = (reg.sectors.get(name) or {}).get("travel") or []
            return travel[0] if travel else name
    return ""


def plan_line(scratch):
    """The day-plan input: what today's body allows. '' when healthy (the prompt is unchanged)."""
    body = line(scratch)
    if not body:
        return ""
    if stays_home(scratch):
        where = _pharmacy()
        med = f" İlaç gerekirse {where} kısa bir uğrayabilirsin." if where else ""
        return f"SAĞLIK: {body} Planın evde dinlenmek, hafif bir şeyler yemek, uyumak olsun.{med}"
    return f"SAĞLIK: {body}"


def card(scratch):
    """The tiny mark on a resident's card; '' when healthy."""
    h = _sick(scratch)
    return CARD[h["stage"]] if h else ""


def mind_lines(scratch):
    """Lines for ON YOUR MIND about sick neighbours this resident saw (derived each step)."""
    news = getattr(scratch, "health_news", None)
    return [x for x in news if isinstance(x, str) and x] if isinstance(news, list) else []


# -- the town's step ------------------------------------------------------------------------
def _household(scratch):
    """The sector part of living_area ('' when none): residents of one home share it (a dorm room is its own)."""
    return places.household(getattr(scratch, "living_area", ""))


def _first(name):
    return str(name).split()[0] if str(name).split() else str(name)


def _tick(s, h, now):
    """Minutes since this resident's last tick (0 on the first or after a long gap), and the
    extra tiredness (and the like) of an illness for them while awake."""
    last, h["tick"] = h.get("tick"), now.isoformat()
    if not last:
        return 0.0
    minutes = (now - datetime.datetime.fromisoformat(last)).total_seconds() / 60
    if not 0 < minutes <= 180:
        return 0.0
    if _sick(s) and getattr(s, "needs", None) and not needs.is_asleep(s):
        for need, per_hour in KINDS[h["kind"]]["extra"].items():
            if need in s.needs:
                s.needs[need] = min(100.0, s.needs[need] + per_hour
                                    * STAGE_STRENGTH[h["stage"]] * minutes / 60)
    return minutes


def refresh(reverie):
    """Every step start (outside._refresh_news): the date's roll, the body's cost, contact and
    sightings, and each resident's derived `health_news` lines. No model call. A fault here
    is printed and never stops the step."""
    try:
        _refresh(reverie)
    except Exception:
        traceback.print_exc()


def _shut_tail(owner, now):
    """"; Şen Bakkal şu an kapalı, onun yerine açabilirsin" for the sick owner's places that stand
    shut (a neighbour may open them: money.stand_in); '' when none or someone minds them."""
    from persona import money  # money imports health: only here
    owns = (getattr(owner, "job", None) or {}).get("owns") or []
    shut = [str(x) for x in owns if stays_home(owner)
            and money.shop_open(places.active().town, x, now, True) is False]
    return f"; {', '.join(shut)} şu an kapalı, istersen onun yerine açabilirsin" if shut else ""


def _refresh(reverie):
    now = getattr(reverie, "curr_time", None)
    people = getattr(reverie, "personas", None) or {}
    if not now or not people or not places.active().sectors:
        return  # a cluster without a town file (Smallville) has no illness
    day, town = now.date(), places.active().town
    run = getattr(reverie, "sim_code", "") or ""
    spent = {}
    for name, persona in people.items():
        s = persona.scratch
        h = state(s, day)
        if h.get("rolled") != day.isoformat():
            day_roll(s, day, town, run, name)
        spent[name] = _tick(s, h, now)
    for name, persona in people.items():
        s, h = persona.scratch, persona.scratch.health
        near = (set(getattr(persona, "_in_room", None) or ())
                | set(getattr(persona, "_in_sight", None) or ())) & set(people)
        news = []
        for other in sorted(near - {name}):
            o = people[other].scratch
            oh = _sick(o)
            if not oh or oh["stage"] == "nekahet":
                continue
            kind = KINDS[oh["kind"]]
            if kind["contagious"] and other in (getattr(persona, "_in_room", None) or ()):
                h["exp"] = h.get("exp", 0.0) + spent[name]
                h["exp_kind"] = oh["kind"]
            mark = f"{other}|{oh['since']}"
            if mark not in h["saw"] and not needs.is_asleep(s):
                h["saw"].append(mark)
                # quiet: becomes a first-hand memory with the next step but is not shown, and
                # does not make the resident ask the model alone (health_news says it once)
                item = {"text": f"{other} {kind['seen']}", "time": now, "quiet": True}
                s.sightings = (list(getattr(s, "sightings", None) or []) + [item])[-SIGHTS_MAX:]
        h["saw"] = h["saw"][-20:]
        seen_sick = []
        for mark in h["saw"]:
            other = mark.split("|")[0]
            oh = _sick(people[other].scratch) if other in people else None
            if not oh or oh["stage"] == "nekahet" or mark.split("|")[1] != str(oh["since"]):
                continue  # recovered (or on the mend): the line goes with the illness
            seen_sick.append([other, _household(s) == _household(people[other].scratch) != ""])
            o = people[other].scratch
            news.append(f"{_first(other)} hasta; ona uğrayabilir, yemek götürebilir ya da "
                        f"işini üstlenebilirsin{_shut_tail(o, now)}")
        s.health_news = news[:2]
        s.health_sick_seen = seen_sick  # [name, same household]: heart seeds the worry from it

