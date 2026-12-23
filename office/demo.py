"""Invented boards and sessions, to try the office without Hermes: python3 -m office.demo [--crowd] [--busy N] [--still]

Writes the few tables the office reads into office/demo-data/ and then plays an endless working day there.
Everybody and everything in it is made up.
"""
from __future__ import annotations

import argparse
import itertools
import json
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from .config import HERE

BOARD_TABLES = """
CREATE TABLE tasks (id TEXT PRIMARY KEY, title TEXT, body TEXT, assignee TEXT, status TEXT, priority INTEGER DEFAULT 0,
  created_at INTEGER, started_at INTEGER, completed_at INTEGER, current_run_id INTEGER);
CREATE TABLE task_runs (id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT, profile TEXT, status TEXT,
  started_at INTEGER, ended_at INTEGER, outcome TEXT);
CREATE TABLE task_events (id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT, run_id INTEGER, kind TEXT, payload TEXT,
  created_at INTEGER);
CREATE TABLE task_comments (id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT, author TEXT, body TEXT,
  created_at INTEGER);
"""
SESSION_TABLES = """
CREATE TABLE sessions (id TEXT PRIMARY KEY, source TEXT, title TEXT, parent_session_id TEXT, started_at REAL,
  ended_at REAL, last_activity_at REAL, last_activity_description TEXT);
CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT, content TEXT, tool_name TEXT,
  timestamp REAL);
"""


class Demo:
    """A small Hermes look-alike: each method leaves the same records as the real event."""

    def __init__(self, root: Path, clock=time.time):
        self.root, self.clock, self.numbers = root, clock, itertools.count(1)
        self.sessions = {}      # card -> (profile, session id) of its open run

    def _write(self, path, tables, statements):
        path.parent.mkdir(parents=True, exist_ok=True)
        new = not path.exists()
        with closing(sqlite3.connect(path)) as db, db:
            if new:
                db.execute("PRAGMA journal_mode=WAL")
                db.executescript(tables)
            return [db.execute(sql, values).lastrowid for sql, values in statements]

    def on_board(self, slug, *statements):
        path = self.root / "kanban.db" if slug == "default" else self.root / "kanban" / "boards" / slug / "kanban.db"
        return self._write(path, BOARD_TABLES, statements)

    def on_profile(self, profile, *statements):
        return self._write(self.root / "profiles" / profile / "state.db", SESSION_TABLES, statements)

    def board(self, slug, name, color=""):
        folder = self.root / "kanban" / "boards" / slug
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "board.json").write_text(json.dumps({"slug": slug, "name": name, "color": color}), encoding="utf-8")
        self.on_board(slug)

    def event(self, card, kind, run=None, **payload):
        slug, task = card.split("/")
        return self.on_board(slug, ("INSERT INTO task_events (task_id, run_id, kind, payload, created_at) VALUES (?,?,?,?,?)",
                                    (task, run, kind, json.dumps(payload), int(self.clock()))))[0]

    def set(self, card, **values):
        slug, task = card.split("/")
        self.on_board(slug, (f"UPDATE tasks SET {', '.join(f'{key}=?' for key in values)} WHERE id=?",
                             (*values.values(), task)))

    def get(self, card, column):
        slug, task = card.split("/")
        path = self.root / "kanban.db" if slug == "default" else self.root / "kanban" / "boards" / slug / "kanban.db"
        with closing(sqlite3.connect(path)) as db:
            return db.execute(f"SELECT {column} FROM tasks WHERE id=?", (task,)).fetchone()[0]

    def card(self, slug, title, profile, status="todo", **values):
        task, now = f"t_0000{next(self.numbers):04x}", int(self.clock())
        self.on_board(slug, ("INSERT INTO tasks (id, title, assignee, status, created_at) VALUES (?,?,?,?,?)",
                             (task, title, profile, status, now)))
        card = f"{slug}/{task}"
        self.event(card, "created", assignee=profile, status=status)
        if values:
            self.set(card, **values)
        return card

    def comment(self, card, text):
        slug, task = card.split("/")
        self.on_board(slug, ("INSERT INTO task_comments (task_id, author, body, created_at) VALUES (?,?,?,?)",
                             (task, "demo", text, int(self.clock()))))

    def start(self, card, profile, reviewing=False):
        (slug, task), now = card.split("/"), self.clock()
        run = self.on_board(slug, ("INSERT INTO task_runs (task_id, profile, status, started_at) VALUES (?,?,'running',?)",
                                   (task, profile, int(now))))[0]
        self.set(card, status="running", assignee=profile, current_run_id=run)
        self.event(card, "claimed", run, run_id=run, **({"source_status": "review"} if reviewing else {}))
        session = f"demo-{slug}-{task}-{run}"
        self.event(card, "owner_admitted", run, session_id=session)
        self.chat(profile, "kanban", session, self.get(card, "title"))
        self.sessions[card] = (profile, session)

    def chat(self, profile, source, session, title=""):
        now = self.clock()
        self.on_profile(profile, ("INSERT INTO sessions VALUES (?,?,?,NULL,?,NULL,?,'starting new turn')",
                                  (session, source, title, now, now)))

    def tool(self, profile, session, tool):
        now = self.clock()
        self.on_profile(profile, ("UPDATE sessions SET last_activity_at=?, last_activity_description=? WHERE id=?",
                                  (now, f"tool running: {tool}" if tool else "receiving stream response", session)))
        if tool:
            self.on_profile(profile, ("INSERT INTO messages (session_id, role, content, tool_name, timestamp) "
                                      "VALUES (?,'tool','never shown',?,?)", (session, tool, now)))

    def work(self, card, tool):
        self.tool(*self.sessions[card], tool)

    def helper(self, card, tool):
        (profile, parent), now = self.sessions[card], self.clock()
        session = f"demo-helper-{next(self.numbers)}"
        self.on_profile(profile, ("INSERT INTO sessions VALUES (?,'subagent','',?,?,NULL,?,?)",
                                  (session, parent, now, now, f"tool running: {tool}")))
        return profile, session

    def end_session(self, profile, session):
        self.on_profile(profile, ("UPDATE sessions SET ended_at=? WHERE id=?", (self.clock(), session)))

    def _end_run(self, card, outcome, **values):
        slug, run = card.split("/")[0], self.get(card, "current_run_id")
        profile, session = self.sessions.pop(card)
        self.on_board(slug, ("UPDATE task_runs SET status=?, outcome=?, ended_at=? WHERE id=?",
                             (outcome, outcome, int(self.clock()), run)))
        self.end_session(profile, session)
        self.set(card, current_run_id=None, **values)
        return run, profile

    def request_review(self, card, reviewer):
        run, maker = self._end_run(card, "review_requested", status="review", assignee=reviewer)
        return self.event(card, "review_requested", run, implementer=maker, reviewer=reviewer)

    def request_changes(self, card, maker):
        run, reviewer = self._end_run(card, "changes_requested", status="ready", assignee=maker)
        return self.event(card, "changes_requested", run, implementer=maker, reviewer=reviewer, status="ready")

    def complete(self, card):
        run, _ = self._end_run(card, "completed", status="done", completed_at=int(self.clock()))
        return self.event(card, "completed", run)

    def block(self, card, comment):
        self.set(card, status="blocked")
        self.event(card, "blocked", reason=comment)
        self.comment(card, comment)

    def keep_alive(self):
        """Everybody who is at work stays at work, however long the demo runs."""
        for path in self.root.glob("profiles/*/state.db"):
            self.on_profile(path.parent.name, ("UPDATE sessions SET last_activity_at=? WHERE ended_at IS NULL",
                                               (self.clock(),)))


QUESTION = """[QUESTION]
What happened: the new kite tail tangles in strong wind.
Choices: 1) a shorter tail 2) a heavier tail
Recommendation: 1, because it needs no new parts.
---
Wind tunnel notes, only for the makers."""
MORE_PEOPLE = "ada ben cleo dov elsa finn gus hana ivo june kit lena milo nina".split()
SMALL_JOBS = ("Paint the shop window sign for the spring sale", "[KITE-31] Count the reels in the back room",
              "Sew the corner patches", "[KITE-32] Glue test", "Write the washing instructions for silk kites",
              "[KITE-33] Pack the box kites", "Oil the reel", "[KITE-34] Label the shelves", "Sort the ribbons by colour",
              "[KITE-35] Measure the attic")


def fill(demo: Demo, crowd=False):
    """The opening scene. With `crowd`, about 20 characters and 60 cards."""
    demo.board("default", "Paper Moon Cafe", "#f2c14e")
    demo.board("kite-shop", "Kite Shop", "#7fc8f8")
    demo.board("tide-clock", "Tide Clock", "#a8e6a1")
    now = int(demo.clock())
    for number, title in enumerate(("Menu board for the autumn cakes", "Let guests rename a table",
                                    "Print the receipt in two languages"), 1):
        demo.card("default", title, "maker", "done", completed_at=now - number * 3000)
    demo.card("kite-shop", "[KITE-9] Show the wind speed next to each kite", "maker", "done", completed_at=now - 9000)
    demo.card("default", "Dim the lamps after closing time", "maker")
    demo.card("kite-shop", "[KITE-14] Let customers choose the tail colour", "maker", "ready")
    demo.card("tide-clock", "[TIDE-5] Warn one hour before high tide", "artist")
    demo.card("tide-clock", "Idea: a tide clock for the kitchen", "scout", "triage")
    demo.block(demo.card("kite-shop", "[KITE-12] Pick the tail length", "maker"), QUESTION)
    held = demo.card("tide-clock", "[TIDE-3] Order brass hands for the clock", "scout")
    demo.block(held, "[BLOCKED] The brass shop is closed until Monday.")
    demo.comment(held, "[ON HOLD] We ask again next week.")

    busy = demo.card("tide-clock", "[TIDE-8] Draw the moon phases", "artist")
    demo.start(busy, "artist")
    for tool in ("read_file", "terminal", "web_search", "write_file", "delegate_task"):
        demo.work(busy, tool)
    demo.helper(busy, "web_search")
    demo.helper(busy, "read_file")
    demo.chat("writer", "discord", "demo-chat")
    demo.tool("writer", "demo-chat", "web_search")
    for title, tool in (("[KITE-15] Stronger string for the big kites", "patch"), ("Softer bell at the cafe door", "terminal")):
        card = demo.card("kite-shop" if title.startswith("[") else "default", title, "maker")
        demo.start(card, "maker")
        demo.work(card, tool)

    if crowd:
        boards = ("default", "kite-shop", "tide-clock")
        tools = itertools.cycle(("terminal", "read_file", "patch", "web_extract", "vision_analyze", "", "delegate_task"))
        for number, person in enumerate(MORE_PEOPLE):
            card = demo.card(boards[number % 3], f"[KITE-{200 + number}] Crowded day, job {number + 1}", person)
            if number % 4 == 3:
                demo.start(card, "maker")
                demo.request_review(card, person)
                demo.start(card, person, reviewing=True)
            else:
                demo.start(card, person)
            demo.work(card, next(tools))
        for number in range(34):
            status = ("todo", "todo", "done", "review", "ready")[number % 5]
            demo.card(boards[number % 3], f"[TIDE-{300 + number}] Spare job {number + 1}", "maker", status,
                      completed_at=now - number * 60 if status == "done" else None)


def fill_one_team(demo: Demo, jobs=7):
    """One bot with many cards and two chats at the same time. Returns the cards."""
    cards = []
    for number in range(jobs):
        card = demo.card("kite-shop", SMALL_JOBS[number % len(SMALL_JOBS)], "scout")
        demo.start(card, "scout")
        demo.work(card, ("read_file", "patch", "terminal", "", "web_search")[number % 5])
        cards.append(card)
    for source, tool in (("discord", "read_file"), ("slack", "web_search")):
        demo.chat("scout", source, f"demo-{source}")
        demo.tool("scout", f"demo-{source}", tool)
    return cards


def day(demo: Demo):
    """One card after the other goes from the maker to the checker, back once, and to the wall. Yields the pauses."""
    jobs = itertools.cycle((("kite-shop", "[KITE-21] Fold the box kite flat"), ("default", "Bigger letters on the menu"),
                            ("tide-clock", "[TIDE-11] Quieter ticking at night")))
    for slug, title in jobs:
        card = demo.card(slug, title, "maker")
        for returned in (False, True):
            demo.start(card, "maker")
            for tool in ("read_file", "patch", "terminal"):
                demo.work(card, tool)
                yield 4
            demo.request_review(card, "checker")
            yield 4
            demo.start(card, "checker", reviewing=True)
            for tool in ("read_file", "terminal"):
                demo.work(card, tool)
                yield 5
            if not returned:
                demo.request_changes(card, "maker")
                yield 4
        demo.complete(card)
        yield 12


def main():
    parser = argparse.ArgumentParser(prog="python3 -m office.demo", description=__doc__.splitlines()[0])
    parser.add_argument("--crowd", action="store_true", help="about 20 characters and 60 cards")
    parser.add_argument("--busy", type=int, default=0, metavar="N", help="one bot with N cards and two chats at once")
    parser.add_argument("--still", action="store_true", help="write the opening scene and stop")
    options = parser.parse_args()
    root = HERE / "demo-data"
    shutil.rmtree(root, ignore_errors=True)
    demo = Demo(root)
    fill(demo, options.crowd)
    if options.busy:
        fill_one_team(demo, options.busy)
    print(f"Invented office written to {root}", flush=True)
    if options.still:
        return
    print("A working day is playing. Press Ctrl-C to stop.", flush=True)
    try:
        for pause in day(demo):
            demo.keep_alive()
            time.sleep(pause)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
