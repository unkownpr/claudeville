"""Regression tests for run 18 (hakem-kosu18 #3, #5, #7, #8; reach-90 1, 3, 5), round B22b:
the six o'clock dinner "bu akşam altı gibi burada" + "Altıda mı? Tamam." never became an
appointment; nobody was reminded and nobody felt the no-show; the walk-up gave up one tile
short of a moving Klaus; long scenes compacted at the ceiling mid-line; "kuantum" 49 times
in a day with no brake. The sentences are the run's own. No real Claude calls."""

import json
from types import SimpleNamespace as N
from unittest import mock

from persona import money
from persona.persona import _appointment
from persona.prompt_template import claude_structure as cs
from tests.test_persona import T0
from tests.test_yasam_davranis import quiet_body
from tests.test_yasam_tur2 import talking
from tests.test_yasam_tur9a import CAFE, ISA, KLAUS, MARIA, MIN, OWNERS, Ville, owner, wallet
from tests.test_yasam_tur9b import VILLE, at
from tests.test_yasam_tur14b import LIBRARY, MARIA_ROOM, Town, client_for, resident

SECTORS = [s for world in VILLE.values() for s in world]

# Run 18, conversations.jsonl group 9d4f6178 (11:06:10-11:10:10), Maria and Klaus at a
# table in Hobbs Cafe
DINNER = [
    ("11:06:10", MARIA, "Klaus, bu akşam altı gibi burada yemeğe gelir misin? Söz veriyorum, "
                        "kuantum mekaniğinden bahsetmeden önce bir tabak yemek yiyebiliriz."),
    ("11:06:40", KLAUS, "Altıda mı? Tamam. Ama kuantum mekaniğine girmeyeceğine dair yazılı bir "
                        "söz istiyorum."),
    ("11:07:10", MARIA, "Yazılı söz mü? Tamam, bir kağıda yazıp imzalarım. Ama lütfen menüye "
                        "kuantum eklemeyelim."),
    ("11:07:40", KLAUS, "Kağıda 'kuantum yok' yazıp altına imzanı at, ben de onu cebime koyarım."),
    ("11:08:10", MARIA, "Tamam, imzalıyorum. Ama kağıdın arkasına küçük bir formül yazmama izin "
                        "ver, yoksa sözüm hükümsüz olur."),
    ("11:08:40", KLAUS, "Formül olabilir. Ama kağıdın öbür yüzüne de benim makalemi yazacağım, o "
                        "da bağlayıcı olsun."),
    ("11:09:10", MARIA, "Anlaştık. Ama makaleni okumadan imzalamam, en azından yerçekimi kısmını "
                        "kontrol etmem lazım."),
    ("11:09:40", KLAUS, "Yerçekimi kısmı zaten en kolayı. Geri kalanını okurken üzülme."),
    ("11:10:10", MARIA, "Üzülmemeye söz veremem. Ama senin fizik yorumlarına gülmek de bu "
                        "akşamın planına dahil."),
]


def hm(text):
    h, m, s = (int(x) for x in text.split(":"))
    return T0.replace(hour=h, minute=m, second=s)


def dinner(lines=DINNER):
    """Maria and Klaus at a Hobbs Cafe table say the run's lines to each other."""
    maria = resident(MARIA, CAFE, hm(lines[0][0]))
    klaus = resident(KLAUS, CAFE, hm(lines[0][0]))
    talking(maria, KLAUS, [])
    talking(klaus, MARIA, [])
    people = {MARIA: maria, KLAUS: klaus}
    for when, speaker, text in lines:
        other = KLAUS if speaker == MARIA else MARIA
        for p in people.values():
            p.scratch.curr_time = hm(when)
        people[speaker]._line(text, [other])
        people[other]._hear_social([[speaker, text, other]])
    for p in people.values():
        p.scratch.chatting_with, p.scratch.chat = None, []
    return maria, klaus


def booked(p):
    return [(a["with"], a["at"], a["place"]) for a in getattr(p.scratch, "appointments", None)
            or []]


# --------------------------------------------------------------------------- 1. the dinner

class InvitationHourFormsTest(Town):
    """#3: "N gibi|civarı|sularında" is an hour; "burada" is where the speaker is."""

    def test_the_runs_invitation(self):
        self.assertEqual(_appointment(DINNER[0][2], hm("11:06:10"), SECTORS, here="Hobbs Cafe"),
                         (at(18, 0), "Hobbs Cafe"))

    def test_approximate_hours(self):
        for text, now, want in (
                ("Beş civarı kafede buluşalım mı?", at(11, 0), (at(17, 0), "kafe")),
                ("Yedi sularında parkta görüşürüz.", at(15, 0), (at(19, 0), "park")),
                ("Saat 6 gibi burada olur musun?", at(12, 0), (at(18, 0), "Hobbs Cafe")),
                ("Sekiz civarında buraya gelir misin?", at(16, 0), (at(20, 0), "Hobbs Cafe")),
                ("Bu akşam burda altı gibi buluşalım mı?", at(5, 0), (at(18, 0), "Hobbs Cafe"))):
            self.assertEqual(_appointment(text, now, SECTORS, here="Hobbs Cafe"), want, text)

    def test_here_without_a_known_place_is_nothing(self):
        self.assertIsNone(_appointment(DINNER[0][2], hm("11:06:10"), SECTORS))

    def test_no_new_false_hours(self):
        for text in ("Beş gibi bir sayı söyledin, burada kimse inanmaz.",
                     "Burada bir gibi duruyor ama on gibi de olabilir.",
                     "Masanın altı gibi bir yerde, burada bir yerde olmalı."):
            self.assertIsNone(_appointment(text, at(11, 0), SECTORS, here="Hobbs Cafe"), text)


class DinnerIsAnAppointmentTest(Town):
    """#3, reach-90 1: the 11:06 invitation and Klaus's hour-only yes: 18:00 at Hobbs Cafe on
    both sides, once."""

    def test_both_sides(self):
        maria, klaus = dinner()
        self.assertEqual(booked(maria), [(KLAUS, at(18, 0), "Hobbs Cafe")])
        self.assertEqual(booked(klaus), [(MARIA, at(18, 0), "Hobbs Cafe")])

    def test_an_hour_in_the_reply_takes_the_invitations_place(self):
        lines = [DINNER[0], ("11:06:40", KLAUS, "Yedi gibi olur, tamam.")]
        maria, klaus = dinner(lines)
        self.assertEqual(booked(maria), [(KLAUS, at(19, 0), "Hobbs Cafe")])
        self.assertEqual(booked(klaus), [(MARIA, at(19, 0), "Hobbs Cafe")])


# --------------------------------------------------------------------------- 2. the hour

def skip(p):
    """One step's skip decision, sitting where the action is (no walk to resume)."""
    with quiet_body(), mock.patch.object(type(p), "_should_resume_walking", return_value=False):
        return p._should_skip_llm_call(False, [], [], None, {p.name: p})


def doing(p, when, act, address, minutes=180):
    s = p.scratch
    s.curr_time, s.act_start_time, s.act_duration = when, when, minutes
    s.act_description, s.act_address = act, address
    s.planned_path, s.act_path_set = [], False
    p._in_room, p._in_building, p._in_sight = [], [], []


class ReminderAndNoShowTest(Town):
    """Reach-90 1: at the hour both are asked once; past APPOINTMENT_LATE the one who came
    feels the no-show, the one who did not knows it, once each."""

    def setUp(self):
        super().setUp()
        self.maria, self.klaus = dinner()
        doing(self.klaus, at(17, 9), "kütüphanede makalesini yazıyor", LIBRARY)
        doing(self.maria, at(17, 0), "masada ödevini yapıyor", CAFE)

    def test_both_are_woken_once_at_the_hour(self):
        for p in (self.maria, self.klaus):
            p.scratch.curr_time = at(17, 29)
            self.assertIsNotNone(skip(p), p.name)
            p.scratch.curr_time = at(17, 30)
            self.assertIsNone(skip(p), p.name)
            # Maria sits at the place already: "Klaus burada değil"
            self.assertRegex(cs.build_step_prompt(p, [], [], {}),
                             r"Randevun var: saat 18:00, Hobbs Cafe, Maria ile"
                             if p is self.klaus else r"Klaus burada değil \(randevu 18:00\)")
            p.scratch.curr_time = at(17, 31)
            self.assertIsNotNone(skip(p), p.name)

    def no_show(self):
        m, k = self.maria, self.klaus
        doing(m, at(17, 37), "Klaus'un dönüp dönmeyeceğine bakıyor", CAFE, 15)
        for minute in (37, 45, 52):
            m.scratch.curr_time = k.scratch.curr_time = at(17, minute)
            skip(m)
            skip(k)
        doing(m, at(17, 53), "odasında kitap okuyor", MARIA_ROOM)
        for p in (m, k):
            p.scratch.curr_time = at(18, 44)
            skip(p)
            self.assertIsNone(getattr(p, "_moment", None), p.name)  # not yet late

    def test_the_one_who_came_feels_it_once(self):
        self.no_show()
        m = self.maria
        m.scratch.curr_time = at(18, 46)
        self.assertIsNone(skip(m))
        self.assertIn("Klaus", m._moment[1])
        self.assertIn("gelmedi", m._moment[1])
        text = cs.build_step_prompt(m, [], [], {})
        self.assertIn("Klaus saat 18:00 Hobbs Cafe'de randevunuza gelmedi", text)
        self.assertIn("gelmedi) ve nasıl hissettirdiğini", text)
        m.scratch.curr_time = at(18, 47)
        self.assertIsNotNone(skip(m))
        self.assertNotIn("randevunuza gelmedi", cs.build_step_prompt(m, [], [], {}))

    def test_the_one_who_did_not_come_knows_it_once(self):
        self.no_show()
        k = self.klaus
        k.scratch.curr_time = at(18, 46)
        self.assertIsNone(skip(k))
        self.assertIn("Maria", k._moment[1])
        self.assertIn("gitmedin", k._moment[1])
        text = cs.build_step_prompt(k, [], [], {})
        self.assertIn("Saat 18:00 Hobbs Cafe'de Maria ile randevun vardı; gitmedin.", text)
        k.scratch.curr_time = at(18, 47)
        self.assertIsNotNone(skip(k))

    def test_met_is_no_no_show(self):
        m, k = self.maria, self.klaus
        doing(k, at(17, 55), "Maria'nın masasına oturuyor", CAFE, 60)
        m.scratch.curr_time = k.scratch.curr_time = at(17, 56)
        m._in_room, k._in_room = [KLAUS], [MARIA]
        skip(m)
        skip(k)
        for p in (m, k):
            p._in_room = []
            p.scratch.curr_time = at(18, 46)
            skip(p)
            self.assertIsNone(getattr(p, "_moment", None), p.name)

    def test_asleep_is_not_woken(self):
        k = self.klaus
        doing(k, at(17, 20), "uyuyor", "the Ville:Dorm for Oak Hill College:Klaus Mueller's "
                                         "room:bed", 600)
        k.scratch.curr_time = at(17, 30)
        self.assertIsNotNone(skip(k))


# --------------------------------------------------------------------------- 3. the walk-up

WALKING = ("is", "walking")


class MovingTargetWalkUpTest(Town):
    """#5: run 18, 21:01 Maria walked up to Klaus passing in the corridor; one re-path, then
    she gave up a tile short. A target still walking is followed up to APPROACH_REPATHS."""

    def setUp(self):
        super().setUp()
        self.maze = Ville()
        self.maria = resident(MARIA, CAFE, at(21, 1), tile=(10, 1))
        self.klaus = resident(KLAUS, CAFE, at(21, 1), tile=(12, 1))
        self.people = {MARIA: self.maria, KLAUS: self.klaus}
        self.maria._approaching = KLAUS
        self.maria.scratch.planned_path = []

    def klaus_walks_to(self, tile, still_walking=True):
        self.klaus.scratch.curr_tile = tile
        self.klaus.scratch.planned_path = [(tile[0] + 1, tile[1])] if still_walking else []
        self.maria.scratch.planned_path = []  # she got to where he was

    def over(self, distance=2):
        return self.maria._approach_is_over(self.people, [(KLAUS, WALKING, distance)], self.maze)

    def test_follows_a_walking_target(self):
        self.klaus_walks_to((12, 1))
        self.assertFalse(self.over())
        self.maria.scratch.curr_tile = (11, 1)
        self.klaus_walks_to((14, 1))
        self.assertFalse(self.over(), "he is still walking: follow again")
        self.maria.scratch.curr_tile = (13, 1)
        self.klaus_walks_to((16, 1), still_walking=False)
        self.assertFalse(self.over())
        self.maria.scratch.curr_tile = (15, 1)
        self.maria.scratch.planned_path = []
        self.assertTrue(self.over(1))
        self.assertIn("they can hear you now", self.maria._arrival_context)

    def test_gives_up_after_the_last_repath(self):
        x = 12
        results = []
        for _ in range(6):
            self.klaus_walks_to((x, 1))
            results.append(self.over())
            x = 12 if x == 13 else 13
            if results[-1]:
                break
        self.assertEqual(results.count(False), 3)
        self.assertTrue(results[-1])
        self.assertIn("not within earshot", self.maria._arrival_context)


# --------------------------------------------------------------------------- 4. compaction

QUIET = json.dumps({"continuing": True, "social": None})
SPEAKS = json.dumps({"continuing": True, "social": {
    "wants_to_talk": True, "target": MARIA, "conversation_line": "Formül olabilir."}})


class QuietBeatCompactionTest(Town):
    """#7, reach-90 5: in a live scene over SCENE_QUIET_COMPACTION_TOKENS the first quiet
    step (talk over, no line said or heard, no guest unserved, no arrival or goodbye)
    compacts.

    inceleme-b22 #1: scene() was a talk still going (chatting_with set, a line a minute
    ago), and compacting there is the bug: a step without a line inside a talk is
    between two lines. The quiet beat is the talk ended, the partners still in the room
    (tests.test_yasam_tur23a covers the mid-talk steps)."""

    # hakem-kosu20 #6: the quiet beat is COMPACTION_QUIET (5 min) after the line, not 1 min
    def scene(self, last_line=5 * MIN):
        now = at(16, 41)
        klaus = resident(KLAUS, CAFE, now)
        resident(MARIA, CAFE, now)
        line = [MARIA, "Benim ilk tepsimi de unutma Isabel.", ISA]
        talking(klaus, MARIA, [line])
        klaus.scratch.chatting_with, klaus.scratch.chat = None, []  # the talk ended
        klaus.a_mem = N(seq_chat=[N(created=now - (last_line or MIN), object=MARIA,
                                    filling=[line])])
        klaus._in_room = klaus._in_sight = [MARIA, ISA]
        klaus._together_since = {MARIA: now - 40 * MIN, ISA: now - 40 * MIN}
        klaus._last_line_at = now - last_line if last_line is not None else None
        client, patcher = client_for(klaus)
        self.addCleanup(patcher.stop)
        return klaus, client

    def test_constant(self):
        self.assertEqual(cs.SCENE_QUIET_COMPACTION_TOKENS, 100_000)

    def test_quiet_step_compacts(self):
        _, client = self.scene()
        self.assertTrue(client._compaction_due(110_000, QUIET))

    def test_over_the_limit_quiet_compacts_before_the_ceiling(self):
        _, client = self.scene()
        self.assertTrue(client._compaction_due(165_000, QUIET))

    def test_a_line_this_step_waits(self):
        klaus, client = self.scene()
        self.assertFalse(client._compaction_due(110_000, SPEAKS))
        self.assertFalse(client._compaction_due(165_000, SPEAKS))
        klaus._last_line_at = klaus.scratch.curr_time  # heard one this step
        self.assertFalse(client._compaction_due(110_000, QUIET))

    def test_under_the_line_waits(self):
        _, client = self.scene()
        self.assertFalse(client._compaction_due(99_000, QUIET))

    def test_arrival_and_goodbye_wait(self):
        klaus, client = self.scene()
        klaus._together_since[ISA] = klaus.scratch.curr_time
        self.assertFalse(client._compaction_due(110_000, QUIET))
        klaus._together_since[ISA] = klaus.scratch.curr_time - 40 * MIN
        klaus._farewell_now = True
        self.assertFalse(client._compaction_due(110_000, QUIET))

    def test_no_live_scene_is_the_old_rule(self):
        _, client = self.scene(last_line=None)
        self.assertFalse(client._compaction_due(110_000, QUIET))
        # hakem-kosu20 #6: 6 quiet minutes after a talk is the beat now; no talk within
        # the hour is no scene
        _, client = self.scene(last_line=61 * MIN)
        self.assertFalse(client._compaction_due(110_000, QUIET))

    def test_unserved_guest_waits(self):
        guest = wallet(KLAUS, "masada oturuyor", at=T0 - 8 * MIN)
        with mock_owners():
            money.update(guest, OWNERS)
            isa = owner()
            isa._in_room = isa._in_sight = [KLAUS]
            isa._together_since = {KLAUS: T0 - 8 * MIN}
            line = [KLAUS, "Yumuşak filtre lütfen.", ISA]
            talking(isa, KLAUS, [line])
            isa.scratch.chatting_with, isa.scratch.chat = None, []  # the talk ended
            isa.a_mem = N(seq_chat=[N(created=T0 - 5 * MIN, object=KLAUS, filling=[line])])
            isa._last_line_at = T0 - 5 * MIN
            client, patcher = client_for(isa)
            self.addCleanup(patcher.stop)
            self.assertTrue(client._guest_unserved())
            self.assertFalse(client._compaction_due(110_000, QUIET))


def mock_owners():
    return mock.patch.object(money, "OWNERS", OWNERS)


# --------------------------------------------------------------------------- 5. catchword

MARIA_KUANTUM = [
    "Söz veriyorum, ama kahve soğursa kuantum mekaniğinden önce seni suçlarım.",
    "Sınavım yok, sadece kuantum mekaniği var. Beşte gelirim, ama pastayı ben seçerim.",
    DINNER[0][2],
    DINNER[2][2],
    "Tamam, bir kurabiye için kuantum mekaniğini askıya alıyorum. Yerçekimi de bu konuda bana "
    "izin verir.",
    "Klaus, makalenin sonu teorem mi yoksa sadece uzun bir ünlem mi? Bu sessizlik de kuantum "
    "gibi, ölçünce bozuluyor.",
    "Kuantum kazanmaz, ben kurabiyeye bakınca dalga fonksiyonu çöker. Yani ya ödev biter ya "
    "kurabiyeyi yerim.",
    "Isabel, piyanonun frekansı bu kadar güzelken kuantum notlarım kıskanır. Kötü çalmazsın, "
    "sadece biraz rezonansa ihtiyacın var.",
    "Notları kapatırsam kuantum bana küser. Ama tost yiyip sana bir çalışma arası dinleyici "
    "olabilirim.",
    "Isabel, tostum hâlâ gelmedi. Kuantum bekleyebilir ama ben açım.",
    "Teşekkürler Isabel, ağzım dolu ama kuantumu kesinlikle dinlendiriyorum.",
]


class DayCatchwordTest(Town):
    """#8, reach-90 5: a content word in DAY_REPEAT_LINES of one's own lines today is named
    in the style note, with a brake for the next line; menu words stay out."""

    def maria(self):
        maria = resident(MARIA, CAFE, at(9, 27))
        maria.scratch.daily_req = ["fizik ödevini bitirmek", "Twitch yayını açmak"]
        for i, text in enumerate(MARIA_KUANTUM):
            maria.scratch.curr_time = at(9 + i // 2, 27)
            cs.note_told(maria.scratch, text, [ISA if "Isabel" in text else KLAUS])
        return maria

    def test_counted_per_line(self):
        self.assertEqual(cs._day_repeated_words(self.maria().scratch), [("kuantum", 11)])

    def test_named_in_the_talk(self):
        maria = self.maria()
        talk = [[KLAUS, "Kurabiye geldi mi?", MARIA]]
        text = cs.build_step_prompt(maria, [], [], {}, conversation_context=talk)
        self.assertIn('Bugün "kuantum" sözünü 11 kez kullandın; bu satırda başka bir şey söyle.',
                      text)

    def test_under_the_count_and_menu_words_say_nothing(self):
        maria = resident(MARIA, CAFE, at(9, 0))
        for _ in range(12):
            cs.note_told(maria.scratch, "Bir kahve ve bir sandviç lütfen, tost da olur.", [ISA])
        for _ in range(9):
            cs.note_told(maria.scratch, "Termodinamik bunu açıklar.", [ISA])
        self.assertEqual(cs._day_repeated_words(maria.scratch), [])

    def test_a_new_day_starts_over(self):
        maria = self.maria()
        maria.scratch.curr_time = at(9, 0).replace(day=T0.day + 1)
        self.assertEqual(cs._day_repeated_words(maria.scratch), [])


if __name__ == "__main__":
    import unittest
    unittest.main()
