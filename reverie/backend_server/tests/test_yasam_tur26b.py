"""Regression tests for run 20 (hakem-kosu20 #4, #5), round B26b: Klaus filed one feeling
in 16 hours and nothing showed whether he wrote any (feel() dropped silently); a talk
ended with nothing felt left no mark; at 19:00:20 Klaus answered Maria twice in one
second (the held spoke-over line and the fresh reply). The lines are the run's own.
No real Claude calls."""

import datetime
from unittest import mock

import reverie
from persona import emotions
from tests.test_emotions_money_needs import FreshMinds
from tests.test_persona import T0, make_persona
from tests.test_yasam_tur2 import server_with, talking
from tests.test_yasam_tur5 import item
from tests.test_yasam_tur7 import sync

KLAUS, MARIA = "Klaus Mueller", "Maria Lopez"
SEC = datetime.timedelta(seconds=10)
ASK = "Klaus, uyuyor muydun? Bu akşam pub'a gelir misin? Oyunlarla ilgili sana bir şey sormak istiyordum."
HELD = "Pub mı? Bugün yataktan kalkmayı düşünmüyorum, kusura bakma. Lena'yı arayacağım."
FRESH = "Hangi oyun? Bu akşam dışarı çıkmak istemem ama sorunu duyayım."


def logged(call):
    """What emotions printed through cli while running call()."""
    with mock.patch.object(emotions, "cli") as cli:
        call()
    return " ".join(str(c.args[0]) for c in
                    cli.print_info.call_args_list + cli.print_warning.call_args_list)


# --------------------------------------------------------------------------- 4a. dropped log

class DroppedAppraisalIsLoggedTest(FreshMinds):
    """#4: every appraisal feel() throws away prints who, which label and why, not the text."""

    def test_a_repeat_within_the_hour_is_logged_without_its_summary(self):
        klaus = make_persona(KLAUS)
        party = item(event="joy", summary="Isabella beni partiye çağırdı", valence=0.4,
                     target="Isabella Rodriguez")
        self.assertNotIn("dropped", logged(lambda: emotions.feel(klaus, [party])))
        klaus.scratch.curr_time = T0 + 5 * SEC
        out = logged(lambda: emotions.feel(klaus, [party]))
        self.assertIn(KLAUS, out)
        self.assertIn("joy", out)
        self.assertIn("dropped", out)
        self.assertNotIn("partiye", out, "the summary is the model's text, not for the log")

    def test_a_malformed_item_is_logged(self):
        klaus = make_persona(KLAUS)
        out = logged(lambda: emotions.feel(klaus, ["sevindim"]))
        self.assertIn(KLAUS, out)
        self.assertIn("dropped", out)

    def test_a_limbic_error_is_logged(self):
        klaus = make_persona(KLAUS)
        m = emotions.mind(klaus)
        with mock.patch.object(m, "feel", side_effect=TypeError("bad")):
            out = logged(lambda: emotions.feel(klaus, [item(event="worry")]))
        self.assertIn("worry", out)
        self.assertIn("dropped", out)

    def test_nothing_written_prints_nothing(self):
        klaus = make_persona(KLAUS)
        self.assertEqual(logged(lambda: emotions.feel(klaus, [])), "")


# --------------------------------------------------------------------------- 4b. scene mark

class SceneEndedUnfeltTest(FreshMinds):
    """#4: a talk that ends with no feeling named leaves one low-intensity moment in limbic."""

    LINES = [[MARIA, ASK, KLAUS], [KLAUS, FRESH, MARIA], [MARIA, "Tamam, boş ver. Lena'ya selam söyle.", KLAUS]]

    def end(self, klaus):
        maria = make_persona(MARIA, (2, 1))
        talking(klaus, MARIA, self.LINES)
        server = server_with(klaus, maria)
        with mock.patch.object(reverie, "cli"), mock.patch.object(emotions, "cli"):
            server._end_and_store_conversation(klaus, "it has gone quiet")

    def settle(self, klaus):
        """The asking window passes with nothing felt: the held moment is written (B27b)."""
        klaus.scratch.curr_time += emotions.MOMENT_WINDOW + SEC
        with mock.patch.object(emotions, "cli"):
            emotions.new_urges(klaus)

    def moments(self, klaus):
        return [e for e in emotions.mind(klaus).store.events(KLAUS) if e.get("source") == "moment"]

    def test_unfelt_talk_leaves_one_low_moment(self):
        klaus = make_persona(KLAUS)
        self.end(klaus)
        self.settle(klaus)
        marks = self.moments(klaus)
        self.assertEqual(len(marks), 1, marks)
        ap = marks[0]["appraisal"]
        ap = ap if isinstance(ap, dict) else __import__("json").loads(ap)
        self.assertIn("Maria", ap["summary"])
        self.assertLessEqual(float(ap["intensity"]), 0.2)
        self.assertEqual(float(ap["valence"]), 0.0)
        # the persona named nothing: the scorer's "manual" feelings stay untouched
        self.assertFalse([e for e in emotions.mind(klaus).store.events(KLAUS)
                          if e.get("source") == "manual"])
        self.assertIn("Maria ile konuştun", klaus._moment[1])

    def test_talks_with_the_same_people_in_a_row_are_one_mark(self):
        # 16:54-17:09: four stored talks with Isabella in fifteen minutes, one scene
        klaus = make_persona(KLAUS)
        self.end(klaus)
        klaus.scratch.curr_time = T0 + 6 * SEC * 30
        self.end(klaus)
        self.settle(klaus)
        self.assertEqual(len(self.moments(klaus)), 1)
        klaus.scratch.curr_time = T0 + datetime.timedelta(hours=2)
        self.end(klaus)
        self.settle(klaus)
        self.assertEqual(len(self.moments(klaus)), 2)

    def test_a_felt_talk_leaves_no_moment_record(self):
        klaus = make_persona(KLAUS)
        with mock.patch.object(emotions, "cli"):
            emotions.feel(klaus, [item(event="rejection", summary="Maria'yı geri çevirdim",
                                       target=MARIA)], present={MARIA})
        klaus.scratch.curr_time = T0 + 5 * SEC
        self.end(klaus)
        self.settle(klaus)
        self.assertEqual(self.moments(klaus), [])

    def test_own_lines_only_leave_nothing(self):
        klaus = make_persona(KLAUS)
        talking(klaus, MARIA, [[KLAUS, "Ben kampüse yürüyorum.", MARIA]])
        with mock.patch.object(emotions, "cli"):
            emotions.scene_ended(klaus, klaus.scratch.chat)
        self.settle(klaus)
        self.assertEqual(self.moments(klaus), [])


# --------------------------------------------------------------------------- 5. one answer

class HeldLineYieldsToFreshReplyTest(FreshMinds):
    """#5: the held spoke-over line is dropped when the same speaker answers the same
    person afresh; only one answer to Maria's question is said."""

    def doorway(self):
        maria, klaus = make_persona(MARIA, (1, 1)), make_persona(KLAUS, (2, 1))
        talking(maria, KLAUS, [])
        talking(klaus, MARIA, [])
        server = server_with(maria, klaus)
        group = reverie.ConversationGroup(participants={MARIA, KLAUS}, started_at=T0)
        server.active_conversations = {group.id: group}
        for p in (maria, klaus):
            p.scratch.conversation_group_id = group.id
        maria.scratch.chat.append([MARIA, ASK, KLAUS])
        klaus.scratch.chat.append([KLAUS, HELD, MARIA])
        sync(server, T0)
        self.assertEqual([e[1] for e in group.chat], [ASK], "Klaus spoke over Maria")
        return server, group, klaus

    def test_fresh_reply_replaces_the_held_line(self):
        server, group, klaus = self.doorway()
        klaus.scratch.chat.append([KLAUS, FRESH, MARIA])
        sync(server, T0 + SEC)
        self.assertEqual([e[1] for e in group.chat], [ASK, FRESH])

    def test_held_line_is_still_said_when_no_fresh_reply(self):
        server, group, _klaus = self.doorway()
        sync(server, T0 + SEC)
        self.assertEqual([e[1] for e in group.chat], [ASK, HELD])
