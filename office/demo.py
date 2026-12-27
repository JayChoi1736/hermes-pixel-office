"""Invented boards and sessions, to try the office without Hermes: python3 -m office.demo [--crowd] [--busy N] [--still] [--tour]

Writes the few tables the office reads into office/demo-data/ and then plays an endless working day there.
Everybody and everything in it is made up. With --tour it plays the guided tour of tour.py instead.
"""
from __future__ import annotations

import argparse
import itertools
import json
import shutil
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

from .config import HERE

BOARD_TABLES = """
CREATE TABLE tasks (id TEXT PRIMARY KEY, title TEXT, body TEXT, assignee TEXT, status TEXT, priority INTEGER DEFAULT 0,
  created_at INTEGER, started_at INTEGER, completed_at INTEGER, current_run_id INTEGER, tenant TEXT);
CREATE TABLE task_links (parent_id TEXT, child_id TEXT, PRIMARY KEY (parent_id, child_id));
CREATE TABLE task_runs (id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT, profile TEXT, status TEXT,
  started_at INTEGER, ended_at INTEGER, outcome TEXT);
CREATE TABLE task_events (id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT, run_id INTEGER, kind TEXT, payload TEXT,
  created_at INTEGER);
CREATE TABLE task_comments (id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT, author TEXT, body TEXT,
  created_at INTEGER);
"""
SESSION_TABLES = """
CREATE TABLE sessions (id TEXT PRIMARY KEY, source TEXT, title TEXT, parent_session_id TEXT, started_at REAL,
  ended_at REAL, last_activity_at REAL, last_activity_description TEXT, chat_id TEXT, origin_json TEXT,
  thread_id TEXT);
CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT, content TEXT, tool_name TEXT,
  timestamp REAL, tool_calls TEXT, tool_call_id TEXT, finish_reason TEXT);
"""


class Demo:
    """A small Hermes look-alike: each method leaves the same records as the real event."""

    def __init__(self, root: Path, clock=time.time):
        self.root, self.clock, self.numbers = root, clock, itertools.count(1)
        self.sessions = {}      # card -> (profile, session id) of its open run
        self.open = {}          # board -> its database while at_once() is writing

    @contextmanager
    def at_once(self, card):
        """Nobody sees only some of the records of a hand-off, because Hermes writes them in one transaction."""
        path = self._board_file(card.split("/")[0])
        with closing(sqlite3.connect(path)) as db, db:
            self.open[path] = db
            try:
                yield
            finally:
                del self.open[path]

    def _write(self, path, tables, statements):
        if path in self.open:
            return [self.open[path].execute(sql, values).lastrowid for sql, values in statements]
        path.parent.mkdir(parents=True, exist_ok=True)
        new = not path.exists()
        with closing(sqlite3.connect(path)) as db, db:
            if new:
                db.execute("PRAGMA journal_mode=WAL")
                db.executescript(tables)
            return [db.execute(sql, values).lastrowid for sql, values in statements]

    def _board_file(self, slug):
        return self.root / "kanban.db" if slug == "default" else self.root / "kanban" / "boards" / slug / "kanban.db"

    def on_board(self, slug, *statements):
        return self._write(self._board_file(slug), BOARD_TABLES, statements)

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
        with closing(sqlite3.connect(self._board_file(slug))) as db:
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

    def link(self, parent, child):
        slug, task = child.split("/")
        self.on_board(slug, ("INSERT INTO task_links VALUES (?,?)", (parent.split("/")[1], task)))

    def run_file(self, name, **state):
        """Adds to runs/<name>/state.json, which tells about a run what its board does not know."""
        path = self.root / "runs" / name / "state.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        path.write_text(json.dumps({**old, **state}), encoding="utf-8")

    def run(self, slug, name, plan):
        """The cards of a run: `plan` has a title and the names of the cards before it for each. The last one checks all."""
        cards = {}
        for key, (title, before) in plan.items():
            last = len(cards) == len(plan) - 1
            cards[key] = self.card(slug, f"[{name}] {title}", "checker" if last else "maker", tenant=f"run-{name}")
            for parent in cards.keys() - {key} if last else before:
                self.link(cards[parent], cards[key])
        self.run_file(name, board=slug, status="running", verify_id=cards[key].split("/")[1])
        return cards

    def finish_card(self, card, returned=0, maker="maker", ago=0):
        """A card that has gone all the way, `ago` seconds in the past."""
        for left in range(returned, -1, -1):
            self.start(card, maker)
            self.request_review(card, "checker")
            self.start(card, "checker", reviewing=True)
            if left:
                self.request_changes(card, maker)
        self.complete(card)
        self.set(card, completed_at=int(self.clock()) - ago)

    def comment(self, card, text):
        slug, task = card.split("/")
        self.on_board(slug, ("INSERT INTO task_comments (task_id, author, body, created_at) VALUES (?,?,?,?)",
                             (task, "demo", text, int(self.clock()))))

    def start(self, card, profile, reviewing=False):
        (slug, task), now = card.split("/"), self.clock()
        with self.at_once(card):
            run = self.on_board(slug, ("INSERT INTO task_runs (task_id, profile, status, started_at) VALUES (?,?,'running',?)",
                                       (task, profile, int(now))))[0]
            self.on_board(slug, ("UPDATE tasks SET started_at=coalesce(started_at, ?) WHERE id=?", (int(now), task)))
            self.set(card, status="running", assignee=profile, current_run_id=run)
            self.event(card, "claimed", run, run_id=run, **({"source_status": "review"} if reviewing else {}))
            session = f"demo-{slug}-{task}-{run}"
            self.event(card, "owner_admitted", run, session_id=session)
        self.chat(profile, "kanban", session, self.get(card, "title"))
        self.sessions[card] = (profile, session)

    def chat(self, profile, source, session, title="", place=None, parent=None):
        """`place` is the channel or thread of the chat, and `parent` the channel of that thread."""
        now, origin = self.clock(), json.dumps({"chat_id": place, "parent_chat_id": parent})
        self.on_profile(profile, ("INSERT INTO sessions VALUES (?,?,?,NULL,?,NULL,?,'starting new turn',?,?,?)",
                                  (session, source, title, now, now, place, origin, place if parent else None)))

    def say(self, profile, session, text):
        """A finished answer of the bot."""
        now = self.clock()
        self.on_profile(profile, ("UPDATE sessions SET last_activity_at=?, last_activity_description='receiving stream response' WHERE id=?",
                                  (now, session)),
                        ("INSERT INTO messages (session_id, role, content, timestamp, finish_reason) VALUES (?,'assistant',?,?,'stop')",
                         (session, text, now)))

    def signals(self, **changes):
        """Writes signals.json, which tells about alerts and quota. What is not in `changes` stays as it is."""
        path = self.root / "signals.json"
        old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"alerts": [], "gauges": []}
        draft = path.with_suffix(".tmp")
        draft.write_text(json.dumps({**old, "updated": int(self.clock()), **changes}), encoding="utf-8")
        draft.replace(path)

    def call(self, profile, session, *tools):
        """The bot asks for these tools. Each runs until `tool` writes its result."""
        now = self.clock()
        calls = [{"id": f"{session}-{tool}", "function": {"name": tool, "arguments": "never shown"}} for tool in tools]
        self.on_profile(profile, ("UPDATE sessions SET last_activity_at=?, last_activity_description=? WHERE id=?",
                                  (now, f"executing tool: {tools[0]}", session)),
                        ("INSERT INTO messages (session_id, role, content, timestamp, tool_calls, finish_reason) "
                         "VALUES (?,'assistant','never shown',?,?,'tool_calls')", (session, now, json.dumps(calls))))

    def tool(self, profile, session, tool):
        now = self.clock()
        self.on_profile(profile, ("UPDATE sessions SET last_activity_at=?, last_activity_description=? WHERE id=?",
                                  (now, f"tool running: {tool}" if tool else "receiving stream response", session)))
        if tool:
            self.on_profile(profile, ("INSERT INTO messages (session_id, role, content, tool_name, timestamp, tool_call_id) "
                                      "VALUES (?,'tool','never shown',?,?,?)", (session, tool, now, f"{session}-{tool}")))

    def work(self, card, tool):
        self.tool(*self.sessions[card], tool)

    def helper(self, card, tool):
        (profile, parent), now = self.sessions[card], self.clock()
        session = f"demo-helper-{next(self.numbers)}"
        self.on_profile(profile, ("INSERT INTO sessions VALUES (?,'subagent','',?,?,NULL,?,?,NULL,NULL,NULL)",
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
        with self.at_once(card):
            run, maker = self._end_run(card, "review_requested", status="review", assignee=reviewer)
            return self.event(card, "review_requested", run, implementer=maker, reviewer=reviewer)

    def request_changes(self, card, maker):
        with self.at_once(card):
            run, reviewer = self._end_run(card, "changes_requested", status="ready", assignee=maker)
            return self.event(card, "changes_requested", run, implementer=maker, reviewer=reviewer, status="ready")

    def complete(self, card):
        with self.at_once(card):
            run, _ = self._end_run(card, "completed", status="done", completed_at=int(self.clock()))
            return self.event(card, "completed", run)

    def returned(self, card):
        slug, task = card.split("/")
        with closing(sqlite3.connect(self._board_file(slug))) as db:
            return db.execute("SELECT count(*) FROM task_events WHERE task_id=? AND kind='changes_requested'", (task,)).fetchone()[0]

    def block(self, card, comment):
        with self.at_once(card):
            self.set(card, status="blocked")
            self.event(card, "blocked", reason=comment)
            self.comment(card, comment)

    def keep_alive(self):
        """Everybody who is at work stays at work, however long the demo runs."""
        for path in self.root.glob("profiles/*/state.db"):
            self.on_profile(path.parent.name, ("UPDATE sessions SET last_activity_at=? WHERE ended_at IS NULL",
                                               (self.clock(),)))
        if (self.root / "signals.json").exists():
            self.signals()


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


MARKET = {
    "plan": ("Draw the plan of the stalls", ()),
    "lamps": ("Hang up two hundred paper lamps", ("plan",)),
    "kites": ("Build ten kites for the show", ("plan",)),
    "tea": ("Set up the tea stand", ("plan",)),
    "signs": ("Paint the signs", ("plan",)),
    "wind": ("Fly every kite once in strong wind", ("kites",)),
    "menu": ("Print the tea menu", ("tea", "signs")),
    "walk": ("Walk through the whole market", ("lamps", "wind", "menu")),
    "fixes": ("Fix what the walk has shown", ("walk",)),
    "check": ("Final check with all lamps on", ()),
}
WINDOW = {
    "sketch": ("Sketch the moon window", ()),
    "frame": ("Cut the frame", ("sketch",)),
    "moon": ("Make the moon turn slowly", ("sketch",)),
    "tide": ("Let the paper sea follow the tide", ("frame", "moon")),
    "light": ("Light it from behind", ("tide",)),
    "check": ("Final check from the street", ()),
}
CAKES = {
    "count": ("Ask the guests for their favourite cakes", ()),
    "bake": ("Bake a small one of each", ("count",)),
    "photo": ("Take the pictures", ("bake",)),
    "print": ("Print the new card", ("photo",)),
    "check": ("Final check of prices and names", ()),
}


def fill_runs(demo: Demo):
    """A run with parallel cards, a blocked one and a finished one. Returns the cards of the first."""
    market = demo.run("kite-shop", "night-market", MARKET)
    demo.finish_card(market["plan"], returned=1)
    demo.finish_card(market["lamps"])
    demo.start(market["kites"], "maker")
    demo.work(market["kites"], "patch")
    demo.start(market["tea"], "maker")
    demo.request_review(market["tea"], "checker")
    demo.start(market["tea"], "checker", reviewing=True)
    demo.work(market["tea"], "terminal")

    window = demo.run("tide-clock", "window-show", WINDOW)
    demo.finish_card(window["sketch"], maker="artist")
    demo.finish_card(window["frame"], returned=2, maker="artist")
    demo.start(window["moon"], "artist")
    demo.end_session(*demo.sessions.pop(window["moon"]))
    demo.block(window["moon"], "[BLOCKED] The little motor is too loud for the window.")

    cakes = demo.run("default", "cake-card", CAKES)
    for number, card in enumerate(cakes.values()):
        demo.finish_card(card, ago=7200 + 600 * (len(cakes) - number))
    demo.run_file("cake-card", status="completed", title="New cake card")
    return market


def travel(demo: Demo, cards):
    """Plays the first run to its end, then takes it down and starts it again. Yields the pauses."""
    while True:
        while demo.get(cards["check"], "status") != "done":
            open_cards = [card for card in cards.values() if demo.get(card, "status") not in ("done", "todo")]
            done = {key for key, card in cards.items() if demo.get(card, "status") == "done"}
            for key, (_, before) in MARKET.items():
                waits = cards.keys() - {key} if key == "check" else before
                if len(open_cards) < 3 and demo.get(cards[key], "status") == "todo" and done.issuperset(waits):
                    demo.start(cards[key], "checker" if key == "check" else "maker", reviewing=key == "check")
                    demo.work(cards[key], "read_file")
                    open_cards.append(cards[key])
                    yield 3
            for card in open_cards:
                yield 5
                if demo.sessions[card][0] == "maker":
                    demo.request_review(card, "checker")
                    yield 3
                    demo.start(card, "checker", reviewing=True)
                    demo.work(card, "terminal")
                elif card == cards["walk"] and not demo.returned(card):
                    demo.request_changes(card, "maker")
                    yield 4
                    demo.start(card, "maker")
                else:
                    demo.complete(card)
                    break
        demo.run_file("night-market", status="completed")
        yield 30
        for card in cards.values():
            demo.set(card, status="archived")
        cards = demo.run("kite-shop", "night-market", MARKET)
        yield 5


def together(*plays):
    """Several endless plays at the same time, as one. Yields the pauses."""
    due, now = [0] * len(plays), 0
    while True:
        play = due.index(min(due))
        if due[play] > now:
            yield due[play] - now
            now = due[play]
        due[play] += next(plays[play])


def day(demo: Demo):
    """One card after the other goes from the maker to the checker, back once, and to the wall. Yields the pauses."""
    jobs = itertools.cycle((("kite-shop", "[KITE-21] Fold the box kite flat"), ("default", "Bigger letters on the menu"),
                            ("tide-clock", "[TIDE-11] Quieter ticking at night")))
    for slug, title in jobs:
        card = demo.card(slug, title, "maker")
        for returned in (False, True):
            demo.start(card, "maker")
            demo.work(card, "read_file")
            yield 4
            demo.work(card, "delegate_task")
            helpers = send_helpers(demo, card, ("web_search", "read_file", "terminal", "patch"))
            yield 5
            dismiss(demo, helpers[:2])
            yield 5
            dismiss(demo, helpers[2:])
            yield 3
            for tool in ("patch", "terminal"):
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


def workshop(demo: Demo):
    """Now and then somebody asks the lead to change the bots themselves. Yields the pauses."""
    for number in itertools.count(1):
        yield 15
        session = f"demo-workshop-{number}"
        demo.chat("lead", "discord", session, place="workshop-channel")
        yield 6
        for tool in ("read_file", "patch", "terminal", "skill_manage", "read_file"):
            demo.call("lead", session, tool)
            yield 6
            demo.tool("lead", session, tool)
            yield 2
        demo.end_session("lead", session)
        yield 60


GUESTS = {"maker": "guest-1", "checker": "guest-2", "artist": "guest-3"}        # as in config.example.json
TALK = {
    "maker": "**Two evenings of work.**\n\n- The old lantern frame fits, so nothing has to be ordered.\n- One bot can do it alone."
             "\n\nConclusion: yes",
    "checker": "I can only check it if the card says how bright is bright enough. A number in the card is enough for me.\n\n"
               "Conclusion: owner decides",
    "artist": "Guests walk past the dark corner today. A lantern there is what they would notice first.\n\nConclusion: yes",
    "scout": "The harbour shop has the same paper in blue. It costs a little less.",
    "writer": "Blue goes well with the tide clock. I will put it on the list.",
}


def open_meeting(demo: Demo, card):
    """A meeting on a card, with everybody of GUESTS. Returns it for speak() and close_meeting()."""
    thread = f"meeting-thread-{next(demo.numbers)}"
    demo.comment(card, f"[MEETING] thread_id={thread} participants={','.join(GUESTS.values())}")
    return {"card": card, **join(demo, thread, GUESTS)}


def open_talk(demo: Demo, profiles=("scout", "writer")):
    """A meeting that people start in the meeting channel, without a card."""
    return {"card": None, **join(demo, f"meeting-thread-{next(demo.numbers)}", profiles)}


def join(demo: Demo, thread, profiles):
    number = next(demo.numbers)         # like Hermes, a session is not named after its thread
    sessions = {profile: f"demo-meeting-{number}-{profile}" for profile in profiles}
    for profile, session in sessions.items():
        demo.chat(profile, "discord", session, place=thread, parent="meeting-channel")
    return {"sessions": sessions}


def speak(demo: Demo, meeting, profile, text=""):
    demo.say(profile, meeting["sessions"][profile], text or TALK[profile])


def close_meeting(demo: Demo, meeting, verdict="yes: 2 of 3 for it"):
    if meeting["card"]:
        demo.comment(meeting["card"], f"[MEETING RESULT] {verdict}")
    for profile, session in meeting["sessions"].items():
        demo.end_session(profile, session)


def set_gauges(demo: Demo, robin=82, wren=46):
    now = int(demo.clock())
    demo.signals(gauges=[{"id": name.lower(), "name": name, "remaining_percent": left, "reset_at": now + 3 * 86400, "checked_at": now}
                         for name, left in (("Robin", robin), ("Wren", wren))])


def set_alerts(demo: Demo, *names):
    """Opens the alerts with these names of ALERTS and closes all others."""
    path = demo.root / "signals.json"
    since = {alert["id"]: alert["since"] for alert in json.loads(path.read_text(encoding="utf-8"))["alerts"]} if path.exists() else {}
    demo.signals(alerts=[{"id": name, **ALERTS[name], "since": since.get(name, int(demo.clock()))} for name in names])


ALERTS = {
    "backup": {"kind": "job", "level": "critical", "title": "Nightly copy of the recipes", "detail": "The job failed twice."},
    "wren": {"kind": "quota", "level": "warning", "title": "Wren is running low", "detail": "15% left"},
}


def send_helpers(demo: Demo, card, tools=("web_search", "read_file")):
    """Subagents of the bot that works on `card`. Returns them for dismiss()."""
    return [demo.helper(card, tool) for tool in tools]


def dismiss(demo: Demo, helpers):
    for profile, session in helpers:
        demo.end_session(profile, session)


def meetings(demo: Demo):
    """The bots meet about a new idea, and now and then without a card. Yields the pauses."""
    for number in itertools.count():
        yield 20
        if number % 6 == 1:     # its thread stays open for 15 minutes after the last word
            meeting = open_talk(demo)
        else:
            idea = demo.card("tide-clock", "Idea: a paper lantern for the dark corner", "scout", "triage")
            meeting = open_meeting(demo, idea)
        for profile in meeting["sessions"]:
            yield 8
            speak(demo, meeting, profile)
        yield 10
        close_meeting(demo, meeting)
        yield 180
        if meeting["card"]:
            demo.set(meeting["card"], status="archived")


def weather(demo: Demo):
    """Alerts open and close, and the quota goes down until it is renewed. Yields the pauses."""
    while True:
        for left, alerts in ((82, ()), (64, ("backup",)), (15, ("backup", "wren")), (3, ("wren",))):
            set_gauges(demo, wren=left)
            set_alerts(demo, *alerts)
            yield 45


def main():
    from . import tour          # it needs the invented office of this module

    parser = argparse.ArgumentParser(prog="python3 -m office.demo", description=__doc__.splitlines()[0])
    parser.add_argument("--crowd", action="store_true", help="about 20 characters and 60 cards")
    parser.add_argument("--busy", type=int, default=0, metavar="N", help="one bot with N cards and two chats at once")
    parser.add_argument("--still", action="store_true", help="write the opening scene and stop")
    tour.add_options(parser)
    options = parser.parse_args()
    if options.tour:
        return tour.run(options.port, options.language)
    root = HERE / "demo-data"
    shutil.rmtree(root, ignore_errors=True)
    demo = Demo(root)
    fill(demo, options.crowd)
    market = fill_runs(demo)
    set_gauges(demo)
    set_alerts(demo)
    if options.busy:
        fill_one_team(demo, options.busy)
    print(f"Invented office written to {root}", flush=True)
    if options.still:
        return
    print("A working day is playing. Press Ctrl-C to stop.", flush=True)
    try:
        for pause in together(day(demo), travel(demo, market), workshop(demo), meetings(demo), weather(demo)):
            demo.keep_alive()
            time.sleep(pause)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
