"""
Original Author: Joon Sung Park (joonspk@stanford.edu)
Heavily modified for Claudeville (Claude CLI port)

File: reverie.py
Description: Main program for running generative agent simulations.
"""

import asyncio
import datetime
import hmac
import json
import math
import os
import re
import secrets
import shutil
import threading
import time
import traceback
import urllib.parse
import uuid
from dataclasses import dataclass, field

from flask import Flask, Response, jsonify, request

import bagis
import canli_kick
import canli_tiktok
import canli_twitch
import canli_youtube
import cli_interface as cli
import outside
import secrets_store
import voice
from maze import Maze
from persona.prompt_template import claude_structure
from persona.prompt_template.claude_structure import _run_async, over_budget, spent_usd
from utils import (
    debug,
    maze_assets_loc,
    fs_storage,
    fs_storage_base,
    fs_storage_runs,
    fs_temp_storage,
)
from utils.file_utils import atomic_write_json

from persona import almanac, belief, dayflow, emotions, goals, health, heart, money, needs, persist, places, turkce, visitor
from persona.cognitive_modules import perceive
from persona.persona import CONVERSATION_INIT_RANGE, LINE_KEEPS_TALK, Persona

# A conversation ends after this much sim time with nobody speaking. It was
# 5 steps (50 sim-seconds), shorter than one person walking over to answer.
CONVERSATION_SILENCE = datetime.timedelta(minutes=3)
# An arena that is someone's own room (dorm rooms, family bedrooms).
PRIVATE_ROOM_RE = re.compile(r"bedroom|'s room\b", re.I)
# Talking is not an errand: "Maria ile sohbet ediyor" must not hold a silent talk open.
TALK_ACT_RE = re.compile(r"konuş|sohbet|dinl|anlat|söyl|cevap|selam|talk|chat|listen", re.I)
# An errand is making or bringing something; a name alone is not one ("Maria'nın
# yanındaki masada oturuyor" held Klaus's goodbye open for 15 minutes).
ERRAND_RE = re.compile(
    r"hazırl|getir|pişir|ısıt|servis|doldur|demle|kızart|paketl|kes(iyor|ip)|koy(uyor|up)"
    r"|prepar|bring|serv|cook|pour|mak(e|es|ing)\b", re.I)
# A lone line (a question) waits this long for an answer before the talk ends.
UNANSWERED_OPEN = datetime.timedelta(minutes=5)
# People together (one room, in sight of each other, nobody walking) keep
# their talk this long in silence, and are nudged once after
# CONVERSATION_SILENCE: talks were 10-second bursts, then dead in 3 minutes.
# Same room and 2 tiles let 9 of 11 talks die within 100 s; a 5-tile cap
# split the cafe counter from its tables (7-8 tiles).
TOGETHER_OPEN = datetime.timedelta(minutes=10)
# A silent pair is nudged at most this often: every walk or line reset the stretch
# and the nudge came again ten minutes later, two LLM steps each (inceleme-b14 #5)
SILENT_PAIR_COOLDOWN = datetime.timedelta(hours=1)
# A line takes its time in the group: nobody answers before it is said (one
# line per 10-second step made 7 lines in 60 s). Three steps a line.
LINE_TIME = datetime.timedelta(seconds=30)
# After this many lines between the same two, a third participant may speak
FLOOR_PASSES_AFTER = 4
# Someone who steps out to the toilet next door stays in the talk this long;
# what is said meanwhile reaches them when they are back. Five minutes of relief
# plus the walk outlasted 5 minutes: the talk closed before they were back.
AWAY_OPEN = datetime.timedelta(minutes=8)


RELATIONS_SHOWN = 8


def _plan_next(scratch):
    """{"at": "HH:MM", "text"} for the next plan slot that differs from the one in progress,
    from today's schedule (rows [task, minutes] from midnight); None without a plan. No model call."""
    now = getattr(scratch, "curr_time", None)
    if not now:
        return None
    minute, start, rows = now.hour * 60 + now.minute, 0, []
    for item in getattr(scratch, "f_daily_schedule", None) or []:
        if not isinstance(item, (list, tuple)) or len(item) < 2 or not isinstance(item[1], (int, float)):
            continue
        rows.append((start, start + item[1], str(item[0]).strip()))
        start += item[1]
    current = next((i for i, (_, end, _) in enumerate(rows) if end > minute), None)
    if current is None:
        return None
    for begin, _, text in rows[current + 1:]:
        if text and text.casefold() != rows[current][2].casefold() and begin < 24 * 60:
            return {"at": f"{begin // 60:02d}:{begin % 60:02d}", "text": text}
    return None


def _relation_label(aff, trust, res):
    """One word for a bond (belief.relation_phrase's thresholds)."""
    if res >= heart.RESENT_AT:
        return "kırgın"
    if aff >= 0.5:
        return "dost"
    if aff >= 0.2:
        return "yakın"
    if aff < 0.1 and trust <= -0.1:
        return "soğuk"
    return "tanıdık"


def _relations(persona):
    """[{"name", "score" (-100..100, warm up, grudge down), "label"}], strongest bonds first, at
    most RELATIONS_SHOWN, from limbic's relationships; [] when there are none."""
    try:
        bonds = emotions.mind(persona).state.relationships
        rows = []
        for who in bonds:
            rel = emotions.relation(persona, who)
            if not rel or not any(rel.values()):
                continue
            warm = rel["affection"] + 0.5 * rel["trust"] - rel["resentment"]
            rows.append({"name": who, "score": round(100 * max(-1.0, min(1.0, warm))),
                         "label": _relation_label(rel["affection"], rel["trust"], rel["resentment"])})
    except Exception:  # a side display; never break the step
        return []
    rows.sort(key=lambda r: (-abs(r["score"]), r["name"]))
    return rows[:RELATIONS_SHOWN]


def _private(room):
    """room: (world, sector, arena) as Persona._room returns it."""
    return bool(PRIVATE_ROOM_RE.search(room[2] or ""))


def _errand_for(scratch, others, now):
    """Is this participant busy with something for one of the others right now?

    "Maria için tost hazırlıyor": the talk cut off mid-toast and "Tostun
    hazır" opened a second conversation.
    """
    doing = scratch.act_description or ""
    if not doing or TALK_ACT_RE.search(doing) or not ERRAND_RE.search(doing) \
            or not scratch.act_start_time:
        return False
    if now and now >= scratch.act_start_time + datetime.timedelta(minutes=scratch.act_duration or 0):
        return False
    return any(re.search(rf"\b{re.escape(name.split()[0])}", doing) for name in others if name)


##############################################################################
#                           CONVERSATION GROUPS                              #
##############################################################################


@dataclass
class ConversationGroup:
    """
    Represents an active multi-party conversation.

    Managed centrally by ReverieServer to enable 3+ persona conversations.
    """

    id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    participants: set = field(default_factory=set)
    # [(speaker, line) or (speaker, line, addressee), ...]
    chat: list = field(default_factory=list)
    location_tile: tuple = (0, 0)  # Anchor location (first participant's tile)
    started_at: datetime.datetime = None
    end_time: datetime.datetime = None
    last_activity: datetime.datetime = None  # Last time a new message was added
    stale_steps: int = 0  # Steps since last new message
    errand_at: datetime.datetime = None  # Last time someone was busy for another
    line_times: list = field(default_factory=list)  # when each chat line was added
    everyone: set = field(default_factory=set)  # all who ever took part
    nudged: bool = False  # "still sitting with ..." was said once
    said_goodbye: set = field(default_factory=set)  # left with a goodbye; not pulled back in
    stored: int = 0  # lines already written to conversations.jsonl
    open_saved: bool = False  # a record with ended null was written; the end still is owed
    away: dict = field(default_factory=dict)  # name -> since: stepped out to the toilet

    def __post_init__(self):
        self.everyone |= set(self.participants)

    def add_participant(self, name: str) -> bool:
        """Add a participant to the conversation. Returns True if newly added."""
        self.everyone.add(name)
        if name in self.participants:
            return False
        self.participants.add(name)
        return True

    def add_line(
        self, speaker: str, line: str, curr_time: datetime.datetime = None, addressee=None
    ) -> bool:
        """Add a chat line. Returns True if added (not duplicate)."""
        if (speaker, line) in [tuple(e[:2]) for e in self.chat]:
            return False
        self.chat.append((speaker, line, addressee) if addressee else (speaker, line))
        self.line_times.append(curr_time)
        self.last_activity = curr_time
        self.stale_steps = 0  # Reset stale counter on new activity
        self.everyone.add(speaker)
        return True

    def merge_lines(self, lines: list, curr_time: datetime.datetime = None) -> int:
        """Merge lines from another source. Returns count of new lines added."""
        added = 0
        for entry in lines:
            if len(entry) >= 2 and self.add_line(
                    entry[0], entry[1], curr_time, entry[2] if len(entry) > 2 else None):
                added += 1
        return added

    def record(self, ended_at=None, start=0) -> dict:
        """The talk from line `start` on as one record (one per group, not one
        copy per pair; a talk still open at a save continues in a later record
        with the same id)."""
        lines = []
        for entry, t in zip(self.chat[start:], self.line_times[start:]):
            lines.append({"t": str(t) if t else None, "speaker": entry[0],
                          "to": entry[2] if len(entry) > 2 else None, "text": entry[1]})
        return {"id": self.id, "participants": sorted(self.everyone),
                "started": str(self.started_at) if self.started_at else None,
                "ended": str(ended_at) if ended_at else None, "lines": lines}

    def get_participants_str(self) -> str:
        """Get participant names as comma-separated string."""
        return ", ".join(sorted(self.participants))

    def remove_participant(self, name: str) -> bool:
        """Remove a participant from the conversation. Returns True if removed."""
        if name in self.participants:
            self.participants.discard(name)
            return True
        return False


def _heading_to(persona, other_name, other_tile) -> bool:
    """Walking up to the other one, or along a path that ends near them."""
    if other_name in (getattr(persona, "_approaching", None), getattr(persona, "_walking_up", None)):
        return True
    path = persona.scratch.planned_path
    return bool(path) and _tile_distance(tuple(path[-1]), other_tile) <= CONVERSATION_INIT_RANGE


def _tile_distance(tile1: tuple, tile2: tuple) -> float:
    """Calculate Chebyshev distance between two tiles (consistent with perception)."""
    if not tile1 or not tile2:
        return float("inf")
    # Chebyshev distance: max of absolute differences (square radius, not circular)
    # This matches how perception uses get_nearby_tiles which checks a square area
    return max(abs(tile1[0] - tile2[0]), abs(tile1[1] - tile2[1]))


def _are_within_range(tile1: tuple, tile2: tuple, vision_r: int = 4) -> bool:
    """Check if two tiles are within vision range of each other."""
    return _tile_distance(tile1, tile2) <= vision_r


# Backend HTTP server port
BACKEND_PORT = 5000
# Server mode (published deploy): no startup menu, no CLI; the process keeps
# Flask up and saves after every web batch so a restart keeps the run.
SERVE = os.environ.get("CLAUDEVILLE_SERVE") == "1"
# Django sends the start_id it got from /start; a cookie from before a
# restart or a stop carries an old one and is refused.
START_ID_HEADER = "X-Start-Id"
# Resident sets the web start may pick: a fixed list, never a path from the request
# Live stream readers a page can open: platform -> (request field and reader attribute, parser, Turkish refusal)
LIVE_READERS = {
    "youtube": ("video", canli_youtube.parse_video, "Geçerli bir YouTube video kimliği ya da bağlantısı gir."),
    "twitch": ("kanal", canli_twitch.parse_channel, "Geçerli bir Twitch kanal adı ya da bağlantısı gir."),
    "kick": ("kanal", canli_kick.parse_channel, "Geçerli bir Kick kanal adı, bağlantısı ya da sohbet odası numarası gir."),
    "tiktok": ("kanal", canli_tiktok.parse_channel, "Geçerli bir TikTok kullanıcı adı ya da bağlantısı gir."),
}
START_BASES = {
    "6": "base_cinarli_n6",
    "8": "base_cinarli_n8",
    "16": "base_cinarli_n16",
    "3": "base_the_ville_isabella_maria_klaus",
    "10": "base_the_ville_n10",
}
DEFAULT_FORK = START_BASES["8"]
# A down local model is probed this many times, this many seconds apart, before /simulate
# gives up without a step (the outage pause)
LLM_PROBE_TRIES = 5
LLM_PROBE_WAIT = 3


def _step_wait_env(raw):
    """CLAUDEVILLE_STEP_WAIT: seconds a step waits for the model calls it started; "all" waits
    for every call (the step blocks, the old behaviour; the tests use it)."""
    raw = (raw or "").strip().lower()
    if raw == "all":
        return None
    try:
        return max(0.0, float(raw)) if raw else 0.25
    except ValueError:
        return 0.25


# A call that takes longer than STEP_WAIT_S does not hold the step: the resident goes on with
# what they were doing ("thinking") and the answer lands in the first step after it came.
STEP_WAIT_S = _step_wait_env(os.environ.get("CLAUDEVILLE_STEP_WAIT"))


def _lag_steps_env(raw):
    """CLAUDEVILLE_THINK_LAG_STEPS: a positive integer, else 12 (2 sim minutes of 10 s)."""
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 12
    return value if value > 0 else 12


# Once a resident has been thinking this many steps, the step waits until one of the late calls
# answers (at most LAG_HOLD_MAX_S): the clock goes no further ahead of a waiting resident than
# this, it follows the model. The page reads the lag (meta.model_wait) and slows its walk
# before the hold, so the steps it holds cover the wait (main_script tempoTarget).
# Seen live (x5, one local call at a time): the steps ran 18x real time, residents waited
# 65 steps (median) and up to 264 (44 sim minutes) for an answer.
THINK_LAG_STEPS = _lag_steps_env(os.environ.get("CLAUDEVILLE_THINK_LAG_STEPS"))
LAG_HOLD_MAX_S = 20.0  # a call hung past this does not stop the town for good


def _on_loop(fn):
    """fn() on the model loop's thread, where the step and the residents' calls write: a save
    or an owner's command from a request thread never runs in the middle of an answer."""
    async def call():
        return fn()
    return _run_async(call())
# Spend limit the web panel may set, in USD
BUDGET_MIN_USD = 0.1
BUDGET_MAX_DEFAULT_USD = 20.0


def budget_max_usd() -> float:
    """CLAUDEVILLE_BUDGET_MAX_USD, or 20 if unset or not a positive number."""
    try:
        value = float(os.environ.get("CLAUDEVILLE_BUDGET_MAX_USD", BUDGET_MAX_DEFAULT_USD))
    except ValueError:
        return BUDGET_MAX_DEFAULT_USD
    return value if math.isfinite(value) and value >= BUDGET_MIN_USD else BUDGET_MAX_DEFAULT_USD


def valid_budget(value) -> bool:
    """A JSON number (not a bool) within BUDGET_MIN_USD..budget_max_usd()."""
    return (
        type(value) in (int, float)
        and math.isfinite(value)
        and BUDGET_MIN_USD <= value <= budget_max_usd()
    )


# Model settings the web panel may send with /start ({"llm": {...}}); every field is optional
LLM_PROVIDERS = ("claude", "openai")
CLAUDE_MODEL_RE = re.compile(r"[a-z0-9][a-z0-9.\-]{0,63}")
LOCAL_MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/\-:]{0,119}")
LLM_CTX_RANGE = (2048, 262144)
LLM_CONCURRENCY_RANGE = (1, 16)
PROFILE_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._\-]{0,39}")
# The NAME of an environment variable that holds a key, never the key: a real key (dashes,
# lower case, long) cannot pass, and only key-like names may be read and sent to a URL.
KEY_ENV_RE = re.compile(r"[A-Z][A-Z0-9_]{0,62}(?:_API_KEY|_KEY|_TOKEN)")
MAX_PROFILES = 12
MAX_ASSIGNMENTS = 64


def _is_int(value) -> bool:
    return type(value) is int  # a JSON true/false is not a number here


def _valid_base_url(value) -> bool:
    """http(s) with a host and no credentials, at most 200 characters."""
    if type(value) is not str or not value or len(value) > 200 or re.search(r"\s", value):
        return False
    try:
        parts = urllib.parse.urlsplit(value)
        parts.port  # noqa: B018 - raises ValueError on a bad port
    except ValueError:
        return False
    return (
        parts.scheme in ("http", "https")
        and bool(parts.hostname)
        and parts.username is None
        and parts.password is None
    )


def check_profile(raw) -> tuple[dict, str | None]:
    """One model profile as the page sends it -> (normalized profile, None) or ({}, Turkish message)."""
    if not isinstance(raw, dict):
        return {}, "Model profili geçersiz."
    name = raw.get("name")
    if type(name) is not str or not PROFILE_NAME_RE.fullmatch(name) or name.casefold() == "genel":
        return {}, "Profil adı 1–40 karakter olmalı (harf, rakam, boşluk, nokta, tire); 'genel' ayrılmış."
    kind = raw.get("kind")
    if type(kind) is not str or kind not in LLM_PROVIDERS:
        return {}, f"{name}: tür 'claude' ya da 'openai' (OpenAI uyumlu) olmalı."
    model = raw.get("model")
    if type(model) is not str or not (CLAUDE_MODEL_RE if kind == "claude" else LOCAL_MODEL_RE).fullmatch(model):
        return {}, f"{name}: model adı geçersiz."
    base_url = raw.get("base_url")
    if kind == "openai" and not _valid_base_url(base_url):
        return {}, f"{name}: adres http:// ya da https:// ile başlamalı (kullanıcı adı/parola olmadan)."
    if kind == "claude" and base_url not in (None, ""):
        return {}, f"{name}: Claude profilinde adres olmaz."
    ctx = raw.get("ctx", 16384)
    low, high = LLM_CTX_RANGE
    if not _is_int(ctx) or not low <= ctx <= high:
        return {}, f"{name}: bağlam uzunluğu {low}–{high} arası bir tam sayı olmalı."
    conc = raw.get("concurrency")
    low, high = LLM_CONCURRENCY_RANGE
    if conc is not None and (not _is_int(conc) or not low <= conc <= high):
        return {}, f"{name}: eşzamanlı çağrı {low}–{high} arası bir tam sayı olmalı (boş: varsayılan)."
    key_env = raw.get("key_env")
    if key_env in (None, ""):
        key_env = None
    elif type(key_env) is not str or not KEY_ENV_RE.fullmatch(key_env):
        return {}, (f"{name}: anahtar değişkeni bir ortam değişkeni ADI olmalı (ör. OPENCODE_API_KEY, "
                    "_API_KEY/_KEY/_TOKEN ile biter); anahtarın kendisi buraya yazılmaz.")
    if key_env in secrets_store.RESERVED:
        return {}, (f"{name}: {key_env} başka bir hizmet (ses, YouTube) için ayrılmış; bir model profiline başka bir anahtar adı ver "
                    "(ör. OPENCODE_API_KEY).")
    if kind == "claude" and key_env:
        return {}, f"{name}: Claude profilinde anahtar değişkeni olmaz."
    return {"name": name, "kind": kind, "model": model, "base_url": base_url if kind == "openai" else None,
            "ctx": ctx, "concurrency": conc, "key_env": key_env}, None


def check_profiles(profiles, assignments, current: dict) -> tuple[dict, str | None]:
    """The /start "profiles" (list) and "assignments" ({resident: profile name | "genel"}) ->
    ({"profiles": {name: profile}, "assignments": {...}} for set_llm, None) or ({}, message).
    Either may be absent (the current one stays); `current` is claude_structure.llm_settings()."""
    out: dict = {}
    known = current["profiles"]
    if profiles is not None:
        if not isinstance(profiles, list) or len(profiles) > MAX_PROFILES:
            return {}, f"Profil listesi en çok {MAX_PROFILES} kayıt olabilir."
        known = {}
        for raw in profiles:
            prof, bad = check_profile(raw)
            if bad:
                return {}, bad
            if prof["name"].casefold() in {n.casefold() for n in known}:
                return {}, f"Profil adı iki kez kullanılmış: {prof['name']}"
            known[prof["name"]] = prof
        out["profiles"] = known
    if assignments is not None:
        if not isinstance(assignments, dict) or len(assignments) > MAX_ASSIGNMENTS:
            return {}, "Sakin atamaları geçersiz."
        clean = {}
        for who, name in assignments.items():
            if type(who) is not str or not 0 < len(who) <= 80 or type(name) is not str:
                return {}, "Sakin ataması geçersiz."
            if name == "genel":
                continue
            if name not in known:
                return {}, f"{who}: '{name}' adında bir profil yok."
            clean[who] = name
        out["assignments"] = clean
    elif profiles is not None:  # profiles went away: drop the assignments that pointed at them
        out["assignments"] = {w: n for w, n in current["assignments"].items() if n in known}
    return out, None


def check_llm(llm) -> tuple[dict, str | None]:
    """(settings for claude_structure.set_llm, None) or ({}, Turkish message). Nothing is
    applied here: the caller applies all of it or none."""
    if not isinstance(llm, dict):
        return {}, "Model ayarları geçersiz."
    # An empty field of the page means "the server's own value": it changes nothing
    # (concurrency None is the exception: it goes back to the server's default)
    llm = {k: v for k, v in llm.items() if k == "concurrency" or v not in (None, "")}
    out = {}
    if "provider" in llm:
        if llm["provider"] not in LLM_PROVIDERS or type(llm["provider"]) is not str:
            return {}, "Sağlayıcı 'Claude' ya da 'Yerel model' olmalı."
        out["provider"] = llm["provider"]
    if "model" in llm:
        value = llm["model"]
        if type(value) is not str or not CLAUDE_MODEL_RE.fullmatch(value):
            return {}, "Claude modeli geçersiz (küçük harf, rakam, nokta ve tire)."
        out["model"] = value
    if "base_url" in llm:
        if not _valid_base_url(llm["base_url"]):
            return {}, "Yerel sunucu adresi http:// ya da https:// ile başlamalı (kullanıcı adı/parola olmadan)."
        out["base_url"] = llm["base_url"]
    if "local_model" in llm:
        value = llm["local_model"]
        if type(value) is not str or not LOCAL_MODEL_RE.fullmatch(value):
            return {}, "Yerel model adı geçersiz."
        out["local_model"] = value
    if "ctx" in llm:
        low, high = LLM_CTX_RANGE
        if not _is_int(llm["ctx"]) or not low <= llm["ctx"] <= high:
            return {}, f"Bağlam uzunluğu {low}–{high} arası bir tam sayı olmalı."
        out["ctx"] = llm["ctx"]
    if "concurrency" in llm:
        low, high = LLM_CONCURRENCY_RANGE
        value = llm["concurrency"]
        if value is not None and (not _is_int(value) or not low <= value <= high):
            return {}, f"Eşzamanlı çağrı {low}–{high} arası bir tam sayı olmalı (boş: varsayılan)."
        out["concurrency"] = value
    if "profiles" in llm or "assignments" in llm:
        more, bad = check_profiles(llm.get("profiles"), llm.get("assignments"), claude_structure.llm_settings())
        if bad:
            return {}, bad
        out.update(more)
    return out, None


def llm_change_needs_new_session(settings: dict) -> bool:
    """True if applying `settings` would leave open Claude sessions on the wrong model."""
    now = claude_structure.llm_settings()
    new = {**now, **settings}
    if new["provider"] != now["provider"]:
        return True
    if new["profiles"] != now["profiles"] or new["assignments"] != now["assignments"]:
        return True
    return new["provider"] == "claude" and new["model"] != now["model"]


# Sim time as in meta.json and the movement files
TIME_FMT = "%B %d, %Y, %H:%M:%S"
# A shorter stretch of everyone asleep is stepped through (ReverieServer._night_skip_to)
NIGHT_SKIP_MIN = datetime.timedelta(minutes=10)

##############################################################################
#                                  REVERIE                                   #
##############################################################################


def _reset_modules():
    """Module state filled from one resident set; a new or resumed run starts clean."""
    money.OWNERS.clear()
    money._pending_income.clear()
    money._guests.clear()
    money.set_tills({})
    places.set_active(None)
    almanac.set_owner_weather(None)
    emotions._minds.clear()
    emotions._store = None
    claude_structure._town.clear()  # else a smaller set still lists the last set's residents


_DESK_LOCK = threading.Lock()

META_KEYS = ("start_date", "curr_time", "sec_per_step", "maze_name", "persona_names", "step")


def latest_run():
    """Name of the newest run under storage/runs with a readable meta.json, else None."""
    best = None
    try:
        names = os.listdir(fs_storage_runs)
    except OSError:
        return None
    for name in names:
        meta_path = f"{fs_storage_runs}/{name}/reverie/meta.json"
        try:
            with open(meta_path) as f:
                meta = json.load(f)
            stamp = os.path.getmtime(meta_path)
        except (OSError, ValueError):
            continue
        if not isinstance(meta, dict) or any(k not in meta for k in META_KEYS):
            continue
        if best is None or stamp > best[0]:
            best = (stamp, name)
    return best[1] if best else None


def open_serve_server(default_fork):
    """
    The server of a container start: the last run continues at its last full save; no
    run, or any error while loading it, opens a new run (the old folder is kept).
    """
    last = latest_run()
    if last:
        try:
            with open(f"{fs_storage_runs}/{last}/reverie/meta.json") as f:
                fork = json.load(f).get("fork_sim_code") or default_fork
            server = ReverieServer(fork, last)
            server.default_fork = default_fork
            cli.print_info(f"Continuing {last} at step {server.step}")
            return server
        except Exception as e:
            cli.print_error(f"Could not continue {last} ({e}); opening a new town, the old folder stays.")
            _reset_modules()
    server = ReverieServer(default_fork, generate_simulation_name(default_fork))
    server.default_fork = default_fork
    return server


class ReverieServer:
    # Web lock: /simulate runs no step (no Claude call) until Django, after
    # Başlat on the page, calls /start. CLI `run N` ignores it.
    started = False
    # Random per web start (/start); None when unlocked without the web (tests)
    start_id = None
    # The set a new town opens with (the page's "Yeni kasaba" picks it: /status default_base)
    default_fork = DEFAULT_FORK

    def __init__(self, fork_sim_code, sim_code):
        self._load_run(fork_sim_code, sim_code)

        # REVERIE SETTINGS PARAMETERS:
        # <server_sleep> denotes the amount of time that our while loop rests each
        # cycle; this is to not kill our machine.
        self.server_sleep = 0.1

        # HTTP SERVER SETUP
        # Flask app for handling step requests from frontend
        self.flask_app = Flask(__name__)
        self.flask_app.config["JSONIFY_PRETTYPRINT_REGULAR"] = False
        self._setup_flask_routes()

        # Track game object cleanup between steps
        self._game_obj_cleanup = dict()

        # Lock to prevent concurrent step processing (CLI vs HTTP)
        self._step_lock = threading.Lock()

        # Queue of pending movements for frontend to display
        # Each entry is a movements dict from _process_step
        self._pending_movements = []
        self._movements_lock = threading.Lock()

        # Active conversation groups for multi-party conversations
        # Maps group_id -> ConversationGroup
        self.active_conversations: dict[str, ConversationGroup] = {}

    @staticmethod
    def _trim_to_save(sim_folder, meta):
        """On a resume: cut feed.jsonl to the length the save recorded and drop movement
        files of steps after the save (their numbers are >= the saved step)."""
        outside.trim_feed(sim_folder, meta.get("feed_n"))
        folder = f"{sim_folder}/movement"
        try:
            names = os.listdir(folder)
        except OSError:
            return
        for name in names:
            stem, ext = os.path.splitext(name)
            path = os.path.join(folder, name)
            if ext == ".json" and stem.isascii() and stem.isdigit() and os.path.isfile(path) and (
                    int(stem) >= meta["step"]):
                os.remove(path)

    def _load_run(self, fork_sim_code, sim_code):
        """Copy the fork into storage/runs/<sim_code> if new, load its world and personas."""
        # FORKING FROM A PRIOR SIMULATION:
        # <fork_sim_code> indicates the simulation we are forking from.
        # Base templates are in storage/base/, simulation runs go to storage/runs/
        self.fork_sim_code = fork_sim_code

        # Check if fork is a base template or a previous run
        # Base folders drop the "base_" prefix their fork_sim_code carries
        base_name = self.fork_sim_code.removeprefix("base_")
        if os.path.exists(f"{fs_storage_base}/{base_name}"):
            fork_folder = f"{fs_storage_base}/{base_name}"
        else:
            fork_folder = f"{fs_storage_runs}/{self.fork_sim_code}"

        # <sim_code> indicates our current simulation. Runs always go to storage/runs/
        self.sim_code = sim_code
        sim_folder = f"{fs_storage_runs}/{self.sim_code}"
        if not os.path.exists(sim_folder):
            shutil.copytree(fork_folder, sim_folder)

        # Module state of an earlier run (or a failed load) must not leak into this one
        _reset_modules()

        # Emotions persist next to the run so a continued sim keeps its moods
        emotions.DB_PATH = f"{sim_folder}/limbic.db"
        # Voice lines, ledger and audio cache of this run (voice.py)
        voice.VOICE.reset(f"{sim_folder}/voice")

        # Create movement folder for this run (not in base template)
        os.makedirs(f"{sim_folder}/movement", exist_ok=True)

        with open(f"{sim_folder}/reverie/meta.json") as json_file:
            reverie_meta = json.load(json_file)

        # Also stamps the run as the newest one (latest_run orders by this file)
        reverie_meta["fork_sim_code"] = fork_sim_code
        atomic_write_json(f"{sim_folder}/reverie/meta.json", reverie_meta, indent=2)

        # Feed and movement files go back to the saved moment (wallet, events, replay)
        self._trim_to_save(sim_folder, reverie_meta)

        # LOADING REVERIE'S GLOBAL VARIABLES
        # The start datetime of the Reverie:
        # <start_datetime> is the datetime instance for the start datetime of
        # the Reverie instance. Once it is set, this is not really meant to
        # change. It takes a string date in the following example form:
        # "June 25, 2022"
        # e.g., ...strptime(June 25, 2022, "%B %d, %Y")
        self.start_time = datetime.datetime.strptime(
            f"{reverie_meta['start_date']}, 00:00:00", "%B %d, %Y, %H:%M:%S"
        )
        # <curr_time> is the datetime instance that indicates the game's current
        # time. This gets incremented by <sec_per_step> amount everytime the world
        # progresses (that is, everytime curr_env_file is recieved).
        self.curr_time = datetime.datetime.strptime(
            reverie_meta["curr_time"], "%B %d, %Y, %H:%M:%S"
        )
        # <sec_per_step> denotes the number of seconds in game time that each
        # step moves foward.
        self.sec_per_step = reverie_meta["sec_per_step"]

        # <maze> is the main Maze instance. Note that we pass in the maze_name
        # (e.g., "double_studio") to instantiate Maze.
        # e.g., Maze("double_studio")
        self.maze = Maze(reverie_meta["maze_name"])

        # The town's place registry (a maze without places.json: none, nothing of a
        # former town stays); _reset_modules just emptied it
        places.set_active(places.load(f"{maze_assets_loc}/{reverie_meta['maze_name']}"))

        # <step> denotes the number of steps that our game has taken. A step here
        # literally translates to the number of moves our personas made in terms
        # of the number of tiles.
        self.step = reverie_meta["step"]

        # SETTING UP PERSONAS IN REVERIE
        # <personas> is a dictionary that takes the persona's full name as its
        # keys, and the actual persona instance as its values.
        # This dictionary is meant to keep track of all personas who are part of
        # the Reverie instance.
        # e.g., ["Isabella Rodriguez"] = Persona("Isabella Rodriguezs")
        self.personas = dict()
        # <personas_tile> is a dictionary that contains the tile location of
        # the personas (!-> NOT px tile, but the actual tile coordinate).
        # The tile take the form of a set, (row, col).
        # e.g., ["Isabella Rodriguez"] = (58, 39)
        self.personas_tile = dict()

        # # <persona_convo_match> is a dictionary that describes which of the two
        # # personas are talking to each other. It takes a key of a persona's full
        # # name, and value of another persona's full name who is talking to the
        # # original persona.
        # # e.g., dict["Isabella Rodriguez"] = ["Maria Lopez"]
        # self.persona_convo_match = dict()
        # # <persona_convo> contains the actual content of the conversations. It
        # # takes as keys, a pair of persona names, and val of a string convo.
        # # Note that the key pairs are *ordered alphabetically*.
        # # e.g., dict[("Adam Abraham", "Zane Xu")] = "Adam: baba \n Zane:..."
        # self.persona_convo = dict()

        # Loading in all personas.
        # Try to get positions from meta (new way) or fall back to environment file (old way)
        persona_tiles = reverie_meta.get("persona_tiles")
        if not persona_tiles:
            # Fallback: load from environment file (for old simulations)
            init_env_file = f"{sim_folder}/environment/{str(self.step)}.json"
            if os.path.exists(init_env_file):
                init_env = json.load(open(init_env_file))
                persona_tiles = {
                    name: [init_env[name]["x"], init_env[name]["y"]]
                    for name in reverie_meta["persona_names"]
                }
            else:
                # Last resort: find most recent environment file
                env_dir = f"{sim_folder}/environment"
                env_files = [f for f in os.listdir(env_dir) if f.endswith(".json")]
                if env_files:
                    latest = max(env_files, key=lambda f: int(f.replace(".json", "")))
                    init_env = json.load(open(f"{env_dir}/{latest}"))
                    persona_tiles = {
                        name: [init_env[name]["x"], init_env[name]["y"]]
                        for name in reverie_meta["persona_names"]
                    }
                else:
                    raise FileNotFoundError(
                        f"No persona position data found for {self.sim_code}"
                    )

        for persona_name in reverie_meta["persona_names"]:
            persona_folder = f"{sim_folder}/personas/{persona_name}"
            p_x, p_y = persona_tiles[persona_name]
            curr_persona = Persona(persona_name, persona_folder)

            self.personas[persona_name] = curr_persona
            self.personas_tile[persona_name] = (p_x, p_y)
            for place in curr_persona.scratch.job.get("owns", []):
                money.OWNERS[place] = persona_name
            self.maze.tiles[p_y][p_x]["events"].add(
                curr_persona.scratch.get_curr_event_and_desc()
            )
            self.__dict__.setdefault("_event_tiles", {})[persona_name] = (p_x, p_y)

        # Tills: the counters (registry service 'counter') their owners keep
        registry = places.active()
        money.set_tills({
            place: persona_name
            for persona_name, persona in self.personas.items()
            for place in persona.scratch.job.get("owns", [])
            if registry.service(place) == "counter"
        })

        # Money state that lives outside the personas (cleared by _reset_modules)
        if os.path.exists(f"{sim_folder}/reverie/world.json") and not persist.load_world(
            sim_folder, money, people={n: p.scratch for n, p in self.personas.items()}
        ):
            raise ValueError(f"unreadable world.json in {self.sim_code}")

        self._warm_sessions()

        # SIGNALING THE FRONTEND SERVER:
        # curr_sim_code.json contains the current simulation code, and
        # curr_step.json contains the current step of the simulation. These are
        # used to communicate the code and step information to the frontend.
        # Note that step file is removed as soon as the frontend opens up the
        # simulation.
        curr_sim_code = dict()
        curr_sim_code["sim_code"] = self.sim_code
        with open(f"{fs_temp_storage}/curr_sim_code.json", "w") as outfile:
            outfile.write(json.dumps(curr_sim_code, indent=2))

        curr_step = dict()
        curr_step["step"] = self.step
        with open(f"{fs_temp_storage}/curr_step.json", "w") as outfile:
            outfile.write(json.dumps(curr_step, indent=2))

    def _base_key(self, fork=None):
        """START_BASES key of this run's fork (or of `fork`), None for a fork outside the list."""
        fork = (fork or self.fork_sim_code).removeprefix("base_")
        for key, base in START_BASES.items():
            if base.removeprefix("base_") == fork:
                return key
        return None

    def _switch_base(self, fork_sim_code, save_old=False):
        """
        Replace the run with a new run of another base (save_old: the old town is saved
        first). Caller holds _step_lock. Runs on the model loop's thread: a call still out is
        cancelled there before the module state is reset, so its answer never writes the old
        run's feelings or money into the new run.
        """
        _on_loop(lambda: self._switch_base_on_loop(fork_sim_code, save_old))

    def _switch_base_on_loop(self, fork_sim_code, save_old):
        if save_old:
            try:
                self._save_unlocked()  # the old town is kept whole
            except Exception as e:
                cli.print_error(f"Save before the new town failed: {e}")
        self._drop_thinking()
        _reset_modules()
        self.__dict__.pop("_event_tiles", None)
        with self._movements_lock:
            self._pending_movements = []
        self._game_obj_cleanup = dict()
        self.active_conversations = {}
        self._load_run(fork_sim_code, generate_simulation_name(fork_sim_code))
        cli.print_info(f"Resident set switched: {self.sim_code}")

    def _warm_sessions(self):
        """
        Send every persona's initial prompt now (avoids delays later). Skipped in
        SERVE mode: it is a Claude call per persona at every container start,
        before anyone pressed Başlat; the first step initializes
        each session lazily instead.
        """
        if SERVE:
            return
        from persona.prompt_template.claude_structure import (
            initialize_all_personas_sync,
        )

        initialize_all_personas_sync(self.personas)

    def _setup_flask_routes(self):
        """Set up Flask HTTP endpoints for frontend communication."""

        @self.flask_app.route("/movements", methods=["GET"])
        def handle_movements():
            """
            Return pending movements for frontend to animate.
            Frontend polls this endpoint to get movement data.
            Backend (CLI) drives the simulation and queues movements here.
            """
            with self._movements_lock:
                if self._pending_movements:
                    # Return oldest pending movement
                    movement = self._pending_movements.pop(0)
                    # queued: what is left, so the page's count stays live during a batch
                    return jsonify({**movement, "queued": len(self._pending_movements)})
                else:
                    # No pending movements
                    return jsonify({"empty": True, "step": self.step})

        @self.flask_app.route("/status", methods=["GET"])
        def handle_status():
            """Return current simulation status."""
            # A reloaded page spawns sprites here. Steps still queued are
            # animated next, so start from the oldest one, not the newest tile.
            with self._movements_lock:
                pending = self._pending_movements[0] if self._pending_movements else None
                queued = len(self._pending_movements)
            made = (pending or {}).get("meta", {}).get("made_at")
            thinking = dict(getattr(self, "_thinking", None) or {})
            if pending:
                tiles = {n: list(p["movement"]) for n, p in pending["persona"].items()}
            else:
                tiles = {n: list(t) for n, t in self.personas_tile.items()}
            return jsonify(
                {
                    "sim_code": self.sim_code,
                    "step": self.step,
                    "curr_time": self.curr_time.strftime("%B %d, %Y, %H:%M:%S"),
                    "personas": list(self.personas.keys()),
                    "personas_tile": tiles,
                    "started": self.started,
                    "spent_usd": round(spent_usd(), 4),
                    "budget_usd": claude_structure.BUDGET_USD,
                    "budget_max_usd": budget_max_usd(),
                    "base": self._base_key(),
                    "default_base": self._base_key(self.default_fork),
                    "llm": claude_structure.llm_stats(),
                    "voice": voice.VOICE.status(),
                    # Steps made and not yet taken by the page, how long the oldest has waited,
                    # and who is waiting for the model (steps since asked)
                    "buffer": {
                        "queued": queued,
                        "oldest_s": round(time.time() - made, 1) if made else 0,
                        "thinking": {n: self.step - at for n, (_, _, at) in sorted(thinking.items())},
                    },
                }
            )

        def _conflict(message):
            return jsonify({"status": "conflict", "message": message}), 409

        def _bad_budget():
            high = budget_max_usd()
            return jsonify(
                {
                    "error": f"budget_usd must be a number {BUDGET_MIN_USD}..{high:g}",
                    "message": f"Harcama limiti {BUDGET_MIN_USD}–{high:g} $ arası bir sayı olmalı.",
                }
            ), 400

        def _from_loopback():
            return request.remote_addr in ("127.0.0.1", "::1")

        def _start_ok():
            """Started, and the caller carries the current web start's id."""
            if not self.started:
                return False
            if self.start_id is None:
                return True
            sent = request.headers.get(START_ID_HEADER, "")
            return hmac.compare_digest(sent.encode(), self.start_id.encode())

        def _locked():
            return jsonify(
                {
                    "status": "locked",
                    "current_step": self.step,
                    "queued_movements": len(self._pending_movements),
                }
            ), 403

        @self.flask_app.route("/start", methods=["POST"])
        def handle_start():
            """
            Unlock /simulate. Only Django (same host) may call this.
            Body (all optional): {"base": key of START_BASES, "budget_usd": number, "fresh": bool,
            "llm": {provider, model, base_url, local_model, ctx, concurrency,
            profiles: [{name, kind, model, base_url, ctx, concurrency, key_env}],
            assignments: {resident: profile name}}}.
            """
            if not _from_loopback():
                return jsonify({"error": "forbidden"}), 403
            data = request.get_json(silent=True)
            if not isinstance(data, dict):
                data = {}
            base = data.get("base")
            if base is not None and (type(base) is not str or base not in START_BASES):
                return jsonify(
                    {"error": f"base must be one of {sorted(START_BASES)}", "message": "Geçersiz sakin seti."}
                ), 400
            budget = data.get("budget_usd")
            if budget is not None and not valid_budget(budget):
                return _bad_budget()
            fresh = data.get("fresh", False)
            if type(fresh) is not bool:
                return jsonify({"error": "fresh must be true or false", "message": "Geçersiz istek."}), 400
            llm, bad_llm = check_llm(data["llm"]) if "llm" in data else ({}, None)
            if bad_llm:
                return jsonify({"error": "invalid llm settings", "message": bad_llm}), 400
            # Provider or Claude model: open sessions keep the model they were opened with, so
            # they are closed (the next step reopens them from the persistent memory, as after a
            # timeout). Not while the town runs, and not while a step is in flight.
            if "profiles" in llm or "assignments" in llm:
                merged = {**claude_structure.llm_settings(), **llm}
                absent = claude_structure.missing_keys(merged["profiles"], merged["assignments"])
                if absent:
                    return jsonify({"error": "missing key variable", "message": (
                        f"{', '.join(absent)} ortam değişkeni konteynerde tanımlı değil: "
                        "docker-compose.yml'e ekle, .env'e anahtarı yaz ve yeniden başlat.")}), 400
            new_sessions = bool(llm) and llm_change_needs_new_session(llm)
            if new_sessions and self.started:
                return _conflict("Sağlayıcıyı ya da Claude modelini değiştirmek için önce durdur.")
            base_changes = fresh or (base is not None and base != self._base_key())
            need_lock = new_sessions or base_changes
            if need_lock and not self._step_lock.acquire(blocking=False):
                return _conflict("Bir adım sürüyor; biraz sonra tekrar dene.")

            # A page loaded while the town runs joins it (main_script joinRunning, body {}): it
            # changes nothing, so it waits on nothing (the local probe queued behind the residents'
            # calls kept the page on Başlat ~10 s) and lifts no outage
            joining = self.started and not data

            def _apply():
                before = claude_structure.llm_saved()
                if llm:
                    claude_structure.set_llm(**llm)

                def _undo_llm():
                    if llm:
                        claude_structure.set_llm(**before)

                # A local model must answer before a run starts (a blocking HTTP call: no
                # step lock is held, the event loop is not involved)
                notice = None
                if claude_structure.PROVIDER == "openai" and not joining:
                    asked = claude_structure.LLM_MODEL
                    ok, message = claude_structure.llm_probe()
                    if claude_structure.LLM_MODEL != asked:
                        notice = (f"Seçili model ({asked}) sunucuda yüklü değil; sunucudaki "
                                  f"{claude_structure.LLM_MODEL} kullanılıyor.")
                    if not ok:
                        return jsonify(
                            {
                                "status": "llm_unreachable",
                                "message": message or "Yerel modele ulaşılamadı; sunucuyu açıp tekrar dene.",
                            }
                        ), 503

                # Başlat lifts an outage pause: Claude's (no probe) or a local one whose probe just passed
                if not joining:
                    claude_structure.llm_clear_outage()

                reload = False
                if fresh or (base is not None and base != self._base_key()):
                    # An untouched run is replaced freely; a stepped one only on
                    # purpose (fresh): its memory and money stay in the old folder.
                    # (the step lock is held by the caller)
                    if self.started:
                        _undo_llm()
                        return _conflict("Simülasyon çalışıyor; sakin setini değiştirmek için önce durdur.")
                    if self.step != 0 and not fresh:
                        _undo_llm()
                        return _conflict(
                            "Bu koşu ilerledi. Yeni sakin seti için 'Yeni kasaba'yı seç ya da "
                            "sunucuyu yeniden başlat."
                        )
                    self._switch_base(START_BASES[base] if base is not None else self.fork_sim_code,
                                      save_old=self.step != 0)
                    reload = True

                if budget is not None:
                    claude_structure.set_budget_usd(budget)
                if new_sessions:
                    claude_structure.drop_sessions()  # the next call opens one on the new model
                # A second tab joins the running start
                if not (self.started and self.start_id):
                    self.start_id = secrets.token_urlsafe(24)
                self.started = True
                answer = {"status": "ok", "started": True, "start_id": self.start_id, "reload": reload}
                if notice:
                    answer.update(notice=notice, local_model=claude_structure.LLM_MODEL)
                return jsonify(answer)
            try:
                return _apply()
            finally:
                if need_lock:
                    self._step_lock.release()

        @self.flask_app.route("/budget", methods=["POST"])
        def handle_budget():
            """Change the spend limit of the running start: {"budget_usd": number}."""
            if not _from_loopback():
                return jsonify({"error": "forbidden"}), 403
            if not _start_ok():
                return _locked()
            data = request.get_json(silent=True)
            budget = data.get("budget_usd") if isinstance(data, dict) else None
            if not valid_budget(budget):
                return _bad_budget()
            claude_structure.set_budget_usd(budget)
            return jsonify(
                {"status": "ok", "budget_usd": claude_structure.BUDGET_USD, "spent_usd": round(spent_usd(), 4)}
            )

        @self.flask_app.route("/stop", methods=["POST"])
        def handle_stop():
            """Lock /simulate again; a running batch finishes."""
            if not _from_loopback():
                return jsonify({"error": "forbidden"}), 403
            if not _start_ok():
                return _locked()
            self.started = False
            self.start_id = None
            if self.__dict__.get("_bagis"):
                self._bagis.stop()
            # A batch still running saves itself when it ends (SERVE) or at the next hour.
            # Calls still out keep going (their answer lands after Başlat); the save runs on
            # the loop's thread, so an answer never lands halfway through it.
            if self._step_lock.acquire(blocking=False):
                try:
                    _on_loop(self._save_unlocked)
                except Exception as e:
                    cli.print_error(f"Save on stop failed: {e}")
                finally:
                    self._step_lock.release()
            return jsonify({"status": "ok", "started": False})

        @self.flask_app.route("/outside", methods=["POST"])
        def handle_outside():
            """An owner action: {type, name?, text?, ...}. Applied under the step lock."""
            if not _from_loopback():
                return jsonify({"error": "forbidden"}), 403
            if not _start_ok():
                return _locked()
            desk = self._get_desk()
            ok, message = reply = desk.submit(request.get_json(silent=True))
            if not ok:
                return jsonify({"error": message, "message": message}), reply.status
            # Free now: apply at once; else the next step start applies it
            if self._step_lock.acquire(blocking=False):
                try:
                    _on_loop(lambda: self._apply_owner(desk))
                finally:
                    self._step_lock.release()
            return jsonify({"status": "queued", "message": message,
                            **getattr(reply, "extra", {})})

        @self.flask_app.route("/feed", methods=["GET"])
        def handle_feed():
            """The town feed after item N, with the owner's state for the panel."""
            if not _from_loopback():
                return jsonify({"error": "forbidden"}), 403
            desk = self._get_desk()
            try:
                after = int(request.args.get("after", 0))
            except ValueError:
                return jsonify({"error": "after must be an integer"}), 400
            sectors = places.active().sectors
            return jsonify(
                {
                    "run": self.sim_code,
                    "items": desk.feed_after(after),
                    "last": desk.last,
                    "visitor": desk.visitor,
                    "events": desk.public_events(),
                    "world": desk.public_world(),
                    "places": sorted(sectors),
                    # only a shop with someone to pay in this run takes an order (else "sahibi yok")
                    "shops": sorted(n for n, v in sectors.items() if v.get("shop") and outside.till_owner(n)),
                    "stats": claude_structure.llm_stats(),
                }
            )

        @self.flask_app.route("/diary", methods=["GET"])
        def handle_diary():
            """A resident's diary, newest entry first: ?name=<resident>&limit=<n>."""
            if not _from_loopback():
                return jsonify({"error": "forbidden"}), 403
            name = request.args.get("name", "")
            persona = self.personas.get(name)
            if persona is None:
                return jsonify({"error": "unknown resident", "message": "Böyle bir sakin yok."}), 404
            entries = list(getattr(persona, "diary_entries", []))[::-1]
            if "limit" in request.args:
                raw = request.args["limit"]
                if not raw.isascii() or not raw.isdigit() or int(raw) < 1:
                    return jsonify(
                        {"error": "limit must be a positive integer", "message": "Geçersiz sayı."}
                    ), 400
                entries = entries[: int(raw)]
            return jsonify({"name": name, "entries": entries})

        # ---- voice: audio of a registered line, the account's voices, the page's choices
        @self.flask_app.route("/voice", methods=["POST"])
        def handle_voice():
            """Audio for {name, line}; the text comes from the server's own record of the step."""
            if not _start_ok():
                return _locked()
            data = request.get_json(silent=True)
            data = data if isinstance(data, dict) else {}
            status, body = voice.VOICE.audio(data.get("name"), data.get("line"))
            if status == 200:
                return Response(body, mimetype="audio/mpeg", headers={"Cache-Control": "no-store"})
            return jsonify(body), status

        @self.flask_app.route("/voice/voices", methods=["GET"])
        def handle_voice_voices():
            if not _from_loopback():
                return jsonify({"error": "forbidden"}), 403
            return jsonify({"voices": voice.VOICE.voices(),
                            "defaults": voice.VOICE.defaults(list(self.personas)), "status": voice.VOICE.status()})

        @self.flask_app.route("/voice/settings", methods=["POST"])
        def handle_voice_settings():
            """{budget_chars?, voices?: {resident: voice id}}: the page's choices for this run."""
            if not _from_loopback():
                return jsonify({"error": "forbidden"}), 403
            data = request.get_json(silent=True)
            data = data if isinstance(data, dict) else {}
            bad = voice.VOICE.configure(data.get("budget_chars"), data.get("voices"))
            if bad:
                return jsonify({"error": "bad settings", "message": bad}), 400
            return jsonify(voice.VOICE.status())

        # ---- bagis: live stream bridge (bagis.py); a paid event or a chat vote is an owner action in town
        @self.flask_app.route("/bagis", methods=["GET", "POST"])
        def handle_bagis():
            """GET: state, tier and command tables. POST {platform, video | kanal, acik}: point a reader at a
            YouTube video or a Twitch channel, open or close it. POST {soylenti?, sor?}: the owner's switches for
            viewer text (booleans; a body with only these leaves the readers alone)."""
            if not _from_loopback():
                return jsonify({"error": "forbidden"}), 403
            if not _start_ok():
                return _locked()
            bridge = self._get_bagis()
            if request.method == "POST":
                data = request.get_json(silent=True)
                data = data if isinstance(data, dict) else {}
                switches = {k: data[k] for k in ("soylenti", "sor") if k in data}
                if any(not isinstance(v, bool) for v in switches.values()):
                    return jsonify({"error": "bad switch", "message": "Söylenti ve !sor açık ya da kapalı olmalı."}), 400
                if switches and not set(data) & {"platform", "video", "kanal", "acik"}:
                    bridge.ayarla(**switches)
                    return jsonify(bridge.state())
                platform = data.get("platform", "youtube")  # everything is checked before anything changes
                if platform not in LIVE_READERS:
                    return jsonify({"error": "bad platform", "message": "Bu platform bağlanamıyor."}), 400
                field, parse, problem = LIVE_READERS[platform]
                reader = bridge.readers[platform]
                given = data.get(field)
                target = parse(given) if given not in (None, "") else getattr(reader, field)
                if target is None:
                    return jsonify({"error": "bad " + field, "message": problem}), 400
                bridge.ayarla(**switches)
                if data.get("acik") is True:
                    reader.start(target)
                else:
                    reader.stop()
                    setattr(reader, field, target)
            return jsonify(bridge.state())

        @self.flask_app.route("/bagis/deneme", methods=["POST"])
        def handle_bagis_trial():
            """A test event through the same path as a real one: {ad, tutar, para, mesaj, platform?, tur?}."""
            if not _from_loopback():
                return jsonify({"error": "forbidden"}), 403
            if not _start_ok():
                return _locked()
            data = request.get_json(silent=True)
            data = data if isinstance(data, dict) else {}
            ad, tutar, para, mesaj = data.get("ad"), data.get("tutar"), data.get("para"), data.get("mesaj", "")
            platform, tur = data.get("platform", "youtube"), data.get("tur", "bagis")
            problem = None
            if platform not in bagis.PLATFORMS:
                problem = "Platform youtube, twitch, kick ya da tiktok olmalı."
            elif tur not in bagis.TURLER:
                problem = "Tür sohbet, bagis, abone ya da hediye olmalı."
            elif not isinstance(ad, str) or not 1 <= len(ad.strip()) <= bagis.NAME_MAX:
                problem = f"Ad 1-{bagis.NAME_MAX} karakter olmalı."
            elif tur != "sohbet" and (type(tutar) not in (int, float) or not math.isfinite(tutar)
                                      or not 0 < tutar <= bagis.TUTAR_MAX):
                problem = f"Tutar 0 ile {bagis.TUTAR_MAX:,} arasında bir sayı olmalı.".replace(",", ".")
            elif tur != "sohbet" and (not isinstance(para, str) or not re.fullmatch(r"[A-Za-z]{3}", para)):
                problem = "Para birimi 3 harf olmalı (TRY, USD, EUR, GBP)."
            elif not isinstance(mesaj, str) or len(mesaj) > bagis.MSG_MAX:
                problem = f"Mesaj en çok {bagis.MSG_MAX} karakter olmalı."
            if problem:
                return jsonify({"ok": False, "message": problem, "kademe": ""}), 400
            bridge = self._get_bagis()
            if tur == "sohbet":
                komut, message = bridge.chat(platform, ad.strip(), mesaj, ad)
                return jsonify({"ok": bool(komut), "message": message, "kademe": komut})
            micros = int(tutar * 1_000_000)
            kademe, queued = bridge.olay({"platform": platform, "tur": tur, "ad": ad, "mesaj": mesaj,
                                          "tutar_tl": bagis.to_tl(micros, para)})
            message = (f"Olay sıraya alındı ({kademe}); köy etkisi {bagis.EFFECT_GAP_S} saniyede bir işlenir."
                       if queued else f"İşlendi ({kademe}).")
            return jsonify({"ok": True, "message": message, "kademe": kademe})

        # ---- secrets: named keys typed on the Ayarlar page. A value never comes back.
        @self.flask_app.route("/secrets", methods=["GET", "POST", "DELETE"])
        def handle_secrets():
            if not _from_loopback():
                return jsonify({"error": "forbidden"}), 403
            if request.method == "GET":
                return jsonify({"keys": secrets_store.status()})
            data = request.get_json(silent=True)
            data = data if isinstance(data, dict) else {}
            if request.method == "DELETE":
                if not secrets_store.delete(data.get("name")):
                    return jsonify({"error": "unknown key", "message": "Böyle bir anahtar kayıtlı değil."}), 404
            else:
                bad = secrets_store.put(data.get("name"), data.get("value"))
                if bad:
                    return jsonify({"error": "bad key", "message": bad}), 400
            return jsonify({"keys": secrets_store.status()})

        @self.flask_app.route("/save", methods=["POST"])
        def handle_save():
            """Save simulation state."""
            if not _start_ok():
                return _locked()
            self.save()
            return jsonify({"status": "saved", "step": self.step})

        @self.flask_app.route("/simulate", methods=["POST"])
        def handle_simulate():
            """
            Run simulation steps on demand from frontend.
            Request body: {"steps": N} where N is number of steps to simulate.
            Returns immediately after queueing the steps.
            """
            if not _start_ok():
                return _locked()

            data = request.get_json(silent=True)
            num_steps = data.get("steps", 1) if isinstance(data, dict) else None
            # bool is an int subclass: True must not mean one step
            if type(num_steps) is not int or not 1 <= num_steps <= 10:
                return jsonify({"error": "steps must be an integer 1..10"}), 400

            if over_budget():
                return jsonify(
                    {
                        "status": "budget",
                        "message": f"Budget reached: ${spent_usd():.2f} spent",
                        "current_step": self.step,
                        "queued_movements": len(self._pending_movements),
                    }
                )

            # Check if a step is already in progress (non-blocking)
            if not self._step_lock.acquire(blocking=False):
                # Step already running - return current state without running more
                return jsonify(
                    {
                        "status": "busy",
                        "message": "Step already in progress",
                        "current_step": self.step,
                        "queued_movements": len(self._pending_movements),
                    }
                )

            steps_run = 0
            skipped = None
            try:
                # Build environment data from current state
                environment = {}
                for persona_name in self.personas:
                    tile = self.personas_tile[persona_name]
                    environment[persona_name] = {"x": tile[0], "y": tile[1]}

                # Run the steps (movements get queued automatically)
                for i in range(num_steps):
                    # Budget can be crossed mid-batch; stop instead of running
                    # steps in which every persona move fails.
                    if over_budget():
                        return jsonify(
                            {
                                "status": "budget",
                                "message": f"Budget reached: ${spent_usd():.2f} spent",
                                "steps_run": steps_run,
                                "current_step": self.step,
                                "queued_movements": len(self._pending_movements),
                            }
                        )
                    # The model went away: wait for it, never burn steps on failures
                    # (Claude has no free probe: it stays paused until Başlat or a good call)
                    if claude_structure.llm_down() and (
                        claude_structure.PROVIDER != "openai" or not self._model_back()
                    ):
                        local = claude_structure.PROVIDER == "openai"
                        if not local:
                            # No free probe for Claude: the pause is a stop. The page shows
                            # Başlat again and one press (/start) lifts it and runs on.
                            self.started = False
                            self.start_id = None
                        return jsonify(
                            {
                                "status": "llm_down",
                                "message": "Yerel model yanıt vermiyor; açılınca simülasyon devam eder."
                                if local else
                                "Model cevap vermiyor (API anahtarı ya da bağlantı). "
                                "Düzeltip Başlat'a bas.",
                                "stopped": not local,
                                "steps_run": steps_run,
                                "current_step": self.step,
                                "queued_movements": len(self._pending_movements),
                            }
                        )
                    # Print step header like CLI does
                    cli.print_step_start(self.step, self.curr_time)
                    moved = self._process_step_unlocked({"environment": environment})
                    steps_run += 1
                    # A night skipped in this batch (two around midnight: one span)
                    meta = moved.get("meta") if isinstance(moved, dict) else None
                    skip = meta.get("skipped_night") if isinstance(meta, dict) else None
                    if skip:
                        skipped = {"from": (skipped or skip)["from"], "to": skip["to"]}
                    # Update environment for next step
                    for persona_name in self.personas:
                        tile = self.personas_tile[persona_name]
                        environment[persona_name] = {"x": tile[0], "y": tile[1]}

                reply = {
                    "status": "ok",
                    "steps_run": steps_run,
                    "current_step": self.step,
                    "queued_movements": len(self._pending_movements),
                    # the newest wait: the steps the page holds are older than this batch
                    "model_wait": self._model_wait(),
                }
                if skipped:
                    reply["skipped_night"] = skipped
                return jsonify(reply)
            finally:
                try:
                    if SERVE and steps_run:
                        _on_loop(self._save_unlocked)
                except Exception as e:
                    cli.print_error(f"Autosave failed: {e}")
                finally:
                    self._step_lock.release()

        @self.flask_app.route("/saves", methods=["GET"])
        def handle_list_saves():
            """List available save files."""
            saves = []
            runs_dir = fs_storage
            if os.path.exists(runs_dir):
                for sim_name in os.listdir(runs_dir):
                    meta_path = f"{runs_dir}/{sim_name}/reverie/meta.json"
                    if os.path.exists(meta_path):
                        try:
                            with open(meta_path) as f:
                                meta = json.load(f)
                            saves.append(
                                {
                                    "sim_code": sim_name,
                                    "step": meta.get("step", 0),
                                    "curr_time": meta.get("curr_time", ""),
                                    "personas": meta.get("persona_names", []),
                                }
                            )
                        except (OSError, json.JSONDecodeError, KeyError):
                            pass
            return jsonify({"saves": saves})

    @staticmethod
    def _model_back():
        """Probe a down local model up to LLM_PROBE_TRIES times; True (counters reset)
        once it answers."""
        for attempt in range(LLM_PROBE_TRIES):
            if attempt:
                time.sleep(LLM_PROBE_WAIT)
            if claude_structure.llm_probe()[0]:
                claude_structure.llm_reset()
                return True
        return False

    def _get_desk(self):
        """The owner's desk of the current run (a new one after a resident-set switch)."""
        run_dir = f"{fs_storage_runs}/{self.sim_code}"
        with _DESK_LOCK:  # the first /feed and /outside may arrive together
            desk = self.__dict__.get("_desk")
            if desk is None or desk.run_dir != run_dir:
                desk = self._desk = outside.Desk(run_dir, self)
            return desk

    def _get_bagis(self):
        """The donation bridge (one per server; it reads the current run's desk each time)."""
        with _DESK_LOCK:
            if self.__dict__.get("_bagis") is None:
                self._bagis = bagis.Bridge(self._get_desk, self._flush_owner)
            return self._bagis

    def _flush_owner(self, desk):
        """Apply the owner's queued commands now when no step runs; else the next step start does."""
        if self._step_lock.acquire(blocking=False):
            try:
                _on_loop(lambda: self._apply_owner(desk))
            finally:
                self._step_lock.release()

    def _take_player_reply(self, name):
        persona = self.personas[name]
        reply, persona.scratch.player_reply = persona.scratch.player_reply, None
        if reply and getattr(self, "sim_code", None):
            self._get_desk().feed_add({"type": "reply", "name": name, "text": reply,
                                       "channel": getattr(persona.scratch, "player_reply_channel",
                                                          None) or visitor.VOICE})
        return reply

    def _process_step(self, data):
        """
        Process one simulation step. This is the core logic extracted from
        start_server() but designed for HTTP request/response instead of
        file-based polling.

        Args:
            data: dict with 'step', 'sim_code', 'environment' keys
                  environment contains persona positions: {name: {x, y, maze}}

        Returns:
            dict with 'persona' movements and 'meta' information

        Thread-safe: Uses _step_lock to prevent concurrent processing.
        """
        if over_budget():
            if not getattr(self, "_budget_warned", False):
                self._budget_warned = True
                cli.print_warning(
                    f"Budget reached: ${spent_usd():.2f} spent. Raise "
                    "CLAUDEVILLE_BUDGET_USD and restart to continue."
                )
            return {"persona": {}, "meta": {"budget_exceeded": True}}
        with self._step_lock:
            return self._process_step_unlocked(data)

    def _process_step_unlocked(self, data):
        """Internal step processing (must hold _step_lock). The step runs on the model event
        loop's thread: the residents' calls (which may outlive the step, see _thinking) and the
        step's own writes to the world never run at the same time (one writer)."""
        return _run_async(self._step(data))

    async def _step(self, data):
        # Note: We ignore data["step"] - the backend is authoritative.
        # This allows CLI "run" commands to work alongside frontend requests.
        environment = data.get("environment", {})

        # Owner commands that came in while the last step ran. A resident they carried stands
        # on the new tile: the caller's environment was built before it.
        if getattr(self, "sim_code", None):
            before = dict(self.personas_tile)
            self._apply_owner(self._get_desk())
            for name, tile in self.personas_tile.items():
                if name in environment and tuple(tile) != tuple(before.get(name) or ()):
                    environment[name] = {"x": tile[0], "y": tile[1]}

        # Clean up game object events from previous cycle
        for key, val in self._game_obj_cleanup.items():
            self.maze.turn_event_from_tile_idle(key, val)
        self._game_obj_cleanup = dict()

        # Update persona positions in backend to match frontend
        # Where each persona's event was put: personas_tile already holds last
        # step's next tile, so the tile the event stood on was never cleared and
        # old actions stayed on every tile of every walk (run 15: Maria saw Klaus
        # "üzerini değiştiriyor" two hours after he did, while he wrote).
        event_tiles = self.__dict__.setdefault("_event_tiles", {})
        for persona_name, persona in self.personas.items():
            curr_tile = self.personas_tile[persona_name]
            new_tile = (
                environment[persona_name]["x"],
                environment[persona_name]["y"],
            )

            # Move persona on backend tile map
            self.personas_tile[persona_name] = new_tile
            for tile in dict.fromkeys(
                tuple(t) for t in (event_tiles.get(persona_name), curr_tile, new_tile) if t
            ):
                self.maze.remove_subject_events_from_tile(persona.name, tile)
            self.maze.add_event_from_tile(
                persona.scratch.get_curr_event_and_desc(), new_tile
            )
            event_tiles[persona_name] = new_tile

            # If persona reached destination, activate object action
            if not persona.scratch.planned_path:
                self._game_obj_cleanup[
                    persona.scratch.get_curr_obj_event_and_desc()
                ] = new_tile
                self.maze.add_event_from_tile(
                    persona.scratch.get_curr_obj_event_and_desc(), new_tile
                )
                blank = (
                    persona.scratch.get_curr_obj_event_and_desc()[0],
                    None,
                    None,
                    None,
                )
                self.maze.remove_event_from_tile(blank, new_tile)

        # Everyone asleep in the night: one step to just before the first wake-up
        wake = self._night_skip_to()
        if wake:
            return self._skip_night(wake)

        # Run cognitive pipeline for all personas
        movements = {"persona": {}, "meta": {}}

        # SEQUENTIAL INITIATIVE SYSTEM
        # For new encounters (two personas seeing each other for first time),
        # we run them sequentially to avoid both greeting simultaneously.
        # Initiative is determined by: alphabetical order, flipped on odd steps.
        thinking = self.__dict__.setdefault("_thinking", {})
        new_encounter_pairs = [
            pair for pair in self._detect_new_encounters() if not set(pair) & set(thinking)
        ]
        self._give_the_floor()
        wait = self._step_wait()
        asked = []  # [names, task] started this step, in start order

        def ask(names, coro):
            task = asyncio.ensure_future(coro)
            for name in names:
                thinking[name] = (task, self.personas_tile[name], self.step)
            asked.append((names, task))
            return task

        if new_encounter_pairs:
            names = list(dict.fromkeys(n for pair in new_encounter_pairs for n in pair))
            await asyncio.wait({ask(names, self._run_sequential_encounters(new_encounter_pairs))},
                               timeout=wait)

        async def run_persona_move(name, persona):
            """Run a single persona's move asynchronously."""
            (
                next_tile,
                pronunciatio,
                description,
                had_llm_call,
            ) = await persona.move(
                self.maze,
                self.personas,
                self.personas_tile,
                self.personas_tile[name],
                self.curr_time,
            )
            return [(
                name,
                next_tile,
                pronunciatio,
                description,
                persona.scratch.chat,
                had_llm_call,
            )]

        # Residents with a visitor's line waiting start first (the model slots are
        # granted in start order; the parallelism is unchanged)
        remaining_names = sorted(
            (name for name in self.personas if name not in thinking),
            key=lambda n: not getattr(self.personas[n].scratch, "player_inbox", None),
        )
        new_tasks = [ask([name], run_persona_move(name, self.personas[name]))
                     for name in remaining_names]
        if new_tasks:
            await asyncio.wait(new_tasks, timeout=wait)
        late = {task for task, _, at in thinking.values() if self.step - at >= THINK_LAG_STEPS}
        if late and wait is not None:
            await asyncio.wait(late, timeout=LAG_HOLD_MAX_S, return_when=asyncio.FIRST_COMPLETED)
        elif thinking and wait is not None:
            await asyncio.sleep(0.005)  # answers that came between steps settle now

        # Track if any persona had an LLM call (new action)
        any_llm_call = False
        active_personas = []  # Track which personas made LLM decisions
        for name in sorted(thinking, key=lambda n: (thinking[n][2], n)):
            task, asked_tile, _ = thinking[name]
            if not task.done():
                movements["persona"][name] = self._thinking_entry(name)
                continue
            del thinking[name]
            try:
                results = task.result()
            except BaseException as e:  # BudgetExceeded is one; gather used to return them all
                if isinstance(e, asyncio.CancelledError):
                    raise
                cli.print_error(f"Persona move failed: {e}")
                traceback.print_exception(type(e), e, e.__traceback__)
                results = []
            result = next((r for r in results if isinstance(r, tuple) and r[0] == name), None)
            if result is None:
                # Failed (already logged). The frontend expects an entry for every persona,
                # so a failed move keeps the persona in place.
                for r in results:
                    if isinstance(r, Exception):
                        cli.print_error(f"Sequential encounter failed: {r}")
                persona = self.personas[name]
                result = (
                    name,
                    self.personas_tile[name],
                    persona.scratch.act_pronunciatio or "💭",
                    persona.scratch.act_description or turkce.idle_text(name),
                    persona.scratch.chat,
                    False,
                )
            name, next_tile, pronunciatio, description, chat, had_llm_call = result
            if tuple(self.personas_tile[name]) != tuple(asked_tile):
                # Carried elsewhere by the owner while thinking: the answer's step was
                # from the old tile, so they stand where they were put and walk from there
                next_tile = self.personas_tile[name]
                self.personas[name].scratch.planned_path = []
                self.personas[name].scratch.act_path_set = False
            movements["persona"][name] = self._move_entry(
                name, next_tile, pronunciatio, description, chat, had_llm_call)
            # Update backend position state with new tile
            self.personas_tile[name] = next_tile
            if had_llm_call:
                any_llm_call = True
                active_personas.append(name)

        # CONVERSATION SYNCHRONIZATION
        # After all personas have moved in parallel, synchronize their chats.
        # If Klaus is chatting with Maria and Maria is chatting with Klaus,
        # merge their chat lists so both have the full conversation.
        try:
            self._synchronize_conversations()
        except Exception as e:
            cli.print_error(f"Error in conversation sync: {e}")
            traceback.print_exc()
        self._feel_after_talk()

        # Update movements with synchronized chat data and conversation partner
        # This ensures frontend receives the complete merged conversation
        for name, persona in self.personas.items():
            if name in movements["persona"]:
                if persona.scratch.chat:
                    movements["persona"][name]["chat"] = persona.scratch.chat
                # Ids the page asks audio with (voice.py): the lines and this step's inner thought
                voiced = voice.VOICE.step_payload(name, persona, self.personas)
                if voiced:
                    movements["persona"][name]["voice"] = voiced
                # Add conversation partner for sprite facing direction
                if persona.scratch.chatting_with:
                    movements["persona"][name][
                        "chatting_with"
                    ] = persona.scratch.chatting_with
                    # their lines go over the phone: the page marks them 📱 (main_script)
                    if getattr(persona, "_phoning", lambda: None)():
                        movements["persona"][name]["phone"] = True

        # Add meta information (step is sent BEFORE increment so frontend knows what step this was)
        movements["meta"]["curr_time"] = self.curr_time.strftime("%B %d, %Y, %H:%M:%S")
        movements["meta"]["step"] = self.step  # Current step being processed
        # The night layer's curve for today: the one dayflow.is_night reads (page main_script)
        movements["meta"]["night"] = dayflow.night_curve(self.curr_time.date())
        if getattr(self, "sim_code", None):  # the owner's weather, walls and things (outside.py)
            movements["meta"]["world"] = self._get_desk().public_world()
        # The oldest wait for the model, in steps, and the bound the clock holds it to: the page
        # slows its walk as it nears the bound (main_script lagPressure)
        movements["meta"]["model_wait"] = self._model_wait()
        movements["meta"][
            "had_new_action"
        ] = any_llm_call  # True if any persona made new decision
        movements["meta"][
            "active_personas"
        ] = active_personas  # List of personas who made decisions

        # Add active conversation groups for frontend display
        movements["meta"]["conversations"] = {
            group_id: {
                "participants": list(group.participants),
                "line_count": len(group.chat),
            }
            for group_id, group in self.active_conversations.items()
        }

        return self._end_step(movements)

    def _model_wait(self):
        """The oldest wait for the model in steps (lag), the bound the clock holds it to and
        the step it was read at: the page slows its walk as lag nears limit."""
        thinking = getattr(self, "_thinking", None) or {}
        return {"lag": max((self.step - at for _, _, at in thinking.values()), default=0),
                "limit": THINK_LAG_STEPS, "step": self.step}

    def _apply_owner(self, desk):
        """The owner's queued commands, now. A changed world (weather, walls, things, lights) also
        goes onto the steps made and not yet taken by the page: it shows after the page's own few
        fetched steps instead of after the whole buffer."""
        had = bool(getattr(desk, "_queue", None))
        desk.apply_pending(self)
        if had and getattr(self, "sim_code", None):
            world = desk.public_world()
            with self._movements_lock:
                for ahead in self._pending_movements:
                    ahead.setdefault("meta", {})["world"] = world

    def _step_wait(self):
        """Seconds this step waits for the calls it starts (None: all of them)."""
        return STEP_WAIT_S

    def _move_entry(self, name, next_tile, pronunciatio, description, chat, had_llm_call):
        persona = self.personas[name]
        dark = {"dark": True, **({"dark_uneasy": True} if heart.dark_uneasy(persona.scratch) else {})} \
            if getattr(persona.scratch, "in_dark", False) else {}  # outside.py sets in_dark each step
        return {
            **dark,
            "movement": next_tile,
            "pronunciatio": pronunciatio,
            "description": description,
            "chat": chat,
            "had_action": had_llm_call,  # Mark individual persona's LLM status
            "mood": emotions.mood(persona),
            "money": round(persona.scratch.money),
            "health": health.card(persona.scratch),
            "goal": goals.card(persona),
            "player_reply": self._take_player_reply(name),
        }

    def _thinking_entry(self, name):
        """A resident whose call is still out: in place, doing what they were doing."""
        s = self.personas[name].scratch
        description = s.act_description or turkce.idle_text(name)
        entry = self._move_entry(
            name, self.personas_tile[name], s.act_pronunciatio or "💭",
            f"{description} @ {s.act_address}" if s.act_address else description, s.chat, False)
        entry["thinking"] = True
        return entry

    def _drop_call_of(self, name):
        """The owner carried a resident whose call is out (outside._move_apply): the call was
        about where they were, so it is cancelled and the next step asks from the new tile.
        Live 2026-12-06: Buse, carried from her bed to the kitchen, got the answer asked in bed
        ("uyuyor @ ...yatak") 27 sim minutes later and stood in the kitchen "asleep in bed".
        A talk's call (two residents on one task) is kept: the other one is not carried.
        On the loop's thread (the owner's commands are applied there)."""
        thinking = getattr(self, "_thinking", None) or {}
        if name not in thinking:
            return
        task = thinking[name][0]
        if task is not None and sum(t is task for t, _, _ in thinking.values()) > 1:
            return
        del thinking[name]
        if task is not None and not task.done():
            task.cancel()
            claude_structure.forget_sessions([name])

    def _drop_thinking(self):
        """Forget the calls still out (another run is loaded): they are cancelled and the
        residents' sessions dropped. On the loop's thread the cancel is immediate: an answer
        that came but whose task has not resumed yet is thrown away, not applied."""
        thinking = self.__dict__.pop("_thinking", None) or {}
        if not thinking:
            return
        tasks = {task for task, _, _ in thinking.values() if task is not None}
        if threading.current_thread() is not claude_structure._loop_thread:
            loop = claude_structure._get_or_start_loop()
            for task in tasks:
                loop.call_soon_threadsafe(task.cancel)
            return
        for task in tasks:
            task.cancel()
        claude_structure.forget_sessions(
            name for name, (task, _, _) in thinking.items() if task is not None and not task.done())

    def _end_step(self, movements):
        """Record the step (movement file), advance step and clock, queue it."""
        # Per-step record on disk (replay and reverie/yasam_olc.py read it)
        for name, persona in self.personas.items():
            if name in movements["persona"]:
                movements["persona"][name]["needs"] = dict(getattr(persona.scratch, "needs", None) or {})
                movements["persona"][name]["next"] = _plan_next(persona.scratch)
                movements["persona"][name]["relations"] = _relations(persona)
        try:
            with open(f"{fs_storage_runs}/{self.sim_code}/movement/{self.step}.json", "w") as f:
                json.dump(movements, f, ensure_ascii=False, default=str)
        except Exception as e:  # side record only; never break the step
            cli.print_error(f"Could not write movement file: {e}")

        # Advance simulation state
        self.step += 1
        before = self.curr_time
        self.curr_time += datetime.timedelta(seconds=self.sec_per_step)

        # Update temp storage for recovery (can be removed later)
        with open(f"{fs_temp_storage}/curr_step.json", "w") as outfile:
            outfile.write(json.dumps({"step": self.step}, indent=2))

        # Queue movements for frontend to poll (made_at: /status reports the buffer's age)
        movements["meta"]["made_at"] = time.time()
        with self._movements_lock:
            self._pending_movements.append(movements)

        # Every sim hour and day change: a full save, so a restart loses < 1 sim hour
        if getattr(self, "sim_code", None) and (before.date(), before.hour) != (
            self.curr_time.date(),
            self.curr_time.hour,
        ):
            try:
                self._save_unlocked()
            except Exception as e:  # the step is done; a failed save retries next hour
                cli.print_error(f"Autosave failed: {e}")

        return movements

    def _night_skip_to(self):
        """The time of the step after a night skip, or None: this step runs as usual.

        Everyone asleep in the night (Persona._night_goes_on: until it ends only a
        critical need or a visitor's message asks), nobody talking, no visitor's line
        waiting. The skip ends at the first of: someone's night ends (the wake-up hour),
        a need turns critical (needs.critical_in), a whole hour at which someone is no
        longer asleep (is_asleep may read the sleep hours), midnight (the new day's plan,
        compaction and dream run in that step's Persona.move). That step runs as usual.
        A night was ~2880 steps of 10 s with no Claude call ("Gece herkes uyuduğunda
        hemen sabah olsun").
        """
        now, sec = getattr(self, "curr_time", None), getattr(self, "sec_per_step", None)
        if not self.personas or not now or not sec or getattr(self, "active_conversations", None) \
                or getattr(self, "_thinking", None):
            return None
        ends = [datetime.datetime.combine(now.date() + datetime.timedelta(days=1),
                                          datetime.time())]
        for persona in self.personas.values():
            s = persona.scratch
            night = getattr(persona, "_night_goes_on", None)
            last = getattr(s, "curr_time", None)
            if (not callable(night) or not last or last.date() != now.date()
                    or getattr(s, "player_inbox", None) or getattr(s, "player_heard", None)
                    or getattr(s, "chatting_with", None) or getattr(s, "diary_pending", None)
                    or not night()):
                return None
            ends.append(s.act_start_time + datetime.timedelta(minutes=s.act_duration))
            minutes = needs.critical_in(s)
            if minutes is not None:
                ends.append((s.needs_time or s.curr_time) + datetime.timedelta(minutes=minutes))
        end = min(ends)
        hour = now.replace(minute=0, second=0, microsecond=0)
        for when in [now] + [hour + datetime.timedelta(hours=h) for h in range(1, 25)]:
            if when >= end:
                break
            if not all(self._asleep_at(p.scratch, when) for p in self.personas.values()):
                end = when
                break
        steps = math.ceil((end - now).total_seconds() / sec - 1e-6)
        wake = now + datetime.timedelta(seconds=steps * sec)
        return wake if steps >= 2 and wake - now >= NIGHT_SKIP_MIN else None

    @staticmethod
    def _asleep_at(scratch, when):
        saved, scratch.curr_time = scratch.curr_time, when
        try:
            return needs.is_asleep(scratch)
        finally:
            scratch.curr_time = saved

    def _skip_night(self, wake):
        """One step for the skipped night, recorded at the step before `wake` (everyone
        still asleep there): needs move on as in sleep (needs.update), nobody is asked."""
        start = self.curr_time
        self.curr_time = wake - datetime.timedelta(seconds=self.sec_per_step)
        movements = {"persona": {}, "meta": {}}
        for name, persona in self.personas.items():
            s = persona.scratch
            if s.needs_time is None:
                s.needs_time = s.curr_time
            s.curr_time = self.curr_time  # same date: the new-day check is not taken
            needs.update(s)
            movements["persona"][name] = {
                "movement": self.personas_tile[name],
                "pronunciatio": s.act_pronunciatio or "😴",
                "description": f"{s.act_description or ''} @ {s.act_address or ''}",
                "chat": None,
                "had_action": False,
                "mood": emotions.mood(persona),
                "money": round(s.money),
                "health": health.card(s),
                "player_reply": self._take_player_reply(name),
            }
        skipped = {"from": start.strftime(TIME_FMT), "to": wake.strftime(TIME_FMT)}
        movements["meta"] = {
            "curr_time": self.curr_time.strftime(TIME_FMT),
            "step": self.step,
            "night": dayflow.night_curve(self.curr_time.date()),
            "had_new_action": False,
            "active_personas": [],
            "conversations": {},
            "skipped_night": skipped,
        }
        cli.print_info(f"Gece atlandı: {start:%H:%M} → {wake:%H:%M}")
        return self._end_step(movements)

    def _detect_new_encounters(self) -> list[tuple[str, str]]:
        """
        Detect pairs of personas who are seeing each other for the first time.

        A "new encounter" is when:
        1. Both personas are within vision range of each other
        2. Neither has acknowledged the other yet (not in _acknowledged_nearby)
        3. Neither is already in a conversation

        Returns:
            List of (persona_a, persona_b) tuples representing new encounter pairs.
        """
        new_encounters = []
        checked_pairs = set()

        # Iterate over all persona pairs directly using authoritative positions
        persona_names = list(self.personas.keys())
        for i, name_a in enumerate(persona_names):
            persona_a = self.personas[name_a]

            # Skip if already in conversation
            if persona_a.scratch.chatting_with:
                continue

            tile_a = self.personas_tile.get(name_a)
            if not tile_a:
                continue

            for name_b in persona_names[i + 1 :]:
                persona_b = self.personas[name_b]

                # Skip if B is already in conversation
                if persona_b.scratch.chatting_with:
                    continue

                tile_b = self.personas_tile.get(name_b)
                if not tile_b:
                    continue

                # Check distance (Chebyshev)
                dist = max(abs(tile_a[0] - tile_b[0]), abs(tile_a[1] - tile_b[1]))
                if dist > persona_a.scratch.vision_r:
                    continue

                # Check line of sight
                if not self.maze.has_line_of_sight(tile_a, tile_b):
                    continue

                # A sleeper sees nobody, and someone in their own bedroom is
                # not met from outside it: Klaus felt "Maria noticed me but
                # said nothing" about Maria asleep behind a wall.
                if needs.is_asleep(persona_a.scratch) or needs.is_asleep(persona_b.scratch):
                    continue
                room_a = Persona._room(self.maze, tile_a)
                room_b = Persona._room(self.maze, tile_b)
                if room_a != room_b and (_private(room_a) or _private(room_b)):
                    continue
                # Someone on the way to the other meets them on arrival, not from
                # the street ("Klaus noticed me but said nothing" while he walked over)
                if _heading_to(persona_a, name_b, tile_b) or _heading_to(persona_b, name_a, tile_a):
                    continue

                # Create sorted pair to avoid duplicates
                pair = tuple(sorted([name_a, name_b]))
                if pair in checked_pairs:
                    continue
                checked_pairs.add(pair)

                # Check if this is a NEW encounter for BOTH personas
                # (neither has acknowledged the other yet)
                a_knows_b = any(n == name_b for n, _ in persona_a._acknowledged_nearby)
                b_knows_a = any(n == name_a for n, _ in persona_b._acknowledged_nearby)

                if not a_knows_b and not b_knows_a:
                    # Debug: log the encounter detection with positions
                    cli.print_info(
                        f"  [DEBUG] New encounter detected: {name_a} @ {tile_a} <-> "
                        f"{name_b} @ {tile_b} (dist: {dist}, LOS: checked)"
                    )
                    new_encounters.append(pair)

        return new_encounters

    async def _run_sequential_encounters(
        self, encounter_pairs: list[tuple[str, str]]
    ) -> list:
        """
        Run new encounters sequentially with initiative system.

        For each pair:
        1. Determine who has initiative (alphabetical, flipped on odd steps)
        2. Run initiative holder's move first
        3. If they didn't initiate conversation, run the other with context
        4. If they did initiate, the other will respond naturally next step

        Returns:
            List of move results for all personas in encounter pairs.
        """
        results = []
        # A persona can sit in several pairs (three people meeting at once);
        # it must still move (or be held in place) at most once per step.
        moved = set()

        for pair in encounter_pairs:
            name_a, name_b = pair  # Already sorted alphabetically

            # Flip initiative on odd steps so it's not always the same person
            if self.step % 2 == 0:
                first, second = name_a, name_b
            else:
                first, second = name_b, name_a

            if first in moved and second in moved:
                continue

            cli.print_info(f"  New encounter: {first} has initiative over {second}")

            persona_first = self.personas[first]
            try:
                # Run first persona's move unless an earlier pair already did
                if first not in moved:
                    moved.add(first)
                    (
                        next_tile,
                        pronunciatio,
                        description,
                        had_llm_call,
                    ) = await persona_first.move(
                        self.maze,
                        self.personas,
                        self.personas_tile,
                        self.personas_tile[first],
                        self.curr_time,
                    )
                    results.append(
                        (
                            first,
                            next_tile,
                            pronunciatio,
                            description,
                            persona_first.scratch.chat,
                            had_llm_call,
                        )
                    )

                if second in moved:
                    continue
                moved.add(second)

                # Check if first persona initiated conversation with second
                first_initiated = (
                    persona_first.scratch.chatting_with == second
                    and persona_first.scratch.chat
                )

                if first_initiated:
                    # First initiated - DON'T run second's move this step
                    # Second will respond naturally on the NEXT step when they
                    # detect the unheard dialogue via _has_unheard_dialogue
                    cli.print_info(
                        f"    {first} initiated → {second} will respond next step"
                    )
                    # Mark second as handled so they don't run in parallel execution
                    # But don't add a result - they'll run normally next step
                    # We need to add them to handled_personas via a different mechanism
                    # For now, add a placeholder result that keeps them in place
                    persona_second = self.personas[second]
                    results.append(
                        (
                            second,
                            self.personas_tile[second],  # Stay in place
                            persona_second.scratch.act_pronunciatio or "💭",
                            persona_second.scratch.act_description
                            or turkce.idle_text(second),
                            persona_second.scratch.chat,
                            False,  # No LLM call
                        )
                    )
                else:
                    # First declined - give second the knowledge and let them decide
                    # Add context that first saw them but didn't initiate
                    # What is visible, not a judgement: "noticed you but didn't
                    # start a conversation" became "awkward silence" feelings
                    persona_second = self.personas[second]
                    doing = persona_first.scratch.act_description
                    persona_second._encounter_context = (
                        f"You can see {first}" + (f" ({doing})" if doing else "")
                    )

                    # Run second persona's move
                    (
                        next_tile_2,
                        pronunciatio_2,
                        description_2,
                        had_llm_call_2,
                    ) = await persona_second.move(
                        self.maze,
                        self.personas,
                        self.personas_tile,
                        self.personas_tile[second],
                        self.curr_time,
                    )
                    results.append(
                        (
                            second,
                            next_tile_2,
                            pronunciatio_2,
                            description_2,
                            persona_second.scratch.chat,
                            had_llm_call_2,
                        )
                    )

                    # Clear the encounter context
                    if hasattr(persona_second, "_encounter_context"):
                        delattr(persona_second, "_encounter_context")

            except Exception as e:
                cli.print_error(f"Error in sequential encounter {pair}: {e}")
                import traceback

                traceback.print_exc()
                results.append(e)

        # Whoever started a move but has no result (it raised) stays in place; the caller
        # marks every result's persona handled, so no second paid call this step
        done = {r[0] for r in results if isinstance(r, tuple)}
        for name in moved - done:
            persona = self.personas[name]
            results.append(
                (
                    name,
                    self.personas_tile[name],
                    persona.scratch.act_pronunciatio or "💭",
                    persona.scratch.act_description or turkce.idle_text(name),
                    persona.scratch.chat,
                    False,
                )
            )

        return results

    def _feel_after_talk(self):
        """The feelings of this step that waited for the talk (Persona.feel_after_talk)."""
        for persona in self.personas.values():
            feel = getattr(persona, "feel_after_talk", None)
            if callable(feel):
                try:
                    feel(self.personas)
                except Exception as e:  # a feeling never stops the step
                    cli.print_error(f"Error in feelings after the talk: {e}")

    def _synchronize_conversations(self):
        """
        Synchronize chat histories between personas who are in conversation.

        After all personas have moved in parallel, this method:
        1. Removes participants who have moved out of range
        2. Manages ConversationGroup objects for multi-party conversations
        3. Detects conversations and groups participants together (with proximity checks)
        4. Merges chat lines so all participants see the full conversation
        5. Stores completed conversations in all participants' memories

        This is critical because personas run in parallel and don't see each
        other's dialogue responses within a single simulation step.
        """
        def same_room(tile1, tile2) -> bool:
            return Persona._room(self.maze, tile1) == Persona._room(self.maze, tile2)

        def can_converse(tile1, tile2) -> bool:
            """In the same room and in sight, however far (Klaus at his desk talked
            to Maria in the bathroom through a wall; at 7 tiles from the counter
            six cafe lines were dropped). A step past a corridor's open edge is one space
            (Persona._open_edge; run 19, 20:39 Maria's walk-up line was dropped at 2 tiles)."""
            if not tile1 or not tile2:
                return False
            return (same_room(tile1, tile2) or Persona._open_edge(self.maze, tile1, tile2)) \
                and self.maze.has_line_of_sight(tile1, tile2)

        def phoned(name, other) -> bool:
            """One of the two is on the phone with the other (Persona._phoning): the line
            goes over the phone, wherever they stand (2026-12-08)."""
            pairs = ((self.personas.get(name), other), (self.personas.get(other), name))
            return any(p is not None and getattr(p, "_phoning", lambda: None)() == o
                       for p, o in pairs)

        def is_call(group) -> bool:
            """Some two in the group are on the phone with each other: a call, whose line
            reaches the two ends and nobody else (run 2026-12-08, talk a555a3e6: Recep, called
            by Osman, answered Nermin in earshot and she became a third in Osman's call)."""
            names = sorted(group.participants)
            return any(phoned(x, y) for i, x in enumerate(names) for y in names[i + 1:])

        def picks_up(name, other):
            """The one called is on the phone with the caller from now on (Persona._phoning)."""
            if phoned(name, other) and not can_converse(self.personas_tile.get(name),
                                                        self.personas_tile.get(other)):
                self.personas[other]._phone_with = name

        def reaches(name, other) -> bool:
            """A line of this step reaches `other` where both stand now, or where both
            stood when it was said (scratch.curr_tile, set at the start of move): run 26,
            18:38:50 Maria spoke to Klaus across the dorm kitchen, her walk-up's first step
            was a tile without sight of him and the line was dropped (hakem-kosu26 #3).
            A phoned line reaches them anywhere."""
            if can_converse(self.personas_tile.get(name), self.personas_tile.get(other)) \
                    or phoned(name, other):
                return True
            a, b = self.personas.get(name), self.personas.get(other)
            return a is not None and b is not None \
                and can_converse(a.scratch.curr_tile, b.scratch.curr_tile)

        # Step 0: Collect who is actively chatting FIRST, before any range checks
        # We need this to know who's still engaged before deciding to kick anyone
        active_chatters_quick = set()  # Names of personas who are actively talking
        for name, persona in self.personas.items():
            if persona.scratch.chatting_with and persona.scratch.chat:
                active_chatters_quick.add(name)

        # Step 0a: whoever stepped out to the toilet and is back within earshot
        # rejoins; Step 4 hands them what was said meanwhile
        for group_id, group in self.active_conversations.items():
            for name in list(self._fresh_away(group)):
                persona = self.personas.get(name)
                tile = self.personas_tile.get(name)
                if persona is None or persona.scratch.chatting_with:
                    continue
                if any(can_converse(tile, self.personas_tile.get(o)) for o in group.participants):
                    group.away.pop(name, None)
                    persona._away_talk = None  # Step 4 hands them the whole talk
                    group.add_participant(name)
                    persona.scratch.conversation_group_id = group_id

        # Step 0b: Remove out-of-range participants from existing groups
        # BUT only if they're not actively chatting (still engaged in conversation)
        for group_id, group in list(self.active_conversations.items()):
            if len(group.participants) < 2:
                continue

            # Find participants who are no longer within range of ANY other participant
            to_remove = []
            for participant in group.participants:
                if participant not in self.personas:
                    to_remove.append(participant)
                    continue

                my_tile = self.personas_tile.get(participant)

                # If this participant is actively chatting this step, don't remove them
                # They're still engaged even if positions shifted during parallel execution
                # (but not from another room: that is talking through a wall)
                if participant in active_chatters_quick and any(
                    same_room(my_tile, self.personas_tile.get(other))
                    for other in group.participants
                    if other != participant and self.personas_tile.get(other) and my_tile
                ):
                    continue

                # Check if this participant is within extended range of at least one other
                has_nearby_partner = False
                for other in group.participants:
                    if other == participant or other not in self.personas:
                        continue
                    other_tile = self.personas_tile.get(other)
                    if can_converse(my_tile, other_tile) or phoned(participant, other):
                        has_nearby_partner = True
                        break

                if not has_nearby_partner:
                    to_remove.append(participant)

            # Remove out-of-range participants and end their conversation
            # Gone to the toilet next door is not "too far apart", and whoever
            # stays behind is not out of range of anyone else
            stepping = {p for p in to_remove if p in self.personas and self._steps_away(group, p)}
            for participant in to_remove:
                if participant not in stepping and not [
                        o for o in group.participants
                        if o != participant and o not in stepping and o in self.personas]:
                    continue
                if participant in self.personas:
                    persona = self.personas[participant]
                    away = participant in stepping
                    cli.print_info(
                        f"  {participant} left conversation [{group_id}] "
                        f"({'stepped out' if away else 'moved out of range'})"
                    )
                    self._end_and_store_conversation(
                        persona, None if away else "you are too far apart now", store=not away)
                    persona.scratch.conversation_group_id = None
                group.remove_participant(participant)

        # Step 1: Build mapping of persona -> existing group from scratch
        # This ensures we reuse existing groups instead of creating new ones
        persona_to_group: dict[str, str] = {}
        for name, persona in self.personas.items():
            group_id = persona.scratch.conversation_group_id
            if group_id and group_id in self.active_conversations:
                persona_to_group[name] = group_id

        # Step 1a: one end of a call speaks face to face to someone outside it: the call is
        # over for both ends (stored by both), and the new talk forms its own group in Step 3
        # (review B3, talk a555a3e6: Recep stayed in Osman's call and Osman heard his line)
        for name, persona in self.personas.items():
            group = self.active_conversations.get(persona_to_group.get(name, ""))
            partner = persona.scratch.chatting_with
            if group is None or not partner or partner in group.participants \
                    or partner not in self.personas or phoned(name, partner) \
                    or not any(phoned(name, o) for o in group.participants if o != name):
                continue
            cli.print_info(f"  {name} hung up the call [{group.id}] to talk to {partner}")
            self._hang_up(persona, group)
            for who in [w for w, g in persona_to_group.items() if g == group.id]:
                del persona_to_group[who]

        # Step 2: Collect all active conversationalists and their chat lines
        # The one with the floor first: of two lines in one step the later one is
        # talked over (Step 3), and that must not be the line that was asked for
        # A line held back last step goes first: it was said before this step's
        self._say_queued()
        active_chatters = {}  # {name: (partner, chat_lines)}
        for name, persona in sorted(self.personas.items(),
                                    key=lambda np: (not getattr(np[1], "_said_queued", False),
                                                    bool(getattr(np[1], "_hushed", False)))):
            persona._said_queued = False
            if persona.scratch.chatting_with and persona.scratch.chat:
                active_chatters[name] = (
                    persona.scratch.chatting_with,
                    persona.scratch.chat or [],
                )

        # Detect mutual encounters (both greeted each other on same step)
        # This indicates the sequential initiative system didn't prevent it
        # (could happen if both were already in motion or edge cases)
        # Just log it - both lines will be merged and conversation continues normally
        mutual_encounters = set()
        for name, (partner, _) in active_chatters.items():
            if partner in active_chatters and active_chatters[partner][0] == name:
                pair = tuple(sorted([name, partner]))
                if pair not in mutual_encounters:
                    mutual_encounters.add(pair)
                    cli.print_info(f"  Mutual greeting: {name} <-> {partner}")

        # Step 3: Find or create conversation groups (with proximity validation)
        for name, (partner, chat_lines) in active_chatters.items():
            group = None
            group_id = None

            # Check if this persona is already in a group
            if name in persona_to_group:
                group_id = persona_to_group[name]
                group = self.active_conversations.get(group_id)

            # Check if partner is already in a group we should join
            # Trust the LLM's decision - it validated proximity when deciding to talk
            if not group and partner in persona_to_group:
                group_id = persona_to_group[partner]
                group = self.active_conversations.get(group_id)
                if group and is_call(group) and not phoned(name, partner):
                    # Not admitted by standing near one end: a talk with someone on the
                    # phone waits until the call is over
                    cli.print_info(f"  {name} not admitted to the call [{group_id}] ({partner} is on the phone)")
                    p = self.personas[name]
                    p.scratch.chatting_with, p.scratch.chat = None, None
                    p.scratch.chatting_with_buffer = {}
                    continue
                if group:
                    group.add_participant(name)
                    group.said_goodbye.discard(name)  # back of their own accord
                    persona_to_group[name] = group_id
                    # Update persona's group reference
                    self.personas[name].scratch.conversation_group_id = group_id

            # Create new group if neither is in one
            if not group:
                # Trust the LLM's decision to initiate - it validated proximity when deciding
                # Don't re-check distance here as positions may have changed during parallel execution
                group = self._open_group(name)
                self.active_conversations[group.id] = group
                persona_to_group[name] = group.id
                group_id = group.id
                # Update persona's group reference
                self.personas[name].scratch.conversation_group_id = group_id

            # Add all conversation targets to group (supports multi-target/broadcast)
            # chatting_with_buffer contains all targets from persona's social decision
            all_targets = set()
            if partner:
                all_targets.add(partner)
            # Also add anyone from the chatting_with_buffer (for multi-target)
            if self.personas[name].scratch.chatting_with_buffer:
                all_targets.update(
                    self.personas[name].scratch.chatting_with_buffer.keys()
                )

            for target in all_targets - group.said_goodbye:
                if target in self.personas and target not in group.participants:
                    if is_call(group) and not phoned(name, target):
                        continue  # a call does not take a third (see is_call)
                    if reaches(name, target):
                        picks_up(name, target)
                        group.add_participant(target)
                        persona_to_group[target] = group_id
                        # Update target's group reference
                        self.personas[target].scratch.conversation_group_id = group_id

            # Merge this persona's chat lines into the group: one new line per
            # group per step (three answers to one line in one step read like a
            # chat room); a line said over someone else's is not heard
            chat_lines = self._talked_over(group, name, chat_lines)
            group.merge_lines(chat_lines, self.curr_time)

        # Step 4: Synchronize all group members' chat lists
        for group_id, group in list(self.active_conversations.items()):
            if len(group.participants) < 2:
                continue

            # Get the full merged chat from the group
            full_chat = group.chat
            # A line said this step keeps everyone in it talking a bit longer,
            # listeners too (their own planned talk time may be up)
            spoke_now = bool(self.curr_time) and group.last_activity == self.curr_time

            # Update each participant's scratch with the full conversation
            for participant_name in list(group.participants):
                if participant_name not in self.personas:
                    continue

                persona = self.personas[participant_name]
                persona.scratch.merge_chat_lines(full_chat)
                end = persona.scratch.chatting_end_time
                if spoke_now and end and end < self.curr_time + LINE_KEEPS_TALK:
                    persona.scratch.chatting_end_time = self.curr_time + LINE_KEEPS_TALK
                # Ensure group reference is set
                persona.scratch.conversation_group_id = group_id

                # If they weren't in a conversation, set them up
                if not persona.scratch.chatting_with:
                    # Pick the nearest other participant as their "chatting_with"
                    my_tile = self.personas_tile.get(participant_name)
                    others = [p for p in group.participants if p != participant_name]
                    # Sort by distance to pick nearest
                    others.sort(
                        key=lambda p: _tile_distance(my_tile, self.personas_tile.get(p))
                    )
                    if others:
                        persona.scratch.chatting_with = others[0]
                        persona.scratch.chat = list(full_chat)
                        # What was said before they came is context, not heard: run 25,
                        # Klaus joining at 11:12 felt the 11:02 lines (hakem-kosu25 #6)
                        if hasattr(persona, "joined_talk"):
                            persona.joined_talk(group_id, [
                                (e[0], e[1]) for e, t in zip(full_chat, group.line_times)
                                if t is not None and t < self.curr_time])
                        persona.scratch.chatting_with_buffer = {
                            p: persona.scratch.vision_r for p in others
                        }
                        if group.end_time:
                            persona.scratch.chatting_end_time = group.end_time
                        else:
                            persona.scratch.chatting_end_time = (
                                self.curr_time + datetime.timedelta(minutes=5)
                            )

            # Debug output
            cli.print_info(
                f"  Conversation group [{group.id}]: "
                f"{group.get_participants_str()} ({len(group.chat)} lines)"
            )

        # Step 4b: whoever said goodbye leaves the talk now (their line is in
        # the group already) and is free to walk off. A talk action ("Maria ile
        # sohbet ediyor") ends with it, else they sat "talking" alone.
        leavers = set()
        for name, persona in self.personas.items():
            if not getattr(persona, "_leaving_talk", False):
                continue
            persona._leaving_talk = False
            stepping_away = getattr(persona, "_stepping_away", False)
            persona._stepping_away = False
            leavers.add(name)
            group = self.active_conversations.get(persona.scratch.conversation_group_id or "")
            self._end_and_store_conversation(persona, store=not (stepping_away and group))
            persona.end_talk_action()
            persona.scratch.conversation_group_id = None
            if group:
                group.remove_participant(name)
                if stepping_away:
                    group.away[name] = self.curr_time  # "Bir dakika, tuvalete gideceğim"
                else:
                    group.said_goodbye.add(name)

        # Step 5: Handle one-sided conversations (A talks to B, B hasn't responded)
        # Validate proximity before delivering - LLM may hallucinate nearby personas
        for name, (partner, chat_lines) in active_chatters.items():
            if partner not in self.personas or name in leavers or partner in leavers:
                continue
            own = self.active_conversations.get(persona_to_group.get(name, ""))
            if own and partner in own.said_goodbye:
                continue  # answering a goodbye does not pull the leaver back
            if own and partner in self._fresh_away(own):
                continue  # in the toilet next door: the line waits in the group

            persona_a = self.personas[name]
            persona_b = self.personas[partner]

            # Validate partner is actually within conversation delivery range
            tile_a = self.personas_tile.get(name)
            tile_b = self.personas_tile.get(partner)
            if not reaches(name, partner):
                cli.print_warning(
                    f"  {name} tried to talk to {partner} but they're not nearby or "
                    f"in another room (distance: {_tile_distance(tile_a, tile_b):.0f} tiles) - ignoring"
                )
                # The speaker is told next step: Maria's 09:59 line to Klaus walking
                # out was dropped and she brought it up six hours later
                b = persona_b.scratch
                why = "dışarı çıkıyordu" if b.planned_path or needs.is_travel(
                    b.act_description or "") else "uzaktaydı"
                notes = getattr(persona_a, "_notes", None) or []
                persona_a._notes = notes + [f"{partner.split()[0]} seni duymadı, {why}."]
                # Clear A's conversation state since target isn't reachable
                persona_a._phone_with = None
                persona_a.scratch.chatting_with = None
                persona_a.scratch.chat = None
                persona_a.scratch.chatting_with_buffer = {}
                continue

            # If B isn't chatting yet, set them up to receive and respond
            in_call = persona_to_group.get(name) in self.active_conversations \
                and is_call(self.active_conversations[persona_to_group[name]])
            if not persona_b.scratch.chatting_with and chat_lines \
                    and not (in_call and not phoned(name, partner)):  # a call takes no third
                picks_up(name, partner)
                persona_b.scratch.chatting_with = name
                persona_b.scratch.chat = []
                persona_b.scratch.merge_chat_lines(chat_lines)
                persona_b.scratch.chatting_with_buffer = {
                    name: persona_b.scratch.vision_r
                }

                if persona_a.scratch.chatting_end_time:
                    persona_b.scratch.chatting_end_time = (
                        persona_a.scratch.chatting_end_time
                    )
                else:
                    persona_b.scratch.chatting_end_time = (
                        self.curr_time + datetime.timedelta(minutes=5)
                    )

                # Also add B to the conversation group so it's properly tracked
                if name in persona_to_group:
                    group_id = persona_to_group[name]
                    group = self.active_conversations.get(group_id)
                    if group and partner not in group.participants:
                        group.add_participant(partner)
                        persona_to_group[partner] = group_id
                        persona_b.scratch.conversation_group_id = group_id

                cli.print_info(
                    f"  Initiated conversation: {name} -> {partner} "
                    f"({len(chat_lines)} lines shared)"
                )

        # Step 6: Check for conversations that have ended (by time)
        # Each person ends individually - others can still respond before they also end
        # This allows farewell exchanges where both parties can say goodbye
        ended_groups = []
        for name, persona in self.personas.items():
            scratch = persona.scratch
            if scratch.chatting_end_time and scratch.curr_time:
                if scratch.curr_time >= scratch.chatting_end_time:
                    group_id = scratch.conversation_group_id
                    group = (
                        self.active_conversations.get(group_id) if group_id else None
                    )
                    if group and self._errand_in(group):
                        continue  # still making the other one's toast
                    if group and (self._held_open(group) or self._fresh_away(group)) \
                            and not self._walked_off(group, name):
                        continue  # a question waits, they sit together, or one stepped out

                    # End just for this persona - remove them from the group
                    # Others can still respond; group cleaned up when empty
                    self._end_and_store_conversation(persona, "it has gone quiet")
                    scratch.conversation_group_id = None

                    if group:
                        group.remove_participant(name)
                        # If only one person left, they can still send one more message
                        # Group will be cleaned up in Step 7 when it becomes empty/stale

        # Step 7: Clean up orphaned, single-participant, or stale groups
        for group_id, group in list(self.active_conversations.items()):
            if group_id in ended_groups:
                continue  # Already marked for deletion

            # Increment stale counter for groups with no new activity
            group.stale_steps += 1

            # Remove individual participants who have stopped chatting
            # (their chatting_with is now None, meaning they started a different action)
            inactive_participants = []
            for participant in list(group.participants):
                if participant in self.personas:
                    scratch = self.personas[participant].scratch
                    if not scratch.chatting_with:
                        inactive_participants.append(participant)

            for participant in inactive_participants:
                away = self._steps_away(group, participant)
                self._end_and_store_conversation(self.personas[participant], store=not away)
                self.personas[participant].scratch.conversation_group_id = None
                group.remove_participant(participant)

            # Clean up single-participant groups (everyone else left). A line
            # the one left has not had a turn after (a goodbye said this step)
            # waits one step: they never heard "Görüşürüz" nor said "güle güle".
            # Someone in the toilet next door still counts (AWAY_OPEN).
            away = self._fresh_away(group)
            if len(group.participants) + len(away) < 2:
                last = group.chat[-1][0] if group.chat else None
                if (len(group.participants) == 1 and self.curr_time
                        and group.last_activity == self.curr_time
                        and last not in group.participants):
                    continue
                said_bye = last in group.said_goodbye
                ended_groups.append(group_id)
                for participant in list(group.participants):
                    if participant in self.personas:
                        self._end_and_store_conversation(
                            self.personas[participant],
                            "they said goodbye" if said_bye else
                            "they stopped talking with you and turned to something else",
                        )
                        self.personas[participant].scratch.conversation_group_id = None
                continue

            # Auto-end stale conversations: nobody has spoken for a while.
            # Doing something for the other one (their toast) is not silence.
            if self._errand_in(group):
                group.errand_at = self.curr_time
            silent_since = self._silent_since(group)
            if away:
                continue  # waiting for the one who stepped out
            if self._held_open(group):
                if (not group.nudged and silent_since
                        and self.curr_time - silent_since >= CONVERSATION_SILENCE
                        and self._side_by_side(group)):
                    group.nudged = True
                    self._nudge_sitters(group)
                continue
            if (
                self.curr_time
                and silent_since
                and self.curr_time - silent_since >= CONVERSATION_SILENCE
            ):
                cli.print_info(
                    f"  Auto-ending stale conversation [{group_id}] "
                    f"({group.stale_steps} steps inactive)"
                )
                ended_groups.append(group_id)
                for participant in list(group.participants):
                    if participant in self.personas:
                        self._end_and_store_conversation(
                            self.personas[participant],
                            "nobody has said anything for a few minutes",
                        )
                        self.personas[participant].scratch.conversation_group_id = None
                continue

        # Clean up ended conversation groups
        for group_id in ended_groups:
            if group_id in self.active_conversations:
                group = self.active_conversations.pop(group_id)
                for name in list(group.away):
                    self._remember_away_talk(name)
                group.away = {}
                self._store_group(group)

        self._nudge_silent_pairs()

    def _stored_talks(self) -> dict:
        """{talk id: (lines written, started)} from <run>/conversations.jsonl (a talk may span
        several records with one id; see _store_group)."""
        found: dict = {}
        try:
            with open(f"{fs_storage_runs}/{self.sim_code}/conversations.jsonl",
                      encoding="utf-8") as f:
                for raw in f:
                    try:
                        rec = json.loads(raw)
                    except ValueError:
                        continue
                    if not isinstance(rec, dict) or not rec.get("id"):
                        continue
                    count, started = found.get(rec["id"], (0, rec.get("started")))
                    found[rec["id"]] = (count + len(rec.get("lines") or []), started)
        except OSError:
            pass
        return found

    def _open_group(self, name) -> "ConversationGroup":
        """A new conversation group for `name`. A talk saved mid-way (the persona still carries
        its group id and chat after a restart) continues under that id with the lines already in
        conversations.jsonl marked written: it was recorded again under a new id, every line
        stamped with the restart time (hiz)."""
        group = ConversationGroup(
            participants={name},
            location_tile=self.personas_tile.get(name, (0, 0)),
            started_at=self.curr_time,
        )
        saved = self.personas[name].scratch.conversation_group_id if name in self.personas else None
        written = self._stored_talks().get(saved) if saved else None
        if written and saved not in self.active_conversations:
            group.id, group.stored = saved, written[0]
            try:
                group.started_at = datetime.datetime.strptime(str(written[1]), "%Y-%m-%d %H:%M:%S")
            except ValueError:
                pass
        return group

    def _walked_off(self, group, name) -> bool:
        """`name` walks and is no longer in the room of the talk's seated members: their
        part of the talk ends while the sitters keep it (the group shrinks)."""
        persona = self.personas.get(name)
        tile = self.personas_tile.get(name)
        seated = self._seated(group)
        if persona is None or name in seated or not seated or not tile:
            return False
        if any(_heading_to(persona, n, self.personas_tile.get(n)) for n in seated):
            return False  # walking up to them
        anchor = self.personas_tile.get(seated[0])
        return bool(anchor) and Persona._room(self.maze, tile) != Persona._room(self.maze, anchor)

    def _store_group(self, group, ended=True):
        """Append the talk's lines not written yet to <run>/conversations.jsonl.

        ended=False: a talk still open at a save (a run that stops mid-talk
        lost it); later lines follow in another record with the same id.
        """
        if not getattr(self, "sim_code", None):
            return
        # An autosave wrote the talk open; if it ends with nothing new said, the end
        # still is recorded (run of 8 Dec 2026: f959ddfb stayed "ended": null for good)
        owed = ended and group.open_saved
        if len(group.chat) <= group.stored and not owed:
            return
        try:
            with open(f"{fs_storage_runs}/{self.sim_code}/conversations.jsonl", "a",
                      encoding="utf-8") as f:
                rec = group.record(self.curr_time if ended else None, start=group.stored)
                for ln in rec["lines"]:  # the stance each resident settled on for their line
                    kept = getattr(self.personas.get(ln["speaker"]), "_stances", None) or {}
                    if kept.get(ln["text"]):
                        ln["stance"] = kept[ln["text"]]
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            group.stored = len(group.chat)
            group.open_saved = not ended
        except OSError as e:  # side record only; never break the step
            cli.print_error(f"Could not write conversation record: {e}")

    def _fresh_away(self, group) -> dict:
        """Who stepped out of this talk less than AWAY_OPEN ago (older entries drop).

        One who never came back remembers the talk as they heard it.
        """
        now = self.curr_time
        fresh = {}
        for n, t in group.away.items():
            if n in group.participants:
                continue
            if now and t and now - t < AWAY_OPEN:
                fresh[n] = t
            else:
                self._remember_away_talk(n)
        group.away = fresh
        return group.away

    def _remember_away_talk(self, name):
        """Store the talk `name` stepped out of (kept aside by store=False)."""
        persona = self.personas.get(name)
        talk = getattr(persona, "_away_talk", None)
        if talk:
            persona._away_talk = None
            self._remember_talk(persona, *talk[:2], reason=None,
                                members=talk[2] if len(talk) > 2 else ())
            emotions.scene_ended(persona, talk[1])

    def _steps_away(self, group, name) -> bool:
        """`name` leaves the talk for the toilet in the same building: note it as away.

        Klaus stepped one tile into the cafe bathroom and the answers of both
        women were dropped ("distance: 1 tiles - ignoring"); the talk died.
        """
        persona = self.personas.get(name)
        if persona is None or not self.curr_time:
            return False
        s = persona.scratch
        if not needs.toilet_trip(s.act_description or "", s.act_address or ""):
            return False
        parts = (s.act_address or "").split(":")
        mine = {Persona._room(self.maze, self.personas_tile.get(name))[1] if
                self.personas_tile.get(name) else None, parts[1] if len(parts) > 1 else None}
        others = {Persona._room(self.maze, self.personas_tile[o])[1]
                  for o in group.participants if o != name and self.personas_tile.get(o)}
        if not (mine & others) - {None, ""}:
            return False
        group.away[name] = self.curr_time
        return True

    def _talked_over(self, group, name, lines):
        """Hold back `name`'s new lines when the group already got another's line this
        step; they are said next step (_say_queued). Run 13 lost nine lines this way."""
        if not self.curr_time or not group.chat or not group.line_times \
                or group.line_times[-1] != self.curr_time or group.chat[-1][0] == name:
            return lines
        said = {tuple(e[:2]) for e in group.chat}
        mine = [e for e in lines if len(e) >= 2 and e[0] == name and tuple(e[:2]) not in said]
        if not mine:
            return lines
        cli.print_info(f"  {name} spoke over someone in [{group.id}]; their line waits a step")
        persona = self.personas[name]
        persona.scratch.chat = [e for e in persona.scratch.chat or [] if e not in mine]
        persona._queued_lines = (group.id, [list(e) for e in mine][-1:])
        return [e for e in lines if e not in mine]

    def _say_queued(self):
        """A line held back last step (_talked_over) is said now, if its talk goes on.

        A fresh line this step from the same speaker to the same person replaces it:
        run 20, 19:00:20, Klaus's held "Pub mı? ... kusura bakma" and his answer to
        Maria's question "Hangi oyun? ... sorunu duyayım" were both said.
        """
        for persona in self.personas.values():
            queued = getattr(persona, "_queued_lines", None)
            if not queued:
                continue
            persona._queued_lines = None
            group_id, lines = queued
            s = persona.scratch
            if group_id != s.conversation_group_id or group_id not in self.active_conversations \
                    or not s.chatting_with:
                cli.print_info(f"  {persona.scratch.name}'s held line is dropped: the talk is over")
                continue
            said = {tuple(e[:2]) for e in self.active_conversations[group_id].chat}
            to = {e[2] if len(e) > 2 else None for e in s.chat or []
                  if len(e) >= 2 and e[0] == persona.scratch.name and tuple(e[:2]) not in said}
            lines = [e for e in lines if (e[2] if len(e) > 2 else None) not in to]
            if not lines:
                cli.print_info(f"  {persona.scratch.name} answered afresh; the held line is dropped")
                continue
            s.chat = (s.chat or []) + [e for e in lines if e not in (s.chat or [])]
            persona._said_queued = True

    def _say_held(self, persona, group):
        """A line held back this step (_talked_over) in a talk that ends for `persona` now
        is said as its last line: heard by those still in it, kept in the record.

        Run 21, 18:45:20: Klaus's "Bu el senin, ben odama çekiliyorum" was held, he left
        the talk the same step and _say_queued dropped it; Maria answered silence and
        filed a rebuff (hakem-kosu21 #4)."""
        queued = getattr(persona, "_queued_lines", None)
        if not queued or group is None or queued[0] != group.id:
            return
        persona._queued_lines = None
        name, lines = persona.scratch.name, queued[1]
        if not group.merge_lines(lines, self.curr_time):
            return
        persona.scratch.chat = (persona.scratch.chat or []) + [
            e for e in lines if e not in (persona.scratch.chat or [])]
        for other in group.participants - {name}:
            if other in self.personas and self.personas[other].scratch.chatting_with:
                self.personas[other].scratch.merge_chat_lines(lines)
        cli.print_info(f"  {name}'s held line closes their part of [{group.id}]")

    def _give_the_floor(self):
        """Before the moves: in each talk only one person may answer the last line.

        The one spoken to has the floor, else whoever has been quiet longest;
        everyone else in the talk is hushed for this step (Persona._hushed).
        One who was asked about the last line and stayed silent passes the floor
        on: the third person was hushed every step and the talk died.
        A line said a step ago is still being said (LINE_TIME): everyone waits.
        Two exchanges between the same two let the quietest one in.
        """
        for persona in self.personas.values():
            persona._hushed = False
        for group in self.active_conversations.values():
            names = [n for n in group.participants if n in self.personas]
            if len(names) < 2 or not group.chat:
                continue
            said_at = group.line_times[-1] if group.line_times else None
            if said_at and self.curr_time and \
                    datetime.timedelta(0) < self.curr_time - said_at < LINE_TIME:
                for n in names:
                    self.personas[n]._hushed = True
                continue
            last = group.chat[-1]
            to = str(last[2]) if len(last) > 2 and last[2] else ""
            others = [n for n in names if n != last[0]
                      and getattr(self.personas[n], "_prompted_for", None) != tuple(last[:2])]
            spoken_to = [n for n in others if n in to]
            recent = [e[0] for e in group.chat[-FLOOR_PASSES_AFTER:]]
            if len(names) > 2 and len(recent) == FLOOR_PASSES_AFTER and len(set(recent)) == 2 \
                    and all(a != b for a, b in zip(recent, recent[1:])):
                spoken_to = []  # the floor goes to whoever has been quiet longest

            def quiet_for(n):
                said = [k for k, e in enumerate(group.chat) if e[0] == n]
                return said[-1] if said else -1

            floor = (spoken_to or sorted(others, key=quiet_for) or [None])[0]
            for n in names:
                self.personas[n]._hushed = n != floor

    def _silent_since(self, group):
        """Last line, or the last time someone was busy for another participant."""
        return max(
            (t for t in (group.last_activity or group.started_at, group.errand_at) if t),
            default=None,
        )

    def _held_open(self, group) -> bool:
        """A lone line (a question) or two people side by side keep a silent talk open."""
        since = self._silent_since(group)
        if not self.curr_time or not since:
            return False
        quiet = self.curr_time - since
        if len(group.chat) == 1 and quiet < UNANSWERED_OPEN:
            return True
        return quiet < TOGETHER_OPEN and self._side_by_side(group)

    def _seated(self, group) -> list:
        """The participants not walking (one walking to the counter is still in the talk)."""
        out = []
        for n in sorted(group.participants):
            persona = self.personas.get(n)
            if persona is None:
                continue
            s = persona.scratch
            if not (s.planned_path or needs.is_travel(s.act_description or "")):
                out.append(n)
        return out

    def _side_by_side(self, group) -> bool:
        """The seated participants (two or more) in one room and in sight of each other.

        Run 14: Isabella walked to the counter at 17:21, the talk ended at 17:22 and
        Maria and Klaus sat 3 tiles apart without a word; a walker no longer ends it.
        """
        return self._together(self._seated(group))

    def _together(self, names) -> bool:
        """Two or more people in one room and in sight of each other."""
        if len(names) < 2:
            return False
        tiles = [self.personas_tile.get(n) for n in names]
        if not all(tiles):
            return False
        rooms = {Persona._room(self.maze, t) for t in tiles}
        return len(rooms) == 1 and all(
            self.maze.has_line_of_sight(a, b) for a in tiles for b in tiles if a != b)

    def _nudge_sitters(self, group):
        """Once per talk: you are still sitting together; say something or get up."""
        self._nudge(self._seated(group))

    def _nudge(self, sitters):
        for name in sitters:
            persona = self.personas.get(name)
            if persona is None:
                continue
            others = " and ".join(n for n in sitters if n != name)
            notes = getattr(persona, "_notes", None) or []
            notes.append(f"You are still sitting with {others}; nobody has said anything "
                         "for a few minutes. Say something, or get up and go on with your day.")
            persona._notes = notes
            persona._nudge_talk = True

    def _nudge_silent_pairs(self):
        """Two who know each other, outside any talk, seated in one room in sight of each
        other for TOGETHER_OPEN without a word: the sitters' nudge, once per stretch.

        Run 14: Klaus sat 27 silent minutes at the cafe with Isabella and left without
        a word; 12:17-12:27 the same. A pair is nudged at most once per
        SILENT_PAIR_COOLDOWN; not one at work in their own place (the owner behind
        her counter and a guest at a table), asleep or on the toilet.
        """
        now = self.curr_time
        maze = getattr(self, "maze", None)
        if not now or maze is None or not hasattr(maze, "access_tile"):
            return
        stretches = getattr(self, "_silent_pairs", None) or {}
        nudged_at = {pair: at for pair, at in (getattr(self, "_pair_nudged_at", None)
                                               or {}).items()
                     if now - at < SILENT_PAIR_COOLDOWN}
        free = []
        for name in sorted(self.personas):
            s = self.personas[name].scratch
            action = s.act_description or ""
            if s.chatting_with or s.conversation_group_id or needs.is_asleep(s) \
                    or s.planned_path or needs.is_travel(action) \
                    or needs.toilet_trip(action, s.act_address or "") or self._at_work(s):
                continue
            tile = self.personas_tile.get(name)
            if tile and Persona._room(maze, tile)[2]:
                free.append(name)
        live = {}
        for i, a in enumerate(free):
            for b in free[i + 1:]:
                if not (self._together([a, b]) and self._acquainted(a, b)):
                    continue
                since, nudged = stretches.get((a, b), (now, False))
                if not nudged and (a, b) not in nudged_at and now - since >= TOGETHER_OPEN:
                    self._nudge([a, b])
                    nudged, nudged_at[(a, b)] = True, now
                live[(a, b)] = (since, nudged)
        self._silent_pairs = live
        self._pair_nudged_at = nudged_at

    @staticmethod
    def _at_work(s) -> bool:
        """Doing their job, or standing in a place they own (Isabella has no job words)."""
        job = s.job or {}
        if money._working(s, job, (s.act_description or "").lower()):
            return True
        address = s.act_address or ""
        return any(owner == s.name and place in address for place, owner in money.OWNERS.items())

    def _acquainted(self, a, b) -> bool:
        """Has either talked with the other, or does one's own story name the other?"""
        for me, other in ((a, b), (b, a)):
            persona = self.personas[me]
            s = persona.scratch
            first = other.split()[0]
            story = " ".join(str(getattr(s, k, None) or "") for k in
                             ("learned", "currently", "lifestyle", "innate"))
            if re.search(rf"\b{re.escape(first)}", story):
                return True
            chats = getattr(getattr(persona, "a_mem", None), "seq_chat", None)
            if isinstance(chats, list) and any(getattr(c, "object", None) == other
                                               for c in chats):
                return True
        return False

    def _errand_in(self, group) -> bool:
        """Someone in the talk is doing something for another participant now."""
        for name in group.participants:
            persona = self.personas.get(name)
            if persona and _errand_for(persona.scratch, group.participants - {name},
                                       self.curr_time):
                return True
        return False

    def _hang_up(self, persona, group):
        """`persona` turned from the call `group` to someone face to face: the call ends on
        every end and is stored (the other ends are told), the group is closed; `persona`
        keeps only the lines of the new talk."""
        s = persona.scratch
        said = {(e[0], e[1]) for e in group.chat}
        new = [list(e) for e in s.chat or [] if len(e) >= 2 and (e[0], e[1]) not in said]
        keep = (s.chatting_with, s.chatting_with_buffer, s.chatting_end_time)
        ends = sorted(group.participants - {persona.name})
        for other in ends:
            p = self.personas.get(other)
            if p is not None:
                self._end_and_store_conversation(p, "they hung up to talk to someone next to them")
                p.scratch.conversation_group_id = None
            group.remove_participant(other)
        # the call as heard on our end, then the new talk goes on
        s.chatting_with, s.chat = (ends or [keep[0]])[0], [list(e) for e in group.chat]
        self._end_and_store_conversation(persona)
        s.chatting_with, s.chat = keep[0], new
        s.chatting_with_buffer, s.chatting_end_time = keep[1], keep[2]
        s.conversation_group_id = None
        group.remove_participant(persona.name)
        self.active_conversations.pop(group.id, None)
        self._store_group(group)

    def _end_and_store_conversation(self, persona, reason=None, store=True):
        """
        End a conversation and store it in the persona's associative memory.

        reason: why it ended, told to the persona (None when they walked off
        themselves, which they already know). store=False: a toilet break; the
        talk is kept aside and stored once, whole, when it is really over (a
        half talk was stored and "Isabella ile konuştun" came mid-talk).
        """
        group_id = persona.scratch.conversation_group_id
        group = self.active_conversations.get(group_id) if group_id else None
        self._say_held(persona, group)
        # a call ends with the talk, on both ends (a later face-to-face talk is no call)
        caller, persona._phone_with = getattr(persona, "_phone_with", None), None
        other = self.personas.get(caller) if caller else None
        if other is not None and getattr(other, "_phone_with", None) == persona.name:
            other._phone_with = None
        partner, chat_lines = persona.scratch.end_conversation()
        left = getattr(persona, "_left_conversation", None)
        if left:
            persona._left_conversation = None
            if not partner:
                partner, chat_lines = left
                reason = None
        # What was said in the talk was heard: the others' chat still names us
        # (Klaus was asked 44 times about it walking out at 17:06)
        left_talk = getattr(persona, "left_talk", None)
        if group_id and callable(left_talk):
            left_talk(group_id, list(group.chat if group else []) + list(chat_lines or []))
        if not partner or not chat_lines:
            return
        # Everyone who sat in the talk was there, silent or not (gossip: who was absent)
        members = set(getattr(group, "everyone", ()) or ()) | set(getattr(group, "participants", ()) or ())
        if not store:
            persona._away_talk = (partner, chat_lines, members)
            return
        self._remember_talk(persona, partner, chat_lines, reason, members=members)
        # The owner's name, said in the talk by one who knows it, is gossip the others now know
        visitor.hear_name(persona.scratch, chat_lines, self.personas)
        # A scene that ends is felt by each side once, with its lines (run 15: Klaus
        # felt nothing for an hour of games and a toast); the step reply's feelings
        emotions.scene_ended(persona, chat_lines, started=group.started_at if group else None)

    def _remember_talk(self, persona, partner, chat_lines, reason=None, members=()):
        """Associative memory, the moment and the talk's end for one persona."""

        # Build a description of the conversation: everyone in it, not only the
        # first one this persona addressed (a three-way talk read as a pair)
        num_lines = len(chat_lines)
        me = persona.scratch.name
        others = [partner] + sorted(
            {str(e[0]) for e in chat_lines if e and e[0] not in (me, partner)})
        description = f"Conversation with {' and '.join(others)} ({num_lines} exchanges)"

        # Create keywords from the conversation
        keywords = set([partner.lower(), "conversation", "chat"])
        for entry in chat_lines:  # [speaker, line] or [speaker, line, addressee]
            speaker, line = entry[0], entry[1]
            # Add speaker names as keywords
            keywords.add(speaker.lower())
            # Add key words from the conversation (simplified)
            words = line.lower().split()[:5]
            keywords.update(w for w in words if len(w) > 3)

        # Store in associative memory
        created = persona.scratch.curr_time
        expiration = created + datetime.timedelta(days=30)
        s = persona.scratch.name
        p = "chat with"
        o = partner

        # Poignancy from who it was with and what was around, not the line count alone
        poignancy = perceive.generate_poig_score(
            persona, "chat", description, partner=partner, lines=chat_lines)

        persona.a_mem.add_chat(
            created=created,
            expiration=expiration,
            s=s,
            p=p,
            o=o,
            description=description,
            keywords=keywords,
            poignancy=poignancy,
            embedding_key=description,
            filling=chat_lines,
        )

        cli.print_info(f"  Stored conversation: {s} <-> {partner} ({num_lines} lines)")
        # What the others said about someone who was not in the talk is hearsay (WP23)
        belief.gossip(persona, chat_lines, set(others) | {me} | set(members), self.personas,
                      lambda who: belief.certainty_from_trust(
                          (emotions.relation(persona, who) or {}).get("trust")))
        # A talk that ends is a moment: if nothing is felt about it, ask once (emotions)
        emotions.note_moment(persona, " ve ".join(n.split()[0] for n in others) + " ile konuştun")

        # reason None: they walked off themselves; neither that nor a goodbye
        # is a talk that "stopped" to wonder about later
        emotions.conversation_closed(persona, partner, chat_lines, walked_off=reason is None)
        notice = getattr(persona, "conversation_ended", None)
        if reason and notice:
            notice(partner, chat_lines, reason)

    def start_http_server(self):
        """Start the Flask HTTP server in a background thread."""
        import logging
        import sys

        # Suppress Flask/Werkzeug output completely
        log = logging.getLogger("werkzeug")
        log.setLevel(logging.ERROR)
        log.disabled = True

        # Suppress Flask's startup banner
        cli_module = sys.modules.get("flask.cli")
        if cli_module:
            cli_module.show_server_banner = lambda *args, **kwargs: None

        def run_flask():
            # Don't redirect sys.stderr here: it is process-wide and would
            # swallow every traceback printed by other threads.
            self.flask_app.run(
                host="127.0.0.1",
                port=BACKEND_PORT,
                threaded=True,
                use_reloader=False,
            )

        self.flask_thread = threading.Thread(target=run_flask, daemon=True)
        self.flask_thread.start()
        cli.print_info(f"HTTP server started on http://127.0.0.1:{BACKEND_PORT}")

    def save(self):
        """
        Save all Reverie progress -- this includes Reverie's global state as well
        as all the personas.

        Waits for any running step: a step mutates the memory dicts that
        json.dump streams, and meta/scratch must come from the same step.

        INPUT
          None
        OUTPUT
          None
          * Saves all relevant data to the designated memory directory
        """
        with self._step_lock:
            _on_loop(self._save_unlocked)

    def _save_unlocked(self):
        """Write meta and persona state (must hold _step_lock)."""
        # <sim_folder> points to the current simulation folder.
        sim_folder = f"{fs_storage}/{self.sim_code}"

        # Talks still open: the run may stop here
        for group in getattr(self, "active_conversations", {}).values():
            self._store_group(group, ended=False)

        # Save Reverie meta information.
        reverie_meta = dict()
        reverie_meta["fork_sim_code"] = self.fork_sim_code
        reverie_meta["start_date"] = self.start_time.strftime("%B %d, %Y")
        reverie_meta["curr_time"] = self.curr_time.strftime("%B %d, %Y, %H:%M:%S")
        reverie_meta["sec_per_step"] = self.sec_per_step
        reverie_meta["maze_name"] = self.maze.maze_name
        reverie_meta["persona_names"] = list(self.personas.keys())
        reverie_meta["step"] = self.step
        # The feed up to here: a resume cuts feed.jsonl back so the owner's wallet, the
        # open events and the feed agree with the residents saved now
        reverie_meta["feed_n"] = outside.feed_last(sim_folder)
        # Save persona positions directly in meta (avoids needing environment files)
        reverie_meta["persona_tiles"] = {
            name: list(tile) for name, tile in self.personas_tile.items()
        }
        # Save the personas first: meta.json is written last so a failing
        # persona save cannot leave meta (step, time, tiles) ahead of them.
        for persona_name, persona in self.personas.items():
            save_folder = f"{sim_folder}/personas/{persona_name}/bootstrap_memory"
            persona.save(save_folder)

        persist.save_world(sim_folder, money)
        atomic_write_json(f"{sim_folder}/reverie/meta.json", reverie_meta, indent=2)

    def start_path_tester_server(self):
        """
        Starts the path tester server. This is for generating the spatial memory
        that we need for bootstrapping a persona's state.

        To use this, you need to open server and enter the path tester mode, and
        open the front-end side of the browser.

        INPUT
          None
        OUTPUT
          None
          * Saves the spatial memory of the test agent to the path_tester_env.json
            of the temp storage.
        """

        def print_tree(tree):
            def _print_tree(tree, depth):
                dash = " >" * depth

                if isinstance(tree, list):
                    if tree:
                        print(dash, tree)
                    return

                for key, val in tree.items():
                    if key:
                        print(dash, key)
                    _print_tree(val, depth + 1)

            _print_tree(tree, 0)

        # <curr_vision> is the vision radius of the test agent. Recommend 8 as
        # our default.
        curr_vision = 8
        # <s_mem> is our test spatial memory.
        s_mem = dict()

        # The main while loop for the test agent.
        while True:
            try:
                curr_dict = {}
                tester_file = fs_temp_storage + "/path_tester_env.json"
                if os.path.exists(tester_file):
                    with open(tester_file) as json_file:
                        curr_dict = json.load(json_file)
                        os.remove(tester_file)

                    # Current camera location
                    curr_sts = self.maze.sq_tile_size
                    curr_camera = (
                        int(math.ceil(curr_dict["x"] / curr_sts)),
                        int(math.ceil(curr_dict["y"] / curr_sts)) + 1,
                    )
                    curr_tile_det = self.maze.access_tile(curr_camera)

                    # Initiating the s_mem
                    world = curr_tile_det["world"]
                    if curr_tile_det["world"] not in s_mem:
                        s_mem[world] = dict()

                    # Iterating throughn the nearby tiles.
                    nearby_tiles = self.maze.get_nearby_tiles(curr_camera, curr_vision)
                    for i in nearby_tiles:
                        i_det = self.maze.access_tile(i)
                        if (
                            curr_tile_det["sector"] == i_det["sector"]
                            and curr_tile_det["arena"] == i_det["arena"]
                        ):
                            if i_det["sector"] != "":
                                if i_det["sector"] not in s_mem[world]:
                                    s_mem[world][i_det["sector"]] = dict()
                            if i_det["arena"] != "":
                                if i_det["arena"] not in s_mem[world][i_det["sector"]]:
                                    s_mem[world][i_det["sector"]][
                                        i_det["arena"]
                                    ] = list()
                            if i_det["game_object"] != "":
                                if (
                                    i_det["game_object"]
                                    not in s_mem[world][i_det["sector"]][i_det["arena"]]
                                ):
                                    s_mem[world][i_det["sector"]][i_det["arena"]] += [
                                        i_det["game_object"]
                                    ]

                # Incrementally outputting the s_mem and saving the json file.
                print("= " * 15)
                out_file = fs_temp_storage + "/path_tester_out.json"
                with open(out_file, "w") as outfile:
                    outfile.write(json.dumps(s_mem, indent=2))
                print_tree(s_mem)

            except Exception:
                pass

            time.sleep(self.server_sleep * 10)

    def run_steps(self, num_steps):
        """
        Run the simulation for a given number of steps (CLI mode).

        This runs the cognitive pipeline directly. Movements are queued
        for the frontend to poll and display.

        INPUT
          num_steps: Number of simulation steps to run
        OUTPUT
          None
        """
        for i in range(num_steps):
            # Print step header
            cli.print_step_start(self.step, self.curr_time)

            # Build environment data from current backend state
            environment = {}
            for persona_name in self.personas:
                tile = self.personas_tile[persona_name]
                environment[persona_name] = {"x": tile[0], "y": tile[1]}

            # Run one step - movements are queued for frontend
            self._process_step({"environment": environment})

    def open_server(self):
        """
        Open up an interactive terminal prompt that lets you run the simulation
        step by step and probe agent state.
        """
        # Show simulation info
        cli.print_simulation_started(self.sim_code)
        cli.print_sim_info(
            self.sim_code,
            self.fork_sim_code,
            self.curr_time,
            self.step,
            list(self.personas.keys()),
        )

        sim_folder = f"{fs_storage_runs}/{self.sim_code}"

        while True:
            sim_command = cli.get_prompt()
            if not sim_command:
                continue

            try:
                cmd = sim_command.lower().strip()
                parts = sim_command.split()

                # === CONTROL COMMANDS ===
                if cmd in ["f", "fin", "finish", "save", "exit"]:
                    self.save()
                    if cmd != "save":
                        cli.print_success("Simulation saved. Goodbye!")
                        break
                    else:
                        cli.print_success("Simulation saved.")

                elif cmd == "quit":
                    cli.print_warning("Exiting without saving current state...")
                    break

                elif cmd == "discard":
                    cli.print_warning("Discarding simulation and deleting all data...")
                    shutil.rmtree(sim_folder)
                    forget_last_simulation(self.sim_code)
                    break

                elif cmd.startswith("run"):
                    if len(parts) < 2:
                        cli.print_error("Usage: run <number_of_steps>")
                        continue
                    try:
                        int_count = int(parts[-1])
                        start_time = time.time()
                        self.run_steps(int_count)
                        elapsed = time.time() - start_time
                        cli.print_run_complete(int_count, elapsed)
                        cli.print_spent(spent_usd())
                    except ValueError:
                        cli.print_error(f"Invalid step count: {parts[-1]}")

                # === STATUS COMMANDS ===
                elif cmd in ["help", "?"]:
                    cli.print_help()

                elif cmd == "status":
                    cli.print_sim_info(
                        self.sim_code,
                        self.fork_sim_code,
                        self.curr_time,
                        self.step,
                        list(self.personas.keys()),
                    )

                elif cmd == "time":
                    cli.print_info(
                        f"Simulation time: {self.curr_time.strftime('%B %d, %Y, %H:%M:%S')}"
                    )
                    cli.print_info(f"Step: {self.step}")

                elif cmd == "personas":
                    for name in self.personas.keys():
                        persona = self.personas[name]
                        action = persona.scratch.act_description or "idle"
                        cli.print_persona_action(name, action)

                # === PERSONA COMMANDS ===
                elif cmd.startswith("schedule "):
                    name = " ".join(parts[1:])
                    if name in self.personas:
                        print(
                            self.personas[name].scratch.get_str_daily_schedule_summary()
                        )
                    else:
                        cli.print_error(f"Persona '{name}' not found")

                elif cmd.startswith("location "):
                    name = " ".join(parts[1:])
                    if name in self.personas:
                        tile = self.personas[name].scratch.curr_tile
                        addr = self.personas[name].scratch.act_address
                        cli.print_info(f"{name} is at tile {tile}")
                        cli.print_info(f"Location: {addr}")
                    else:
                        cli.print_error(f"Persona '{name}' not found")

                elif cmd.startswith("memory "):
                    name = " ".join(parts[1:])
                    if name in self.personas:
                        p = self.personas[name]
                        cli.print_memory_summary(
                            name,
                            len(p.a_mem.seq_event)
                            if hasattr(p.a_mem, "seq_event")
                            else 0,
                            len(p.a_mem.seq_thought)
                            if hasattr(p.a_mem, "seq_thought")
                            else 0,
                            len(p.a_mem.seq_chat)
                            if hasattr(p.a_mem, "seq_chat")
                            else 0,
                        )
                    else:
                        cli.print_error(f"Persona '{name}' not found")

                elif cmd.startswith("chat "):
                    name = " ".join(parts[1:])
                    if name in self.personas:
                        self.personas[name].open_convo_session("analysis")
                    else:
                        cli.print_error(f"Persona '{name}' not found")

                # === LEGACY COMMANDS (for backwards compatibility) ===
                elif "print persona schedule" in cmd:
                    name = " ".join(parts[-2:])
                    if name in self.personas:
                        print(
                            self.personas[name].scratch.get_str_daily_schedule_summary()
                        )

                elif "print all persona schedule" in cmd:
                    for persona_name, persona in self.personas.items():
                        print(f"\n{persona_name}")
                        print(persona.scratch.get_str_daily_schedule_summary())
                        print("---")

                elif "print current time" in cmd:
                    print(f"{self.curr_time.strftime('%B %d, %Y, %H:%M:%S')}")
                    print(f"steps: {self.step}")

                elif "call -- analysis" in cmd:
                    persona_name = sim_command[len("call -- analysis") :].strip()
                    if persona_name in self.personas:
                        self.personas[persona_name].open_convo_session("analysis")

                elif cmd == "start path tester mode":
                    shutil.rmtree(sim_folder)
                    forget_last_simulation(self.sim_code)
                    self.start_path_tester_server()

                else:
                    cli.print_warning(f"Unknown command: {sim_command}")
                    cli.print_info("Type 'help' for available commands")

            except KeyboardInterrupt:
                print()
                continue
            except Exception as e:
                cli.print_error(str(e))
                if debug:
                    traceback.print_exc()

        # Every way out of the loop (finish, quit, discard) reports the cost
        cli.print_spent(spent_usd())


def load_local_config():
    """Load local config from project root (two levels up from this file)."""
    config_path = os.path.join(
        os.path.dirname(__file__), "..", "..", "local_config.json"
    )
    config_path = os.path.normpath(config_path)
    try:
        with open(config_path, "r") as f:
            return json.load(f), config_path
    except FileNotFoundError:
        # Return default config if file doesn't exist
        return {
            "default_fork": DEFAULT_FORK,
            "last_simulation": None,
        }, config_path


def save_local_config(config, config_path):
    """Save local config to project root."""
    atomic_write_json(config_path, config, indent=2)


def forget_last_simulation(sim_code):
    """Drop a deleted run from local_config so it isn't offered as "continue"."""
    config, config_path = load_local_config()
    if config.get("last_simulation") == sim_code:
        config["last_simulation"] = None
        save_local_config(config, config_path)


def existing_last_simulation(last_sim):
    """Return last_sim only if its run folder still exists (else None)."""
    if last_sim and os.path.exists(f"{fs_storage_runs}/{last_sim}"):
        return last_sim
    return None


def generate_simulation_name(fork_name):
    """Generate a new simulation name based on fork name + timestamp."""
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{fork_name}_{timestamp}"


def pick_simulation(default_fork, last_sim):
    """Return (origin, target). SERVE mode asks nothing: a new run of default_fork."""
    if SERVE:
        return default_fork, generate_simulation_name(default_fork)

    # Show startup menu
    cli.print_startup_menu(default_fork, last_sim)

    choice = input(cli.c("  > ", cli.Colors.BRIGHT_BLACK)).strip().lower()

    if choice in ["c", "continue"] and not last_sim:
        cli.print_warning("No previous simulation to continue; starting a new one.")
        choice = ""

    if choice in ["c", "continue"]:
        target = last_sim
        target_folder = f"{fs_storage_runs}/{target}"
        # Load the existing simulation's meta to get its fork
        meta_file = f"{target_folder}/reverie/meta.json"
        with open(meta_file) as json_file:
            meta = json.load(json_file)
        origin = meta.get("fork_sim_code", default_fork)
        cli.print_info(f"Continuing: {target}")

    elif choice == "custom":
        # Prompt for fork simulation with default
        print(f"\n  Fork from [{cli.c(default_fork, cli.Colors.CYAN)}]: ", end="")
        origin = input().strip()
        if not origin:
            origin = default_fork

        # Prompt for target simulation with auto-generated default
        auto_target = generate_simulation_name(origin)
        print(f"  New name [{cli.c(auto_target, cli.Colors.GREEN)}]: ", end="")
        target = input().strip()
        if not target:
            target = auto_target

    else:
        # Default: start new simulation with auto-generated name
        origin = default_fork
        target = generate_simulation_name(origin)

    return origin, target


def run_server(rs):
    """Serve HTTP; locally also run the CLI, in SERVE mode just keep Flask up."""
    rs.start_http_server()
    if SERVE:
        cli.print_info("Server mode: waiting for the web start (no CLI).")
        rs.flask_thread.join()
    else:
        rs.open_server()


if __name__ == "__main__":
    config, config_path = load_local_config()
    default_fork = config.get("default_fork", DEFAULT_FORK)
    # A run deleted outside `discard` must not be offered as "continue"
    last_sim = existing_last_simulation(config.get("last_simulation"))
    if SERVE:
        rs = open_serve_server(default_fork)
    else:
        origin, target = pick_simulation(default_fork, last_sim)
        rs = ReverieServer(origin, target)

    # Save the simulation name to local config
    config["last_simulation"] = rs.sim_code
    save_local_config(config, config_path)

    run_server(rs)
