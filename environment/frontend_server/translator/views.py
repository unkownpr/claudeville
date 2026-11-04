"""
Original Author: Joon Sung Park (joonspk@stanford.edu)
Heavily modified for Claudeville (Claude CLI port)

File: views.py
"""

import datetime
import hmac
import json
import os
import threading
import time

import requests
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt

# Backend server URL
BACKEND_URL = "http://127.0.0.1:5000"

# Flask /simulate runs the whole batch inline (up to 10 steps, each with
# Claude calls that may take 120 s) before it answers; a shorter read timeout
# reports 504 while the backend is still stepping.
SIMULATE_TIMEOUT = (5, 1800)

# Start gate: the sim makes no Claude call until a visitor enters this
# password (env only, never in the repo). Unset/empty = start always refused.
START_PASSWORD_ENV = "CLAUDEVILLE_START_PASSWORD"
START_MAX_FAILS = 5
START_WINDOW_S = 600
# ip -> monotonic times of wrong passwords within START_WINDOW_S.
# ponytail: in-memory, per process, forgotten on restart; enough for one
# runserver process. Shared store (Redis/DB) only if it ever runs >1 worker.
_start_fails = {}
_start_fails_lock = threading.Lock()


def _client_ip(request):
    # ponytail: first X-Forwarded-For value. Traefik replaces the header from
    # untrusted clients, so behind it this is the visitor; without a proxy a
    # client could rotate it, so the limit is only meaningful behind Traefik.
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    return forwarded.split(",")[0].strip() or request.META.get("REMOTE_ADDR", "")


def _recent_fails(ip, now):
    """Wrong attempts of ip inside the window (drops expired ones). Hold the lock."""
    fails = [t for t in _start_fails.get(ip, ()) if now - t < START_WINDOW_S]
    if fails:
        _start_fails[ip] = fails
    else:
        _start_fails.pop(ip, None)
    return fails


def _locked_reply():
    return JsonResponse(
        {"status": "locked", "message": "Simülasyon başlatılmadı."}, status=403
    )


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
    """Save simulation state via backend."""
    if request.method != "POST":
        return JsonResponse({"error": "POST required"}, status=405)

    try:
        response = requests.post(f"{BACKEND_URL}/save", timeout=30)
        response.raise_for_status()
        return JsonResponse(response.json())
    except requests.RequestException as e:
        return JsonResponse({"error": str(e)}, status=502)


def api_start(request):
    """Check the start password; on success unlock the backend for this visitor."""
    if request.method != "POST":
        return JsonResponse({"error": "POST required"}, status=405)

    ip = _client_ip(request)
    with _start_fails_lock:
        if len(_recent_fails(ip, time.monotonic())) >= START_MAX_FAILS:
            return JsonResponse(
                {"status": "limited", "message": "Çok fazla yanlış deneme. 10 dakika sonra tekrar dene."},
                status=429,
            )

    expected = os.environ.get(START_PASSWORD_ENV, "")
    if not expected:
        return JsonResponse(
            {"status": "disabled", "message": "Başlatma bu sunucuda kapalı."}, status=403
        )
    try:
        given = json.loads(request.body or b"{}").get("password", "")
    except (ValueError, AttributeError):
        given = ""
    if not isinstance(given, str) or not hmac.compare_digest(
        given.encode(), expected.encode()
    ):
        with _start_fails_lock:
            _recent_fails(ip, time.monotonic())
            _start_fails.setdefault(ip, []).append(time.monotonic())
        return JsonResponse({"status": "denied", "message": "Parola yanlış."}, status=403)

    try:
        response = requests.post(f"{BACKEND_URL}/start", timeout=5)
        response.raise_for_status()
    except requests.RequestException:
        return JsonResponse(
            {"status": "error", "message": "Simülasyon sunucusuna ulaşılamadı."}, status=502
        )
    request.session.cycle_key()
    request.session["started"] = True
    return JsonResponse({"status": "ok", "started": True})


def api_stop(request):
    """Lock the backend again (only a visitor who started it may stop it)."""
    if request.method != "POST":
        return JsonResponse({"error": "POST required"}, status=405)
    if not request.session.get("started"):
        return _locked_reply()
    request.session["started"] = False
    try:
        response = requests.post(f"{BACKEND_URL}/stop", timeout=5)
        response.raise_for_status()
    except requests.RequestException:
        return JsonResponse(
            {"status": "error", "message": "Simülasyon sunucusuna ulaşılamadı."}, status=502
        )
    return JsonResponse({"status": "ok", "started": False})


def api_simulate(request):
    """Request simulation steps from backend."""
    if request.method != "POST":
        return JsonResponse({"error": "POST required"}, status=405)
    if not request.session.get("started"):
        return _locked_reply()

    try:
        data = json.loads(request.body) if request.body else {}
        response = requests.post(
            f"{BACKEND_URL}/simulate",
            json=data,
            timeout=SIMULATE_TIMEOUT,
        )
        response.raise_for_status()
        return JsonResponse(response.json())
    except requests.Timeout:
        return JsonResponse({"error": "Simulation timeout"}, status=504)
    except requests.RequestException as e:
        return JsonResponse({"error": str(e)}, status=502)


def api_player_say(request):
    """Pass a visitor's line to the backend."""
    if request.method != "POST":
        return JsonResponse({"error": "POST required"}, status=405)
    try:
        response = requests.post(
            f"{BACKEND_URL}/player_say", json=json.loads(request.body or b"{}"), timeout=5
        )
        return JsonResponse(response.json(), status=response.status_code)
    except requests.RequestException as e:
        return JsonResponse({"error": str(e)}, status=502)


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


def landing(request):
    context = {}
    template = "landing/landing.html"
    return render(request, template, context)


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
