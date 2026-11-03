"""Regression tests for run 16's compactions inside scenes: 6 of 9 fell on social beats,
4 at the ceiling, each person walking into a long scene with 150K+ of context. Alone
(nobody in the room or in sight, no talk, no beat, no live scene, no guest waiting) the
context is compacted early, from SOLO_COMPACTION_TOKENS, so a scene starts from an
empty one. No real Claude calls."""

from unittest import mock

from persona import money
from persona.prompt_template import claude_structure as cs
from tests.test_yasam_tur9a import CAFE, COUNTER, MIN, OWNERS, wallet
from tests.test_yasam_tur9b import at
from tests.test_yasam_tur14b import DORM_ROOM, Town, client_for, resident

ISA, MARIA, KLAUS = "Isabella Rodriguez", "Maria Lopez", "Klaus Mueller"
LIMIT = cs.COMPACTION_TOKEN_LIMIT
SOLO = getattr(cs, "SOLO_COMPACTION_TOKENS", 130_000)  # red run: missing before the fix


class EarlyCompactionAloneTest(Town):

    def client(self, p):
        client, patcher = client_for(p)
        self.addCleanup(patcher.stop)
        return client

    def klaus_alone(self):
        klaus = resident(KLAUS, DORM_ROOM, at(14, 0))
        klaus.scratch.act_description = "odasında masada makale okuyor"
        return klaus

    def test_constant(self):
        self.assertEqual(cs.SOLO_COMPACTION_TOKENS, 130_000)
        self.assertLess(cs.SOLO_COMPACTION_TOKENS, LIMIT)

    def test_alone_over_the_solo_mark_compacts(self):
        client = self.client(self.klaus_alone())
        self.assertTrue(client._compaction_due(135_000))

    def test_alone_under_the_solo_mark_waits(self):
        client = self.client(self.klaus_alone())
        self.assertFalse(client._compaction_due(125_000))

    def test_maria_in_the_room_waits(self):
        klaus = self.klaus_alone()
        klaus._in_room = [MARIA]
        self.assertFalse(self.client(klaus)._compaction_due(135_000))

    def test_someone_in_sight_waits(self):
        klaus = self.klaus_alone()
        klaus._in_sight = [MARIA]
        self.assertFalse(self.client(klaus)._compaction_due(135_000))

    def test_in_a_talk_waits(self):
        klaus = self.klaus_alone()
        klaus.scratch.chatting_with = MARIA
        self.assertFalse(self.client(klaus)._compaction_due(135_000))
        klaus.scratch.chatting_with = None
        klaus.scratch.conversation_group_id = "g"
        self.assertFalse(self.client(klaus)._compaction_due(135_000))

    def test_goodbye_step_waits(self):
        klaus = self.klaus_alone()
        klaus._farewell_now = True
        self.assertFalse(self.client(klaus)._compaction_due(135_000))

    def test_live_scene_waits(self):
        # The talk's last line 30 s ago, Maria still in the building
        klaus = self.klaus_alone()
        now = klaus.scratch.curr_time
        klaus.scratch.chat = [[MARIA, "Yarın görüşürüz Klaus."]]
        klaus._last_line_at = now - MIN // 2
        klaus._in_building = [MARIA]
        self.assertFalse(self.client(klaus)._compaction_due(135_000))

    def test_owner_alone_in_her_cafe_compacts_a_guest_waiting_does_not(self):
        with mock.patch.object(money, "OWNERS", OWNERS):
            isa = resident(ISA, COUNTER, at(15, 0))
            isa.scratch.act_description = "tezgâhta bardak siliyor"
            isa.scratch.job = {"owns": ["Hobbs Cafe"]}
            client = self.client(isa)
            self.assertTrue(client._compaction_due(135_000), "no guest: alone")
            maria = wallet(MARIA, "masada oturuyor", CAFE, at=at(14, 52))
            money.update(maria, OWNERS)
            self.assertTrue(client._guest_unserved())
            self.assertFalse(client._compaction_due(135_000), "a guest waits")

    def test_over_the_limit_unchanged(self):
        # Company far from the ceiling still defers, alone still compacts
        klaus = self.klaus_alone()
        klaus._in_room = [MARIA]
        klaus.scratch.chatting_with = MARIA
        klaus.scratch.conversation_group_id = "g"
        klaus._last_line_at = klaus.scratch.curr_time - 10 * MIN
        client = self.client(klaus)
        self.assertFalse(client._compaction_due(165_000))
        klaus._in_room = []
        self.assertTrue(client._compaction_due(165_000))
