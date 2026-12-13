"""
Original Author: Joon Sung Park (joonspk@stanford.edu)
Heavily modified for Claudeville (Claude CLI port)

File: views.py
"""

import datetime
import json
import os

import requests
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_exempt

# Backend server URL
BACKEND_URL = "http://127.0.0.1:5000"

# Flask /simulate runs the whole batch inline (up to 10 steps, each with
# Claude calls that may take 120 s) before it answers; a shorter read timeout
# reports 504 while the backend is still stepping.
SIMULATE_TIMEOUT = (5, 1800)

# Start gate: the sim makes no Claude call until the user presses Başlat. The
# backend's /start answers with a start_id; it is sent on every call that
# needs a started sim, so a cookie from before a restart or a stop is refused.
START_ID_HEADER = "X-Start-Id"
# A resident-set switch copies the base and loads every persona
START_TIMEOUT = (5, 60)


def _locked_reply():
    return JsonResponse(
        {"status": "locked", "message": "Simülasyon başlatılmadı."}, status=403
    )


def _started_post(request, path, payload=None, timeout=5, method="POST"):
    """POST (or GET) to the backend for a visitor who started the sim, with its start_id."""
    if not request.session.get("started"):
        return _locked_reply()
    headers = {START_ID_HEADER: request.session.get("start_id", "")}
    try:
        if method == "GET":
            response = requests.get(f"{BACKEND_URL}{path}", timeout=timeout, headers=headers)
        else:
            response = requests.post(f"{BACKEND_URL}{path}", json=payload, timeout=timeout, headers=headers)
    except requests.Timeout:
        return JsonResponse({"error": "Backend timeout"}, status=504)
    except requests.RequestException:
        return JsonResponse({"error": "Backend not reachable"}, status=502)
    if response.status_code == 403:
        # Old start: the backend restarted or the sim was stopped meanwhile
        request.session["started"] = False
        request.session.pop("start_id", None)
        return _locked_reply()
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        return JsonResponse({"error": "Bad backend reply"}, status=502)
    return JsonResponse(body, status=response.status_code)


def _json_body(request):
    """Request body as a dict ({} if missing or not a JSON object)."""
    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


# =============================================================================
# API Endpoints (New HTTP-based communication)
# =============================================================================


@csrf_exempt
def api_movements(request):
    """
    Poll for pending movements from backend.
    Frontend calls this to get movement data to animate.
    Backend (CLI) drives simulation and queues movements.
    """
    try:
        response = requests.get(f"{BACKEND_URL}/movements", timeout=5)
        response.raise_for_status()
        return JsonResponse(response.json())
    except requests.Timeout:
        return JsonResponse({"error": "Backend timeout"}, status=504)
    except requests.ConnectionError:
        return JsonResponse({"error": "Backend not running"}, status=502)
    except requests.RequestException as e:
        return JsonResponse({"error": str(e)}, status=502)


def api_status(request):
    """Get current simulation status from backend."""
    try:
        response = requests.get(f"{BACKEND_URL}/status", timeout=5)
        response.raise_for_status()
        return JsonResponse(response.json())
    except requests.RequestException as e:
        return JsonResponse({"error": str(e)}, status=502)


def api_save(request):
    """Save simulation state via backend (started visitors only: it writes all memory)."""
    if request.method != "POST":
        return JsonResponse({"error": "POST required"}, status=405)
    return _started_post(request, "/save", timeout=30)


def api_start(request):
    """Unlock the backend for this visitor with the chosen resident set and spend limit.

    The backend checks them (an allow-listed base key, a number in range, a boolean, the
    model settings); only these fields are passed on. fresh=true opens a new town.
    """
    if request.method != "POST":
        return JsonResponse({"error": "POST required"}, status=405)
    data = _json_body(request)
    payload = {"base": data.get("base"), "budget_usd": data.get("budget_usd")}
    if "fresh" in data:
        payload["fresh"] = data["fresh"]
    if isinstance(data.get("llm"), dict):  # model settings: checked by the backend
        payload["llm"] = data["llm"]
    try:
        response = requests.post(f"{BACKEND_URL}/start", json=payload, timeout=START_TIMEOUT)
        body = response.json()
    except (requests.RequestException, ValueError):
        response, body = None, None
    if response is None or not isinstance(body, dict):
        return JsonResponse(
            {"status": "error", "message": "Simülasyon sunucusuna ulaşılamadı."}, status=502
        )
    if response.status_code != 200:
        # 400 (bad base or limit) and 409 (run already stepped) carry their reason
        return JsonResponse(body, status=response.status_code)
    start_id = body.get("start_id")
    if not isinstance(start_id, str) or not start_id:
        return JsonResponse(
            {"status": "error", "message": "Simülasyon sunucusuna ulaşılamadı."}, status=502
        )
    request.session["started"] = True
    request.session["start_id"] = start_id
    answer = {"status": "ok", "started": True, "reload": bool(body.get("reload"))}
    # the server ran on its own model instead of the picked one: the page says so and keeps it
    if isinstance(body.get("notice"), str) and isinstance(body.get("local_model"), str):
        answer.update(notice=body["notice"], local_model=body["local_model"])
    return JsonResponse(answer)


def api_budget(request):
    """Change the running start's spend limit (only the visitor who started it)."""
    if request.method != "POST":
        return JsonResponse({"error": "POST required"}, status=405)
    return _started_post(request, "/budget", {"budget_usd": _json_body(request).get("budget_usd")})


def api_stop(request):
    """Lock the backend again (only a visitor who started it may stop it)."""
    if request.method != "POST":
        return JsonResponse({"error": "POST required"}, status=405)
    reply = _started_post(request, "/stop")
    if request.session.get("started"):
        request.session["started"] = False
        request.session.pop("start_id", None)
    return reply


def api_simulate(request):
    """Request simulation steps from backend."""
    if request.method != "POST":
        return JsonResponse({"error": "POST required"}, status=405)
    return _started_post(request, "/simulate", _json_body(request), SIMULATE_TIMEOUT)


OUTSIDE_TYPES = ("say", "give", "order", "event", "event_cancel", "show", "weather", "block", "prop", "move",
                 "break", "shift", "undo", "clear", "power",
                 "enter", "walk", "leave", "phone")


def api_outside(request):
    """Pass an owner action (say, ...) to the backend (started visitors only). Only the known
    action types go on; the backend checks every field."""
    if request.method != "POST":
        return JsonResponse({"error": "POST required"}, status=405)
    body = _json_body(request)
    if not isinstance(body, dict) or body.get("type") not in OUTSIDE_TYPES:
        return JsonResponse({"error": "Bilinmeyen eylem.", "message": "Bilinmeyen eylem."}, status=400)
    return _started_post(request, "/outside", body)


BAGIS_FIELDS = {"platform", "video", "kanal", "acik", "soylenti", "sor"}
BAGIS_DENEME_FIELDS = {"ad", "tutar", "para", "mesaj", "platform", "tur"}
BAGIS_CURRENCIES = ("TRY", "USD", "EUR", "GBP")
# Same lists as bagis.PLATFORMS and bagis.TURLER (the Django process does not import the backend)
BAGIS_PLATFORMS = ("youtube", "twitch", "kick", "tiktok")
BAGIS_TURLER = ("sohbet", "bagis", "abone", "hediye")


def _bad_field():
    return JsonResponse({"error": "Geçersiz alan.", "message": "Geçersiz alan."}, status=400)


def api_bagis(request):
    """Live stream readers: GET reads the state, POST {platform, video | kanal, acik} sets one and
    {soylenti, sor} the viewer-text switches (started visitors only). Unknown fields are refused here; the
    backend checks the values."""
    if request.method == "GET":
        return _started_post(request, "/bagis", method="GET")
    if request.method != "POST":
        return JsonResponse({"error": "GET or POST required"}, status=405)
    data = _json_body(request)
    if not set(data) <= BAGIS_FIELDS:
        return _bad_field()
    if "platform" in data and data["platform"] not in BAGIS_PLATFORMS:
        return _bad_field()
    for k in ("video", "kanal"):
        if k in data and (not isinstance(data[k], str) or len(data[k]) > 200):
            return _bad_field()
    if any(k in data and not isinstance(data[k], bool) for k in ("acik", "soylenti", "sor")):
        return _bad_field()
    return _started_post(request, "/bagis", data)


def api_bagis_deneme(request):
    """A test event {ad, tutar, para, mesaj, platform?, tur?} (started visitors only); a chat line needs no amount."""
    if request.method != "POST":
        return JsonResponse({"error": "POST required"}, status=405)
    data = _json_body(request)
    ad, tutar, para, mesaj = (data.get(k) for k in ("ad", "tutar", "para", "mesaj"))
    chat = data.get("tur") == "sohbet"
    if (not set(data) <= BAGIS_DENEME_FIELDS
            or data.get("platform", "youtube") not in BAGIS_PLATFORMS
            or data.get("tur", "bagis") not in BAGIS_TURLER
            or not isinstance(ad, str) or not 0 < len(ad) <= 40
            or (not chat and (isinstance(tutar, bool) or not isinstance(tutar, (int, float))
                              or not 0 < tutar <= 1_000_000 or para not in BAGIS_CURRENCIES))
            or (mesaj is not None and (not isinstance(mesaj, str) or len(mesaj) > 200))):
        return _bad_field()
    return _started_post(request, "/bagis/deneme", data)


def api_feed(request):
    """The town feed after item N (read only, no start needed)."""
    try:
        after = int(request.GET.get("after", 0))
    except ValueError:
        return JsonResponse({"error": "after must be an integer"}, status=400)
    try:
        response = requests.get(f"{BACKEND_URL}/feed", params={"after": after}, timeout=5)
        body = response.json()
    except requests.RequestException as e:
        return JsonResponse({"error": str(e)}, status=502)
    except ValueError:
        return JsonResponse({"error": "Bad backend reply"}, status=502)
    return JsonResponse(body, status=response.status_code)


def api_diary(request):
    """A resident's diary, newest first (read only, no start needed): ?name=&limit=."""
    params = {k: request.GET[k] for k in ("name", "limit") if k in request.GET}
    try:
        response = requests.get(f"{BACKEND_URL}/diary", params=params, timeout=5)
        body = response.json()
    except requests.RequestException as e:
        return JsonResponse({"error": str(e)}, status=502)
    except ValueError:
        return JsonResponse({"error": "Bad backend reply"}, status=502)
    return JsonResponse(body, status=response.status_code)


def api_saves(request):
    """List available saves from backend."""
    try:
        response = requests.get(f"{BACKEND_URL}/saves", timeout=5)
        response.raise_for_status()
        return JsonResponse(response.json())
    except requests.RequestException as e:
        return JsonResponse({"error": str(e)}, status=502)


# =============================================================================
# Page Views
# =============================================================================


# ---- voice and keys: thin proxies to the backend; the browser never sees a key or sends text
VOICE_FIELDS = {"name", "line"}


def _no_store(response):
    response["Cache-Control"] = "no-store"
    return response


def api_voice(request):
    """Audio of one registered line: {name, line} only. Free text is refused here (400); the
    backend finds the text in its own record of the step."""
    if request.method != "POST":
        return JsonResponse({"error": "POST required"}, status=405)
    data = _json_body(request)
    if set(data) != VOICE_FIELDS or not all(isinstance(data[k], str) and 0 < len(data[k]) <= 80 for k in data):
        return JsonResponse({"error": "name and line only"}, status=400)
    if not request.session.get("started"):
        return _locked_reply()
    try:
        response = requests.post(
            f"{BACKEND_URL}/voice", json=data, timeout=(5, 90),
            headers={START_ID_HEADER: request.session.get("start_id", "")},
        )
    except requests.Timeout:
        return JsonResponse({"reason": "timeout"}, status=504)
    except requests.RequestException:
        return JsonResponse({"reason": "unreachable"}, status=502)
    if response.status_code == 200:
        return _no_store(HttpResponse(response.content, content_type="audio/mpeg"))
    try:
        body = response.json()
    except ValueError:
        body = {}
    return JsonResponse({"reason": body.get("reason", "error")} if isinstance(body, dict) else {}, status=response.status_code)


def _backend_json(method, path, payload=None):
    """Backend call whose JSON answer is passed on as is (keys: names and last 4 only)."""
    try:
        response = requests.request(method, f"{BACKEND_URL}{path}", json=payload, timeout=(5, 30))
        body = response.json()
    except (requests.RequestException, ValueError):
        return JsonResponse({"error": "Backend not reachable"}, status=502)
    if not isinstance(body, dict):
        return JsonResponse({"error": "Bad backend reply"}, status=502)
    return _no_store(JsonResponse(body, status=response.status_code))


def api_voice_voices(request):
    if request.method != "GET":
        return JsonResponse({"error": "GET required"}, status=405)
    return _backend_json("GET", "/voice/voices")


def api_voice_settings(request):
    if request.method != "POST":
        return JsonResponse({"error": "POST required"}, status=405)
    data = _json_body(request)
    return _backend_json("POST", "/voice/settings",
                         {k: data[k] for k in ("budget_chars", "voices") if k in data})


def api_secrets(request):
    """Named keys: GET lists names + last 4; POST {name, value} stores; DELETE {name} removes.
    POST and DELETE ride Django's CSRF check (same origin). A value is never in a reply."""
    if request.method not in ("GET", "POST", "DELETE"):
        return JsonResponse({"error": "method not allowed"}, status=405)
    if request.method == "GET":
        return _backend_json("GET", "/secrets")
    data = _json_body(request)
    return _backend_json(request.method, "/secrets", {k: data[k] for k in ("name", "value") if k in data})


def ayarlar(request):
    """The settings page: models, voice, keys (ayarlar.html)."""
    return render(request, "home/ayarlar.html", {})


def landing(request):
    return redirect("home")


def demo(request, sim_code, step, play_speed="2"):
    move_file = f"compressed_storage/{sim_code}/master_movement.json"
    meta_file = f"compressed_storage/{sim_code}/meta.json"
    if not (os.path.exists(meta_file) and os.path.exists(move_file)):
        # Produced by reverie/compress_sim_storage.py; missing for most runs
        raise Http404(f"No compressed demo for {sim_code}")
    step = int(step)
    play_speed_opt = {"1": 1, "2": 2, "3": 4, "4": 8, "5": 16, "6": 32}
    if play_speed not in play_speed_opt:
        play_speed = 2
    else:
        play_speed = play_speed_opt[play_speed]

    # Loading the basic meta information about the simulation.
    meta = dict()
    with open(meta_file) as json_file:
        meta = json.load(json_file)

    sec_per_step = meta["sec_per_step"]
    start_datetime = datetime.datetime.strptime(
        meta["start_date"] + " 00:00:00", "%B %d, %Y %H:%M:%S"
    )
    for i in range(step):
        start_datetime += datetime.timedelta(seconds=sec_per_step)
    start_datetime = start_datetime.strftime("%Y-%m-%dT%H:%M:%S")

    # Loading the movement file
    raw_all_movement = dict()
    with open(move_file) as json_file:
        raw_all_movement = json.load(json_file)

    # Loading all names of the personas
    persona_names = dict()
    persona_names = []
    persona_names_set = set()
    for p in list(raw_all_movement["0"].keys()):
        persona_names += [
            {
                "original": p,
                "underscore": p.replace(" ", "_"),
                "initial": p[0] + p.split(" ")[-1][0],
            }
        ]
        persona_names_set.add(p)

    # <all_movement> is the main movement variable that we are passing to the
    # frontend. Whereas we use ajax scheme to communicate steps to the frontend
    # during the simulation stage, for this demo, we send all movement
    # information in one step.
    all_movement = dict()

    # Preparing the initial step.
    # <init_prep> sets the locations and descriptions of all agents at the
    # beginning of the demo determined by <step>.
    init_prep = dict()
    for int_key in range(step + 1):
        key = str(int_key)
        val = raw_all_movement[key]
        for p in persona_names_set:
            if p in val:
                init_prep[p] = val[p]
    persona_init_pos = dict()
    for p in persona_names_set:
        persona_init_pos[p.replace(" ", "_")] = init_prep[p]["movement"]
    all_movement[step] = init_prep

    # Finish loading <all_movement>
    for int_key in range(step + 1, len(raw_all_movement.keys())):
        all_movement[int_key] = raw_all_movement[str(int_key)]

    context = {
        "sim_code": sim_code,
        "step": step,
        "persona_names": persona_names,
        "persona_init_pos": json.dumps(persona_init_pos),
        "all_movement": json.dumps(all_movement),
        "start_datetime": start_datetime,
        "sec_per_step": sec_per_step,
        "play_speed": play_speed,
        "mode": "demo",
    }
    template = "demo/demo.html"

    return render(request, template, context)


def _run_personas(sim_code):
    """Return ([[name, name_underscored], ...], {name, ...}) for a run."""
    persona_names = []
    persona_names_set = set()
    for x in os.listdir(f"storage/runs/{sim_code}/personas"):
        if not x.startswith("."):
            persona_names.append([x, x.replace(" ", "_")])
            persona_names_set.add(x)
    return persona_names, persona_names_set


def _persona_init_pos(sim_code, persona_names_set):
    """
    Start tiles as [[name, x, y], ...]. The backend saves positions in
    reverie/meta.json["persona_tiles"] and never writes environment files, so
    those win; the newest environment file is only a fallback for old runs.
    """
    run_dir = f"storage/runs/{sim_code}"
    meta_file = f"{run_dir}/reverie/meta.json"
    if os.path.exists(meta_file):
        with open(meta_file) as json_file:
            tiles = json.load(json_file).get("persona_tiles")
        if tiles:
            return [
                [name, xy[0], xy[1]]
                for name, xy in tiles.items()
                if name in persona_names_set
            ]

    env_dir = f"{run_dir}/environment"
    file_count = [
        int(f.split(".")[0])
        for f in os.listdir(env_dir)
        if f.endswith(".json") and not f.startswith(".")
    ]
    with open(f"{env_dir}/{max(file_count)}.json") as json_file:
        env = json.load(json_file)
    return [
        [key, val["x"], val["y"]] for key, val in env.items() if key in persona_names_set
    ]


def home(request):
    # Ask the backend instead of trusting temp_storage/curr_step.json: that
    # file outlives the backend process and may name a deleted run.
    try:
        response = requests.get(f"{BACKEND_URL}/status", timeout=3)
        response.raise_for_status()
        status = response.json()
        sim_code = status["sim_code"]
        step = status["step"]
    except (requests.RequestException, ValueError, KeyError):
        return render(request, "home/error_start_backend.html", {})

    if not os.path.isdir(f"storage/runs/{sim_code}/personas"):
        return render(request, "home/error_start_backend.html", {})

    persona_names, persona_names_set = _run_personas(sim_code)
    # Live tiles from the running backend; meta.json only holds the last save,
    # so sprites spawned from it would jump on the first step after a reload.
    live = status.get("personas_tile") or {}
    if isinstance(live, dict) and persona_names_set <= set(live):
        persona_init_pos = [
            [name, xy[0], xy[1]] for name, xy in live.items() if name in persona_names_set
        ]
    else:
        persona_init_pos = _persona_init_pos(sim_code, persona_names_set)

    context = {
        "sim_code": sim_code,
        "step": step,
        "persona_names": persona_names,
        "persona_init_pos": persona_init_pos,
        "mode": "simulate",
        # A reload resumes only if this visitor started it and the backend
        # (which locks again on restart) is still running.
        "started": bool(request.session.get("started") and status.get("started")),
        # Started by someone else: the page joins it and shows no Başlat meanwhile
        "running": bool(status.get("started")),
        # Start panel: the running resident set (None for a run outside the
        # list) and the backend's ceiling for the spend limit
        "base": status.get("base"),
        "budget_max_usd": status.get("budget_max_usd", 20),
    }
    template = "home/home.html"
    return render(request, template, context)


def replay(request, sim_code, step):
    sim_code = sim_code
    step = int(step)

    persona_names, persona_names_set = _run_personas(sim_code)
    persona_init_pos = _persona_init_pos(sim_code, persona_names_set)

    context = {
        "sim_code": sim_code,
        "step": step,
        "persona_names": persona_names,
        "persona_init_pos": persona_init_pos,
        "mode": "replay",
    }
    template = "home/home.html"
    return render(request, template, context)


def replay_persona_state(request, sim_code, step, persona_name):
    sim_code = sim_code
    step = int(step)

    persona_name_underscore = persona_name
    persona_name = " ".join(persona_name.split("_"))
    memory = f"storage/runs/{sim_code}/personas/{persona_name}/bootstrap_memory"
    if not os.path.exists(memory):
        memory = (
            f"compressed_storage/{sim_code}/personas/{persona_name}/bootstrap_memory"
        )

    with open(memory + "/scratch.json") as json_file:
        scratch = json.load(json_file)

    with open(memory + "/spatial_memory.json") as json_file:
        spatial = json.load(json_file)

    with open(memory + "/associative_memory/nodes.json") as json_file:
        associative = json.load(json_file)

    a_mem_event = []
    a_mem_chat = []
    a_mem_thought = []

    for count in range(len(associative.keys()), 0, -1):
        node_id = f"node_{str(count)}"
        node_details = associative[node_id]

        if node_details["type"] == "event":
            a_mem_event += [node_details]

        elif node_details["type"] == "chat":
            a_mem_chat += [node_details]

        elif node_details["type"] == "thought":
            a_mem_thought += [node_details]

    context = {
        "sim_code": sim_code,
        "step": step,
        "persona_name": persona_name,
        "persona_name_underscore": persona_name_underscore,
        "scratch": scratch,
        "spatial": spatial,
        "a_mem_event": a_mem_event,
        "a_mem_chat": a_mem_chat,
        "a_mem_thought": a_mem_thought,
    }
    template = "persona_state/persona_state.html"
    return render(request, template, context)


def path_tester(request):
    context = {}
    template = "path_tester/path_tester.html"
    return render(request, template, context)


def path_tester_update(request):
    """
    Processing the path and saving it to path_tester_env.json temp storage for
    conducting the path tester.

    ARGS:
      request: Django request
    RETURNS:
      HttpResponse: string confirmation message.
    """
    data = json.loads(request.body)
    camera = data["camera"]

    with open("temp_storage/path_tester_env.json", "w") as outfile:
        outfile.write(json.dumps(camera, indent=2))

    return HttpResponse("received")
