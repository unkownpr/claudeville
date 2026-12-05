"""W8d madde 5: an event at a place reaches the town by distance (seen, then heard), with a
feeling by its kind; an event without a place stays an announcement to everyone at once."""

import datetime
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import outside
from persona import heart, spread
from tests.test_outside_actions import ActionsBase
from tests.test_outside_page import ShowScriptRunTest, render

MIN = datetime.timedelta(minutes=1)
PARK = {(0, 0), (1, 0)}
TILES = {"Park": PARK, "Fırın": {(24, 0), (90, 0)}}
WHERE = {"Ayşe": (0, 0), "Bora": (24, 0), "Cem": (90, 0)}


def fake_maze():
    keys = {f"t:{sector}": tiles for sector, tiles in TILES.items()}

    def path(tile, level):
        return "t:" + next(s for s, tiles in TILES.items() if tuple(tile) in tiles)
    return SimpleNamespace(address_tiles=keys, get_tile_path=path)


class SpreadPlan(unittest.TestCase):
    def test_who_saw_hears_nobody_and_the_rest_by_distance(self):
        start = datetime.datetime(2023, 2, 13, 8)
        got = spread.plan(start, PARK, WHERE, ["Ayşe"])
        self.assertEqual(got["Ayşe"], (start, True, None))
        self.assertEqual(got["Bora"], (start + 5 * MIN, False, "Ayşe"))
        self.assertEqual(got["Cem"], (start + 16 * MIN, False, "Bora"))  # the nearer one knew first

    def test_nobody_in_the_place_the_first_word_comes_from_no_one(self):
        start = datetime.datetime(2023, 2, 13, 8)
        got = spread.plan(start, PARK, WHERE, [])
        self.assertEqual(got["Ayşe"][2], None)
        self.assertFalse(got["Ayşe"][1])
        times = [got[n][0] for n in ("Ayşe", "Bora", "Cem")]
        self.assertEqual(times, sorted(times))
        self.assertLess(times[0], times[1])


class Spread(ActionsBase):
    def setUp(self):
        super().setUp()
        self.C.scratch.act_description = "okuyor"  # awake
        self.server.maze = fake_maze()
        self.server.personas_tile = dict(WHERE)
        self.t0 = self.server.curr_time
        self.text = "Parkta ağaç devrildi"

    def tick(self, minutes):
        self.server.curr_time = self.t0 + minutes * MIN
        for p in (self.A, self.B, self.C):
            p.scratch.curr_time = self.server.curr_time
        self.desk.apply_pending(self.server)

    def news(self, p):
        return " | ".join(p.scratch.town_news)

    def test_those_in_the_place_see_it_the_others_hear_it_later_nearest_first(self):
        self.assertTrue(self.desk.submit({"type": "event", "text": self.text, "place": "Park"})[0])
        self.tick(0)
        self.assertIn("Gördün", self.news(self.A))
        self.assertEqual((self.B.scratch.town_news, self.C.scratch.town_news), ([], []))
        self.tick(4)
        self.assertEqual(self.B.scratch.town_news, [])
        self.tick(5)
        self.assertIn("Ayşe'den duydun", self.news(self.B))
        self.assertIn(self.text, self.news(self.B))
        self.assertEqual(self.C.scratch.town_news, [])
        self.tick(16)
        self.assertIn("Bora'dan duydun", self.news(self.C))

    def test_each_is_woken_when_it_reaches_them(self):
        self.desk.submit({"type": "event", "text": self.text, "place": "Park"})
        self.tick(0)
        self.assertIsNotNone(self.A.scratch.town_due)
        self.assertIsNone(self.B.scratch.town_due)
        self.tick(5)
        due = self.B.scratch.town_due
        self.assertTrue(self.t0 + 5 * MIN <= due <= self.t0 + 7 * MIN)
        self.assertIsNone(self.C.scratch.town_due)
        self.tick(16)
        self.assertTrue(self.C.scratch.town_due >= self.t0 + 16 * MIN)

    def test_without_a_place_everyone_hears_it_at_once_the_same_way(self):
        self.desk.submit({"type": "event", "text": "Akşam pazar kurulacak"})
        self.tick(0)
        lines = {self.news(p) for p in (self.A, self.B, self.C)}
        self.assertEqual(len(lines), 1)
        self.assertNotIn("Gördün", lines.pop())

    def test_a_place_not_on_the_map_is_heard_by_all_at_once(self):
        self.server.maze = SimpleNamespace(address_tiles={}, get_tile_path=lambda *_: "")
        self.desk.submit({"type": "event", "text": self.text, "place": "Park"})
        self.tick(0)
        for p in (self.A, self.B, self.C):
            self.assertIn(self.text, self.news(p))
            self.assertNotIn("duydun", self.news(p))

    def test_an_advance_notice_reaches_everyone_before_it_begins(self):
        self.desk.submit({"type": "event", "text": "Konser", "place": "Park", "at": "09:00"})
        self.tick(0)
        for p in (self.A, self.B, self.C):
            self.assertIn("Konser", self.news(p))
            self.assertNotIn("Gördün", self.news(p))
        self.tick(60)
        self.assertIn("Gördün", self.news(self.A))
        self.assertNotIn("Gördün", self.news(self.B))

    def test_the_kind_feeds_a_feeling_weaker_for_those_who_only_heard(self):
        self.assertFalse(self.desk.submit({"type": "event", "text": "x", "kind": "bela"})[0])
        seeds = {}

        def seed(persona, key, item, present=()):
            seeds[persona.name] = (key, item["event"], item["valence"], item["intensity"])
        with mock.patch.object(heart, "seed", seed):
            self.assertTrue(self.desk.submit({"type": "event", "text": self.text,
                                              "place": "Park", "kind": "tehlike"})[0])
            self.tick(0)
            self.tick(5)
            self.tick(16)
        self.assertEqual(seeds["Ayşe"], ("news@1", "fear", -0.5, 0.55))
        self.assertEqual(seeds["Bora"][:3], ("news@1", "fear", -0.5))
        self.assertAlmostEqual(seeds["Bora"][3], 0.55 * spread.HEARD_FACTOR)
        self.assertEqual(set(seeds), {"Ayşe", "Bora", "Cem"})

    def test_the_feed_and_the_page_list_stay_plain(self):
        self.desk.submit({"type": "event", "text": self.text, "place": "Park"})
        self.tick(0)
        self.assertEqual(self.desk.public_events(),
                         [{"id": 1, "text": self.text, "place": "Park", "at": "08:00"}])
        outside.json.dumps(self.desk.public_events())


# The page script run by node against the fake DOM of ShowScriptRunTest: what the Olay form posts.
KIND_TAIL = """
const out = {};
const posted = [];
sandbox.webStarted = true;
sandbox.fetch = async (url, opts) => {
  if (opts && opts.method === "POST") posted.push(JSON.parse(opts.body));
  return { ok: true, status: 200, json: async () => ({ ok: true, message: "ok", seen: [] }) };
};
const submit = () => byId("outside-form").dispatchEvent({ type: "submit", preventDefault() {} });
(async () => {
  await new Promise(r => setImmediate(r));
  sandbox.window.syncCard("visitor", null);
  click(tabs[1]);
  byId("outside-text").value = "Ağaç devrildi";
  byId("outside-place").value = "Park";
  byId("outside-kind").value = "tehlike";
  submit();
  await new Promise(r => setImmediate(r));
  byId("outside-kind").value = "";
  byId("outside-text").value = "Konser";
  submit();
  await new Promise(r => setImmediate(r));
  console.log(JSON.stringify(posted));
})();
"""


class KindScriptRunTest(unittest.TestCase):
    def test_the_olay_form_posts_the_kind_only_when_chosen(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node yok")
        driver = ShowScriptRunTest.DRIVER.split("const out = {};")[0] + \
            "const click = b => b.handlers.click.forEach(f => f.call(b, {}));\n" + KIND_TAIL
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "page.html").write_text(render("outside_script.html"), encoding="utf-8")
            (Path(tmp) / "driver.js").write_text(driver, encoding="utf-8")
            done = subprocess.run([node, "driver.js", "page.html"], cwd=tmp, capture_output=True,
                                  text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(got[0], {"type": "event", "text": "Ağaç devrildi", "place": "Park",
                                  "kind": "tehlike"})
        self.assertEqual(got[1], {"type": "event", "text": "Konser", "place": "Park"})  # no kind

    def test_the_panel_offers_the_three_kinds(self):
        html = render("outside_panel.html")
        for value in ("tehlike", "kutlama", "kötü haber"):
            self.assertIn(f'<option value="{value}">', html)


if __name__ == "__main__":
    unittest.main()
