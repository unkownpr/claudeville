"""Shared fake model for tests: patches UnifiedPersonaClient._call_model.

The fake sits BELOW the accounting in _send_prompt, so counters, llm_calls.jsonl
and client.last_error behave as in a real run. The older fakes that patch
_send_prompt itself keep working; they skip the accounting.

    with FakeLLM(['{"continuing": true}']) as llm:
        asyncio.run(client.step(...))
    llm.calls  # [(prompt, kind, schema), ...]

Each reply is a str (answer text), a cs.ModelReply, or fail('timeout') for an
injected model fault. `respond(prompt, kind, schema)` may replace the list.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime
import json
import os
import re
import shutil
import socket
import tempfile
from unittest import mock

from persona import visitor
from persona.prompt_template import claude_structure as cs

DEFAULT_USAGE = {"input_tokens": 10, "output_tokens": 5}


def fail(error: str = "timeout") -> cs.ModelReply:
    """A model fault: error is 'timeout' | 'transport' | 'api' | 'context'."""
    return cs.ModelReply("", None, None, error)


class FakeLLM:
    def __init__(self, replies=None, *, respond=None, delay: float = 0.0,
                 context_tokens: int | None = None):
        """replies: answers in order (running out raises AssertionError).
        respond: function (prompt, kind, schema) -> reply, instead of replies.
        delay: seconds each call takes (to overlap calls).
        context_tokens: what a Claude call would leave in _persona_usage."""
        self.replies = list(replies or [])
        self.respond = respond
        self.delay = delay
        self.context_tokens = context_tokens
        self.calls: list[tuple[str, str, object]] = []
        self.personas: list[str] = []
        self.timeouts: list[float] = []
        self.in_flight = 0
        self.max_in_flight = 0
        self._patch = None

    def install(self) -> "FakeLLM":
        cs.llm_reset()
        fake = self

        async def _call_model(client, prompt, timeout, kind, schema):
            return await fake._answer(client, prompt, timeout, kind, schema)

        self._patch = mock.patch.object(cs.UnifiedPersonaClient, "_call_model", _call_model)
        self._patch.start()
        return self

    def uninstall(self) -> None:
        if self._patch is not None:
            self._patch.stop()
            self._patch = None

    def __enter__(self) -> "FakeLLM":
        return self.install()

    def __exit__(self, *exc) -> None:
        self.uninstall()

    async def _answer(self, client, prompt, timeout, kind, schema) -> cs.ModelReply:
        self.calls.append((prompt, kind, schema))
        self.personas.append(client.persona_name)
        self.timeouts.append(timeout)
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            if self.respond is not None:
                item = self.respond(prompt, kind, schema)
            else:
                assert self.replies, f"FakeLLM ran out of replies at call {len(self.calls)}"
                item = self.replies.pop(0)
        finally:
            self.in_flight -= 1
        if isinstance(item, cs.ModelReply):
            reply = item
        else:
            reply = cs.ModelReply(str(item), dict(DEFAULT_USAGE), "stop", None)
        if self.context_tokens is not None and reply.usage:
            cs._persona_usage.setdefault(client.persona_name, {})["context_tokens"] = \
                self.context_tokens
        return reply


# ---------------------------------------------------------------------------
# Hermetic town runner (WP20): a real ReverieServer over a copy of a Çınarlı base,
# with a scripted model that answers every kind of call from the resident's own shifts.
# ---------------------------------------------------------------------------

N6 = "base_cinarli_n6"
N16 = "base_cinarli_n16"
TUESDAY = "December 8, 2026, 05:00:00"  # every shift of the 6-resident set runs on a Tuesday

DIARY_TEXT = ("Bugün işlerimi yaptım ve akşam eve döndüm. Biraz yorgunum ama içim rahat. "
              "Yarın yine erkenden kalkıp işime gideceğim.")
DREAM_TEXT = "Uzun bir yoldan geçiyordum ve ağaçların altında bir ses beni çağırıyordu."


def tr_reply(name: str) -> str:
    """The visitor answer the scripted residents give (Turkish, under 200 characters)."""
    return f"Merhaba, hoş geldin! Ben {name.split()[0]}, buyur, sana nasıl yardımcı olabilirim?"


class TownRun:
    """Çınarlı on a temporary run folder; nothing touches storage/runs, the network, Claude or MLX.

        with TownRun() as town:
            town.step(200)            # 200 steps (one POST /simulate batch's loop, no autosave)
            town.server, town.llm, town.client, town.run_dir

    The model is FakeLLM at _call_model (provider 'claude' or 'openai'), or with http=True
    the real openai path over a faked llm_openai._http (town.requests keeps every body).
    `override(prompt, kind, schema, name)` may return a reply for one call, None for the
    scripted answer. town.probe_ok is what the (faked) local model probe answers.
    Close removes the temporary folder.
    """

    def __init__(self, base: str = N6, sim_code: str = "e2e", *, provider: str = "claude",
                 http: bool = False, start: str | None = TUESDAY, sec_per_step: int | None = None):
        self.base, self.sim_code = base, sim_code
        self.provider = "openai" if http else provider
        self.http = http
        self.start = start
        self.sec_per_step = sec_per_step
        self.override = None
        self.probe_ok = True
        self.requests: list[dict] = []
        self.skips: list[dict] = []  # nights skipped by step(): from, to, step, diary_owed
        self.errors: list[str] = []  # what cli.print_error was told (a failed move, a failed save)
        self.llm = None
        self.server = None
        self._stack = contextlib.ExitStack()
        self.tmp = tempfile.mkdtemp(prefix="kasaba-e2e-")
        self._stack.callback(shutil.rmtree, self.tmp, True)
        try:
            self._install()
            self.server = self._open()
        except BaseException:
            self.close()
            raise

    # -- lifecycle -----------------------------------------------------------
    def __enter__(self) -> "TownRun":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        self._stack.close()

    @property
    def run_dir(self) -> str:
        return os.path.join(self.tmp, "runs", self.server.sim_code if self.server else self.sim_code)

    def _install(self) -> None:
        import reverie
        from persona import emotions, money, places
        from persona.prompt_template import claude_structure as cs
        from persona.prompt_template import llm_openai

        runs, temp = os.path.join(self.tmp, "runs"), os.path.join(self.tmp, "temp")
        os.makedirs(runs)
        os.makedirs(temp)
        self.cs, self.reverie = cs, reverie
        for d in (cs._persona_clients, cs._persona_locks, cs._persona_usage,
                  cs._persona_initialized, cs._session_cost_seen, cs._compacted_at):
            d.clear()
        patches = [
            mock.patch.object(reverie, "fs_storage_runs", runs),
            mock.patch.object(reverie, "fs_storage", runs),
            mock.patch.object(reverie, "fs_temp_storage", temp),
            mock.patch.object(reverie, "SERVE", True),
            mock.patch.object(reverie, "LLM_PROBE_WAIT", 0),
            mock.patch.object(reverie, "over_budget", lambda: False),
            mock.patch.object(reverie.cli, "print_error", lambda *a, **k: self.errors.append(a[0] if a else "")),
            mock.patch.object(cs, "over_budget", lambda: False),
            mock.patch.object(cs, "ClaudeSDKClient"),
            mock.patch.object(cs, "PROVIDER", self.provider),
            mock.patch.object(cs, "LLM_CTX", 16384),
            mock.patch.object(cs, "LLM_BASE_URL", "http://fake-model/v1"),
            mock.patch.object(cs, "LLM_MODEL", "fake/model"),
            mock.patch.object(cs, "DEBUG_VERBOSITY", 0),
            mock.patch.object(cs, "_run_dir", None),
            mock.patch.object(emotions, "_store", None),
            mock.patch.object(emotions, "_minds", {}),
            mock.patch.object(emotions, "DB_PATH", ":memory:"),
            mock.patch.dict(money.OWNERS, {}, clear=True),
            mock.patch.dict(money.TILLS, {}, clear=True),
            mock.patch.dict(money._pending_income, {}, clear=True),
            mock.patch.dict(money._guests, {}, clear=True),
            mock.patch.object(places, "_active", places.Registry()),
            mock.patch.object(cs, "_dreams_path", lambda: None),
        ]
        if self.http:
            patches.append(mock.patch.object(llm_openai, "_http", self._http))
        elif self.provider == "openai":
            patches.append(mock.patch.object(cs, "llm_probe", lambda: (self.probe_ok, "" if self.probe_ok
                                                                           else "Yerel model kapalı.")))
        for p in patches:
            self._stack.enter_context(p)
        if not self.http:
            self.llm = FakeLLM(respond=self._respond)
            self.llm.install()
            self._stack.callback(self.llm.uninstall)
        cs.llm_reset()

    def _open(self):
        server = self.reverie.ReverieServer(self.base, self.sim_code)
        if self.start and server.step == 0:
            server.curr_time = datetime.datetime.strptime(self.start, self.reverie.TIME_FMT)
        if self.sec_per_step:
            server.sec_per_step = self.sec_per_step
        self._index(server)
        self._sessions(server)
        return server

    def reopen(self):
        """A new server over the same run folder (a restart): the saved state continues."""
        self.server = self.reverie.open_serve_server(self.base)
        self._index(self.server)
        self._sessions(self.server)
        return self.server

    def _sessions(self, server) -> None:
        """Claude only: a live (fake) SDK session per resident, so the initial prompt goes
        once per session as in a real run, not at every step."""
        if self.provider == "claude":
            for name in server.personas:
                self.cs._persona_clients.setdefault(name, mock.AsyncMock())

    def _index(self, server) -> None:
        """arena -> objects of every sector, from the maze (the scripted model's map)."""
        self._map: dict[str, dict[str, list[str]]] = {}
        for key in server.maze.address_tiles:
            parts = key.split(":")
            if len(parts) >= 3:
                self._map.setdefault(parts[1], {}).setdefault(parts[2], [])
                if len(parts) >= 4 and parts[3] not in self._map[parts[1]][parts[2]]:
                    self._map[parts[1]][parts[2]].append(parts[3])

    @property
    def client(self):
        return self.server.flask_app.test_client()

    # -- the web API, as the page uses it -------------------------------------
    start_id = None

    def start_web(self):
        """POST /start; the start id the other routes need is kept. Returns the response."""
        resp = self.client.post("/start", json={})
        if resp.status_code == 200:
            self.start_id = resp.get_json()["start_id"]
        return resp

    def post(self, path: str, body=None):
        headers = {self.reverie.START_ID_HEADER: self.start_id} if self.start_id else {}
        return self.client.post(path, json=body if body is not None else {}, headers=headers)

    def outside(self, **cmd):
        """POST /outside with the command; returns the response. A spoken line ("say") needs
        the owner's body beside the resident (outside._say_check): it walks to their tile first
        (a walk in the feed, so a restart keeps it)."""
        tile = self.server.personas_tile.get(cmd.get("name")) if cmd.get("type") == "say" else None
        desk = self.server._get_desk() if tile else None
        if tile and desk.visitor.get("tile") != list(tile):
            desk.visitor["tile"] = list(tile)
            desk.feed_add({"type": "walk", "x": tile[0], "y": tile[1]})
        return self.post("/outside", cmd)

    def feed(self, after: int = 0) -> dict:
        return self.client.get(f"/feed?after={after}").get_json()

    def feed_items(self, kind: str, after: int = 0) -> list[dict]:
        return [i for i in self.feed(after)["items"] if i["type"] == kind]

    # -- stepping ------------------------------------------------------------
    def step(self, count: int = 1) -> list:
        """Run `count` steps as /simulate does (positions from the server's own tiles);
        returns what each step produced. Autosave is the hourly one of _end_step."""
        out = []
        server = self.server
        with server._step_lock:
            for _ in range(count):
                environment = {name: {"x": tile[0], "y": tile[1]}
                               for name, tile in server.personas_tile.items()}
                owed = any(getattr(p.scratch, "diary_pending", None) for p in server.personas.values())
                moved = server._process_step_unlocked({"environment": environment})
                skipped = (moved.get("meta") or {}).get("skipped_night")
                if skipped:
                    self.skips.append({**skipped, "step": server.step, "diary_owed": owed})
                out.append(moved)
        return out

    def step_to(self, when: datetime.datetime, limit: int = 20000) -> int:
        """Step until the clock reaches `when`; returns the steps taken (limit: AssertionError)."""
        taken = 0
        while self.server.curr_time < when:
            assert taken < limit, f"clock stuck at {self.server.curr_time} after {taken} steps"
            self.step(1)
            taken += 1
        return taken

    # -- the scripted model --------------------------------------------------
    def _persona(self, name: str):
        return self.server.personas[name]

    @staticmethod
    def _shifts(scratch, when):
        """[(from_minute, to_minute, sector)] of the shifts the resident works on `when`'s day."""
        def minute(text):
            return int(text[:2]) * 60 + int(text[3:])

        return [(minute(s["from"]), minute(s["to"]), s["at"])
                for s in (scratch.job or {}).get("shifts") or []
                if when.weekday() in (s.get("days") or range(7))]

    def _day(self, scratch, when):
        """minute of the day -> (kind, sector): the resident's own shifts, bed and home."""
        shifts = self._shifts(scratch, when)
        bed, wake = ((scratch.temperament or {}).get("sleep_hours") or (22, 7))[:2]
        home = (scratch.living_area or "").split(":")[1]

        def at(m):
            for a, b, place in shifts:
                if a <= m < b:
                    return "work", place
            if (bed * 60 <= m or m < wake * 60) if bed > wake else bed * 60 <= m < wake * 60:
                return "sleep", home
            if not shifts and 10 * 60 <= m < 12 * 60:
                return "walk", "Arasta"
            return "home", home

        return at

    def shift_window(self, name: str, when: datetime.datetime | None = None):
        """(start, end, sector) of the shift the resident is on at `when` (default: the
        clock), else None."""
        when = when or self.server.curr_time
        midnight = when.replace(hour=0, minute=0, second=0, microsecond=0)
        minute = when.hour * 60 + when.minute
        for a, b, place in self._shifts(self._persona(name).scratch, when):
            if a <= minute < b:
                return (midnight + datetime.timedelta(minutes=a),
                        midnight + datetime.timedelta(minutes=b), place)
        return None

    def _location(self, scratch, kind, sector):
        arenas = self._map.get(sector, {})
        if kind == "sleep" or sector in (scratch.living_area or ""):
            arena = (scratch.living_area or "").split(":")[2]
            wanted = ("yatak",) if kind == "sleep" else ("masası", "oturma")
        else:
            arena = next((a for a in arenas if not re.search(r"tuvalet|banyo|boş|oda\b", a)),
                         next(iter(arenas), ""))
            wanted = ("tezgâh", "kürsü", "sıra", "oturma", "bahçe", "")
        objects = arenas.get(arena, [])
        thing = next((o for w in wanted for o in objects if w in o), objects[0] if objects else "")
        return {"sector": sector, "arena": arena, "object": thing}

    def _step_json(self, name: str, prompt: str) -> str:
        persona = self._persona(name)
        scratch, now = persona.scratch, persona.scratch.curr_time
        if visitor.in_prompt(prompt):
            return json.dumps({"continuing": True, "visitor_reply": tr_reply(name),
                               "social": {"wants_to_talk": False, "target": None,
                                          "conversation_line": None}}, ensure_ascii=False)
        at = self._day(scratch, now)
        minute = now.hour * 60 + now.minute
        kind, sector = at(minute)
        until = minute + 1
        while until < minute + 1440 and at(until % 1440) == (kind, sector):
            until += 1
        words = {"work": f"{sector} içinde vardiyada çalışıyor",
                 "sleep": "yatağına uzanıp uykuya dalıyor",
                 "walk": "Arasta'da yürüyüş yapıyor",
                 "home": "evinde kendi işleriyle uğraşıyor"}
        emoji = {"work": "🛠️", "sleep": "😴", "walk": "🚶", "home": "🏠"}
        return json.dumps({
            "continuing": False,
            "action": {"description": words[kind], "duration_minutes": max(5, until - minute),
                       "location": self._location(scratch, kind, sector), "emoji": emoji[kind],
                       "event": [name, "is", words[kind]]},
            "social": {"wants_to_talk": False, "target": None, "conversation_line": None},
            "thoughts": [], "feelings": []}, ensure_ascii=False)

    def _plan_json(self, name: str) -> str:
        persona = self._persona(name)
        scratch, now = persona.scratch, persona.scratch.curr_time
        at = self._day(scratch, now)
        wake = int(((scratch.temperament or {}).get("sleep_hours") or (22, 7))[1])
        words = {"work": "vardiyada çalışıyor", "sleep": "uyuyor", "walk": "Arasta'da yürüyüş yapıyor",
                 "home": "evinde kendi işleriyle uğraşıyor"}
        blocks: list[list] = []
        for minute in range(1440):
            kind, sector = at(minute)
            label = f"{sector} içinde {words[kind]}" if kind == "work" else words[kind]
            if blocks and blocks[-1][0] == label:
                blocks[-1][1] += 1
            else:
                blocks.append([label, 1])
        return json.dumps({"wake_up_hour": wake, "daily_goals": ["işlerini aksatmadan bitirmek"],
                           "schedule": [{"activity": a, "duration_minutes": d} for a, d in blocks]},
                          ensure_ascii=False)

    def _respond(self, prompt: str, kind: str, schema):
        name = self.llm.personas[-1]
        if self.override is not None:
            reply = self.override(prompt, kind, schema, name)
            if reply is not None:
                return reply
        return self.scripted(prompt, kind, name)

    def scripted(self, prompt: str, kind: str, name: str) -> str:
        """The scripted answer for one call."""
        if kind == "plan":
            return self._plan_json(name)
        if kind == "diary":
            return DIARY_TEXT
        if kind == "text":
            return DREAM_TEXT
        return self._step_json(name, prompt)

    def _http(self, method: str, url: str, body, timeout):
        """llm_openai._http: the model list, then chat completions answered by the script."""
        if method == "GET":
            return 200, {"data": [{"id": "fake/model", "context_length": 16384}]}
        self.requests.append(body)
        system = body["messages"][0]["content"]
        found = re.search(r"^Name: (.+)", system, re.M)
        name = found.group(1).strip() if found else None
        schema = ((body.get("response_format") or {}).get("json_schema") or {}).get("schema") or {}
        props = schema.get("properties", {})
        kind = "step" if "continuing" in props else "plan" if "wake_up_hour" in props else \
            "diary" if body.get("max_tokens") == 600 else "text"
        prompt = body["messages"][-1]["content"]
        if name is None:  # the probe's warm-up call: no resident
            text = json.dumps({"continuing": True})
        else:
            reply = self.override(prompt, kind, schema, name) if self.override else None
            if isinstance(reply, cs.ModelReply):  # an injected fault, as the wire shows it
                if reply.error == "timeout":
                    raise socket.timeout("injected")
                if reply.error == "transport":
                    raise ConnectionRefusedError("injected")
                return 500, {"error": "injected"}
            text = self.scripted(prompt, kind, name) if reply is None else str(reply)
        return 200, {"choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": 20, "completion_tokens": 8}}

