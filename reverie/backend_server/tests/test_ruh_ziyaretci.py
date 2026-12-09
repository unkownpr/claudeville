"""Every resident's soul (persona/soul.py) and the owner as a stranger nobody knows
(persona/visitor.py, outside.py): an unseen voice, a body on the map, a phone message from an
unknown number, the name learned only by the one told, save and load, and no model call added.
The page side (Kasaba, walking, Mesaj at) is run by node. FakeLLM only; no real calls."""

import datetime
import glob
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import outside
import reverie
from maze import Maze
from persona import persist, soul, visitor
from persona.prompt_template import claude_structure as cs
from persona.prompt_template import local_prompt
from persona.turkce import fold
from tests.fakes import FakeLLM
from tests.test_adim_dongusu import NAME, Loop
from tests.test_dunya import NOON, WorldCase, open_tile
from tests.test_outside_page import ShowScriptRunTest, render
from tests.test_persona import make_persona

REPO = Path(__file__).resolve().parents[3]
BASES = REPO / "environment/frontend_server/storage/base"
LONGEST = max((json.load(open(f, encoding="utf-8")) for f in
               glob.glob(str(BASES / "cinarli_n16/personas/*/bootstrap_memory/scratch.json"))),
              key=lambda d: len(json.dumps(d["soul_parts"], ensure_ascii=False)))


def resident_scratches():
    """(set, name, scratch dict) of every resident in every set the start panel offers."""
    for base in reverie.START_BASES.values():
        folder = BASES / base.removeprefix("base_")
        for path in sorted(folder.glob("personas/*/bootstrap_memory/scratch.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            yield base, data["name"], data


class SoulDataTest(unittest.TestCase):
    def test_every_resident_of_every_set_has_a_full_soul(self):
        seen = 0
        for base, name, data in resident_scratches():
            with self.subTest(base=base, name=name):
                seen += 1
                self.assertTrue(str(data.get("soul") or "").strip(), "core soul empty")
                parts = data.get("soul_parts") or {}
                for key in soul.PARTS:
                    self.assertTrue(str(parts.get(key) or "").strip(), f"{key} empty")
                self.assertIn(parts.get("bilinmeyene"), soul.TEMPERS)
                people = parts.get("insanlar") or {}
                self.assertGreaterEqual(len(people), 2)
                self.assertTrue(all(str(v).strip() for v in people.values()))
        self.assertEqual(seen, 6 + 8 + 16 + 3 + 10)

    def test_the_soul_knows_only_this_world(self):
        words = ("simulasyon", "yapay zeka", "oyuncu", "kullanici", "ziyaretci", "model")
        for _, name, data in resident_scratches():
            text = fold(json.dumps(data["soul_parts"], ensure_ascii=False))
            for w in words:
                self.assertNotIn(w, text, f"{name}: {w}")


class SoulPromptTest(unittest.TestCase):
    def persona(self, parts=None):
        p = make_persona(NAME)
        p.scratch.soul_parts = parts if parts is not None else LONGEST["soul_parts"]
        p.scratch.act_address = "the Ville:Bakery:kitchen:oven"
        return p

    def step_prompt(self, p, nearby=()):
        with mock.patch.multiple(cs.emotions, DB_PATH=":memory:", _store=None, _minds={}):
            return cs.build_step_prompt(p, [], list(nearby), {"S": {"A": ["o"]}})

    def test_at_most_two_parts_picked_by_the_moment(self):
        sc = self.persona().scratch
        who = next(iter(LONGEST["soul_parts"]["insanlar"]))
        quiet = soul.pick(sc, now=NOON)
        self.assertEqual(len(quiet), 1)
        both = soul.pick(sc, [who], unknown=True, now=NOON)
        self.assertEqual(len(both), 2)
        self.assertTrue(both[0].startswith("Your belief:"))
        self.assertIn("You and " + who.split()[0], both[1])
        # the hour turns the quiet part round
        self.assertNotEqual(soul.pick(sc, now=NOON), soul.pick(sc, now=NOON + datetime.timedelta(hours=1)))
        self.assertEqual(soul.pick(make_persona(NAME).scratch), [])

    def test_core_temper_line_is_in_the_fixed_identity(self):
        p = self.persona()
        line = soul.core_line(p.scratch)
        self.assertIn(LONGEST["soul_parts"]["bilinmeyene"], line)
        self.assertIn(line, cs.build_initial_prompt(p))
        self.assertIn(line, local_prompt.identity_block(p))

    def test_step_prompt_grows_by_at_most_250_tokens(self):
        worst = 0
        for _, name, data in resident_scratches():
            people = list(data["soul_parts"]["insanlar"])
            nearby = [(people[0], "oturuyor")]
            bare, rich = self.persona({}), self.persona(data["soul_parts"])
            for p in (bare, rich):
                p.scratch.player_heard = []
            grown = len(self.step_prompt(rich, nearby)) - len(self.step_prompt(bare, nearby))
            rich.scratch.player_inbox = bare.scratch.player_inbox = [[visitor.VISITOR, "Kim var?"]]
            grown = max(grown, len(self.step_prompt(rich, nearby)) - len(self.step_prompt(bare, nearby)))
            worst = max(worst, grown)
        tokens = worst / local_prompt.CHARS_PER_TOKEN
        print(f"\nstep prompt soul growth: worst +{worst} chars ~ +{tokens:.0f} tokens")
        self.assertLessEqual(tokens, 250)


class StrangerCase(WorldCase):
    def setUp(self):
        super().setUp()
        self.maze = self.server.maze = Maze("cinarli")
        self.here = open_tile(self.maze)
        self.a, self.b = self.server.personas["A"], self.server.personas["B"]
        self.server.personas_tile = {"A": self.here, "B": (self.here[0] + 2, self.here[1])}
        for p in (self.a, self.b):
            p.scratch.name = p.name
            p.scratch.act_description = "okuyor"
            p.scratch.vision_r = 8
            p.note_visitor_unanswered = lambda line: None
        trust = mock.patch.object(outside.emotions, "relation", return_value=None)
        trust.start()
        self.addCleanup(trust.stop)
        self.asleep = set()
        sleep = mock.patch("persona.needs.is_asleep", side_effect=lambda s, *a: s.name in self.asleep)
        sleep.start()
        self.addCleanup(sleep.stop)

    def feed(self, kind):
        return [i for i in self.desk.feed_after(0) if i["type"] == kind]

    def step(self):
        """A step start: queued commands, phone delivery, who sees the body."""
        self.desk.apply_pending(self.server)


class VoiceTest(StrangerCase):
    def test_a_word_without_a_body_is_not_heard(self):
        # 2026-12-08: no unseen voice any more; a spoken line needs the body near
        reply = self.do(type="say", name="A", text="Korkma, ben buradayım")
        self.assertFalse(reply[0])
        s = self.a.scratch
        self.assertEqual((s.player_inbox, getattr(s, "voice_count", 0) or 0), ([], 0))
        self.assertEqual(self.feed("say"), [])

    def test_a_voice_waiting_in_an_old_save_is_still_put_to_them(self):
        s = self.a.scratch
        s.player_channel, s.voice_count = visitor.VOICE, 2
        s.player_heard = [[visitor.VISITOR, "Korkma, ben buradayım"]]
        block = visitor.block(s)
        self.assertIn(visitor.MARK, block)
        self.assertIn('Görünmeyen ses: "Korkma, ben buradayım"', block)
        self.assertIn("Bu sesi daha önce de duydun; bu 2. kez.", block)
        self.assertNotIn("ziyaretci", fold(block))

    def test_the_whole_step_prompt_names_no_visitor(self):
        p = make_persona(NAME)
        p.scratch.act_address = "the Ville:Bakery:kitchen:oven"
        p.scratch.soul_parts = LONGEST["soul_parts"]
        p.scratch.player_channel = visitor.VOICE
        p.scratch.player_inbox = [[visitor.VISITOR, "Duyuyor musun beni?"]]
        with mock.patch.multiple(cs.emotions, DB_PATH=":memory:", _store=None, _minds={}):
            prompt = cs.build_step_prompt(p, [], [], {"S": {"A": ["o"]}})
        self.assertIn("kaynağını göremediğin bir ses", prompt)
        self.assertNotIn("ziyaretci", fold(prompt))
        self.assertTrue(visitor.in_prompt(prompt))


class BodyTest(StrangerCase):
    def test_enter_at_the_edge_walk_round_walls_and_leave(self):
        self.assertFalse(self.do(type="walk", x=1, y=1)[0])  # not in town yet
        self.assertTrue(self.do(type="enter")[0])
        tile = tuple(self.desk.visitor["tile"])
        w, h = self.maze.maze_width, self.maze.maze_height
        edge = min(tile[0], tile[1], w - 1 - tile[0], h - 1 - tile[1])
        self.assertTrue(self.maze.walkable(tile))
        self.assertLessEqual(edge, 4)  # the town's edge (135, 50); the strip round the map is no way in
        self.assertFalse(self.do(type="enter")[0])
        wall = next((x, y) for y in range(h) for x in range(w) if not self.maze.walkable((x, y)))
        bad = self.do(type="walk", x=wall[0], y=wall[1])
        self.assertEqual((bad[0], bad[1]), (False, "Oraya yürünemez (duvar ya da engel)."))
        goal = (self.here[0], self.here[1] + 1)
        reply = self.desk.submit({"type": "walk", "x": goal[0], "y": goal[1]})
        self.assertTrue(reply[0], reply[1])
        path = [tuple(t) for t in reply.extra["path"]]
        self.assertTrue(all(self.maze.walkable(t) for t in path))
        self.assertTrue(all(abs(a[0] - b[0]) + abs(a[1] - b[1]) == 1 for a, b in zip(path, path[1:])))
        self.step()
        self.assertEqual(tuple(self.desk.visitor["tile"]), goal)
        self.assertEqual(self.desk.visitor["near"], ["A", "B"])
        self.assertTrue(self.do(type="leave")[0])
        self.assertIsNone(self.desk.visitor["tile"])

    def test_a_walk_moves_the_body_at_once_without_a_step(self):
        # 2026-12-09: the walk waited for the next sim step; the page's poll read the old tile
        # back, so each arrow walked from the start again (one tile, then stuck)
        self.do(type="enter")  # entering waits for the step: the sim places the body
        start = tuple(self.desk.visitor["tile"])
        goal = (self.here[0] - 1, self.here[1])  # open_tile: the row round A is walkable
        self.assertTrue(self.desk.submit({"type": "walk", "x": goal[0], "y": goal[1]})[0])
        self.assertEqual(tuple(self.desk.visitor["tile"]), goal)
        self.assertEqual(self.desk.visitor["near"], ["A", "B"])
        nxt = (goal[0] - 1, goal[1])
        reply = self.desk.submit({"type": "walk", "x": nxt[0], "y": nxt[1]})
        self.assertTrue(reply[0], reply[1])
        self.assertEqual([tuple(t) for t in reply.extra["path"]], [goal, nxt])
        self.assertEqual(self.desk.submit({"type": "say", "name": "A", "text": "Selam"})[1],
                         "Yanındasın: yüz yüze söyledin.")
        self.step()  # the queued walks change nothing more; A has seen the stranger
        self.assertEqual(tuple(self.desk.visitor["tile"]), nxt)
        self.assertNotEqual(start, nxt)
        self.assertEqual([i["type"] for i in self.desk.feed_after(0)].count("walk"), 2)
        self.assertTrue(self.a.scratch.sightings)

    def walk_next_to_a(self):
        self.do(type="enter")
        self.do(type="walk", x=self.here[0], y=self.here[1] - 1)

    def test_residents_near_see_a_stranger_once(self):
        self.walk_next_to_a()
        sights = [i["text"] for i in self.a.scratch.sightings]
        self.assertIn("Daha önce kasabada hiç görmediğin bir yabancı buralarda dolaşıyor", sights)
        self.a.scratch.sightings = []
        self.step()
        self.assertEqual(self.a.scratch.sightings, [])  # once a visit

    def test_a_word_face_to_face_is_a_stranger_and_heard_around(self):
        self.walk_next_to_a()
        self.b.scratch.sightings = []
        reply = self.do(type="say", name="A", text="Merhaba, buralı değilim")
        self.assertEqual(reply[1], "Yanındasın: yüz yüze söyledin.")
        s = self.a.scratch
        self.assertEqual(s.player_channel, visitor.BODY)
        s.player_heard, s.player_inbox = s.player_inbox, []
        block = visitor.block(s)
        self.assertIn("daha önce kasabada hiç görmediğin biri", block)
        self.assertIn('Yabancı: "Merhaba, buralı değilim"', block)
        self.assertIn("Adını bilmiyorsun.", block)
        heard = [i["text"] for i in self.b.scratch.sightings]
        self.assertEqual(heard, ["Tanımadığın bir yabancı A'ya şöyle dedi: Merhaba, buralı değilim"])

    def test_a_line_of_another_channel_waits_for_the_step(self):
        self.do(type="phone", name="A", text="bir")  # read at once: awake, off shift
        self.assertEqual(self.a.scratch.player_channel, visitor.PHONE)
        self.walk_next_to_a()
        self.do(type="say", name="A", text="iki")  # body: waits until the message is answered
        self.assertEqual(self.a.scratch.player_inbox, [[visitor.VISITOR, "bir"]])
        self.assertEqual(self.desk.queued("say", "A"), 1)


class EntryTest(unittest.TestCase):
    def test_the_body_comes_in_where_a_way_leads_into_town(self):
        # 2026-12-09: two tiles of Yusuf's room open onto the strip round cinarli's map; the
        # strip joined "town" and the body came in at (0, 0), from where no click reached town
        from types import SimpleNamespace
        maze = Maze("cinarli")
        strip = maze.region({(0, 0)})
        for base in ("cinarli_n6", "cinarli_n8", "cinarli_n16"):
            people = {}
            for f in glob.glob(str(REPO / f"environment/frontend_server/storage/base/{base}/personas/*/bootstrap_memory/scratch.json")):
                with open(f, encoding="utf-8") as fh:
                    people[f] = SimpleNamespace(scratch=SimpleNamespace(**json.load(fh)))
            self.assertTrue(people, base)
            desk = SimpleNamespace(entry=None)
            entry = outside._entry_tile(desk, SimpleNamespace(maze=maze, personas=people))
            self.assertNotIn(entry, strip, base)
            self.assertFalse((0, 0) in outside._town(SimpleNamespace(maze=maze, personas=people)), base)


class NameTest(StrangerCase):
    def test_only_the_one_told_learns_the_name(self):
        self.do(type="enter")
        self.do(type="walk", x=self.here[0], y=self.here[1] - 1)
        self.do(type="say", name="A", text="Merhaba, adım Deniz.")
        self.assertEqual((self.a.scratch.visitor_name, self.a.scratch.visitor_name_from), ("Deniz", None))
        self.assertIsNone(getattr(self.b.scratch, "visitor_name", None))
        s = self.a.scratch
        s.player_heard, s.player_inbox = s.player_inbox, []
        self.assertIn('Deniz: "Merhaba, adım Deniz."', visitor.block(s))

    def test_the_name_spreads_only_as_gossip(self):
        self.a.scratch.visitor_name = "Deniz"
        lines = [["A", "Dün Deniz diye biri geldi, tuhaf biriydi."]]
        self.assertIsNone(visitor.hear_name(self.b.scratch, [["A", "Bugün hava güzel"]], self.server.personas))
        self.assertEqual(visitor.hear_name(self.b.scratch, lines, self.server.personas), "Deniz")
        self.assertEqual(self.b.scratch.visitor_name_from, "A")
        s = self.b.scratch
        s.player_channel, s.player_heard = visitor.BODY, [[visitor.VISITOR, "Selam"]]
        self.assertIn("Başkalarından duyduğun kadarıyla adı Deniz", visitor.block(s))

    def test_said_name_reads_only_a_name(self):
        for text, name in (("Adım Deniz", "Deniz"), ("benim adım Ece, sen?", "Ece"),
                           ("İsmim Kerem", "Kerem"), ("bir adım attım", None),
                           ("Adım adım gidelim", None), ("Adım Adım", None),
                           ("adımı Deniz attı", None), ("Merhaba", None)):
            self.assertEqual(visitor.said_name(text), name, text)


class PhoneTest(StrangerCase):
    def test_a_message_to_a_sleeper_is_read_in_the_morning(self):
        self.asleep.add("A")
        self.assertEqual(self.do(type="phone", name="A", text="Merhaba, adım Deniz")[1], "Mesaj gönderildi.")
        self.step()
        s = self.a.scratch
        self.assertEqual(len(s.phone_inbox), 1)
        self.assertEqual((s.player_inbox, self.feed("phone_seen")), ([], []))
        self.assertIsNone(getattr(s, "visitor_name", None))  # not read, not learned
        self.asleep.clear()
        self.step()
        self.assertEqual(s.phone_inbox, [])
        self.assertEqual((s.player_channel, s.player_inbox), (visitor.PHONE, [[visitor.VISITOR, "Merhaba, adım Deniz"]]))
        self.assertEqual(self.feed("phone_seen")[-1]["name"], "A")
        self.assertEqual(s.visitor_name, "Deniz")
        s.player_heard, s.player_inbox = s.player_inbox, []
        block = visitor.block(s)
        self.assertIn("Telefonuna kendini Deniz diye tanıtan birinden mesaj geldi", block)
        self.assertIn("Cevap yazmak zorunda değilsin", block)

    def test_on_shift_a_message_waits_half_an_hour(self):
        s = self.a.scratch
        with mock.patch.object(outside.heart, "shifts_today",
                               return_value=[(NOON.replace(hour=8), NOON.replace(hour=18), "Has Fırın")]):
            self.do(type="phone", name="A", text="Müsait misin?")
            self.assertEqual(len(s.phone_inbox), 1)
            self.server.curr_time = NOON + datetime.timedelta(minutes=29)
            self.step()
            self.assertEqual(len(s.phone_inbox), 1)
            self.server.curr_time = NOON + datetime.timedelta(minutes=30)
            self.step()
        self.assertEqual(s.phone_inbox, [])

    def test_a_message_may_go_unanswered_without_a_retry(self):
        s = make_persona(NAME).scratch
        s.player_channel, s.player_heard = visitor.PHONE, [[visitor.VISITOR, "Orada mısın?"]]
        self.assertEqual(visitor.settle(s, None), [[visitor.VISITOR, "Orada mısın?"]])
        self.assertEqual((s.player_reply, s.player_tries, s.player_inbox), (None, 0, []))
        s.player_heard = [[visitor.VISITOR, "Merhaba"]]
        visitor.settle(s, "Kimsiniz? Numaramı nereden buldunuz?")
        self.assertEqual((s.player_reply, s.player_reply_channel), ("Kimsiniz? Numaramı nereden buldunuz?", "phone"))

    def test_too_many_unread_messages_wait(self):
        self.asleep.add("A")
        self.do(type="phone", name="A", text="bir")
        self.do(type="phone", name="A", text="iki")
        reply = self.do(type="phone", name="A", text="üç")
        self.assertEqual((reply[0], reply.status), (False, 409))


class SaveLoadTest(StrangerCase):
    def test_the_body_and_what_was_learned_survive_a_restart(self):
        self.do(type="enter")
        goal = (self.here[0], self.here[1] - 1)
        self.do(type="walk", x=goal[0], y=goal[1])
        self.do(type="say", name="A", text="Adım Deniz")
        again = outside.Desk(self.dir, self.server)
        self.assertEqual(tuple(again.visitor["tile"]), goal)
        self.do(type="leave")
        self.assertIsNone(outside.Desk(self.dir, self.server).visitor["tile"])
        s = make_persona(NAME).scratch
        s.visitor_name, s.visitor_name_from, s.voice_count = "Deniz", "Cemal Aydın", 3
        s.player_channel, s.phone_inbox = visitor.PHONE, [{"text": "selam", "at": NOON.isoformat()}]
        back = make_persona(NAME).scratch
        persist.load_state(back, json.loads(json.dumps(persist.dump_state(s))))
        for key in ("visitor_name", "visitor_name_from", "voice_count", "player_channel", "phone_inbox"):
            self.assertEqual(getattr(back, key), getattr(s, key), key)


class NoModelCallTest(StrangerCase):
    def test_the_stranger_layer_asks_no_model(self):
        with FakeLLM([]) as fake:
            self.do(type="say", name="A", text="Kim var?")
            self.do(type="enter")
            self.do(type="walk", x=self.here[0], y=self.here[1] - 1)
            self.do(type="say", name="B", text="Merhaba")
            self.asleep.add("A")
            self.do(type="phone", name="A", text="Adım Deniz")
            self.asleep.clear()
            self.step()
            visitor.hear_name(self.b.scratch, [["A", "Deniz geldi"]], self.server.personas)
            soul.pick(self.a.scratch, ["B"], unknown=True, now=NOON)
        self.assertEqual(len(fake.calls), 0)


class OneCallTest(Loop):
    def test_a_phone_answer_rides_on_the_step_call(self):
        p = self.resident()
        p.scratch.player_channel = visitor.PHONE
        p.scratch.player_inbox = [[visitor.VISITOR, "Merhaba"]]
        with FakeLLM([json.dumps({"continuing": True, "visitor_reply": "Kimsiniz?"})]) as fake:
            self.move(p)
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual((p.scratch.player_reply, p.scratch.player_reply_channel), ("Kimsiniz?", "phone"))


# The page (outside_script.html) run by node against ShowScriptRunTest's fake DOM.
PAGE_TAIL = r"""
const out = {};
const posted = [];
sandbox.webStarted = true;
let reply = { message: "ok" };
sandbox.fetch = async (url, opts) => {
  if (opts && opts.method === "POST") {
    posted.push(JSON.parse(opts.body));
    return { ok: true, status: 200, json: async () => reply };
  }
  return { ok: true, status: 200, json: async () => feed };
};
const click = b => b.handlers.click.forEach(f => f.call(b, {}));
const tab = t => tabs.find(b => b.dataset.tab === t);
const tick = () => new Promise(r => setImmediate(r));
const texts = el => el.children.map(r => (r.children.length ? r.children.map(c => c.textContent).join("|") : r.textContent));
(async () => {
  await tick();
  sandbox.window.setUiMode("visit");                // Ziyaretçi (was the visitor card's Kasaba tab)
  out.first_tab = byId("body-toggle").textContent;
  feed = Object.assign({}, feed, { visitor: { money: 5, tile: [3, 4], near: ["Ayşe Demir"] } });
  click(byId("body-toggle")); await tick(); await tick();
  out.enter = posted.slice();
  posted.length = 0;
  reply = { message: "Yürüyorsun.", path: [[3, 4], [4, 4], [5, 4]] };
  feed = Object.assign({}, feed, { visitor: { money: 5, tile: [5, 4], near: ["Ayşe Demir"] } });
  out.took_click = sandbox.window.worldClick(5, 4);
  await tick(); await tick();
  out.walk = posted.slice();
  out.state = byId("body-state").textContent;
  out.toggle = byId("body-toggle").textContent;
  posted.length = 0;
  keys.forEach(f => f({ key: "ArrowDown", target: { tagName: "CANVAS" }, preventDefault() {} }));
  await tick(); await tick();
  out.arrow = posted.slice();
  posted.length = 0;
  // Mesaj at: the resident's message view
  sandbox.window.syncCard("person", "Ayşe Demir");
  click(tab("say"));
  out.say_mode = byId("say-mode").textContent;
  click(tab("phone"));
  byId("phone-text").value = "Merhaba, adım Deniz";
  reply = { message: "Mesaj gönderildi." };
  feed = Object.assign({}, feed, { last: 3, items: [
    { n: 1, type: "phone", name: "Ayşe Demir", text: "Merhaba, adım Deniz" },
    { n: 2, type: "phone_seen", name: "Ayşe Demir", count: 1 },
    { n: 3, type: "reply", name: "Ayşe Demir", text: "Kimsiniz?", channel: "phone" } ] });
  click(byId("phone-send")); await tick(); await tick(); await tick();
  out.phone = posted.slice();
  out.phone_log = texts(byId("phone-log"));
  out.talk_log = texts(byId("talk-log"));
  console.log(JSON.stringify(out));
})();
"""


# A held arrow key and two map clicks against a server that moves the body at once (as
# outside._walk_check does): each step goes on from where the body is, none asks twice.
HELD_TAIL = r"""
const out = { posts: [], msgs: [] };
sandbox.webStarted = true;
let body = [3, 4];
sandbox.fetch = async (url, opts) => {
  if (opts && opts.method === "POST") {
    const c = JSON.parse(opts.body);
    if (c.type !== "walk") return { ok: true, status: 200, json: async () => ({ message: "" }) };
    out.posts.push([c.x, c.y]);
    if (c.x === body[0] && c.y === body[1])
      return { ok: false, status: 400, json: async () => ({ message: "Zaten oradasın." }) };
    const path = [body.slice()];
    while (body[0] !== c.x) { body[0] += Math.sign(c.x - body[0]); path.push(body.slice()); }
    while (body[1] !== c.y) { body[1] += Math.sign(c.y - body[1]); path.push(body.slice()); }
    return { ok: true, status: 200, json: async () => ({ message: "Yürüyorsun.", path }) };
  }
  return { ok: true, status: 200, json: async () => Object.assign({}, feed,
    { visitor: { money: 5, tile: body.slice(), near: body[0] >= 9 ? ["Ayşe Demir"] : [] } }) };
};
const tick = () => new Promise(r => setImmediate(r));
const settle = async () => { for (let i = 0; i < 8; i++) await tick(); };
const press = () => keys.forEach(f => f({ key: "ArrowRight", target: { tagName: "CANVAS" }, preventDefault() {} }));
(async () => {
  await tick();
  sandbox.window.setUiMode("visit");
  sandbox.poll && await sandbox.poll();
  byId("body-toggle").handlers.click.forEach(f => f.call(byId("body-toggle"), {})); await settle();
  for (let i = 0; i < 3; i++) {   // held: the key repeats faster than the server answers
    press(); press(); press();
    await settle();
    await new Promise(r => setTimeout(r, 160));  // the next repeat after one tile's walk
    out.msgs.push(byId("body-msg").textContent);
  }
  out.after_key = body.slice();
  sandbox.window.worldClick(9, 4); await settle();
  out.after_click = body.slice();
  out.state = byId("body-state").textContent;
  console.log(JSON.stringify(out));
})();
"""


class PageScriptRunTest(unittest.TestCase):
    def run_page(self, tail):
        node = shutil.which("node")
        if not node:
            self.skipTest("node yok")
        prefix = ShowScriptRunTest.DRIVER.split("const out = {};")[0]
        prefix = prefix.replace('["order", "event", "feed"]', '["body", "order", "event", "feed", "say", "phone"]')
        prefix = prefix.replace("vm.runInNewContext(code, sandbox);", 'const keys = [];\n'
                                'doc.addEventListener = (t, f) => { if (t === "keydown") keys.push(f); };\n'
                                "vm.runInNewContext(code, sandbox);")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "page.html").write_text(render("outside_script.html"), encoding="utf-8")
            (Path(tmp) / "driver.js").write_text(prefix + tail, encoding="utf-8")
            done = subprocess.run([node, "driver.js", "page.html"], cwd=tmp, capture_output=True,
                                  text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout.strip().splitlines()[-1])

    def test_a_held_arrow_steps_on_and_a_click_walks_all_the_way(self):
        got = self.run_page(HELD_TAIL)
        self.assertEqual(got["posts"][-4:], [[4, 4], [5, 4], [6, 4], [9, 4]])
        self.assertEqual(got["msgs"], ["", "", ""])  # no "Zaten oradasın." from a repeat
        self.assertEqual((got["after_key"], got["after_click"]), ([6, 4], [9, 4]))
        self.assertIn("yanında: Ayşe", got["state"])

    def test_enter_walk_and_message(self):
        got = self.run_page(PAGE_TAIL)
        self.assertEqual(got["first_tab"], "Kasabaya gir")
        self.assertEqual(got["enter"], [{"type": "enter"}])
        self.assertTrue(got["took_click"])
        self.assertEqual(got["walk"], [{"type": "walk", "x": 5, "y": 4}])
        self.assertEqual(got["toggle"], "Kasabadan çık")
        self.assertIn("yanında: Ayşe", got["state"])
        self.assertEqual(got["arrow"], [{"type": "walk", "x": 5, "y": 5}])
        self.assertEqual(got["say_mode"], "Yanındasın: yüz yüze konuşursun, çevredekiler de duyar.")
        self.assertEqual(got["phone"], [{"type": "phone", "name": "Ayşe Demir", "text": "Merhaba, adım Deniz"}])
        self.assertEqual(got["phone_log"], ["Sen|Merhaba, adım Deniz|✓✓ görüldü", "Ayşe|Kimsiniz?"])
        self.assertNotIn("Kimsiniz?", " ".join(got["talk_log"]))  # a phone answer is not a spoken line

    def test_panel_has_the_kasaba_and_mesaj_parts(self):
        # Kasaba is the command bar's Ziyaretçi tray (home.html); Mesaj is Konuş's Telefon way
        html = render("outside_panel.html") + (REPO / "environment/frontend_server/templates/home/home.html").read_text(encoding="utf-8")
        for ident in ("pane-body", "body-toggle", "body-state", "pane-phone", "phone-log",
                      "phone-text", "phone-send", "say-mode"):
            self.assertIn(f'id="{ident}"', html)
        self.assertIn(">Mesaj at<", html)
        self.assertIn(">Kasabaya gir<", html)
        self.assertIn('data-ui-mode="visit"', html)
        self.assertIn('data-talk="phone"', html)

    def test_map_draws_and_walks_the_body(self):
        js = (REPO / "environment/frontend_server/templates/home/main_script.html").read_text(encoding="utf-8")
        body = js.split("// ---- the owner's body on the map")[1].split("// ---- end the owner's body")[0]
        self.assertIn("function setVisitorBody(tile)", body)
        self.assertIn("function walkVisitorBody(path)", body)
        self.assertIn('"Sen"', body)


if __name__ == "__main__":
    unittest.main()


class ProxyTypesTest(unittest.TestCase):
    """Every action the page sends passes the Django proxy (it drops unknown types with 400)."""

    def test_page_types_are_allowed_by_the_proxy(self):
        import ast
        import re
        root = Path(__file__).resolve().parents[3] / "environment" / "frontend_server"
        views = (root / "translator" / "views.py").read_text(encoding="utf-8")
        allowed = set(ast.literal_eval(re.search(r"OUTSIDE_TYPES = (\([^)]*\))", views).group(1)))
        page = (root / "templates" / "home" / "outside_script.html").read_text(encoding="utf-8")
        sent = set(re.findall(r'send\(\{ type: "([a-z_]+)"', page)) | {"enter", "leave"}
        self.assertLessEqual(sent, allowed)
