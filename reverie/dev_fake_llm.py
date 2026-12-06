"""Dev tool: the real web backend on a fake OpenAI-compatible model (no Claude, no MLX, no network).

Starts a tiny /v1 server on 127.0.0.1:FAKE_LLM_PORT inside this process, points the openai
provider at it and runs reverie in web mode (SERVE=1). Answers come from the scripted town
of tests/fakes.TownRun (shifts, sleep, plans, diaries); on top of that residents meet at the
tea house at noon and talk to whoever is near, so bubbles and feelings show on the page.

    make sahte            # see the Makefile for name/port parameters
"""

from __future__ import annotations

import collections
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("FAKE_LLM_PORT") or 11999)
BACKEND = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backend_server")

os.environ["CLAUDEVILLE_SERVE"] = "1"
os.environ["CLAUDEVILLE_LLM_PROVIDER"] = "openai"
os.environ["CLAUDEVILLE_LLM_BASE_URL"] = f"http://127.0.0.1:{PORT}/v1"
os.environ["CLAUDEVILLE_LLM_MODEL"] = "fake/model"
os.chdir(BACKEND)
sys.path.insert(0, BACKEND)

import reverie  # noqa: E402  (reads the env above at import)
from persona import visitor  # noqa: E402
from persona.prompt_template import llm_openai  # noqa: E402

_real_http = llm_openai._http
from tests.fakes import TownRun  # noqa: E402  (the tests package blocks the network ...)

llm_openai._http = _real_http  # ... but this server is the network the backend must reach

LINES = ["Günaydın, nasılsın bugün?", "Çayın tadı bugün çok güzel olmuş.",
         "Akşam meydana uğrayacak mısın?", "Dün gece yağmur hiç durmadı, değil mi?"]
_calls = collections.Counter()


class FakeTown(TownRun):
    """TownRun's scripted model over a live server (no temp folder, no patches)."""

    def __init__(self, server):  # noqa: D107 - TownRun.__init__ builds a test town; not here
        self.server, self.override, self.requests = server, self._override, collections.deque(maxlen=50)
        self._index(server)

    def _override(self, prompt, kind, schema, name):
        if kind != "step" or visitor.in_prompt(prompt):
            return None
        data = json.loads(self.scripted(prompt, kind, name))
        props = schema.get("properties", {})
        now = self._persona(name).scratch.curr_time
        sectors = props["action"]["properties"]["location"]["properties"]["sector"].get("enum") or []
        meet = next((s for s in sectors if "Kıraathane" in s), None)
        if data.get("action") and meet and 12 <= now.hour < 14 and "uyku" not in data["action"]["description"]:
            data["action"].update(description="kıraathanede arkadaşlarıyla oturuyor", emoji="🍵",
                                  duration_minutes=20, location=self._location(self._persona(name).scratch,
                                                                                "walk", meet))
        near = [n for n in props["social"]["properties"]["target"].get("enum") or [] if n]
        _calls[name] += 1
        if near and _calls[name] % 2:
            line = LINES[_calls[name] % len(LINES)]
            data["social"] = {"wants_to_talk": True, "target": near[0], "conversation_line": line}
            events = props["feelings"]["items"]["properties"]["event"]["enum"]
            event = next((e for e in events if "social" in e or "talk" in e), events[0])
            data["feelings"] = [{"event": event, "summary": f"{near[0]} ile sohbet etti",
                                 "valence": 0.6, "intensity": 0.5, "agency": "other", "target": near[0]}]
        return json.dumps(data, ensure_ascii=False)


town: FakeTown | None = None


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body):
        raw = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self._send(200, {"data": [{"id": "fake/model", "context_length": 16384}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        try:
            status, answer = town._http("POST", self.path, body, None)
        except Exception as e:  # a script gap shows as a model fault, not a dead server
            status, answer = 500, {"error": repr(e)}
        self._send(status, answer)

    def log_message(self, *args):
        pass


def main():
    global town
    httpd = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    rs = reverie.open_serve_server(reverie.DEFAULT_FORK)
    town = FakeTown(rs)
    reverie.run_server(rs)


if __name__ == "__main__":
    main()
