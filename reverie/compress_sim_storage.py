"""
Author: Joon Sung Park (joonspk@stanford.edu)

File: compress_sim_storage.py
Description: Compresses a simulation for replay demos (/demo/<sim>/<step>/<speed>/).

Reads storage/runs/<sim>/movement/<step>.json (upstream per-step format).
Claudeville streams movements over HTTP and does not record these files, so
only runs carrying them (e.g. imported upstream runs) can be compressed.

Usage (from reverie/): python compress_sim_storage.py <sim_code>
"""

import json
import os
import shutil
import sys
from pathlib import Path

FRONTEND_ROOT = Path(__file__).resolve().parent.parent / "environment" / "frontend_server"


def compress(sim_code, frontend_root=FRONTEND_ROOT):
    sim_storage = f"{frontend_root}/storage/runs/{sim_code}"
    compressed_storage = f"{frontend_root}/compressed_storage/{sim_code}"
    persona_folder = sim_storage + "/personas"
    move_folder = sim_storage + "/movement"
    meta_file = sim_storage + "/reverie/meta.json"

    persona_names = [x for x in os.listdir(persona_folder) if not x.startswith(".")]

    steps = []
    if os.path.isdir(move_folder):
        steps = [
            int(f[: -len(".json")])
            for f in os.listdir(move_folder)
            if f.endswith(".json") and f[: -len(".json")].isdigit()
        ]
    if not steps:
        sys.exit(
            f"No per-step movement files in {move_folder}; "
            "this run cannot be compressed for /demo."
        )
    max_move_count = max(steps)

    persona_last_move = dict()
    master_move = dict()
    for i in range(max_move_count + 1):
        master_move[i] = dict()
        with open(f"{move_folder}/{str(i)}.json") as json_file:
            i_move_dict = json.load(json_file)["persona"]
            for p in persona_names:
                move = False
                if i == 0 or (
                    i_move_dict[p]["movement"] != persona_last_move[p]["movement"]
                    or i_move_dict[p]["pronunciatio"]
                    != persona_last_move[p]["pronunciatio"]
                    or i_move_dict[p]["description"]
                    != persona_last_move[p]["description"]
                    or i_move_dict[p]["chat"] != persona_last_move[p]["chat"]
                ):
                    move = True

                if move:
                    persona_last_move[p] = {
                        "movement": i_move_dict[p]["movement"],
                        "pronunciatio": i_move_dict[p]["pronunciatio"],
                        "description": i_move_dict[p]["description"],
                        "chat": i_move_dict[p]["chat"],
                    }
                    master_move[i][p] = {
                        "movement": i_move_dict[p]["movement"],
                        "pronunciatio": i_move_dict[p]["pronunciatio"],
                        "description": i_move_dict[p]["description"],
                        "chat": i_move_dict[p]["chat"],
                    }

    os.makedirs(compressed_storage, exist_ok=True)
    with open(f"{compressed_storage}/master_movement.json", "w") as outfile:
        outfile.write(json.dumps(master_move, indent=2))

    shutil.copyfile(meta_file, f"{compressed_storage}/meta.json")
    shutil.copytree(
        persona_folder, f"{compressed_storage}/personas/", dirs_exist_ok=True
    )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python compress_sim_storage.py <sim_code>")
    compress(sys.argv[1])
