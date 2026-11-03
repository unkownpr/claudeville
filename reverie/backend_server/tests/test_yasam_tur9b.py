"""Regression tests for the run-9 aliveness review (hakem-kosu9, round B9b): going out
and shared evenings, positive-feeling dedupe and limbic labels, promises and
invitations, the date, and dreams that follow the day. No real Claude calls."""

import asyncio
import datetime
import os
import shutil
import tempfile
from types import SimpleNamespace as N
from unittest import mock

from persona import emotions
from persona.prompt_template import claude_structure as cs
from tests.test_emotions_money_needs import FreshMinds
from tests.test_persona import T0, make_persona
from tests.test_yasam_tur2 import talking
from tests.test_yasam_tur5 import item
from tests.test_yasam_tur7 import cafe_owner

ISA, MARIA, KLAUS = "Isabella Rodriguez", "Maria Lopez", "Klaus Mueller"
MIN = datetime.timedelta(minutes=1)

VILLE = {"the Ville": {
    "Hobbs Cafe": {"cafe": ["counter"], "cafe bathroom": ["toilet"]},
    "The Rose and Crown Pub": {"pub": ["bar"]},
    "Harvey Oak Supply Store": {"supply store": ["shelf"]},
    "The Willows Market and Pharmacy": {"store": ["shelf"]},
    "Johnson Park": {"park": ["bench"]},
    "Ryan Park's apartment": {"main room": ["bed"]},
}}


def at(hour, minute=0):
    return T0.replace(hour=hour, minute=minute)


class Fresh(FreshMinds):
    def setUp(self):
        super().setUp()
        town = getattr(cs, "_town", {})  # who has had a step prompt (evening plans)
        saved = dict(town)
        town.clear()
        self.addCleanup(lambda: (town.clear(), town.update(saved)))


# --------------------------------------------------------------------------- 1. going out

def owner_with_list():
    p = cafe_owner()
    p.s_mem = N(tree=VILLE)
    p.scratch.daily_req = ["Parti için malzeme listesi çıkarmak: kırmızı kalp süsleri, balonlar"]
    return p


class GoingOutTest(Fresh):
    """#1: an empty cafe suggests a real errand from the list and a walk, not "stay in"."""

    def test_empty_cafe_names_a_shop_for_the_list(self):
        text = cs.build_step_prompt(owner_with_list(), [], [], {})
        errand = next((x for x in text.splitlines() if "Harvey Oak Supply Store" in x), "")
        self.assertIn("balon", errand)
        self.assertIn("The Willows Market and Pharmacy", errand)
        self.assertIn("Johnson Park", text)
        self.assertNotIn("Ryan Park's apartment", errand)
        self.assertNotIn("a pub, the street", text)  # going out is not forbidden any more
        self.assertIn("made-up", text)  # inventing customers still is

    def test_no_errand_once_bought_today(self):
        p = owner_with_list()
        p.scratch.purchases = [(at(7, 30), "Harvey Oak Supply Store", "balon ve süs alıyor")]
        self.assertNotIn("Listende", cs.build_step_prompt(p, [], [], {}))


# --------------------------------------------------------------------------- 2. evenings

def planned(name, evening):
    """A persona whose day ends with `evening` [(activity, minutes)] from 17:00."""
    p = make_persona(name)
    p.scratch.f_daily_schedule = [["uyuyor", 420], ["kendi işleri", 600]] + [
        list(x) for x in evening] + [["uyuyor", 1440 - 1020 - sum(m for _, m in evening)]]
    return p


class SharedEveningTest(Fresh):
    """#2: after 17:00 each persona sees the others' evening plans once; a live talk
    pushes the next plan slot back 15 minutes."""

    def test_others_evening_is_shown_once_after_five(self):
        klaus = planned(KLAUS, [("kütüphanede yazıyor", 120),
                                ("yurdun ortak salonunda kitap okuyor", 120)])
        maria = planned(MARIA, [("yayın yapıyor", 240)])
        klaus.scratch.curr_time = maria.scratch.curr_time = at(16)
        cs.build_step_prompt(klaus, [], [], {})
        self.assertNotIn("Bu akşam Klaus", cs.build_step_prompt(maria, [], [], {}))
        maria.scratch.curr_time = at(17, 10)
        text = cs.build_step_prompt(maria, [], [], {})
        self.assertIn("Bu akşam Klaus: 19:00–21:00 yurdun ortak salonunda kitap okuyor", text)
        self.assertIn("katılabilirsin", text)
        maria.scratch.curr_time = at(17, 11)
        self.assertNotIn("Bu akşam Klaus", cs.build_step_prompt(maria, [], [], {}))

    def test_live_talk_pushes_the_next_slot_back(self):
        maria = planned(MARIA, [("kafede yemek yiyor", 120), ("yayına hazırlanıyor", 60),
                                ("yayın yapıyor", 120)])
        maria.scratch.curr_time = at(18, 56)
        self.assertIn("- 19:00-20:00 yayına hazırlanıyor", cs.build_step_prompt(maria, [], [], {}))
        talking(maria, KLAUS, [[KLAUS, "Kitap sayılır."]])
        text = cs.build_step_prompt(maria, [], [], {})
        self.assertIn("- 17:00-19:15 kafede yemek yiyor", text)
        self.assertIn("- 19:15-20:00 yayına hazırlanıyor", text)
        maria.scratch.curr_time = at(19, 12)  # still talking: once per slot
        self.assertIn("- 19:15-20:00 yayına hazırlanıyor", cs.build_step_prompt(maria, [], [], {}))
        self.assertEqual(sum(m for _, m in maria.scratch.f_daily_schedule), 1440)


# --------------------------------------------------------------------------- 3. feelings

class PositiveFamilyTest(Fresh):
    """#3: "a customer came" four times is one feeling; doubt/encounter/pleasure reach limbic."""

    def fed(self, p, day):
        m = emotions.mind(p)
        with mock.patch.object(m, "feel", wraps=m.feel) as feel:
            for when, event, target, summary in day:
                p.scratch.curr_time = when
                emotions.feel(p, [item(event=event, summary=summary, target=target,
                                       valence=0.4)], present={target})
        return [c.args[0]["summary"] for c in feel.call_args_list]

    def test_the_same_good_news_twice_is_one_feeling(self):
        p = make_persona(ISA)
        felt = self.fed(p, [
            (at(17, 3), "pleasure", MARIA, "Maria kafeye geri geldi, içimi rahatlattı"),
            (at(17, 30), "sevinç", MARIA, "Maria yine geldi, sevindim"),
            (at(17, 58), "relief", MARIA, "Boş kafede Maria'nın geldiğini görmek içimi "
                                          "rahatlattı"),
            (at(18, 10), "relief", KLAUS, "Klaus kafeye geldi, rahatladım"),
            (at(21, 30), "relief", MARIA, "Maria akşam yine geldi, rahatladım")])
        self.assertEqual(felt, ["Maria kafeye geri geldi, içimi rahatlattı",
                                "Klaus kafeye geldi, rahatladım",
                                "Maria akşam yine geldi, rahatladım"])

    def test_a_growing_crush_is_not_flattened(self):
        p = make_persona(MARIA)
        day = [(at(11, 0), "joy", KLAUS, "Klaus esprime güldü, sevindim"),
               (at(11, 20), "warmth", KLAUS, "Klaus'la konuşmak içimi ısıttı"),
               (at(11, 40), "gurur", KLAUS, "Klaus beni övdü, gurur duydum"),
               (at(12, 0), "relief", KLAUS, "Klaus kızmadı, rahatladım")]
        self.assertEqual(self.fed(p, day), [x[3] for x in day])

    def test_unmapped_labels_now_reach_limbic(self):
        with mock.patch.object(emotions.cli, "print_warning") as warn:
            doubt = emotions._english_event({"event": "doubt"})
            self.assertEqual(emotions._english_event({"event": "encounter"})["event"], "attention")
            self.assertEqual(emotions._english_event({"event": "pleasure"})["event"], "joy")
        self.assertEqual((doubt["event"], doubt["agency"]), ("worry", "self"))
        warn.assert_not_called()

    def test_day_visitors_are_past_with_times_and_nobody_now(self):
        p = cafe_owner()
        p.scratch.curr_time = p.scratch.act_start_time = at(17, 3)
        p._seen_day = T0.date()
        p._seen_people = {MARIA: {"first": at(10, 16), "last": at(13, 5), "activity": None}}
        p.scratch.money_ledger = [(at(16, 40), f"{KLAUS} paid you 60 TL at Hobbs Cafe")]
        text = cs.build_step_prompt(p, [], [], {})
        self.assertIn("Bugün gelenler: Maria 10:16'da geldi, 13:05'te çıktı; Klaus 16:40'ta "
                      "uğradı; hepsi gitti, şu an kimse yok.", text)

    def test_visits_are_split_where_nobody_was_seen(self):
        p = cafe_owner()
        for start, end in (((10, 16), (11, 30)), ((12, 20), (13, 5))):
            p.scratch.curr_time = at(*start)
            while p.scratch.curr_time <= at(*end):
                p._note_seen([(MARIA, "kahve içiyor")])
                p.scratch.curr_time += MIN
        p.scratch.curr_time = p.scratch.act_start_time = at(17, 3)
        text = cs.build_step_prompt(p, [], [], {})
        self.assertIn("Bugün gelenler: Maria 10:16'da geldi, 11:30'da çıktı, sonra 12:20'de "
                      "geldi, 13:05'te çıktı; hepsi gitti, şu an kimse yok.", text)

    def test_at_most_four_visits_and_an_open_one_is_here_now(self):
        p = cafe_owner()
        for hour in (9, 10, 11, 12, 13):
            p.scratch.curr_time = at(hour)
            p._note_seen([(MARIA, "kahve içiyor")])
        p.scratch.curr_time = at(13)
        said = cs._day_visitors(p)
        self.assertIn("Maria 10:00'da uğradı, sonra 11:00'de uğradı, sonra 12:00'de uğradı, "
                      "sonra 13:00'te geldi, hâlâ burada", said)
        self.assertIn("şu an burada: Maria", said)
        self.assertNotIn("09:00", said)

    def test_isabellas_mood_can_dip_below_calm(self):
        p = make_persona(ISA)
        p.scratch.innate, p.scratch.learned = "sıcak", "kafe sahibi"
        p.scratch.temperament = {"positive_sensitivity": 1.3, "negative_sensitivity": 0.8,
                                 "recovery": 1.3, "social_need": 0.04, "sleep_hours": [22, 6]}
        # Her feelings.log of run 9 up to 15:48 (event, summary, valence, intensity,
        # relevance, agency, target); Klaus had left at 15:48: no contact
        day = [((8, 31), "worry", "Kafe boş ve kimse gelmedi", -0.3, 0.4, 0.6, "circumstance",
                None),
               ((9, 27), "relief", "Maria geliyor, rahatladım", 0.4, 0.4, 0.7, "circumstance",
                MARIA),
               ((10, 22), "rejection", "espresso istedi, içimi burktu", -0.2, 0.4, 0.4, "other",
                MARIA),
               ((10, 56), "joke", "kurabiye şakası", 0.4, 0.4, 0.5, "other", MARIA),
               ((12, 28), "praise", "Maria ödeme yaptı", 0.3, 0.3, 0.4, "other", MARIA),
               ((15, 3), "boredom", "Kafe boş, kimse gelmiyor", -0.3, 0.4, 0.6, "circumstance",
                None),
               ((15, 48), "worry", "Kasadaki 60 TL'yi bulamadım", -0.3, 0.3, 0.6, "self", KLAUS)]
        labels, now = {}, at(8)
        while now <= at(16, 30):  # the UI asks for the mood every step (limbic hysteresis)
            for (h, mi), event, summary, val, inten, rel, agency, target in day:
                if now - 10 * MIN < at(h, mi) <= now:
                    p.scratch.curr_time = at(h, mi)
                    emotions.feel(p, [{"event": event, "summary": summary, "valence": val,
                                       "intensity": inten, "relevance": rel, "agency": agency,
                                       "target": target}],
                                  present={MARIA} if target == MARIA else set())
            p.scratch.curr_time = now
            labels[f"{now:%H:%M}"] = emotions.mood(p)
            now += 10 * MIN
        self.assertIn("keyifsiz", labels["16:00"], labels)
        self.assertNotIn("keyifsiz", labels["13:00"], labels)


# --------------------------------------------------------------------------- 4. promises

class PromiseTruthTest(Fresh):
    """#4: "söz vermeden" is no promise; thanks or a handing line keeps one; an
    invitation to us is shown once per talk."""

    def promised(self, text, to=MARIA):
        p = make_persona(ISA)
        talking(p, to, [[to, "Kurabiyeler bitti mi?", ISA]])
        p._line(text, [to])
        return p

    def test_not_promising_is_no_promise(self):
        for text in ("Kurabiyeyi getiririm ama söz vermeden.", "Sözde ben getiririm, hep unutuyorum.",
                     "Söz vermem ama getireceğim belki de."):
            self.assertFalse(getattr(self.promised(text).scratch, "promises", None), text)

    def test_handing_it_over_in_a_line_keeps_it(self):
        p = self.promised("Sana bir kutu kurabiye ayırıp getiririm!")
        self.assertEqual(len(p.scratch.promises), 1)
        p.scratch.curr_time = T0 + 40 * MIN
        p._line("İşte kutun Maria, afiyet olsun.", [MARIA])
        self.assertTrue(p.scratch.promises[0]["done"])

    def test_thanks_for_the_thing_keeps_it(self):
        p = self.promised("Sana bir kutu kurabiye ayırıp getiririm!")
        p.scratch.curr_time = T0 + 40 * MIN
        p.scratch.chat.append([MARIA, "Kahve için teşekkürler!", ISA])
        p._hear_new_lines()
        self.assertFalse(p.scratch.promises[0]["done"])  # thanks for something else
        p.scratch.chat.append([MARIA, "Kurabiyeler için çok teşekkürler, bayıldım!", ISA])
        p._hear_new_lines()
        self.assertTrue(p.scratch.promises[0]["done"])

    def test_invited_by_is_shown_once_per_talk(self):
        maria = make_persona(MARIA)
        talking(maria, ISA, [[ISA, "Merhaba Maria"]])
        maria.scratch.chat.append([ISA, "Yarın partim var, gelir misin?", MARIA])
        maria._hear_new_lines()
        maria._line("Tamam, gelirim!", [ISA])
        maria.scratch.conversation_group_id = "g1"
        self.assertIn("seni davet etti", cs.build_step_prompt(maria, [], [], {}))
        maria.scratch.curr_time = T0 + MIN
        self.assertNotIn("seni davet etti", cs.build_step_prompt(maria, [], [], {}))
        maria.scratch.conversation_group_id = "g2"
        self.assertIn("seni davet etti", cs.build_step_prompt(maria, [], [], {}))


# --------------------------------------------------------------------------- 5. date

class DateTest(Fresh):
    """#5: "Bugün 13 Şubat Pazartesi; yarın 14 Şubat" in every step; plan dates read relative."""

    def test_step_prompt_says_today_and_tomorrow(self):
        p = make_persona(ISA)
        p.scratch.currently = ("Isabella is planning a Valentine's Day party at Hobbs Cafe on "
                               "February 14th, 2023 at 5pm.")
        text = cs.build_step_prompt(p, [], [], {})
        self.assertIn("Bugün 13 Şubat 2023 Pazartesi; yarın 14 Şubat Salı.", text)
        self.assertIn("14 Şubat = yarın", text)

    def test_relative_day(self):
        today = T0.date()
        self.assertEqual(cs.relative_day(today, today), "bugün")
        self.assertEqual(cs.relative_day(today + datetime.timedelta(days=3), today), "3 gün sonra")
        self.assertEqual(cs.relative_day(today - datetime.timedelta(days=1), today), "dün")
        self.assertEqual(cs.dates_in("16 Şubat'ta ve March 2nd", 2023),
                         [datetime.date(2023, 2, 16), datetime.date(2023, 3, 2)])

    def test_plan_prompt_has_the_date_too(self):
        p = make_persona(ISA)
        p.scratch.daily_req = ["14 Şubat partisi için süs almak"]
        text = cs.build_day_planning_prompt(p, "Monday, February 13, 2023")
        self.assertIn("Bugün 13 Şubat 2023 Pazartesi", text)
        self.assertIn("14 Şubat = yarın", text)


# --------------------------------------------------------------------------- 6. dreams

class DreamFromTheDayTest(Fresh):
    """#6: the night's dream is built from the day and told not to repeat the last one."""

    def setUp(self):
        super().setUp()
        self.root = tempfile.mkdtemp(prefix="tur9b_")
        self.addCleanup(shutil.rmtree, self.root, True)
        emotions.DB_PATH = os.path.join(self.root, "limbic.db")

    def test_dream_prompt_has_the_day_and_the_last_dream(self):
        with open(os.path.join(self.root, "dreams.log"), "w", encoding="utf-8") as f:
            f.write(f"[2023-02-13 05:00:00] {ISA}: Kahve makinesi Sofia'nın sesiyle konuşuyor.\n\n")
        p = make_persona(ISA)
        p.a_mem = N(seq_chat=[N(created=at(16, 28), object=KLAUS,
                                filling=[[KLAUS, "Galiba iki kere ödedim."]])])
        p.scratch.curr_time = at(15, 48)
        emotions.feel(p, [item("worry", "Kasadaki 60 TL'yi bulamadım", None, -0.3)])
        p.scratch.curr_time = at(22, 50)
        client = cs.UnifiedPersonaClient(p)
        client._send_prompt = mock.AsyncMock(return_value=("Kasada kurabiyeler sayıyordum.", {}))
        with mock.patch.object(cs, "DEBUG_VERBOSITY", 0), mock.patch("builtins.print"):
            asyncio.run(client._dream())
        prompt = client._send_prompt.call_args.args[0]
        self.assertIn("Galiba iki kere ödedim", prompt)
        self.assertIn("60 TL", prompt)
        self.assertIn("Sofia'nın sesiyle", prompt)
        self.assertIn("do not repeat", prompt)
        self.assertEqual(p._last_dream, "Kasada kurabiyeler sayıyordum.")
