"""Reads Hermes boards and session databases, always read-only, and turns them into what the page shows.

Nothing here writes, and nothing here returns command text, tool arguments, tool output or file contents: from a
session only the tool's name leaves this module, translated into one of a few activities. The exception are the answers
that a bot gives in a meeting, if the settings name one (meetings.py).
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import signals
from .config import Config
from .meetings import Meetings
from .runs import COLUMNS, Runs
from .text import MASK, clean, cut, every_text, reference     # noqa: F401 (MASK is part of what this module offers)

DONE_SECONDS = 24 * 3600       # how long a finished card stays on the wall
ACTIVE_SECONDS = 300           # a session without a sign of life for this long is not shown as working
HANDOFF_SECONDS = 900          # how far back a page that was in the background can catch up
HANDOFF_ROWS = 3000            # and at most this many event rows per board, so that the read stays short
REPLAY_SECONDS, REPLAYS = 24 * 3600, 50         # how far back, and how many, hand-offs somebody can see again
LONG = 4000                    # no real title or question is this long; the page itself shortens what it writes on a paper

WAITING = ("blocked", "ready", "todo", "scheduled", "triage")   # also the order on the wall
STAGES = ("waiting", "development", "review", "done")
HANDOFFS = ("review_requested", "changes_requested", "completed")
STUCK = ("triage", "blocked")
BLOCKS = ("blocked", "block_loop_detected", "gave_up")
TIMELINE = {"created": "created", "claimed": "started", "review_requested": "sent", "changes_requested": "returned",
            "unblocked": "unblocked", "completed": "completed", "dependency_wait": "depends", "review_reopened": "reopened",
            **dict.fromkeys(BLOCKS, "blocked")}

ACTIVITY = {
    "read_file": "read", "search_files": "read", "skill_view": "read", "skills_list": "read", "session_search": "read",
    "write_file": "write", "patch": "write", "skill_manage": "write",
    "terminal": "run", "execute_code": "run", "process": "run", "process_manage": "run",
    "delegate_task": "delegate", "vision_analyze": "look", "todo": "plan", "todo_list": "plan",
    "send_message": "message",
}
# Tools that are there to change something. A command may only look, and the office does not read commands.
CHANGING = ("write_file", "patch", "skill_manage", "cronjob_manage", "discord_admin")
# The first call of the newest answer that has no result yet. SQLite takes only tool names out of the calls, so that the
# office never holds a command. `tool_call` is Hermes' wrapper for tools that it loads on demand.
OPEN_CALL = """
WITH answer AS (SELECT id, session_id, CASE WHEN json_valid(tool_calls) THEN tool_calls ELSE '[]' END AS calls
                FROM messages WHERE session_id=? AND role='assistant' ORDER BY id DESC LIMIT 1),
     call AS (SELECT answer.id AS answer, session_id, key, json_extract(calls, fullkey || '.id') AS id,
                     json_extract(calls, fullkey || '.function.name') AS tool,
                     json_extract(calls, fullkey || '.function.arguments') AS arguments
              FROM answer, json_each(answer.calls))
SELECT tool, CASE WHEN tool='tool_call' AND json_valid(arguments) THEN json_extract(arguments, '$.calls[0].name') END AS inner
FROM call WHERE NOT EXISTS (SELECT 1 FROM messages m WHERE m.session_id=call.session_id AND m.id > answer
                            AND m.role='tool' AND m.tool_call_id=call.id)
ORDER BY key LIMIT 1"""
# Every chat of a bot in the places of `workshop` and in threads there, also those that have ended, each with its status
# line and its newest message.
LISTED = """
SELECT s.id, coalesce(s.last_activity_description, '') AS status, coalesce(s.last_activity_at, 0) AS status_at,
       coalesce(s.started_at, 0) AS started_at, coalesce(m.id, 0) AS message_id, coalesce(m.timestamp, 0) AS message_at,
       m.role, m.tool_name
FROM sessions s LEFT JOIN messages m ON m.id = (SELECT max(id) FROM messages WHERE session_id = s.id)
WHERE coalesce(s.source, '') NOT IN ('kanban', 'subagent') AND (s.chat_id IN ({places})
      OR (json_valid(s.origin_json) AND json_extract(s.origin_json, '$.parent_chat_id') IN ({places})))"""
ACTIVITY_PREFIX = (("web_", "research"), ("browser", "research"), ("kanban_", "card"), ("mcp__github__", "github"))
TOOL_RUNNING = re.compile(r"(?:tool running|executing tool|sequential tool running \(\d+s\)|"
                          r"executing \d+ tools concurrently|concurrent tools running \(\d+s, \d+ remaining): ([\w-]+)")


def activity_of(tool):
    if not tool:
        return "think"
    return ACTIVITY.get(tool) or next((name for prefix, name in ACTIVITY_PREFIX if tool.startswith(prefix)), "tool")


def running_tool(description):
    """The tool in Hermes' own status line of a session, or nothing."""
    description = description or ""
    if description.startswith("delegate_task"):
        return "delegate_task"
    if description.startswith("terminal command running"):
        return "terminal"
    found = TOOL_RUNNING.match(description)
    return found.group(1) if found else ""


def current_activity(description):
    return activity_of(running_tool(description))


def payload_of(row):
    try:
        data = json.loads(row["payload"] or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


@contextmanager
def read_only(path: Path):
    """A read-only connection with one consistent view of the file.

    A WAL database without its -wal file was closed cleanly and is complete. Opened with mode=ro alone, SQLite would
    either fail or create that file, so such a database is read as it is (immutable=1).
    """
    db = None
    try:
        with open(path, "rb") as file:
            wal = file.read(20)[18:] == b"\2\2"
        closed = "&immutable=1" if wal and not Path(f"{path}-wal").exists() else ""
        db = sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro{closed}", uri=True, timeout=0.2, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        yield db
    except OSError as error:
        raise sqlite3.OperationalError(str(error)) from None
    finally:
        if db:
            db.close()


@dataclass(frozen=True)
class Board:
    slug: str
    name: str
    color: str
    path: Path


class Records:
    def __init__(self, config: Config, clock=time.time):
        self.config, self.clock = config, clock
        self.ticket = re.compile(config.ticket_pattern)
        self.runs = Runs(config.runs)
        self.meetings = Meetings(config.meetings, self.name, config.hidden_profiles)

    # -- where things are ---------------------------------------------------------------------------------------

    def boards(self):
        """Every board that is not archived. The default board's cards live in <hermes home>/kanban.db."""
        found = {}
        folders = sorted(p for p in self.config.boards_dir.glob("[!_.]*") if p.is_dir())
        files = [(folder.name, folder / "kanban.db", folder / "board.json") for folder in folders]
        main = self.config.hermes_home / "kanban.db"
        files.insert(0, ("default", main, self.config.boards_dir / "default" / "board.json"))
        for slug, path, about in files:
            try:
                if slug in found or not path.stat().st_size:
                    continue
            except OSError:
                continue
            try:
                info = json.loads(about.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                info = {}
            if not isinstance(info, dict) or info.get("archived"):
                continue
            mine = self.config.projects.get(slug, {})
            color = str(mine.get("color") or info.get("color") or "")
            found[slug] = Board(slug, clean(str(mine.get("name") or info.get("name") or slug), 40),
                                color if re.fullmatch(r"#[0-9a-fA-F]{6}", color) else "", path)
        return list(found.values())

    def session_files(self):
        """Profile name -> state.db, the main Hermes profile included as "default"."""
        home = self.config.hermes_home
        files = {"default": home / "state.db"}
        files.update((path.parent.name, path) for path in sorted(home.glob("profiles/*/state.db")))
        return {name: path for name, path in files.items() if name not in self.config.hidden_profiles and path.is_file()}

    def name(self, profile):
        return self.config.profiles.get(profile) or profile or ""

    def ticket_of(self, title):
        found = self.ticket.search(title or "")
        return found.group(1) if found else ""

    # -- the whole office ---------------------------------------------------------------------------------------

    def state(self):
        now = self.clock()
        boards, cards, runs, lines, handoffs, questions, cursors, replay, booked = [], [], [], [], [], [], {}, [], []
        for board in self.boards():
            entry = {"slug": board.slug, "name": board.name, "color": board.color, "ok": True}
            boards.append(entry)
            try:
                with read_only(board.path) as db:
                    part = self._board(db, board, now)
                    if self.config.replay:
                        replay += self._replay(db, board, now)
                    booked += self.meetings.on_board(db, board.slug, now)
            except sqlite3.Error:
                entry["ok"] = False     # a busy or broken board looks empty until the next poll
                continue
            entry["statuses"] = part["statuses"]
            cursors[board.slug] = part["cursor"]
            cards += part["cards"]
            runs += part["runs"]
            lines += part["lines"]
            handoffs += part["handoffs"]
            questions += part["questions"]
        cards.sort(key=lambda card: card.pop("order"))
        handoffs.sort(key=lambda item: item["at"])
        lines.sort(key=self._line_order)
        jobs = self._jobs(runs, now)
        more = {}               # only what the settings ask for
        if self.config.replay:
            more["replay"] = sorted(replay, key=lambda item: item["at"])[-REPLAYS:]
        if self.config.signals:
            more["signals"] = signals.read(self.config.signals, now)
        if self.meetings.on:
            meetings = self._meetings(booked, now)
            self._mark_meetings(jobs, meetings)
            more["meetings"] = [meeting.shown() for meeting in meetings]
            self._hide_sessions(jobs)
        state = {"now": now, "stages": {stage: sum(card["stage"] == stage for card in cards) for stage in STAGES},
                 "boards": boards, "cards": cards, "jobs": jobs, "handoffs": handoffs,
                 "cursors": cursors, "questions": questions, "lines": lines, "residents": self._residents(), "lead": self.config.lead,
                 **more}
        state = every_text(state, self.meetings.hide) if self.meetings.on else state
        for line in state["lines"]:         # shortened last, because a part of an id is not masked
            line["title"] = cut(line["title"], 60)
        return state

    def _residents(self):
        names = dict(self.config.profiles)
        if self.config.lead:
            names.setdefault(self.config.lead, self.config.lead)
        return [{"profile": profile, "name": name} for profile, name in names.items()]

    def _board(self, db, board, now):
        cards, runs, statuses = [], [], {}
        rows = db.execute(f"SELECT {COLUMNS} FROM tasks WHERE status != 'archived' AND (status != 'done' OR completed_at > ?)",
                          (now - DONE_SECONDS,)).fetchall()
        for row in rows:
            statuses[row["status"]] = statuses.get(row["status"], 0) + 1
            run = self._run(db, row, f"{board.slug}/{row['id']}") if row["status"] == "running" else None
            if run:
                runs.append(run)
            cards.append({**self._card(board, row, run), "order": self._order(row)})
        cursor = db.execute("SELECT coalesce(max(id), 0) FROM task_events").fetchone()[0]
        questions = self._questions(db, board, [r for r in rows if r["status"] in STUCK])
        return {"cards": cards, "runs": runs, "statuses": statuses, "cursor": cursor, "questions": questions,
                "handoffs": self._handoffs(db, board, cursor - HANDOFF_ROWS, now - HANDOFF_SECONDS),
                "lines": self._lines(db, board, cards, questions, now)}

    def _card(self, board, row, run=None):
        who = run["profile"] if run else row["assignee"] or ""
        return {"id": f"{board.slug}/{row['id']}", "board": board.slug, "title": clean(row["title"], LONG),
                "ticket": self.ticket_of(row["title"]), "stage": self._stage(row["status"], run),
                "blocked": row["status"] == "blocked", "profile": who, "who": self.name(who)}

    # -- runs as railway lines ----------------------------------------------------------------------------------

    def _lines(self, db, board, cards, questions, now):
        """The runs on this board. A database that has no tenants or links yet has no runs either."""
        try:
            found = self.runs.of_board(db, board.slug, now - DONE_SECONDS)
        except sqlite3.OperationalError as error:
            if "locked" in str(error):
                raise
            return []
        known, asked = {card["id"]: card for card in cards}, {question["card"] for question in questions}
        return [{**run, "id": f"{board.slug}/{run['name']}", "board": board.slug, "title": clean(run["title"], LONG),
                 "final": f"{board.slug}/{run['final']}" if run["final"] else "",
                 "riders": [f"{board.slug}/{card}" for card in run["riders"]],
                 "stations": [self._station(board, place, known, asked) for place in run["stations"]]} for run in found]

    def _station(self, board, place, known, asked):
        row = place["row"]
        card = known.get(f"{board.slug}/{row['id']}") or self._card(board, row)
        state, train = self._stop(row["status"], place["begun"], card["stage"], card["id"] in asked)
        return {**{key: value for key, value in card.items() if key != "order"}, "state": state, "train": train,
                "depth": place["depth"], "after": [f"{board.slug}/{parent}" for parent in place["after"]],
                "returned": place["returned"]}

    @staticmethod
    def _stop(status, begun, stage, asked):
        """(what the station shows, whether a train is there). A train is a card that a bot has begun and not finished."""
        if status == "blocked" or asked or (status == "triage" and begun):          # a new idea in triage only waits
            return "question" if asked else "blocked", begun
        if stage == "waiting" and begun:
            return "development", True          # returned, unblocked or parked, and a bot goes on with it later
        return stage, stage in ("development", "review")

    @staticmethod
    def _line_order(line):
        """Running and stalled runs first, then those somebody stopped, then finished ones. Old before new, so that a
        new run does not move the others."""
        rank = {"stopped": 1, "finished": 2}.get(line["status"], 0)
        return (rank, -line["finished"], line["started"], line["id"])

    @staticmethod
    def _stage(status, run):
        if status == "running":     # a reviewer's run on a card is still review work
            return "review" if run["reviewing"] else "development"
        return status if status in ("review", "done") else "waiting"

    @staticmethod
    def _order(row):
        if row["status"] == "done":
            return (0, 0, -(row["completed_at"] or 0))
        rank = WAITING.index(row["status"]) if row["status"] in WAITING else 0
        return (rank, -(row["priority"] or 0), row["created_at"] or 0)

    @staticmethod
    def _run(db, task, card_id):
        run_id = task["current_run_id"]
        run = db.execute("SELECT profile, started_at FROM task_runs WHERE id=?", (run_id,)).fetchone()
        found = {"id": f"run:{card_id}:{run_id}", "card": card_id, "title": task["title"] or "", "reviewing": False,
                 "profile": (run and run["profile"]) or task["assignee"] or "", "session": "",
                 "since": (run and run["started_at"]) or task["started_at"] or task["created_at"]}
        for event in db.execute("SELECT kind, payload FROM task_events WHERE run_id=? AND kind IN "
                                "('claimed','owner_admitted') ORDER BY id", (run_id,)):
            data = payload_of(event)
            if event["kind"] == "claimed":
                found["reviewing"] = data.get("source_status") == "review"
            else:
                found["session"] = str(data.get("session_id") or "")
        return found

    def _replay(self, db, board, now):
        """The last hand-offs of the day, each with the number of times that its card had been returned by then."""
        found = self._handoffs(db, board, 0, now - REPLAY_SECONDS, REPLAYS)
        for item in found:
            item["returned"] = db.execute("SELECT count(*) FROM task_events WHERE task_id=? AND id <= ? AND kind='changes_requested'",
                                          (item["card"].partition("/")[2], item["event"])).fetchone()[0]
        return found

    def _handoffs(self, db, board, after, since, limit=-1):
        rows = db.execute(f"SELECT e.id, e.task_id, e.kind, e.payload, e.created_at, r.profile, t.title FROM task_events e "
                          f"LEFT JOIN task_runs r ON r.id = e.run_id LEFT JOIN tasks t ON t.id = e.task_id "
                          f"WHERE e.id > ? AND e.created_at > ? "
                          f"AND e.kind IN ({','.join('?' * len(HANDOFFS))}) ORDER BY e.id DESC LIMIT ?",
                          (after, since, *HANDOFFS, limit)).fetchall()
        found = []
        for row in reversed(rows):
            data, giver, taker = payload_of(row), row["profile"] or "", ""
            if row["kind"] == "review_requested":
                giver, taker = data.get("implementer") or giver, data.get("reviewer") or ""
            elif row["kind"] == "changes_requested":
                giver, taker = data.get("reviewer") or giver, data.get("implementer") or ""
            found.append({"board": board.slug, "event": row["id"], "kind": row["kind"], "at": row["created_at"],
                          "card": f"{board.slug}/{row['task_id']}", "title": clean(row["title"], LONG),
                          "from": str(giver), "to": str(taker)})
        return found

    def _questions(self, db, board, tasks):
        found = []
        for task in tasks:
            question = self._open_question(db, task["id"], self._comments(db, task["id"]))
            if question:
                found.append({"card": f"{board.slug}/{task['id']}", "title": clean(task["title"], LONG),
                              "text": self._question_text(question), "at": question["created_at"]})
        return sorted(found, key=lambda item: item["at"])

    @staticmethod
    def _comments(db, task_id):
        return db.execute("SELECT body, created_at FROM task_comments WHERE task_id=? ORDER BY id DESC", (task_id,)).fetchall()

    def _open_question(self, db, task_id, comments):
        """The newest question, unless a later comment decided it or put the card on hold."""
        marks = self.config.marks
        for position, comment in enumerate(comments):       # newest first
            if comment["body"].startswith(marks.question):
                later = comments[:position]
                break
        else:
            return None
        if any(note["body"].startswith(marks.decision) for note in later):
            return None
        hold = next((note for note in later if note["body"].startswith(marks.hold)), None)
        if hold is None:
            return comment
        # A hold counts until the card is blocked again.
        blocked = db.execute(f"SELECT 1 FROM task_events WHERE task_id=? AND created_at > ? AND kind IN "
                             f"({','.join('?' * len(BLOCKS))}) LIMIT 1", (task_id, hold["created_at"], *BLOCKS)).fetchone()
        return comment if blocked else None

    def _question_text(self, comment):
        """What the owner has to read. Everything below a '---' line is technical evidence."""
        body = comment["body"][len(self.config.marks.question):]
        return clean(re.split(r"(?m)^[ \t]*---+[ \t]*$", body, maxsplit=1)[0], LONG)

    # -- who is doing what --------------------------------------------------------------------------------------

    def _jobs(self, runs, now):
        """What every bot does right now: one job per card, and one for all its chats together."""
        jobs, files = [], self.session_files()
        for profile in list(files) + sorted({run["profile"] for run in runs} - set(files)):
            if profile in self.config.hidden_profiles:
                continue
            mine = [run for run in runs if run["profile"] == profile]
            try:
                if profile not in files:
                    raise sqlite3.OperationalError("no session database")
                with read_only(files[profile]) as db:
                    jobs += self._profile_jobs(db, profile, mine, now)
            except sqlite3.Error:
                jobs += [self._job(profile, None, now, run) for run in mine]
        return sorted(jobs, key=lambda job: job["since"])

    def _profile_jobs(self, db, profile, runs, now):
        columns = ("id, source, title, parent_session_id, started_at, ended_at, last_activity_at, "
                   "last_activity_description")
        rows = db.execute(f"SELECT {columns} FROM sessions WHERE ended_at IS NULL "
                          "AND coalesce(last_activity_at, started_at) > ?", (now - ACTIVE_SECONDS,)).fetchall()
        active = {row["id"]: row for row in rows}

        def session(key):
            return active.get(key) or db.execute(f"SELECT {columns} FROM sessions WHERE id=?", (key,)).fetchone()

        def owner(row):         # a helper may have helpers of its own; they all belong to the first session
            for _ in range(8):
                parent = session(row["parent_session_id"]) if row["parent_session_id"] else None
                if parent is None or row["source"] != "subagent":
                    break
                row = parent
            return row

        jobs, chats = {}, {}        # session (or run without one) -> job
        for run in sorted(runs, key=lambda run: not run["session"]):
            row = session(run["session"]) if run["session"] else next(
                (row for row in rows if row["source"] == "kanban" and run["title"] and row["id"] not in jobs
                 and (row["title"] or "").startswith(run["title"][:60])), None)
            jobs[row["id"] if row else run["id"]] = self._job(profile, row, now, run)
        helpers = [row for row in rows if row["source"] == "subagent"]
        for row in [row for row in rows if row["source"] != "subagent"] + [owner(row) for row in helpers]:
            if row["id"] not in jobs and row["ended_at"] is None and row["source"] not in ("kanban", "subagent"):
                chats[row["id"]] = self._job(profile, row, now)
        for row in helpers:
            key = owner(row)["id"]
            job = jobs.get(key) or chats.get(key)
            if job:
                job["helpers"].append({"id": row["id"], "since": row["started_at"],
                                       "activity": current_activity(row["last_activity_description"])})
        mark = self._workshop_mark(db, self.config.workshop.get(profile), chats)
        return list(jobs.values()) + self._one_seat(profile, list(chats.values()), mark)

    def _workshop_mark(self, db, places, chats):
        """What the chats in these places, and in threads there, say about the bot: nothing while none of them counts,
        "changing" while the newest record of them all is a tool that is there to change something and its chat still
        counts, else "talking". The record of a chat that has ended or gone quiet stays the newest until another one is
        newer, so that a change which is over does not come back. Of two records from the same moment the one with the
        later message is the newer."""
        if not places or not chats:
            return ""
        listed = db.execute(LISTED.format(places=",".join("?" * len(places))), [*places, *places]).fetchall()
        if not any(row["id"] in chats for row in listed):
            return ""

        def saved_at(row):
            return max(row["status_at"], row["started_at"]) if self._status_decides(row) else row["message_at"]

        newest = max(listed, key=lambda row: (saved_at(row), row["message_id"], row["id"] in chats))
        still_counts = newest["id"] in chats
        return "changing" if still_counts and self._tool_in_use(db, newest) in CHANGING else "talking"

    @staticmethod
    def _status_decides(chat):
        """Whether the status line of this row of LISTED is its newest record. Hermes saves the line only once a minute,
        so it counts only when it is newer than the messages. Two lines never count, because they do not say what runs
        now: after "tool completed" the next call may have started, and the wrapper `tool_call` hides the name."""
        newer = not chat["message_id"] or chat["status_at"] > chat["message_at"]
        return newer and running_tool(chat["status"]) != "tool_call" and not chat["status"].startswith("tool completed")

    @staticmethod
    def _tool_in_use(db, chat):
        """The tool that runs now in this row of LISTED, or that ran last if the bot has done nothing since. Hermes saves
        each call before the tool starts and each result when it ends. A status line that decides also ends a tool,
        because the bot reads or writes an answer."""
        if Records._status_decides(chat):
            return running_tool(chat["status"])
        if chat["role"] in ("assistant", "tool"):
            call = db.execute(OPEN_CALL, (chat["id"],)).fetchone()
            if call:
                return call["inner"] or call["tool"]
        return chat["tool_name"] if chat["role"] == "tool" else ""

    @staticmethod
    def _one_seat(profile, chats, workshop):
        """All chats of a bot as one job that shows what the liveliest of them does."""
        if not chats:
            return []
        chats.sort(key=lambda chat: -chat["active"])
        same = len({chat["source"] for chat in chats}) == 1
        return [{**chats[0], "id": f"chat:{profile}", "source": chats[0]["source"] if same else "other",
                 "since": min(chat["since"] for chat in chats), "helpers": [h for chat in chats for h in chat["helpers"]],
                 "chats": [{key: chat[key] for key in ("source", "session", "activity", "since")} for chat in chats],
                 **({"workshop": workshop} if workshop else {})}]

    def _job(self, profile, row, now, run=None):
        active = (row["last_activity_at"] or row["started_at"]) if row else run["since"]
        alive = row and row["ended_at"] is None and active > now - ACTIVE_SECONDS
        activity = current_activity(row["last_activity_description"]) if alive else "quiet"
        return {"id": run["id"] if run else "", "profile": profile, "name": self.name(profile), "activity": activity,
                "since": run["since"] if run else row["started_at"], "active": active, "card": run["card"] if run else None,
                "source": "kanban" if run else row["source"], "session": row["id"] if row else "", "helpers": []}

    # -- meetings -----------------------------------------------------------------------------------------------

    def _meetings(self, booked, now):
        """The meetings to show, with what everybody said."""
        files = self.session_files()
        self._learn_places(files)
        chats = self._ask(files, files, lambda db, profile: self.meetings.chats(db, now))
        talks = self.meetings.talks(chats, now)
        self._ask(files, talks, lambda db, profile: [self.meetings.follow(db, chat, now) for chat in talks[profile]])
        meetings = self.meetings.shown(booked, chats, now)
        guests = {profile for meeting in meetings for profile, _ in meeting.sessions}
        self._ask(files, guests, lambda db, profile: [self.meetings.listen(db, profile, meeting, now) for meeting in meetings])
        return meetings

    def _learn_places(self, files):
        self._ask(files, files, self.meetings.learn)
        self.meetings.use_places()

    @staticmethod
    def _ask(files, profiles, question):
        """Bot -> the answer of its database. A bot whose database cannot be read is left out."""
        answers = {}
        for profile in profiles:
            try:
                with read_only(files[profile]) as db:
                    answers[profile] = question(db, profile)
            except sqlite3.Error:
                continue
        return answers

    @staticmethod
    def _mark_meetings(jobs, meetings):
        """Tells of a bot's chats, and of the seat they share, which meeting they are."""
        places = {place: meeting.id for meeting in meetings for place in meeting.sessions}
        for job in jobs:
            for chat in job.get("chats", ()):
                if (job["profile"], chat["session"]) in places:
                    chat["meeting"] = places[job["profile"], chat["session"]]
                    job.setdefault("meeting", chat["meeting"])

    @staticmethod
    def _hide_sessions(jobs):
        """The last step before the page gets the jobs. activities() knows the session of a reference."""
        for job in jobs:
            for place in (job, *job.get("chats", ())):
                place["session"] = place["session"] and reference(job["profile"], place["session"])
            for helper in job["helpers"]:
                helper["id"] = reference(job["profile"], helper["id"])

    def statement(self, meeting_id, statement_id):
        """The full text of one statement in a meeting that is still shown."""
        now, booked = self.clock(), []
        if not self.meetings.on:
            return None
        for board in self.boards():
            try:
                with read_only(board.path) as db:
                    booked += self.meetings.on_board(db, board.slug, now)
            except sqlite3.Error:
                continue
        return next(({"who": said["who"], "at": said["at"], "text": said["text"], "conclusion": said["conclusion"]}
                     for meeting in self._meetings(booked, now) if meeting.id == meeting_id
                     for said in meeting.statements if said["id"] == statement_id), None)

    # -- details for the panels ---------------------------------------------------------------------------------

    def card(self, card_id):
        slug, _, task_id = card_id.partition("/")
        board = next((board for board in self.boards() if board.slug == slug), None)
        if board is None:
            return None
        with read_only(board.path) as db:
            task = db.execute("SELECT id, title, status, assignee, created_at FROM tasks WHERE id=?", (task_id,)).fetchone()
            if task is None:
                return None
            events = db.execute(f"SELECT e.kind, e.payload, e.created_at, r.profile FROM task_events e LEFT JOIN "
                                f"task_runs r ON r.id = e.run_id WHERE e.task_id=? AND e.kind IN "
                                f"({','.join('?' * len(TIMELINE))}) ORDER BY e.id", (task_id, *TIMELINE)).fetchall()
            stuck = task["status"] in STUCK
            comments = self._comments(db, task_id) if stuck else []
            question = self._open_question(db, task_id, comments)
        reason, gave_up = self._reason(comments, events, question) if stuck else ("", False)
        ticket = self.ticket_of(task["title"])
        base = self.config.jira_base_url.rstrip("/")
        shown = {"id": card_id, "title": clean(task["title"], LONG), "ticket": ticket,
                 "question": self._question_text(question) if question else "", "reason": reason, "gave_up": gave_up,
                 "url": f"{base}/browse/{ticket}" if base and ticket else "",
                 "returned": sum(event["kind"] == "changes_requested" for event in events),
                 "timeline": self._timeline(events)}
        if not self.meetings.on:
            return shown
        self._learn_places(self.session_files())
        return every_text(shown, self.meetings.hide)

    def _timeline(self, events):
        steps = []
        for event in events:
            data, step, who = payload_of(event), TIMELINE[event["kind"]], event["profile"] or ""
            if step == "started" and data.get("source_status") == "review":
                step = "reviewing"
            elif step == "sent":
                who = data.get("implementer") or who
            elif step == "returned":
                who = data.get("reviewer") or who
            # A crashed or rate-limited run is started again; that is not a new stage.
            if not steps or (steps[-1]["step"], steps[-1]["who"]) != (step, self.name(str(who))):
                steps.append({"step": step, "who": self.name(str(who)), "at": event["created_at"]})
        return steps[-40:]

    def _reason(self, comments, events, question):
        """Why the card is stuck now: (one line, whether its bot gave up without a word). The line is empty when the
        last word is the open question, which the page shows in full, or a question that has its answer."""
        marks = self.config.marks
        block = events[-1] if events and events[-1]["kind"] in BLOCKS else None
        blocked = block["created_at"] if block else 0
        moved = next((event["created_at"] for event in reversed(events) if event["kind"] not in BLOCKS), 0)
        answered = False
        for note in comments:       # newest first
            mark, at = self._mark(note["body"]), note["created_at"]
            if note["body"].startswith(marks.decision):
                answered = answered or at >= blocked
                if at <= blocked:
                    break           # blocked again after this answer: it closed all that was said before
            if at < moved or (mark == marks.hold and at < blocked):
                break               # words about an earlier block, or a hold that has ended
            if note is question:
                return "", False
            if mark and mark != marks.question:
                return self._first_line(note["body"][len(mark):]), False
        if block is None:
            return "", False
        reason = str(payload_of(block).get("reason") or "")     # its "error" is not shown: it can quote the worker's output
        mark = self._mark(reason)
        if reason == "initial_status" or (answered and mark == marks.question):
            return "", False
        line = self._first_line(reason[len(mark):])
        return line, not line and block["kind"] == "gave_up"

    def _mark(self, text):
        marks = self.config.marks
        return next((mark for mark in (marks.reason, marks.question, marks.hold) if text.startswith(mark)), "")

    @staticmethod
    def _first_line(text):
        # Masked before it is cut, so that a key that spans lines cannot lose the part that gives it away.
        return next((line.strip() for line in clean(text, LONG).splitlines() if line.strip()), "")

    def activities(self, profile, sessions):
        """The last five activities in these sessions, or in the profile's latest session. Every use of a tool is one."""
        path = self.session_files().get(profile)
        if path is None:
            return []
        with read_only(path) as db:
            asked = sessions[:50]
            if asked and self.meetings.on:      # the page has only references, see _hide_sessions()
                sessions = [key for key, in db.execute("SELECT id FROM sessions") if reference(profile, key) in asked]
            else:
                sessions = asked or [row["id"] for row in db.execute(
                    "SELECT id FROM sessions WHERE source != 'subagent' "
                    "ORDER BY coalesce(last_activity_at, started_at) DESC LIMIT 1")]
            rows = db.execute(f"SELECT tool_name, timestamp FROM messages WHERE session_id IN "
                              f"({','.join('?' * len(sessions))}) AND role='tool' ORDER BY id DESC LIMIT 5", sessions).fetchall()
        return [{"activity": activity_of(row["tool_name"] or "unknown"), "at": row["timestamp"]} for row in rows]
