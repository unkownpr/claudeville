"""
Claudeville "yaşam skoru": reads a finished simulation run and scores how
alive the village looked, 0-100, with per-dimension evidence. Never calls an
LLM and never writes into the run folder.

Usage:
  python reverie/yasam_olc.py <run_dir> [--log stdout.log] [--json out.json]
                              [--excerpt excerpt.md] [--matrix DIR] [--dreams dreams.log]

Data sources (all optional; a missing source zeroes what depends on it and
prints "veri yok: ..."):
  <run_dir>/reverie/meta.json          sec_per_step, step, curr_time, persona_names
  <run_dir>/movement/<step>.json       per-step {"persona": {name: {movement, description
                                       ("act @ address"), chat, chatting_with, mood, money,
                                       needs?}}, "meta": {curr_time}} = the dict
                                       ReverieServer queues for the frontend
  --log (stdout of reverie.py)         "▶ Step N @ HH:MM", "● Name HH:MM 🙂 act (1.2K)",
                                       "○ Name HH:MM 🙂 act @ addr", "     Name: line",
                                       "💤 Name dreams: ...", "✗ Error: ...", tracebacks
  personas/<n>/bootstrap_memory/       scratch.json (final needs, money, job, temperament,
                                       lifestyle), associative_memory/nodes.json
  <run_dir>/limbic.db                  limbic Store: agents.state.relationships,
                                       events (feelings), snapshots (mood label/pad)
  storage/base/<fork>/personas/...     starting money when no per-step money exists
  --matrix (default static_dirs/assets/<maze>/matrix)  collision + sector map
  --dreams (<run_dir>/dreams.log when the run has one; else this path, default
            reverie/backend_server/dreams.log shared by older runs, filtered by
            persona name and the run's sim-time window)

Common definitions:
  steps: every step seen in movement files or the log. h = sec_per_step/3600.
  asleep(step): action matches SLEEP_RE and not WAKE_RE. awake_h = awake steps * h.
  window(persona): sleep_hours [bed, wake] from temperament, else parsed from
    lifestyle, else 23-07 (noted). Expected asleep inside the window; steps
    within 60 min of bed or wake are not scored (grace).
  Per-persona scores are averaged into the dimension. "n/a" components (the run
  does not cover the situation) are dropped and the rest re-weighted; missing
  data is never n/a, it scores 0.

Dimensions (weight; score 0-100):
 1. Kararlılık / stability (15):
      bad = steps with a failed move, a budget stop, or a persona without entry/action
      s = 100*(1 - bad/steps) - 20*tracebacks - min(40, 2*error_lines), >= 0
      no --log: s = min(s, 50) (tracebacks unverifiable).
      Any traceback caps the TOTAL score at 60.
 2. Hareket / movement (15), needs tiles (movement files):
      per persona awake >= 0.5 h: mobility = min(1, distinct_tiles / clamp(6*awake_h, 6, 40))
      q = max(0, 1 - 10*teleports/max(1,moves) - 5*collision_steps/steps - 0.8*stuck/max(1,walk_steps))
      teleport = Chebyshev distance > 2 between consecutive steps (code moves 1 tile/step,
      no legitimate teleport). stuck = walking action on the same tile for the 3rd+ step
      while not yet in the sector its address names.
      s = 100 * mobility * q. Collision map missing: collision term counts every step.
 3. Günlük ritim / daily rhythm (15), per persona:
      night = share of in-window steps asleep, day = share of out-of-window steps awake;
      sleep = sqrt(night*day) when both observed, else the observed one.
      meal = eating action within 30 min of each meal window fully covered by the run
        (breakfast wake..wake+2.5h, lunch 11:30-14:30, dinner lifestyle hour (else 19) +-1.5h).
      work (job words, an owned place in address/action, or for a student/researcher
        (scratch learned/currently) study words in the action): if >= 2 h of the
        persona's day (wake+1..bed-2, within 08-20) is covered, min(1, work_share/0.15).
      s = 100 * (0.6*sleep + 0.2*meal + 0.2*work), n/a re-weighted.
 4. Etkinlik çeşitliliği / variety & coherence (10), per persona:
      hv = mean over awake sim-hours (>= 15 awake min) of min(1, distinct_actions/2)
      rep = min(1, max(0, longest_identical_awake_action_h - 2) / 3)
      coh = share of stationary (2+ steps same tile) steps whose tile sector equals the
        action address sector (0 when tiles or map are missing)
      s = 100 * hv * (0.7 + 0.3*coh) * (1 - rep)
 5. Sosyal yaşam / social (15):
      pairs = min(1, distinct_pairs / min(C(n,2), ceil(n/2)+1)); part = share of personas
      awake >= 1 h who spoke; vol = min(1, lines/10); tr = Turkish line share;
      uniq = unique (speaker, line) share; resp = share of replies (previous line by another
      speaker within 10 sim-min) that share a word stem, name the partner or answer a "?".
      s = 100*(0.2*pairs + 0.15*part + 0.15*vol + 0.2*tr + 0.15*uniq + 0.15*resp); 0 lines -> 0.
 6. İç dünya / inner life (15), per persona:
      feel = min(1, limbic events in window / max(2, awake_h))
      mood = 1 if >= 2 mood labels in window, else min(1, range(pleasure)/0.05)
             (limbic snapshots; per-step "mood" labels as fallback)
      rel = 1 if any relationship has max(|affection|,|trust|,|resentment|) >= 0.02
      mem = 0.5*min(1, new_nodes/5) + 0.5*min(1, new_thoughts/max(1, awake_h/2))
            (nodes.json entries created inside the run window)
      dream = 1 if a dream is logged for the persona; n/a unless they fell asleep in the run
      s = 100*(0.3*feel + 0.2*mood + 0.2*rel + 0.3*mem [+0.15*dream])
 7. Beden ve para / body & economy (15), per persona:
      varied = a need moved >= 5 from the start (per-step "needs") or from the default
        20/10/10 (final scratch). needs = 0 unless varied, else
        0.2*bounds(0..100) + 0.2*calm(share of needs < 85 at the end) + 0.6*relief
        relief: eating seen if awake_h >= 4, bathroom seen if awake_h >= 3,
        sleeping seen if the run has steps in bed+1 h..wake (each n/a otherwise).
      money = per-step series: 1 income and expense, 0.7 one direction, 0 flat;
              endpoints only (base scratch -> final scratch): 0.6 if changed.
      s = 100 * (0.6*needs + 0.4*money)
 TOTAL = sum(weight * s) / 100, capped at 60 if any traceback was logged.
"""

import argparse
import datetime as dt
import json
import math
import os
import re
import sqlite3
import sys
from collections import defaultdict

WEIGHTS = {
    "stability": 15, "movement": 15, "rhythm": 15, "variety": 10,
    "social": 15, "inner": 15, "body": 15,
}
TITLES = {
    "stability": "Kararlılık", "movement": "Hareket", "rhythm": "Günlük ritim",
    "variety": "Etkinlik çeşitliliği", "social": "Sosyal yaşam",
    "inner": "İç dünya", "body": "Beden ve para",
}
TRACEBACK_CAP = 60
EXCERPT_MAX_BYTES = 40_000
DEFAULT_NEEDS = {"hunger": 20.0, "fatigue": 10.0, "bladder": 10.0}
COLLISION = "32125"  # utils.collision_block_id

# Own word lists on purpose: the measurement must not inherit bugs from the
# persona/needs.py matchers it is meant to check.
SLEEP_RE = re.compile(
    r"\b(sleep(s|ing)?|asleep|nap(s|ping)?|uyuyor|uyumak|uyumaya|uyuyakal|uyuklu"
    r"|uykuda|uykuya|uyku\b|kestiriyor|şekerleme)", re.I)
WAKE_RE = re.compile(r"\b(wak(e|es|ing)|awake|uyan|uyuyamı|can't sleep|cannot sleep)", re.I)
EAT_RE = re.compile(
    r"\b(eat(s|ing)?|breakfast|brunch|lunch|dinner|supper|snack|meal)|yemek|yiyor|yemeğ"
    r"|kahvalt|atıştır|çorba|sandviç", re.I)
STUDENT_RE = re.compile(r"\b(student|researcher|phd)|öğrenci|araştırmacı", re.I)
# Bare "çalışıyor" is also "trying" ("uyumaya çalışıyor"), so only study phrases
STUDY_RE = re.compile(
    r"\b(stud(y|ies|ying)|homework|assignment|essay|thesis|research|lecture|class)\b"
    r"|ödev|makale|araştırma|\bders|çalışmaya|üzerinde çalış|\bnot(lar|ları)|okuyup|okuma", re.I)
BREAK_RE = re.compile(r"yiyip|\bmola|\bbreak\b|uyu", re.I)  # meal/rest that mentions study
BATH_RE = re.compile(r"\b(bathroom|toilet|restroom|lavatory)|tuvalet|lavabo|banyo", re.I)
WALK_RE = re.compile(
    r"\b(walk(s|ing)?|going to|goes to|heading|head(s)? (to|toward|home)|on (his|her|their|the) way"
    r"|commut)|yürü|gidiyor|ilerliyor|yola |yolda|dönüyor", re.I)

TR_CHARS = set("çğıöşüÇĞİÖŞÜ")
TR_WORDS = {
    "ve", "bir", "bu", "şu", "ne", "de", "da", "mi", "mı", "mu", "mü", "çok", "ben", "sen",
    "biz", "siz", "için", "ama", "gibi", "nasıl", "var", "yok", "evet", "hayır", "merhaba",
    "selam", "şey", "iyi", "günaydın", "teşekkür", "teşekkürler", "sağol", "bugün", "neden",
    "hadi", "tamam", "belki", "daha", "kadar", "sonra", "şimdi", "bence", "abi", "hocam",
}
EN_WORDS = {
    "the", "and", "is", "are", "you", "i", "to", "of", "it", "what", "that", "this",
    "with", "have", "was", "for", "hello", "hi", "good", "morning", "thanks", "yes", "no",
}
STOP = TR_WORDS | EN_WORDS

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
STEP_RE = re.compile(r"▶ Step (\d+) @ (\d\d):(\d\d)")
TOKENS_RE = re.compile(r"\s*\(\d+(\.\d+)?K\)\s*$")
DREAM_LOG_RE = re.compile(r"💤 (.+?) dreams: (.*)$")
DREAM_FILE_RE = re.compile(r"^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] ([^:]+): (.*)$")
FAIL_RE = re.compile(r"Persona move failed|Sequential encounter failed|Fatal error")
STORED_RE = re.compile(r"Stored conversation: (.+?) <-> (.+?) \(\d+ lines\)")


# --------------------------------------------------------------------------- utils

def _read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _ts(t):
    """limbic stamps naive sim time with .timestamp() inside the UTC container."""
    return t.replace(tzinfo=dt.timezone.utc).timestamp()


def _norm(text):
    text = (text or "").split(" @ ")[0].strip().lower().rstrip(".… ")
    return re.sub(r"\s+", " ", text)[:50]


def _split_desc(desc):
    desc = desc or ""
    if " @ " in desc:
        act, addr = desc.split(" @ ", 1)
        return act.strip(), addr.strip()
    return desc.strip(), ""


def _asleep(desc):
    return bool(desc) and bool(SLEEP_RE.search(desc)) and not WAKE_RE.search(desc)


def _weighted(parts):
    """parts: [(weight, value or None)]; None = not applicable, re-weighted away."""
    used = [(w, v) for w, v in parts if v is not None]
    total = sum(w for w, _ in used)
    return sum(w * v for w, v in used) / total if total else 0.0


def _pct(v):
    return "-" if v is None else f"%{v * 100:.0f}"


def _mean(values):
    values = list(values)
    return sum(values) / len(values) if values else 0.0


def _hour_to_24(h, ampm):
    h = int(h)
    if ampm == "pm" and h < 12:
        h += 12
    if ampm == "am" and h == 12:
        h = 0
    return h % 24


def _lifestyle_hour(text, pattern):
    m = re.search(pattern + r"\s+(midnight|noon|(\d{1,2})(?::\d\d)?\s*(am|pm)?)", text or "", re.I)
    if not m:
        return None
    word = m.group(1).lower()
    if word == "midnight":
        return 0
    if word == "noon":
        return 12
    return _hour_to_24(m.group(2), (m.group(3) or "").lower())


def _in_window(minute, start_h, end_h):
    span = ((end_h - start_h) % 24) * 60
    return (minute - start_h * 60) % 1440 < span


def _circ_dist(minute, hour):
    d = abs(minute - hour * 60) % 1440
    return min(d, 1440 - d)


# --------------------------------------------------------------------------- loading

class Run:
    def __init__(self, run_dir, log_path=None, matrix_dir=None, dreams_path=None):
        self.dir = os.path.abspath(run_dir)
        self.notes = []
        self.meta = _read_json(f"{self.dir}/reverie/meta.json", {}) or {}
        self.names = list(self.meta.get("persona_names") or [])
        self.sec = int(self.meta.get("sec_per_step") or 10)
        self.h = self.sec / 3600
        self.steps = []  # [{"n", "t", "p": {name: state}, "bad"}]
        self.lines = []  # [{"step", "t", "speaker", "text", "to"}]
        self.dreams = []  # [(t, name, text)]
        self.tracebacks = 0
        self.errors = []
        self.stored_pairs = set()
        self.log_given = bool(log_path)
        self.source = None
        self._load_personas()
        log = self._parse_log(log_path) if log_path else None
        self._load_steps(log)
        self._load_matrix(matrix_dir)
        self._load_dreams(dreams_path)
        self._load_limbic()

    # -- personas -------------------------------------------------------------
    def _load_personas(self):
        self.scratch, self.base, self.nodes = {}, {}, {}
        fork = (self.meta.get("fork_sim_code") or "").removeprefix("base_")
        base_dir = os.path.normpath(f"{self.dir}/../../base/{fork}/personas")
        for name in self.names:
            mem = f"{self.dir}/personas/{name}/bootstrap_memory"
            self.scratch[name] = _read_json(f"{mem}/scratch.json", {}) or {}
            self.nodes[name] = _read_json(f"{mem}/associative_memory/nodes.json", {}) or {}
            self.base[name] = _read_json(f"{base_dir}/{name}/bootstrap_memory/scratch.json", {}) or {}

    def sleep_window(self, name):
        s = self.scratch.get(name) or {}
        sh = (s.get("temperament") or {}).get("sleep_hours")
        if isinstance(sh, (list, tuple)) and len(sh) == 2:
            return int(sh[0]) % 24, int(sh[1]) % 24, "temperament"
        bed = _lifestyle_hour(s.get("lifestyle"), r"bed around")
        wake = _lifestyle_hour(s.get("lifestyle"), r"awakes? up around")
        if bed is not None and wake is not None:
            return bed, wake, "lifestyle"
        return 23, 7, "varsayılan"

    def dinner_hour(self, name):
        h = _lifestyle_hour((self.scratch.get(name) or {}).get("lifestyle"), r"dinner around")
        return 19 if h is None else h

    # -- log --------------------------------------------------------------------
    def _parse_log(self, path):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                raw = f.read().splitlines()
        except OSError:
            self.notes.append(f"log okunamadı: {path}")
            self.log_given = False
            return None
        out = {"headers": [], "actions": defaultdict(dict), "bad": set(), "lines": []}
        step = None
        budget = False
        markers = sorted(((f"● {n} ", n) for n in self.names), key=lambda x: -len(x[0]))
        markers += [(m.replace("●", "○", 1), n) for m, n in markers]
        for line in raw:
            line = ANSI_RE.sub("", line).rstrip()
            m = STEP_RE.search(line)
            if m:
                step = int(m.group(1))
                out["headers"].append((step, int(m.group(2)), int(m.group(3))))
                if budget:
                    out["bad"].add(step)
                continue
            if "Traceback (most recent call last)" in line:
                self.tracebacks += 1
                continue
            if "Budget reached" in line:
                budget = True
                if step is not None:
                    out["bad"].add(step)
            if "✗ Error" in line or FAIL_RE.search(line):
                self.errors.append(line.strip()[:160])
                if step is not None and FAIL_RE.search(line):
                    out["bad"].add(step)
                continue
            m = DREAM_LOG_RE.search(line)
            if m and m.group(1) in self.names:
                out.setdefault("dreams", []).append((step, m.group(1), m.group(2).strip()))
                continue
            m = STORED_RE.search(line)
            if m:
                self.stored_pairs.add(frozenset((m.group(1).strip(), m.group(2).strip())))
                continue
            stripped = line.lstrip()
            hit = next(((mk, n) for mk, n in markers if stripped.startswith(mk)), None)
            if hit and step is not None:
                rest = stripped[len(hit[0]):]
                m = re.match(r"(\d\d:\d\d)\s+(.*)$", rest)
                if m:
                    body = TOKENS_RE.sub("", m.group(2)).strip()
                    if body and body != "(no action)":
                        if body.startswith("(continuing) "):
                            emoji, desc = "", body[len("(continuing) "):]
                        else:
                            first, _, tail = body.partition(" ")
                            if any(ch.isalnum() for ch in first) or not tail:
                                emoji, desc = "", body
                            else:
                                emoji, desc = first, tail
                        act, addr = _split_desc(desc)
                        out["actions"][step][hit[1]] = (act.rstrip(".").rstrip(), addr, emoji)
                continue
            if line.startswith("     ") and ": " in stripped and step is not None:
                speaker, text = stripped.split(": ", 1)
                if speaker in self.names and text.strip():
                    out["lines"].append((step, speaker, text.strip()))
        return out

    # -- steps ----------------------------------------------------------------
    def _time_of(self, n):
        try:
            t0 = dt.datetime.strptime(self.meta["curr_time"], "%B %d, %Y, %H:%M:%S")
        except (KeyError, ValueError):
            return None
        return t0 - dt.timedelta(seconds=(int(self.meta.get("step") or 0) - n) * self.sec)

    def _load_steps(self, log):
        mdir = f"{self.dir}/movement"
        files = []
        if os.path.isdir(mdir):
            files = sorted(int(f[:-5]) for f in os.listdir(mdir)
                           if f.endswith(".json") and f[:-5].isdigit())
        if files:
            self.source = "movement"
            self._steps_from_movement(mdir, files, log)
        elif log and log["headers"]:
            self.source = "log"
            self.notes.append("veri yok: movement/<step>.json (konumlar kayıtlı değil, yalnız log)")
            self._steps_from_log(log)
        else:
            self.notes.append("veri yok: ne movement/<step>.json ne de adım içeren log")
        if log:
            for step, name, text in log.get("dreams", []):
                t = next((s["t"] for s in self.steps if s["n"] == step), None)
                self.dreams.append((t, name, text))
        last = self.steps[-1]["n"] + 1 if self.steps else 0
        if self.steps and int(self.meta.get("step") or 0) < last:
            self.notes.append(
                f"meta.json step={self.meta.get('step')} < son adım {last}: koşu kaydedilmemiş "
                "(save/exit yok), scratch/nodes başlangıç halinde")

    def _steps_from_log(self, log):
        last = {}
        prev_t = None
        for n, hh, mm in log["headers"]:
            t = self._time_of(n)
            if t is None or (t.hour, t.minute) != (hh, mm):
                base = prev_t or dt.datetime(2023, 2, 13)
                t = base.replace(hour=hh, minute=mm, second=0)
                if prev_t and t < prev_t:
                    t += dt.timedelta(days=1)
            prev_t = t
            p = {}
            for name in self.names:
                if name in log["actions"].get(n, {}):
                    last[name] = log["actions"][n][name]
                act, addr, emoji = last.get(name, (None, "", ""))
                p[name] = {"tile": None, "act": act, "addr": addr, "emoji": emoji,
                           "with": None, "mood": None, "money": None, "needs": None}
            bad = n in log["bad"] or any(p[x]["act"] is None for x in self.names)
            self.steps.append({"n": n, "t": t, "p": p, "bad": bad})
        tmap = {s["n"]: s["t"] for s in self.steps}
        self.lines = [{"step": n, "t": tmap.get(n), "speaker": spk, "text": text, "to": None}
                      for n, spk, text in log["lines"]]
        _infer_listeners(self.lines, self.sec)

    def _steps_from_movement(self, mdir, files, log):
        log_bad = log["bad"] if log else set()
        prev_chat = defaultdict(set)
        seen_at = {}
        window = max(5, 600 // self.sec)
        for n in files:
            m = _read_json(f"{mdir}/{n}.json", {}) or {}
            meta = m.get("meta") or {}
            try:
                t = dt.datetime.strptime(meta["curr_time"], "%B %d, %Y, %H:%M:%S")
            except (KeyError, ValueError):
                t = self._time_of(n)
            raw = m.get("persona") or {}
            p, bad = {}, bool(meta.get("budget_exceeded")) or n in log_bad
            for name in self.names:
                e = raw.get(name)
                if not isinstance(e, dict) or not e.get("movement"):
                    bad = True
                    p[name] = {"tile": None, "act": None, "addr": "", "emoji": "", "with": None,
                               "mood": None, "money": None, "needs": None}
                    continue
                act, addr = _split_desc(e.get("description"))
                p[name] = {"tile": tuple(e["movement"][:2]), "act": act, "addr": addr,
                           "emoji": e.get("pronunciatio") or "", "with": e.get("chatting_with"),
                           "mood": e.get("mood"), "money": e.get("money"), "needs": e.get("needs")}
                raw_chat = [x for x in (e.get("chat") or [])
                            if isinstance(x, (list, tuple)) and len(x) >= 2]
                chat = [tuple(x[:2]) for x in raw_chat]
                # Newer runs say whom each line was for: [speaker, line, addressee]
                said_to = {tuple(x[:2]): x[2] for x in raw_chat if len(x) > 2 and x[2]}
                for spk, text in chat:
                    if (spk, text) in prev_chat[name]:
                        continue
                    key = (spk, _norm(text) or text)
                    if key in seen_at and n - seen_at[key] <= window:
                        continue  # same line seen in another participant's copy
                    seen_at[key] = n
                    self.lines.append({"step": n, "t": t, "speaker": spk, "text": text,
                                       "to": None, "holder": name,
                                       "said_to": said_to.get((spk, text))})
                prev_chat[name] = set(chat)
            self.steps.append({"n": n, "t": t, "p": p, "bad": bad})
        by_step = {s["n"]: s for s in self.steps}
        recorded = self._recorded_addressees()
        for ln in self.lines:
            said_to = recorded.get((ln["speaker"], ln["text"])) or ln.get("said_to")
            ln.pop("said_to", None)
            if said_to:
                # "A, B" for a line to several: the first one counts as the listener
                ln["to"], ln["to_all"] = said_to.split(", ")[0], said_to
                continue
            st = by_step[ln["step"]]["p"]
            spk = st.get(ln["speaker"], {})
            to = spk.get("with") if spk else None
            if not to and ln["holder"] != ln["speaker"]:
                to = ln["holder"]
            ln["to"] = to
        _infer_listeners(self.lines, self.sec)
        if not self.lines and log and log["lines"]:
            tmap = {s["n"]: s["t"] for s in self.steps}
            self.lines = [{"step": n, "t": tmap.get(n), "speaker": spk, "text": text, "to": None}
                          for n, spk, text in log["lines"]]
            _infer_listeners(self.lines, self.sec)

    def _recorded_addressees(self):
        """(speaker, line) -> addressee from <run>/conversations.jsonl (one record per talk)."""
        out = {}
        try:
            with open(f"{self.dir}/conversations.jsonl", encoding="utf-8") as f:
                for raw in f:
                    try:
                        rec = json.loads(raw)
                    except ValueError:
                        continue
                    for ln in rec.get("lines") or []:
                        if ln.get("to") and ln.get("speaker") and ln.get("text"):
                            out[(ln["speaker"], ln["text"])] = ln["to"]
        except OSError:
            pass
        return out

    @property
    def start(self):
        return self.steps[0]["t"] if self.steps else None

    @property
    def end(self):
        return self.steps[-1]["t"] + dt.timedelta(seconds=self.sec) if self.steps else None

    # -- matrix -----------------------------------------------------------------
    def _load_matrix(self, matrix_dir):
        self.collision = self.sector = None
        maze = self.meta.get("maze_name") or "the_ville"
        matrix_dir = matrix_dir or os.path.normpath(
            f"{self.dir}/../../../static_dirs/assets/{maze}/matrix")
        info = _read_json(f"{matrix_dir}/maze_meta_info.json")
        try:
            w = int(info["maze_width"])

            def grid(fname):
                with open(f"{matrix_dir}/maze/{fname}", encoding="utf-8") as f:
                    cells = [c.strip() for c in f.read().replace("\n", ",").split(",") if c.strip()]
                return [cells[i:i + w] for i in range(0, len(cells), w)]

            self.collision = grid("collision_maze.csv")
            sectors = {}
            with open(f"{matrix_dir}/special_blocks/sector_blocks.csv", encoding="utf-8") as f:
                for row in f:
                    parts = [x.strip() for x in row.split(",")]
                    if len(parts) >= 3:
                        sectors[parts[0]] = parts[2]
            sm = grid("sector_maze.csv")
            self.sector = [[sectors.get(c, "") for c in row] for row in sm]
        except (TypeError, KeyError, ValueError, OSError):
            self.notes.append(f"veri yok: çarpışma/sektör haritası ({matrix_dir})")

    def is_collision(self, tile):
        if self.collision is None:
            return None
        x, y = tile
        if not (0 <= y < len(self.collision) and 0 <= x < len(self.collision[y])):
            return True
        return self.collision[y][x] == COLLISION

    def sector_of(self, tile):
        if self.sector is None or tile is None:
            return None
        x, y = tile
        if 0 <= y < len(self.sector) and 0 <= x < len(self.sector[y]):
            return self.sector[y][x]
        return None

    # -- dreams / limbic ------------------------------------------------------------
    def _load_dreams(self, path):
        # A run writes its own <run_dir>/dreams.log; the shared file in
        # backend_server mixes runs with identical sim dates
        own = os.path.join(self.dir, "dreams.log")
        path = own if os.path.exists(own) else path or os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "backend_server", "dreams.log")
        if not self.steps or not os.path.exists(path):
            return
        known = {(n, txt[:60]) for _, n, txt in self.dreams}
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                content = f.read()
        except OSError:
            return
        for block in content.split("\n\n"):
            m = DREAM_FILE_RE.match(block.strip())
            if not m or m.group(2) not in self.names:
                continue
            t = dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
            text = m.group(3).strip()
            if self.start <= t <= self.end and (m.group(2), text[:60]) not in known:
                self.dreams.append((t, m.group(2), text))

    def _load_limbic(self):
        self.lim_events = defaultdict(list)
        self.lim_snaps = defaultdict(list)
        self.lim_rels = {}
        self.limbic_ok = False
        path = f"{self.dir}/limbic.db"
        if not os.path.exists(path):
            self.notes.append("veri yok: limbic.db")
            return
        if not self.steps:
            self.notes.append("limbic.db var ama adım yok: koşu zaman penceresi bilinmiyor, okunmadı")
            return
        lo, hi = _ts(self.start) - 1, _ts(self.end) + 1
        try:
            try:
                db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
                db.execute("SELECT 1 FROM agents LIMIT 1")
            except sqlite3.Error:
                db = sqlite3.connect(path)
            # source: manual = a feeling the persona named; observe = a line it
            # heard (kind 'chat'); autonomy = an intent limbic made
            for agent, t, kind, appraisal, source, speaker in db.execute(
                    "SELECT agent, t, kind, appraisal, source, speaker FROM events "
                    "WHERE t BETWEEN ? AND ? ORDER BY t", (lo, hi)):
                ap = json.loads(appraisal or "null") or {}
                self.lim_events[agent].append(
                    (t, kind, ap.get("summary") or "", ap.get("target") or speaker, source))
            for agent, t, data in db.execute(
                    "SELECT agent, t, data FROM snapshots WHERE t BETWEEN ? AND ? ORDER BY t", (lo, hi)):
                self.lim_snaps[agent].append((t, json.loads(data)))
            for agent, state in db.execute("SELECT id, state FROM agents"):
                self.lim_rels[agent] = (json.loads(state) or {}).get("relationships") or {}
            db.close()
            self.limbic_ok = True
        except (sqlite3.Error, ValueError) as e:
            self.notes.append(f"veri yok: limbic.db okunamadı ({e})")

    # -- helpers ------------------------------------------------------------------
    def series(self, name):
        return [(s["n"], s["t"], s["p"][name]) for s in self.steps if name in s["p"]]

    def awake_h(self, name):
        return sum(1 for _, _, st in self.series(name) if not _asleep(st["act"])) * self.h


def _infer_listeners(lines, sec):
    """Listener = the previous other speaker within 10 sim-min (or the next one)."""
    gap = dt.timedelta(minutes=10)
    for i, ln in enumerate(lines):
        if ln.get("to"):
            continue
        for j in list(range(i - 1, -1, -1)) + list(range(i + 1, len(lines))):
            other = lines[j]
            if ln["t"] is None or other["t"] is None or abs(other["t"] - ln["t"]) > gap:
                continue
            if other["speaker"] != ln["speaker"]:
                ln["to"] = other["speaker"]
                break


# --------------------------------------------------------------------------- scoring

def _result(score, evidence, notes=()):
    return {"score": round(max(0.0, min(100.0, score)), 1), "evidence": list(evidence)[:3],
            "notes": list(notes)}


def score_stability(run):
    if not run.steps:
        return _result(0, [], ["veri yok: adım yok"])
    bad = sum(1 for s in run.steps if s["bad"])
    cov = 1 - bad / len(run.steps)
    s = 100 * cov - 20 * run.tracebacks - min(40, 2 * len(run.errors))
    ev = [f"{len(run.steps)} adım ({run.source}), {bad} sorunlu adım, kapsama %{cov * 100:.0f}",
          f"{run.tracebacks} traceback, {len(run.errors)} hata satırı"]
    if run.errors:
        ev.append(f"ilk hata: {run.errors[0][:120]}")
    notes = []
    if not run.log_given:
        s = min(s, 50)
        notes.append("veri yok: stdout log (traceback kontrol edilemedi, en fazla 50)")
    return _result(s, ev, notes)


def _arrived(run, st):
    """Standing in the sector the action names: Turkish "X'e geçip/dönüp Y yapıyor" is the
    activity at the destination, not a walk in progress."""
    parts = (st["addr"] or "").split(":")
    sec = run.sector_of(st["tile"])
    return len(parts) >= 2 and sec is not None and sec.lower() == parts[1].strip().lower()


def score_movement(run):
    if not run.steps or run.source != "movement":
        return _result(0, [], ["veri yok: movement/<step>.json (karo konumları)"])
    per, ev, worst = [], [], None
    for name in run.names:
        ser = [(n, st) for n, _, st in run.series(name) if st["tile"] is not None]
        awake_h = run.awake_h(name)
        if awake_h < 0.5 or not ser:
            continue
        tiles = [st["tile"] for _, st in ser]
        moves = teleports = stuck = walk = 0
        same = 0
        for i, (n, st) in enumerate(ser):
            walking = bool(st["act"] and WALK_RE.search(st["act"]))
            walk += walking
            if i:
                pn, pst = ser[i - 1]
                d = max(abs(st["tile"][0] - pst["tile"][0]), abs(st["tile"][1] - pst["tile"][1]))
                if d:
                    moves += 1
                    if n - pn == 1 and d > 2:
                        teleports += 1
                same = same + 1 if d == 0 else 0
                if walking and same >= 2 and not _arrived(run, st):
                    stuck += 1
        cols = [run.is_collision(t) for t in tiles]
        collisions = len(tiles) if cols[0] is None else sum(1 for c in cols if c)
        distinct = len(set(tiles))
        target = max(6, min(40, 6 * awake_h))
        mobility = min(1, distinct / target)
        q = max(0.0, 1 - 10 * teleports / max(1, moves) - 5 * collisions / len(tiles)
                - 0.8 * stuck / max(1, walk))
        sc = 100 * mobility * q
        per.append(sc)
        ev.append(f"{name}: {distinct} farklı karo, {moves} hamle, ışınlanma {teleports}, "
                  f"duvarda {collisions} adım, takılı {stuck}/{walk} yürüme")
        if worst is None or sc < worst[0]:
            worst = (sc, name)
    if not per:
        return _result(0, [], ["veri yok: uyanık ve konumu olan persona yok"])
    notes = ["çarpışma haritası yok: tüm adımlar duvarda sayıldı"] if run.collision is None else []
    head = [f"ortalama {_mean(per):.0f}; en kötü {worst[1]} {worst[0]:.0f}"]
    return _result(_mean(per), head + ev[:2], notes)


def score_rhythm(run):
    if not run.steps:
        return _result(0, [], ["veri yok: adım yok"])
    per, ev, notes = [], [], []
    for name in run.names:
        ser = run.series(name)
        if not any(st["act"] for _, _, st in ser):
            continue
        bed, wake, src = run.sleep_window(name)
        if src == "varsayılan":
            notes.append(f"{name}: uyku saati yok, 23-07 varsayıldı")
        night = [0, 0]
        day = [0, 0]
        for _, t, st in ser:
            if st["act"] is None:
                continue
            minute = t.hour * 60 + t.minute
            if _circ_dist(minute, bed) <= 60 or _circ_dist(minute, wake) <= 60:
                continue
            asleep = _asleep(st["act"])
            if _in_window(minute, bed, wake):
                night[0] += asleep
                night[1] += 1
            else:
                day[0] += not asleep
                day[1] += 1
        n_acc = night[0] / night[1] if night[1] else None
        d_acc = day[0] / day[1] if day[1] else None
        if n_acc is not None and d_acc is not None:
            sleep = math.sqrt(n_acc * d_acc)
        else:
            sleep = n_acc if n_acc is not None else d_acc
        meal = _meal_score(run, name, ser, wake)
        work = _work_score(run, name, ser, bed, wake)
        sc = 100 * _weighted([(0.6, sleep), (0.2, meal), (0.2, work)])
        per.append(sc)
        ev.append(f"{name} ({bed:02d}-{wake:02d}): gece uyku {_pct(n_acc)}, gündüz uyanık "
                  f"{_pct(d_acc)}, öğün {_pct(meal)}, iş {_pct(work)}")
    if not per:
        return _result(0, [], ["veri yok: persona eylemleri"])
    return _result(_mean(per), ev, notes)


def _meal_score(run, name, ser, wake):
    if not run.steps:
        return None
    windows = []
    day0 = run.start.date()
    for d in range((run.end.date() - day0).days + 1):
        date = dt.datetime.combine(day0 + dt.timedelta(days=d), dt.time())
        b = date + dt.timedelta(hours=wake)
        windows.append((b, b + dt.timedelta(hours=2.5)))
        windows.append((date + dt.timedelta(hours=11.5), date + dt.timedelta(hours=14.5)))
        dn = date + dt.timedelta(hours=run.dinner_hour(name))
        windows.append((dn - dt.timedelta(hours=1.5), dn + dt.timedelta(hours=1.5)))
    pad = dt.timedelta(minutes=30)
    covered = [(a, b) for a, b in windows if a >= run.start and b <= run.end]
    if not covered:
        return None
    hits = sum(1 for a, b in covered
               if any(a - pad <= t <= b + pad and st["act"] and EAT_RE.search(st["act"])
                      for _, t, st in ser))
    return hits / len(covered)


def _is_work(job, st, student=False):
    text = f"{st['act'] or ''} @ {st['addr'] or ''}".lower()
    act = st["act"] or ""
    if student and STUDY_RE.search(act) and not (EAT_RE.search(act) or BREAK_RE.search(act)):
        return True  # "dersten önce yoğurt yiyip" is a meal, not study
    words = job.get("words") or []
    if any(re.search(rf"\b{re.escape(w.lower())}", text) for w in words):
        return True
    return any(place.lower() in text for place in job.get("owns") or [])


def _work_score(run, name, ser, bed, wake):
    sc = run.scratch.get(name) or {}
    job = sc.get("job") or {}
    # job.words are the paid gig (money.py wage); a student's day job is studying
    student = bool(STUDENT_RE.search(f"{sc.get('learned') or ''} {sc.get('currently') or ''}"))
    if not (job.get("words") or job.get("owns") or student):
        return None
    start_h, end_h = max(8, wake + 1), min(20, (bed - 2) % 24 or 22)
    day = [(t, st) for _, t, st in ser
           if st["act"] and start_h * 60 <= t.hour * 60 + t.minute < end_h * 60]
    if len(day) * run.h < 2:
        return None
    share = sum(1 for _, st in day if _is_work(job, st, student)) / len(day)
    return min(1.0, share / 0.15)


def score_variety(run):
    if not run.steps:
        return _result(0, [], ["veri yok: adım yok"])
    per, ev, notes = [], [], []
    if run.source != "movement" or run.sector is None:
        notes.append("veri yok: konum/sektör (uyum bileşeni 0)")
    for name in run.names:
        ser = run.series(name)
        if not any(st["act"] for _, _, st in ser):
            continue
        hours = defaultdict(lambda: [0, set()])
        longest = cur = 0
        prev = None
        checks = ok = 0
        for i, (_, t, st) in enumerate(ser):
            act = _norm(st["act"])
            asleep = _asleep(st["act"])
            bucket = hours[(t.date(), t.hour)]
            if not asleep and act:
                bucket[0] += 1
                bucket[1].add(act)
            cur = cur + 1 if (act and act == prev and not asleep) else (1 if act and not asleep else 0)
            longest = max(longest, cur)
            prev = act
            if i and st["tile"] is not None and st["tile"] == ser[i - 1][2]["tile"]:
                addr = st["addr"] or ""
                parts = addr.split(":")
                if len(parts) >= 2 and "<" not in addr:
                    sec = run.sector_of(st["tile"])
                    if sec is not None:
                        checks += 1
                        ok += sec.lower() == parts[1].strip().lower()
        awake_hours = [b for b in hours.values() if b[0] >= max(1, 900 / run.sec)]
        if not awake_hours:
            continue
        hv = _mean(min(1, len(b[1]) / 2) for b in awake_hours)
        long_h = longest * run.h
        rep = min(1, max(0, long_h - 2) / 3)
        coh = ok / checks if checks else 0.0
        sc = 100 * hv * (0.7 + 0.3 * coh) * (1 - rep)
        per.append(sc)
        ev.append(f"{name}: saatlik çeşitlilik %{hv * 100:.0f}, en uzun aynı eylem {long_h:.1f} sa, "
                  f"konum uyumu {ok}/{checks}")
    if not per:
        return _result(0, [], ["veri yok: uyanık persona eylemi"])
    return _result(_mean(per), ev, notes)


def is_turkish(text):
    words = re.findall(r"[^\W\d_]+", text.lower())
    tr = sum(w in TR_WORDS for w in words)
    en = sum(w in EN_WORDS for w in words)
    if any(ch in TR_CHARS for ch in text):
        return en <= max(2, tr + 1)
    return tr >= 2 and tr > en


def _stems(text):
    return {w[:5] for w in re.findall(r"[^\W\d_]+", text.lower()) if len(w) >= 4 and w not in STOP}


def is_reply(line, prev):
    if prev["text"].rstrip().endswith("?"):
        return True
    first = prev["speaker"].split()[0].lower()
    if first and first in line["text"].lower():
        return True
    return bool(_stems(line["text"]) & _stems(prev["text"]))


def score_social(run):
    lines = [ln for ln in run.lines if ln["speaker"] in run.names]
    if not lines:
        return _result(0, [], ["veri yok: hiç konuşma satırı"])
    n = len(run.names)
    pairs = {frozenset((ln["speaker"], ln["to"])) for ln in lines
             if ln["to"] and ln["to"] != ln["speaker"] and ln["to"] in run.names}
    pairs |= {p for p in run.stored_pairs if len(p) == 2 and p <= set(run.names)}
    target = max(1, min(n * (n - 1) // 2, math.ceil(n / 2) + 1))
    pair_s = min(1, len(pairs) / target)
    awake = [x for x in run.names if run.awake_h(x) >= 1]
    speakers = {ln["speaker"] for ln in lines}
    part = len(speakers & set(awake)) / len(awake) if awake else 0.0
    vol = min(1, len(lines) / 10)
    tr = sum(is_turkish(ln["text"]) for ln in lines) / len(lines)
    uniq = len({(ln["speaker"], _norm(ln["text"]) or ln["text"]) for ln in lines}) / len(lines)
    gap = dt.timedelta(minutes=10)
    replies = refs = 0
    for i, ln in enumerate(lines):
        prev = next((p for p in reversed(lines[:i]) if p["speaker"] != ln["speaker"]), None)
        if prev and ln["t"] and prev["t"] and ln["t"] - prev["t"] <= gap:
            replies += 1
            refs += is_reply(ln, prev)
    resp = refs / replies if replies else 0.0
    sc = 100 * (0.2 * pair_s + 0.15 * part + 0.15 * vol + 0.2 * tr + 0.15 * uniq + 0.15 * resp)
    ev = [f"{len(lines)} satır, {len(pairs)} farklı çift (hedef {target}), konuşan {len(speakers)}/{len(awake)} uyanık",
          f"Türkçe %{tr * 100:.0f}, tekil %{uniq * 100:.0f}, birbirine yanıt {refs}/{replies}"]
    sample = next((ln for ln in lines if ln["to"]), lines[0])
    ev.append(f"örnek: {sample['speaker']} → {sample['to'] or '?'}: {sample['text'][:90]}")
    return _result(sc, ev)


def score_inner(run):
    if not run.steps:
        return _result(0, [], ["veri yok: adım yok"])
    per, ev, notes = [], [], []
    if not run.limbic_ok:
        notes.append("veri yok: limbic.db (duygu/ruh hali/ilişki 0)")
    fell_asleep = _fell_asleep(run)
    for name in run.names:
        awake_h = run.awake_h(name)
        # Only feelings the persona named; heard lines and intents are not feelings
        events = [e for e in run.lim_events.get(name, []) if e[4] == "manual"]
        feel = min(1, len(events) / max(2, awake_h))
        snaps = run.lim_snaps.get(name, [])
        mood = 0.0
        if len(snaps) >= 2:
            labels = {d.get("label") for _, d in snaps}
            ps = [(d.get("mood") or {}).get("p", 0) for _, d in snaps]
            mood = 1.0 if len(labels) >= 2 else min(1, (max(ps) - min(ps)) / 0.05)
        else:
            labels = {st["mood"] for _, _, st in run.series(name) if st["mood"]}
            if len(labels) >= 2:
                mood = 1.0
        rels = run.lim_rels.get(name, {})
        moved = [o for o, r in rels.items() if isinstance(r, dict) and max(
            abs(r.get("affection", 0) or 0), abs(r.get("trust", 0) or 0),
            abs(r.get("resentment", 0) or 0)) >= 0.02]
        rel = 1.0 if moved else 0.0
        new = thoughts = 0
        for node in run.nodes.get(name, {}).values():
            try:
                c = dt.datetime.strptime(node.get("created", ""), "%Y-%m-%d %H:%M:%S")
            except (TypeError, ValueError):
                continue
            if run.start <= c <= run.end:
                new += 1
                thoughts += node.get("type") == "thought"
        mem = 0.5 * min(1, new / 5) + 0.5 * min(1, thoughts / max(1, awake_h / 2))
        dream = None
        if name in fell_asleep:
            dream = 1.0 if any(n == name for _, n, _ in run.dreams) else 0.0
        sc = 100 * _weighted([(0.3, feel), (0.2, mood), (0.2, rel), (0.3, mem), (0.15, dream)])
        per.append(sc)
        ev.append(f"{name}: {len(events)} duygu, ruh hali {'değişti' if mood >= 1 else f'%{mood * 100:.0f}'}, "
                  f"{len(moved)} ilişki, {new} yeni anı ({thoughts} düşünce)"
                  + ("" if dream is None else f", rüya {'var' if dream else 'yok'}"))
    if not any(run.nodes.get(x) for x in run.names):
        notes.append("veri yok: nodes.json boş (anı yok ya da kaydedilmemiş)")
    return _result(_mean(per), ev, notes)


def _fell_asleep(run):
    out = set()
    for name in run.names:
        prev = None
        for _, _, st in run.series(name):
            a = _asleep(st["act"]) if st["act"] else None
            if prev is False and a:
                out.add(name)
                break
            if a is not None:
                prev = a
    return out


def score_body(run):
    if not run.steps:
        return _result(0, [], ["veri yok: adım yok"])
    per, ev, notes = [], [], []
    for name in run.names:
        ser = run.series(name)
        scr = run.scratch.get(name) or {}
        series_needs = [st["needs"] for _, _, st in ser if isinstance(st["needs"], dict)]
        final = series_needs[-1] if series_needs else scr.get("needs")
        varied = False
        if series_needs:
            first = series_needs[0]
            varied = any(abs(nd.get(k, 0) - first.get(k, 0)) >= 5 for nd in series_needs for k in first)
        elif isinstance(final, dict):
            varied = any(abs(final.get(k, v) - v) >= 5 for k, v in DEFAULT_NEEDS.items())
        needs_s = 0.0
        relief = None
        if isinstance(final, dict) and varied:
            bounds = 1.0 if all(0 <= v <= 100 for nd in (series_needs or [final]) for v in nd.values()) else 0.0
            calm = sum(v < 85 for v in final.values()) / max(1, len(final))
            relief = _relief(run, name, ser)
            needs_s = _weighted([(0.2, bounds), (0.2, calm), (0.6, relief)])
        elif not isinstance(final, dict):
            notes.append(f"{name}: veri yok: needs")
        money_series = [st["money"] for _, _, st in ser if isinstance(st["money"], (int, float))]
        if len(money_series) >= 2:
            ups = any(b > a for a, b in zip(money_series, money_series[1:]))
            downs = any(b < a for a, b in zip(money_series, money_series[1:]))
            money_s = 1.0 if ups and downs else (0.7 if ups or downs else 0.0)
            mtxt = f"para {money_series[0]:.0f}→{money_series[-1]:.0f} (gelir {'var' if ups else 'yok'}, gider {'var' if downs else 'yok'})"
        else:
            a, b = (run.base.get(name) or {}).get("money"), scr.get("money")
            money_s = 0.6 if isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) >= 1 else 0.0
            mtxt = f"para {a}→{b} (yalnız uç değerler)"
        sc = 100 * (0.6 * needs_s + 0.4 * money_s)
        per.append(sc)
        ntxt = ", ".join(f"{k} {v:.0f}" for k, v in final.items()) if isinstance(final, dict) else "yok"
        ev.append(f"{name}: ihtiyaçlar [{ntxt}] {'değişti' if varied else 'DEĞİŞMEDİ'}, "
                  f"giderme {_pct(relief)}, {mtxt}")
    return _result(_mean(per), ev, notes)


def _relief(run, name, ser):
    awake_h = run.awake_h(name)
    acts = [st["act"] or "" for _, _, st in ser]
    parts = []
    if awake_h >= 4:
        parts.append(any(EAT_RE.search(a) for a in acts))
    if awake_h >= 3:
        parts.append(any(BATH_RE.search(a) for a in acts))
    bed, wake, _ = run.sleep_window(name)
    night = [st["act"] for _, t, st in ser
             if _in_window(t.hour * 60 + t.minute, (bed + 1) % 24, wake)]
    if night:
        parts.append(any(_asleep(a) for a in night))
    return _mean(parts) if parts else None


SCORERS = {
    "stability": score_stability, "movement": score_movement, "rhythm": score_rhythm,
    "variety": score_variety, "social": score_social, "inner": score_inner, "body": score_body,
}


def measure(run_dir, log_path=None, matrix_dir=None, dreams_path=None):
    run = Run(run_dir, log_path, matrix_dir, dreams_path)
    dims = {k: f(run) for k, f in SCORERS.items()}
    total = sum(WEIGHTS[k] * d["score"] for k, d in dims.items()) / 100
    capped = run.tracebacks > 0 and total > TRACEBACK_CAP
    if run.tracebacks:
        total = min(total, TRACEBACK_CAP)
    return {"run": run.dir, "steps": len(run.steps), "source": run.source,
            "personas": run.names, "dimensions": dims, "total": round(total),
            "traceback_cap": capped, "notes": run.notes}, run


# --------------------------------------------------------------------------- output

def format_report(rep):
    out = [f"Koşu: {rep['run']}  ({rep['steps']} adım, kaynak: {rep['source'] or 'yok'}, "
           f"{len(rep['personas'])} persona)"]
    for note in rep["notes"]:
        out.append(f"  ! {note}")
    for k, d in rep["dimensions"].items():
        out.append(f"[{TITLES[k]}] {d['score']:.0f}/100 (ağırlık {WEIGHTS[k]})")
        out += [f"  - {e}" for e in d["evidence"]]
        out += [f"  ! {n}" for n in d["notes"]]
    if rep["traceback_cap"]:
        out.append(f"  ! traceback var: toplam {TRACEBACK_CAP} ile sınırlandı")
    out.append(f"YAŞAM SKORU: {rep['total']}/100")
    return "\n".join(out)


def build_excerpt(run, rep, max_bytes=EXCERPT_MAX_BYTES):
    for max_acts, max_lines, max_feel in ((6, 40, 8), (4, 20, 5), (3, 10, 3), (2, 5, 2), (1, 3, 1), (1, 1, 0)):
        text = _excerpt(run, rep, max_acts, max_lines, max_feel)
        if len(text.encode("utf-8")) <= max_bytes:
            return text
    data = text.encode("utf-8")[: max_bytes - 40]
    return data.decode("utf-8", errors="ignore") + "\n\n(… kesildi)\n"


def _excerpt(run, rep, max_acts, max_lines, max_feel):
    out = [f"# Claudeville koşu özeti: {os.path.basename(run.dir)}", "",
           f"Ölçüm skoru: {rep['total']}/100. Adım {len(run.steps)}, {run.sec} sn/adım, "
           f"{run.start} → {run.end}.", ""]
    buckets = defaultdict(lambda: {"acts": defaultdict(list), "lines": [], "feel": [], "dream": []})
    for s in run.steps:
        b = buckets[s["t"].replace(minute=0, second=0)]
        for name, st in s["p"].items():
            acts = b["acts"][name]
            key = _norm(st["act"])
            if st["act"] and (not acts or acts[-1][1] != key):
                place = run.sector_of(st["tile"]) or ":".join((st["addr"] or "").split(":")[1:3])
                acts.append((s["t"].strftime("%H:%M"), key, st["act"], place))
    for ln in run.lines:
        if ln["t"]:
            buckets[ln["t"].replace(minute=0, second=0)]["lines"].append(ln)
    for name, evs in run.lim_events.items():
        for t, kind, summary, target, source in evs:
            if kind == "chat":
                continue  # a line heard is already in the dialogue above, not a feeling
            tt = dt.datetime.fromtimestamp(t, dt.timezone.utc).replace(tzinfo=None)
            buckets[tt.replace(minute=0, second=0)]["feel"].append(
                (tt, name, kind, summary, target, source))
    for t, name, text in run.dreams:
        if t:
            buckets[t.replace(minute=0, second=0)]["dream"].append((t, name, text))
    for hour in sorted(buckets):
        b = buckets[hour]
        out.append(f"## {hour:%Y-%m-%d %H}:00")
        for name in run.names:
            acts = b["acts"].get(name) or []
            if not acts:
                continue
            shown = acts[:max_acts]
            parts = [f"{a[0]} {a[2][:90]}" + (f" [{a[3]}]" if a[3] else "") for a in shown]
            more = f" (+{len(acts) - len(shown)})" if len(acts) > len(shown) else ""
            out.append(f"- **{name}**: " + " → ".join(parts) + more)
        if b["lines"]:
            out.append("")
            for ln in b["lines"][:max_lines]:
                to = ln.get("to_all") or ln["to"] or "?"
                out.append(f"> {ln['t']:%H:%M} {ln['speaker']} → {to}: {ln['text']}")
            if len(b["lines"]) > max_lines:
                out.append(f"> (… {len(b['lines']) - max_lines} satır daha)")
        for tt, name, kind, summary, target, source in b["feel"][:max_feel]:
            if source == "observe":  # a line heard, not a feeling
                out.append(f"* {tt:%H:%M} {name} duydu" + (f" ({target})" if target else "")
                           + (f": {summary}" if summary else ""))
                continue
            verb = "hissetti" if source == "manual" else "niyet"
            out.append(f"* {tt:%H:%M} {name} {verb}: {kind}" + (f" ({target})" if target else "")
                       + (f" — {summary}" if summary else ""))
        for t, name, text in b["dream"]:
            out.append(f"* 💤 {t:%H:%M} {name} rüya: {text[:400]}")
        out.append("")
    out.append("## Son durum")
    for name in run.names:
        scr = run.scratch.get(name) or {}
        rels = run.lim_rels.get(name) or {}
        rtxt = ", ".join(f"{o} (sevgi {r.get('affection', 0):.2f}, güven {r.get('trust', 0):.2f})"
                         for o, r in list(rels.items())[:5] if isinstance(r, dict))
        out.append(f"- **{name}**: para {scr.get('money')}, ihtiyaçlar {scr.get('needs')}, "
                   f"ilişkiler: {rtxt or 'yok'}")
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Claudeville yaşam skoru (0-100)")
    ap.add_argument("run_dir")
    ap.add_argument("--log", help="reverie.py stdout log")
    ap.add_argument("--json", help="write the report as JSON")
    ap.add_argument("--excerpt", help="write a markdown transcript excerpt for an LLM judge")
    ap.add_argument("--matrix", help="maze matrix dir (default: next to the storage folder)")
    ap.add_argument("--dreams", help="dreams.log (default: reverie/backend_server/dreams.log)")
    args = ap.parse_args(argv)
    rep, run = measure(args.run_dir, args.log, args.matrix, args.dreams)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=2)
    if args.excerpt:
        with open(args.excerpt, "w", encoding="utf-8") as f:
            f.write(build_excerpt(run, rep))
    print(format_report(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
