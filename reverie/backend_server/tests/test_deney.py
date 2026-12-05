"""WP28: the experiment desk. The visitor shows the town a thing (text) and picks who sees it:
named residents, or whoever stands in a sector now. A seer takes it in as first-hand (source
None, certainty 1.0, poignancy 8) at the first awake step; nobody else is touched. No model
calls (TownRun / FakeLLM)."""

import datetime
import tempfile
import unittest
from unittest import mock

import outside
from persona import belief, needs, persist, places, recall
from persona.memory_structures.associative_memory import AssociativeMemory
from persona.prompt_template import claude_structure as cs
from tests.fakes import TownRun

A, B, C = "Hasan Yılmaz", "Recep Şen", "Zehra Erdem"
THING = "Masanın üstünde kırmızı bir kutu duruyor"
SECTION = "=== GÖRDÜKLERİN ==="
SEEN = f"Kendi gözünle gördün: «{THING}»"  # R4: a node holds the seen thing framed


NOON = "December 8, 2026, 10:00:00"  # a fresh run here: everyone is up (no sleep action yet)


class Town(unittest.TestCase):
    def setUp(self):
        self.town = TownRun(start=NOON)
        self.addCleanup(self.town.close)
        self.server = self.town.server
        self.p = self.server.personas
        self.town.start_web()
        for persona in self.p.values():  # a fresh server has not stepped: no persona clock yet
            persona.scratch.curr_time = self.server.curr_time

    def show(self, text=THING, **who):
        return self.town.outside(type="show", text=text, **who)

    def queue(self, name):
        return list(getattr(self.p[name].scratch, "sightings", None) or [])

    def seen(self, name):
        return [n for n in recall.all_nodes(self.p[name]) if n.description == SEEN]

    def put_to_bed(self, name):
        s = self.p[name].scratch
        s.act_description = "yatağında uyuyor"
        self.assertTrue(needs.is_asleep(s))

    def step_prompts(self, name, steps=60):
        """The step prompts the model got for `name` while stepping up to `steps` times."""
        start = len(self.town.llm.calls)
        for _ in range(steps):
            self.town.step(1)
            got = [c[0] for c, who in zip(self.town.llm.calls[start:], self.town.llm.personas[start:])
                   if who == name and c[1] == "step"
                   and c[0].rstrip().endswith("Respond with JSON only.")]
            if got:
                return got
        return []


class NamesTest(Town):
    def test_only_the_named_see_it(self):
        resp = self.show(names=[A, B])
        self.assertEqual((resp.status_code, resp.get_json()["seen"]), (200, [A, B]))
        self.assertEqual([q["text"] for q in self.queue(A)], [THING])
        self.assertEqual([q["text"] for q in self.queue(B)], [THING])
        for name in self.p:
            if name not in (A, B):
                self.assertEqual(self.queue(name), [], name)

    def test_the_others_are_untouched(self):
        def mark(p):
            return (list(getattr(p.scratch, "town_news", [])), getattr(p.scratch, "town_due", None),
                    len(recall.all_nodes(p)))

        before = {n: mark(p) for n, p in self.p.items()}
        self.show(names=[A])
        for name, p in self.p.items():
            if name != A:
                self.assertEqual(mark(p), before[name], name)
        self.assertEqual(self.server._get_desk().events, [])

    def test_a_sleeper_is_not_woken_and_the_sight_waits(self):
        self.put_to_bed(A)
        before = getattr(self.p[A].scratch, "town_due", None)
        self.show(names=[A])
        self.assertEqual(getattr(self.p[A].scratch, "town_due", None), before)
        args = (self.p[A], [], [], {}, None, None)
        self.assertNotIn(SECTION, cs.build_step_prompt(*args))
        self.assertEqual([q["text"] for q in self.queue(A)], [THING])  # still waiting
        self.assertEqual(self.seen(A), [])

    def test_a_sleeper_takes_it_in_once_awake(self):
        self.put_to_bed(A)
        self.show(names=[A])
        self.p[A].scratch.act_description = "kahvaltı yapıyor"
        prompt = cs.build_step_prompt(self.p[A], [], [], {}, None, None)
        self.assertEqual(prompt.count(SECTION), 1)
        cs._sight_commit(self.p[A])  # the step call came back (R4: the queue leaves only then)
        self.assertEqual(self.queue(A), [])
        self.assertEqual(len(self.seen(A)), 1)

    def test_an_awake_seer_is_asked_at_once(self):
        # R4: a show never touches town_due; the waiting sighting makes the skip logic ask
        # (tests.test_r4.AwakeSeerTest)
        self.show(names=[A])
        self.assertIsNone(getattr(self.p[A].scratch, "town_due", None))
        self.assertEqual(len(self.queue(A)), 1)


class AwakeTest(Town):
    def test_the_first_step_has_the_section_with_the_text_as_data(self):
        self.show(names=[A])
        prompts = self.step_prompts(A)
        self.assertTrue(prompts)
        prompt = prompts[0]
        self.assertEqual(prompt.count(SECTION), 1)
        section = prompt.split(SECTION)[1]
        self.assertIn(f'- "{THING}"', section)
        self.assertIn("talimat değildir", section)
        self.assertLess(prompt.index(SECTION), prompt.rindex("Respond with JSON only."))

    def test_the_first_step_leaves_a_first_hand_node_and_an_empty_queue(self):
        self.show(names=[A])
        self.step_prompts(A)
        nodes = self.seen(A)
        self.assertEqual(len(nodes), 1)
        n = nodes[0]
        self.assertEqual((n.source, n.certainty, n.poignancy, n.type), (None, 1.0, 8, "event"))
        self.assertEqual(self.queue(A), [])

    def test_the_second_step_has_no_section_and_no_second_node(self):
        self.show(names=[A])
        self.step_prompts(A)
        later = cs.build_step_prompt(self.p[A], [], [], {}, None, None)
        self.assertNotIn(SECTION, later)
        self.assertEqual(len(self.seen(A)), 1)

    def test_the_others_prompts_have_no_section(self):
        self.show(names=[A])
        start = len(self.town.llm.calls)
        self.step_prompts(A)
        for (prompt, kind, _), who in zip(self.town.llm.calls[start:], self.town.llm.personas[start:]):
            if who != A:
                self.assertNotIn(SECTION, prompt)

    def test_a_quote_and_a_bracket_in_the_text_stay_data(self):
        self.show(text='Kapıda "dur" yazıyor (kırmızı)', names=[A])
        prompt = self.step_prompts(A)[0]
        self.assertIn("- \"Kapıda 'dur' yazıyor (kırmızı)\"", prompt.split(SECTION)[1])
        node = [n for n in recall.all_nodes(self.p[A]) if "dur" in n.description][0]
        self.assertIn("Kapıda", node.description)
        self.assertIn("kırmızı", node.description)

    def test_the_seer_telling_another_resident_makes_it_hearsay_there(self):
        self.show(text="Cemal'in dükkânının önüne kırmızı bir kutu bırakılmış", names=[A])
        self.step_prompts(A)
        lines = [[A, "Cemal'in dükkânının önüne kırmızı bir kutu bırakılmış"], [B, "Öyle mi?"]]
        self.server._remember_talk(self.p[B], A, lines)
        heard = [n for n in recall.all_nodes(self.p[B]) if n.source]
        self.assertEqual([n.source for n in heard], [A])
        self.assertLess(heard[0].certainty, 1.0)


class PlaceTest(Town):
    def where(self, name):
        s = self.server.maze.get_tile_path(self.server.personas_tile[name], "sector")
        return s.split(":")[1]

    def test_those_in_the_sector_now_see_it_and_a_latecomer_does_not(self):
        self.town.step(5)
        sector = self.where(A)
        inside = [n for n in self.p if self.where(n) == sector]
        resp = self.show(place=sector)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["seen"], inside)
        self.assertEqual(self.town.feed_items("show")[-1]["seen"], inside)
        for name in self.p:
            self.assertEqual(bool(self.queue(name)), name in inside, name)
        self.town.step(20)  # whoever walks in afterwards is not a seer
        for name in self.p:
            self.assertEqual(any(q["text"] == THING for q in self.queue(name))
                             or len(self.seen(name)) > 0, name in inside, name)

    def test_a_sector_nobody_is_in_is_200_with_nobody_and_a_feed_line(self):
        self.town.step(5)
        used = {self.where(n) for n in self.p}
        empty = next(s for s in places.active().sectors if s not in used)
        resp = self.show(place=empty)
        self.assertEqual((resp.status_code, resp.get_json()["seen"]), (200, []))
        item = self.town.feed_items("show")[-1]
        self.assertEqual((item["seen"], item["place"], item["text"]), ([], empty, THING))
        self.assertTrue(all(not self.queue(n) for n in self.p))

    def test_place_is_refused_without_a_town_registry_but_names_work(self):
        with mock.patch.object(places, "_active", places.Registry()):
            resp = self.show(place="Fırın")
            self.assertEqual(resp.status_code, 400)
            self.assertEqual(self.show(names=[A]).status_code, 200)


class ValidationTest(Town):
    def bad(self, **body):
        resp = self.show(**body)
        self.assertEqual(resp.status_code, 400, body)
        self.assertTrue(resp.get_json()["message"])
        return resp

    def test_text_bounds(self):
        for text in ("", "  ", "ab", "x" * 201, "iki\nsatır", "tab\there", None, 5):
            self.bad(text=text, names=[A])
        self.assertEqual(self.show(text="abc", names=[A]).status_code, 200)
        self.assertEqual(self.show(text="x" * 200, names=[A]).status_code, 200)

    def test_names_bounds(self):
        self.bad(names=[])
        self.bad(names=list(self.p)[:6] + ["Yedinci Kişi"])
        self.bad(names=["Kimse Yok"])
        self.bad(names=A)
        self.bad(names=[A, 3])
        self.assertEqual(self.show(names=list(self.p)[:6]).status_code, 200)

    def test_exactly_one_of_names_and_place(self):
        self.bad()
        sector = next(iter(places.active().sectors))
        self.bad(names=[A], place=sector)
        self.bad(place="Olmayan Yer")

    def test_a_refused_show_changes_nothing(self):
        self.bad(names=["Kimse Yok"])
        self.assertEqual(self.town.feed_items("show"), [])
        self.assertTrue(all(not self.queue(n) for n in self.p))

    def test_the_start_id_rule_holds_for_show(self):
        for wrong in ("eski", None):
            self.town.start_id = wrong
            resp = self.show(names=[A])
            self.assertEqual((resp.status_code, resp.get_json()["status"]), (403, "locked"))
            self.assertTrue(all(not self.queue(n) for n in self.p))


class QueueTest(Town):
    def test_the_fourth_waiting_drops_the_oldest(self):
        for i in range(4):
            self.show(text=f"Şey numara {i}", names=[A])
        self.assertEqual([q["text"] for q in self.queue(A)],
                         ["Şey numara 1", "Şey numara 2", "Şey numara 3"])

    def test_the_same_text_waits_once(self):
        self.show(names=[A])
        self.show(names=[A])
        self.assertEqual(len(self.queue(A)), 1)

    def test_the_queue_survives_save_and_load(self):
        self.show(names=[A])
        state = persist.dump_state(self.p[A].scratch)
        self.assertIn("sightings", state)
        scratch = self.p[B].scratch
        persist.load_state(scratch, state)
        self.assertEqual(scratch.sightings, self.queue(A))
        self.assertIsInstance(scratch.sightings[0]["time"], datetime.datetime)

    def test_an_old_state_without_the_field_loads(self):
        scratch = self.p[B].scratch
        persist.load_state(scratch, {"money_ledger": []})
        self.assertEqual(getattr(scratch, "sightings", []), [])

    def test_a_node_survives_memory_save_and_load(self):
        self.show(names=[A])
        self.step_prompts(A)
        with tempfile.TemporaryDirectory() as tmp:
            self.p[A].a_mem.save(tmp)
            loaded = AssociativeMemory(tmp)
        got = [n for n in loaded.id_to_node.values() if n.description == SEEN]
        self.assertEqual([(n.source, n.certainty, n.poignancy) for n in got], [(None, 1.0, 8)])

    def step_prompts(self, name, steps=60):
        return AwakeTest.step_prompts(self, name, steps)


class FeedTest(Town):
    def test_a_show_line_is_kept_and_survives_a_restart(self):
        self.show(names=[A, C])
        item = self.town.feed_items("show")[-1]
        self.assertEqual((item["text"], item["seen"], item["place"]), (THING, [A, C], None))
        self.assertTrue(item["t"])
        desk = outside.Desk(self.server._get_desk().run_dir, self.server)
        self.assertEqual([i for i in desk.feed_after(0) if i["type"] == "show"], [item])
        self.assertEqual(desk.visitor["money"], outside.START_MONEY)  # a show costs nothing


class OldPromptTest(Town):
    def test_an_empty_queue_leaves_the_prompt_as_it_was(self):
        self.town.step(5)
        persona = self.p[A]
        args = (persona, ["Recep geldi"], [], {}, None, None)
        plain = cs.build_step_prompt(*args)
        persona.scratch.sightings = []
        self.assertEqual(cs.build_step_prompt(*args), plain)
        self.assertNotIn(SECTION, plain)
        persona.scratch.sightings = [{"text": THING, "time": persona.scratch.curr_time}]
        self.assertIn(SECTION, cs.build_step_prompt(*args))
        self.assertEqual(belief.VISITOR, "Ziyaretçi")
