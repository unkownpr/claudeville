"""WP23: relationship reaches behaviour, news travels person to person and every piece of it is
weighed: a resident knows what they saw themselves, who told them the rest and how much they
believe it. Pure belief functions, the relationship line, gossip at the end of a talk, the
visitor's word, the recalled-memory label and the hearsay note, save/load. No model calls."""

import os
import tempfile
import unittest

from persona import belief, emotions, places, recall
from persona.memory_structures.associative_memory import AssociativeMemory
from persona.prompt_template import claude_structure as cs
from persona.prompt_template import local_prompt as lp
from tests.fakes import TownRun
from tests.test_bellek import HASAN, ME, NOW, ago, event, new_memory
from tests.test_kasaba_prompt import DATA
from tests.test_llm_local_prompt import persona as lp_persona
from tests.test_persona import make_persona

A, B, C = "Hasan Yılmaz", "Recep Şen", "Zehra Erdem"
KEMAL = "Cemal Aydın"  # the one gossiped about
OTHER = "Halime Korkmaz"


class FreshMinds(unittest.TestCase):
    def setUp(self):
        saved = (emotions.DB_PATH, emotions._store, emotions._minds)
        emotions.DB_PATH, emotions._store, emotions._minds = ":memory:", None, {}

        def restore():
            emotions.DB_PATH, emotions._store, emotions._minds = saved
        self.addCleanup(restore)


class BeliefFunctionsTest(unittest.TestCase):
    def test_certainty_from_trust_covers_the_limbic_range(self):
        f = belief.certainty_from_trust
        self.assertEqual((f(-1.0), f(0.0), f(1.0)), (0.0, 0.5, 1.0))
        self.assertEqual(f(None), 0.5)
        self.assertEqual(f("x"), 0.5)
        self.assertLess(f(-0.3), f(0.0))
        self.assertLess(f(0.2), f(0.6))
        self.assertTrue(all(0.0 <= f(t / 10) <= 1.0 for t in range(-30, 31)))

    def test_relay_is_the_smaller_times_point_eight(self):
        self.assertAlmostEqual(belief.relay(0.9, 0.5), 0.4)
        self.assertAlmostEqual(belief.relay(0.5, 0.9), 0.4)
        self.assertAlmostEqual(belief.relay(1.0, 1.0), 0.8)
        self.assertEqual(belief.relay(0.0, 1.0), 0.0)

    def test_confirm_rises_and_never_passes_one(self):
        self.assertGreater(belief.confirm(0.5, 0.5), 0.5)
        self.assertGreater(belief.confirm(0.3, 0.6), 0.6 - 1e-9)
        self.assertEqual(belief.confirm(1.0, 0.9), 1.0)
        self.assertLessEqual(belief.confirm(0.99, 0.99), 1.0)
        self.assertEqual(belief.confirm(0.4, 0.0), 0.4)

    def test_label_bands_and_suffixes(self):
        self.assertEqual(belief.label(None, 0.2), "")
        self.assertEqual(belief.label("Kemal Aksoy", 0.75), "Kemal'den duydun, inanıyorsun")
        self.assertEqual(belief.label("Hasan Yılmaz", 0.6), "Hasan'dan duydun, doğru olabilir")
        self.assertEqual(belief.label("Hasan Yılmaz", 0.45), "Hasan'dan duydun, doğru olabilir")
        self.assertEqual(belief.label("Kemal", 0.44), "Kemal'den duydun, pek emin değilsin")
        self.assertEqual(belief.label("Ziyaretçi", 0.5), "Tanımadığın birinden duydun, doğru olabilir")
        self.assertEqual(belief.label("Halit", 0.9), "Halit'ten duydun, inanıyorsun")


class RelationPhraseTest(unittest.TestCase):
    def test_phrases_differ_and_show_no_numbers(self):
        close = belief.relation_phrase(0.6, 0.6, 0.0)
        cold = belief.relation_phrase(0.0, -0.13, 0.34)
        mild = belief.relation_phrase(0.235, 0.154, 0.0)
        self.assertIn("güvenirsin", close)
        self.assertIn("yakınsın", close)
        self.assertIn("güvenmezsin", cold)
        self.assertIn("kırgınsın", cold)
        self.assertIn("soğuk", cold)
        self.assertEqual(mild, "yakınsın")
        self.assertEqual(len({close, cold, mild}), 3)
        for text in (close, cold, mild):
            self.assertFalse(any(ch.isdigit() for ch in text))

    def test_a_neutral_relationship_says_nothing(self):
        self.assertEqual(belief.relation_phrase(0.0, 0.0, 0.0), "")
        self.assertEqual(belief.relation_phrase(0.05, 0.1, 0.1), "")


class MentionsTest(unittest.TestCase):
    NAMES = [KEMAL, OTHER, "Ziyaretçi"]

    def test_names_with_suffixes_and_without_apostrophe(self):
        m = belief.mentions
        self.assertEqual(m("Cemal'in dükkânı satılıkmış", self.NAMES), [KEMAL])
        self.assertEqual(m("Cemal'e borcu varmış", self.NAMES), [KEMAL])
        self.assertEqual(m("cemale uğradım", self.NAMES), [KEMAL])
        self.assertEqual(m("CEMAL ile Halime gelmiş", self.NAMES), [KEMAL, OTHER])
        self.assertEqual(m("Ziyaretçiyi gördüm", self.NAMES), ["Ziyaretçi"])

    def test_other_words_are_not_names(self):
        m = belief.mentions
        self.assertEqual(m("Cemalettin geldi", self.NAMES), [])
        self.assertEqual(m("hava güzel", self.NAMES), [])
        self.assertEqual(m("", self.NAMES), [])


def lines_of(teller, text, other=B):
    return [[teller, text], [other, "Öyle mi?"]]


class Town(unittest.TestCase):
    def setUp(self):
        self.town = TownRun()
        self.addCleanup(self.town.close)
        self.server = self.town.server
        self.p = self.server.personas
        for persona in self.p.values():  # a fresh server has not stepped: no persona clock yet
            persona.scratch.curr_time = self.server.curr_time

    def talk(self, listener, teller, text, extra=()):
        lines = lines_of(teller, text, other=listener) + [list(e) for e in extra]
        self.server._remember_talk(self.p[listener], teller, lines)

    def heard(self, name, about=None):
        return [n for n in recall.all_nodes(self.p[name]) if n.source
                and (about is None or n.subject == about)]

    def trust(self, listener, teller, value):
        emotions.mind(self.p[listener]).set_relationship(teller, trust=value, reachable=True)


class GossipTest(Town):
    def test_heard_about_an_absent_resident_becomes_a_sourced_node(self):
        self.talk(B, A, "Cemal dükkânı satıyormuş")
        nodes = self.heard(B)
        self.assertEqual(len(nodes), 1)
        n = nodes[0]
        self.assertEqual((n.source, n.subject), (A, KEMAL))
        self.assertEqual(n.description, "Cemal dükkânı satıyormuş")
        self.assertLessEqual(len(n.description), 160)
        self.assertAlmostEqual(n.certainty, 0.5)  # no relationship: neutral

    def test_recall_finds_it_by_the_named_person(self):
        self.talk(B, A, "Cemal dükkânı satıyormuş")
        self.assertTrue([n for n in recall.pick(self.p[B], [KEMAL], 3, relevant_only=True)
                         if n.source == A])

    def test_belief_follows_trust_in_the_teller(self):
        self.trust(B, A, 0.8)
        self.talk(B, A, "Cemal dükkânı satıyormuş")
        trusted = self.heard(B)[0].certainty
        self.tearDown_town_again()
        self.trust(B, A, -0.6)
        self.talk(B, A, "Cemal dükkânı satıyormuş")
        self.assertGreater(trusted, self.heard(B)[0].certainty)

    def tearDown_town_again(self):
        self.town.close()
        self.setUp()

    def test_someone_in_the_talk_is_not_gossip(self):
        self.talk(B, A, "Cemal dükkânı satıyormuş", extra=[[KEMAL, "Ben mi?"]])
        self.assertEqual(self.heard(B), [])

    def test_a_name_with_a_suffix_is_caught(self):
        self.talk(B, A, "Cemal'e borcu varmış")
        self.assertEqual([n.subject for n in self.heard(B)], [KEMAL])

    def test_the_listeners_own_lines_are_not_hearsay(self):
        self.server._remember_talk(self.p[B], A, [[A, "Günaydın"], [B, "Cemal dükkânı satıyormuş"]])
        self.assertEqual(self.heard(B), [])

    def test_at_most_two_nodes_per_talk(self):
        lines = [[A, "Cemal dükkânı satıyormuş"], [B, "Hadi canım"],
                 [A, "Halime'nin oğlu gitmiş"], [B, "Eee"],
                 [A, "Zehra'nın kapısı açıkmış"], [B, "Hmm"]]
        self.server._remember_talk(self.p[B], A, lines)
        self.assertEqual(len(self.heard(B)), 2)
        self.assertEqual(len([n for n in recall.all_nodes(self.p[B]) if n.source]), 2)

    def test_a_long_line_is_cut_to_160(self):
        self.talk(B, A, "Cemal " + "çok " * 80)
        self.assertLessEqual(len(self.heard(B)[0].description), 160)

    def test_a_talk_without_a_name_adds_nothing(self):
        self.talk(B, A, "Bugün hava çok güzel")
        self.assertEqual(self.heard(B), [])

    def test_relayed_news_is_believed_less_than_the_tellers_own_belief(self):
        self.trust(B, A, 0.8)
        self.trust(C, B, 0.8)
        self.talk(B, A, "Cemal dükkânı satıyormuş")
        b_belief = self.heard(B)[0].certainty
        self.talk(C, B, "Cemal dükkânı satıyormuş")
        c_node = self.heard(C)[0]
        self.assertEqual(c_node.source, B)
        self.assertLess(c_node.certainty, b_belief)
        self.assertAlmostEqual(c_node.certainty, belief.relay(
            b_belief, belief.certainty_from_trust(0.8)))

    def test_a_second_independent_source_confirms_and_does_not_duplicate(self):
        self.trust(B, A, 0.2)
        self.trust(B, C, 0.2)
        self.talk(B, A, "Cemal dükkânı satıyormuş")
        first = self.heard(B)[0].certainty
        self.talk(B, C, "Cemal dükkânı satıyormuş")
        nodes = self.heard(B)
        self.assertEqual(len(nodes), 1)
        self.assertGreater(nodes[0].certainty, first)
        self.assertLessEqual(nodes[0].certainty, 1.0)

    def test_the_same_teller_repeating_does_not_confirm(self):
        self.talk(B, A, "Cemal dükkânı satıyormuş")
        first = self.heard(B)[0].certainty
        self.talk(B, A, "Cemal dükkânı satıyormuş")
        self.assertEqual(len(self.heard(B)), 1)
        self.assertEqual(self.heard(B)[0].certainty, first)

    def test_gossip_survives_save_and_load(self):
        self.talk(B, A, "Cemal dükkânı satıyormuş")
        mem = self.p[B].a_mem
        with tempfile.TemporaryDirectory() as tmp:
            mem.save(tmp)
            loaded = AssociativeMemory(tmp)
        got = [n for n in loaded.id_to_node.values() if n.source]
        self.assertEqual([(n.source, n.subject, n.certainty) for n in got],
                         [(A, KEMAL, self.heard(B)[0].certainty)])


class VisitorTest(Town):
    def say(self, name, text):
        self.town.start_web()
        resp = self.town.outside(type="say", name=name, text=text)
        self.assertEqual(resp.status_code, 200)

    def test_a_visitor_naming_a_resident_leaves_a_sourced_node(self):
        self.say(B, "Cemal dükkânı satıyormuş diye duydum")
        n = self.heard(B)
        self.assertEqual(len(n), 1)
        self.assertEqual((n[0].source, n[0].subject), ("Ziyaretçi", KEMAL))
        self.assertAlmostEqual(n[0].certainty, 0.5)

    def test_belief_follows_the_residents_bond_with_the_visitor(self):
        emotions.mind(self.p[B]).set_relationship("Ziyaretçi", trust=0.8, reachable=True)
        self.say(B, "Cemal dükkânı satıyormuş")
        self.assertAlmostEqual(self.heard(B)[0].certainty, belief.certainty_from_trust(0.8))

    def test_no_name_no_node(self):
        self.say(B, "Kolay gelsin")  # WP27: a greeting is not a claim
        self.assertEqual(self.heard(B), [])
        self.assertEqual(self.p[B].scratch.player_inbox[0][1], "Kolay gelsin")

    def test_the_resident_addressed_is_not_the_subject(self):
        self.say(B, "Recep sen nasılsın?")  # WP27: a question is not a claim
        self.assertEqual(self.heard(B), [])

    def test_the_visitor_path_still_answers_as_before(self):
        self.say(B, "Cemal dükkânı satıyormuş")
        self.assertEqual(self.p[B].scratch.player_inbox, [["Ziyaretçi", "Cemal dükkânı satıyormuş"]])
        self.assertEqual(self.town.feed_items("say")[-1]["text"], "Cemal dükkânı satıyormuş")


def heard_node(mem, days, about, source, certainty, text="dükkân satılıkmış"):
    return event(mem, ago(days), text, s=about, o="söylenti", source=source, certainty=certainty)


class OldLineTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.mem = new_memory(f"{t.name}/m")

    def line(self, node):
        p = lp_persona()
        p.a_mem = self.mem
        return lp._old_line(p, node)

    def test_a_heard_line_carries_who_and_how_sure(self):
        n = heard_node(self.mem, 3, HASAN, "Kemal Aksoy", 0.3)
        self.assertEqual(self.line(n), "- 3 gün önce, Kemal'den duydun, pek emin değilsin: "
                                       "dükkân satılıkmış")

    def test_a_line_seen_by_oneself_is_as_it_was(self):
        n = event(self.mem, ago(3), "fırın kapandı")
        self.assertEqual(self.line(n), "- 3 gün önce: fırın kapandı")


class HearsayPromptTest(FreshMinds):
    def setUp(self):
        super().setUp()
        self.addCleanup(places.set_active, None)  # the lines are for a town run (R3)
        places.set_active(places.Registry(DATA))
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.mem = new_memory(f"{t.name}/m")

    def step(self):
        p = make_persona(ME)
        p.a_mem = self.mem
        p.scratch.curr_time = NOW
        self.p = p
        return cs.build_step_prompt(p, [], [(HASAN, "bankta oturuyor")], {"S": {"A": ["o"]}})

    def mind(self, text):
        return text.split("=== ON YOUR MIND ===")[1].split("\n=== ")[0]

    def test_claude_prompt_labels_the_heard_line_and_adds_the_note_once(self):
        heard_node(self.mem, 3, HASAN, "Kemal Aksoy", 0.3, "Hasan dükkânı satıyormuş")
        heard_node(self.mem, 4, HASAN, "Zehra Erdem", 0.9, "Hasan borç almış")
        mind = self.mind(self.step())
        self.assertIn("Aklına geldi: 3 gün önce, Kemal'den duydun, pek emin değilsin: ", mind)
        self.assertIn("Zehra'dan duydun, inanıyorsun", mind)
        self.assertEqual(mind.count(lp.HEARSAY_NOTE), 1)

    def test_no_heard_line_no_note_and_old_format(self):
        event(self.mem, ago(3), "Hasan dükkânı açtı", s=HASAN, o="x")
        mind = self.mind(self.step())
        self.assertIn("Aklına geldi: 3 gün önce: Hasan dükkânı açtı", mind)
        self.assertNotIn(lp.HEARSAY_NOTE, mind)
        self.assertNotIn("duydun", mind)

    def test_local_block_labels_and_notes_only_with_a_heard_line(self):
        p = lp_persona()
        p.a_mem = self.mem
        p.scratch.chatting_with = HASAN
        heard_node(self.mem, 3, HASAN, "Kemal Aksoy", 0.3)
        block = lp.memory_block(p)
        self.assertIn("Kemal'den duydun, pek emin değilsin", block)
        self.assertEqual(block.count(lp.HEARSAY_NOTE), 1)
        self.assertLessEqual(len(block), lp.MEMORY_MAX_CHARS)
        plain = lp_persona()
        plain.a_mem = new_memory(tempfile.mkdtemp(dir=os.environ.get("TMPDIR")))
        event(plain.a_mem, ago(3), "Hasan dükkânı açtı", s=HASAN, o="x")
        plain.scratch.chatting_with = HASAN
        self.assertNotIn(lp.HEARSAY_NOTE, lp.memory_block(plain))

    def test_todays_hearsay_is_labelled_among_the_recent_moments(self):
        p = lp_persona()
        p.a_mem = self.mem
        heard_node(self.mem, 0, HASAN, "Kemal Aksoy", 0.3, "Hasan dükkânı satıyormuş")
        recent = lp.memory_block(p).split("SON ANLAR\n")[1].split("\n\n")[0]
        self.assertIn("Kemal'den duydun, pek emin değilsin: Hasan dükkânı satıyormuş", recent)

    def test_rules_stay_within_3000(self):
        for kind in lp.KINDS:
            self.assertLessEqual(len(lp.system_message(kind)), 3000)


class RelationLinePromptTest(FreshMinds):
    def setUp(self):
        super().setUp()
        self.addCleanup(places.set_active, None)  # the line is for a town run (R3)
        places.set_active(places.Registry(DATA))

    def step(self, names=((HASAN, "bankta oturuyor"),), chatting=None):
        p = make_persona(ME)
        p.a_mem = None
        p.scratch.curr_time = NOW
        self.p = p
        return cs.build_step_prompt(p, [], list(names), {"S": {"A": ["o"]}})

    def rel_lines(self, text):
        return [x for x in text.splitlines() if "yakınsın" in x or "güvenirsin" in x
                or "güvenmezsin" in x or "kırgınsın" in x]

    def test_no_relationship_is_the_old_prompt(self):
        base = self.step()
        self.assertEqual(self.rel_lines(base), [])
        emotions.mind(self.p).set_relationship(HASAN, reachable=True)  # known, neutral
        self.assertEqual(self.step(), base)

    def test_high_trust_low_trust_and_grudge_read_differently(self):
        texts = {}
        for key, vals in {"close": dict(affection=0.6, trust=0.6),
                          "cold": dict(trust=-0.4),
                          "grudge": dict(resentment=0.5)}.items():
            emotions._minds.clear()
            self.step()  # creates the mind
            emotions.mind(self.p).set_relationship(HASAN, **vals)
            lines = self.rel_lines(self.step())
            self.assertEqual(len(lines), 1, key)
            self.assertIn("Hasan", lines[0])
            texts[key] = lines[0]
        self.assertEqual(len(set(texts.values())), 3)
        self.assertIn("güvenirsin", texts["close"])
        self.assertIn("güvenmezsin", texts["cold"])
        self.assertIn("kırgınsın", texts["grudge"])

    def test_at_most_three_people(self):
        self.step()
        for who in ("Ali A", "Veli B", "Can C", "Deniz D"):
            emotions.mind(self.p).set_relationship(who, affection=0.6)
        names = tuple((w, "duruyor") for w in ("Ali A", "Veli B", "Can C", "Deniz D"))
        text = self.step(names)
        self.assertEqual(sum(text.count(f"{w.split()[0]}: ") for w in ("Ali A", "Veli B", "Can C", "Deniz D")), 3)


if __name__ == "__main__":
    unittest.main()
