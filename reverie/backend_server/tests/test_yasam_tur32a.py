"""Regression tests for inceleme-b31 #1, #2, #7, #8 and hakem-kosu25 #8, round B32a: an
echoed offer with a yes ("Tost mu? Harika olur!") was no order; "Tokum ama kahve alırım"
was a decline; looking at balloons in the shop was "zaten aldın"; the night coffee line
twice in one prompt; and the evening after closing with the day's goals never nudged and
two residents alone two doors apart for five hours. No real Claude calls."""

from persona import emotions, money, needs
from persona.prompt_template import claude_structure as cs
from tests.test_yasam_tur9a import COUNTER, ISA, KLAUS, MARIA, OWNERS, wallet
from tests.test_yasam_tur14a import CAFE, at, body, step
from tests.test_yasam_tur14b import LIBRARY, MARIA_ROOM, Town, resident
from tests.test_yasam_tur16a import OwnerRegistry
from tests.test_yasam_tur26a import prompt
from tests.test_yasam_tur31a import SHOP_ADDR, TOK_LINE

KLAUS_ROOM = "the Ville:Dorm for Oak Hill College:Klaus Mueller's room:desk"


class OrderTest(OwnerRegistry):
    def setup_cafe(self, when=None):
        when = when or at(12, 16)
        money._guests.clear()
        isa = wallet(ISA, "tezgâhın arkasında kasayı kontrol ediyor", COUNTER, at=when,
                     job={"owns": ["Hobbs Cafe"]})
        money.update(isa, OWNERS)
        maria = body(wallet(MARIA, "Hobbs Cafe'de fizik ödevini çözüyor", CAFE, at=when),
                     hunger=35.0)
        money.update(maria, OWNERS)
        return isa, maria

    def order_of(self, line):
        isa, maria = self.setup_cafe()
        money.ordered(maria, line, ISA)
        money.declined(maria, line, ISA)
        entry = money.guests_here(isa, OWNERS)[MARIA]
        return entry.get("order"), entry["served"]


# --------------------------------------------------------------------------- inceleme #1

class AYesToTheOfferIsAnOrderTest(OrderTest):
    """inceleme-b31 #1 HIGH: "Tost mu? Sen benim kurtarıcımsın." and five more yeses were
    no order: "bir şey" on the bill and the owner never told what was asked for."""

    def test_an_echo_with_a_yes_orders(self):
        for line in ("Tost mu? Sen benim kurtarıcımsın.", "Tost mu? Harika olur!",
                     "Kahve mi? Tabii ki!", "Sıcak çikolata mı? Olur, neden olmasın.",
                     "Kahve mi? Memnuniyetle.", "Tost ve kahve mi? Süper.",
                     "Kahve mi? Çok sevinirim.", "Çay mı? İyi gelir."):
            order, served = self.order_of(line)
            self.assertEqual(order, line, line)
            self.assertIsNone(served, line)

    def test_a_bare_echo_is_still_no_order(self):
        for line in ("Sıcak çikolata mı?", "Sıcak çikolata mı? Sen beni şımartıyorsun.",
                     TOK_LINE):
            self.assertIsNone(self.order_of(line)[0], line)

    def test_a_yes_word_is_no_order_in_a_no(self):
        for line in ("Kurabiye harika görünüyor ama tokum.",
                     "Tost mu? Harika olurdu ama tokum.",
                     "Kahve mi? Olur, sonra alırım."):
            self.assertIsNone(self.order_of(line)[0], line)


# --------------------------------------------------------------------------- inceleme #2

class AnAskBesideANoIsAnOrderTest(OrderTest):
    """inceleme-b31 #2: "Tokum ama kahve alırım." was no order and declined() closed the
    visit as "nothing": she left the unserved list and the coffee never came."""

    def test_the_ask_wins(self):
        for line in ("Tokum ama kahve alırım.", "Tokum, sadece kahve.",
                     "Kahveyi sonraya bırakayım, şimdi tost."):
            order, served = self.order_of(line)
            self.assertEqual(order, line, line)
            self.assertIsNone(served, line)  # still waiting for it

    def test_paying_for_the_next_one_is_no_order(self):
        line = ("Öğlen de sen mi ödedin? Bunu sessizce geçiştirmek istemem, bir sonraki "
                "kahveyi ben alırım.")  # run logs 1-26
        self.assertIsNone(self.order_of(line)[0])

    def test_a_deferral_or_a_no_is_still_none(self):
        for line in ("Sıcak çikolatayı sonra alırım.", "Sadece uğradım, kahve istemiyorum.",
                     "Teşekkürler, sıcak çikolatayı sonraya bırakalım.", "Tokum, sağ ol."):
            order, served = self.order_of(line)
            self.assertIsNone(order, line)
            self.assertEqual(served and served["what"], "nothing", line)


# --------------------------------------------------------------------------- inceleme #7

class LookingIsNotBuyingTest(OwnerRegistry):
    """inceleme-b31 #7: "balon fiyatlarına bakıp pahalı bulup almıyor" in the shop was kept
    as bought: "zaten aldın" and no balloons."""

    def isa(self, act, when):
        return body(wallet(ISA, act, SHOP_ADDR, at=when, job={"owns": ["Hobbs Cafe"]}))

    def test_a_look_at_the_goods_is_not_remembered(self):
        for act in ("Harvey Oak Supply Store'da balon fiyatlarına bakıp pahalı bulup almıyor",
                    "Harvey Oak Supply Store'da balon ve kırmızı kurdeleye bakıyor"):
            isa = self.isa(act, at(8, 32))
            money.update(isa, OWNERS)
            isa.planned_path = [(1, 1)]
            step(isa, "kafeye geri yürüyor", minutes=10, address=COUNTER)
            self.assertEqual(isa.money, 500, act)
            self.assertFalse(getattr(isa, "purchases", None), act)
            self.assertEqual(cs._already_bought(isa, "parti için balon almak"), "", act)

    def test_taking_the_goods_is_still_bought(self):
        isa = self.isa("Harvey Oak Supply Store'da balon ve kırmızı kurdeleyi alıyor", at(8, 32))
        money.update(isa, OWNERS)
        self.assertIn("zaten aldın", cs._already_bought(isa, "parti için balon almak"))


# --------------------------------------------------------------------------- inceleme #8

class TheNightCoffeeIsSaidOnceTest(Town):
    """inceleme-b31 #8: the night coffee line was in YOUR BODY and in the bed nudge."""

    def klaus(self):
        klaus = resident(KLAUS, KLAUS_ROOM, at(22, 4))
        s = klaus.scratch
        s.act_description = "kendine bir kahve yapıyor"
        s.temperament = {"sleep_hours": [23, 7]}
        s.needs, s.needs_time, s.needs_alerted = {"hunger": 20.0, "fatigue": 94.0,
                                                  "bladder": 10.0}, at(22, 4), set()
        return klaus

    def test_once_in_the_prompt_with_the_bed_nudge(self):
        klaus = self.klaus()
        bed = needs.bed_line(klaus.scratch)
        self.assertNotIn("kahve", bed)
        text = prompt(klaus, []).replace(bed, "") + bed  # the nudge is a perception
        self.assertEqual(text.count("kahve değil yatak"), 1)

    def test_the_body_line_does_not_start_with_a_dot(self):
        with_body = cs.needs.describe
        try:
            cs.needs.describe = lambda *a, **k: ""
            text = prompt(self.klaus(), [])
        finally:
            cs.needs.describe = with_body
        self.assertNotIn("you feel . ", text)
        self.assertIn("you feel Bedenin bu kahveyi istemiyor", text)


# --------------------------------------------------------------------------- hakem-kosu25 #8

ISA_EVENING = [["uyuyor", 360], ["kafeyi açıyor ve servis yapıyor", 840],
               ["kafeyi kapatıp toparlıyor", 30], ["evde kitap okuyor", 90],
               ["uyuyor", 120]]
ISA_GOALS = ["Sofia'yı arayıp parti saatini hatırlatmak",
             "Yarınki parti için kurabiye listesini çıkarmak"]


def schedule_and_goals(text):
    part = text.split("=== YOUR SCHEDULE FOR TODAY ===", 1)[1]
    return part.index("- 20:30-22:00 evde kitap okuyor"), part.index(ISA_GOALS[0])


class TheEveningGoalsComeFirstTest(Town):
    """hakem-kosu25 #8: Isabella closed at 20:06 and lay down at 20:27; her daily_req #4/#5
    (Sofia, the list) were never nudged after closing."""

    def isabella(self, when):
        isa = resident(ISA, "the Ville:Isabella Rodriguez's apartment:main room:bed", when)
        s = isa.scratch
        s.job, s.f_daily_schedule, s.daily_req = ({"owns": ["Hobbs Cafe"]},
                                                  [list(x) for x in ISA_EVENING],
                                                  list(ISA_GOALS))
        return isa

    def test_after_closing_the_goals_come_before_the_plan(self):
        sched, goal = schedule_and_goals(prompt(self.isabella(at(20, 30)), []))
        self.assertLess(goal, sched)

    def test_in_the_afternoon_the_plan_comes_first(self):
        isa = self.isabella(at(15, 0))
        isa.scratch.f_daily_schedule = [["uyuyor", 360], ["kafede servis yapıyor", 540],
                                        ["kafede servis yapıyor", 330],
                                        ["evde kitap okuyor", 90], ["uyuyor", 120]]
        sched, goal = schedule_and_goals(prompt(isa, []))
        self.assertLess(sched, goal)

    def test_an_owner_who_closed_early_is_in_her_evening(self):
        isa = self.isabella(at(17, 30))
        isa.scratch.f_daily_schedule = [["uyuyor", 360], ["kafede servis yapıyor", 600],
                                        ["kafeyi kapatıp toparlıyor", 30],
                                        ["evde kitap okuyor", 360], ["uyuyor", 90]]
        self.assertTrue(cs._evening_free(isa.scratch))
        isa.scratch.curr_time = at(16, 10)  # still closing
        self.assertFalse(cs._evening_free(isa.scratch))

    def test_a_done_goal_goes_last(self):
        isa = self.isabella(at(20, 30))
        bought = "Parti için balon ve süs almak"
        isa.scratch.daily_req = [bought, ISA_GOALS[0]]
        isa.scratch.purchases = [(at(8, 47), "Harvey Oak Supply Store", "balon alıyor")]
        part = prompt(isa, []).split("=== YOUR SCHEDULE FOR TODAY ===", 1)[1]
        self.assertIn(f"{bought} (zaten aldın, saat 08:47)", part)
        self.assertLess(part.index(ISA_GOALS[0]), part.index(bought))


class AloneInTheEveningTest(Town):
    """hakem-kosu25 #8: Maria alone 18:41-23:00 (game, video, book) with Klaus and
    Isabella awake: 5 h 19 min without a line."""

    def town(self, when, klaus_at=LIBRARY):
        maria = resident(MARIA, MARIA_ROOM, when)
        maria.scratch.act_description = "odasında video izliyor"
        klaus = resident(KLAUS, klaus_at, when)
        klaus.scratch.act_description = "masada ders çalışıyor"
        emotions.mind(maria).set_relationship(KLAUS, reachable=True)
        return maria, klaus

    def test_an_hour_alone_names_who_is_awake(self):
        maria, _ = self.town(at(19, 0))
        maria._last_line_at = at(17, 40)
        lines = cs._company_lines(maria, set())
        self.assertEqual(len(lines), 1)
        self.assertIn("Klaus şu an kütüphanede, uyanık", lines[0])
        self.assertIn("uğrayabilir ya da çağırabilirsin", lines[0])

    def test_in_the_step_prompt(self):
        maria, _ = self.town(at(19, 0))
        self.assertIn("uğrayabilir ya da çağırabilirsin", prompt(maria, []))

    def test_the_same_building_counts(self):
        maria, _ = self.town(at(19, 0), klaus_at=KLAUS_ROOM)
        self.assertIn("Klaus şu an yurtta, odasında, uyanık", cs._company_lines(maria, set())[0])

    def test_once_an_hour(self):
        maria, _ = self.town(at(19, 0))
        self.assertTrue(cs._company_lines(maria, set()))
        maria.scratch.curr_time = at(19, 30)
        self.assertEqual(cs._company_lines(maria, set()), [])
        maria.scratch.curr_time = at(20, 1)
        self.assertTrue(cs._company_lines(maria, set()))

    def test_not_when_it_does_not_fit(self):
        maria, klaus = self.town(at(19, 0))
        maria._last_line_at = at(18, 20)  # talked 40 min ago
        self.assertEqual(cs._company_lines(maria, set()), [])
        maria._last_line_at = None
        self.assertEqual(cs._company_lines(maria, {KLAUS}), [])  # not alone
        maria.scratch.curr_time = at(21, 30)  # too late
        self.assertEqual(cs._company_lines(maria, set()), [])
        maria.scratch.curr_time = at(16, 0)  # not the evening
        self.assertEqual(cs._company_lines(maria, set()), [])
        maria.scratch.curr_time = at(19, 0)
        klaus.scratch.act_description = "yatakta uyuyor"
        self.assertEqual(cs._company_lines(maria, set()), [])

    def test_only_someone_known(self):
        maria, _ = self.town(at(19, 0))
        isa = resident(ISA, CAFE, at(19, 0))
        isa.scratch.act_description = "tezgâhta bardak siliyor"
        line = cs._company_lines(maria, set())[0]
        self.assertNotIn("Isabella", line)
        self.assertIn("Klaus", line)

