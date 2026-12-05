"""
Claudeville "robotik kalıp sayacı": reads the talks of a finished run and counts, per
resident and in total, how robotic the speech is. Never calls an LLM, never writes into the run.

Usage:
  python reverie/robotik_olc.py <run_dir | conversations.jsonl>

Source: <run>/conversations.jsonl, one record per talk written by ReverieServer
({"id", "lines": [{"speaker", "to", "text"}]}); a talk still open at a save continues in a later
record with the same id and is joined back. No file, no lines: "veri yok" and exit 1.

Counts (texts compared with persona.turkce.fold):
  robotik   lines holding at least one phrase of ROBOTIC (a small fixed Turkish list); hits =
            all occurrences. Rate = robotic lines / lines.
  yankı     a line of >= ECHO_MIN_WORDS words whose word set overlaps the previous speaker's line
            (same talk, other speaker) by >= ECHO_OVERLAP: |this & previous| / |this|.
  tekrar    a line the same resident already said word for word earlier in the run.
Last line: ROBOTIK: <rate>%
"""

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "backend_server"))
from persona.turkce import fold  # noqa: E402

# Folded regexes (no Turkish letters): phrases a service assistant says, not a townsperson.
ROBOTIC = [
    r"yardimci olabilirim",
    r"bir yapay zeka",
    r"anliyorum,",
    r"harika bir fikir",
    r"kesinlikle",
    r"size nasil",
    r"umarim\b.*\bolur",
    r"her zaman yaninda",
]
ECHO_MIN_WORDS = 5
ECHO_OVERLAP = 0.7
_WORD = re.compile(r"\w+")


def _words(folded):
    return set(_WORD.findall(folded))


def _blank():
    return {"lines": 0, "robotic_lines": 0, "hits": 0, "echo": 0, "repeat": 0}


def analyze(talks):
    """talks: list of talks, each a list of (speaker, text). Returns {"per": {name: counts},
    "total": counts}."""
    per, total, said = {}, _blank(), {}
    for talk in talks:
        prev = None  # (speaker, word set) of the line before
        for speaker, text in talk:
            folded = fold(" ".join(str(text).split()))
            words = _words(folded)
            row = per.setdefault(speaker, _blank())
            hits = sum(len(re.findall(p, folded)) for p in ROBOTIC)
            echo = bool(prev and prev[0] != speaker and len(words) >= ECHO_MIN_WORDS
                        and len(words & prev[1]) / len(words) >= ECHO_OVERLAP)
            repeat = folded in said.setdefault(speaker, set())
            said[speaker].add(folded)
            for acc in (row, total):
                acc["lines"] += 1
                acc["hits"] += hits
                acc["robotic_lines"] += bool(hits)
                acc["echo"] += echo
                acc["repeat"] += repeat
            prev = (speaker, words)
    return {"per": per, "total": total}


def load_talks(path):
    """Talks from a run dir or a conversations.jsonl file; [] when there is none."""
    if os.path.isdir(path):
        path = os.path.join(path, "conversations.jsonl")
    talks, order = {}, []
    try:
        with open(path, encoding="utf-8") as f:
            for n, raw in enumerate(f):
                try:
                    rec = json.loads(raw)
                except ValueError:
                    continue
                key = rec.get("id") or f"#{n}"
                if key not in talks:
                    talks[key] = []
                    order.append(key)
                for ln in rec.get("lines") or []:
                    if ln.get("speaker") and ln.get("text"):
                        talks[key].append((ln["speaker"], ln["text"]))
    except OSError:
        return []
    return [talks[k] for k in order if talks[k]]


def _rate(row):
    return 100.0 * row["robotic_lines"] / row["lines"] if row["lines"] else 0.0


def render(result):
    rows = sorted(result["per"].items())
    width = max([len("sakin")] + [len(n) for n, _ in rows] + [len("TOPLAM")])
    head = f"{'sakin':<{width}}  {'satır':>6} {'robotik':>8} {'kalıp':>6} {'oran%':>6} {'yankı':>6} {'tekrar':>7}"
    out = [head]
    for name, r in rows + [("TOPLAM", result["total"])]:
        out.append(f"{name:<{width}}  {r['lines']:>6} {r['robotic_lines']:>8} {r['hits']:>6} "
                   f"{_rate(r):>6.1f} {r['echo']:>6} {r['repeat']:>7}")
    out.append(f"ROBOTIK: {_rate(result['total']):.1f}%")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Count robotic phrases, echoes and repeats in a run's talks.")
    ap.add_argument("path", help="run directory or conversations.jsonl")
    args = ap.parse_args(argv)
    talks = load_talks(args.path)
    if not talks:
        print(f"veri yok: {args.path} içinde konuşma satırı bulunamadı (conversations.jsonl)")
        return 1
    print(render(analyze(talks)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
