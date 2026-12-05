"""Regression tests for the fifth aliveness review (judge, run
base_the_ville_isabella_maria_klaus_20261102_210520 / _212731, code a45b8c8+).
No real Claude calls."""

import asyncio
import datetime
import importlib.util
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from types import SimpleNamespace as N
from unittest import mock

import reverie
from persona import emotions, money, needs
from persona.prompt_template import claude_structure as cs
from persona.prompt_template.claude_structure import SocialDecision
from tests.test_emotions_money_needs import FreshMinds
from tests.test_persona import T0, Grid, make_persona
from tests.test_world import MAZE
from tests.test_yasam_davranis import quiet_body
from tests.test_yasam_tur2 import server_with, talking
from tests.test_yasam_tur3 import wallet

ISA, MARIA, KLAUS = "Isabella Rodriguez", "Maria Lopez", "Klaus Mueller"
MIN = datetime.timedelta(minutes=1)
SEC = datetime.timedelta(seconds=1)


def item(event="worry", summary="yarın sınav var", target=None, valence=-0.5):
    return {"event": event, "summary": summary, "valence": valence, "intensity": 0.5,
            "relevance": 0.6, "agency": "circumstance", "target": target}


def yasam_olc():
    path = os.path.join(os.path.dirname(__file__), "..", "..", "yasam_olc.py")
    spec = importlib.util.spec_from_file_location("yasam_olc_tur5", path)
    yo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(yo)
    return yo


# --------------------------------------------------------------------------- 1. inner life

class InnerLifeTest(FreshMinds):
    """#1: feelings are normal, dedupe is in code, talk moves the mood, a mood asks for a cause."""

    def test_prompt_no_longer_says_the_list_stays_empty(self):
        with mock.patch.object(cs, "_get_recent_memories", return_value=""):
            text = cs.build_initial_prompt(make_persona(KLAUS))
        feel = text.split("=== FEELINGS ===")[1].split("=== CONTINUING")[0]
        self.assertNotIn("stays empty", feel)
        self.assertNotIn("quiet moments", feel)
        self.assertIn("usually", feel)
        self.assertIn("conversation", feel)
        self.assertIn("not feelings", feel)  # body telemetry is still not a feeling
        step = cs.build_step_prompt(make_persona(KLAUS), [], [], {})
        self.assertNotIn("really moved you", step)
        self.assertIn("Your body is not a feeling", step)

    def test_same_event_and_target_within_an_hour_is_dropped(self):
        p = make_persona(KLAUS)
        m = emotions.mind(p)
        with mock.patch.object(m, "feel", wraps=m.feel) as fed:
            # (an event without a target is not deduped by event: see tur6 #7)
            emotions.feel(p, [item(target=ISA, summary="Isabella yorgun görünüyor")])
            p.scratch.curr_time += 20 * MIN
            emotions.feel(p, [item(target=ISA, summary="Isabella hâlâ çok yorgun")])
            self.assertEqual(fed.call_count, 1)
            emotions.feel(p, [item(target=MARIA, summary="Maria üzgün görünüyor")])
            self.assertEqual(fed.call_count, 2)  # another target is another thing
            p.scratch.curr_time += 61 * MIN
            emotions.feel(p, [item(target=ISA, summary="Isabella yine yorgun")])
            self.assertEqual(fed.call_count, 3)

    def test_heard_small_talk_moves_the_mood_a_little(self):
        p = make_persona(KLAUS)
        m = emotions.mind(p)
        before = m.state.mood["p"]
        for k in range(6):
            p.scratch.curr_time += 10 * SEC
            emotions.hear(p, [(MARIA, f"Bugün kütüphanede seni görmek güzeldi {k}")])
        moved = m.state.mood["p"] - before
        self.assertGreater(moved, 0.02)
        self.assertLess(moved, 0.5)

    def test_mood_without_a_feeling_for_two_hours_asks_for_one(self):
        p = make_persona(KLAUS)
        emotions._note_mood(p, "glum")
        p.scratch.curr_time += 90 * MIN
        emotions._note_mood(p, "glum")
        self.assertFalse(any("keyifsiz" in u for u in emotions.urge_lines(p)))
        p.scratch.curr_time += 31 * MIN
        self.assertTrue(emotions.new_urges(p))
        self.assertTrue(any("keyifsiz" in u for u in emotions.urge_lines(p)))
        self.assertFalse(emotions.new_urges(p), "asked again for the same mood")

    def test_a_matching_feeling_explains_the_mood(self):
        p = make_persona(KLAUS)
        emotions._note_mood(p, "glum")
        p.scratch.curr_time += 100 * MIN
        emotions.feel(p, [item(event="failure", summary="öğrenci gelmedi")])
        p.scratch.curr_time += 25 * MIN
        self.assertFalse(any("keyifsiz" in u for u in emotions.urge_lines(p)))


# --------------------------------------------------------------------------- 2. walk + relief

def at_coffee_machine(desc, bladder=60.0):
    p = make_persona(KLAUS, (8, 2))  # next to the coffee machine at (8, 1)
    s = p.scratch
    s.act_description, s.act_address = desc, "w:cafe:kitchen:coffee machine"
    s.act_start_time, s.act_duration = T0 - 2 * MIN, 15
    s.act_pronunciatio = "🚶"
    s.planned_path, s.act_path_set = [], True
    s.needs = {"hunger": 10.0, "fatigue": 10.0, "bladder": bladder}
    return p


class WalkThenReliefTest(FreshMinds):
    """#2: 'tuvalete gidip ihtiyacını gideriyor' is the toilet once you get there."""

    def test_later_clause_of_a_walk(self):
        self.assertEqual(needs.relief_after_walk("tuvalete gidip ihtiyacını gideriyor"),
                         ("bladder", "ihtiyacını gideriyor"))
        self.assertEqual(needs.relief_after_walk("Hobbs Cafe'ye yürüyüp kahvaltı yapıyor"),
                         ("hunger", "kahvaltı yapıyor"))
        self.assertIsNone(needs.relief_after_walk("kütüphaneye yürüyor"))
        self.assertIsNone(needs.relief_after_walk("tuvalet için koridordan yürüyor"))
        self.assertIsNone(needs.relief_after_walk("Hobbs Cafe'ye yürüyüp kitap okuyor"))

    def skip(self, p):
        with quiet_body():
            return p._should_skip_llm_call(False, [], [], Grid({(8, 1), (8, 2)}), {p.name: p})

    def test_arrival_holds_the_relief_without_a_call(self):
        p = at_coffee_machine("tuvalete gidip ihtiyacını gideriyor")
        result = self.skip(p)
        self.assertIsNotNone(result, "asked the LLM at the toilet door")
        s = p.scratch
        self.assertEqual(s.act_description, "ihtiyacını gideriyor")
        self.assertEqual(s.act_start_time, T0)
        self.assertGreaterEqual(s.act_duration, 3)
        s.curr_time += 2 * MIN
        self.assertIsNotNone(self.skip(p), "relief cut short")
        s.curr_time = T0 + datetime.timedelta(minutes=s.act_duration + 1)
        self.assertIsNone(self.skip(p), "after the relief the persona decides again")

    def test_held_relief_drains_the_need(self):
        p = at_coffee_machine("tuvalete gidip ihtiyacını gideriyor")
        self.skip(p)
        s = p.scratch
        s.needs_time, s.on_site = T0, True
        s.curr_time = T0 + 3 * MIN
        needs.update(s)
        self.assertLess(s.needs["bladder"], 10)
        self.assertFalse(needs.urgent(s))

    def test_plain_walk_still_asks_on_arrival(self):
        p = at_coffee_machine("kahve makinesine yürüyor")
        self.assertIsNone(self.skip(p))
        self.assertEqual(p.scratch.act_description, "kahve makinesine yürüyor")


# --------------------------------------------------------------------------- 3. talk tempo

class TalkTempoTest(FreshMinds):
    """#3: one line per person every two steps, a group cap, questions wait, one record."""

    def test_a_person_does_not_answer_within_two_steps(self):
        p = make_persona(MARIA)
        talking(p, ISA, [[MARIA, "Selam"], [ISA, "Kahven hazır, Maria?"]])
        p._last_spoke_at = T0 - 10 * SEC
        self.assertFalse(p._has_unheard_dialogue([], {}))
        p._last_spoke_at = T0 - 20 * SEC
        self.assertTrue(p._has_unheard_dialogue([], {}))

    def test_own_line_starts_the_gap(self):
        p = make_persona(MARIA)
        talking(p, ISA, [[ISA, "Kahve ister misin?"]])
        p._process_continuing_social(SocialDecision(True, ISA, "Evet lütfen"), [(ISA, "x", 1)],
                                     {MARIA: p})
        self.assertEqual(p._last_spoke_at, T0)

    def three(self):
        people = [make_persona(n, (1 + k, 1)) for k, n in enumerate((ISA, MARIA, KLAUS))]
        chat = []
        for p in people:
            talking(p, ISA if p.name != ISA else MARIA, chat)
        server = server_with(*people)
        group = reverie.ConversationGroup(participants={ISA, MARIA, KLAUS}, started_at=T0)
        server.active_conversations = {group.id: group}
        for p in people:
            p.scratch.conversation_group_id = group.id
        return server, group, people

    # (the group cap was removed in tur6 #11: LINE_GAP alone paces a talk)

    def test_lone_question_stays_open_five_minutes(self):
        isa, maria = make_persona(ISA, (1, 1)), make_persona(MARIA, (7, 1))
        maria.scratch.planned_path = [(8, 1)]  # on her way: not side by side (tur9a #5)
        line = [ISA, "Kurabiyeni ısıtayım mı?", MARIA]
        talking(isa, MARIA, [line], end_in_min=1)
        talking(maria, ISA, [line], end_in_min=1)
        server = server_with(isa, maria)
        group = reverie.ConversationGroup(participants={ISA, MARIA}, started_at=T0)
        group.add_line(ISA, line[1], T0, MARIA)
        server.active_conversations = {group.id: group}
        isa.scratch.conversation_group_id = maria.scratch.conversation_group_id = group.id
        for minutes in (2, 4):
            server.curr_time = T0 + minutes * MIN
            for p in (isa, maria):
                p.scratch.curr_time = server.curr_time
            with mock.patch.object(reverie.cli, "print_info"):
                server._synchronize_conversations()
            self.assertIn(group.id, server.active_conversations, f"closed at {minutes} min")
        server.curr_time = T0 + 6 * MIN
        for p in (isa, maria):
            p.scratch.curr_time = server.curr_time
        with mock.patch.object(reverie.cli, "print_info"):
            server._synchronize_conversations()
        self.assertNotIn(group.id, server.active_conversations)

    def test_lines_carry_their_addressee(self):
        p = make_persona(KLAUS)
        talking(p, MARIA, [[MARIA, "Fizik mi?"]])
        p._process_continuing_social(SocialDecision(True, ISA, "Teşekkür ederim Isabella"),
                                     [(ISA, "x", 1), (MARIA, "y", 1)], {KLAUS: p})
        self.assertEqual(p.scratch.chat[-1], [KLAUS, "Teşekkür ederim Isabella", ISA])

    def test_group_is_stored_once_with_addressees(self):
        root = tempfile.mkdtemp(prefix="tur5_conv_")
        self.addCleanup(shutil.rmtree, root, True)
        server, group, people = self.three()
        server.sim_code = "sim"
        os.makedirs(f"{root}/sim")
        group.add_line(ISA, "Kahve geliyor", T0)
        group.add_line(KLAUS, "Teşekkür ederim Isabella", T0 + 10 * SEC, ISA)
        server.curr_time = T0 + 11 * MIN  # long silence: the talk ends for everyone
        for p in people:
            p.scratch.chat = [list(x) for x in group.chat]
            p.scratch.curr_time, p.scratch.chatting_end_time = server.curr_time, T0 + MIN
        with mock.patch.object(reverie, "fs_storage_runs", root), \
                mock.patch.object(reverie.cli, "print_info"):
            server._synchronize_conversations()
        with open(f"{root}/sim/conversations.jsonl", encoding="utf-8") as f:
            records = [json.loads(x) for x in f]
        self.assertEqual(len(records), 1)
        rec = records[0]
        self.assertEqual(sorted(rec["participants"]), sorted([ISA, MARIA, KLAUS]))
        self.assertEqual([ln["text"] for ln in rec["lines"]],
                         ["Kahve geliyor", "Teşekkür ederim Isabella"])
        self.assertEqual(rec["lines"][1]["to"], ISA)

    def test_old_two_item_lines_still_work(self):
        group = reverie.ConversationGroup(participants={ISA, MARIA})
        self.assertEqual(group.merge_lines([[ISA, "Selam"], [MARIA, "Merhaba", ISA]], T0), 2)
        p = make_persona(MARIA)
        talking(p, ISA, [[ISA, "Selam"], [MARIA, "Merhaba", ISA]])
        server = server_with(p)
        with mock.patch.object(reverie.cli, "print_info"):
            server._end_and_store_conversation(p, "it has gone quiet")
        kwargs = p.a_mem.add_chat.call_args.kwargs
        self.assertIn(ISA, kwargs["description"])
        node = N(created=T0, object=ISA, filling=[[ISA, "Selam", MARIA], [MARIA, "Merhaba"]])
        p.a_mem = N(seq_chat=[node], seq_event=[], seq_thought=[])
        self.assertIn("Merhaba", cs._get_recent_memories(p))

    def test_transcript_uses_the_addressee(self):
        yo = yasam_olc()
        from tests.test_yasam_olc import make_run
        root = tempfile.mkdtemp(prefix="tur5_olc_")
        self.addCleanup(shutil.rmtree, root, True)
        run, log, matrix = make_run(root)
        path = f"{run}/movement/5.json"
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        ali = data["persona"]["Ali Kaya"]
        ali["chatting_with"] = "Ayşe Demir"
        ali["chat"] = [["Ali Kaya", "Teşekkür ederim Mehmet", "Mehmet Can"]]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        rep, r = yo.measure(run, log, matrix, os.path.join(root, "no_dreams.log"))
        line = next(ln for ln in r.lines if ln["text"] == "Teşekkür ederim Mehmet")
        self.assertEqual(line["to"], "Mehmet Can")
        self.assertIn("Ali Kaya → Mehmet Can: Teşekkür ederim Mehmet", yo.build_excerpt(r, rep))


# --------------------------------------------------------------------------- 4. compaction ledger

class LedgerTest(FreshMinds):
    """#4: the summary gets what the machine knows happened today."""

    def isabella(self):
        p = make_persona(ISA)
        s = p.scratch
        s.curr_time = datetime.datetime(2023, 2, 13, 18, 57)
        visit = N(created=datetime.datetime(2023, 2, 13, 10, 18), object=MARIA,
                  filling=[[MARIA, "Günaydın Isabella, bir latte lütfen", ISA], [ISA, "Hemen"]])
        p.a_mem = N(seq_chat=[visit], seq_event=[], seq_thought=[])
        s.money_ledger = [(datetime.datetime(2023, 2, 13, 10, 26),
                           "Maria Lopez paid you 60 TL at Hobbs Cafe")]
        s.meals_eaten = [(datetime.datetime(2023, 2, 13, 12, 14), "öğle yemeğini yiyor")]
        p._seen_day = s.curr_time.date()
        p._seen_people = {KLAUS: {"first": datetime.datetime(2023, 2, 13, 10, 59),
                                  "last": datetime.datetime(2023, 2, 13, 17, 37),
                                  "activity": None}}
        return p

    def test_ledger_lists_talks_payments_people_and_meals(self):
        text = cs.day_ledger(self.isabella())
        for bit in ("10:18", MARIA, "bir latte", "60 TL", "10:59", KLAUS, "12:14", "öğle yemeği"):
            self.assertIn(bit, text)
        self.assertTrue(all(len(line) <= 140 for line in text.splitlines()))

    def test_ledger_is_short(self):
        p = self.isabella()
        p.scratch.money_ledger = [(p.scratch.curr_time, f"X paid you {k} TL at Hobbs Cafe")
                                  for k in range(100)]
        self.assertLessEqual(len(cs.day_ledger(p).splitlines()), 40)

    def test_compaction_and_first_prompt_carry_the_ledger(self):
        p = self.isabella()
        client = cs.UnifiedPersonaClient(p)
        sent = []

        async def send(prompt, **kw):
            sent.append(prompt)
            return "Bugün kafeye kimse gelmedi.", {}

        client._send_prompt = send
        client._drop_session = mock.AsyncMock()
        with mock.patch.object(cs, "DEBUG_VERBOSITY", 0):
            asyncio.run(client._trigger_compaction())
        self.assertIn("Maria Lopez paid you 60 TL", sent[0])
        text = cs.build_initial_prompt(p, client._compaction_summary)
        self.assertIn("Maria Lopez paid you 60 TL", text)
        self.assertIn("10:18", text)

    def test_money_and_meals_are_recorded(self):
        money._pending_income.clear()
        s = wallet(MARIA, "Hobbs Cafe'de öğle yemeğini yiyor")
        with mock.patch.object(money, "may_eat", return_value=True):  # served (tur14a gate)
            for _ in range(3):
                money.update(s, {"Hobbs Cafe": ISA})
        self.assertEqual(len(s.money_ledger), 1)
        self.assertIn("60 TL", s.money_ledger[0][1])
        owner = wallet(ISA, "tezgâhta bekliyor")
        money.update(owner, {"Hobbs Cafe": ISA})
        self.assertIn("Maria Lopez sana 60 TL ödedi", owner.money_ledger[-1][1])
        body = N(curr_time=T0, needs_time=T0, act_description="öğle yemeğini yiyor",
                 needs={"hunger": 60.0, "fatigue": 10.0, "bladder": 10.0},
                 on_site=True, planned_path=[])
        for k in range(1, 4):
            body.curr_time = T0 + k * MIN
            needs.update(body)
        self.assertEqual(len(body.meals_eaten), 1)
        body.curr_time = T0 + 5 * 60 * MIN
        body.needs_time = body.curr_time - MIN
        needs.update(body)
        self.assertEqual(len(body.meals_eaten), 2)

    def test_people_seen_are_remembered_with_times(self):
        p = make_persona(ISA)
        p._note_seen([(MARIA, ("is", "eating"), 2)])
        p.scratch.curr_time = T0 + 30 * MIN
        p._note_seen([(MARIA, ("is", "eating"), 2)])
        seen = p._seen_people[MARIA]
        self.assertEqual((seen["first"], seen["last"]), (T0, T0 + 30 * MIN))


# --------------------------------------------------------------------------- 5. walking on

def walker(nearby_activity=("is", "streaming")):
    p = make_persona(KLAUS, (1, 1))
    s = p.scratch
    s.act_description, s.act_address = "odasına çıkmak için yürüyor", "w:cafe:kitchen"
    s.act_start_time, s.act_duration = T0, 10
    s.planned_path, s.act_path_set = [(2, 1), (3, 1)], True
    return p, [(MARIA, nearby_activity, 3)]


class WalkOnTest(FreshMinds):
    """#5: someone already seen today does not stop a walk."""

    def skip(self, p, nearby):
        with quiet_body():
            return p._should_skip_llm_call(False, [], nearby, Grid(set()), {p.name: p})

    def test_someone_seen_today_does_not_stop_the_walk(self):
        p, nearby = walker()
        p._seen_day = T0.date()
        p._seen_people = {MARIA: {"first": T0, "last": T0, "activity": ("is", "streaming")}}
        self.assertIsNotNone(self.skip(p, nearby))
        self.assertTrue(p.scratch.planned_path)

    def test_new_person_or_new_activity_still_stops_it(self):
        p, nearby = walker()
        self.assertIsNone(self.skip(p, nearby))  # never seen today
        p, nearby = walker(("is", "crying"))
        p._seen_day = T0.date()
        p._seen_people = {MARIA: {"first": T0, "last": T0, "activity": ("is", "streaming")}}
        self.assertIsNone(self.skip(p, nearby))

    def test_walker_prompt_defaults_to_keep_walking(self):
        p, nearby = walker()
        self.assertIsNone(self.skip(p, nearby))  # stopped mid-walk by someone new
        p.scratch.on_site = False
        text = cs.build_step_prompt(p, [], nearby, {})
        self.assertIn("keep walking", text)
        self.assertIn("reason", text)

    def test_failed_walk_is_not_told_to_keep_walking(self):
        p, nearby = walker()
        p.scratch.planned_path, p.scratch.on_site = [], False
        with quiet_body():
            p._should_skip_llm_call(False, [], [], Grid(set()), {p.name: p})
        self.assertNotIn("keep walking", cs.build_step_prompt(p, [], [], {}))


# --------------------------------------------------------------------------- 6. money

class MoneyTest(FreshMinds):
    """#6: rent only when money is short; wages only at work, not on the way."""

    def test_rent_line_only_when_money_is_short(self):
        s = N(money=1590.0, job={"rent_per_day": 300})
        self.assertNotIn("rent", money.describe(s))
        self.assertNotIn("rent", money.describe(s))
        s.money = 800.0
        self.assertIn("rent", money.describe(s))

    def test_wage_only_on_site_and_not_walking(self):
        job = {"words": ["ders"], "wage_per_hour": 60}
        for act, on_site, paid in (("derse gidiyor", True, False),
                                   ("ders veriyor", False, False),
                                   ("ders veriyor", True, True)):
            s = wallet(KLAUS, act, address="the Ville:Oak Hill College:classroom", job=job,
                       on_site=on_site)
            money.update(s, {})
            s.curr_time = T0 + 60 * MIN
            money.update(s, {})
            self.assertEqual(round(s.money) > 500, paid, act)


# --------------------------------------------------------------------------- 7. same arena

class SameArenaObjectTest(unittest.TestCase):
    """#7: the counter is walked to even from a table in the same cafe."""

    def test_customer_walks_to_the_counter(self):
        maria, isa = make_persona(MARIA, (76, 26)), make_persona(ISA, (77, 19))
        address = "the Ville:Hobbs Cafe:cafe:behind the cafe counter"
        maria.scratch.act_address = address
        step = maria._resolve_location_to_tile(address, MAZE, {MARIA: maria, ISA: isa})
        self.assertNotEqual(tuple(step), (76, 26))
        end = maria.scratch.planned_path[-1]
        counter = MAZE.address_tiles[address]
        self.assertLessEqual(min(max(abs(end[0] - x), abs(end[1] - y)) for x, y in counter), 2)
        self.assertEqual(MAZE.access_tile(end)["arena"], "cafe")
        maria.scratch.curr_tile = end
        self.assertTrue(maria._at_destination(address, MAZE))


# --------------------------------------------------------------------------- 8. encounters

class EncounterTest(FreshMinds):
    """#8: neutral wording; nobody 'meets' someone they are walking up to."""

    def pair(self):
        klaus, maria = make_persona(KLAUS, (1, 1)), make_persona(MARIA, (3, 1))
        klaus.scratch.act_description = "Hobbs Cafe'ye yürüyor"
        maria.scratch.act_description = "kahvaltı yapıyor"
        server = server_with(klaus, maria)
        server.step = 0
        return server, klaus, maria

    def detect(self, server):
        with mock.patch.object(reverie.cli, "print_info"):
            return server._detect_new_encounters()

    def test_walking_towards_the_other_is_no_encounter(self):
        server, klaus, _ = self.pair()
        klaus.scratch.planned_path = [(2, 2), (3, 2)]
        self.assertEqual(self.detect(server), [])
        klaus.scratch.planned_path = [(5, 5), (9, 9)]
        self.assertEqual(self.detect(server), [(KLAUS, MARIA)])

    def test_sleeper_trying_to_sleep_is_no_encounter(self):
        server, _, maria = self.pair()
        maria.scratch.act_description = "yatağa uzanıp uyumaya çalışıyor"
        self.assertEqual(self.detect(server), [])

    def test_encounter_wording_is_only_what_is_seen(self):
        server, klaus, maria = self.pair()
        seen = {}

        async def klaus_move(*a):
            return (klaus.scratch.curr_tile, "🚶", "yürüyor", False)

        async def maria_move(*a):
            seen["ctx"] = maria._encounter_context
            return (maria.scratch.curr_tile, "🍳", "kahvaltı", False)

        klaus.move, maria.move = klaus_move, maria_move
        with mock.patch.object(reverie.cli, "print_info"):
            asyncio.run(server._run_sequential_encounters([(KLAUS, MARIA)]))
        self.assertEqual(seen["ctx"], f"You can see {KLAUS} (Hobbs Cafe'ye yürüyor)")


# --------------------------------------------------------------------------- 9. transcript

class TranscriptTest(unittest.TestCase):
    """#9: heard chat rows are dialogue, not feelings, in the transcript; score unchanged."""

    def test_chat_rows_are_not_in_the_feelings_list(self):
        yo = yasam_olc()
        from tests.test_yasam_olc import START, make_run
        root = tempfile.mkdtemp(prefix="tur5_feel_")
        self.addCleanup(shutil.rmtree, root, True)
        run, log, matrix = make_run(root)
        before, _ = yo.measure(run, log, matrix, os.path.join(root, "no_dreams.log"))
        db = sqlite3.connect(f"{run}/limbic.db")
        t = yo._ts(START.replace(hour=9, minute=10))
        for k in range(5):
            ap = {"event": "chat", "summary": f"Selam Ali, nasılsın {k}?"}
            db.execute("INSERT INTO events(agent, t, kind, source, speaker, appraisal) "
                       "VALUES (?,?,?,?,?,?)", ("Ali Kaya", t + k, "chat", "observe",
                                                "Ayşe Demir", json.dumps(ap, ensure_ascii=False)))
        db.commit()
        db.close()
        rep, r = yo.measure(run, log, matrix, os.path.join(root, "no_dreams.log"))
        self.assertEqual(rep["total"], before["total"])
        text = yo.build_excerpt(r, rep)
        self.assertNotIn("Selam Ali, nasılsın", text)
        self.assertNotIn(": chat", text)
        self.assertIn("hissetti: joy", text)  # real feelings stay


# --------------------------------------------------------------------------- 10. goodbye

def pinned_pair():
    klaus, maria = make_persona(KLAUS, (1, 1)), make_persona(MARIA, (2, 1))
    chat = [[MARIA, "Makalen nasıl gidiyor?"], [KLAUS, "Yavaş ama gidiyor."]]
    talking(klaus, MARIA, chat)
    talking(maria, KLAUS, chat)
    server = server_with(klaus, maria)
    group = reverie.ConversationGroup(participants={KLAUS, MARIA}, started_at=T0)
    group.merge_lines(chat, T0)
    server.active_conversations = {group.id: group}
    klaus.scratch.conversation_group_id = maria.scratch.conversation_group_id = group.id
    return server, group, klaus, maria


class GoodbyeTest(FreshMinds):
    """#10: a goodbye ends the speaker's talk at once and lets them walk off."""

    def test_errand_needs_an_errand_verb(self):
        s = N(act_description="Maria'nın yanındaki masada oturuyor", act_start_time=T0,
              act_duration=30)
        self.assertFalse(reverie._errand_for(s, {MARIA}, T0 + MIN))
        s.act_description = "Maria için tost hazırlıyor"
        self.assertTrue(reverie._errand_for(s, {MARIA}, T0 + MIN))

    def test_goodbye_walks_off_instead_of_staying_pinned(self):
        from persona.prompt_template.claude_structure import StepResponse
        from tests.test_persona import action
        server, _, klaus, maria = pinned_pair()
        response = StepResponse(action=action("kampüse dönmek için kafeden çıkıyor"),
                                social=SocialDecision(True, MARIA, "Görüşürüz Maria!"))
        with mock.patch("persona.persona.cli"):
            step, _, _ = klaus._process_step_response(
                response, Grid(set()), server.personas, [(MARIA, ("is", "x"), 1)])
        self.assertNotEqual(tuple(step), (1, 1))
        self.assertTrue(klaus._leaving_talk)

    def test_evening_greeting_that_opens_a_talk_is_not_a_goodbye(self):
        klaus, maria = make_persona(KLAUS, (1, 1)), make_persona(MARIA, (2, 1))
        with mock.patch("persona.persona.cli"):
            klaus._process_continuing_social(SocialDecision(True, MARIA, "İyi akşamlar Maria!"),
                                             [(MARIA, ("is", "x"), 1)],
                                             {KLAUS: klaus, MARIA: maria})
        self.assertFalse(getattr(klaus, "_leaving_talk", False))

    def test_goodbye_closes_the_group_for_the_speaker(self):
        server, group, klaus, maria = pinned_pair()
        klaus.scratch.chat.append([KLAUS, "Görüşürüz Maria, iyi çalışmalar!", MARIA])
        klaus._leaving_talk = True
        server.curr_time = T0 + 10 * SEC
        for p in (klaus, maria):
            p.scratch.curr_time = server.curr_time
        with mock.patch.object(reverie.cli, "print_info"):
            server._synchronize_conversations()
        self.assertIsNone(klaus.scratch.chatting_with)
        # Maria gets one step to hear it (tur6 #2), then the talk closes
        server.curr_time = T0 + 20 * SEC
        for p in (klaus, maria):
            p.scratch.curr_time = server.curr_time
        with mock.patch.object(reverie.cli, "print_info"):
            server._synchronize_conversations()
        self.assertNotIn(group.id, server.active_conversations)
        filling = maria.a_mem.add_chat.call_args.kwargs["filling"]
        self.assertIn("Görüşürüz Maria, iyi çalışmalar!", [line[1] for line in filling])
        self.assertFalse(klaus._leaving_talk)


# --------------------------------------------------------------------------- 11. approach

class ApproachByNameTest(FreshMinds):
    """#11: 'Klaus'un masasına yaklaşıyor' walks up to Klaus even without a line."""

    def test_named_nearby_person_is_walked_up_to(self):
        from persona.prompt_template.claude_structure import ActionDecision, StepResponse
        isa, klaus = make_persona(ISA, (1, 1)), make_persona(KLAUS, (6, 1))
        act = ActionDecision("Klaus'un oturduğu masaya yaklaşıp partiye davet ediyor", 5,
                             "cafe", "kitchen", "", "🎉", (ISA, "is", "inviting"))
        with mock.patch("persona.persona.cli"):
            step, _, _ = isa._process_step_response(
                StepResponse(action=act), Grid(set()), {ISA: isa, KLAUS: klaus},
                [(KLAUS, ("is", "eating"), 5)])
        self.assertNotEqual(tuple(step), (1, 1))
        end = isa.scratch.planned_path[-1]
        self.assertLessEqual(max(abs(end[0] - 6), abs(end[1] - 1)), 1)
        self.assertEqual(isa._approaching, KLAUS)

    def test_errand_for_someone_is_not_an_approach(self):
        from persona.prompt_template.claude_structure import ActionDecision, StepResponse
        isa, klaus = make_persona(ISA, (1, 1)), make_persona(KLAUS, (6, 1))
        act = ActionDecision("Klaus için tost hazırlıyor", 5, "cafe", "kitchen", "", "🥪",
                             (ISA, "is", "cooking"))
        with mock.patch("persona.persona.cli"):
            isa._process_step_response(StepResponse(action=act), Grid(set()),
                                       {ISA: isa, KLAUS: klaus}, [(KLAUS, ("is", "eating"), 5)])
        self.assertIsNone(getattr(isa, "_approaching", None))


# --------------------------------------------------------------------------- 12. till

class TillIsNotAFeelingTest(FreshMinds):
    """#12: a payer is named once a day; receipts do not become feelings."""

    def test_payer_named_once_a_day(self):
        money._pending_income.clear()
        owner = wallet(ISA, "tezgâhta bekliyor")
        notes = []
        for payer in (MARIA, MARIA, KLAUS):
            money._pending_income[ISA] = [(payer, 60, "Hobbs Cafe")]
            money.update(owner, {})
            notes.append(owner.money_note)
        self.assertIn(MARIA, notes[0])
        self.assertIsNone(notes[1])  # credited silently since tur9a #1 ("the till is up")
        self.assertIn(KLAUS, notes[2])
        owner.curr_time += datetime.timedelta(days=1)
        money._pending_income[ISA] = [(MARIA, 60, "Hobbs Cafe")]
        money.update(owner, {})
        self.assertIn(MARIA, owner.money_note)

    def test_success_about_someone_is_felt_once_a_day(self):
        p = make_persona(ISA)
        m = emotions.mind(p)
        with mock.patch.object(m, "feel", wraps=m.feel) as fed:
            emotions.feel(p, [item("success", "Maria ödeme yaptı", MARIA, 0.5)], present={MARIA})
            p.scratch.curr_time += 4 * 60 * MIN
            emotions.feel(p, [item("success", "Maria yine ödedi, boş salondan sonra", MARIA,
                                   0.5)], present={MARIA})
            self.assertEqual(fed.call_count, 1)
            p.scratch.curr_time += 20 * 60 * MIN
            emotions.feel(p, [item("success", "Maria ödeme yaptı", MARIA, 0.5)], present={MARIA})
            self.assertEqual(fed.call_count, 2)

    def test_prompt_says_money_is_not_a_feeling(self):
        with mock.patch.object(cs, "_get_recent_memories", return_value=""):
            text = cs.build_initial_prompt(make_persona(ISA))
        self.assertIn("Money is not a feeling", text.split("=== FEELINGS ===")[1])


# --------------------------------------------------------------------------- 13. wage gate

class WageGateTest(FreshMinds):
    """#13: setting up, checking or walking to work is not paid work."""

    def test_setup_is_not_paid(self):
        job = {"words": ["yayın"], "wage_per_hour": 60}
        for act, paid in (("Twitch yayını için bilgisayarını hazırlıyor", False),
                          ("yayın ayarlarını kontrol ediyor", False),
                          ("Twitch'te yayın yapıyor", True)):
            s = wallet(MARIA, act, address="the Ville:Dorm:room", job=job)
            money.update(s, {})
            s.curr_time = T0 + 60 * MIN
            money.update(s, {})
            self.assertEqual(round(s.money) > 500, paid, act)


# --------------------------------------------------------------------------- 14. sitting together

class SittingTogetherTest(FreshMinds):
    """#14: two people side by side keep the talk for 10 min and are nudged once."""

    def run_to(self, server, minutes):
        server.curr_time = T0 + datetime.timedelta(minutes=minutes)
        for p in server.personas.values():
            p.scratch.curr_time = server.curr_time
        with mock.patch.object(reverie.cli, "print_info"):
            server._synchronize_conversations()

    def side_by_side(self, far=False):
        server, group, klaus, maria = pinned_pair()
        if far:  # side by side is one room, in sight, nobody walking since tur9a #5
            maria.scratch.curr_tile = server.personas_tile[MARIA] = (7, 1)
            maria.scratch.planned_path = [(8, 1)]
        for p in (klaus, maria):
            p.scratch.chatting_end_time = T0 + MIN
        return server, group, klaus, maria

    def test_side_by_side_talk_stays_open_and_nudges_once(self):
        server, group, klaus, maria = self.side_by_side()
        self.run_to(server, 2)
        self.assertFalse(getattr(maria, "_nudge_talk", False))
        self.run_to(server, 4)
        self.assertIn(group.id, server.active_conversations)
        self.assertTrue(maria._nudge_talk)
        self.assertTrue(any("still sitting with" in n for n in maria._notes))
        maria._notes, maria._nudge_talk = [], False
        self.run_to(server, 8)
        self.assertIn(group.id, server.active_conversations)
        self.assertFalse(maria._nudge_talk, "nudged twice")
        self.run_to(server, 11)
        self.assertNotIn(group.id, server.active_conversations)

    def test_nudge_prompts_the_persona(self):
        p = make_persona(MARIA)
        p._nudge_talk = True
        with quiet_body():
            self.assertIsNone(p._should_skip_llm_call(False, [], [], Grid(set()), {MARIA: p}))
        self.assertFalse(p._nudge_talk)

    def test_apart_the_old_silence_rule_holds(self):
        server, group, _, _ = self.side_by_side(far=True)
        self.run_to(server, 4)
        self.assertNotIn(group.id, server.active_conversations)


# --------------------------------------------------------------------------- 15. bed, waiting

class BedAndWaitingTest(FreshMinds):
    """#15: lying on one's bed at night is rest; waiting 20 min brings a reality check."""

    def test_lying_on_ones_bed_at_night_is_asleep(self):
        s = N(curr_time=datetime.datetime(2023, 2, 13, 23, 30), temperament=None)
        self.assertTrue(needs.is_asleep(s, "yatağına uzanıp sırtındaki ağrıyı dinlendiriyor"))
        self.assertFalse(needs.is_asleep(s, "yatağına uzanıp müzik dinliyor"))
        self.assertFalse(needs.is_asleep(s, "yatağına uzanıp telefonuna bakıyor"))

    def waiter(self):
        p = make_persona(ISA)
        s = p.scratch
        s.act_description, s.act_address = "tezgâhın arkasında müşteri bekliyor", "w:cafe:kitchen"
        s.act_start_time, s.act_duration = T0, 60
        return p

    def skip(self, p):
        with quiet_body():
            return p._should_skip_llm_call(False, [], [], Grid(set()), {p.name: p})

    def test_long_wait_asks_again_once(self):
        p = self.waiter()
        p.scratch.curr_time = T0 + 10 * MIN
        self.assertIsNotNone(self.skip(p))
        p.scratch.curr_time = T0 + 21 * MIN
        self.assertIsNone(self.skip(p))
        p.scratch.curr_time = T0 + 22 * MIN
        self.assertIsNotNone(self.skip(p))
        text = cs.build_step_prompt(p, [], [], {})
        self.assertIn("REALITY CHECK", text)
        self.assertIn("waiting", text)


if __name__ == "__main__":
    unittest.main()
