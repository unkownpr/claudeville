"""Regression tests for the run-7 aliveness review (hakem-kosu7, items 1-10) and the
run-8 follow-up (item 11: an unfelt moment). No real Claude calls."""

import contextlib
import datetime
import io
from types import SimpleNamespace as N
from unittest import mock

import reverie
from persona import emotions, money, needs
from persona.prompt_template import claude_structure as cs
from persona.prompt_template.claude_structure import (
    ActionDecision,
    SocialDecision,
    StepResponse,
)
from tests.test_emotions_money_needs import FreshMinds
from tests.test_persona import T0, make_persona
from tests.test_yasam_davranis import quiet_body
from tests.test_yasam_tur2 import server_with, talking
from tests.test_yasam_tur5 import item

ISA, MARIA, KLAUS = "Isabella Rodriguez", "Maria Lopez", "Klaus Mueller"
MIN = datetime.timedelta(minutes=1)
SEC = datetime.timedelta(seconds=1)


class Dorm:
    """14x6 open floor, one sector. Klaus's room on the left, the east bathroom
    right next to it (toilet (3, 0)), the man's bathroom far right (toilet (12, 0))."""

    def __init__(self):
        self.collision_maze = [["0"] * 14 for _ in range(6)]
        self.doorways = set()
        tiles = {(x, y) for x in range(14) for y in range(6)}
        self.address_tiles = {"w:dorm": set(tiles)}
        for t in tiles:
            arena = self.arena(t)
            self.address_tiles.setdefault(f"w:dorm:{arena}", set()).add(t)
        self.address_tiles["w:dorm:east bathroom:toilet"] = {(3, 0)}
        self.address_tiles["w:dorm:man's bathroom:toilet"] = {(12, 0)}

    @staticmethod
    def arena(tile):
        x, y = tile
        if x >= 10:
            return "man's bathroom"
        if 2 <= x <= 4 and y <= 1:
            return "east bathroom"
        return "Klaus Mueller's room" if x <= 4 else "common room"

    def access_tile(self, tile):
        obj = {(3, 0): "toilet", (12, 0): "toilet"}.get(tuple(tile), "")
        return {"world": "w", "sector": "dorm", "arena": self.arena(tile), "game_object": obj}

    def has_line_of_sight(self, a, b):
        return True


DORM_TREE = {"w": {"dorm": {
    "Klaus Mueller's room": ["bed", "desk"],
    "east bathroom": ["toilet"],
    "man's bathroom": ["shower", "bathroom sink", "toilet"],
    "woman's bathroom": ["toilet", "shower"],
}}}


class Cafe:
    """10x4 open floor: the cafe (x <= 6) and the cafe bathroom (x >= 7), one sector."""

    def __init__(self):
        self.collision_maze = [["0"] * 10 for _ in range(4)]
        self.doorways = set()
        self.address_tiles = {"w:cafe": {(x, y) for x in range(10) for y in range(4)},
                              "w:cafe:cafe bathroom:toilet": {(9, 0)}}

    def access_tile(self, tile):
        arena = "cafe bathroom" if tile[0] >= 7 else "cafe"
        return {"world": "w", "sector": "cafe", "arena": arena, "game_object": ""}

    def has_line_of_sight(self, a, b):
        return True


def klaus_in_dorm(tile=(1, 3)):
    p = make_persona(KLAUS, tile)
    p.s_mem = N(tree=DORM_TREE)
    p.scratch.needs = {"hunger": 10.0, "fatigue": 10.0, "bladder": 80.0}
    return p


def toilet_walk(desc="erkek banyosuna gidiyor", arena="man's bathroom"):
    return ActionDecision(desc, 5, "dorm", arena, "toilet", "🚻", (KLAUS, "go", "toilet"))


def sync(server, at):
    server.curr_time = at
    for p in server.personas.values():
        p.scratch.curr_time = at
    with mock.patch.object(reverie, "cli"):
        server._synchronize_conversations()


def move_to(server, p, tile):
    p.scratch.curr_tile = server.personas_tile[p.name] = tile


# --------------------------------------------------------------------------- 1. toilet

class ToiletWordsTest(FreshMinds):
    """#1: "banyo" and "ihtiyacını gider" are the toilet; leaving or showering is not."""

    def test_banyo_counts(self):
        for act in ("kafenin banyosuna gidip kısa bir mola veriyor",
                    "Hobbs Cafe'nin banyosunda ihtiyacını gideriyor",
                    "kafenin banyosunu kullanıyor"):
            self.assertTrue(needs._relieving("bladder", act.lower()), act)

    def test_leaving_washing_and_showering_do_not(self):
        for act in ("banyodan çıkıp tezgâhın arkasına dönüyor",
                    "tuvaletten çıkıp kafenin oturma alanına geçiyor",
                    "banyoda duş alıp günün yorgunluğunu atıyor",
                    "banyoda dişlerini fırçalıyor",
                    "banyoda tıraş oluyor",
                    "mutfak lavabosunda biriken fincanları yıkıyor"):
            self.assertFalse(needs._relieving("bladder", act.lower()), act)

    def test_walk_to_bathroom_holds_relief(self):
        self.assertEqual(needs.relief_after_walk("kafenin banyosuna gidip kısa bir mola veriyor"),
                         ("bladder", "kısa bir mola veriyor"))
        self.assertIsNone(needs.relief_after_walk("koridordan geçip erkek banyosuna gidiyor, duş alıyor"))


class ToiletWalkLeavesTheTalkTest(FreshMinds):
    """#1: a walk to the toilet with a line releases the speaker; relief holds in a talk."""

    def test_speaker_walks_off_to_the_toilet(self):
        klaus = klaus_in_dorm()
        maria = make_persona(MARIA, (2, 3))
        talking(klaus, MARIA, [[MARIA, "Makalen nasıl?"]])
        response = StepResponse(action=toilet_walk(),
                                social=SocialDecision(True, MARIA, "Bir dakika, hemen dönüyorum."))
        with mock.patch("persona.persona.cli"):
            next_tile, *_ = klaus._process_step_response(
                response, Dorm(), {KLAUS: klaus, MARIA: maria}, [(MARIA, ("is", "x"), 1)])
        self.assertNotEqual(tuple(next_tile), (1, 3), "pinned to the chair by the talk")
        self.assertTrue(klaus._leaving_talk)
        self.assertTrue(klaus._stepping_away)
        self.assertEqual(klaus.scratch.chat[-1][1], "Bir dakika, hemen dönüyorum.")

    def test_relief_holds_while_a_talk_is_open(self):
        klaus = klaus_in_dorm((3, 1))
        s = klaus.scratch
        s.act_description, s.act_address = "tuvalete gidip ihtiyacını gideriyor", \
            "w:dorm:east bathroom:toilet"
        s.act_start_time, s.act_duration, s.act_path_set, s.planned_path = T0, 10, True, []
        talking(klaus, MARIA, [[MARIA, "Döndüğünde anlatırsın"]])
        self.assertTrue(klaus._hold_relief_on_arrival(Dorm()))
        self.assertEqual(s.relief_hold[0], "bladder")


# --------------------------------------------------------------------------- 2. nearest toilet

class NearestToiletTest(FreshMinds):
    """#2: a toilet trip goes to the nearest known toilet by path, same kind of room."""

    def test_east_bathroom_beats_the_far_one(self):
        klaus = klaus_in_dorm()
        with mock.patch("persona.persona.cli"):
            klaus._process_step_response(StepResponse(action=toilet_walk()), Dorm(),
                                         {KLAUS: klaus}, [])
        self.assertEqual(klaus.scratch.act_address, "w:dorm:east bathroom:toilet")
        self.assertTrue(klaus.scratch.planned_path)
        self.assertLessEqual(len(klaus.scratch.planned_path), 4)

    def test_a_non_toilet_action_keeps_its_place(self):
        klaus = klaus_in_dorm()
        act = ActionDecision("odasında makale yazıyor", 60, "dorm", "Klaus Mueller's room",
                             "desk", "📝", (KLAUS, "write", "paper"))
        with mock.patch("persona.persona.cli"):
            klaus._process_step_response(StepResponse(action=act), Dorm(), {KLAUS: klaus}, [])
        self.assertEqual(klaus.scratch.act_address, "w:dorm:Klaus Mueller's room:desk")

    def test_toilet_address_walk_holds_relief_without_a_later_clause(self):
        klaus = klaus_in_dorm((3, 1))  # next to the east toilet
        s = klaus.scratch
        s.act_description, s.act_address = "yurttaki erkek banyosuna gidiyor", \
            "w:dorm:east bathroom:toilet"
        s.act_start_time, s.act_duration, s.act_path_set, s.planned_path = T0 - 2 * MIN, 10, True, []
        s.act_pronunciatio = "🚻"
        with quiet_body():
            result = klaus._should_skip_llm_call(False, [], [], Dorm(), {KLAUS: klaus})
        self.assertIsNotNone(result, "asked again at the toilet door")
        self.assertEqual(s.relief_hold[0], "bladder")


# --------------------------------------------------------------------------- 3. empty cafe

def cafe_owner():
    p = make_persona(ISA)
    s = p.scratch
    s.act_description, s.act_address = "tezgâhta müşteri bekliyor", "w:Hobbs Cafe:cafe:counter"
    s.act_start_time, s.act_duration = T0, 60
    s.job = {"owns": ["Hobbs Cafe"]}
    return p


class EmptyCafeTest(FreshMinds):
    """#3: no "no customers" with someone in the room; the block says who came today."""

    def test_someone_in_the_room_means_no_empty_cafe_block(self):
        p = cafe_owner()
        self.assertIn("NO CUSTOMERS", cs.build_step_prompt(p, [], [], {}))
        p._in_room = [KLAUS]
        self.assertNotIn("NO CUSTOMERS", cs.build_step_prompt(p, [], [], {}))

    def test_block_tells_who_came_today(self):
        p = cafe_owner()
        p.scratch.curr_time = p.scratch.act_start_time = T0.replace(hour=17)
        p._seen_day = T0.date()
        p._seen_people = {MARIA: {"first": T0.replace(hour=9, minute=14),
                                  "last": T0.replace(hour=9, minute=40), "activity": None}}
        p.scratch.money_ledger = [(T0.replace(hour=16, minute=40),
                                   f"{KLAUS} paid you 60 TL at Hobbs Cafe")]
        text = cs.build_step_prompt(p, [], [], {})
        self.assertIn("Bugün gelenler: Maria 09:14'te geldi, 09:40'ta çıktı; Klaus 16:40'ta "
                      "uğradı; hepsi gitti", text)
        self.assertIn("made-up", text)  # #9: no hunting for regulars who don't exist

    def test_empty_cafe_feelings_are_not_felt_seven_times(self):
        p = make_persona(ISA)
        day = [("08:18", "worry", "Kafe boş ve kimse gelmedi, bu sessizlik beni huzursuz ediyor"),
               ("11:47", "worry", "Kafe hâlâ boş, kimse gelmedi ve bu içimi sıkıyor"),
               ("12:45", "endişe", "Kafe boşken ve kimse gelmezken içim sıkılıyor; öğleden sonra"
                                   " da böyle geçerse endişeleniyorum"),
               ("14:22", "worry", "Parti için harcadığım para kasayı biraz zorlayacak"),
               ("15:55", "worry", "Kafe boş kalıyor, davete gelen olmazsa parti sessiz geçer diye"
                                  " içim rahat değil."),
               ("17:03", "loss", "Kafe boş kaldı ve kimse gelmeyince bekleyişin boşa gittiğini "
                                 "hissediyorum"),
               ("18:17", "worry", "Akşam saatleri geldi ama kafeye kimse gelmedi, 14 Şubat "
                                  "partisine de gelecek kimse olmayabilir diye endişeleniyorum"),
               ("19:15", "disappointment", "Bütün gün kimse gelmedi, kafenin boşluğu ve "
                                           "bekleyişin boşa gitmesi canımı sıktı")]
        m = emotions.mind(p)
        with mock.patch.object(m, "feel", wraps=m.feel) as fed:
            for clock, event, summary in day:
                h, mi = map(int, clock.split(":"))
                p.scratch.curr_time = T0.replace(hour=h, minute=mi)
                emotions.feel(p, [item(event=event, summary=summary, valence=-0.3)])
        felt = [c.args[0]["summary"] for c in fed.call_args_list]
        self.assertLessEqual(len(felt), 4, felt)
        self.assertTrue(any("para" in f for f in felt), "a different worry was dropped")


# --------------------------------------------------------------------------- 4. today so far

class TodaySoFarTest(FreshMinds):
    """#4: a short ledger in every step prompt; same shop again and meals are named."""

    def setup(self):
        p = make_persona(ISA)
        s = p.scratch
        s.curr_time = T0.replace(hour=14, minute=10)
        s.act_description = "parti malzemesi almak için Willows Market'e yürüyor"
        s.act_address = "w:The Willows Market and Pharmacy:store:shelf"
        s.money_ledger = [(T0.replace(hour=9, minute=47), "you paid 150 TL for your shopping "
                                                           "at The Willows Market and Pharmacy")]
        s.purchases = [(T0.replace(hour=9, minute=47), "The Willows Market and Pharmacy",
                        "parti için balon ve süs alıyor")]
        s.meals_eaten = [(T0.replace(hour=11, minute=6), "öğle yemeği yiyor")]
        return p

    def block(self, text):
        start = text.index("=== TODAY SO FAR")
        return text[start:].split("\n\n")[0].splitlines()

    def test_every_step_prompt_has_a_short_ledger(self):
        text = cs.build_step_prompt(self.setup(), [], [], {})
        lines = self.block(text)
        self.assertLessEqual(len(lines), 6)
        self.assertTrue(all(len(x) <= 100 for x in lines), lines)
        self.assertTrue(any("09:47" in x and "150 TL" in x for x in lines), lines)
        self.assertTrue(any("öğle yemeğini yedin" in x and "11:06" in x for x in lines), lines)

    def test_same_shop_again_is_said_once_in_a_line(self):
        text = cs.build_step_prompt(self.setup(), [], [], {})
        self.assertIn("09:47", text)
        self.assertIn("zaten alışveriş yaptın", text)
        self.assertIn("parti için balon ve süs alıyor", text)

    def test_payment_records_what_was_bought(self):
        s = N(name=MARIA, money=500.0, money_time=None, money_last_paid=None,
              act_description="parti için balon satın alıyor",
              act_address="the Ville:The Willows Market and Pharmacy:store:shelf",
              act_start_time=T0, living_area="the Ville:Dorm:room", planned_path=[],
              on_site=True, curr_time=T0, job={})
        money.update(s, {})
        s.curr_time += MIN
        money.update(s, {})
        self.assertEqual(s.purchases, [(T0 + MIN, "The Willows Market and Pharmacy",
                                        "parti için balon satın alıyor")])


# --------------------------------------------------------------------------- 5. promises

class PromisesTest(FreshMinds):
    """#5: own promises are tracked, kept by naming them, recalled once after 30 min."""

    def test_promise_kept_by_an_action_naming_it(self):
        p = make_persona(ISA)
        talking(p, KLAUS, [[KLAUS, "Biraz acıktım"]])
        p._line("Sana bir tatlı ikram edeyim, söz!", [KLAUS])
        self.assertEqual([(x["to"], x["done"]) for x in p.scratch.promises], [(KLAUS, False)])
        p._keep_promises("tezgâhta kahve makinesini siliyor")
        self.assertFalse(p.scratch.promises[0]["done"])
        p._keep_promises("Klaus'a tatlı getiriyor")
        self.assertTrue(p.scratch.promises[0]["done"])

    def test_open_promise_is_recalled_once_after_half_an_hour(self):
        p = make_persona(ISA)
        talking(p, KLAUS, [[KLAUS, "Biraz acıktım"]])
        p._line("Sana bir tatlı ikram edeyim, söz!", [KLAUS])
        p.scratch.chatting_with, p.scratch.chat = None, None
        p.scratch.curr_time = T0 + 20 * MIN
        self.assertNotIn("Söz vermiştin", cs.build_step_prompt(p, [], [], {}))
        p.scratch.curr_time = T0 + 31 * MIN
        self.assertIn("Söz vermiştin", cs.build_step_prompt(p, [], [], {}))
        p.scratch.curr_time = T0 + 32 * MIN
        self.assertNotIn("Söz vermiştin", cs.build_step_prompt(p, [], [], {}))

    def test_invitation_is_in_both_ledgers(self):
        isa, klaus = make_persona(ISA), make_persona(KLAUS)
        talking(isa, KLAUS, [[KLAUS, "Merhaba"]])
        talking(klaus, ISA, [[KLAUS, "Merhaba"]])
        invite = [ISA, "Yarın akşam partim var, seni de davet ediyorum!", KLAUS]
        isa._line(invite[1], [KLAUS])
        klaus.scratch.chat.append(invite)
        klaus._hear_new_lines()
        klaus._line("Tamam, uğrarım.", [ISA])
        isa.scratch.chat.append([KLAUS, "Tamam, uğrarım.", ISA])
        isa._hear_new_lines()
        for p in (isa, klaus):
            p.scratch.chatting_with, p.scratch.chat = None, None
        isa_text = cs.build_step_prompt(isa, [], [], {})
        klaus_text = cs.build_step_prompt(klaus, [], [], {})
        self.assertIn("davet ettin: Klaus — kabul etti", isa_text)
        self.assertIn("tekrar davet etme", isa_text)
        self.assertIn("Isabella seni davet etti — 'Tamam, uğrarım.' dedin", klaus_text)


# --------------------------------------------------------------------------- 6. long activity

def streamer(minutes):
    p = make_persona(MARIA)
    s = p.scratch
    s.job = {"words": ["stream", "yayın"], "wage_per_hour": 40}
    s.act_description, s.act_address = "Twitch yayını yapıyor", "w:dorm:Maria Lopez's room:computer"
    s.act_start_time, s.act_duration = T0, 480
    s.on_site, s.planned_path, s.money, s.money_time = True, [], 500.0, T0
    money.update(s, {})
    s.curr_time = T0 + minutes * MIN
    money.update(s, {})
    return p


class LongActivityTest(FreshMinds):
    """#6: two hours into one thing you are asked how it is going; streams have events."""

    def test_two_hours_in_asks_how_it_feels(self):
        p = make_persona(KLAUS)
        s = p.scratch
        s.act_description, s.act_start_time = "kütüphanede makale yazıyor", T0
        s.curr_time = T0 + 125 * MIN
        lines = [line for _, line in emotions._drive_urges(p)]
        self.assertTrue(any("how do you feel" in x for x in lines), lines)

    def test_stream_event_first_after_thirty_minutes(self):
        p = streamer(20)
        self.assertFalse(money.stream_event_due(p.scratch))
        p = streamer(95)
        self.assertTrue(money.stream_event_due(p.scratch))
        text = cs.build_step_prompt(p, [], [], {})
        self.assertIn("Yayında:", text)
        self.assertFalse(money.stream_event_due(p.scratch), "the same event twice")
        again = streamer(95)
        self.assertIn(text.split("Yayında:")[1].splitlines()[0],
                      cs.build_step_prompt(again, [], [], {}), "not deterministic")

    def test_donation_is_income(self):
        p = streamer(95)
        before = p.scratch.money
        with mock.patch.object(money, "STREAM_EVENTS", ("donation",)):
            line = money.stream_event(p.scratch)
        self.assertIn("bağış", line)
        self.assertGreater(p.scratch.money, before)
        self.assertIn("donat", p.scratch.money_ledger[-1][1])


# --------------------------------------------------------------------------- 7. talk life

class TalkLifeTest(FreshMinds):
    """#7: a talk stays open in one sector within 5 tiles; a toilet trip keeps it 8 min."""

    def pair(self):
        isa, klaus = make_persona(ISA, (1, 1)), make_persona(KLAUS, (2, 1))
        chat = [[ISA, "Kahven nasıl?", KLAUS], [KLAUS, "Güzel, teşekkürler.", ISA]]
        talking(isa, KLAUS, chat)
        talking(klaus, ISA, chat)
        server = server_with(isa, klaus)
        server.maze = Cafe()
        group = reverie.ConversationGroup(participants={ISA, KLAUS}, started_at=T0)
        group.merge_lines(chat, T0)
        server.active_conversations = {group.id: group}
        isa.scratch.conversation_group_id = klaus.scratch.conversation_group_id = group.id
        return server, group, isa, klaus

    def test_same_sector_five_tiles_is_side_by_side(self):
        server, group, isa, klaus = self.pair()
        move_to(server, klaus, (5, 1))
        self.assertTrue(server._side_by_side(group))
        move_to(server, klaus, (6, 3))
        self.assertTrue(server._side_by_side(group))
        move_to(server, isa, (0, 0))
        move_to(server, klaus, (6, 0))
        self.assertTrue(server._side_by_side(group), "6 tiles, same room (tur9a #5)")
        move_to(server, klaus, (8, 0))
        self.assertFalse(server._side_by_side(group), "the cafe bathroom is another room")

    def test_toilet_trip_keeps_the_talk_and_lines_wait(self):
        server, group, isa, klaus = self.pair()
        k = klaus.scratch
        k.act_description, k.act_address = "kafe tuvaletine gidiyor", "w:cafe:cafe bathroom:toilet"
        k.chatting_with = None  # a new action, no line
        move_to(server, klaus, (8, 1))
        isa.scratch.chat.append([ISA, "Döndüğünde tatlını getiririm.", KLAUS])
        sync(server, T0 + 30 * SEC)
        self.assertIn(group.id, server.active_conversations, "talk died at the bathroom door")
        self.assertEqual(isa.scratch.chatting_with, KLAUS, "Isabella's line was dropped")
        sync(server, T0 + 2 * MIN)
        self.assertIn(group.id, server.active_conversations)
        move_to(server, klaus, (3, 1))
        sync(server, T0 + 3 * MIN)
        self.assertIn(KLAUS, group.participants)
        self.assertIn("Döndüğünde tatlını getiririm.", [x[1] for x in klaus.scratch.chat])

    def test_toilet_trip_ends_the_talk_after_eight_minutes(self):
        server, group, isa, klaus = self.pair()
        klaus.scratch.act_description = "kafe tuvaletine gidiyor"
        klaus.scratch.act_address = "w:cafe:cafe bathroom:toilet"
        klaus.scratch.chatting_with = None
        move_to(server, klaus, (8, 1))
        sync(server, T0 + 30 * SEC)
        sync(server, T0 + 9 * MIN)
        self.assertNotIn(group.id, server.active_conversations)

    def test_one_line_per_group_per_step(self):
        people = [make_persona(n, (1 + k, 1)) for k, n in enumerate((ISA, MARIA, KLAUS))]
        base = [[ISA, "Kuantum ölçümü nedir?"]]
        for p in people:
            talking(p, ISA if p.name != ISA else MARIA, base)
        server = server_with(*people)
        server.maze = Cafe()
        group = reverie.ConversationGroup(participants={ISA, MARIA, KLAUS}, started_at=T0)
        group.merge_lines(base, T0)
        server.active_conversations = {group.id: group}
        for p in people:
            p.scratch.conversation_group_id = group.id
        people[1].scratch.chat.append([MARIA, "Bakınca netleşiyor.", ISA])
        people[2].scratch.chat.append([KLAUS, "Gözlemci etkisi.", ISA])
        sync(server, T0 + 10 * SEC)
        self.assertEqual(len(group.chat), 2, [x[1] for x in group.chat])
        self.assertEqual(len([x for x in people[2].scratch.chat if x[0] == KLAUS])
                         + len([x for x in people[1].scratch.chat if x[0] == MARIA]), 1)

    def test_floor_goes_to_the_one_spoken_to(self):
        people = [make_persona(n, (1 + k, 1)) for k, n in enumerate((ISA, MARIA, KLAUS))]
        chat = [[KLAUS, "Selam"], [ISA, "Maria, kahven hazır!", MARIA]]
        for p in people:
            talking(p, ISA if p.name != ISA else MARIA, chat)
        server = server_with(*people)
        group = reverie.ConversationGroup(participants={ISA, MARIA, KLAUS}, started_at=T0)
        group.merge_lines(chat, T0)
        server.active_conversations = {group.id: group}
        server._give_the_floor()
        hushed = {p.name for p in people if getattr(p, "_hushed", False)}
        self.assertEqual(hushed, {ISA, KLAUS})
        self.assertFalse(people[2]._has_unheard_dialogue([], {}))


# --------------------------------------------------------------------------- 8. compaction

class CompactionTest(FreshMinds):
    """#8: prompt size is logged, compaction waits for a talk, replay is ledger + 3 talks."""

    def test_compaction_waits_while_a_talk_is_quiet_less_than_five_minutes(self):
        # tur9a #7: 5 min since the last line (unknown here: since it began to wait)
        p = make_persona(ISA)
        client = cs.UnifiedPersonaClient(p)
        over = cs.COMPACTION_TOKEN_LIMIT + 1000
        # alone, 130K-160K compacts early (B18c); below that nothing does
        self.assertFalse(client._compaction_due(cs.SOLO_COMPACTION_TOKENS - 1))
        self.assertTrue(client._compaction_due(over))
        p.scratch.chatting_with = MARIA
        self.assertFalse(client._compaction_due(over))
        p.scratch.curr_time = T0 + 4 * MIN
        self.assertFalse(client._compaction_due(over))
        p.scratch.curr_time = T0 + 6 * MIN
        self.assertTrue(client._compaction_due(over))

    def test_prompt_size_is_logged(self):
        p = make_persona(ISA)
        client = cs.UnifiedPersonaClient(p)
        client._note_prompt_size("x" * 8000)
        out = io.StringIO()
        act = ActionDecision("tezgâhı siliyor", 5, "cafe", "cafe", "counter", "🧽", (ISA, "x", "y"))
        with contextlib.redirect_stdout(out), mock.patch.object(cs, "DEBUG_VERBOSITY", 1):
            client._print_step_result(StepResponse(action=act))
        self.assertIn("prompt 8.0K", out.getvalue())

    def test_replay_is_ledger_and_three_talks(self):
        p = make_persona(ISA)
        talks = []
        for k in range(5):  # newest first, like AssociativeMemory
            talks.insert(0, N(created=T0 + k * MIN, object=KLAUS,
                              filling=[[KLAUS, f"konu {k}"], [ISA, f"cevap {k}"]]))
        p.a_mem = N(seq_chat=talks, seq_event=[], seq_thought=[])
        text = cs.build_initial_prompt(p, "özet " * 5000)
        self.assertIn("cevap 4", text)
        self.assertIn("cevap 2", text)
        self.assertNotIn("cevap 1", text)  # the ledger keeps each talk's first line only
        self.assertLess(len(text), 40000)


# --------------------------------------------------------------------------- 9. evenings

class SharedEveningTest(FreshMinds):
    """#9: the day plan asks for one evening with someone you actually know."""

    def test_day_plan_asks_for_a_shared_evening(self):
        text = cs.build_day_planning_prompt(make_persona(KLAUS), "Monday")
        self.assertIn("evening", text)
        self.assertIn("someone you actually know", text)


# --------------------------------------------------------------------------- 10. labels, mood

class LabelsAndMoodTest(FreshMinds):
    """#10: Turkish labels map to limbic's English; negatives can lower the mood."""

    def test_turkish_label_is_mapped_and_unknown_warns(self):
        p = make_persona(ISA)
        m = emotions.mind(p)
        with mock.patch.object(m, "feel", wraps=m.feel) as fed, \
                mock.patch.object(emotions.cli, "print_warning") as warn:
            emotions.feel(p, [item(event="endişe", summary="kira")])
            p.scratch.curr_time += MIN
            emotions.feel(p, [item(event="teşekkür", summary="Maria teşekkür etti",
                                   valence=0.5)])
            p.scratch.curr_time += MIN
            emotions.feel(p, [item(event="zıpırlık", summary="tuhaf bir şey", valence=0.2)])
        self.assertEqual([c.args[0]["event"] for c in fed.call_args_list],
                         ["worry", "gratitude", "zıpırlık"])
        self.assertEqual(warn.call_count, 1)

    def test_mild_negatives_lower_the_mood(self):
        p = make_persona(ISA)
        p.scratch.temperament = {"positive_sensitivity": 1.3, "negative_sensitivity": 0.8,
                                 "recovery": 1.3}
        worries = ("kira ödemesi yaklaşıyor", "kurabiyeler yandı", "Sofia aramadı")
        for k, summary in enumerate(worries):
            p.scratch.curr_time = T0 + 40 * k * MIN
            emotions.feel(p, [item(event="worry", summary=summary, valence=-0.3)])
        label = emotions.mind(p).tick(emotions._now(p))["label"]
        self.assertIn(label, ("glum", "sad"), "three worries left her 'sakin'")

    def test_one_mild_negative_is_not_despair(self):
        p = make_persona(KLAUS)
        p.scratch.temperament = {"reactivity": 1.2, "negative_sensitivity": 1.3, "recovery": 0.8}
        emotions.feel(p, [item(event="worry", summary="makale gecikiyor", valence=-0.3)])
        label = emotions.mind(p).tick(emotions._now(p))["label"]
        self.assertNotIn(label, ("depressed", "anguished"))


# --------------------------------------------------------------------------- 11. unfelt moment

class UnfeltMomentTest(FreshMinds):
    """#11: a talk that ended with no feeling named is brought up once in the next prompt."""

    def ended_talk(self):
        klaus, maria = make_persona(KLAUS, (1, 1)), make_persona(MARIA, (2, 1))
        talking(klaus, MARIA, [[MARIA, "Makalen nasıl?"], [KLAUS, "Yavaş."]])
        server = server_with(klaus, maria)
        with mock.patch.object(reverie, "cli"):
            server._end_and_store_conversation(klaus, "it has gone quiet")
        klaus._notes = []
        return klaus

    def test_once_after_a_talk(self):
        klaus = self.ended_talk()
        klaus.scratch.curr_time = T0 + 5 * MIN
        text = cs.build_step_prompt(klaus, [], [], {})
        self.assertIn("Az önce bir şey oldu (Maria ile konuştun)", text)
        klaus.scratch.curr_time = T0 + 6 * MIN
        self.assertNotIn("Az önce bir şey oldu", cs.build_step_prompt(klaus, [], [], {}))

    def test_not_after_a_feeling_or_an_hour(self):
        klaus = self.ended_talk()
        klaus.scratch.curr_time = T0 + MIN
        emotions.feel(klaus, [item(event="joy", summary="Maria ile konuştum", valence=0.4,
                                   target=MARIA)])
        self.assertNotIn("Az önce bir şey oldu", cs.build_step_prompt(klaus, [], [], {}))
        klaus = self.ended_talk()
        klaus.scratch.curr_time = T0 + 61 * MIN
        self.assertNotIn("Az önce bir şey oldu", cs.build_step_prompt(klaus, [], [], {}))

    def test_waiting_for_nothing_is_a_moment(self):
        p = make_persona(KLAUS)
        s = p.scratch
        s.act_description, s.act_address = "kütüphanede Maria'yı bekliyor", "w:lib:hall:desk"
        s.act_start_time, s.act_duration = T0, 60
        s.curr_time = T0 + 25 * MIN
        cs.build_step_prompt(p, [], [], {})  # the REALITY CHECK fires
        s.curr_time += MIN
        self.assertIn("Az önce bir şey oldu", cs.build_step_prompt(p, [], [], {}))
