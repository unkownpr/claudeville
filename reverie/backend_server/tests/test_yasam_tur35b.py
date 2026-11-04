"""Regression tests for run 28 (hakem-kosu28 new top 8 #1 prompt side, #2-#6, and the scorer's
long plan slots), round B35b. Sentences, times and amounts are the run's own
(conversations.jsonl, feelings.log 34, 42, 43, kosu28.log captions). No real Claude calls.

#1: 18:17-23:00 nobody spoke; Klaus (131,47) and Maria (124,54) in their dorm rooms, ten
tiles and a wall apart. Their decisions came only at plan-slot ends (Klaus 19:06, 20:06,
20:46; Maria 18:34, 18:59, 20:59) and the company line waited an hour after one's last line
(Maria's 18:59:40 was 59 min after 18:00:40). Long slots: Maria's Twitch 187 min, Klaus's
article 255 min, one caption each.
#2: "Klaus cevabını vermeden konuyu değiştirdi" (18:00:40) was no SILENCE_RE.
#3: "kurabiye hazırlıyor" 10:47, 12:11, 14:08, 17:51 was no done chore (only the dough).
#4: 16:55:30 "Maria, geldin de haberim yoktu!" four minutes after a five-line talk; Klaus
invited at 10:53 (accepted), at 18:02 again.
#5: 11:01:10 "Yiyecek için de bir kurabiye çıkarırım, ..., bugünkü ikramdan" served a
cookie and fed Klaus 87 -> 63 (verified: the promise was a serving); Maria's 17:49 second
coffee was not billed.
#6: 18:16:30 rebuff and 18:17:30 rejection about Isabella, one brush-off, two wounds."""

import datetime
from unittest import mock

from persona import emotions, money
from persona.prompt_template import claude_structure as cs
from tests.test_yasam_tur5 import item
from tests.test_yasam_tur9a import ISA, KLAUS, MARIA, OWNERS, wallet
from tests.test_yasam_tur14a import CAFE, at, body, step
from tests.test_yasam_tur14b import MARIA_ROOM, Town, resident
from tests.test_yasam_tur16a import OwnerRegistry
from tests.test_yasam_tur20a import owner_persona
from tests.test_yasam_tur26a import prompt
from tests.test_yasam_tur32a import KLAUS_ROOM
from tests.test_yasam_tur33a import cafe, say
from tests.test_yasam_tur34b import SEAT, fed, t

MIN = datetime.timedelta(minutes=1)


# --------------------------------------------------------------------------- #2

CHANGED = ("Klaus cevabını vermeden konuyu değiştirdi; bu beni biraz kırdı ve soruma verdiği "
           "cevap aklımda kaldı.")


class ASilenceIsSilenceTest(Town):
    """#2: 17:50:30 Maria "cevabını kahveden sonra bekliyorum", 18:00:40 the feeling above in
    the step of her own "Klaus, ben gidiyorum. Sosyolojik cevabını yarına bırakma"."""

    def maria(self, now, said_at):
        maria = resident(MARIA, SEAT, now)
        maria._said_to = (said_at, {KLAUS})
        return maria

    def test_cevabini_vermeden_is_silence_and_waits_for_the_talk(self):
        self.assertTrue(emotions.SILENCE_RE.search(CHANGED))
        self.assertTrue(emotions.waits_for_talk(item(summary=CHANGED, target=KLAUS)))

    def test_felt_in_the_step_of_her_own_line_is_dropped(self):
        maria = self.maria(t(18, 0, 40), t(18, 0, 40))
        count, logged = fed(maria, CHANGED, present={KLAUS, ISA}, event="rebuff")
        self.assertEqual(count, 0)
        self.assertTrue(any("dropped" in x for x in logged), logged)

    def test_his_line_within_thirty_seconds_drops_it(self):
        maria = self.maria(t(18, 1, 10), t(17, 50, 30))
        m = emotions.mind(maria)
        with mock.patch.object(m, "feel", wraps=m.feel) as feel, \
                mock.patch.object(emotions, "cli"):
            emotions.feel(maria, [item(event="rebuff", summary=CHANGED, target=KLAUS)],
                          present={KLAUS}, answered={KLAUS})
        self.assertEqual(feel.call_count, 0)

    def test_a_long_silence_with_him_gone_is_felt(self):
        maria = self.maria(t(18, 10), t(17, 50, 30))
        self.assertEqual(fed(maria, CHANGED, event="rebuff")[0], 1)

    def test_not_one_own_answer(self):
        # Klaus 18:11:40 regret "cevabımı veremeden konuşma bitti": his own, no silence
        self.assertFalse(emotions.SILENCE_RE.search("Maria'ya cevabımı veremeden konuşma bitti"))
        self.assertTrue(emotions.SILENCE_RE.search("Isabella cevap vermeden kalktı"))
        self.assertTrue(emotions.SILENCE_RE.search("sorumu yanıtını vermeyip geçiştirdi"))


# --------------------------------------------------------------------------- #6

REBUFF_1816 = "Isabella sorumu kiradan kaçarak geçiştirdi, bu beni biraz geri çekti."
REJECTION_1817 = ("Konuyu kurabiye bahanesiyle kapatması beni küçük düşürdü, ciddiye "
                  "alınmadığımı hissettim.")


class OneBrushOffOneWoundTest(Town):
    """#6: "Bu konuda pek konuşmak istemiyorum Klaus" (18:16), "Belki yarın konuşuruz Klaus"
    (18:17): rebuff 18:16:30 and rejection 18:17:30, both at 0.8."""

    def klaus(self):
        klaus = resident(KLAUS, SEAT, t(18, 16, 30))
        self.assertEqual(fed(klaus, REBUFF_1816, target=ISA, present={ISA}, event="rebuff")[0], 1)
        return klaus

    def test_a_rejection_a_minute_later_is_the_same_wound(self):
        klaus = self.klaus()
        klaus.scratch.curr_time = t(18, 17, 30)
        count, logged = fed(klaus, REJECTION_1817, target=ISA, present={ISA}, event="rejection")
        self.assertEqual(count, 0)
        self.assertTrue(any("dropped" in x for x in logged), logged)

    def test_hurt_and_dismissal_too(self):
        for event in ("hurt", "dismissal", "geri çevrilme"):
            klaus = self.klaus()
            klaus.scratch.curr_time = t(18, 17, 30)
            self.assertEqual(fed(klaus, REJECTION_1817, target=ISA, present={ISA},
                                 event=event)[0], 0, event)

    def test_about_someone_else_or_another_feeling_is_felt(self):
        klaus = self.klaus()
        klaus.scratch.curr_time = t(18, 17, 30)
        self.assertEqual(fed(klaus, REJECTION_1817, target=MARIA, event="rejection")[0], 1)
        self.assertEqual(fed(klaus, "Isabella'nın fırını yine dolu, kıskandım biraz",
                             target=ISA, present={ISA}, event="jealousy")[0], 1)

    def test_two_hours_later_is_a_new_one(self):
        klaus = self.klaus()
        klaus.scratch.curr_time = t(20, 30)
        self.assertEqual(fed(klaus, REJECTION_1817, target=ISA, event="rejection")[0], 1)


# --------------------------------------------------------------------------- #3

COOKIE_DAY = [
    (at(6, 39), "tezgâhı silip kahve makinesini ve kurabiye tepsilerini hazırlıyor"),
    (at(6, 59), "kafenin mutfağında yarınki parti için kurabiye hamuru yoğuruyor"),
    (at(7, 29), "hazırladığı kurabiyeleri tepsilere dizip fırına veriyor"),
    (at(7, 44), "kurabiyeleri fırından çıkarıp soğumaya bırakıyor"),
    (at(10, 47), "kafenin mutfağında yarınki parti için kurabiye hazırlıyor"),
    (at(11, 44), "Maria'nın masasına taze kurabiye tabağını götürüyor"),
    (at(12, 11), "kafenin mutfağında yarınki parti için kurabiye hazırlıyor"),
]


class TheBakedThingIsAChoreTest(Town):
    """#3: dough 06:59, then "kurabiye hazırlıyor" 10:47, 12:11, 14:08, 17:51."""

    def isabella(self, now, done):
        isa = resident(ISA, CAFE, now)
        isa.scratch.job = {"owns": ["Hobbs Cafe"]}
        isa.scratch.act_description = "tezgâhın arkasında bardak siliyor"
        isa.scratch.act_start_time = now
        isa.scratch.done_today = done
        return isa

    def test_dough_and_cookies_are_one_chore_counted(self):
        isa = self.isabella(at(14, 5), COOKIE_DAY)
        lines = [x for x in cs._done_chore_lines(isa.scratch) if "kurabiye" in x]
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("06:59'da yaptın, 10:47'de yine yaptın, 12:11'de yine yaptın", lines[0])
        self.assertIn("dördüncü kez", lines[0])

    def test_trays_oven_and_serving_are_no_batch(self):
        isa = self.isabella(at(14, 5), [x for x in COOKIE_DAY
                                        if x[0] in (at(6, 39), at(7, 29), at(7, 44), at(11, 44))])
        self.assertEqual(cs._done_chore_lines(isa.scratch), [])

    def test_cake_dough_is_not_cookies(self):
        isa = self.isabella(at(14, 5), COOKIE_DAY + [
            (at(13, 0), "mutfak tezgâhında parti için kek hamuru hazırlıyor")])
        lines = cs._done_chore_lines(isa.scratch)
        cake = [x for x in lines if "kek hamuru" in x]
        self.assertEqual(len(cake), 1)
        self.assertNotIn("yine", cake[0])

    def test_a_plan_slot_of_baking_is_marked(self):
        isa = self.isabella(at(14, 5), COOKIE_DAY)
        self.assertIn("10:47'de yaptın",
                      cs._already_done(isa.scratch, "yarınki parti için kurabiye pişirmek"))

    def test_in_the_step_prompt(self):
        isa = self.isabella(at(14, 5), COOKIE_DAY)
        self.assertIn("12:11'de yine yaptın", prompt(isa, []))


# --------------------------------------------------------------------------- scorer flags

STREAM = "odasında yayın ekipmanını kurup Twitch'te oyun yayını yapıyor"


class ALongSlotAsksForABreakTest(Town):
    """Scorer flags: Maria's stream 13:37-16:44 (187 min), one caption, no break asked."""

    def maria(self, now, doing=STREAM, started=at(13, 36)):
        maria = resident(MARIA, MARIA_ROOM, now)
        maria.scratch.act_description, maria.scratch.act_start_time = doing, started
        maria.scratch.act_duration = 187
        return maria

    @staticmethod
    def breaks(p):
        return [x for x in emotions.urge_lines(p) if "dakikadır aynı şeyi" in x]

    def test_ninety_minutes_wake_her_once_an_hour(self):
        maria = self.maria(at(15, 6))
        self.assertTrue(emotions.new_urges(maria))
        lines = self.breaks(maria)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("90 dakikadır aynı şeyi yapıyorsun", lines[0])
        self.assertIn("mola, yemek ya da biriyle konuşmak", lines[0])
        maria.scratch.curr_time = at(15, 40)
        emotions.new_urges(maria)
        self.assertEqual(self.breaks(maria), [])
        maria.scratch.curr_time = at(16, 6)
        emotions.new_urges(maria)
        self.assertIn("150 dakikadır", self.breaks(maria)[0])

    def test_not_before_ninety_nor_asleep_nor_talking(self):
        maria = self.maria(at(14, 56))
        emotions.new_urges(maria)
        self.assertEqual(self.breaks(maria), [])
        maria = self.maria(at(23, 30), doing="yatağında uyuyor", started=at(21, 0))
        emotions.new_urges(maria)
        self.assertEqual(self.breaks(maria), [])
        maria = self.maria(at(15, 6))
        maria.scratch.chatting_with = KLAUS
        emotions.new_urges(maria)
        self.assertEqual(self.breaks(maria), [])


# --------------------------------------------------------------------------- #1

MARIA_1800 = "Klaus, ben gidiyorum. Sosyolojik cevabını yarına bırakma, fizikçi bekliyor."


class AnEveningNeighbourIsOfferedTest(Town):
    """#1: from 18:36 Klaus in his room and Maria in hers, the same dorm, 0 lines to 23:00."""

    def town(self, now, known=True):
        klaus = resident(KLAUS, KLAUS_ROOM, now)
        klaus.scratch.act_description = "Masasında gentrifikasyon kitabını okumaya devam ediyor"
        maria = resident(MARIA, MARIA_ROOM, now)
        maria.scratch.act_description = "bilgisayarında arkadaşlarıyla online oyuna giriyor"
        if known:
            emotions.mind(klaus).set_relationship(MARIA, reachable=True)
        klaus._in_room, klaus._in_building = [], [MARIA]
        klaus._last_line_at = t(18, 16)
        return klaus, maria

    @staticmethod
    def company(p):
        emotions.new_urges(p)
        return [x for x in emotions.urge_lines(p) if "binada" in x]

    def test_half_an_hour_alone_names_her_with_a_way_over(self):
        klaus, _ = self.town(at(18, 47))
        lines = self.company(klaus)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("Maria", lines[0])
        self.assertIn("uğra", lines[0])

    def test_her_last_words_to_him_are_quoted(self):
        klaus, _ = self.town(t(18, 1))
        emotions.hear(klaus, [(MARIA, MARIA_1800)])
        klaus.scratch.curr_time = at(18, 47)
        self.assertIn("Sosyolojik cevabını yarına bırakma", self.company(klaus)[0])

    def test_once_an_hour(self):
        klaus, _ = self.town(at(18, 47))
        self.assertTrue(self.company(klaus))
        klaus.scratch.curr_time = at(19, 20)
        self.assertEqual(self.company(klaus), [])
        klaus.scratch.curr_time = at(19, 47)
        self.assertTrue(self.company(klaus))

    def test_not_when_it_does_not_fit(self):
        klaus, _ = self.town(at(18, 30))  # 14 min after his last line
        self.assertEqual(self.company(klaus), [])
        klaus, _ = self.town(at(17, 30))  # not the evening
        klaus._last_line_at = at(16, 0)
        self.assertEqual(self.company(klaus), [])
        klaus, _ = self.town(at(21, 40))  # too late
        self.assertEqual(self.company(klaus), [])
        klaus, _ = self.town(at(19, 0))
        klaus._in_room = [MARIA]  # not alone
        self.assertEqual(self.company(klaus), [])
        klaus, _ = self.town(at(19, 0))
        klaus._in_building = []  # nobody awake in the building
        self.assertEqual(self.company(klaus), [])

    def test_only_someone_known(self):
        klaus, _ = self.town(at(19, 0), known=False)
        self.assertEqual(self.company(klaus), [])

    def test_the_prompt_says_it_once(self):
        klaus, _ = self.town(at(20, 6))
        self.assertTrue(self.company(klaus))
        self.assertEqual(cs._company_lines(klaus, set()), [])
        self.assertEqual(prompt(klaus, []).count("uyanık"), 1)


# --------------------------------------------------------------------------- #4

MARIA_1651 = "Ödemeyi unutmam, ama kaybolmam da fermiyon gibi olasılık değil."


class TheOwnerRemembersTheTalkTest(OwnerRegistry):
    """#4: Isabella walked over at 16:49:20, five lines to 16:51:20; 16:55:30 "Maria, geldin de
    haberim yoktu!" under "Maria bir süredir masada oturuyor, ona henüz servis etmedin"."""

    def owner(self, heard_at=None):
        maria = wallet(MARIA, "kafede ödevinin ilk sorularını çözmeye devam ediyor", CAFE,
                       at=at(16, 49))
        money.update(maria, OWNERS)
        isa = owner_persona(heard_at or at(16, 55), guest=MARIA)
        if heard_at:
            emotions.hear(isa, [(MARIA, MARIA_1651)])
        isa.scratch.curr_time = t(16, 55, 30)
        text = prompt(isa, [(MARIA, "masada oturuyor", 5)])
        return next(x for x in text.splitlines() if "henüz servis etmedin" in x)

    def test_a_talk_since_she_came_is_named(self):
        line = self.owner(t(16, 51, 20))
        self.assertIn("16:49'da geldi", line)
        self.assertIn("16:51'de onunla konuştunuz", line)

    def test_no_talk_is_the_usual_line(self):
        self.assertIn("bir süredir masada oturuyor", self.owner())

    def test_a_talk_before_she_came_is_not_this_visit(self):
        self.assertIn("bir süredir masada oturuyor", self.owner(at(15, 0)))


INVITE_1053 = {"at": at(10, 53), "answer": "kabul etti", "heard": 1,
               "reply": "Tamam, kurabiye için geleceğim zaten. Bir dakika, önce tuvalete "
                        "yetişmem lazım.", "replied_at": t(10, 54, 30)}


class TodaysInvitationStaysTest(OwnerRegistry):
    """#4: Klaus accepted at 10:54 and 12:08; at 18:02 "yarın sen de gel" again (TODAY SO
    FAR shows its last five items, the invitation was long gone)."""

    def isabella(self, when, invite):
        isa = owner_persona(when)
        isa.scratch.invites = {KLAUS: dict(invite)}
        return isa

    def test_the_answer_stays_on_her_mind(self):
        lines = cs._invite_lines(self.isabella(at(18, 2), INVITE_1053))
        self.assertEqual(len(lines), 1)
        self.assertIn("Klaus: bugün 10:53'te davet ettin", lines[0])
        self.assertIn("Tamam, kurabiye için geleceğim zaten", lines[0])
        self.assertIn("kabul etti", lines[0])
        self.assertIn("tekrar davet etme", lines[0])

    def test_in_the_step_prompt_after_a_busy_day(self):
        isa = self.isabella(at(18, 2), INVITE_1053)
        isa.scratch.meals_eaten = [(at(h, 0), "sandviç yiyor") for h in range(11, 18)]
        self.assertIn("Klaus: bugün 10:53'te davet ettin", prompt(isa, [(KLAUS, "masada", 3)]))

    def test_no_answer_and_yesterday(self):
        line = cs._invite_lines(self.isabella(at(18, 2), {
            "at": at(17, 0), "answer": None, "reply": None, "heard": 0}))[0]
        self.assertIn("henüz cevap vermedi", line)
        old = dict(INVITE_1053, at=at(10, 53) - datetime.timedelta(days=1))
        self.assertEqual(cs._invite_lines(self.isabella(at(18, 2), old)), [])


# --------------------------------------------------------------------------- #5

ORDER_1101 = ("Kahve olsun. Ama bir de yanında kurabiyeden önce yiyecek bir şey varsa, sabahtan "
              "beri sadece kahveyle yaşıyorum.")
PROMISE_1101 = ("Kahve hemen geliyor. Yiyecek için de bir kurabiye çıkarırım, yarınkilerden "
                "değil, bugünkü ikramdan.")
TAKE_1105 = "tezgâhtan kahvesini ve kurabiyesini alıyor"


class ACookieNotThereIsNotEatenTest(OwnerRegistry):
    """#5: 11:01:10 the promise above fed Klaus (87 -> 63) as a free serving; the owner's
    "Fırında değil, hamuru yeni yoğuruyorum" (11:14:50) is a cookie not there."""

    def klaus(self):
        isa = cafe(at(11, 0))
        klaus = body(wallet(KLAUS, "tezgâhın önünde Isabella'ya kahve ve yanında yiyecek bir "
                                   "şey soruyor", CAFE, at=at(11, 1)), hunger=87.0)
        klaus.money = 700.0
        money.update(klaus, OWNERS)
        money.ordered(klaus, ORDER_1101, ISA)
        return isa, klaus

    def test_a_promised_cookie_is_no_serving(self):
        isa, klaus = self.klaus()
        say(isa, t(11, 1, 10), PROMISE_1101, KLAUS, "tezgâhın arkasında Klaus'a kahve hazırlıyor")
        self.assertEqual(klaus.money, 700)
        self.assertFalse(getattr(klaus, "meals_eaten", None))
        self.assertFalse(getattr(klaus, "served_by", None))

    def test_the_take_bills_the_coffee_and_the_treat_frees_the_cookie(self):
        isa, klaus = self.klaus()
        say(isa, t(11, 1, 10), PROMISE_1101, KLAUS, "tezgâhın arkasında Klaus'a kahve hazırlıyor")
        say(isa, t(11, 4, 10), "Kahve neredeyse hazır, bir dakika daha.", KLAUS)
        step(klaus, TAKE_1105, 4)
        self.assertEqual(klaus.money, 700 - money.DRINK_PRICE)

    def test_a_cookie_said_not_baked_is_not_taken(self):
        for line in ("Fırında değil, hamuru yeni yoğuruyorum.", "Kurabiyeler henüz pişmedi.",
                     "Kurabiye henüz yok Klaus, kahven geliyor."):
            money._guests.clear()
            isa, klaus = self.klaus()
            say(isa, at(11, 3), line, KLAUS)
            hunger = klaus.needs["hunger"]
            step(klaus, "tezgâhtan bir kurabiye alıp yiyor", 2)
            self.assertEqual(klaus.money, 700, line)
            self.assertGreaterEqual(klaus.needs["hunger"], hunger, line)

    def test_the_coffee_beside_it_is_taken(self):
        isa, klaus = self.klaus()
        say(isa, at(11, 3), "Kurabiyeler henüz pişmedi.", KLAUS)
        step(klaus, TAKE_1105, 2)
        self.assertEqual(klaus.money, 700 - money.DRINK_PRICE)

    def test_ready_again_once_she_says_so(self):
        isa, klaus = self.klaus()
        say(isa, at(11, 3), "Kurabiyeler henüz pişmedi.", KLAUS)
        say(isa, at(11, 30), "Klaus, kurabiyeler hazır.", KLAUS)
        step(klaus, "tezgâhtan bir kurabiye alıp yiyor", 31)
        self.assertEqual(klaus.money, 700 - money.SNACK_PRICE)


KAHVELER_1749 = ("Buyurun, kahveler geldi. Maria, şekersiz yaptım, ölçüm bozulmadı. Klaus, kaçış "
                 "yok, içeceksin.")


class ASecondCoffeeIsASaleTest(OwnerRegistry):
    """#5: Maria's coffee 17:03:30 (25 TL), the second at 17:49 unbilled (495 stayed 495)."""

    def maria(self):
        isa = cafe(at(16, 50))
        maria = body(wallet(MARIA, "kafede ödevinin ilk sorularını çözmeye devam ediyor", CAFE,
                            at=at(16, 49)), hunger=40.0)
        money.update(maria, OWNERS)
        maria.curr_time = at(16, 55)
        money.ordered(maria, "Kahve olsun, sıcak çikolata bugün fazla kurabiyeli oldu.", ISA)
        say(isa, t(17, 3, 30), "Buyur Maria, kahven geldi. Kuantum sorusunu sıcak içerken "
                               "sormaya bak.", MARIA, "Maria'nın masasına kahvesini götürüyor")
        self.assertEqual(maria.money, 500 - money.DRINK_PRICE)
        return isa, maria

    def test_a_second_coffee_a_sitting_later_is_billed(self):
        isa, maria = self.maria()
        step(maria, "kafede Klaus'la oturup sohbet ediyor", 45)
        say(isa, at(17, 49), KAHVELER_1749, f"{MARIA}, {KLAUS}",
            "Maria ve Klaus'a kahveleri masaya götürüyor")
        self.assertEqual(maria.money, 500 - 2 * money.DRINK_PRICE)

    def test_the_same_coffee_said_again_is_one(self):
        isa, maria = self.maria()
        step(maria, "kafede kahvesini içiyor", 5)
        say(isa, at(17, 9), "Kahven masanda Maria, afiyet olsun.", MARIA,
            "Maria'nın masasına kahvesini götürüyor")
        self.assertEqual(maria.money, 500 - money.DRINK_PRICE)


# --------------------------------------------------------------------------- run 29

TOILET = "the Ville:Hobbs Cafe:cafe bathroom:toilet"
# On arrival the walk caption is its after-walk part (movement 4451, 17:21:50)
TOILET_WALK = "orada yemek yiyip tuvalete gidecek"


class AToiletIsNoWaitTest(OwnerRegistry):
    """hakem-kosu29 #3: 17:22 "Hobbs Cafe'ye yürüyor, orada yemek yiyip tuvalete gidecek", on
    the toilet tile, became "yemeğini bekliyor" (an unserved eating caption held); bladder 70 -> 77 for 20 min."""

    def klaus(self):
        cafe(at(17, 10))
        klaus = body(wallet(KLAUS, "kafe masasına oturuyor", CAFE, at=at(17, 12)), hunger=80.0,
                     bladder=70.0)
        money.update(klaus, OWNERS)
        money.ordered(klaus, "Isabella, akşam yemeği için bir sandviç alabilir miyim?", ISA)
        return klaus

    def test_the_toilet_caption_is_kept(self):
        klaus = self.klaus()
        step(klaus, TOILET_WALK, 10, TOILET)
        self.assertEqual(klaus.act_description, TOILET_WALK)

    def test_at_the_table_it_is_still_held(self):
        klaus = self.klaus()
        step(klaus, "kafe masasında akşam yemeğini yiyor", 10)
        self.assertEqual(klaus.act_description, "yemeğini bekliyor")


class AnOrderIsSeenInTheBuildingTest(OwnerRegistry):
    """hakem-kosu29 #2: Klaus's open order while he stood in the cafe bathroom (another arena,
    4-6 tiles) was no line in Isabella's 17:33 prompt."""

    def test_the_owner_is_told(self):
        cafe(at(17, 10))
        klaus = body(wallet(KLAUS, "kafe masasında akşam yemeğini yiyor", CAFE, at=at(17, 12)),
                     hunger=80.0)
        money.update(klaus, OWNERS)
        step(klaus, "tuvaleti kullanıyor", 10, TOILET)
        isa = owner_persona(at(17, 33), guest=KLAUS)
        isa._in_room, isa._in_building = [], [KLAUS]
        text = prompt(isa, [])
        self.assertIn("henüz servis etmedin", text)
        isa._in_building = []
        self.assertNotIn("henüz servis etmedin", prompt(isa, []))


TREAT_1116 = "Say da say, bugün ikinci fincanı bedava veriyorum, cezan bu olsun."
BUYUR_1117 = "Buyur, ikinci fincanın kefaretini ödedin. Yemeğin de birazdan tost olarak geliyor."
TOAST_1124 = "Tost da geldi, kefaretin tamamlandı. Ama ödevini benim yüzümden geciktirme, tamam mı?"


class TheFreeCupIsTheCupTest(OwnerRegistry):
    """hakem-kosu29 #4: the coffee billed 25 (700 -> 675), the toast free, the meal fed at
    the coffee (91 -> 41). The line is read before the owner's next action (Persona._line,
    then money.update at the next step)."""

    def serve(self, isa, when, line, act):
        isa.curr_time = when
        money.served(isa, line, KLAUS)
        isa.act_description = act
        isa.curr_time = when + datetime.timedelta(seconds=10)
        money.update(isa, OWNERS)

    def test_the_cup_is_free_and_the_toast_is_billed(self):
        isa = cafe(at(11, 14))
        klaus = body(wallet(KLAUS, "kafe masasında öğle yemeğini erkenden yiyor", CAFE,
                            at=at(11, 3)), hunger=91.0)
        klaus.money = 700.0
        money.update(klaus, OWNERS)
        say(isa, t(11, 16, 20), TREAT_1116, KLAUS,
            "Klaus'un siparişini hazırlamak için tezgâhın arkasına geçiyor")
        self.serve(isa, at(11, 17), BUYUR_1117,
                   "hazırlanan kahveyi Klaus'a götürüp masasına bırakıyor")
        self.assertEqual(klaus.money, 700)
        self.assertGreater(klaus.needs["hunger"], 80)
        self.serve(isa, at(11, 24), TOAST_1124, "hazırladığı tostu Klaus'un masasına götürüyor")
        self.assertEqual(klaus.money, 700 - money.MEAL_PRICE)


LUNCH_TALK = [
    [KLAUS, "Ben öğlene kadar buradayım, sonra Hobbs'a gidip bir şeyler yiyeceğim. Sen de mi "
            "yiyeceksin, yoksa fizik hâlâ midenin önüne mi geçti?", MARIA],
    [MARIA, "Ben dokuzda tost yedim, şimdilik tokum. Ama öğleden sonra zaten Hobbs'ta fizik "
            "çözeceğim, orada da olabilirim.", KLAUS],
    [KLAUS, "Olur, Hobbs'ta görüşürüz. Ama fizik kitabını masada unutursan sosyoloji tarafı "
            "sana bir daha bakmaz.", MARIA],
    [MARIA, "Kitabı unutmam, merak etme. Sen de sosyolojini bana bırakma, öğlen Hobbs'ta "
            "bakarız.", KLAUS],
]


class ADayPartIsAnHourTest(Town):
    """hakem-kosu29 #7: 10:30-10:31 the lunch date above; HOUR_RE read only "HH:MM"."""

    def person(self, name):
        p = resident(name, CAFE, at(11, 0))
        from types import SimpleNamespace as N
        p.a_mem = N(seq_chat=[N(created=t(10, 30, 30), object=KLAUS, filling=LUNCH_TALK)])
        return p

    def test_oglen_bakariz_is_a_hedged_noon_on_both_sides(self):
        for name, by_me in ((KLAUS, True), (MARIA, False)):
            hours = cs._hedged_hours(self.person(name), at(11, 0))
            self.assertEqual(len(hours), 1, (name, hours))
            self.assertEqual(hours[0]["at"], at(12, 0))
            self.assertEqual(hours[0]["by_me"], by_me, name)
            self.assertIn("bakarız", hours[0]["hedge"])

    def test_the_words(self):
        now = at(9, 0)
        for text, want in (("Akşamüstü uğrarım", at(17, 0)), ("öğleden sonra olur", at(14, 0)),
                           ("Akşam görüşürüz", at(19, 0)), ("öğlen Hobbs'ta", at(12, 0)),
                           ("Saat 19:40'ta", at(19, 40)), ("öğlene kadar buradayım", None),
                           ("öğle yemeği yedim", None), ("akşamları okurum", None)):
            self.assertEqual(cs._named_hour(text, now), want, text)
