"""WP19: prompts name the real town and trades, the parser takes Turkish sector spellings,
Claude's fresh session remembers yesterday's diary. No real model call."""

import hashlib
import json
import unittest
from unittest import mock

from persona import places
from persona.prompt_template import claude_structure as cs
from tests.test_emotions_money_needs import FreshMinds
from tests.test_persona import make_persona

DATA = {
    "town": "Çınarlı",
    "sectors": {
        "Has Fırın": {"food": True, "service": "counter", "aliases": ["fırın", "ekmek", "kahve"]},
        "Çınaraltı Kıraathane": {"food": True, "service": "counter",
                                 "aliases": ["kıraathane", "çay ocağı", "kahve"]},
        "Arasta": {"aliases": ["meydan", "park"]},
    },
}
SECTORS = list(DATA["sectors"])
ARENAS = {s: ["ana oda"] for s in SECTORS}
BAKER = {"title": "fırıncı", "owns": ["Has Fırın"],
         "shifts": [{"at": "Has Fırın", "from": "05:30", "to": "12:30", "days": [1, 2, 3, 4, 5, 6],
                     "wage": 0}],
         "daily_income": 100, "rent_per_day": 60}
LOCS = {"Has Fırın": {"ana oda": ["tezgâh"]}}
# sha256 of the prompts of the unmodified code (registry off, fixed resident); the step's moved
# once on purpose: its TIME line is Turkish (W8c madde 12); the init ones once: far people can be
# phoned (CONVERSATIONS, 2026-12-08)
BASELINE = {
    "step": "35fcabab2c7c0dad0f3330d995e8852de10b8fba32d5546ac45320e6cd6c412c",
    "plan": "d26420ba63e754a6670281dd667aa666a33c3f92ae171bd9f1d7954898ecfde3",
    "init": "a663b3d0acad5757bdd73c6417332df86f370a5c548de89eaf0b79ea293883d4",
    "init_compact": "4963d3cdcf69d4a93aacef728f8a3e4104acd6a9a734999861518b3d0d0bd4fe",
}


def baker(diary=None):
    p = make_persona("Hasan Yılmaz")
    s = p.scratch
    s.age, s.innate, s.learned = 54, "sabırlı", "fırıncı"
    s.lifestyle, s.living_area, s.currently = "erken kalkar", "Yılmazların evi", "hamur yoğuruyor"
    s.act_address = "Çınarlı:Has Fırın:ana oda:tezgâh"
    if diary is not None:
        s.diary_yesterday = diary
    return p


def prompts(p):
    with mock.patch.object(cs, "_get_recent_memories", return_value=""):
        return {
            "step": cs.build_step_prompt(p, [], [], LOCS),
            "plan": cs.build_day_planning_prompt(p, "Monday, February 13, 2023"),
            "init": cs.build_initial_prompt(p),
            "init_compact": cs.build_initial_prompt(p, "Bugün güzel geçti."),
        }


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Base(FreshMinds):
    def setUp(self):
        super().setUp()
        cs.llm_reset()
        self.addCleanup(places.set_active, None)
        self.addCleanup(cs._persona_usage.clear)


class TownAndTradeTest(Base):
    def test_registry_off_is_byte_for_byte_the_old_prompt(self):
        places.set_active(None)
        got = {k: digest(v) for k, v in prompts(baker()).items()}
        self.assertEqual(got, BASELINE)

    def test_town_trade_and_shift_are_named_in_step_plan_and_init(self):
        places.set_active(places.Registry(DATA))
        p = baker()
        p.scratch.job = BAKER
        for kind, text in prompts(p).items():
            self.assertIn("Çınarlı", text, kind)
            self.assertIn("fırıncı", text, kind)
            self.assertIn("Has Fırın 05:30-12:30", text, kind)
            self.assertNotIn("Smallville", text, kind)

    def test_step_and_init_say_copy_names_exactly_without_a_ban(self):
        places.set_active(places.Registry(DATA))
        p = baker()
        p.scratch.job = BAKER
        out = prompts(p)
        for kind in ("step", "init"):
            self.assertIn("aynen kopyala", out[kind], kind)
            self.assertIn("uydurma", out[kind], kind)
        # a prohibition on going somewhere locked residents into three venues
        for text in out.values():
            self.assertNotRegex(text, r"(?i)\bgitme(yin|)\b|\bkesinlikle\b.*\bgit")

    def test_tight_step_still_carries_the_copy_rule(self):
        places.set_active(places.Registry(DATA))
        p = baker()
        cs._persona_usage[p.name] = {"context_tokens": 10 ** 9}
        self.assertIn("aynen kopyala", cs.build_step_prompt(p, [], [], LOCS))


class SectorSpellingTest(Base):
    def parse(self, sector, current="Arasta"):
        text = json.dumps({"continuing": False, "action": {
            "description": "ekmek alıyor", "duration_minutes": 10,
            "location": {"sector": sector, "arena": "ana oda", "object": ""}}})
        return cs.parse_step_response(text, "Hasan Yılmaz", SECTORS, ARENAS, {},
                                      current_sector=current)

    def test_turkish_spellings_resolve_and_are_counted(self):
        places.set_active(places.Registry(DATA))
        for spoken, want in (("has firin", "Has Fırın"), ("HAS FIRIN", "Has Fırın"),
                             ("Cinaralti Kiraathane", "Çınaraltı Kıraathane"),
                             ("meydan", "Arasta"), ("çay ocağı", "Çınaraltı Kıraathane")):
            cs.llm_reset()
            r = self.parse(spoken, current="Has Fırın" if want != "Has Fırın" else "Arasta")
            self.assertEqual(r.action.sector, want, spoken)
            self.assertEqual(r.parse_errors, [], spoken)
            self.assertEqual(cs.parse_coercions["sector_spelling"], 1, spoken)
            self.assertNotIn("sector_unknown", r.coercions, spoken)

    def test_exact_name_is_untouched_and_not_counted(self):
        places.set_active(places.Registry(DATA))
        r = self.parse("Has Fırın")
        self.assertEqual((r.action.sector, r.coercions), ("Has Fırın", []))

    def test_spelling_that_fits_two_sectors_stays_where_the_resident_is(self):
        places.set_active(places.Registry(DATA))
        r = self.parse("KAHVE", current="Arasta")  # alias of two sectors
        self.assertEqual(r.action.sector, "Arasta")
        self.assertIn("sector_unknown", r.coercions)
        self.assertEqual(cs.parse_coercions["sector_spelling"], 0)

    def test_registry_off_behaves_as_before(self):
        places.set_active(None)
        r = self.parse("has firin")
        self.assertEqual(r.action.sector, "Arasta")
        self.assertIn("sector_unknown", r.coercions)


class YesterdayDiaryTest(Base):
    def test_fresh_session_memory_gets_one_diary_section(self):
        text = prompts(baker("Dün fırında hamur taştı, çok yoruldum."))["init"]
        self.assertEqual(text.count("Dünkü günlüğün"), 1)
        self.assertIn("Dün fırında hamur taştı, çok yoruldum.", text)

    def test_diary_is_cut_to_400_chars(self):
        text = prompts(baker("a" * 900))["init"]
        self.assertIn("a" * 400, text)
        self.assertNotIn("a" * 401, text)

    def test_empty_diary_changes_nothing(self):
        places.set_active(None)
        plain = prompts(baker())["init"]
        self.assertEqual(prompts(baker(""))["init"], plain)
        self.assertNotIn("Dünkü günlüğün", plain)

    def test_after_a_compaction_the_summary_is_the_memory(self):
        self.assertNotIn("Dünkü günlüğün", prompts(baker("dün güzeldi"))["init_compact"])


if __name__ == "__main__":
    unittest.main()
