import json
import sqlite3
import unittest
from contextlib import closing

from office.config import ConfigError
from office.demo import fill
from office.records import MASK, Records, clean, current_activity
from office.tests import OfficeCase


class Wall(OfficeCase):
    def test_cards_are_counted_in_the_column_of_their_status(self):
        for status in ("triage", "todo", "scheduled", "ready", "blocked", "review", "archived"):
            self.demo.card("shop", status, "maker", status)
        self.demo.card("default", "fresh", "maker", "done", completed_at=int(self.clock()) - 3600)
        self.demo.card("default", "old", "maker", "done", completed_at=int(self.clock()) - 25 * 3600)
        making, checking = self.demo.card("shop", "making", "maker"), self.demo.card("shop", "checking", "maker")
        self.demo.start(making, "maker")
        self.demo.start(checking, "checker", reviewing=True)
        state = self.state()
        self.assertEqual(state["stages"], {"waiting": 5, "development": 1, "review": 2, "done": 1})
        self.assertEqual([c["title"] for c in state["cards"] if c["blocked"]], ["blocked"])
        self.assertEqual(self.card(checking)["who"], "Moss")

    def test_ticket_and_link_come_from_the_title(self):
        config = self.configure(jira_base_url="https://tickets.example.com/")
        card = self.demo.card("shop", "[Q3] [KITE-12] UTF-8 names", "maker")
        self.assertEqual(self.card(card)["ticket"], "KITE-12")
        self.assertEqual(Records(config, self.clock).card(card)["url"], "https://tickets.example.com/browse/KITE-12")
        self.assertEqual(self.records.card(card)["url"], "")

    def test_a_missing_or_locked_board_only_empties_itself(self):
        self.demo.card("shop", "here", "maker")
        self.demo.card("default", "there", "maker")
        path = self.folder / "home/kanban/boards/shop/kanban.db"
        with closing(sqlite3.connect(path, isolation_level=None)) as db:
            db.execute("PRAGMA locking_mode=EXCLUSIVE")
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute("BEGIN EXCLUSIVE")
            state = self.state()
        self.assertEqual([c["title"] for c in state["cards"]], ["there"])
        self.assertEqual({b["slug"]: b["ok"] for b in state["boards"]}, {"default": True, "shop": False})
        path.write_bytes(b"this is not a database, whatever its name says")
        self.assertEqual([c["title"] for c in self.state()["cards"]], ["there"])
        path.unlink()
        self.assertEqual([c["title"] for c in self.state()["cards"]], ["there"])

    def test_a_cleanly_closed_wal_board_is_read_without_creating_files(self):
        self.demo.card("shop", "here", "maker")
        folder = self.folder / "home/kanban/boards/shop"
        for extra in folder.glob("kanban.db-*"):
            extra.unlink()
        self.assertEqual(self.state()["stages"]["waiting"], 1)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["board.json", "kanban.db"])


class Handoffs(OfficeCase):
    def test_each_kind_names_giver_and_taker(self):
        card = self.demo.card("shop", "[KITE-1] kite", "maker")
        self.demo.start(card, "maker")
        sent = self.demo.request_review(card, "checker")
        self.demo.start(card, "checker", reviewing=True)
        back = self.demo.request_changes(card, "maker")
        self.demo.start(card, "checker", reviewing=True)
        done = self.demo.complete(card)
        state = self.state()
        self.assertEqual([(h["event"], h["kind"], h["from"], h["to"]) for h in state["handoffs"]],
                         [(sent, "review_requested", "maker", "checker"), (back, "changes_requested", "checker", "maker"),
                          (done, "completed", "checker", "")])
        self.assertEqual(state["cursors"]["shop"], done)
        self.assertEqual(self.records.card(card)["returned"], 1)
        self.clock.sleep(3600)
        self.assertEqual(self.state()["handoffs"], [])

    def test_a_restarted_run_is_not_a_new_stage(self):
        card = self.demo.card("shop", "kite", "maker")
        for _ in range(3):
            self.demo.start(card, "maker")
        self.demo.request_review(card, "checker")
        self.demo.start(card, "checker", reviewing=True)
        self.assertEqual([(s["step"], s["who"]) for s in self.records.card(card)["timeline"]],
                         [("created", ""), ("started", "Pip"), ("sent", "Pip"), ("reviewing", "Moss")])


class People(OfficeCase):
    def test_a_bot_with_two_cards_is_there_twice_with_the_right_cards(self):
        first, second = self.demo.card("shop", "one", "maker"), self.demo.card("default", "two", "maker")
        self.demo.start(first, "maker")
        self.demo.start(second, "maker")
        self.demo.work(first, "read_file")
        self.demo.work(second, "terminal")
        self.assertEqual({b["card"]: b["activity"] for b in self.state()["bots"]}, {first: "read", second: "run"})

    def test_helpers_belong_to_the_session_that_started_them(self):
        card = self.demo.card("shop", "one", "maker")
        self.demo.start(card, "maker")
        profile, helper = self.demo.helper(card, "web_search")
        self.demo.on_profile(profile, ("INSERT INTO sessions VALUES ('deep','subagent','',?,?,NULL,?,'tool running: patch')",
                                       (helper, self.clock(), self.clock())))
        [bot] = self.state()["bots"]
        self.assertEqual([h["activity"] for h in bot["helpers"]], ["research", "write"])
        self.demo.end_session(profile, helper)
        self.assertEqual([h["id"] for h in self.state()["bots"][0]["helpers"]], ["deep"])

    def test_a_silent_session_keeps_its_card_and_a_silent_chat_leaves(self):
        card = self.demo.card("shop", "one", "maker")
        self.demo.start(card, "maker")
        self.demo.chat("lead", "discord", "talk")
        self.assertEqual({b["profile"]: b["source"] for b in self.state()["bots"]}, {"maker": "kanban", "lead": "discord"})
        self.clock.sleep(301)
        self.assertEqual([(b["card"], b["activity"]) for b in self.state()["bots"]], [(card, "quiet")])

    def test_a_missing_session_database_leaves_the_bot_at_its_card(self):
        card = self.demo.card("shop", "one", "maker")
        self.demo.start(card, "maker")
        (self.folder / "home/profiles/maker/state.db").unlink()
        self.assertEqual([(b["card"], b["activity"]) for b in self.state()["bots"]], [(card, "quiet")])

    def test_last_five_activities_without_repeats_or_content(self):
        self.demo.chat("maker", "cli", "talk")
        for tool in ("web_search", "read_file", "patch", "terminal", "terminal", "vision_analyze", "delegate_task"):
            self.demo.tool("maker", "talk", tool)
        found = self.records.activities("maker", "")
        self.assertEqual([a["activity"] for a in found], ["delegate", "look", "run", "write", "read"])
        self.assertNotIn("never shown", json.dumps(found))
        self.assertEqual(self.records.activities("../maker", ""), [])

    def test_only_the_tool_name_is_taken_from_a_status_line(self):
        for line, activity in (("tool running: terminal", "run"), ("executing 3 tools concurrently: read_file, patch", "read"),
                               ("terminal command running (30s elapsed)", "run"), ("receiving stream response", "think"),
                               ("delegate_task: subagent running terminal (iteration 8)", "delegate"), (None, "think"),
                               ("tool running: mcp__github__get_commit", "github"), ("tool running: something_new", "tool")):
            self.assertEqual(current_activity(line), activity, line)


class Questions(OfficeCase):
    def ask(self, *comments, status="blocked"):
        card = self.demo.card("shop", "one", "maker", status)
        for text in comments:
            self.clock.sleep(1)
            self.demo.comment(card, text)
        return card

    def texts(self):
        return [q["text"] for q in self.state()["questions"]]

    def test_the_newest_open_question_without_its_evidence(self):
        self.ask("[QUESTION] old?", "[QUESTION]\nNew?\n---\nlog lines", "a remark")
        self.assertEqual(self.texts(), ["New?"])

    def test_answered_held_and_moving_cards_are_left_out(self):
        self.ask("[QUESTION] a?", "[DECIDED] yes")
        self.ask("[QUESTION] b?", "[ON HOLD] next week")
        self.ask("[QUESTION] c?", status="todo")
        self.assertEqual(self.texts(), [])
        self.ask("[DECIDED] earlier", "[ON HOLD] earlier", "[QUESTION] d?", status="triage")
        self.assertEqual(self.texts(), ["d?"])

    def test_a_hold_ends_when_the_card_is_blocked_again(self):
        card = self.ask("[QUESTION] a?", "[ON HOLD] next week")
        self.clock.sleep(1)
        self.demo.event(card, "blocked", reason="again")
        self.assertEqual(self.texts(), ["a?"])

    def test_the_reason_is_the_first_line_of_the_newest_mark(self):
        card = self.ask("[BLOCKED] shop closed\nmore", "[ON HOLD]\n\n  until Monday  \nmore", "a remark")
        self.assertEqual(self.records.card(card)["reason"], "until Monday")
        plain = self.demo.card("shop", "two", "maker", "blocked")
        self.demo.event(plain, "blocked", reason="no paint left\nmore")
        self.assertEqual(self.records.card(plain)["reason"], "no paint left")


class Text(OfficeCase):
    def test_keys_are_masked_everywhere_card_text_is_shown(self):
        key = "sk-" + "demo" * 6
        card = self.demo.card("shop", f"use {key}", "maker")
        self.demo.block(card, f"[QUESTION] is {key} old?")
        shown = json.dumps([self.state(), self.records.card(card)])
        self.assertNotIn(key, shown)
        self.assertEqual(self.state()["questions"][0]["text"], f"is {MASK} old?")

    def test_what_counts_as_a_key(self):
        for secret in ("ghp_" + "a1" * 18, "xox" + "b-12345678-abc", "AKIA" + "ABCD1234" * 2, "0x" + "ab" * 32,
                       "eyJ" + "hbGciOiJI.eyJzdWIiOiIx.c2ln", "Ab1" * 12, "-----BEGIN " + "PRIVATE KEY-----\nabc\ndef"):
            self.assertEqual(clean(f"x {secret}", 500), f"x {MASK}", secret)
        self.assertEqual(clean("password: tulip-garden, then", 99), f"password: {MASK}, then")
        for harmless in ("commit " + "ab" * 20, "https://example.com/Some/Long/Path/With/Words/And/Number/60",
                         "feature/KITE-12-a-rather-long-Branch-name-for-kites", "secret: 7 of 9"):
            self.assertEqual(clean(harmless, 500), harmless)


class Settings(OfficeCase):
    def test_mistakes_are_named(self):
        for settings, words in (({"colour": 1}, "colour"), ({"port": "8113"}, "port"), ({"language": "xx"}, "language"),
                                ({"projects": {"shop": {"color": "red"}}}, "shop"), ({"jira_base_url": "javascript:x"}, "jira"),
                                ({"lan": {"enabled": True}}, "hosts"), ({"lan": {"hosts": ["https://a"]}}, "hosts"),
                                ({"ticket_pattern": "("}, "ticket_pattern"), ({"marks": {"hold": ""}}, "marks")):
            with self.assertRaisesRegex(ConfigError, words):
                self.configure(**settings)

    def test_the_demo_fills_an_office(self):
        fill(self.demo, crowd=True)
        state = self.state()
        self.assertGreaterEqual(len(state["cards"]), 59)
        self.assertEqual(len(state["questions"]), 1)


if __name__ == "__main__":
    unittest.main()
