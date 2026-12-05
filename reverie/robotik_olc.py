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
  uzun      a line far past the resident's voice card (persona.character.too_long); the card is
            read from <run>/personas/<name>/bootstrap_memory/scratch.json ("voice"). kelime/kart =
            the resident's mean words per line over the card's mean words per example.
  tavır     the settled stance of a line (persona.stance), when the run recorded one: kabul, ertele,
            hayır, şaka, soğuk; TAVIR line = counts and the share of lines that are not a plain kabul.
Last line: ROBOTIK: <rate>%
"""

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "backend_server"))
from persona import character, stance  # noqa: E402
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
    return {"lines": 0, "robotic_lines": 0, "hits": 0, "echo": 0, "repeat": 0, "long": 0,
            "words": 0, "stances": {}}


def analyze(talks, voices=None):
    """talks: list of talks, each a list of (speaker, text) or (speaker, text, stance). voices:
    {name: voice card} for the length counts. Returns {"per": {name: counts}, "total": counts}."""
    per, total, said, voices = {}, _blank(), {}, voices or {}
    for talk in talks:
        prev = None  # (speaker, word set) of the line before
        for speaker, text, *rest in talk:
            folded = fold(" ".join(str(text).split()))
            words = _words(folded)
            row = per.setdefault(speaker, _blank())
            long_line = character.too_long(str(text), voices.get(speaker))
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
                acc["long"] += long_line
                acc["words"] += len(str(text).split())
                if rest and rest[0] in stance.STANCES:
                    acc["stances"][rest[0]] = acc["stances"].get(rest[0], 0) + 1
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
                        talks[key].append((ln["speaker"], ln["text"], ln.get("stance")))
    except OSError:
        return []
    return [talks[k] for k in order if talks[k]]


def load_voices(path):
    """{name: voice card} from the run's persona folders; {} when there are none."""
    root = os.path.join(path if os.path.isdir(path) else os.path.dirname(path), "personas")
    voices = {}
    try:
        names = os.listdir(root)
    except OSError:
        return voices
    for name in names:
        try:
            with open(os.path.join(root, name, "bootstrap_memory", "scratch.json"),
                      encoding="utf-8") as f:
                voice = json.load(f).get("voice")
        except (OSError, ValueError):
            continue
        if voice:
            voices[name] = voice
    return voices


def _rate(row):
    return 100.0 * row["robotic_lines"] / row["lines"] if row["lines"] else 0.0


def _ratio(row, voice):
    """Mean words per line over the card's mean words per example; '-' without a card."""
    avg = character.voice_words(voice)
    return f"{row['words'] / row['lines'] / avg:.1f}" if avg and row["lines"] else "-"


def render(result, voices=None):
    voices = voices or {}
    rows = sorted(result["per"].items())
    width = max([len("sakin")] + [len(n) for n, _ in rows] + [len("TOPLAM")])
    head = (f"{'sakin':<{width}}  {'satır':>6} {'robotik':>8} {'kalıp':>6} {'oran%':>6} {'yankı':>6} "
            f"{'tekrar':>7} {'uzun':>5} {'kelime/kart':>12}")
    out = [head]
    for name, r in rows + [("TOPLAM", result["total"])]:
        out.append(f"{name:<{width}}  {r['lines']:>6} {r['robotic_lines']:>8} {r['hits']:>6} "
                   f"{_rate(r):>6.1f} {r['echo']:>6} {r['repeat']:>7} {r['long']:>5} "
                   f"{_ratio(r, voices.get(name)) if name != 'TOPLAM' else '-':>12}")
    seen = result["total"]["stances"]
    if seen:
        plain = seen.get("kabul", 0)
        out.append("TAVIR: " + ", ".join(f"{k} {seen[k]}" for k in stance.STANCES if k in seen)
                   + f" (kabul dışı {100.0 * (sum(seen.values()) - plain) / sum(seen.values()):.0f}%)")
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
    voices = load_voices(args.path)
    print(render(analyze(talks, voices), voices))
    return 0


if __name__ == "__main__":
    sys.exit(main())
