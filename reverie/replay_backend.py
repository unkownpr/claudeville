"""
Replay backend: serves a recorded run's movement/<step>.json files through the
same HTTP API as reverie.py's Flask server, so the Django/Phaser frontend can
be exercised (and its animation measured) with zero Claude calls.

Usage (inside the container, Django proxies to 127.0.0.1:5000):
  python reverie/replay_backend.py <run_dir> --start 1170 [--loop]
"""

import argparse
import json
import os
import threading
import time
from pathlib import Path

from flask import Flask, jsonify, request

MAX_BATCH = 10  # reverie.py handle_simulate caps a batch at 10 steps


def _load(run_dir, step):
    with open(Path(run_dir) / "movement" / f"{step}.json") as f:
        return json.load(f)


def _tiles(movement):
    return {name: list(p["movement"]) for name, p in movement["persona"].items()}


def create_app(run_dir, start, loop=False, sim_delay=0.0):
    run_dir = Path(run_dir)
    steps = sorted(
        int(f.stem) for f in (run_dir / "movement").glob("*.json") if f.stem.isdigit()
    )
    if start not in steps:
        raise SystemExit(f"no movement/{start}.json in {run_dir}")
    last = steps[-1]
    first = _load(run_dir, start)
    # Tiles before <start> runs are the result of the previous step
    before = _load(run_dir, start - 1) if start - 1 in steps else first

    app = Flask(__name__)
    lock = threading.Lock()
    # Replay spends nothing; the budget only mirrors the real panel's numbers
    state = {"next": start, "pending": [], "tiles": _tiles(before), "started": False, "budget": 3.0}

    @app.route("/movements", methods=["GET"])
    def movements():
        with lock:
            if state["pending"]:
                return jsonify(state["pending"].pop(0))
            return jsonify({"empty": True, "step": state["next"]})

    @app.route("/status", methods=["GET"])
    def status():
        with lock:
            pending = state["pending"]
            tiles = _tiles(pending[0]) if pending else state["tiles"]
            step = state["next"]
        curr = first if step == start else _load(run_dir, step)
        return jsonify(
            {
                "sim_code": run_dir.name,
                "step": step,
                "curr_time": curr["meta"]["curr_time"],
                "personas": list(first["persona"]),
                "personas_tile": tiles,
                "started": state["started"],
                "spent_usd": 0.0,
                "budget_usd": state["budget"],
                "budget_max_usd": 20.0,
                "base": None,
            }
        )

    @app.route("/simulate", methods=["POST"])
    def simulate():
        n = min(int((request.get_json(silent=True) or {}).get("steps", 1)), MAX_BATCH)
        steps_run = 0
        finished = False
        for _ in range(n):
            with lock:
                if state["next"] > last:
                    if not loop:
                        finished = True
                        break
                    state["next"] = start
                movement = _load(run_dir, state["next"])
                state["pending"].append(movement)
                state["tiles"] = _tiles(movement)
                state["next"] += 1
            steps_run += 1
            if sim_delay:
                time.sleep(sim_delay)
        with lock:
            reply = {
                "status": "budget" if finished else "ok",
                "steps_run": steps_run,
                "current_step": state["next"],
                "queued_movements": len(state["pending"]),
            }
        if finished:
            reply["message"] = "Replay finished"
        return jsonify(reply)

    def _set_budget(data):
        budget = data.get("budget_usd")
        if type(budget) in (int, float) and 0.1 <= budget <= 20:
            state["budget"] = float(budget)

    # Replay spends nothing, so the web start gate always opens here (the
    # recorded run is kept: a resident-set choice is ignored).
    @app.route("/start", methods=["POST"])
    def web_start():
        _set_budget(request.get_json(silent=True) or {})
        state["started"] = True
        return jsonify({"status": "ok", "started": True, "start_id": "replay", "reload": False})

    @app.route("/stop", methods=["POST"])
    def web_stop():
        state["started"] = False
        return jsonify({"status": "ok", "started": False})

    @app.route("/budget", methods=["POST"])
    def web_budget():
        _set_budget(request.get_json(silent=True) or {})
        return jsonify({"status": "ok", "budget_usd": state["budget"], "spent_usd": 0.0})

    @app.route("/save", methods=["POST"])
    def save():
        return jsonify({"status": "saved", "step": state["next"]})

    @app.route("/saves", methods=["GET"])
    def saves():
        meta_path = run_dir / "reverie" / "meta.json"
        out = []
        if meta_path.exists():
            meta = json.loads(meta_path.read_text())
            out.append(
                {
                    "sim_code": run_dir.name,
                    "step": meta.get("step", 0),
                    "curr_time": meta.get("curr_time", ""),
                    "personas": meta.get("persona_names", []),
                }
            )
        return jsonify({"saves": out})

    # The page's outside desk: an empty feed with the same fields as the real /feed
    # (visitor wallet, places, shops, local-model stats), and say is refused
    @app.route("/feed", methods=["GET"])
    def feed():
        stats = {"provider": "claude", "model": "replay", "calls": 0, "failed": 0,
                 "waiting": 0, "down": False, "last_error": None}
        return jsonify(
            {"run": run_dir.name, "items": [], "last": 0,
             "visitor": {"name": "Ziyaretçi", "place": None, "near": None, "money": 1000},
             "events": [], "places": [], "shops": [], "stats": stats}
        )

    # The page's diary section: no diaries in a replay, same body as the real /diary
    @app.route("/diary", methods=["GET"])
    def diary():
        return jsonify({"name": request.args.get("name", ""), "entries": []})

    @app.route("/outside", methods=["POST"])
    def outside():
        body = request.get_json(silent=True)
        if isinstance(body, dict) and body.get("type") == "show":  # no town to show it to: the form still answers
            return jsonify({"status": "queued", "message": "Tekrar oynatmada kimse göremez.", "seen": []})
        return jsonify({"error": "replay", "message": "Tekrar oynatmada mesaj gönderilemez."}), 501

    return app


def main():
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("run_dir")
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--sim-delay", type=float, default=0.0, help="seconds per step")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=int(os.environ.get("BACKEND_PORT", 5000)))
    args = ap.parse_args()
    app = create_app(args.run_dir, args.start, args.loop, args.sim_delay)
    app.run(host=args.host, port=args.port, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
