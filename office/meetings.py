"""Meetings of the bots: who takes part, and what each of them said.

A card meeting begins and ends with a comment on its card. A meeting without a card is a thread in the meeting channel.
What a bot said is in its own session database. What a script posts is in no database, so it is not shown.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

from .text import clean, conclusion_of, gist, without_ids

KEEP_SECONDS = 600              # how long the last meeting stays after its end
SILENT_SECONDS = 900            # a meeting without a card is over when nobody was active for this long
LONGEST_SECONDS = 6 * 3600      # a card meeting without a result is over after this
THREAD_SECONDS = 24 * 3600      # a thread that had a card meeting is not a meeting without a card for this long
EARLY_SECONDS = 60              # the first question can be older than the comment that announces the meeting
TEXT = 20_000

# The newest record of every chat in the threads of card meetings and in the meeting channel.
CHATS = """
SELECT s.id, coalesce(s.thread_id, s.chat_id, '') AS thread, s.started_at,
       max(s.started_at, coalesce(s.last_activity_at, 0),
           coalesce((SELECT max(timestamp) FROM messages WHERE session_id = s.id), 0)) AS active
FROM sessions s WHERE coalesce(s.source, '') NOT IN ('kanban', 'subagent', 'cron') AND s.started_at <= ?
  AND (s.thread_id IN ({threads})
       OR (? != '' AND json_valid(s.origin_json) AND json_extract(s.origin_json, '$.parent_chat_id') = ?))"""
SAID = """
SELECT id, timestamp, content FROM messages WHERE session_id = ? AND role = 'assistant' AND finish_reason = 'stop'
  AND trim(coalesce(content, '')) != '' AND timestamp BETWEEN ? AND ? ORDER BY timestamp, id"""


@dataclass
class Meeting:
    id: str
    start: float
    end: float | None
    thread: str = ""            # never leaves the server
    card: str | None = None
    title: str = ""
    result: str = ""
    participants: list = field(default_factory=list)
    sessions: list = field(default_factory=list)        # (profile, session id)
    statements: list = field(default_factory=list)

    def shown(self):
        return {"id": self.id, "card": self.card, "title": self.title, "start": self.start, "end": self.end, "result": self.result,
                "participants": self.participants,
                "statements": [{key: value for key, value in said.items() if key != "text"} for said in self.statements]}


@lru_cache(maxsize=512)
def _summary(text, mark):
    return gist(text, mark), conclusion_of(text, mark)


class Meetings:
    def __init__(self, settings, name, hidden):
        self.settings, self.name, self.hidden = settings, name, hidden
        self.on = bool(settings.start or settings.channel)
        self.names = {guest: name(profile) for guest, profile in settings.participants.items()}
        self.threads = {}       # board -> threads of its card meetings, also while the board cannot be read

    def _safe(self, text, limit, thread=""):
        return without_ids(clean(text, limit), self.names, (thread, self.settings.channel))

    def on_board(self, db, slug, now):
        """The card meetings of the last day. A meeting ends with the next result, or with the next meeting on its card."""
        start, result = self.settings.start, self.settings.result
        if not start:
            return []
        rows = db.execute("SELECT c.id, c.task_id, substr(c.body, 1, 4000) AS body, c.created_at, t.title FROM task_comments c "
                          "LEFT JOIN tasks t ON t.id = c.task_id WHERE c.created_at > ? AND c.created_at <= ? "
                          "AND (substr(c.body, 1, ?) = ? OR substr(c.body, 1, ?) = ?) ORDER BY c.id",
                          (now - THREAD_SECONDS, now, len(start), start, len(result), result)).fetchall()
        found, current = [], {}     # card -> its meeting that has not ended
        for row in rows:
            before = current.pop(row["task_id"], None)
            if before and row["created_at"] < before.end:
                before.end = row["created_at"]
            if row["body"].startswith(result):
                if before and before.end == row["created_at"]:
                    before.result = self._safe(row["body"][len(result):].strip().split("\n")[0], 300, before.thread)
                continue
            thread = re.search(r"\bthread_id=(\S+)", row["body"])
            guests = re.search(r"\bparticipants=(\S+)", row["body"])
            profiles = [self.settings.participants.get(guest) for guest in guests.group(1).split(",")] if guests else []
            meeting = Meeting(f"{slug}/{row['task_id']}:{row['id']}", row["created_at"], row["created_at"] + LONGEST_SECONDS,
                              thread.group(1) if thread else "", f"{slug}/{row['task_id']}")
            meeting.title = self._safe(row["title"], TEXT, meeting.thread)
            meeting.participants = [profile for profile in dict.fromkeys(profiles) if profile and profile not in self.hidden]
            current[row["task_id"]] = meeting
            found.append(meeting)
        self.threads[slug] = {meeting.thread for meeting in found if meeting.thread}
        return found

    def chats(self, db, now):
        """The chats of one bot that can belong to a meeting which is still shown, each with the times of its records."""
        threads, channel = sorted(set().union(*self.threads.values())), self.settings.channel
        rows = db.execute(CHATS.format(threads=",".join("?" * len(threads))), (now, *threads, channel, channel)).fetchall()
        found = []
        for row in rows:
            times = []
            if row["thread"] not in threads:
                if row["active"] <= now - SILENT_SECONDS - KEEP_SECONDS:
                    continue
                times = [at for at, in db.execute("SELECT timestamp FROM messages WHERE session_id = ?", (row["id"],))]
                times = [at for at in (row["started_at"], row["active"], *times) if at <= now]
            found.append({"session": row["id"], "thread": row["thread"], "started": row["started_at"], "times": times})
        return found

    def shown(self, booked, chats, now):
        """The meetings that go on, and the one that ended last. `chats` is profile -> chats()."""
        by_thread = {}
        for profile, mine in chats.items():
            for chat in mine:
                by_thread.setdefault(chat["thread"], []).append((profile, chat))
        found = []
        for meeting in booked:
            for profile, chat in by_thread.get(meeting.thread, ()) if meeting.thread else ():
                if chat["started"] <= meeting.end:
                    self._seat(meeting, profile, chat)
            found.append(meeting)
        known = set().union(*self.threads.values())
        found += [self._sitting(mine) for thread, mine in by_thread.items() if thread not in known]
        for meeting in found:
            if meeting.end > now:
                meeting.end = None
        over = [meeting for meeting in found if meeting.end is not None and meeting.end > now - KEEP_SECONDS]
        last = max(over, key=lambda meeting: (meeting.end, meeting.start), default=None)
        return sorted((meeting for meeting in found if meeting.end is None or meeting is last),
                      key=lambda meeting: (meeting.start, meeting.id))

    @staticmethod
    def _seat(meeting, profile, chat):
        if profile not in meeting.participants:
            meeting.participants.append(profile)
        meeting.sessions.append((profile, chat["session"]))

    def _sitting(self, mine):
        """A meeting without a card. People can come back to a thread, so it starts after the last long silence there."""
        times = sorted({(at, profile, chat["session"]) for profile, chat in mine for at in chat["times"]}, reverse=True)
        first = last = times[0]
        for record in times:
            if first[0] - record[0] >= SILENT_SECONDS:
                break
            first = record
        meeting = Meeting(f"talk:{first[1]}:{first[2]}:{int(first[0] * 1000)}", first[0], last[0] + SILENT_SECONDS)
        for profile, chat in sorted(mine, key=lambda place: min(place[1]["times"])):
            if any(at >= first[0] for at in chat["times"]):
                self._seat(meeting, profile, chat)
        return meeting

    def listen(self, db, profile, meeting, now):
        """Adds what this bot said in the meeting."""
        early = EARLY_SECONDS if meeting.card else 0
        until = now if meeting.end is None else meeting.end
        for who, session in meeting.sessions:
            if who != profile:
                continue
            for row in db.execute(SAID, (session, meeting.start - early, until)):
                text = self._safe(str(row["content"]), TEXT, meeting.thread)
                first, conclusion = _summary(text, self.settings.conclusion)
                meeting.statements.append({"id": f"{profile}:{row['id']}", "who": profile, "at": row["timestamp"], "gist": first,
                                           "conclusion": conclusion, "text": text})
        meeting.statements.sort(key=lambda said: (said["at"], said["who"]))
