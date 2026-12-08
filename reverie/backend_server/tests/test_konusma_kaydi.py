"""A talk saved open by an autosave is closed in conversations.jsonl when it really ends."""

import datetime
import json
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace as N
from unittest import mock

import reverie

T0 = datetime.datetime(2026, 12, 7, 5, 11, 30)


class ConversationEndRecordTest(unittest.TestCase):
    """Run base_cinarli_n8_20261208_170807: f959ddfb had one line, an autosave wrote it with
    ended null, the talk ended a step later with nothing new to write, so the end was lost."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="konusma-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.makedirs(os.path.join(self.tmp, "run"))
        patcher = mock.patch.object(reverie, "fs_storage_runs", self.tmp)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.server = N(sim_code="run", personas={}, curr_time=T0)
        self.group = reverie.ConversationGroup(
            participants={"Halime Korkmaz", "Yusuf Korkmaz"}, started_at=T0)
        self.group.add_line("Halime Korkmaz", "Günaydın evlat.", T0, "Yusuf Korkmaz")
        self.path = os.path.join(self.tmp, "run", "conversations.jsonl")

    def records(self):
        with open(self.path, encoding="utf-8") as f:
            return [json.loads(ln) for ln in f]

    def store(self, **kw):
        reverie.ReverieServer._store_group(self.server, self.group, **kw)

    def test_end_after_an_autosave_with_no_new_line_is_recorded(self):
        self.store(ended=False)  # the autosave
        self.server.curr_time = T0 + datetime.timedelta(minutes=1)
        self.store()  # the talk ends
        last = self.records()[-1]
        self.assertEqual((last["id"], last["lines"]), (self.group.id, []))
        self.assertEqual(last["ended"], "2026-12-07 05:12:30")

    def test_lines_are_not_written_twice(self):
        self.store(ended=False)
        self.store()
        self.assertEqual(sum(len(r["lines"]) for r in self.records()), 1)

    def test_a_talk_never_saved_open_gets_one_ended_record(self):
        self.store()
        self.store()  # a second call has nothing to add
        recs = self.records()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["ended"], "2026-12-07 05:11:30")

    def test_an_open_save_twice_then_end_closes_once(self):
        self.store(ended=False)
        self.store(ended=False)
        self.store()
        self.store()
        self.assertEqual([r["ended"] is not None for r in self.records()], [False, True])


if __name__ == "__main__":
    unittest.main()
