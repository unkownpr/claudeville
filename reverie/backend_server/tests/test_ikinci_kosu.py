"""Run 2 on the local model (2026-12-06, base_cinarli_n6_20261206_211134): what it found.
1. A resident carried to a tile with no way into town stood there for 700 steps "walking".
No model call."""

import re
import shutil
import unittest
from unittest import mock

import outside
from maze import Maze
from persona import persona as persona_mod
from persona.prompt_template import claude_structure as cs
from tests.test_dunya import WorldCase, open_tile
from persona import visitor
from tests.test_canli_kosu_hatalari import HALIME, stranger_scratch
from tests.test_arayuz_cila import run_node
from tests.test_persona import make_persona
from tests.test_simsui import FAKE_DOM, TEMPLATES

STRIP = (18, 66)  # walkable, on the strip round the map: no way into town (run 2, Hasan)
HASAN_BED = (20, 65)
HOME = "Çınarlı:Yılmazların evi:ana oda"


class TownCase(WorldCase):
    def setUp(self):
        super().setUp()
        self.maze = self.server.maze = Maze("cinarli")
        self.a, self.b = self.server.personas["A"], self.server.personas["B"]
        for p in (self.a, self.b):
            p.scratch.living_area = HOME
            p.scratch.conversation_group_id = None
            p.end_talk_action = lambda: None
            p.scratch.add_new_action = lambda *a: None
        town = outside._town(self.server)
        self.here = open_tile(self.maze)
        self.assertIn(self.here, town)
        self.server.personas_tile = {"A": self.here, "B": HASAN_BED}


class UnreachableTileTest(TownCase):
    def test_the_strip_is_walkable_but_not_town(self):
        self.assertTrue(self.maze.walkable(STRIP))
        self.assertNotIn(STRIP, outside._town(self.server))
        self.assertIn(HASAN_BED, outside._town(self.server))

    def test_a_resident_is_not_put_down_where_no_way_leads_to_town(self):
        reply = self.desk.submit({"type": "move", "name": "A", "x": STRIP[0], "y": STRIP[1]})
        self.assertEqual((reply[0], reply.status, reply[1]), (False, 400, outside.NO_WAY))
        self.assertEqual(self.server.personas_tile["A"], self.here)

    def test_a_tile_in_town_still_takes_them(self):
        to = open_tile(self.maze, {self.here})
        self.assertTrue(self.do(type="move", name="A", x=to[0], y=to[1])[0])
        self.assertEqual(self.server.personas_tile["A"], to)

    def test_a_carried_resident_is_where_they_stand_on_the_card_and_in_the_prompt(self):
        """2: the address comes from the tile, a street is "sokak" (run 2: "Çınarlı::",
        then the model's "Çınarlı Okulu:koridor" on a street tile)."""
        to = open_tile(self.maze, {self.here})
        with mock.patch("persona.needs.is_asleep", return_value=False):
            self.assertTrue(self.do(type="move", name="A", x=to[0], y=to[1])[0])
        self.assertEqual(self.a.scratch.act_address, "Çınarlı:sokak")
        inside = next(t for t in sorted(self.maze.address_tiles["Çınarlı:Arasta"])
                      if t in outside._town(self.server) and not self.maze.access_tile(t)["game_object"])
        with mock.patch("persona.needs.is_asleep", return_value=False):
            self.assertTrue(self.do(type="move", name="A", x=inside[0], y=inside[1])[0])
        self.assertTrue(self.a.scratch.act_address.startswith("Çınarlı:Arasta"))

    def test_the_town_is_cached_and_renewed_when_a_wall_changes(self):
        first = outside._town(self.server)
        self.assertIs(outside._town(self.server), first)
        self.maze.set_block(self.here, True)
        self.assertNotIn(self.here, outside._town(self.server))
        self.maze.set_block(self.here, False)
        self.assertIn(self.here, outside._town(self.server))

    def test_the_owner_comes_in_on_a_town_tile_with_a_resident_on_the_strip(self):
        self.server.personas_tile["B"] = STRIP  # stranded before this fix
        self.assertTrue(self.do(type="enter")[0])
        self.assertIn(tuple(self.desk.visitor["tile"]), outside._town(self.server))

    def test_a_wall_put_back_that_strands_a_resident_is_refused(self):
        # a map wall between town and the strip, knocked down: the strip joins the town
        gate = next((x, y) for y in range(1, self.maze.maze_height - 1)
                    for x in range(1, self.maze.maze_width - 1)
                    if not self.maze.walkable((x, y)) and not self.maze.access_tile((x, y))["game_object"]
                    and any(self.maze.walkable(n) and n in outside._town(self.server)
                            for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)))
                    and any(self.maze.walkable(n) and n not in outside._town(self.server)
                            for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1))))
        self.assertTrue(self.do(type="break", x=gate[0], y=gate[1])[0])
        self.assertIn(STRIP, outside._town(self.server))
        self.assertTrue(self.do(type="move", name="A", x=STRIP[0], y=STRIP[1])[0])
        reply = self.desk.submit({"type": "break", "x": gate[0], "y": gate[1], "on": False})
        self.assertEqual((reply[0], reply.status), (False, 400))
        self.assertIn("kasabadan kopar", reply[1])
        # nobody out there: the wall goes back
        self.assertTrue(self.do(type="move", name="A", x=self.here[0], y=self.here[1])[0])
        self.assertTrue(self.do(type="break", x=gate[0], y=gate[1], on=False)[0])
        self.assertNotIn(STRIP, outside._town(self.server))


class NoWayTest(unittest.TestCase):
    """1c: on the strip, Hasan's action stayed "koridorda yürüyor @ Çınarlı Okulu:koridor"."""

    @classmethod
    def setUpClass(cls):
        cls.maze = Maze("cinarli")

    def hasan(self):
        p = make_persona("Hasan", tile=STRIP)
        s = p.scratch
        s.act_address, s.act_description = "Çınarlı:Çınarlı Okulu:koridor:duvar", "koridorda yürüyor"
        s.act_duration, s.on_site, s.planned_path = 30, False, []
        return p

    def steps(self, p, n):
        for _ in range(n):
            p.scratch.on_site = False  # what _note_place says off the action's room
            p._note_no_way(self.maze)

    def test_no_way_for_a_minute_is_waiting_here_said_as_it_is(self):
        p = self.hasan()
        self.steps(p, persona_mod.NO_WAY_STEPS - 1)
        self.assertEqual(p.scratch.act_description, "koridorda yürüyor")
        self.steps(p, 1)
        s = p.scratch
        self.assertEqual(s.act_description, "yol bulamıyor, olduğu yerde bekliyor")
        self.assertEqual(s.act_address, "Çınarlı:sokak")  # where he stands, not the school
        self.assertEqual((s.act_duration, s.no_way, s.on_site), (persona_mod.NO_WAY_WAIT_MIN, "koridor", True))
        self.steps(p, persona_mod.NO_WAY_STEPS * 2)  # waiting here is not asked again
        self.assertEqual(s.act_duration, persona_mod.NO_WAY_WAIT_MIN)
        self.assertEqual(s.act_address, "Çınarlı:sokak")

    def test_a_walk_on_its_way_is_not_counted(self):
        p = self.hasan()
        p.scratch.planned_path = [(19, 66)]
        self.steps(p, persona_mod.NO_WAY_STEPS * 2)
        self.assertEqual(p.scratch.act_description, "koridorda yürüyor")

    def test_the_next_decision_is_told_and_the_note_goes_once_he_moves(self):
        p = self.hasan()
        self.steps(p, persona_mod.NO_WAY_STEPS)
        prompt = cs.build_step_prompt(p, [], [], {})
        self.assertIn("koridor yerine giden bir yol bulamadın; olduğun yerde bekliyorsun", prompt)
        self.assertIn("CURRENT LOCATION: sokak", prompt)
        p.scratch.curr_tile = HASAN_BED
        p._note_no_way(self.maze)
        self.assertIsNone(p.scratch.no_way)

    def test_a_street_tile_has_the_street_as_its_address(self):
        self.assertEqual(self.maze.place_address(STRIP), "Çınarlı:sokak")
        self.assertEqual(self.maze.place_address(HASAN_BED), "Çınarlı:Yılmazların evi:ana oda")


KADER = "Kimsesizlikte duyulan bir ses; belki bu bir işaret, belki rüya. Ama ben, kadere sükûnetle karşılanırım."


class VoiceAgainTest(unittest.TestCase):
    """3: the unseen voice asked Halime "Beni duyuyor musun?" at 05:31:50 and 05:37:00; both
    answers were KADER word for word."""

    def halime(self, heard="Beni duyuyor musun?"):
        return stranger_scratch(player_channel=visitor.VOICE, voice_count=2, visitor_name=None,
                                voice_scene={"where": "Korkmazların evi", "near": []},
                                player_talk=[[visitor.VISITOR, "Beni duyuyor musun?"], [HALIME, KADER]],
                                player_heard=[[visitor.VISITOR, heard]])

    def test_the_same_line_again_names_her_first_answer(self):
        s = self.halime()
        note = cs._visitor_again_note(s)
        self.assertIn("Bu sözü az önce de duydun", note)
        # run 3 (2026-12-07): with her answer quoted she copied it again; named, not quoted
        self.assertNotIn(KADER[:30], note)
        self.assertIn("cevap verdin", note)
        self.assertIn("aynı söz yeniden söylendi", note)
        block = visitor.block(s, note)
        self.assertIn("bu 2. kez", block)
        self.assertIn(note, block)

    def test_a_new_line_has_no_such_note(self):
        self.assertEqual(cs._visitor_again_note(self.halime("Neredesin?")), "")
        self.assertEqual(cs._visitor_again_note(self.halime("beni  DUYUYOR musun?")) != "", True)


class AddressAndNameTest(unittest.TestCase):
    """4: one stranger, "sen" and "siz" from Halime; "ben Deniz" never learned."""

    def test_the_address_comes_with_examples_and_the_other_form_is_measured(self):
        s = stranger_scratch(72, "kaderci", visitor_name=None)
        self.assertIn('Ona "siz" diye hitap ediyorsun. Örneğin: "buyurun", "geldiniz"',
                      visitor.situation(s))
        young = stranger_scratch(20, "meraklı", visitor_name=None)
        self.assertIn('Örneğin: "buyur", "geldin"', visitor.situation(young))
        # live replies (feed.jsonl): measured, never rewritten
        self.assertEqual(visitor.address_slips("Yanınızda bir şey yok, evet.", "sen"), ["yanınızda"])
        self.assertEqual(visitor.address_slips("Yahşı geldiniz, yeni olduğun için şaşırmıyorum.", "siz"),
                         ["olduğun"])
        self.assertEqual(visitor.address_slips("Merhaba. Siz bu kasabaya yeni geldiniz, değil mi?", "siz"), [])
        self.assertEqual(visitor.address_slips("Allah razı olsun, Deniz denizde.", "siz"), [])
        reply = "Adın Deniz mi? İsimler de kaderin bir parçasıdır; sen gel, sen dur."
        with self.assertLogs("persona.visitor", "INFO"):
            visitor.settle(s, reply)
        self.assertEqual((s.player_reply, s.address_slips), (reply, 1))

    def test_ben_and_a_name_is_the_name(self):
        self.assertEqual(visitor.said_name("Merhaba, ben Deniz, bu kasabaya yeni geldim."), "Deniz")
        self.assertEqual(visitor.said_name("Günaydın, ben Deniz. Müsait olunca bana dönebilir misin?"), "Deniz")
        for line in ("Ben Ankara'dan geldim.", "ben de geldim", "Ben Deniz ile geldim.", "Bence Ali, haklı."):
            self.assertIsNone(visitor.said_name(line), line)
        s = stranger_scratch(visitor_name=None)
        visitor.learn(s, "Merhaba, ben Deniz, bu kasabaya yeni geldim.")
        self.assertIn("Karşındaki kişinin adı Deniz; kendisi söyledi", visitor.situation(s))


class WokenByTalkTest(TownCase):
    """4: Zehra, "yatakta uyuyor", answered the stranger at her bed "Uyuyordum, ancak bir soruya
    cevap vermek için uyanıyorum."."""

    def test_a_stranger_talking_at_the_bed_wakes_the_sleeper_and_the_answer_knows(self):
        s = self.a.scratch
        s.add_new_action = lambda address, dur, desc, *a: setattr(s, "act_description", desc)
        s.act_description, s.player_channel, s.player_talk = "yatakta uyuyor", None, []
        s.player_heard, s.visitor_name, s.age, s.soul_parts, s.name = [], None, 34, {}, "A"
        self.desk.visitor["tile"] = list(self.here)
        with mock.patch("persona.needs.is_asleep", side_effect=lambda sc, *a: "uyuyor" in sc.act_description):
            self.assertTrue(self.do(type="say", name="A", text="Bugün neler yapmayı düşünüyorsun?")[0])
        self.assertEqual(s.act_description, "uyandırıldı, gözlerini ovuşturuyor")
        s.player_heard = list(s.player_inbox)
        self.assertIn("seni uykudan uyandırdı", visitor.situation(s))
        visitor.settle(s, "Ha? Kimsiniz?")
        self.assertNotIn("uyandırdı", visitor.situation(s))


DARK_DRIVER = FAKE_DOM + r"""
const sb = { document, console, lastPersonaData: { "Ali Can": {}, "Uyku Su": { sleep: true } },
  walkFrom: {}, personaTile: {}, tileFeet: t => t, isSleepy: d => !!d.sleep };
vm.runInNewContext(code + "\n;this.api = { renderVitals, moodWhy, chipVitals, takeDark };", sb);
const api = sb.api;
const out = {};
const chip = name => { const c = new El("chip"); c.getAttribute = k => (k === "data-persona-name" ? name : null); return c; };
const view = {};
api.takeDark(view, { dark: true, dark_uneasy: true });
api.renderVitals({ mood: "😟 tedirgin", ...view, needs: { hunger: 70 } });
out.uneasy = [byId("sel-why").textContent, byId("sel-dark").hidden];
const c = chip("Ali Can");
api.chipVitals(c, view);
out.badge = [byId("state__Ali_Can").textContent, byId("state__Ali_Can").title, c.has("chip-dark"), c.title];
const s = chip("Uyku Su");
api.chipVitals(s, view);
out.asleep_badge = byId("state__Uyku_Su").textContent;
api.takeDark(view, { dark: true });
out.bold = api.moodWhy(view);
api.takeDark(view, {});
api.renderVitals(view);
api.chipVitals(c, view);
out.light = [byId("sel-why").textContent, byId("sel-dark").hidden, byId("state__Ali_Can").textContent, c.has("chip-dark")];
console.log(JSON.stringify(out));
"""


class DarkOnThePageTest(unittest.TestCase):
    """5: in_dark was in no payload; the page could not show it. The Durum block run in node."""

    @classmethod
    def setUpClass(cls):
        if not shutil.which("node"):
            raise unittest.SkipTest("node yok")
        js = (TEMPLATES / "main_script.html").read_text()
        block = js.split("// ---- simsui")[1].split("// ---- end simsui")[0].split("\n", 1)[1]
        block = re.sub(r"\{% url 'api_start' %\}", "/api/start/", block)
        cls.got = run_node(DARK_DRIVER, block)

    def test_the_card_names_the_dark_and_the_fear_of_it(self):
        self.assertEqual(self.got["uneasy"], ["karanlıktan tedirgin, aç", False])
        self.assertEqual(self.got["bold"], "")  # in the dark, not afraid of it

    def test_the_portrait_badge_says_karanlikta_unless_asleep(self):
        self.assertEqual(self.got["badge"][:3], ["🌑", "karanlıkta", True])
        self.assertIn("karanlıkta", self.got["badge"][3])
        self.assertEqual(self.got["asleep_badge"], "💤")

    def test_light_again_clears_it(self):
        self.assertEqual(self.got["light"], ["", True, "", False])

    def test_the_panel_has_the_mark(self):
        panel = (TEMPLATES / "outside_panel.html").read_text()
        self.assertIn('id="sel-dark"', panel)


class DarkInThePayloadTest(unittest.TestCase):
    def test_the_step_entry_says_dark_and_whether_it_frightens(self):
        from reverie import ReverieServer
        p = make_persona("A")
        p.scratch.money, p.scratch.in_dark = 10, True
        server = ReverieServer.__new__(ReverieServer)
        server.personas = {"A": p}
        server._take_player_reply = lambda name: None
        with mock.patch("persona.emotions.mood", return_value="😟 tedirgin"), \
                mock.patch("persona.health.card", return_value=""), mock.patch("persona.goals.card", return_value=None):
            p.scratch.temperament = {"negative_sensitivity": 1.5}
            entry = server._move_entry("A", (1, 1), "🚶", "yürüyor", None, False)
            self.assertEqual((entry["dark"], entry["dark_uneasy"]), (True, True))
            p.scratch.temperament = {"negative_sensitivity": 0.1}
            entry = server._move_entry("A", (1, 1), "🚶", "yürüyor", None, False)
            self.assertEqual((entry["dark"], "dark_uneasy" in entry), (True, False))
            p.scratch.in_dark = False
            self.assertNotIn("dark", server._move_entry("A", (1, 1), "🚶", "yürüyor", None, False))


if __name__ == "__main__":
    unittest.main()
