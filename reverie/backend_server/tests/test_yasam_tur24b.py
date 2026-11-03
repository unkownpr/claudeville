"""Regression tests for run 19 (hakem-kosu19 new top 8 #2, #3, #4; run 18's #3 and #5),
round B24b: the game asked at 11:14 was booked on nobody's side and "dokuzdan sonra" was
no hour; Maria's 20:39 walk-up to Klaus at the corridor's edge was dropped at 2 tiles;
Klaus was walked to Maria at the women's bathroom door at 22:07. The sentences and the
tiles are the run's own (conversations.jsonl, movement/5638-5639, 6162-6168).
No real Claude calls."""

import datetime
from unittest import mock

import reverie
from maze import Maze
from persona.persona import MEET_RE, Persona, _appointment, _condition
from tests.test_persona import T0
from tests.test_yasam_tur2 import server_with, talking
from tests.test_yasam_tur9a import CAFE, KLAUS, MARIA
from tests.test_yasam_tur9b import VILLE, at
from tests.test_yasam_tur14b import Town, resident

SECTORS = [s for world in VILLE.values() for s in world]
MAZE = Maze("the_ville")
DORM = "the Ville:Dorm for Oak Hill College"
CORRIDOR = DORM + ":common room:common room sofa"  # an address; the tiles say corridor
WOMENS_BATHROOM = DORM + ":woman's bathroom:toilet"
KLAUS_DESK = DORM + ":Klaus Mueller's room:desk"
WALKING = ("is", "walking")


def hm(text):
    h, m, s = (int(x) for x in text.split(":"))
    return T0.replace(hour=h, minute=m, second=s)


def booked(p):
    return [(a["with"], a["at"], a["place"]) for a in getattr(p.scratch, "appointments", None)
            or []]


# --------------------------------------------------------------------------- 1. the game

# conversations.jsonl group f0822c78, Maria and Klaus at a Hobbs Cafe table
GAME = [
    ("11:14:40", MARIA, "Klaus, bu akşam yurt salonunda bir oyun oynamaya ne dersin? "
                        "Kaybedeceğim ama eğleniriz."),
    ("11:14:50", KLAUS, "Ödevini mi yapıyorsun? Benim makalem de senin ödevin kadar sıkıcı "
                        "görünüyor şu an."),
    ("11:15:20", MARIA, "Ödevim de makalen de sıkıcı, ikimiz de entropiye karşıyız. Akşam oyun "
                        "için bir cevap verir misin?"),
    ("11:15:50", KLAUS, "Akşam kardeşimi arayacağım, sonra makaleye dönmem lazım. Yine de belki "
                        "bir tur atarız, ama kaybedeceğini bilerek mi oynuyorsun?"),
    ("11:16:20", MARIA, "Bir tur olur. Kaybetmek bana yakışır, yayında da çoğu zaman "
                        "kaybediyorum ama izleyiciler bayılıyor."),
    ("11:19:30", KLAUS, "Tamam, bir tur. Ben şimdi yemeğimi bitirip kütüphaneye geçiyorum."),
    ("11:24:50", MARIA, "Tamam Klaus, bir tur olur. Kütüphanede kaybolma, akşam seni "
                        "kaybettiririm."),
]
# conversations.jsonl, 16:51-16:54 at Hobbs Cafe
NINE = [
    ("16:51:10", MARIA, "Klaus, pastanın tadını çıkar. Bu akşam yurt salonunda hâlâ oyun var "
                        "mı, yoksa kütüphanede kaybolmaya mı gittin?"),
    ("16:52:40", KLAUS, "Kütüphaneden hâlâ çıkamadım Maria. Oyun için belki dokuzdan sonra, ama "
                        "kaybetmeye hazır ol."),
    ("16:53:10", MARIA, "Dokuzdan sonra olur, kaybetmeye hazırım. Ama bu sefer kütüphanede "
                        "kaybolup beni unutma."),
    ("16:53:40", KLAUS, "Kaybolmam, ama söz verme Maria, ben de genelde sözümü tutamıyorum."),
    ("16:54:20", MARIA, "Tamam, söz vermene gerek yok. Tutmazsan yayında seni rezil ederim, bu "
                        "da bir plan."),
]


def say(people, lines):
    """Each line said by its speaker to the other one, heard by the other one."""
    for when, speaker, text in lines:
        other = KLAUS if speaker == MARIA else MARIA
        for p in people.values():
            p.scratch.curr_time = hm(when)
        people[speaker]._line(text, [other])
        people[other]._hear_social([[speaker, text, other]])


def pair(when):
    maria = resident(MARIA, CAFE, hm(when))
    klaus = resident(KLAUS, CAFE, hm(when))
    talking(maria, KLAUS, [])
    talking(klaus, MARIA, [])
    return {MARIA: maria, KLAUS: klaus}


class NineOClockIsAnHourTest(Town):
    """#2: "dokuzdan sonra", "N'dan sonra", "saat dokuzdan sonra" are hours; the hour's
    place is its own sentence's ("Kütüphaneden hâlâ çıkamadım" is where he is)."""

    def test_after_an_hour(self):
        for text, now, want in (
                ("Saat dokuzdan sonra ortak salonda buluşalım mı?", at(16, 0),
                 (at(21, 0), "ortak oda")),
                ("Dokuzdan sonra ortak salonda bir tur atarız.", at(16, 0),
                 (at(21, 0), "ortak oda")),
                ("9'dan sonra kafede görüşürüz.", at(16, 0), (at(21, 0), "kafe")),
                ("Beşten sonra parkta buluşalım mı?", at(11, 0), (at(17, 0), "park")),
                ("Altı buçuktan sonra kafede olurum.", at(11, 0), (at(18, 30), "kafe")),
                ("Dokuzdan sonra bir tur atarız, ortak salonda.", at(16, 0),
                 (at(21, 0), "ortak oda"))):
            self.assertEqual(_appointment(text, now, SECTORS), want, text)

    def test_the_runs_reply_takes_the_known_place(self):
        self.assertEqual(_appointment(NINE[1][2], hm("16:52:40"), SECTORS, place="yurt"),
                         (at(21, 0), "yurt"))
        self.assertIsNone(_appointment(NINE[1][2], hm("16:52:40"), SECTORS),
                          "the library he cannot leave is no meeting place")

    def test_no_new_false_hours(self):
        for text in ("Ondan sonra kafede bir kahve içeriz.",
                     "Birden sonra her şey değişti, kafede kimse yoktu.",
                     "Dokuzdan önce kafede olamam.",
                     "Kafede dokuzdan sonrası için bir plan yok."):
            self.assertIsNone(_appointment(text, at(16, 0), SECTORS), text)

    def test_an_hour_after_is_no_condition(self):
        self.assertIsNone(_condition(NINE[2][2]))
        self.assertIsNotNone(_condition("Olur, ama ödevimi bitirdikten sonra gelirim."))

    def test_how_about_doing_is_a_meeting(self):
        self.assertTrue(MEET_RE.search(GAME[0][2]))
        self.assertEqual(_appointment(GAME[0][2], hm("11:14:40"), SECTORS),
                         (at(19, 0), "yurt"))
        self.assertFalse(MEET_RE.search("Bu akşam kütüphanede makaleye ne dersin, iyi mi?"))


class GameIsBookedOnBothSidesTest(Town):
    """#2, run 18 #3: Maria's 11:14 game, Klaus's "belki" and his "Tamam, bir tur": 19:00 at
    the dorm on both sides; the 16:52 "dokuzdan sonra" and her "olur" move it to 21:00."""

    def test_the_morning_game(self):
        people = pair(GAME[0][0])
        say(people, GAME)
        self.assertEqual(booked(people[MARIA]), [(KLAUS, at(19, 0), "yurt")])
        self.assertEqual(booked(people[KLAUS]), [(MARIA, at(19, 0), "yurt")])

    def test_nine_oclock_moves_it_on_both_sides(self):
        people = pair(GAME[0][0])
        say(people, GAME)
        say(people, NINE)
        self.assertEqual(booked(people[MARIA]), [(KLAUS, at(21, 0), "yurt")])
        self.assertEqual(booked(people[KLAUS]), [(MARIA, at(21, 0), "yurt")])
        self.assertIsNone(people[MARIA].scratch.appointments[0]["condition"])

    def test_a_maybe_alone_books_nothing(self):
        people = pair(GAME[0][0])
        say(people, GAME[:5])
        self.assertEqual(booked(people[MARIA]), [])
        self.assertEqual(booked(people[KLAUS]), [])

    def test_a_refusal_drops_the_offer(self):
        people = pair(GAME[0][0])
        say(people, [GAME[0], ("11:15:00", KLAUS, "Hayır, bu akşam olmaz."),
                     ("11:15:30", KLAUS, "Tamam, yemeğimi bitireyim.")])
        self.assertEqual(booked(people[MARIA]), [])
        self.assertEqual(booked(people[KLAUS]), [])

    def test_a_known_place_alone_does_not_move_it(self):
        """An hour said with "tamam" next to a booked game is only an offer: "Ben dokuzda
        yatarım, tamam" did not move anyone's evening."""
        people = pair(GAME[0][0])
        say(people, GAME)
        say(people, [("16:52:40", KLAUS, "Ben dokuzda yatarım, tamam.")])
        self.assertEqual(booked(people[MARIA]), [(KLAUS, at(19, 0), "yurt")])
        self.assertEqual(booked(people[KLAUS]), [(MARIA, at(19, 0), "yurt")])


class AppointmentIsWrittenOnThePartnerTest(Town):
    """#2: whoever books writes the same {at, place, with} on the partner (her plan slot
    booked her side at 18:59 and his never)."""

    def test_mirrored(self):
        maria = resident(MARIA, CAFE, at(11, 19))
        klaus = resident(KLAUS, CAFE, at(11, 19))
        maria._add_appointment(at(18, 59), "yurt", KLAUS, asked_by=MARIA, part="akşam")
        self.assertEqual(booked(klaus), [(MARIA, at(18, 59), "yurt")])
        self.assertEqual(klaus.scratch.appointments[0]["asked_by"], MARIA)
        self.assertEqual(booked(maria), [(KLAUS, at(18, 59), "yurt")])

    def test_the_same_one_is_not_reset(self):
        maria = resident(MARIA, CAFE, at(11, 19))
        klaus = resident(KLAUS, CAFE, at(11, 19))
        klaus._add_appointment(at(18, 59), "yurt", MARIA, asked_by=MARIA)
        klaus.scratch.appointments[0]["reminded"] = True
        maria.scratch.appointments[0]["reminded"] = True
        maria._add_appointment(at(18, 59), "yurt", KLAUS, asked_by=MARIA)
        self.assertTrue(klaus.scratch.appointments[0].get("reminded"))
        self.assertEqual(len(klaus.scratch.appointments), 1)

    def test_nobody_in_town_no_mirror(self):
        maria = resident(MARIA, CAFE, at(11, 19))
        maria._add_appointment(at(18, 59), "yurt", "Ayşe Yılmaz")
        self.assertEqual(booked(maria), [("Ayşe Yılmaz", at(18, 59), "yurt")])


# --------------------------------------------------------------------------- 2. the edge

MARIA_TILE, KLAUS_TILE = (125, 51), (123, 50)  # movement/5639: corridor / common room


def dorm_pair(maria_tile=MARIA_TILE, klaus_tile=KLAUS_TILE):
    maria = resident(MARIA, CORRIDOR, at(20, 39), tile=maria_tile)
    klaus = resident(KLAUS, CORRIDOR, at(20, 39), tile=klaus_tile)
    server = server_with(maria, klaus)
    server.maze = MAZE
    server.curr_time = at(20, 39)
    return server, maria, klaus


def sync(server):
    with mock.patch.object(reverie.cli, "print_info"), \
            mock.patch.object(reverie.cli, "print_warning") as warn:
        server._synchronize_conversations()
    return [c.args[0] for c in warn.call_args_list]


def opens(server, speaker, partner, text):
    talking(speaker, partner.name, [[speaker.name, text, partner.name]])
    return sync(server)


class WalkUpAtTheCorridorEdgeTest(Town):
    """#3, run 18 #5: Maria in the corridor (125,51), Klaus a step into the common room
    (123,50), in sight, 2 tiles: the walk-up is over and a line reaches either way."""

    def test_the_approach_is_over_and_they_hear(self):
        server, maria, klaus = dorm_pair()
        maria._approaching = KLAUS
        maria.scratch.planned_path = []
        self.assertTrue(maria._approach_is_over(server.personas, [(KLAUS, WALKING, 2)], MAZE))
        self.assertIn("they can hear you now", maria._arrival_context)

    def test_her_line_reaches_him_and_his_answer_her(self):
        server, maria, klaus = dorm_pair()
        warnings = opens(server, maria, klaus, "Bahçeye mi çıkıyorsun? Hava iyi gelir.")
        self.assertEqual(warnings, [])
        self.assertEqual(klaus.scratch.chatting_with, MARIA)
        group = server.active_conversations[maria.scratch.conversation_group_id]
        self.assertEqual(group.participants, {MARIA, KLAUS})
        server.curr_time += datetime.timedelta(seconds=10)
        for p in (maria, klaus):
            p.scratch.curr_time = server.curr_time
        klaus.scratch.chat.append([KLAUS, "Evet, biraz hava alacağım.", MARIA])
        self.assertEqual(sync(server), [])
        self.assertIn(KLAUS, group.participants)
        self.assertIn([KLAUS, "Evet, biraz hava alacağım.", MARIA],
                      [list(x) for x in maria.scratch.chat])

    def test_he_can_open_it_too(self):
        server, maria, klaus = dorm_pair()
        self.assertEqual(opens(server, klaus, maria, "Maria, oyun hâlâ geçerli mi?"), [])
        self.assertEqual(maria.scratch.chatting_with, KLAUS)

    def test_a_wall_is_still_a_wall(self):
        # Maria inside her room (124,53), Klaus in the corridor (122,51): 2 tiles, the
        # room's wall (123,52) between them
        server, maria, klaus = dorm_pair((124, 53), (122, 51))
        warnings = opens(server, maria, klaus, "Klaus?")
        self.assertTrue(any("ignoring" in w for w in warnings), warnings)
        self.assertIsNone(klaus.scratch.chatting_with)

    def test_three_tiles_is_too_far(self):
        server, maria, klaus = dorm_pair((126, 51), (123, 50))
        self.assertTrue(any("ignoring" in w for w in opens(server, maria, klaus, "Klaus?")))

    def test_the_open_edge_rule(self):
        self.assertTrue(Persona._open_edge(MAZE, MARIA_TILE, KLAUS_TILE))
        self.assertTrue(Persona._open_edge(MAZE, KLAUS_TILE, MARIA_TILE))
        self.assertFalse(Persona._open_edge(MAZE, (124, 53), (125, 54)), "one room")
        self.assertFalse(Persona._open_edge(MAZE, (126, 51), KLAUS_TILE), "3 tiles")


# --------------------------------------------------------------------------- 3. the toilet

class NoWalkUpIntoTheToiletTest(Town):
    """#4: 22:07 Klaus at his desk (130,46) was walked to Maria on her way into the women's
    bathroom (130,50): nobody walks up to someone in (or going to) a toilet; once she is
    out the walk can be tried again."""

    def setUp(self):
        super().setUp()
        self.klaus = resident(KLAUS, KLAUS_DESK, at(22, 7), tile=(130, 46))
        self.maria = resident(MARIA, WOMENS_BATHROOM, at(22, 7), tile=(130, 50))
        self.maria.scratch.act_description = "kadınlar banyosuna gidiyor"
        self.people = {KLAUS: self.klaus, MARIA: self.maria}

    def test_no_approach_while_she_is_in_the_bathroom(self):
        step = self.klaus._approach(MARIA, MAZE, self.people)
        self.assertEqual(tuple(step), (130, 46))
        self.assertEqual(self.klaus.scratch.planned_path, [])
        self.assertIsNone(getattr(self.klaus, "_approaching", None))
        self.assertTrue(any("tuvalet" in n for n in self.klaus._notes), self.klaus._notes)

    def test_the_line_walk_is_not_spent(self):
        self.klaus.scratch.act_start_time = at(22, 0)
        self.assertIsNone(self.klaus._walk_over_for_line(MARIA, MAZE, self.people))
        self.assertEqual(self.klaus.scratch.planned_path, [])
        # She is out at 22:11: the walk is tried now
        self.maria.scratch.act_address = DORM + ":Maria Lopez's room:desk"
        self.maria.scratch.act_description = "odasına dönüyor"
        self.klaus.scratch.curr_time = at(22, 11)
        self.klaus._walk_over_for_line(MARIA, MAZE, self.people)
        self.assertTrue(self.klaus.scratch.planned_path)
        self.assertEqual(self.klaus._approaching, MARIA)

    def test_may_approach_does_not_count_the_try(self):
        self.assertIsNone(self.klaus._may_approach(MARIA, self.people))
        self.assertNotIn(MARIA, getattr(self.klaus, "_approach_tries", {}))

    def test_an_approach_under_way_stops_at_the_door(self):
        self.maria.scratch.act_address = DORM + ":Maria Lopez's room:desk"
        self.maria.scratch.act_description = "odasına dönüyor"
        self.klaus._approach(MARIA, MAZE, self.people)
        self.assertTrue(self.klaus.scratch.planned_path)
        self.maria.scratch.act_address = WOMENS_BATHROOM
        self.maria.scratch.act_description = "tuvaleti kullanıyor"
        self.maria.scratch.curr_tile = (131, 53)
        self.klaus.scratch.planned_path = []
        self.assertTrue(self.klaus._approach_is_over(self.people, [], MAZE))
        self.assertIsNone(self.klaus._approaching)
        self.assertEqual(self.klaus.scratch.planned_path, [])
        self.assertIn("tuvalet", self.klaus._arrival_context)

    def test_walk_up_to_a_talk_partner_in_the_toilet_waits(self):
        self.klaus._walk_up(MARIA, MAZE, self.people)
        self.assertEqual(self.klaus.scratch.planned_path, [])
        self.assertIsNone(getattr(self.klaus, "_walking_up", None))
