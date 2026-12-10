"""UI audit fixes (2026-12-09): what the owner sees on the page after a control is used.

- Olay iptal: the feed names the cancelled event, not its number ("#1").
- Sipariş: the feed lists only the shops someone in this run is paid at.
- Olay after Sipariş: the place list starts at "(mekân yok)", not the order's shop.
- Kayıtlı oyunlar: a save's lines are Turkish ("Adım 188 · 6 sakin", "07 Ara 05:31").
"""

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from persona import money, places
from tests import test_outside_desk, test_outside_page
from tests.test_outside_actions import ActionsBase

TEMPLATES = Path(__file__).resolve().parents[3] / "environment/frontend_server/templates/home"


def run_node(code, driver):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node yok")
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "page.js").write_text(code, encoding="utf-8")
        (Path(tmp) / "driver.js").write_text(driver, encoding="utf-8")
        done = subprocess.run([node, "driver.js", "page.js"], cwd=tmp, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


class EventCancelNamesTheEventTest(ActionsBase):
    def test_the_cancel_line_carries_the_event_text(self):
        self.run_cmd({"type": "event", "text": "Meydanda konser"})
        self.assertTrue(self.run_cmd({"type": "event_cancel", "id": 1})[0])
        item = self.feed("event_cancel")[0]
        self.assertEqual((item["id"], item["text"]), (1, "Meydanda konser"))


class FeedShopsHaveAnOwnerTest(unittest.TestCase):
    setUp = test_outside_desk.RoutesTest.setUp

    def test_a_shop_nobody_in_the_run_is_paid_at_is_not_offered(self):
        places.set_active(places.Registry({"town": "t", "sectors": {
            "Fırın": {"shop": True}, "Ak Eczane": {"shop": True}, "Park": {}}}))
        self.addCleanup(places.set_active, None)
        money.set_tills({"Fırın": "A"})
        self.addCleanup(money.set_tills, None)
        feed = self.client.get("/feed?after=0").get_json()
        self.assertEqual(feed["shops"], ["Fırın"])
        self.assertEqual(feed["places"], ["Ak Eczane", "Fırın", "Park"])


class EventPlaceStartsEmptyTest(unittest.TestCase):
    """outside_script.html run by node: Sipariş at Fırın, then Olay -> the place is "(mekân yok)"."""

    def test_olay_does_not_inherit_the_order_shop(self):
        driver = test_outside_page.ShowScriptRunTest.DRIVER.split("const out = {};")[0] + r"""
const out = {};
const click = b => b.handlers.click.forEach(f => f.call(b, {}));
const tick = () => new Promise(r => setImmediate(r));
(async () => {
  for (let i = 0; i < 5; i++) await tick();
  sandbox.window.syncCard("visitor", null);
  click(tabs[0]);                       // Sipariş
  for (let i = 0; i < 5; i++) await tick();
  const place = byId("outside-place");
  out.order = place.children.map(o => o.value);
  place.value = "Fırın";                // the owner orders at Fırın
  click(tabs[1]);                       // Olay
  for (let i = 0; i < 5; i++) await tick();
  out.event = place.children.map(o => o.value);
  out.eventValue = place.value;
  place.value = "Park";                 // a place picked for the event stays through the next poll
  await sandbox.window.__poll();
  out.kept = place.value;
  console.log(JSON.stringify(out));
})();
"""
        js = test_outside_page.render("outside_script.html")
        # expose poll() so a second poll can be awaited (the page runs it every 2 s)
        js = js.replace("\tpoll();\n\tsetInterval(poll, 2000);", "\tpoll();\n\twindow.__poll = poll;\n\tsetInterval(poll, 2000);")
        self.assertIn("window.__poll = poll", js)
        js = re.sub(r"^\s*<script[^>]*>", "", js).replace("</script>", "")
        got = run_node(js, driver)
        self.assertEqual(got["order"], ["Fırın"])
        self.assertEqual(got["event"], ["", "Fırın", "Park"])
        self.assertEqual(got["eventValue"], "")
        self.assertEqual(got["kept"], "Park")


class SavesListIsTurkishTest(unittest.TestCase):
    def test_save_lines(self):
        js = (TEMPLATES / "main_script.html").read_text(encoding="utf-8")
        code = "\n".join(
            js[m.start():js.index("\n\t}\n", m.start()) + 3]
            for m in (re.search(rf"^\tfunction {n}\(", js, re.M) for n in ("formatTimeTr", "saveLines")))
        consts = re.search(r"^\tconst TR_MONTHS_SHORT = .*?;$", js, re.M | re.S).group(0)
        driver = r"""
const vm = require("vm"), fs = require("fs");
const sb = {};
vm.runInNewContext(fs.readFileSync(process.argv[2], "utf8") + "\n;this.f = saveLines;", sb);
console.log(JSON.stringify([
  sb.f({ step: 188, personas: ["a", "b", "c", "d", "e", "f"], curr_time: "December 07, 2026, 05:31:20" }),
  sb.f({ step: 0, personas: [], curr_time: "December 7, 2026, 05:00:00" }),
]));
"""
        got = run_node(consts + "\n" + code, driver)
        self.assertEqual(got, [["Adım 188 · 6 sakin", "07 Ara 05:31"], ["Adım 0 · 0 sakin", "07 Ara 05:00"]])
        self.assertNotIn("personas`", js)
        self.assertNotIn("- Step ", js)


if __name__ == "__main__":
    unittest.main()
