import json
import sqlite3
import time
import unittest
from contextlib import closing

from office.config import ConfigError
from office.demo import fill, fill_one_team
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

    def test_a_card_that_was_archived_at_once_still_has_its_title(self):
        card = self.demo.card("shop", "[KITE-1] kite", "maker")
        self.demo.start(card, "maker")
        self.demo.complete(card)
        self.demo.set(card, status="archived")
        self.assertEqual([h["title"] for h in self.state()["handoffs"]], ["[KITE-1] kite"])

    def test_a_restarted_run_is_not_a_new_stage(self):
        card = self.demo.card("shop", "kite", "maker")
        for _ in range(3):
            self.demo.start(card, "maker")
        self.demo.request_review(card, "checker")
        self.demo.start(card, "checker", reviewing=True)
        self.assertEqual([(s["step"], s["who"]) for s in self.records.card(card)["timeline"]],
                         [("created", ""), ("started", "Pip"), ("sent", "Pip"), ("reviewing", "Moss")])

    def test_going_back_to_the_waiting_column_is_a_stage_change(self):
        card = self.demo.card("shop", "kite", "maker")
        self.demo.event(card, "dependency_wait", reason="parent_not_done")
        self.demo.event(card, "review_reopened", status="ready")
        self.assertEqual([s["step"] for s in self.records.card(card)["timeline"]], ["created", "depends", "reopened"])


class People(OfficeCase):
    def test_every_card_is_a_job_and_all_chats_together_are_one(self):
        cards = fill_one_team(self.demo, 7)
        jobs = [job for job in self.state()["jobs"] if job["profile"] == "scout"]
        self.assertEqual([job["card"] for job in jobs if job["card"]], cards)
        [chats] = [job for job in jobs if not job["card"]]
        self.assertEqual((chats["source"], [chat["source"] for chat in chats["chats"]]), ("other", ["slack", "discord"])
                         if chats["chats"][0]["source"] == "slack" else ("other", ["discord", "slack"]))

    def test_two_cards_never_share_a_session(self):
        first, second = (self.demo.card("shop", "Same title", "maker") for _ in range(2))
        self.demo.start(first, "maker")
        self.demo.start(second, "maker")
        self.demo.on_board("shop", ("DELETE FROM task_events WHERE kind='owner_admitted' AND task_id=?", (second.split("/")[1],)))
        self.demo.end_session(*self.demo.sessions[second])
        self.assertEqual({job["card"]: bool(job["session"]) for job in self.state()["jobs"]}, {first: True, second: False})

    def test_two_cards_are_two_jobs_with_their_own_activity(self):
        first, second = self.demo.card("shop", "one", "maker"), self.demo.card("default", "two", "maker")
        self.demo.start(first, "maker")
        self.demo.start(second, "maker")
        self.demo.work(first, "read_file")
        self.demo.work(second, "terminal")
        self.assertEqual({j["card"]: j["activity"] for j in self.state()["jobs"]}, {first: "read", second: "run"})

    def test_helpers_belong_to_the_session_that_started_them(self):
        card = self.demo.card("shop", "one", "maker")
        self.demo.start(card, "maker")
        profile, helper = self.demo.helper(card, "web_search")
        self.demo.on_profile(profile, ("INSERT INTO sessions VALUES ('deep','subagent','',?,?,NULL,?,'tool running: patch',NULL,NULL,NULL)",
                                       (helper, self.clock(), self.clock())))
        [job] = self.state()["jobs"]
        self.assertEqual([h["activity"] for h in job["helpers"]], ["research", "write"])
        self.demo.end_session(profile, helper)
        self.assertEqual([h["id"] for h in self.state()["jobs"][0]["helpers"]], ["deep"])

    def test_a_silent_session_keeps_its_card_and_a_silent_chat_leaves(self):
        card = self.demo.card("shop", "one", "maker")
        self.demo.start(card, "maker")
        self.demo.chat("lead", "discord", "talk")
        self.assertEqual({j["profile"]: j["source"] for j in self.state()["jobs"]}, {"maker": "kanban", "lead": "discord"})
        self.clock.sleep(301)
        self.assertEqual([(j["card"], j["activity"]) for j in self.state()["jobs"]], [(card, "quiet")])

    def test_a_missing_session_database_leaves_the_bot_at_its_card(self):
        card = self.demo.card("shop", "one", "maker")
        self.demo.start(card, "maker")
        (self.folder / "home/profiles/maker/state.db").unlink()
        self.assertEqual([(j["card"], j["activity"]) for j in self.state()["jobs"]], [(card, "quiet")])

    def test_last_five_activities_count_every_use_and_show_no_content(self):
        self.demo.chat("maker", "cli", "talk")
        start = self.clock()
        for tool in ("web_search", "read_file", "patch", "terminal", "terminal", "terminal", "vision_analyze"):
            self.clock.sleep(1)
            self.demo.tool("maker", "talk", tool)
        found = self.records.activities("maker", [])
        self.assertEqual([(a["activity"], a["at"] - start) for a in found],
                         [("look", 7), ("run", 6), ("run", 5), ("run", 4), ("write", 3)])
        self.assertNotIn("never shown", json.dumps(found))
        self.assertEqual(self.records.activities("../maker", []), [])

    def test_the_activities_of_all_chats_of_a_bot_are_one_list(self):
        for source, tool in (("discord", "read_file"), ("slack", "terminal"), ("cli", "patch"), ("discord", "web_search")):
            self.clock.sleep(1)
            self.demo.chat("lead", source, f"{source}-{tool}")
            self.demo.tool("lead", f"{source}-{tool}", tool)
        [job] = self.state()["jobs"]
        found = self.records.activities("lead", [chat["session"] for chat in job["chats"]][:3])
        self.assertEqual([a["activity"] for a in found], ["research", "write", "run"])

    def test_only_the_tool_name_is_taken_from_a_status_line(self):
        for line, activity in (("tool running: terminal", "run"), ("executing 3 tools concurrently: read_file, patch", "read"),
                               ("concurrent tools running (30s, 2 remaining: terminal, patch)", "run"),
                               ("terminal command running (30s elapsed)", "run"), ("receiving stream response", "think"),
                               ("delegate_task: subagent running terminal (iteration 8)", "delegate"), (None, "think"),
                               ("tool running: mcp__github__get_commit", "github"), ("tool running: something_new", "tool")):
            self.assertEqual(current_activity(line), activity, line)


class Workshop(OfficeCase):
    settings = {"workshop": {"lead": ["bench-7001"]}}

    def mark(self, profile="lead"):
        return [job.get("workshop") for job in self.state()["jobs"] if job["profile"] == profile]

    def test_a_chat_in_a_listed_place_or_a_thread_there_is_marked(self):
        self.demo.chat("lead", "discord", "bench", place="bench-7001")
        self.assertEqual(self.mark(), ["talking"])
        self.demo.end_session("lead", "bench")
        self.demo.chat("lead", "discord", "thread", place="thread-1", parent="bench-7001")
        self.assertEqual(self.mark(), ["talking"])

    def test_other_places_other_bots_and_cards_are_not_marked(self):
        self.demo.chat("lead", "discord", "cafe", place="cafe-7002")
        self.demo.chat("lead", "discord", "thread", place="thread-2", parent="cafe-7002")
        self.demo.tool("lead", "cafe", "patch")
        self.demo.chat("checker", "discord", "bench", place="bench-7001")
        card = self.demo.card("shop", "one", "lead")
        self.demo.start(card, "lead")
        self.demo.work(card, "patch")
        self.assertEqual((self.mark(), self.mark("checker")), ([None, None], [None]))

    def test_one_listed_chat_of_two_marks_the_seat_and_only_its_tools_count(self):
        self.demo.chat("lead", "discord", "bench", place="bench-7001")
        self.clock.sleep(1)
        self.demo.chat("lead", "discord", "cafe", place="cafe-7002")
        self.demo.tool("lead", "cafe", "patch")
        self.assertEqual(self.mark(), ["talking"])
        self.demo.tool("lead", "bench", "patch")
        self.clock.sleep(1)
        self.demo.tool("lead", "cafe", "read_file")
        self.assertEqual(self.mark(), ["changing"])

    def test_of_several_listed_chats_the_newest_record_decides(self):
        self.demo.chat("lead", "discord", "bench", place="bench-7001")
        self.demo.chat("lead", "discord", "thread", place="thread-1", parent="bench-7001")
        def then(record, *values):
            self.clock.sleep(1)
            record("lead", *values)
            return self.mark()
        def says(session, role):
            self.demo.on_profile("lead", ("INSERT INTO messages (session_id, role, timestamp) VALUES (?,?,?)", (session, role, self.clock())))
        self.assertEqual(then(self.demo.tool, "bench", "patch"), ["changing"])
        self.assertEqual(then(self.demo.call, "thread", "terminal"), ["talking"], "a newer command runs")
        self.assertEqual(then(self.demo.tool, "thread", "terminal"), ["talking"], "and is done")
        self.assertEqual(then(self.demo.call, "bench", "skill_manage"), ["changing"], "a change after an older command")
        self.assertEqual(then(self.demo.tool, "bench", "skill_manage"), ["changing"])
        self.assertEqual(then(self.demo.tool, "thread", ""), ["talking"], "a newer status line without a tool")
        self.assertEqual(then(self.demo.call, "bench", "write_file"), ["changing"])
        self.assertEqual(then(lambda _: says("thread", "user")), ["talking"], "a newer question")
        self.assertEqual(then(self.demo.tool, "bench", "write_file"), ["changing"])
        self.assertEqual(then(lambda _: says("thread", "assistant")), ["talking"], "a newer answer")
        self.assertEqual(then(self.demo.call, "thread", "read_file"), ["talking"])
        self.assertEqual(then(self.demo.call, "bench", "patch"), ["changing"])

    def test_of_three_listed_chats_only_the_newest_counts_and_other_places_never(self):
        for session, place, parent in (("bench", "bench-7001", None), ("one", "thread-1", "bench-7001"),
                                       ("two", "thread-2", "bench-7001"), ("cafe", "cafe-7002", None)):
            self.demo.chat("lead", "discord", session, place=place, parent=parent)
        seen = []
        for session, tool in (("one", "patch"), ("two", "discord_admin"), ("bench", "terminal"), ("cafe", "patch"),
                              ("two", "read_file"), ("one", "cronjob_manage"), ("cafe", "terminal")):
            self.clock.sleep(1)
            self.demo.tool("lead", session, tool)
            seen += self.mark()
        self.assertEqual(seen, ["changing", "changing", "talking", "talking", "talking", "changing", "changing"])

    def test_at_the_same_moment_the_message_that_was_saved_later_decides(self):
        self.demo.chat("lead", "discord", "bench", place="bench-7001")
        self.demo.chat("lead", "discord", "thread", place="thread-1", parent="bench-7001")
        seen = []
        for session, tool in (("bench", "patch"), ("thread", "terminal"), ("bench", "patch"), ("thread", "patch"), ("bench", "terminal")):
            self.demo.tool("lead", session, tool)
            seen += self.mark()
        self.assertEqual(seen, ["changing", "talking", "changing", "changing", "talking"])

    def test_a_listed_chat_that_has_ended_does_not_hold_the_hammer(self):
        self.demo.chat("lead", "discord", "bench", place="bench-7001")
        self.demo.chat("lead", "discord", "thread", place="thread-1", parent="bench-7001")
        self.demo.tool("lead", "thread", "terminal")
        self.clock.sleep(1)
        self.demo.tool("lead", "bench", "patch")
        self.assertEqual(self.mark(), ["changing"])
        self.demo.end_session("lead", "bench")
        self.assertEqual(self.mark(), ["talking"])

    def test_a_change_that_is_over_does_not_come_back_when_the_newer_chat_ends_or_goes_quiet(self):
        self.demo.chat("lead", "discord", "bench", place="bench-7001")
        self.demo.tool("lead", "bench", "patch")
        def a_helper_keeps_the_channel_chat_counting():
            self.demo.on_profile("lead", ("INSERT OR REPLACE INTO sessions VALUES ('help','subagent','','bench',?,NULL,?,'tool running: terminal',NULL,NULL,NULL)",
                                          (self.clock(), self.clock() + 301)))
        for number, leave in enumerate((lambda: self.demo.end_session("lead", "one"), lambda: self.clock.sleep(301)), 1):
            name = "one" if number == 1 else "two"
            self.clock.sleep(1)
            self.demo.chat("lead", "discord", name, place=f"thread-{number}", parent="bench-7001")
            self.demo.tool("lead", name, "terminal")
            a_helper_keeps_the_channel_chat_counting()
            self.assertEqual(self.mark(), ["talking"])
            leave()
            self.assertEqual(self.mark(), ["talking"], f"the thread has {'ended' if number == 1 else 'gone quiet'}")
        self.demo.call("lead", "bench", "patch")
        self.assertEqual(self.mark(), ["changing"], "a new change")

    def test_only_the_tools_that_are_there_to_change_something_count(self):
        self.demo.chat("lead", "discord", "bench", place="bench-7001")
        for tool, mark in (("write_file", "changing"), ("terminal", "talking"), ("patch", "changing"), ("execute_code", "talking"),
                           ("skill_manage", "changing"), ("read_file", "talking"), ("cronjob_manage", "changing"),
                           ("discord", "talking"), ("discord_admin", "changing")):
            self.demo.tool("lead", "bench", tool)
            self.assertEqual(self.mark(), [mark], tool)
        self.demo.on_profile("lead", ("INSERT INTO messages (session_id, role, content, timestamp) VALUES ('bench','assistant','done',?)",
                                      (self.clock(),)))
        self.assertEqual(self.mark(), ["talking"])

    def test_the_tool_that_runs_now_counts_before_its_result(self):
        self.demo.chat("lead", "discord", "bench", place="bench-7001")
        for tool, mark in (("patch", "changing"), ("terminal", "talking"), ("write_file", "changing"), ("read_file", "talking")):
            self.clock.sleep(1)
            self.demo.call("lead", "bench", tool)
            self.assertEqual(self.mark(), [mark], f"{tool} runs")
            self.clock.sleep(1)
            self.demo.tool("lead", "bench", tool)
            self.assertEqual(self.mark(), [mark], f"{tool} is done")

    def test_several_calls_of_one_answer_count_one_after_the_other(self):
        self.demo.chat("lead", "discord", "bench", place="bench-7001")
        self.demo.call("lead", "bench", "terminal", "patch", "execute_code")
        seen = self.mark()
        for tool in ("terminal", "patch", "execute_code"):
            self.demo.tool("lead", "bench", tool)
            seen += self.mark()
        self.assertEqual(seen, ["talking", "changing", "talking", "talking"])

    def test_a_status_line_counts_when_it_is_newer_than_the_messages(self):
        self.demo.chat("lead", "discord", "bench", place="bench-7001")
        def status(line):
            self.clock.sleep(1)
            self.demo.on_profile("lead", ("UPDATE sessions SET last_activity_at=?, last_activity_description=? WHERE id='bench'",
                                          (self.clock(), line)))
            return self.mark()
        self.assertEqual(status("tool running: patch"), ["changing"])
        self.demo.tool("lead", "bench", "patch")
        self.assertEqual(self.mark(), ["changing"])
        self.assertEqual(status("receiving stream response"), ["talking"])
        self.assertEqual(status("tool running: terminal"), ["talking"])
        self.assertEqual(status("terminal command running (30s elapsed)"), ["talking"])
        for line, mark in (("terminal command running (30s elapsed)", "talking"), ("receiving stream response", "talking"),
                           ("executing tool: patch", "changing"), ("sequential tool running (30s): tool_call", "changing"),
                           ("tool completed: read_file (0.1s)", "changing")):
            self.clock.sleep(1)
            self.demo.call("lead", "bench", "patch")
            self.assertEqual((self.mark(), status(line)), (["changing"], [mark]), line)
        self.clock.sleep(1)
        self.demo.call("lead", "bench", "patch")
        self.assertEqual(self.mark(), ["changing"], "a newer call counts again")

    def test_a_status_line_that_names_no_tool_is_not_the_newest_record_of_several_chats(self):
        self.demo.chat("lead", "discord", "bench", place="bench-7001")
        self.demo.chat("lead", "discord", "thread", place="thread-1", parent="bench-7001")
        def status(session, line):
            self.clock.sleep(1)
            self.demo.on_profile("lead", ("UPDATE sessions SET last_activity_at=?, last_activity_description=? WHERE id=?",
                                          (self.clock(), line, session)))
            return self.mark()
        self.demo.tool("lead", "bench", "patch")
        self.clock.sleep(1)
        self.demo.call("lead", "thread", "terminal")
        self.assertEqual(self.mark(), ["talking"])
        for line in ("tool completed: patch (2.0s)", "tool running: tool_call", "sequential tool running (60s): tool_call"):
            self.assertEqual(status("bench", line), ["talking"], f"the patch is over: {line}")
        self.clock.sleep(1)
        self.demo.call("lead", "bench", "patch")
        self.assertEqual(self.mark(), ["changing"])
        for line in ("tool completed: terminal (1.0s)", "tool running: tool_call", "sequential tool running (60s): tool_call"):
            self.assertEqual(status("thread", line), ["changing"], f"the patch runs: {line}")
        self.assertEqual(status("thread", "tool running: terminal"), ["talking"], "a line that names a tool is a record")

    def test_a_tool_behind_the_wrapper_counts_and_odd_calls_do_not(self):
        self.demo.chat("lead", "discord", "bench", place="bench-7001")
        def ask(calls):
            self.demo.on_profile("lead", ("INSERT INTO messages (session_id, role, timestamp, tool_calls) VALUES ('bench','assistant',?,?)",
                                          (self.clock(), calls)))
            return self.mark()
        def wrapped(arguments):
            return json.dumps([{"id": "one", "function": {"name": "tool_call", "arguments": arguments}}])
        self.assertEqual(ask(wrapped('{"calls": [{"name": "cronjob_manage", "arguments": {}}]}')), ["changing"])
        self.assertEqual(ask(wrapped('{"calls": [{"name": "browser_vault", "arguments": {"name": "patch"}}]}')), ["talking"])
        for calls in (wrapped("patch"), wrapped("[]"), "patch", "", None, "{}", "[]", "[1, null]", '["patch"]', '[{"function": "patch"}]'):
            self.assertEqual(ask(calls), ["talking"], calls)

    def test_a_new_question_ends_a_call_that_never_got_a_result(self):
        self.demo.chat("lead", "discord", "bench", place="bench-7001")
        self.demo.call("lead", "bench", "patch")
        self.demo.on_profile("lead", ("INSERT INTO messages (session_id, role, timestamp) VALUES ('bench','user',?)", (self.clock(),)))
        self.assertEqual(self.mark(), ["talking"])

    def test_a_chat_that_has_gone_quiet_is_not_marked(self):
        self.demo.chat("lead", "discord", "bench", place="bench-7001")
        self.clock.sleep(200)
        self.demo.chat("lead", "discord", "cafe", place="cafe-7002")
        self.assertEqual(self.mark(), ["talking"])
        self.clock.sleep(101)
        self.assertEqual(self.mark(), [None])

    def test_the_state_has_no_chat_id_and_without_the_setting_no_mark(self):
        self.demo.chat("lead", "discord", "talk", place="thread-1", parent="bench-7001")
        marked, plain = self.state(), Records(self.configure(), self.clock).state()
        self.assertNotIn("bench-7001", json.dumps(marked))
        self.assertNotIn("thread-1", json.dumps(marked))
        self.assertEqual(marked["jobs"][0].pop("workshop"), "talking")
        self.assertEqual(marked, plain)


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

    def test_a_card_shows_its_open_question_and_a_newer_reason(self):
        def shown(*comments):
            details = self.records.card(self.ask(*comments))
            return details["question"], details["reason"]

        question = "[QUESTION] Which dye?\n---\nlog lines"
        self.assertEqual(shown(question, "[BLOCKED] sold out", "[BLOCKED] shop closed\nmore", "a remark"),
                         ("Which dye?", "shop closed"))
        self.assertEqual(shown("[BLOCKED] shop closed", question), ("Which dye?", ""))
        self.assertEqual(shown(question, "[ON HOLD] next week"), ("", "next week"))
        self.assertEqual(shown(question, "[DECIDED] blue", "[BLOCKED] shop closed"), ("", "shop closed"))

    def test_a_block_that_came_later_replaces_what_was_said_before(self):
        def shown(card, kind, **payload):
            self.clock.sleep(1)
            self.demo.event(card, kind, **payload)
            details = self.records.card(card)
            return details["question"], details["reason"], details["gave_up"]

        held = self.ask("[QUESTION] a?", "[ON HOLD] next week")
        self.assertEqual(shown(held, "blocked", reason="again"), ("a?", "again", False))
        for before, question in (("[BLOCKED] old", ""), ("[QUESTION] old?", "old?"), ("[ON HOLD] old", "")):
            card = self.ask(before)
            self.assertEqual(shown(card, "unblocked"), (question, "", False))
            self.assertEqual(shown(card, "blocked", reason="new\nmore"), (question, "new", False))
            self.demo.event(card, "unblocked")
            self.assertEqual(shown(card, "gave_up", error="last output"), (question, "", True))
        self.demo.comment(card, "[BLOCKED] after all")
        self.assertEqual(self.records.card(card)["reason"], "after all")

    def test_an_answer_closes_what_was_said_before_it(self):
        def block(card, text):
            self.demo.event(card, "blocked", reason=text)

        comment = self.demo.comment
        asked, answer, new = (comment, "[QUESTION]\nWhich dye?"), (comment, "[DECIDED] blue"), (block, "shop closed\nmore")
        for seconds in (1, 0):      # records of one second have no order between comments and events
            for reason, *records in (("shop closed", asked, answer, new),
                                     ("shop closed", asked, (block, "[QUESTION]\nWhich dye?"), answer, new),
                                     ("shop closed", (comment, "[BLOCKED] sold out"), answer, new),
                                     ("shop closed", asked, answer, (comment, "[BLOCKED] shop closed"), (block, "notes")),
                                     ("", asked, answer),
                                     ("", asked, (block, "[QUESTION]\nWhich dye?"), answer),
                                     ("two dyes fit", asked, (block, "two dyes fit"), answer)):
                card = self.demo.card("shop", "one", "maker", "blocked")
                for write, text in records:
                    self.clock.sleep(seconds)
                    write(card, text)
                details = self.records.card(card)
                self.assertEqual((details["question"], details["reason"], self.texts()), ("", reason, []),
                                 (seconds, [text for _, text in records]))

    def test_the_mark_of_a_block_is_not_part_of_its_reason(self):
        for text in ("[QUESTION]\nWhich dye?", "[BLOCKED] Which dye?", "[ON HOLD] Which dye?\nmore"):
            card = self.demo.card("shop", "one", "maker", "blocked")
            self.demo.event(card, "blocked", reason=text)
            self.assertEqual(self.records.card(card)["reason"], "Which dye?")

    def test_a_long_question_and_a_long_reason_are_not_cut(self):
        long = "Sew a long tail " * 200 + "at last"
        card = self.ask(f"[QUESTION] {long}", f"[BLOCKED] {long}\nmore")
        details = self.records.card(card)
        self.assertEqual([details["question"], details["reason"], *self.texts()], [long] * 3)

    def test_the_output_of_a_failed_worker_is_not_a_reason(self):
        card = self.demo.card("shop", "one", "maker", "blocked")
        self.demo.event(card, "gave_up", error="last output: cat notes.txt")
        details = self.records.card(card)
        self.assertEqual((details["reason"], details["gave_up"]), ("", True))
        self.assertNotIn("notes", json.dumps(details))


class Text(OfficeCase):
    def test_a_long_title_is_masked_but_not_cut(self):
        key = "sk-" + "demo" * 6
        card = self.demo.card("shop", f"{'Sew a long tail ' * 40}{key} at last", "maker")
        self.demo.start(card, "maker")
        self.demo.request_review(card, "checker")
        self.demo.block(card, "[QUESTION] How long?")
        title = f"{'Sew a long tail ' * 40}{MASK} at last"
        state = self.state()
        self.assertEqual([state["cards"][0]["title"], state["handoffs"][0]["title"], state["questions"][0]["title"],
                          self.records.card(card)["title"]], [title] * 4)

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
        for before, secret in (("password: ", "tulip-garden"), ("SECRET_KEY=", "ab12" * 10), ("access_key: ", "abcd1234efgh"),
                               ("pwd=", "tulip-garden"), ("비밀번호: ", "tulip-garden"), ("Authorization: Basic ", "dXNlcjp0dWxpcA=="),
                               ("mysql --password ", "tulip-garden"), ("password: ", '"tulip garden"'), ("Bearer ", "abcdefgh")):
            self.assertEqual(clean(f"{before}{secret}, then", 99), f"{before}{MASK}, then", before)
        self.assertEqual(clean("postgres://cafe:tulip@database/x", 99), f"postgres://cafe:{MASK}@database/x")
        for harmless in ("commit " + "ab" * 20, "https://example.com/Some/Long/Path/With/Words/And/Number/60",
                         "feature/KITE-12-a-rather-long-Branch-name-for-kites", "secret: 7 of 9", "http://localhost:8113/state"):
            self.assertEqual(clean(harmless, 500), harmless)

    def test_a_very_long_text_costs_no_time(self):
        for piece in ("eyJ-", "eyJaaaaaaaa-", "password", "password ", "token \n", "://a:", "a", "0:", "-", "\n", "Aa1", "--key "):
            card = self.demo.card("shop", (piece * 100_000)[:100_000], "maker", "blocked")
            self.demo.comment(card, "[QUESTION] " + (piece * 100_000)[:100_000])
        start = time.perf_counter()
        self.state()
        self.assertLess(time.perf_counter() - start, 2)


class Settings(OfficeCase):
    def test_mistakes_are_named(self):
        for settings, words in (({"colour": 1}, "colour"), ({"profiles": []}, "profiles"), ({"port": "8113"}, "port"), ({"language": "xx"}, "language"),
                                ({"projects": {"shop": {"color": "red"}}}, "shop"), ({"jira_base_url": "javascript:x"}, "jira"),
                                ({"lan": {"enabled": True}}, "hosts"), ({"lan": {"hosts": ["https://a"]}}, "hosts"),
                                ({"ticket_pattern": "("}, "ticket_pattern"), ({"marks": {"hold": ""}}, "marks"),
                                ({"workshop": {"lead": "one"}}, "workshop"), ({"workshop": {"lead": [7]}}, "workshop")):
            with self.assertRaisesRegex(ConfigError, words):
                self.configure(**settings)

    def test_the_demo_fills_an_office(self):
        fill(self.demo, crowd=True)
        state = self.state()
        self.assertGreaterEqual(len(state["cards"]), 60)
        self.assertEqual(len(state["questions"]), 1)


if __name__ == "__main__":
    unittest.main()
