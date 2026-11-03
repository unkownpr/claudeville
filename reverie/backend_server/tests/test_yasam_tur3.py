"""Regression tests for the third aliveness review (judge items #1-#8) of run
base_the_ville_isabella_maria_klaus_20261102_202315, plus the review of e83e8a4.
No real Claude calls."""

import asyncio
import datetime
import importlib.util
import json
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace as N
from unittest import mock

import reverie
from persona import emotions, money, needs
from persona.persona import LINE_KEEPS_TALK
from persona.prompt_template import claude_structure as cs
from persona.prompt_template.claude_structure import SocialDecision, StepResponse
from tests.test_emotions_money_needs import FreshMinds
from tests.test_persona import T0, Grid, make_persona
from tests.test_yasam_tur2 import server_with, talking

ISA, MARIA, KLAUS = "Isabella Rodriguez", "Maria Lopez", "Klaus Mueller"
BASE = os.path.join(os.path.dirname(__file__), "..", "..", "..", "environment",
                    "frontend_server", "storage", "base", "the_ville_isabella_maria_klaus")
CAFE = "the Ville:Hobbs Cafe:cafe:cafe customer seating"
MARKET = "the Ville:The Willows Market and Pharmacy:store:grocery store shelf"


def body(act, minutes=0, **kw):
    s = N(curr_time=T0, needs_time=T0 - datetime.timedelta(minutes=minutes),
          act_description=act, needs={"hunger": 50.0, "fatigue": 10.0, "bladder": 50.0},
          needs_alerted=set(), planned_path=[], on_site=True, last_meal=None)
    for key, value in kw.items():
        setattr(s, key, value)
    return s


def wallet(name, act, address=CAFE, **kw):
    s = N(name=name, money=500.0, money_time=None, money_last_paid=None, act_description=act,
          act_address=address, act_start_time=T0, living_area="the Ville:Dorm:room",
          planned_path=[], on_site=True, curr_time=T0, job={})
    for key, value in kw.items():
        setattr(s, key, value)
    return s


class MealsTest(FreshMinds):
    """#1: Turkish meals count, and the persona knows when it last ate."""

    def test_turkish_meals_count_as_eating(self):
        for text in ("mutfak tezgâhında kendine bir tost hazırlayıp yiyor",
                     "kızarmış ekmeğini mutfakta ayakta yiyor", "yoğurt yiyor",
                     "öğle yemeğini erkenden yiyor", "sıcak bir çorba içiyor",
                     "sandviçini yiyip kahvesini bitiriyor", "tezgâhta bir tost atıştırıyor"):
            self.assertTrue(needs._relieving("hunger", text), text)

    def test_making_or_buying_food_is_not_eating(self):
        for text in ("Maria için tost hazırlıyor", "markette ekmek alıyor",
                     "müşteriye çorba servis ediyor", "kahve içiyor"):
            self.assertFalse(needs._relieving("hunger", text), text)

    def test_last_meal_time_is_told(self):
        p = make_persona(ISA)
        s = p.scratch
        s.act_description = "çorbasını içiyor"
        s.curr_time = datetime.datetime(2023, 2, 13, 11, 0)
        needs.update(s)
        s.curr_time = datetime.datetime(2023, 2, 13, 11, 8)
        needs.update(s)
        self.assertEqual(s.last_meal, s.curr_time)
        s.act_description = "kasayı sayıyor"
        s.curr_time = datetime.datetime(2023, 2, 13, 11, 40)
        self.assertIn("11:08", cs.build_step_prompt(p, [], [], {}))


class CheckInTest(FreshMinds):
    """#2: a goodbye or walking off is not a talk that 'stopped'; meeting ends the wonder."""

    def chatted(self):
        p = make_persona(MARIA)
        p.scratch.curr_time = datetime.datetime(2023, 2, 13, 10, 0)
        emotions.hear(p, [(KLAUS, "Fincanı getirdin mi? Harikasın!"), (KLAUS, "Sağ ol.")])
        emotions.mind(p).state.thread["peak"] = 0.9  # an engaging talk
        return p

    def later(self, p, present=()):
        p.scratch.curr_time += datetime.timedelta(minutes=40)
        emotions.new_urges(p, present=present)
        return [u for u in emotions.urge_lines(p) if KLAUS in u and "wonder" in u]

    def test_quiet_talk_still_makes_her_wonder(self):
        self.assertTrue(self.later(self.chatted()))

    def test_goodbye_does_not_make_her_wonder(self):
        p = self.chatted()
        lines = [[KLAUS, "Sağ ol."], [MARIA, "Görüşürüz Klaus!"], [KLAUS, "Hoşça kal."]]
        emotions.conversation_closed(p, KLAUS, lines, walked_off=False)
        self.assertEqual(self.later(p), [])

    def test_walking_off_herself_does_not_make_her_wonder(self):
        p = self.chatted()
        talking(p, KLAUS, [[KLAUS, "Sağ ol."], [MARIA, "Rica ederim"]])
        p.scratch.chatting_with = None  # she started something else
        p._left_conversation = (KLAUS, [[KLAUS, "Sağ ol."], [MARIA, "Rica ederim"]])
        with mock.patch.object(reverie.cli, "print_info"):
            server_with(p)._end_and_store_conversation(p)
        self.assertEqual(self.later(p), [])

    def test_meeting_again_ends_the_wonder(self):
        self.assertEqual(self.later(self.chatted(), present={KLAUS}), [])


class MoneyTest(FreshMinds):
    """#3: money follows real purchases; owners know who paid; no rent line for students."""

    def setUp(self):
        super().setUp()
        saved = dict(money._pending_income)
        money._pending_income.clear()
        self.addCleanup(lambda: (money._pending_income.clear(), money._pending_income.update(saved)))

    def test_shop_purchase_costs_money_and_pays_the_owner(self):
        owners = {"The Willows Market and Pharmacy": "Ryan Park"}
        s = wallet(ISA, "parti için balon ve mum alıp kasada ödüyor", MARKET)
        money._pay(s, s.act_description, owners)
        money._pay(s, s.act_description, owners)  # the same purchase once
        self.assertEqual(s.money, 500 - money.PURCHASE_PRICE)
        ryan = wallet("Ryan Park", "kasada duruyor")
        ryan.money_time = T0
        money.update(ryan, owners)
        self.assertEqual(ryan.money, 500 + money.PURCHASE_PRICE)
        self.assertIn(ISA, money.describe(ryan))

    def test_owner_is_told_who_paid(self):
        owners = {"Hobbs Cafe": ISA}
        maria = wallet(MARIA, "öğle yemeği yiyor")
        with mock.patch.object(money, "may_eat", return_value=True):  # served (tur14a gate)
            money._pay(maria, maria.act_description, owners)
        isa = wallet(ISA, "tezgâhta servis yapıyor", job={"owns": ["Hobbs Cafe"]})
        isa.money_time = T0
        money.update(isa, owners)
        self.assertEqual(isa.money, 500 + money.MEAL_PRICE)
        self.assertIn(MARIA, money.describe(isa))

    def test_a_treat_is_free(self):
        s = wallet(MARIA, "Isabella'nın ikram ettiği tostu yiyor")
        money._pay(s, s.act_description, {"Hobbs Cafe": ISA})
        self.assertEqual(s.money, 500)

    def test_not_inside_the_venue_pays_nothing(self):
        s = wallet(MARIA, "öğle yemeği yiyor", on_site=False)
        money._pay(s, s.act_description, {"Hobbs Cafe": ISA})
        self.assertEqual(s.money, 500)

    def test_a_later_walk_in_the_label_does_not_make_a_meal_free(self):
        s = wallet(MARIA, "kahvaltı yapıyor, sonra derse gidiyor")
        with mock.patch.object(money, "may_eat", return_value=True):  # served (tur14a gate)
            money._pay(s, s.act_description, {"Hobbs Cafe": ISA})
        self.assertEqual(s.money, 500 - money.MEAL_PRICE)

    def test_students_have_no_rent_line(self):
        for name in (MARIA, KLAUS):
            with open(os.path.join(BASE, "personas", name, "bootstrap_memory", "scratch.json"),
                      encoding="utf-8") as f:
                job = json.load(f)["job"]
            s = wallet(name, "ders çalışıyor", job=job)
            self.assertNotIn("rent", money.describe(s), name)


PLAN = {
    "wake_up_hour": 9,
    "daily_goals": ["Fizik ödevini bitirmek"],
    "schedule": [["uyku", 420], ["uyanıp kahve yapmak", 60], ["kahvaltı", 30],
                 ["fizik ödevi", 180], ["Hobbs Cafe'de öğle yemeği", 60],
                 ["kütüphanede çalışma", 180], ["akşam yemeği", 60], ["Twitch yayını", 240],
                 ["dizi izleme", 120], ["gece atıştırması", 60], ["yatmaya hazırlık", 30]],
}
ENGLISH = {"wake_up_hour": 7, "daily_goals": ["makale"], "schedule": [
    ["sleeping", 420], ["wake up and morning routine", 60], ["have breakfast", 30],
    ["work on main task", 210], ["lunch break", 60], ["afternoon activities", 240],
    ["dinner", 60], ["evening relaxation", 270], ["prepare for bed", 30], ["sleeping", 60]]}


def planned(persona, *answers):
    """plan_day with scripted LLM answers; returns (result, prompts sent)."""
    client = cs.UnifiedPersonaClient(persona)
    replies = [json.dumps(a, ensure_ascii=False) for a in answers]
    sent = []

    async def send(prompt, **kw):
        sent.append(prompt)
        return replies[min(len(sent), len(replies)) - 1], {}

    client._send_prompt = send
    client._ensure_initialized = mock.AsyncMock()
    with mock.patch.object(cs, "DEBUG_VERBOSITY", 0):
        result = asyncio.run(client.plan_day("Monday, February 13, 2023"))
    return result, sent


class WakeTimeTest(FreshMinds):
    """#4: the first sleep block ends at the planned wake time, a little different per person."""

    def test_sleep_block_matches_wake_hour(self):
        result, _ = planned(make_persona(MARIA), PLAN)
        self.assertEqual(result.parse_errors, [])
        first = result.schedule[0]
        self.assertEqual(first[0], "uyku")
        self.assertLessEqual(abs(first[1] - 9 * 60), cs.WAKE_JITTER_MIN)
        self.assertEqual(sum(d for _, d in result.schedule), 1440)

    def test_two_people_waking_at_seven_do_not_wake_on_the_same_tick(self):
        plan = dict(PLAN, wake_up_hour=7)
        a, _ = planned(make_persona(MARIA), plan)
        b, _ = planned(make_persona(KLAUS), plan)
        self.assertNotEqual(a.schedule[0][1], b.schedule[0][1])

    def test_late_stream_before_sleep_is_kept(self):
        late = dict(PLAN, schedule=[["Twitch yayını", 60], ["uyku", 420], ["kahvaltı", 30],
                                    ["ders", 930]])
        result, _ = planned(make_persona(MARIA), late)
        self.assertEqual(result.schedule[0], ("Twitch yayını", 60))
        self.assertEqual(result.schedule[1][0], "uyku")
        self.assertLessEqual(abs(60 + result.schedule[1][1] - 9 * 60), cs.WAKE_JITTER_MIN)
        self.assertEqual(sum(d for _, d in result.schedule), 1440)

    def test_short_plan_is_stretched_not_thrown_away(self):
        short = dict(PLAN, schedule=[["uyku", 420], ["kahvaltı", 30]])
        result, _ = planned(make_persona(MARIA), short)
        self.assertEqual(result.parse_errors, [])
        self.assertEqual(sum(d for _, d in result.schedule), 1440)
        self.assertEqual([a for a, _ in result.schedule], ["uyku", "kahvaltı"])


class WalkTest(FreshMinds):
    """#5 + review #3/#6: walks are walks, and needs are relieved where they are."""

    def test_return_and_pass_forms_are_walks(self):
        for text in ("tuvaletten çıkıp kütüphaneye dönüyor", "masasına geri dönüyor",
                     "koridordan geçip odasına gidiyor", "kafeye varıyor", "walking to the cafe"):
            self.assertTrue(needs.is_travel(text), text)

    def test_exercise_and_later_plans_are_not_walks(self):
        for text in ("parkta yürüyüş yapıyor", "uyuyamıyor, dönüp duruyor",
                     "kahvaltı yapıyor, sonra işe gidiyor", "taking a walk in the park"):
            self.assertFalse(needs.is_travel(text), text)

    def test_no_relief_on_the_way_or_outside_the_room(self):
        act = "tuvalete girip ihtiyacını gideriyor"
        on_way = body(act, 1, planned_path=[(3, 3)])
        needs.update(on_way)
        self.assertGreater(on_way.needs["bladder"], 50)
        outside = body(act, 1, on_site=False)
        needs.update(outside)
        self.assertGreater(outside.needs["bladder"], 50)
        there = body(act, 1)
        needs.update(there)
        self.assertAlmostEqual(there.needs["bladder"], 50 - needs.RELIEF["bladder"])

    def test_on_site_follows_the_room(self):
        p = make_persona(MARIA, (1, 1))
        maze = Grid({(7, 1), (8, 1), (9, 1)})
        p.scratch.act_address = "w:cafe:kitchen:coffee machine"
        p._note_place(maze)
        self.assertFalse(p.scratch.on_site)
        p.scratch.curr_tile = (7, 1)
        p._note_place(maze)
        self.assertTrue(p.scratch.on_site)
        p.scratch.act_address = "w:cafe:kitchen:no such thing"  # partial match: the room
        p._note_place(maze)
        self.assertTrue(p.scratch.on_site)

    def test_prompt_does_not_place_her_where_she_is_not(self):
        p = make_persona(MARIA)
        p.scratch.act_address = "the Ville:Dorm for Oak Hill College:woman's bathroom:toilet"
        p.scratch.on_site = False  # standing in the corridor, talking to Klaus
        text = cs.build_step_prompt(p, [], [], {})
        self.assertIn("not there yet", text.split("CURRENT ACTIVITY")[0])

    def test_walk_that_did_not_arrive_says_so(self):
        p = make_persona(MARIA, (1, 1))
        s = p.scratch
        s.act_description, s.act_start_time = "kafeye yürüyor", T0
        s.act_address, s.planned_path = "w:cafe:kitchen:coffee machine", []
        self.assertTrue(p._walk_is_over(Grid({(7, 1), (8, 1)})))
        self.assertIn("could not", p._arrival_context)
        p2 = make_persona(MARIA, (7, 1))
        p2.scratch.act_description, p2.scratch.act_start_time = "kafeye yürüyor", T0
        p2.scratch.act_address, p2.scratch.planned_path = s.act_address, []
        self.assertTrue(p2._walk_is_over(Grid({(7, 1), (8, 1)})))
        self.assertIn("arrived", p2._arrival_context)


class ApproachTest(FreshMinds):
    """Review #1: 'they can hear you' only when they really can; give up after a few tries."""

    def test_near_by_distance_but_not_in_earshot_is_not_near(self):
        maria = make_persona(MARIA, (1, 1))
        klaus = make_persona(KLAUS, (3, 1))
        maria._approaching = KLAUS
        maria.scratch.planned_path = []
        personas = {MARIA: maria, KLAUS: klaus}
        self.assertTrue(maria._approach_is_over(personas, nearby_personas=[]))
        self.assertNotIn("can hear you now", maria._arrival_context)
        maria._approaching = KLAUS
        self.assertTrue(maria._approach_is_over(personas, [(KLAUS, ("is", "x"), 2)]))
        self.assertIn("can hear you now", maria._arrival_context)

    def test_approach_gives_up_after_a_few_tries(self):
        maria = make_persona(MARIA, (1, 1))
        klaus = make_persona(KLAUS, (8, 8))
        personas = {MARIA: maria, KLAUS: klaus}
        resp = StepResponse(action=cs.ActionDecision("Klaus'a doğru gidiyor", 5, "cafe", "kitchen",
                                                     "coffee machine", "🚶", (MARIA, "go", "Klaus")),
                            social=SocialDecision(True, KLAUS, "Klaus!"))
        walked = 0
        with mock.patch("persona.persona.cli"):
            for _ in range(4):
                maria._process_step_response(resp, Grid(set()), personas, [])
                walked += maria._approaching == KLAUS
        self.assertEqual(walked, cs_persona().APPROACH_TRIES)
        self.assertTrue(any("cannot reach" in n for n in maria._notes))


def cs_persona():
    from persona import persona as pp
    return pp


class DayPlanStyleTest(FreshMinds):
    """#6 + review #4: no English template plan, no first-person labels; goals in the morning."""

    def test_english_template_is_asked_again(self):
        result, sent = planned(make_persona(KLAUS), ENGLISH, PLAN)
        self.assertEqual(len(sent), 2)
        self.assertEqual(result.schedule[1][0], "uyanıp kahve yapmak")

    def test_first_person_plan_is_asked_again(self):
        first = dict(PLAN, schedule=[["uyuyorum", 420], ["kahvaltı yapıyorum", 1020]])
        result, sent = planned(make_persona(KLAUS), first, PLAN)
        self.assertEqual(len(sent), 2)
        self.assertEqual(result.parse_errors, [])

    def test_first_person_action_is_rejected(self):
        text = json.dumps({"action": {"description": "tostumu yiyip kahvemi bitiriyorum",
                                      "duration_minutes": 10, "location": {}},
                           "social": {}}, ensure_ascii=False)
        self.assertTrue(cs.parse_step_response(text, KLAUS, [], {}, {}).parse_errors)
        ok = text.replace("bitiriyorum", "bitiriyor")
        self.assertEqual(cs.parse_step_response(ok, KLAUS, [], {}, {}).parse_errors, [])

    def test_fallback_schedule_is_turkish_and_keeps_goals(self):
        p = make_persona(KLAUS)
        p.a_mem = mock.Mock()
        p.unified_client = N(plan_day=mock.AsyncMock(return_value=cs.DayPlanResponse(
            daily_goals=["Dr. Weber'e gitmek"], parse_errors=["bad"])))
        asyncio.run(p._handle_new_day("First day"))
        self.assertEqual(p.scratch.daily_req, ["Dr. Weber'e gitmek"])
        labels = " ".join(a for a, _ in p.scratch.f_daily_schedule)
        self.assertFalse(cs.TEMPLATE_RE.search(labels), labels)

    def test_goals_come_back_in_the_morning(self):
        p = make_persona(KLAUS)
        p.scratch.daily_req = ["Dr. Weber'in ofis saatine gitmek"]
        p.scratch.act_description = "makale yazıyor"
        p.scratch.act_start_time = datetime.datetime(2023, 2, 13, 9, 50)
        p.scratch.curr_time = datetime.datetime(2023, 2, 13, 9, 55)
        self.assertFalse(emotions.new_urges(p))
        p.scratch.curr_time = datetime.datetime(2023, 2, 13, 10, 5)
        self.assertTrue(emotions.new_urges(p))
        self.assertTrue(any("Dr. Weber" in u for u in emotions.urge_lines(p)))


class DriveUrgeTest(FreshMinds):
    """Review #2: a drive line is felt when it fires, not repeated in every prompt."""

    def awake(self):
        p = make_persona(KLAUS)
        p.scratch.curr_time = datetime.datetime(2023, 2, 13, 11)
        p.scratch.act_description = "kitap okuyor"
        p.scratch.act_start_time = p.scratch.curr_time - datetime.timedelta(minutes=20)
        return p

    def test_mildly_alone_is_not_lonely(self):
        p = self.awake()
        emotions.mind(p).state.drives["social"] = 0.25
        self.assertFalse(emotions.new_urges(p))
        self.assertEqual(emotions.urge_lines(p), [])

    def test_lonely_line_fades_after_it_fired(self):
        p = self.awake()
        emotions.mind(p).state.drives["social"] = 0.5
        self.assertTrue(emotions.new_urges(p))
        self.assertTrue(any("company" in u for u in emotions.urge_lines(p)))
        p.scratch.curr_time += datetime.timedelta(minutes=emotions.URGE_SHOWN_MIN + 5)
        emotions.mind(p).state.drives["social"] = 0.5
        emotions.new_urges(p)
        self.assertFalse(any("company" in u for u in emotions.urge_lines(p)))

    def test_private_limbic_api_change_does_not_crash_a_step(self):
        p = self.awake()
        with mock.patch("limbic.intents._new_intent", side_effect=TypeError("changed")):
            emotions.unanswered(p, MARIA, "Gelir misin?")


class FeelingsTest(FreshMinds):
    """#7 + review #5: body states are not feelings; no duplicates; compaction lists what was done."""

    def prompt(self):
        with mock.patch.object(cs, "_get_recent_memories", return_value=""):
            return cs.build_initial_prompt(make_persona(KLAUS))

    def test_body_is_not_a_feeling_and_nothing_is_forced(self):
        text = self.prompt()
        feel = text.split("=== FEELINGS ===")[1].split("=== CONTINUING")[0]
        self.assertIn("not feelings", feel)
        self.assertNotIn("at least one feeling", feel)
        cont = text.split("=== CONTINUING YOUR CURRENT ACTIVITY ===")[1].split("Required")[0]
        self.assertNotIn("summary", cont)

    def test_same_feeling_within_an_hour_is_fed_once(self):
        p = make_persona(KLAUS)
        item = {"event": "kindness", "summary": "Maria kahvemi getirdi, içim ısındı",
                "valence": 0.6, "intensity": 0.5, "relevance": 0.6, "agency": "other",
                "target": MARIA}
        m = emotions.mind(p)
        with mock.patch.object(m, "feel", wraps=m.feel) as fed:
            emotions.feel(p, [item], present={MARIA})
            p.scratch.curr_time += datetime.timedelta(minutes=11)
            emotions.feel(p, [dict(item, event="gratitude")], present={MARIA})
            self.assertEqual(fed.call_count, 1)
            p.scratch.curr_time += datetime.timedelta(minutes=61)
            emotions.feel(p, [item], present={MARIA})
            self.assertEqual(fed.call_count, 2)

    def test_compaction_summary_lists_what_was_already_said_and_done(self):
        client = cs.UnifiedPersonaClient(make_persona(KLAUS))
        sent = []

        async def send(prompt, **kw):
            sent.append(prompt)
            return "özet", {}

        client._send_prompt = send
        client._drop_session = mock.AsyncMock()
        with mock.patch.object(cs, "DEBUG_VERBOSITY", 0):
            asyncio.run(client._trigger_compaction())
        self.assertIn("already", sent[0])


class DreamLogTest(FreshMinds):
    """#8: dreams are written into the run, and yasam_olc reads only that run's dreams."""

    def setUp(self):
        super().setUp()
        self.root = tempfile.mkdtemp(prefix="tur3_")
        self.addCleanup(shutil.rmtree, self.root, True)

    def test_dream_goes_to_the_run_folder(self):
        emotions.DB_PATH = os.path.join(self.root, "limbic.db")
        p = make_persona(MARIA)
        p.scratch.curr_time = datetime.datetime(2023, 2, 13, 1, 30)
        client = cs.UnifiedPersonaClient(p)
        client._send_prompt = mock.AsyncMock(return_value=("Uçan bir kütüphanedeydim.", {}))
        with mock.patch.object(cs, "DEBUG_VERBOSITY", 0), mock.patch("builtins.print"):
            asyncio.run(client._dream())
        with open(os.path.join(self.root, "dreams.log"), encoding="utf-8") as f:
            self.assertIn("Uçan bir kütüphanedeydim.", f.read())

    def test_yasam_olc_reads_only_the_runs_own_dreams(self):
        path = os.path.join(os.path.dirname(__file__), "..", "..", "yasam_olc.py")
        spec = importlib.util.spec_from_file_location("yasam_olc_tur3", path)
        yo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(yo)
        from tests.test_yasam_olc import make_run
        run, log, matrix = make_run(self.root)
        shared = os.path.join(self.root, "shared_dreams.log")
        with open(shared, "w", encoding="utf-8") as f:
            f.write("[2023-02-13 05:00:00] Ayşe Demir: Başka bir koşunun rüyası.\n\n")
        with open(os.path.join(run, "dreams.log"), "w", encoding="utf-8") as f:
            f.write("[2023-02-13 05:00:00] Ali Kaya: Bu koşunun rüyası.\n\n")
        r = yo.Run(run, log, matrix, shared)
        texts = [text for _, _, text in r.dreams]
        self.assertIn("Bu koşunun rüyası.", texts)
        self.assertNotIn("Başka bir koşunun rüyası.", texts)


class LineKeepsTalkTest(FreshMinds):
    """Review #8: a line said now keeps everyone in the talk for LINE_KEEPS_TALK."""

    def test_listener_with_no_time_left_is_kept_in(self):
        isa = make_persona(ISA, (1, 1))
        maria = make_persona(MARIA, (2, 1))
        talking(isa, MARIA, [[MARIA, "Selam!"]], end_in_min=0)
        talking(maria, ISA, [[MARIA, "Selam!"]], end_in_min=0)
        server = server_with(isa, maria)
        with mock.patch.object(reverie.cli, "print_info"):
            server._synchronize_conversations()  # Maria's line lands this step
        self.assertEqual(len(server.active_conversations), 1)
        for p in (isa, maria):
            self.assertGreaterEqual(p.scratch.chatting_end_time, T0 + LINE_KEEPS_TALK, p.name)


if __name__ == "__main__":
    unittest.main()
