import os
import sqlite3
import time
import unittest
from contextlib import closing
from unittest import mock

from office import databases
from office.databases import Databases
from office.demo import close_meeting, fill, fill_runs, open_meeting, open_talk, set_alerts, set_gauges, speak
from office.records import Records
from office.tests import OfficeCase
from office.tests.test_meetings import MEETINGS


class KeptCase(OfficeCase):
    settings = {"replay": True, "signals": "home/signals.json", "meetings": MEETINGS, "runs": {"prefix": "run-", "folder": "home/runs"}}

    def setUp(self):
        super().setUp()
        self.opened = []

        def read_only(path, real=databases.read_only):
            self.opened.append(path)
            return real(path)

        watch = mock.patch("office.databases.read_only", read_only)
        watch.start()
        self.addCleanup(watch.stop)

    def leave_alone(self):
        """As if nobody had written to any database for some seconds."""
        past = time.time_ns() - 20_000_000_000
        for path in self.folder.rglob("*.db*"):
            os.utime(path, ns=(past, past))

    def look(self):
        """(the state, how many databases were opened for it)"""
        self.opened.clear()
        return self.state(), len(self.opened)


class Kept(KeptCase):
    def test_a_database_that_did_not_change_is_not_opened_again(self):
        fill(self.demo)
        self.leave_alone()
        before, opened = self.look()
        self.assertGreater(opened, 10)
        self.assertEqual(self.look(), (before, 0))

    def test_only_the_database_that_changed_is_opened(self):
        fill(self.demo)
        self.leave_alone()
        self.look()
        self.demo.card("shop", "a new one", "maker")
        state, _ = self.look()
        self.assertIn("a new one", [card["title"] for card in state["cards"]])
        self.assertEqual({path.parent.name for path in self.opened}, {"shop"})

    def test_a_new_handoff_is_there_at_the_next_look(self):
        card = self.demo.card("shop", "kite", "maker")
        self.demo.start(card, "maker")
        path = self.folder / "home/kanban/boards/shop/kanban.db"
        with closing(sqlite3.connect(path)) as hermes:          # as long as it is connected, new records are only in the -wal file
            hermes.execute("PRAGMA wal_autocheckpoint=0")
            hermes.execute("SELECT count(*) FROM tasks").fetchone()
            self.leave_alone()
            before, _ = self.look()
            self.assertEqual((before["handoffs"], before["replay"], self.look()[1]), ([], [], 0))
            unchanged = path.stat().st_mtime_ns
            self.demo.request_review(card, "checker")
            after, _ = self.look()
            self.assertEqual(path.stat().st_mtime_ns, unchanged)
        for handoffs in (after["handoffs"], after["replay"]):
            self.assertEqual([(event["kind"], event["from"], event["to"]) for event in handoffs], [("review_requested", "maker", "checker")])
        self.assertEqual(after["stages"]["review"], 1)

    def test_what_a_bot_does_is_there_at_the_next_look(self):
        card = self.demo.card("shop", "kite", "maker")
        self.demo.start(card, "maker")
        self.leave_alone()
        self.look()
        self.demo.work(card, "patch")
        self.assertEqual(self.look()[0]["jobs"][0]["activity"], "write")

    def test_a_quick_second_write_with_the_same_time_and_size_is_seen(self):
        path, databases_ = self.folder / "quick.db", Databases()
        with closing(sqlite3.connect(path, isolation_level=None)) as db:
            db.execute("CREATE TABLE word (text)")
            db.execute("INSERT INTO word VALUES ('one')")
            ask = lambda: databases_.ask(path, "word", lambda answers: answers.execute("SELECT text FROM word").fetchone()[0])
            about = path.stat()
            self.assertEqual(ask(), "one")
            db.execute("UPDATE word SET text = 'two'")
            os.utime(path, ns=(about.st_atime_ns, about.st_mtime_ns))
            self.assertEqual((path.stat().st_mtime_ns, path.stat().st_size), (about.st_mtime_ns, about.st_size))
            self.assertEqual(ask(), "two")

    def test_a_write_that_took_long_to_finish_is_seen_after_twice_that_time(self):
        path, databases_ = self.folder / "slow.db", Databases()
        with closing(sqlite3.connect(path, isolation_level=None)) as db:
            db.execute("CREATE TABLE word (text)")
            db.execute("INSERT INTO word VALUES ('one')")
            ask = lambda: databases_.ask(path, "word", lambda answers: answers.execute("SELECT text FROM word").fetchone()[0])
            written = time.time_ns()
            seconds = lambda age: mock.patch("time.time_ns", lambda: written + age * 1_000_000_000)
            os.utime(path, ns=(written, written))
            with seconds(5):
                self.assertEqual(ask(), "one")
            db.execute("UPDATE word SET text = 'two'")          # in the file since `written`, but readers see it only now
            os.utime(path, ns=(written, written))
            for age, word in ((7, "one"), (8, "two"), (10, "two")):
                with seconds(age):
                    self.assertEqual(ask(), word, age)

    def test_a_question_that_asks_for_more_gets_one_view_of_the_file(self):
        path, databases_ = self.folder / "word.db", Databases()
        with closing(sqlite3.connect(path, isolation_level=None)) as db:
            db.execute("CREATE TABLE word (text)")
            db.execute("INSERT INTO word VALUES ('one')")
            first, second = "SELECT text FROM word", "SELECT max(text) FROM word"
            self.leave_alone()
            databases_.ask(path, "word", lambda answers: answers.execute(first).fetchone()[0])

            def question(answers):
                one = answers.execute(first).fetchone()[0]
                if len(seen) == 0:
                    db.execute("UPDATE word SET text = 'two'")      # after the kept row was used, and before the new query
                seen.append(one)
                return one, answers.execute(second).fetchone()[0]

            seen = []
            self.assertEqual(databases_.ask(path, "word", question), ("two", "two"))
            self.assertEqual(seen, ["one", "two"])

    def test_a_database_that_is_gone_is_not_remembered(self):
        self.demo.card("shop", "kite", "maker")
        self.leave_alone()
        self.assertEqual(len(self.look()[0]["cards"]), 1)
        for path in (self.folder / "home/kanban/boards/shop").glob("kanban.db*"):
            path.unlink()
        self.assertEqual(self.look()[0]["cards"], [])


class OnTime(KeptCase):
    """What depends on the clock changes on the second, although no database changes and none is read."""

    def changes_at(self, end, shown):
        """`shown(state)` is true until `end` and false from then on. Looks shortly before are what keeps the rows."""
        self.leave_alone()
        self.clock.now = end - 2
        self.look()
        self.clock.now = end - 1
        state, opened = self.look()
        self.assertTrue(shown(state))
        self.assertEqual(opened, 0)
        self.clock.now = end
        state, opened = self.look()
        self.assertFalse(shown(state))
        self.assertEqual(opened, 0)

    def setUp(self):
        super().setUp()
        self.clock.now = 1_900_000_050.0        # `coarse` moments are multiples of 600, and none of these ends is one

    def test_a_finished_card_leaves_after_a_day(self):
        self.demo.finish_card(self.demo.card("shop", "kite", "maker"))
        self.changes_at(self.clock() + 24 * 3600, lambda state: state["stages"]["done"] == 1)

    def test_a_finished_run_leaves_after_a_day(self):
        cards = self.demo.run("shop", "small", {"one": ("One", ()), "two": ("Two", ("one",))})
        for card in cards.values():
            self.demo.finish_card(card)
        self.changes_at(self.clock() + 24 * 3600, lambda state: len(state["lines"]) == 1)

    def test_a_handoff_leaves_after_fifteen_minutes_and_its_replay_after_a_day(self):
        begin = self.clock()
        self.demo.finish_card(self.demo.card("shop", "kite", "maker"))
        self.changes_at(begin + 900, lambda state: len(state["handoffs"]) == 2)
        self.changes_at(begin + 24 * 3600, lambda state: len(state["replay"]) == 2)

    def test_a_silent_chat_leaves_after_five_minutes(self):
        self.demo.chat("writer", "discord", "cafe")
        self.changes_at(self.clock() + 300, lambda state: [job["profile"] for job in state["jobs"]] == ["writer"])

    def test_a_meeting_ends_after_six_hours_and_leaves_ten_minutes_later(self):
        begin = self.clock()
        open_meeting(self.demo, self.demo.card("shop", "idea", "scout", "triage"))
        end = begin + 6 * 3600
        self.changes_at(end, lambda state: state["meetings"][0]["end"] is None)
        self.changes_at(end + 600, lambda state: len(state["meetings"]) == 1)

    def test_a_talk_ends_after_fifteen_silent_minutes(self):
        speak(self.demo, open_talk(self.demo), "scout")
        self.changes_at(self.clock() + 900, lambda state: state["meetings"][0]["end"] is None)

    def test_alerts_and_gauges_get_old_after_twenty_minutes(self):
        set_gauges(self.demo)
        set_alerts(self.demo, "backup")
        updated = self.state()["signals"]["updated"]
        self.changes_at(updated + 1201, lambda state: not state["signals"]["old"])


class NothingKept(dict):
    def __setitem__(self, *_):
        pass


class LikeWithoutMemory(KeptCase):
    def test_a_whole_day_looks_the_same(self):
        fill(self.demo)
        fill_runs(self.demo)
        set_gauges(self.demo)
        set_alerts(self.demo, "backup")
        meeting = open_meeting(self.demo, self.demo.card("shop", "idea", "scout", "triage"))
        self.clock.sleep(20)
        speak(self.demo, meeting, "maker")
        close_meeting(self.demo, meeting)
        talk = open_talk(self.demo)
        self.clock.sleep(20)
        speak(self.demo, talk, "writer")
        begin = self.clock()
        self.leave_alone()
        plain = Records(self.config, self.clock)
        plain.databases.kept = NothingKept()
        moments = sorted({limit + step for limit in (0, 280, 300, 600, 880, 900, 1200, 1480, 1500, 6 * 3600, 24 * 3600 - 7200, 24 * 3600)
                          for step in (-40, -21, -20, -19, -1, 0, 1, 2)} | set(range(0, 25 * 3600, 1777)))
        opened, needed = 0, 0
        for moment in [*moments, 3600, 0, -30]:             # and the clock is set back
            self.clock.now = begin + moment
            kept, count = self.look()
            opened += count
            self.opened.clear()
            self.assertEqual(kept, plain.state(), moment)
            needed += len(self.opened)
        self.assertLess(opened, needed / 2)


if __name__ == "__main__":
    unittest.main()
