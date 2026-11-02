"""Tests for reverie/yasam_olc.py on synthetic runs (no real Claude calls, no real sim)."""

import contextlib
import datetime as dt
import importlib.util
import io
import json
import os
import re
import shutil
import sqlite3
import tempfile
import unittest

import cli_interface as cli

_PATH = os.path.join(os.path.dirname(__file__), "..", "..", "yasam_olc.py")
_spec = importlib.util.spec_from_file_location("yasam_olc", _PATH)
yo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(yo)

LIMBIC_SCHEMA = """
CREATE TABLE agents (id TEXT PRIMARY KEY, temperament TEXT NOT NULL, state TEXT NOT NULL,
                     created REAL NOT NULL, updated REAL NOT NULL);
CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, agent TEXT NOT NULL, t REAL NOT NULL,
                     kind TEXT NOT NULL, source TEXT, speaker TEXT, appraisal TEXT, effects TEXT,
                     recalled INTEGER NOT NULL DEFAULT 0);
CREATE TABLE snapshots (agent TEXT NOT NULL, t REAL NOT NULL, data TEXT NOT NULL);
"""

W, H = 30, 12  # x < 12 is "Ev", x >= 12 is "Kafe"; the border is wall
START = dt.datetime(2023, 2, 13, 4, 0)
SEC = 120
STEPS = 270  # 04:00 -> 13:00
PEOPLE = [  # name, sleep_hours, job words, job action
    ("Ali Kaya", [23, 7], ["ders"], "kafede öğrencilere özel ders veriyor"),
    ("Ayşe Demir", [22, 6], ["servis"], "müşterilere kahve servisi yapıyor"),
    ("Mehmet Can", [23, 7], ["yayın"], "dizüstünden canlı yayın yapıyor"),
]
CONVOS = [  # start (h, m), a, b, lines (speaker index alternates a, b)
    ((11, 0), "Ali Kaya", "Ayşe Demir", [
        "Günaydın Ayşe, bugün kafe çok kalabalık değil mi?",
        "Evet Ali, sabahtan beri kahve yetiştiremiyorum ama mutluyum.",
        "Kahve gerçekten harika olmuş, tarifini değiştirdin mi?",
        "Biraz tarçın ekledim, sence fazla mı oldu?",
        "Hayır, tarçın tam kıvamında. Öğrencilerim de çok sevdi.",
        "Öğrencilerin de gelsin o zaman, onlara indirim yaparım."]),
    ((12, 0), "Mehmet Can", "Ayşe Demir", [
        "Ayşe abla, akşamki yayında kafeden bahsetsem olur mu?",
        "Tabii Mehmet, yayında kafeyi anlatırsan çok sevinirim.",
        "Süper Ayşe abla, kameramı getiririm, menüyü gösteririz.",
        "Menüyü yeniledim zaten, yeni tatlıları da çek."]),
    ((12, 16), "Mehmet Can", "Ali Kaya", [
        "Ali hocam, fizik dersine ben de katılabilir miyim?",
        "Elbette Mehmet, perşembe günü dersimiz var, gel.",
        "Perşembe olur, yayını erken bitiririm.",
        "Harika Mehmet, perşembe ders notlarını da getiririm."]),
]


def _schedule(i, wake, job_act):
    def p(x, y):
        return (x + i, y)
    w = wake * 60
    return [  # (start minute, action, address, target tile)
        (0, "yatakta uyuyor", "the Ville:Ev:yatak odası:yatak", p(2, 2)),
        (w, "uyanıp gerinerek yataktan kalkıyor", "the Ville:Ev:yatak odası", p(2, 2)),
        (w + 20, "tuvaleti kullanıp yüzünü yıkıyor", "the Ville:Ev:banyo", p(2, 9)),
        (w + 50, "kahvaltıda menemen yiyor", "the Ville:Ev:mutfak", p(8, 9)),
        (w + 90, "evde roman okuyor", "the Ville:Ev:salon", p(8, 5)),
        (9 * 60, job_act, "the Ville:Kafe:salon:masa", p(14, 3)),
        (11 * 60, "kafede arkadaşlarıyla sohbet ediyor", "the Ville:Kafe:salon", p(16, 5)),
        (11 * 60 + 30, "kafenin tuvaletini kullanıyor", "the Ville:Kafe:tuvalet", p(20, 9)),
        (11 * 60 + 50, "öğle yemeğinde mercimek çorbası içiyor", "the Ville:Kafe:salon:masa", p(18, 6)),
        (12 * 60 + 30, "defterine günün notlarını yazıyor", "the Ville:Kafe:salon", p(20, 3)),
    ]


def _toward(tile, target):
    (x, y), (tx, ty) = tile, target
    if x != tx:
        return (x + (1 if tx > x else -1), y)
    if y != ty:
        return (x, y + (1 if ty > y else -1))
    return tile


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        if isinstance(data, str):
            f.write(data)
        else:
            json.dump(data, f, ensure_ascii=False)


def _matrix(root):
    m = f"{root}/matrix"
    _write(f"{m}/maze_meta_info.json", {"maze_width": W, "maze_height": H, "sq_tile_size": 32})
    coll, sect = [], []
    for y in range(H):
        for x in range(W):
            coll.append("32125" if x in (0, W - 1) or y in (0, H - 1) else "0")
            sect.append("1001" if x < 12 else "1002")
    _write(f"{m}/maze/collision_maze.csv", ", ".join(coll))
    _write(f"{m}/maze/sector_maze.csv", ", ".join(sect))
    _write(f"{m}/special_blocks/sector_blocks.csv", "1001, the Ville, Ev\n1002, the Ville, Kafe\n")
    return m


def _log(steps, extra=()):
    """stdout as reverie.py prints it, built with the real cli helpers."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        for n, t, acts, lines in steps:
            cli.print_step_start(n, t)
            for name, act in acts:
                print(cli.c(f"  ● {name}", cli.Colors.BOLD) + cli.c(f" {t:%H:%M}", cli.Colors.DIM)
                      + f" 🙂 {act}" + cli.c(" (12.3K)", cli.Colors.DIM))
            for spk, text in lines:
                cli.print_conversation_line(spk, text)
        for line in extra:
            print(line)
    return buf.getvalue()


def make_run(root, lively=True):
    """Build storage/runs/<sim> with movement files, persona state, limbic.db and a log."""
    run = f"{root}/storage/runs/sim"
    names = [p[0] for p in PEOPLE]
    _write(f"{run}/reverie/meta.json", {
        "fork_sim_code": "base_test", "start_date": "February 13, 2023",
        "curr_time": (START + dt.timedelta(seconds=SEC * STEPS)).strftime("%B %d, %Y, %H:%M:%S"),
        "sec_per_step": SEC, "maze_name": "the_ville", "persona_names": names, "step": STEPS})
    plans = {name: _schedule(i, sh[1], job) for i, (name, sh, _, job) in enumerate(PEOPLE)}
    tiles = {name: plans[name][0][3] for name in names}
    money = {name: 500.0 for name in names}
    chat_at = {}
    for (hh, mm), a, b, lines in CONVOS:
        t0 = START.replace(hour=hh, minute=mm)
        for k, text in enumerate(lines):
            chat_at[t0 + dt.timedelta(minutes=4 * k)] = ((a, b) if k % 2 == 0 else (b, a), text)
    convo_end = {}
    for (hh, mm), a, b, lines in CONVOS:
        t0 = START.replace(hour=hh, minute=mm)
        convo_end[(a, b)] = (t0, t0 + dt.timedelta(minutes=4 * len(lines)))
    log_steps, last_act = [], {}
    chats = {name: [] for name in names}
    for n in range(STEPS):
        t = START + dt.timedelta(seconds=SEC * n)
        minute = t.hour * 60 + t.minute
        entry, acts, said = {}, [], []
        if t in chat_at:
            (spk, to), text = chat_at[t]
            said.append((spk, text))
            for x in (spk, to):
                chats[x].append([spk, text])
        for name in names:
            partner = None
            for (a, b), (c0, c1) in convo_end.items():
                if name in (a, b) and c0 <= t < c1:
                    partner = b if name == a else a
            if partner is None:
                chats[name] = []
            if lively:
                _, act, addr, target = [s for s in plans[name] if s[0] <= minute][-1]
                if tiles[name] != target:
                    tiles[name] = _toward(tiles[name], target)
                    act = f"yürüyerek {addr.split(':')[2]} tarafına gidiyor"
                job = next(p for p in PEOPLE if p[0] == name)
                if act == job[3]:
                    money[name] += 50 * SEC / 3600
                if act.startswith("öğle yemeğinde") and last_act.get(name) != act:
                    money[name] -= 60
                mood = "😐 sakin" if t.hour < 7 else ("🙂 huzurlu" if t.hour < 11 else "😊 neşeli")
            else:
                act, addr, partner, mood = "boşta duruyor", "the Ville:Ev:salon", None, "😐 sakin"
            if last_act.get(name) != act:
                acts.append((name, act))
            last_act[name] = act
            entry[name] = {
                "movement": list(tiles[name]), "pronunciatio": "🙂",
                "description": f"{act} @ {addr}",
                "chat": [list(x) for x in chats[name]] if lively and partner else None,
                "chatting_with": partner if lively else None,
                "mood": mood, "money": round(money[name]), "player_reply": None}
        _write(f"{run}/movement/{n}.json", {"persona": entry, "meta": {
            "curr_time": t.strftime("%B %d, %Y, %H:%M:%S"), "step": n}})
        log_steps.append((n, t, acts, said if lively else []))
    _write(f"{root}/stdout.log", _log(log_steps))

    for i, (name, sh, words, _) in enumerate(PEOPLE):
        nodes = {}
        if lively:
            for k in range(15):
                c = START.replace(hour=7) + dt.timedelta(minutes=20 * k)
                nodes[f"node_{k + 1}"] = {"type": "thought" if k % 3 == 0 else "event",
                                          "created": f"{c:%Y-%m-%d %H:%M:%S}",
                                          "description": f"{name} düşünüyor {k}"}
        mem = f"{run}/personas/{name}/bootstrap_memory"
        _write(f"{mem}/associative_memory/nodes.json", nodes)
        _write(f"{mem}/scratch.json", {
            "name": name, "lifestyle": "", "temperament": {"sleep_hours": sh},
            "job": {"words": words, "wage_per_hour": 50, "rent_per_day": 100},
            "money": round(money[name]),
            "needs": {"hunger": 35.0, "fatigue": 30.0, "bladder": 25.0} if lively else None})

    if lively:
        db = sqlite3.connect(f"{run}/limbic.db")
        db.executescript(LIMBIC_SCHEMA)
        for name in names:
            others = {o: {"affection": 0.2, "trust": 0.1, "resentment": 0.0} for o in names if o != name}
            db.execute("INSERT INTO agents VALUES (?,?,?,?,?)",
                       (name, "{}", json.dumps({"relationships": others}), 0, 0))
            for k in range(8):
                t = START.replace(hour=7) + dt.timedelta(minutes=40 * k)
                ap = {"event": "joy", "summary": f"Güzel bir an {k}", "target": None}
                db.execute("INSERT INTO events(agent, t, kind, source, appraisal) "
                           "VALUES (?,?,?,'manual',?)",
                           (name, yo._ts(t), "joy", json.dumps(ap, ensure_ascii=False)))
            for k, label in enumerate(("neutral", "content", "cheerful")):
                t = START.replace(hour=5 + 3 * k)
                db.execute("INSERT INTO snapshots VALUES (?,?,?)", (name, yo._ts(t), json.dumps(
                    {"label": label, "mood": {"p": 0.1 * k, "a": 0, "d": 0}})))
        db.commit()
        db.close()
    return run, f"{root}/stdout.log", _matrix(root)


class YasamOlc(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="yasam_olc_")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.dreams = f"{self.root}/no_dreams.log"

    def measure(self, lively=True, **kw):
        run, log, matrix = make_run(self.root, lively)
        rep, r = yo.measure(run, kw.get("log", log), matrix, self.dreams)
        return rep, r, run, log, matrix

    def test_lively_run_scores_high(self):
        rep, _, _, _, _ = self.measure(True)
        dims = {k: d["score"] for k, d in rep["dimensions"].items()}
        self.assertGreater(rep["total"], 80, dims)
        for k, s in dims.items():
            self.assertGreaterEqual(s, 70, (k, rep["dimensions"][k]))

    def test_dead_run_scores_low(self):
        rep, _, _, _, _ = self.measure(False)
        dims = rep["dimensions"]
        self.assertLess(rep["total"], 30, {k: d["score"] for k, d in dims.items()})
        self.assertEqual(dims["social"]["score"], 0)
        self.assertIn("veri yok: hiç konuşma satırı", dims["social"]["notes"])
        self.assertIn("veri yok: limbic.db", " ".join(dims["inner"]["notes"]))
        self.assertLess(dims["movement"]["score"], 10)
        self.assertEqual(dims["variety"]["score"], 0)  # same action for 9 hours
        self.assertEqual(dims["rhythm"]["score"], 0)  # awake all night

    def test_traceback_caps_total_at_60(self):
        run, log, matrix = make_run(self.root, True)
        with open(log, "a", encoding="utf-8") as f:
            f.write("Traceback (most recent call last):\n  File \"reverie.py\"\nKeyError: 'x'\n")
            f.write(cli.c("✗ Error: Persona move failed: 'x'", cli.Colors.BRIGHT_RED) + "\n")
        rep, _ = yo.measure(run, log, matrix, self.dreams)
        self.assertLessEqual(rep["total"], 60)
        self.assertTrue(rep["traceback_cap"])
        self.assertLess(rep["dimensions"]["stability"]["score"], 100)

    def test_no_log_caps_stability(self):
        run, _, matrix = make_run(self.root, True)
        rep, _ = yo.measure(run, None, matrix, self.dreams)
        self.assertLessEqual(rep["dimensions"]["stability"]["score"], 50)

    def test_teleport_and_wall_are_penalised(self):
        run, log, matrix = make_run(self.root, True)
        base = yo.measure(run, log, matrix, self.dreams)[0]["dimensions"]["movement"]["score"]
        for n, tile in ((150, [27, 10]), (200, [0, 0])):
            path = f"{run}/movement/{n}.json"
            with open(path, encoding="utf-8") as f:
                m = json.load(f)
            m["persona"]["Ali Kaya"]["movement"] = tile
            _write(path, m)
        rep, _ = yo.measure(run, log, matrix, self.dreams)
        ev = " ".join(rep["dimensions"]["movement"]["evidence"])
        self.assertRegex(ev, r"Ali Kaya: .*ışınlanma [1-9]")
        self.assertRegex(ev, r"Ali Kaya: .*duvarda [1-9]")
        self.assertLess(rep["dimensions"]["movement"]["score"], base - 20)

    def test_arrived_walk_phrase_is_not_stuck(self):
        # "kafeye geçip çalışmaya başlıyor" while already in the cafe is not stuck;
        # the same phrase while standing in another sector is.
        run, log, matrix = make_run(self.root, True)

        def stuck_with(sector):
            for n in range(100, 140):
                path = f"{run}/movement/{n}.json"
                with open(path, encoding="utf-8") as f:
                    m = json.load(f)
                m["persona"]["Ali Kaya"]["movement"] = [20, 5]  # Kafe sector
                m["persona"]["Ali Kaya"]["description"] = (
                    f"kafeye dönüyor, çalışmaya başlıyor @ the Ville:{sector}:salon:masa")
                _write(path, m)
            rep, _ = yo.measure(run, log, matrix, self.dreams)
            ev = next(e for e in rep["dimensions"]["movement"]["evidence"] if e.startswith("Ali Kaya:"))
            return int(re.search(r"takılı (\d+)/", ev).group(1))

        self.assertGreaterEqual(stuck_with("Ev"), 35)
        self.assertLess(stuck_with("Kafe"), 5)

    def test_log_only_run_has_no_movement_data(self):
        run, log, matrix = make_run(self.root, True)
        shutil.rmtree(f"{run}/movement")
        rep, r = yo.measure(run, log, matrix, self.dreams)
        self.assertEqual(r.source, "log")
        self.assertEqual(rep["dimensions"]["movement"]["score"], 0)
        self.assertTrue(any("veri yok" in n for n in rep["dimensions"]["movement"]["notes"]))
        # The log still carries actions and Turkish conversation lines
        self.assertGreater(rep["dimensions"]["rhythm"]["score"], 80)
        self.assertEqual(len(r.lines), sum(len(c[3]) for c in CONVOS))
        self.assertGreater(rep["dimensions"]["social"]["score"], 80)

    def test_log_parsing_real_format(self):
        names = [p[0] for p in PEOPLE]
        text = _log([(5, START, [("Ali Kaya", "kahve içiyor")], [("Ayşe Demir", "Merhaba Ali!")])],
                    extra=[cli.c("  ○ Mehmet Can", cli.Colors.DIM) + cli.c(" 04:00 ", cli.Colors.DIM)
                           + cli.c("😴 yatakta uyuyor @ the Ville:Ev:yatak", cli.Colors.DIM),
                           cli.c("  💤 ", cli.Colors.BRIGHT_BLUE) + cli.c("Mehmet Can", cli.Colors.BOLD)
                           + cli.c(" dreams: Uçan bir kafedeydim.", cli.Colors.DIM)])
        run = f"{self.root}/storage/runs/x"
        _write(f"{run}/reverie/meta.json", {"persona_names": names, "sec_per_step": 60, "step": 0,
                                           "curr_time": "February 13, 2023, 04:00:00"})
        _write(f"{self.root}/l.log", text)
        r = yo.Run(run, f"{self.root}/l.log", None, self.dreams)
        p = r.steps[0]["p"]
        self.assertEqual(r.steps[0]["n"], 5)
        self.assertEqual(p["Ali Kaya"]["act"], "kahve içiyor")
        self.assertEqual(p["Mehmet Can"]["act"], "yatakta uyuyor")
        self.assertEqual(p["Mehmet Can"]["addr"], "the Ville:Ev:yatak")
        self.assertEqual([(ln["speaker"], ln["text"]) for ln in r.lines], [("Ayşe Demir", "Merhaba Ali!")])
        self.assertEqual([d[1:] for d in r.dreams], [("Mehmet Can", "Uçan bir kafedeydim.")])
        self.assertTrue(r.steps[0]["bad"])  # Ayşe has no action yet

    def test_turkish_and_reply_heuristics(self):
        self.assertTrue(yo.is_turkish("Merhaba, nasılsın bugün?"))
        self.assertTrue(yo.is_turkish("Evet tamam, sonra konuşuruz"))
        self.assertFalse(yo.is_turkish("Hello, how are you doing this morning?"))
        prev = {"speaker": "Ayşe Demir", "text": "Biraz tarçın ekledim."}
        self.assertTrue(yo.is_reply({"speaker": "Ali Kaya", "text": "Tarçın çok iyi olmuş"}, prev))
        self.assertFalse(yo.is_reply({"speaker": "Ali Kaya", "text": "Hava bugün soğuk"}, prev))

    def test_repeated_lines_lower_social(self):
        run, log, matrix = make_run(self.root, True)
        good = yo.measure(run, log, matrix, self.dreams)[0]["dimensions"]["social"]
        r = yo.Run(run, log, matrix, self.dreams)
        for ln in r.lines:
            ln["text"] = "Selam, nasılsın?"
        bad = yo.score_social(r)
        self.assertLess(bad["score"], good["score"] - 10)
        self.assertIn("tekil %", " ".join(bad["evidence"]))

    def test_cli_output_json_and_excerpt(self):
        run, log, matrix = make_run(self.root, True)
        js, ex = f"{self.root}/o.json", f"{self.root}/o.md"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = yo.main([run, "--log", log, "--json", js, "--excerpt", ex,
                            "--matrix", matrix, "--dreams", self.dreams])
        self.assertEqual(code, 0)
        last = buf.getvalue().strip().splitlines()[-1]
        self.assertRegex(last, r"^YAŞAM SKORU: \d{1,3}/100$")
        with open(js, encoding="utf-8") as f:
            self.assertEqual(f"YAŞAM SKORU: {json.load(f)['total']}/100", last)
        size = os.path.getsize(ex)
        self.assertLess(size, yo.EXCERPT_MAX_BYTES)
        with open(ex, encoding="utf-8") as f:
            md = f.read()
        self.assertIn("Ali Kaya → Ayşe Demir: Günaydın Ayşe, bugün kafe çok kalabalık değil mi?", md)
        self.assertIn("hissetti: joy", md)
        self.assertTrue(re.search(r"^## 2023-02-13 11:00", md, re.M))

    def test_excerpt_respects_byte_budget(self):
        run, log, matrix = make_run(self.root, True)
        rep, r = yo.measure(run, log, matrix, self.dreams)
        text = yo.build_excerpt(r, rep, max_bytes=3000)
        self.assertLessEqual(len(text.encode("utf-8")), 3000)


if __name__ == "__main__":
    unittest.main()
