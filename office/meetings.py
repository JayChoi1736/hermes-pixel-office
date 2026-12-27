"""Meetings of the bots: who takes part, and what each of them said.

A card meeting begins and ends with a comment on its card. A meeting without a card is a thread in the meeting channel.
What a bot said is in its own session database. What a script posts is in no database, so it is not shown.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from functools import lru_cache

from .databases import coarse
from .text import clean, conclusion_of, cut, gist, id_filter, masked, reference

KEEP_SECONDS = 600              # how long the last meeting stays after its end
SILENT_SECONDS = 900            # a meeting without a card is over when nobody was active for this long
LONGEST_SECONDS = 6 * 3600      # a card meeting without a result is over after this
THREAD_SECONDS = 24 * 3600      # a thread that had a card meeting is not a meeting without a card for this long
EARLY_SECONDS = 60              # the first question can be older than the comment that announces the meeting
TEXT = 20_000

# Every chat in the threads of card meetings and in the meeting channel, with the time of its status line and of its
# newest record.
CHATS = """
SELECT s.id, coalesce(s.thread_id, s.chat_id, '') AS thread, s.started_at, coalesce(s.last_activity_at, 0) AS status_at,
       max(s.started_at, coalesce(s.last_activity_at, 0),
           coalesce((SELECT max(timestamp) FROM messages WHERE session_id = s.id), 0)) AS active
FROM sessions s WHERE coalesce(s.source, '') NOT IN ('kanban', 'subagent', 'cron') AND s.started_at IS NOT NULL
  AND (s.thread_id IN ({threads})
       OR (? != '' AND json_valid(s.origin_json) AND json_extract(s.origin_json, '$.parent_chat_id') = ?))"""
# Every place that the bot chats in. The sources left out are no chats with people.
PLACES = """
SELECT DISTINCT chat_id, thread_id, CASE WHEN json_valid(origin_json) THEN json_extract(origin_json, '$.parent_chat_id') END
FROM sessions WHERE coalesce(source, '') NOT IN ('kanban', 'subagent', 'cron', 'cli', 'gui', 'local', 'oneshot')"""
# When a chat has a message, and whether the bot still has to go on after it.
TIMES = """
SELECT timestamp, max(timestamp, ?) AS at, role = 'user' AS asked, role IN ('user', 'tool') OR coalesce(finish_reason, '') = 'tool_calls' AS works
FROM messages WHERE session_id = ? AND timestamp IS NOT NULL ORDER BY at, id"""
# Hermes can store an answer a second time when it shortens a long chat.
SAID = """
SELECT min(id) AS id, timestamp, content FROM messages WHERE session_id = ? AND role = 'assistant' AND finish_reason = 'stop'
  AND trim(coalesce(content, '')) != '' AND timestamp >= ? GROUP BY timestamp, content ORDER BY timestamp, id"""


@dataclass
class Meeting:
    id: str
    start: float
    end: float | None
    heard: float = 0            # what the bots said since then belongs to the meeting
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


class Meetings:
    def __init__(self, settings, name, hidden):
        self.settings, self.name, self.hidden = settings, name, hidden
        self.on = bool(settings.start or settings.channel)
        self.names = {guest: name(profile) for guest, profile in settings.participants.items()}
        self.threads = {}       # board -> threads of its card meetings, also while the board cannot be read
        self.places = {}        # bot -> ids of the channels and threads that it chats in, also while its database cannot be read
        self.known = None       # the places that hide() and read() mask
        self.seen, self.seen_at = {}, 0         # thread -> the latest meetings without a card in it, see _sittings()
        self.use_places()

    def learn(self, db, profile):
        """Remembers the places of this bot. A name like "general" could be any word, so only an id with a digit counts."""
        self.places[profile] = {str(place) for row in db.execute(PLACES) for place in row
                                if place and len(str(place)) > 4 and re.search(r"\d", str(place))}

    def use_places(self):
        """From now on hide() masks every place that is known. What read() remembers was masked with the places from
        before, so a change in them starts it anew."""
        known = set().union((self.settings.channel,), *self.threads.values(), *self.places.values())
        if known == self.known:
            return
        hide, mark = id_filter(self.names, known), self.settings.conclusion

        @lru_cache(maxsize=512)
        def read(content):
            """The full text, the gist and the conclusion of a statement. Masked first, so that no cut splits a key."""
            text = hide(masked(content))
            return text, gist(text, mark), conclusion_of(text, mark)

        self.known, self.hide, self.read = known, hide, read

    def _safe(self, text, limit):
        return cut(self.hide(clean(text, TEXT)), limit)

    def on_board(self, db, slug, now):
        """The card meetings of the last day. A meeting ends with the next result, or with the next meeting on its card."""
        start, result = self.settings.start, self.settings.result
        if not start:
            return []
        since = now - THREAD_SECONDS
        rows = db.execute("SELECT c.id, c.task_id, substr(c.body, 1, 4000) AS body, c.created_at, t.title FROM task_comments c "
                          "LEFT JOIN tasks t ON t.id = c.task_id WHERE c.created_at > ? "
                          "AND (substr(c.body, 1, ?) = ? OR substr(c.body, 1, ?) = ?) ORDER BY c.id",
                          (coarse(since), len(start), start, len(result), result))
        found, current = [], {}     # card -> its meeting that has not ended
        for row in rows:
            if not since < row["created_at"] <= now:
                continue
            before = current.pop(row["task_id"], None)
            if before and row["created_at"] < before.end:
                before.end = row["created_at"]
            if row["body"].startswith(result):
                if before and before.end == row["created_at"]:
                    before.result = row["body"][len(result):].strip().split("\n")[0]
                continue
            thread = re.search(r"\bthread_id=(\S+)", row["body"])
            guests = re.search(r"\bparticipants=(\S+)", row["body"])
            profiles = [self.settings.participants.get(guest) for guest in guests.group(1).split(",")] if guests else []
            meeting = Meeting(f"{slug}/{row['task_id']}:{row['id']}", row["created_at"], row["created_at"] + LONGEST_SECONDS,
                              row["created_at"] - EARLY_SECONDS, thread.group(1) if thread else "", f"{slug}/{row['task_id']}",
                              row["title"])
            meeting.participants = [profile for profile in dict.fromkeys(profiles) if profile and profile not in self.hidden]
            current[row["task_id"]] = meeting
            found.append(meeting)
        self.threads[slug] = {meeting.thread for meeting in found if meeting.thread}
        return found

    def chats(self, db, now):
        """The chats of one bot that can belong to a meeting."""
        threads, channel = sorted(set().union(*self.threads.values())), self.settings.channel
        rows = db.execute(CHATS.format(threads=",".join("?" * len(threads))), (*threads, channel, channel)).fetchall()
        return [{"session": row["id"], "thread": row["thread"], "started": row["started_at"], "status": row["status_at"],
                 "active": row["active"], "work": []} for row in rows if row["started_at"] <= now]

    def talks(self, chats, now):
        """The chats, by bot, of all threads without a card in which any bot was active not long ago."""
        booked = set().union(*self.threads.values())
        recent = {chat["thread"] for mine in chats.values() for chat in mine
                  if chat["thread"] not in booked and chat["active"] > now - SILENT_SECONDS - KEEP_SECONDS}
        found = {profile: [chat for chat in mine if chat["thread"] in recent] for profile, mine in chats.items()}
        return {profile: mine for profile, mine in found.items() if mine}

    @staticmethod
    def follow(db, chat, now):
        """Adds when the bot was at work in this chat, as pairs of begin and end. From a question to its answer it works
        without a break, however long a tool takes. The status line changes all the time and keeps no history. After a
        silence it is the first sign of a question that is not stored yet. A question is a little older than the
        session that it opens."""
        last, works = chat["started"], False
        work = [(last, last)]
        for row in db.execute(TIMES, (chat["started"], chat["session"])):
            if row["timestamp"] > now:
                continue
            work.append((last if works and not row["asked"] else row["at"], row["at"]))
            last, works = row["at"], row["works"]
        status = min(chat["status"], now)
        if status > last and (works or status - last < SILENT_SECONDS):
            work.append((last, status))
        elif status > last and status == chat["status"]:
            work.append((status, status))
        chat["work"] = work

    def shown(self, booked, chats, now):
        """The meetings that go on, and the one that ended last. `chats` is profile -> chats(), after follow()."""
        by_thread = {}
        for profile, mine in chats.items():
            for chat in mine:
                by_thread.setdefault(chat["thread"], []).append((profile, chat))
        found = []
        for meeting in booked:
            for profile, chat in by_thread.get(meeting.thread, ()) if meeting.thread else ():
                if chat["started"] <= meeting.end:
                    self._seat(meeting, profile, chat["session"])
            meeting.title, meeting.result = self._safe(meeting.title, TEXT), self._safe(meeting.result, 300)
            found.append(meeting)
        if now < self.seen_at - 60:
            self.seen = {}                      # the clock was set back
        self.seen_at = now
        self.seen = {thread: seen for thread, seen in self.seen.items() if seen[-1][1] > now - 2 * SILENT_SECONDS - KEEP_SECONDS}
        for thread, mine in by_thread.items():
            found += self._sittings(thread, mine)
        for meeting in found:
            if meeting.end > now:
                meeting.end = None
        over = [meeting for meeting in found if meeting.end is not None and meeting.end > now - KEEP_SECONDS]
        last = max(over, key=lambda meeting: (meeting.end, meeting.start), default=None)
        return sorted((meeting for meeting in found if meeting.end is None or meeting is last),
                      key=lambda meeting: (meeting.start, meeting.id))

    @staticmethod
    def _seat(meeting, profile, session):
        if profile not in meeting.participants:
            meeting.participants.append(profile)
        if (profile, session) not in meeting.sessions:
            meeting.sessions.append((profile, session))

    def _sittings(self, thread, mine):
        """The meetings in one thread without a card. When people come back after a long silence, a new one starts.

        The records lose the times of old status lines, and get some messages late. So a meeting that was seen before
        counts like one more record, and keeps its id and its start."""
        works = [(*work, ((profile, chat["session"]),), "") for profile, chat in mine for work in chat["work"]]
        if not works:
            return []
        found, named = [], set()
        for begin, end, seats, known in sorted(works + self.seen.get(thread, [])):
            if not found or begin >= found[-1].end:
                found.append(Meeting(f"talk:{reference(*seats[0])}:{int(begin * 1000)}", begin, begin + SILENT_SECONDS, begin))
            meeting = found[-1]
            meeting.end = max(meeting.end, end + SILENT_SECONDS)
            if known and len(found) not in named:
                named.add(len(found))
                meeting.id, meeting.start = known, begin
            for seat in seats:
                self._seat(meeting, *seat)
        self.seen[thread] = [(meeting.start, meeting.end - SILENT_SECONDS, tuple(meeting.sessions), meeting.id) for meeting in found[-3:]]
        return found

    def listen(self, db, profile, meeting, now):
        """What this bot said in the meeting."""
        until, statements = now if meeting.end is None else meeting.end, []
        if meeting.end is not None and not meeting.card:
            until = math.nextafter(until, 0)        # the next meeting in the thread can begin at the end of this one
        for who, session in meeting.sessions:
            if who != profile:
                continue
            for row in db.execute(SAID, (session, meeting.heard)):
                if row["timestamp"] > until:
                    break
                text, first, conclusion = self.read(str(row["content"]))
                statements.append({"id": f"{profile}:{row['id']}", "who": profile, "at": row["timestamp"], "gist": first,
                                   "conclusion": conclusion, "text": text})
        return statements
