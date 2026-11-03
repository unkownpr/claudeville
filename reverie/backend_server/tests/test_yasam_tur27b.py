"""Regression tests for inceleme-b26 #4, round B27b: the "nothing felt" moment of a talk
was written into limbic at the talk's end, before the wake step asked the persona how
it felt; a feeling named at the wake (the designed path) left the neutral mark too.
The mark now waits for the asking step. No real Claude calls."""

import datetime
from unittest import mock

import reverie
from persona import emotions
from tests.test_emotions_money_needs import FreshMinds
from tests.test_persona import T0, make_persona
from tests.test_yasam_tur2 import server_with, talking
from tests.test_yasam_tur5 import item

KLAUS, MARIA = "Klaus Mueller", "Maria Lopez"
SEC = datetime.timedelta(seconds=10)
# five lines: a scene, Klaus is woken once to say how it felt (wake_for_scene)
SCENE = [[MARIA, "Klaus, bu akşam pub'a gelir misin?", KLAUS],
         [KLAUS, "Hangi oyun? Sorunu duyayım.", MARIA],
         [MARIA, "Zar atıyoruz, bir kural tartışması var.", KLAUS],
         [KLAUS, "Kural kitabını getiririm, merak etme.", MARIA],
         [MARIA, "Harika, Lena'ya da selam söyle.", KLAUS]]
WARM = item(event="joy", summary="Maria beni oyuna çağırdı", valence=0.5, target=MARIA)


class UnfeltMarkWaitsForTheAskTest(FreshMinds):
    """#4: the neutral moment is written only when the asking step passed with nothing felt."""

    def end(self, klaus, lines=SCENE):
        maria = make_persona(MARIA, (2, 1))
        talking(klaus, MARIA, lines)
        server = server_with(klaus, maria)
        with mock.patch.object(reverie, "cli"), mock.patch.object(emotions, "cli"):
            server._end_and_store_conversation(klaus, "it has gone quiet")

    def step(self, klaus, feelings=(), prompted=True):
        """One sim step in persona order: skip check, prompt, the reply's feelings."""
        klaus.scratch.curr_time += SEC
        with mock.patch.object(emotions, "cli"):
            woken = emotions.new_urges(klaus)
            nudge = emotions.moment_line(klaus) if prompted else ""
            emotions.feel(klaus, list(feelings), present={MARIA})
        return woken, nudge

    def events(self, klaus, source):
        return [e for e in emotions.mind(klaus).store.events(KLAUS) if e.get("source") == source]

    def test_a_feeling_named_at_the_wake_leaves_no_neutral_mark(self):
        klaus = make_persona(KLAUS)
        self.end(klaus)
        self.assertEqual(self.events(klaus, "moment"), [], "marked before he was asked")
        woken, nudge = self.step(klaus, [WARM])
        self.assertTrue(woken)
        self.assertIn("feelings", nudge)
        self.step(klaus)
        self.step(klaus)
        self.assertEqual(self.events(klaus, "moment"), [])
        self.assertEqual(len(self.events(klaus, "manual")), 1)

    def test_asked_and_nothing_felt_leaves_one_mark_the_step_after(self):
        klaus = make_persona(KLAUS)
        self.end(klaus)
        _woken, nudge = self.step(klaus)
        self.assertTrue(nudge)
        self.assertEqual(self.events(klaus, "moment"), [], "the reply is still to come")
        self.step(klaus)
        marks = self.events(klaus, "moment")
        self.assertEqual(len(marks), 1, marks)
        self.step(klaus)
        self.assertEqual(len(self.events(klaus, "moment")), 1)

    def test_a_prompt_in_the_talks_last_step_is_not_the_ask(self):
        # the farewell step is prompted, then the talk ends in the same curr_time
        klaus = make_persona(KLAUS)
        with mock.patch.object(emotions, "cli"):
            emotions.moment_line(klaus)
        self.end(klaus)
        klaus.scratch.curr_time += SEC
        with mock.patch.object(emotions, "cli"):
            emotions.new_urges(klaus)
        self.assertEqual(self.events(klaus, "moment"), [])

    def test_never_asked_within_the_window_is_marked_after_it(self):
        # asleep or walking off: no prompt, the window passes
        klaus = make_persona(KLAUS)
        self.end(klaus)
        self.step(klaus, prompted=False)
        self.assertEqual(self.events(klaus, "moment"), [])
        klaus.scratch.curr_time = T0 + emotions.MOMENT_WINDOW + 2 * SEC
        self.step(klaus, prompted=False)
        self.assertEqual(len(self.events(klaus, "moment")), 1)

    def test_a_talk_with_others_after_it_marks_the_first_one(self):
        # Maria's moment is overwritten by the next talk: its ask is gone
        klaus = make_persona(KLAUS)
        self.end(klaus, SCENE[:2])
        isa = "Isabella Rodriguez"
        klaus.scratch.curr_time += SEC
        talking(klaus, isa, [[isa, "Kahven hazır Klaus.", KLAUS]])
        server = server_with(klaus, make_persona(MARIA, (2, 1)), make_persona(isa, (3, 1)))
        with mock.patch.object(reverie, "cli"), mock.patch.object(emotions, "cli"):
            server._end_and_store_conversation(klaus, "it has gone quiet")
        marks = self.events(klaus, "moment")
        self.assertEqual(len(marks), 1, marks)
