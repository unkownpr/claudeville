"""R2b: the town, money, walking-words, local-retry and diary faults the independent review
found in waves 2-3 (no Claude, network or MLX call)."""

import asyncio
import datetime
import json
import os
import unittest
from types import SimpleNamespace as N
from unittest import mock

from persona import diary, money, places
from persona.persona import town_schedule
from persona.prompt_template import claude_structure as cs
from persona.prompt_template import local_prompt as lp
from tests import test_kasaba_persona as kp
from tests import test_llm_provider as tlp
from tests.test_gunluk import MARIA
from tests.test_persona import make_persona
from tests.test_yasam_tur9b import at

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "../../.."))
BASES = os.path.join(REPO, "environment/frontend_server/storage/base")
TOWN = os.path.join(REPO, "reverie/towns/cinarli.json")
MONDAY = datetime.datetime(2026, 12, 7, 6, 0)


def shift_lists(node):
    """Every `shifts` list anywhere in the cast file."""
    if isinstance(node, dict):
        if isinstance(node.get("shifts"), list):
            yield node["shifts"]
        for value in node.values():
            yield from shift_lists(value)
    elif isinstance(node, list):
        for value in node:
            yield from shift_lists(value)


class StartDayHasShifts(kp.Town):
    """1. The bases start on a Monday: every shopkeeper's shift runs that day."""

    def test_cast_file_shifts_run_on_monday(self):
        with open(TOWN, encoding="utf-8") as f:
            lists = [s for s in shift_lists(json.load(f)) if s]
        self.assertGreater(len(lists), 10)
        for shifts in lists:
            with self.subTest(shifts=shifts[0]["at"]):
                self.assertTrue(any(0 in s["days"] for s in shifts), shifts)

    def test_both_bases_start_on_a_day_with_a_shift_for_every_worker(self):
        worked = 0
        for base in ("cinarli_n16", "cinarli_n8", "cinarli_n6"):
            with open(f"{BASES}/{base}/reverie/meta.json", encoding="utf-8") as f:
                meta = json.load(f)
            start = datetime.datetime.strptime(meta["curr_time"], "%B %d, %Y, %H:%M:%S")
            for name in meta["persona_names"]:
                with open(f"{BASES}/{base}/personas/{name}/bootstrap_memory/scratch.json",
                          encoding="utf-8") as f:
                    shifts = (json.load(f).get("job") or {}).get("shifts") or []
                if shifts:
                    worked += 1
                    with self.subTest(base=base, name=name):
                        self.assertTrue(any(start.weekday() in s["days"] for s in shifts), shifts)
        self.assertGreater(worked, 8)

    def test_monday_plan_puts_the_worker_at_the_shift_sector_in_shift_hours(self):
        checked = 0
        for name, p in self.people.items():
            p.scratch.curr_time = MONDAY
            schedule = town_schedule(p.scratch)
            texts = kp.minute_texts(schedule)
            for shift in p.scratch.job.get("shifts") or []:
                self.assertIn(0, shift["days"], (name, shift))
                h1, m1 = map(int, shift["from"].split(":"))
                h2, m2 = map(int, shift["to"].split(":"))
                for minute in range(h1 * 60 + m1, h2 * 60 + m2):
                    with self.subTest(name=name, minute=minute):
                        self.assertIn(shift["at"], texts[minute])
                checked += 1
        self.assertGreater(checked, 8)


# --- 2. staff on shift are not guests; a till bills once --------------------------------

NOON = datetime.datetime(2026, 12, 7, 12, 0)
MIN = datetime.timedelta(minutes=1)
BAKERY = "Çınarlı:Has Fırın:dükkân:tezgâh"
DATA = {"sectors": {
    "Has Fırın": {"food": True, "shop": True, "service": "counter",
                  "prices": {"meal": 40, "snack": 8, "drink": 10, "purchase": 90}},
}}
SHIFT = {"at": "Has Fırın", "from": "08:00", "to": "16:00", "days": [0, 1, 2, 3, 4, 5], "wage": 0}
OWNERS = {"Has Fırın": "Hasan"}


def person(name, act, when=NOON, address=BAKERY, **kw):
    s = N(name=name, money=500.0, money_time=when, money_last_paid=None, act_description=act,
          act_address=address, act_start_time=when, living_area="Çınarlı:Ev:oda",
          planned_path=[], on_site=True, curr_time=when, job={})
    for key, value in kw.items():
        setattr(s, key, value)
    return s


def step(s, act, minutes=1):
    s.curr_time += minutes * MIN
    s.act_description = act
    money.update(s, OWNERS)


class TillStaff(unittest.TestCase):
    def setUp(self):
        saved = (dict(money.TILLS), dict(money._pending_income), dict(money._guests),
                 places.active())
        money._pending_income.clear()
        money._guests.clear()
        places.set_active(places.Registry(DATA))
        money.set_tills({"Has Fırın": "Hasan"})

        def restore():
            money.set_tills(saved[0])
            money._pending_income.clear()
            money._pending_income.update(saved[1])
            money._guests.clear()
            money._guests.update(saved[2])
            places.set_active(saved[3])
        self.addCleanup(restore)

    def owner(self):
        return person("Hasan", "tezgâhın arkasında çalışıyor")

    def test_staff_on_shift_is_not_a_guest_and_the_serving_line_does_not_bill_them(self):
        staff = person("Yusuf", "tezgâhta çalışıyor", job={"shifts": [SHIFT]})
        step(staff, "tezgâhta çalışıyor")
        self.assertNotIn("Yusuf", money._guests.get("Has Fırın", {}))
        boss = self.owner()
        money.served(boss, "Yusuf, öğle yemeğin hazır, buyur, afiyet olsun.", "Yusuf", OWNERS)
        self.assertEqual(staff.money, 500.0)
        self.assertNotIn("Hasan", money._pending_income)

    def test_off_shift_the_same_person_is_a_guest_and_pays_as_a_customer(self):
        late = NOON.replace(hour=17)
        staff = person("Yusuf", "öğle yemeği yiyor", when=late, job={"shifts": [SHIFT]})
        step(staff, "öğle yemeği yiyor")
        self.assertIn("Yusuf", money._guests["Has Fırın"])
        money.served(self.owner(), "Yusuf, öğle yemeğin hazır, buyur, afiyet olsun.", "Yusuf",
                     OWNERS)
        step(staff, "öğle yemeği yiyor", 2)
        self.assertEqual(staff.money, 500 - 40)
        self.assertEqual(money._pending_income["Hasan"], [("Yusuf", 40, "Has Fırın")])

    def test_serving_line_at_a_till_adds_no_bill(self):
        guest = person("Mehmet", "tezgâhta bekliyor")
        step(guest, "tezgâhta bekliyor")
        self.assertIn("Mehmet", money._guests["Has Fırın"])
        money.served(self.owner(), "Mehmet, öğle yemeğin hazır, buyur, afiyet olsun.", "Mehmet",
                     OWNERS)
        self.assertEqual(guest.money, 500.0)
        self.assertNotIn("Hasan", money._pending_income)

    def test_one_meal_at_a_till_is_one_bill_with_a_serving_line(self):
        guest = person("Mehmet", "öğle yemeği yiyor")
        step(guest, "öğle yemeği yiyor")
        money.served(self.owner(), "Mehmet, öğle yemeğin hazır, buyur, afiyet olsun.", "Mehmet",
                     OWNERS)
        step(guest, "yemeğini yemeye devam ediyor", 5)
        self.assertEqual(guest.money, 500 - 40)
        self.assertEqual(sum(a for _, a, _ in money._pending_income["Hasan"]), 40)

    def test_without_tills_a_serving_line_still_bills(self):
        money.set_tills({})
        guest = person("Mehmet", "tezgâhta bekliyor", address="Çınarlı:Has Fırın:salon:masa")
        step(guest, "tezgâhta bekliyor")
        money.served(self.owner(), "Mehmet, öğle yemeğin hazır, buyur, afiyet olsun.", "Mehmet",
                     OWNERS)
        self.assertEqual(guest.money, 500 - money.MEAL_PRICE)


# --- 3. goods are not walking destinations ------------------------------------------------

class WalkingWords(kp.Town):
    def says(self, who, text, address="Çınarlı:Şen Bakkal:bakkal dükkânı"):
        p = self.people[who]
        s = p.scratch
        s.curr_tile = sorted(self.maze.address_tiles[address])[0]
        s.curr_time = kp.WEDNESDAY.replace(hour=15)
        return p._said_destination(text, address, self.maze)

    def test_goods_word_does_not_pick_the_walk_target(self):
        home = self.people["Recep Şen"].scratch.living_area
        self.assertEqual(self.says("Recep Şen", "Elinde ekmekle evine yürüyor"), home)
        got = self.says("Recep Şen", "Marketten aldığı poşetle evine yürüyor",
                        "Çınarlı:Has Fırın:fırın salonu"
                        if "Çınarlı:Has Fırın:fırın salonu" in self.maze.address_tiles
                        else next(a for a in self.maze.address_tiles
                                  if a.startswith("Çınarlı:Has Fırın:")))
        self.assertEqual(got, home)

    def test_named_place_still_is_the_target(self):
        got = self.says("Recep Şen", "Has Fırın'a gidiyor")
        self.assertEqual(got.split(":")[1], "Has Fırın")
        got = self.says("Recep Şen", "fırına gidiyor")
        self.assertEqual(got.split(":")[1], "Has Fırın")
        got = self.says("Recep Şen", "kıraathaneye yürüyor")
        self.assertEqual(got.split(":")[1], "Çınaraltı Kıraathane")


# --- 4. a longer local answer is built with its own limit --------------------------------

class CutAnswerRetry(tlp.ProviderBase):
    def test_length_retry_rebuilds_the_messages_for_the_doubled_limit(self):
        fake = self.http(tlp.completion('{"continuing"', finish="length"),
                         tlp.completion(tlp.STEP_JSON))
        built = mock.Mock(wraps=lp.build_messages)
        with mock.patch.object(lp, "build_messages", built):
            self.step()
        self.assertEqual(fake.call_count, 2)
        self.assertEqual([c.args[4] for c in built.call_args_list], [480, 960])
        self.assertEqual(self.body(fake, 1)["max_tokens"], 960)
        self.assertEqual(self.body(fake, 1)["messages"],
                         lp.build_messages(self.persona, "step", "STEP-PROMPT", 16384, 960))

    def test_no_room_for_the_doubled_limit_makes_no_second_call(self):
        fixed = (len(lp.system_message("step")) + len(lp.identity_block(self.persona))
                 + len("STEP-PROMPT") + 2)
        ctx = int((fixed + 10) / lp.CHARS_PER_TOKEN) + 480 + lp.WINDOW_MARGIN_TOKENS + 1
        self.assertIsNotNone(lp.build_messages(self.persona, "step", "STEP-PROMPT", ctx, 480))
        self.assertIsNone(lp.build_messages(self.persona, "step", "STEP-PROMPT", ctx, 960))
        fake = self.http(tlp.completion('{"continuing"', finish="length"))
        with mock.patch.object(cs, "LLM_CTX", ctx):
            text, usage = asyncio.run(self.client._send_prompt("STEP-PROMPT", kind="step"))
        self.assertEqual(fake.call_count, 1)
        self.assertEqual(text, '{"continuing"')
        self.assertEqual(usage, {"in_tokens": 11, "out_tokens": 7})


# --- 5. the town's news reaches the diary prompt ----------------------------------------

class DiaryNews(unittest.TestCase):
    def prompt(self, news):
        p = make_persona(MARIA, (15, 1))
        p.scratch.curr_time = at(22, 0)
        p.scratch.town_news = news
        return diary.build_diary_prompt(p)

    def test_news_lines_are_in_the_prompt(self):
        prompt = self.prompt(["Fırında ekmek bitti", "Meydanda pazar kuruldu", "üçüncü haber"])
        self.assertIn("Kasabada bugün", prompt)
        self.assertIn("Fırında ekmek bitti", prompt)
        self.assertIn("Meydanda pazar kuruldu", prompt)
        self.assertNotIn("üçüncü haber", prompt)

    def test_no_news_leaves_the_prompt_as_it_was(self):
        self.assertNotIn("Kasabada bugün", self.prompt([]))
        self.assertEqual(self.prompt([]), self.prompt(None))


class ProbeWarmUpBudgetTest(unittest.TestCase):
    def test_warm_up_has_room_for_a_whole_step_object(self):
        # 64 tokens cut the schema's object short on the real server: /start answered 503
        from persona.prompt_template import claude_structure as cs
        from persona.prompt_template import llm_openai
        self.assertGreaterEqual(llm_openai.WARM_MAX_TOKENS, cs.MAX_TOKENS["step"])


    def test_a_local_call_gets_the_long_timeout(self):
        # 120 s cut half of 16 parallel day plans on the real server
        from persona.prompt_template import claude_structure as cs
        self.assertGreaterEqual(cs.LLM_LOCAL_TIMEOUT, 300)
        self.assertIn("timeout = max(timeout, LLM_LOCAL_TIMEOUT)",
                      __import__("inspect").getsource(cs.UnifiedPersonaClient._call_openai))


if __name__ == "__main__":
    unittest.main()
