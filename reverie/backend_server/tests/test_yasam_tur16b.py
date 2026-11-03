"""Regression tests for the run-15 review (hakem-kosu15, top-8 #1, #3, #5; "reach 90" 3):
ghost tile events left on every tile of a walk, a walk to someone far that keeps the old
caption and restarts for every line, compaction on one's own exit step and at the ceiling
mid-scene, an unasked plan presupposed at the door, and a running joke in every line.
No real Claude calls."""

import datetime
import json
import os
import tempfile
from types import SimpleNamespace as N
from unittest import mock

import reverie
from maze import Maze
from persona.cognitive_modules.perceive import perceive
from persona.memory_structures.associative_memory import AssociativeMemory
from persona.prompt_template import claude_structure as cs
from persona.prompt_template.claude_structure import SocialDecision, StepResponse
from tests.test_persona import Grid, make_persona
from tests.test_reverie_api import make_step_server
from tests.test_yasam_tur9a import COUNTER, MIN
from tests.test_yasam_tur9b import at
from tests.test_yasam_tur14b import DORM_ROOM, Town, client_for, maria_with_plan, resident

ISA, MARIA, KLAUS = "Isabella Rodriguez", "Maria Lopez", "Klaus Mueller"
LIMIT = cs.COMPACTION_TOKEN_LIMIT
SEC = datetime.timedelta(seconds=1)
# Run 15: Klaus's 16:45 action, perceived by Maria at 17:48, 18:32 and 19:02 while he wrote
CHANGING = "odasına dönüp üzerini değiştiriyor"
WRITING = "masasında makalesinin ikinci bölümünü yazıyor"


# --------------------------------------------------------------------------- 1. ghost events

class TileMaze:
    """One open room with the real Maze event methods (and what perceive needs)."""

    add_event_from_tile = Maze.add_event_from_tile
    remove_event_from_tile = Maze.remove_event_from_tile
    remove_subject_events_from_tile = Maze.remove_subject_events_from_tile
    turn_event_from_tile_idle = Maze.turn_event_from_tile_idle

    def __init__(self, size=10):
        self.size = size
        self.tiles = [[{"world": "the Ville", "sector": "Dorm", "arena": "common room",
                        "game_object": "", "events": set()} for _ in range(size)]
                      for _ in range(size)]

    def access_tile(self, tile):
        return self.tiles[tile[1]][tile[0]]

    def get_tile_path(self, tile, level):
        return "the Ville:Dorm:common room"

    def get_nearby_tiles(self, tile, vision_r):
        return [(x, y) for x in range(self.size) for y in range(self.size)
                if abs(x - tile[0]) <= vision_r and abs(y - tile[1]) <= vision_r]

    def events_of(self, subject):
        return {(x, y): {e[3] for e in t["events"] if e[0] == subject}
                for y, row in enumerate(self.tiles) for x, t in enumerate(row)
                if any(e[0] == subject for e in t["events"])}


class Walker:
    """A persona stand-in that follows a route; its event is (name, is, action)."""

    def __init__(self, name, action, route=()):
        self.name = name
        self.route = list(route)
        s = self.scratch = N(chatting_with=None, chat=None, act_pronunciatio="🚶",
                             act_description=action, planned_path=[(0, 0)], money=0,
                             player_reply=None)
        s.get_curr_event_and_desc = lambda: (name, "is", s.act_description, s.act_description)
        s.get_curr_obj_event_and_desc = lambda: ("", None, None, None)

    async def move(self, maze, personas, personas_tile, curr_tile, curr_time):
        nxt = self.route.pop(0) if self.route else curr_tile
        return nxt, "🚶", self.scratch.act_description, False


def observer(tile):
    p = make_persona(MARIA, tile)
    s = p.scratch
    s.vision_r, s.att_bandwidth, s.retention = 8, 8, 5
    s.curr_time = at(17, 48)
    p.s_mem = N(tree={})
    folder = tempfile.mkdtemp()
    kw = {"kw_strength_event": {}, "kw_strength_thought": {}}
    for name, data in (("nodes.json", {}), ("kw_strength.json", kw)):
        with open(os.path.join(folder, name), "w") as f:
            json.dump(data, f)
    p.a_mem = AssociativeMemory(folder)
    return p


class GhostTileEventTest(Town):
    """#1: a walker's event is only on the tile it stands on; the old action is gone."""

    def walk(self):
        klaus = Walker(KLAUS, CHANGING, route=[(3, 2), (4, 2)])
        maria = Walker(MARIA, "odasında ders çalışıyor")
        server = make_step_server([klaus, maria])
        server.personas_tile = {KLAUS: (2, 2), MARIA: (6, 6)}
        server.maze = maze = TileMaze()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with (mock.patch.object(reverie, "fs_temp_storage", tmp.name),
              mock.patch.object(reverie, "fs_storage_runs", tmp.name),
              mock.patch.object(reverie.emotions, "mood", return_value="calm"),
              mock.patch.object(reverie.cli, "print_error")):
            for action in (CHANGING, WRITING, WRITING):  # A -> B -> C, the action changes
                klaus.scratch.act_description = action
                env = {n: {"x": t[0], "y": t[1]} for n, t in server.personas_tile.items()}
                server._process_step_unlocked({"environment": env})
        return maze

    def test_event_only_on_the_tile_he_stands_on(self):
        maze = self.walk()
        self.assertEqual(maze.events_of(KLAUS), {(4, 2): {WRITING}})

    def test_observer_perceives_only_the_current_action(self):
        maze = self.walk()
        maria = observer((6, 6))
        seen = [n.description for n in perceive(maria, maze) if n.subject == KLAUS]
        self.assertEqual(seen, [f"{KLAUS} is {WRITING}"])

    def test_old_action_out_of_retention_is_not_perceived_again(self):
        maze = self.walk()
        maria = observer((6, 6))
        # 16:45 she saw him change; later events pushed it out of `retention`
        maria.a_mem.add_event(at(16, 45), None, KLAUS, "is", CHANGING,
                              f"{KLAUS} is {CHANGING}", set(), 5, CHANGING, [])
        for i in range(6):
            maria.a_mem.add_event(at(17, i), None, MARIA, "is", f"okuyor {i}",
                                  f"{MARIA} is okuyor {i}", set(), 5, "okuyor", [])
        seen = [n.description for n in perceive(maria, maze) if n.subject == KLAUS]
        self.assertNotIn(f"{KLAUS} is {CHANGING}", seen)


# --------------------------------------------------------------------------- 2. far approach

BREAK = "Müşteri koltuklarından birine oturup kısa bir mola veriyor"


def isabella_on_a_break():
    isa, klaus = make_persona(ISA, (1, 1)), make_persona(KLAUS, (8, 8))
    s = isa.scratch
    s.act_description, s.act_pronunciatio = BREAK, "🪑"
    s.act_address = "w:cafe:kitchen:coffee machine"
    s.act_start_time, s.act_duration, s.curr_time = at(13, 1), 30, at(13, 1)
    return isa, klaus, {ISA: isa, KLAUS: klaus}


class FarApproachCaptionTest(Town):
    """#3: a line to someone out of earshot is a walk in the caption, once per line."""

    def say(self, isa, personas, line):
        with mock.patch("persona.persona.cli"):
            return isa._process_step_response(
                StepResponse(continuing=True, social=SocialDecision(True, KLAUS, line)),
                Grid(set()), personas, [])

    def test_walk_to_klaus_is_the_caption(self):
        isa, _klaus, personas = isabella_on_a_break()
        tile, _emoji, description = self.say(isa, personas, "Klaus, makalen nasıl gidiyor?")
        self.assertTrue(isa.scratch.planned_path)
        self.assertNotEqual(tuple(tile), (1, 1))
        self.assertEqual(isa.scratch.act_description, "Klaus'un yanına gidiyor")
        self.assertTrue(description.startswith("Klaus'un yanına gidiyor @ "), description)

    def test_one_walk_per_line(self):
        isa, _klaus, personas = isabella_on_a_break()
        self.say(isa, personas, "Klaus, makalen nasıl gidiyor?")
        isa.scratch.planned_path, isa.scratch.act_path_set = [], False  # a line stopped her
        isa.scratch.curr_time += 10 * SEC
        with mock.patch.object(isa, "_approach", wraps=isa._approach) as approach:
            self.say(isa, personas, "Klaus, bir kahve ister misin?")
        approach.assert_not_called()

    def test_arrival_gives_the_action_back_and_no_second_walk(self):
        isa, klaus, personas = isabella_on_a_break()
        self.say(isa, personas, "Klaus, makalen nasıl gidiyor?")
        isa.scratch.curr_tile, isa.scratch.planned_path = (7, 8), []
        self.assertTrue(isa._approach_is_over(personas, [(KLAUS, ("is", "x"), 1)], Grid(set())))
        self.assertEqual(isa.scratch.act_description, BREAK)
        # 19:03: Klaus's second line to Maria stepping out walked him over again
        isa.scratch.curr_tile, isa.scratch.curr_time = (1, 1), at(13, 3)
        with mock.patch.object(isa, "_approach", wraps=isa._approach) as approach:
            self.say(isa, personas, "Klaus, bekle!")
        approach.assert_not_called()
        self.assertEqual(isa.scratch.act_description, BREAK)


# --------------------------------------------------------------------------- 3. compaction

class CompactionInLiveSceneTest(Town):
    """#5: not on one's own exit step inside a live scene; near the ceiling the first
    quiet step compacts instead of the ceiling mid-scene."""

    def client(self, p):
        client, patcher = client_for(p)
        self.addCleanup(patcher.stop)
        return client

    def klaus_walking_out(self, line_ago, maria_here=True):
        now = at(20, 50)
        klaus = resident(KLAUS, DORM_ROOM, now)
        klaus.scratch.act_description = "odasına dönüp masasında makale notlarını gözden geçiriyor"
        klaus.scratch.planned_path = [(2, 1), (3, 1)]
        klaus.a_mem = N(seq_chat=[N(object=MARIA, created=now - 2 * MIN, filling=[
            [KLAUS, "İyi geceler Maria, yarın rövanş."],
            [MARIA, "Tost için sağ ol. Bir dahaki turda kenarlar senin."]])])
        klaus._last_line_at = now - line_ago
        klaus._in_building = [MARIA] if maria_here else []
        return klaus

    def test_own_exit_step_in_a_live_scene_waits(self):
        client = self.client(self.klaus_walking_out(20 * SEC))
        self.assertFalse(client._compaction_due(LIMIT + 1000))

    def test_first_step_after_the_scene_compacts(self):
        client = self.client(self.klaus_walking_out(6 * MIN))
        self.assertTrue(client._compaction_due(LIMIT + 1000))

    def test_partner_out_of_the_building_compacts(self):
        client = self.client(self.klaus_walking_out(20 * SEC, maria_here=False))
        self.assertTrue(client._compaction_due(LIMIT + 1000))

    def test_ceiling_still_compacts_on_the_exit_step(self):
        client = self.client(self.klaus_walking_out(20 * SEC))
        self.assertTrue(client._compaction_due(client._defer_ceiling()))

    def isabella_with_company(self, line_ago):
        now = at(11, 5)
        isa = resident(ISA, COUNTER, now)
        isa.scratch.act_description = "tezgâhın arkasında bardak siliyor"
        isa._in_room = [MARIA, KLAUS]
        isa.a_mem = N(seq_chat=[N(object=MARIA, created=now - 10 * MIN, filling=[
            [MARIA, "Kahve limiti mi? Kuantum mekaniğinde limit yok Klaus."]])])
        isa._last_line_at = now - line_ago
        return isa

    def test_near_the_ceiling_a_quiet_step_compacts(self):
        client = self.client(self.isabella_with_company(6 * MIN))
        self.assertFalse(client._compaction_due(LIMIT + 1000), "company, far from the ceiling")
        self.assertTrue(client._compaction_due(client._defer_ceiling() - 3000))

    def test_near_the_ceiling_a_live_scene_still_waits(self):
        client = self.client(self.isabella_with_company(30 * SEC))
        self.assertFalse(client._compaction_due(client._defer_ceiling() - 3000))
        self.assertTrue(client._compaction_due(client._defer_ceiling()))


# --------------------------------------------------------------------------- 4. unasked plan

class UnaskedPlanIsAQuestionTest(Town):
    """reach-90 #3: an unasked plan is named as unasked, the walk to the door is to ask."""

    def test_prompt_names_that_he_does_not_know(self):
        maria = maria_with_plan(at(19, 0))
        resident(KLAUS, DORM_ROOM, at(19, 0))
        maria._in_building = [KLAUS]
        line = cs._unasked_plan_lines(maria)[0]
        self.assertIn("Klaus'a henüz sormadın", line)
        self.assertIn("Klaus bundan habersiz", line)
        self.assertIn("önce sor", line)

    def test_walk_to_his_door_is_to_ask(self):
        maria = maria_with_plan(at(18, 59))
        maria.scratch.curr_tile = (14, 0)
        klaus = resident(KLAUS, DORM_ROOM, at(18, 59), tile=(19, 3))
        maria._in_building = [KLAUS]
        personas = {MARIA: maria, KLAUS: klaus}
        desc = "Klaus'un odasına gidip kapıyı çalıyor"
        self.assertEqual(maria._named_nearby(desc, [], personas), KLAUS)
        maria._approaching = KLAUS  # what _process_step_response does with it
        maria.scratch.curr_tile = (18, 3)
        self.assertTrue(maria._approach_is_over(personas, [(KLAUS, ("is", "x"), 1)]))
        arrival = maria._arrival_context
        self.assertIn("oyun gecesi", arrival)
        self.assertIn("Klaus bundan habersiz", arrival)
        self.assertIn("önce sor", arrival)

    def test_plain_walk_up_has_no_question(self):
        maria = maria_with_plan(at(18, 59))
        klaus = resident(KLAUS, DORM_ROOM, at(18, 59), tile=(2, 1))
        maria._approaching = KLAUS
        self.assertTrue(maria._approach_is_over({MARIA: maria, KLAUS: klaus},
                                                [(KLAUS, ("is", "x"), 1)]))
        self.assertNotIn("habersiz", maria._arrival_context)


# --------------------------------------------------------------------------- 5. running joke

# Run 15, 11:00-11:10 at the cafe table (Maria's "kuantum" in 4 of her 5 lines)
SCENE = [
    [MARIA, "Selam Klaus! Bu sabah kafeye biraz kuantum gibi geldim, ama parti mi? "
            "Belki gelirim, sen de gelirsen iyi olur."],
    [ISA, "Kuantum gibi gel, kek ve sandviç seni bekliyor. Klaus da gelirse masayı "
          "genişletiriz."],
    [MARIA, "Klaus, sen de mi kahvaltıya buraya geldin? Bu sabah kuantum enerjimi kahveden "
            "almaya çalışıyorum, senin yanında biraz daha şansım olur mu acaba?"],
    [KLAUS, "Kahve olsun ama küçük. Bu hafta kendime kahve limiti koydum, kimse ciddiye "
            "almıyor."],
    [MARIA, "Açlık da bir tür potansiyel enerji, Klaus. Sandviç gelince ikimiz de boşalmadan "
            "doluruz."],
    [MARIA, "Kahve limiti mi? Kuantum mekaniğinde limit yok Klaus, sadece belirsizlik var. "
            "Sen de bir köpükle idare et."],
    [KLAUS, "Köpük de fiyata dahil herhâlde. Bu kafenin fiyatlandırması da kuantum gibi."],
    [MARIA, "Ölçtükçe fiyat değişiyor demek, kafe de tam bir kuantum sistemi. Sandviçi "
            "gözlemleyince fiyatını öğreneceğiz herhâlde."],
]


class RepeatedTopicTest(Town):
    """reach-90 #3: a word one keeps saying in this talk is named in the talk context."""

    def test_own_repeated_word_is_counted(self):
        self.assertEqual(cs._repeated_words(SCENE, MARIA), [("kuantum", 4)])

    def test_others_and_names_do_not_count(self):
        self.assertEqual(cs._repeated_words(SCENE, KLAUS), [])
        self.assertEqual(cs._repeated_words(SCENE, ISA), [])

    def test_named_in_the_conversation_section(self):
        maria = resident(MARIA, "the Ville:Hobbs Cafe:cafe:cafe customer seating", at(11, 10))
        text = cs.build_step_prompt(maria, [], [], {}, conversation_context=SCENE)
        self.assertIn('Bu konuşmada "kuantum" sözünü 4 kez kullandın', text)
        klaus = resident(KLAUS, "the Ville:Hobbs Cafe:cafe:cafe customer seating", at(11, 10))
        self.assertNotIn("Bu konuşmada", cs.build_step_prompt(klaus, [], [], {},
                                                              conversation_context=SCENE))
