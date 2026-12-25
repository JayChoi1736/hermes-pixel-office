"""Runs: chains of cards that share a tenant. The page shows each as a railway line with one station per card.

A run needs nothing but its cards. A folder with <name>/state.json can add what the board does not know: cards of other
tenants that belong to the run, its final check, and whether it was stopped.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

HALTED = ("stalled", "stopped")
CLOSED = ("done", "archived")
STATE_BYTES = 1_000_000         # a state file is a few kilobytes
COLUMNS = "id, title, status, assignee, priority, created_at, started_at, completed_at, current_run_id"


@lru_cache(maxsize=64)
def route(cards, links):
    """Where each card is on the line: {card: (depth, cards it directly waits for)}, in an order that respects `links`.

    `cards` are ids, oldest first, and `links` are (parent, child) pairs. A link that a longer path already implies is
    left out. Where cards wait for each other in a circle, the oldest goes first and the link that closes the circle is
    left out.
    """
    parents = {card: {parent for parent, child in links if child == card and parent != card} for card in cards}
    parents = {card: found & parents.keys() for card, found in parents.items()}
    before, depth, direct, left = {}, {}, {}, list(cards)
    while left:
        card = next((card for card in left if parents[card] <= before.keys()), left[0])
        left.remove(card)
        known = [parent for parent in before if parent in parents[card]]
        implied = set().union(*(before[parent] for parent in known))
        before[card] = implied.union(known)
        depth[card] = 1 + max((depth[parent] for parent in known), default=-1)
        direct[card] = tuple(parent for parent in known if parent not in implied)
    order = {card: number for number, card in enumerate(cards)}
    return {card: (depth[card], direct[card]) for card in sorted(cards, key=lambda card: (depth[card], order[card]))}


class RunFiles:
    """The state files. One that is only half written counts as its last complete version."""

    def __init__(self, folder):
        self.folder, self.seen = folder and Path(folder), {}       # name -> (time and size of the file, what it said)

    def adopting(self, board):
        """The runs with cards of other tenants. The board does not name them when their own cards are archived or deleted."""
        try:
            names = [path.name for path in self.folder.iterdir()] if self.folder else []
        except OSError:
            return set()
        states = {name: self.read(name) for name in names}
        return {name for name, state in states.items() if state.get("adopted") and state["board"] in ("", board)}

    def read(self, name):
        if not self.folder or not re.fullmatch(r"\w[\w.-]*", name):
            return {}
        try:
            path = self.folder / name / "state.json"
            about = path.stat()
            version = (about.st_mtime_ns, about.st_size)
            old_version, state = self.seen.get(name, (None, {}))
            if version == old_version or about.st_size > STATE_BYTES:
                return state
            text = path.read_bytes()
        except OSError:
            self.seen.pop(name, None)
            return {}
        try:
            found = json.loads(text)
        except (ValueError, RecursionError):
            return state
        self.seen[name] = version, self._checked(found if isinstance(found, dict) else {})
        return self.seen[name][1]

    @staticmethod
    def _checked(found):
        """The fields the office uses, each only if it has the type it should have."""
        def text(value):        # JSON can hold half a character, which no database and no page takes
            return value.encode("utf-8", "replace").decode("utf-8") if isinstance(value, str) else ""

        adopted = found.get("adopted")
        return {**{key: text(found.get(key)) for key in ("board", "tenant", "status", "title", "verify_id", "gate_id")},
                "adopted": [text(card) for card in adopted if text(card)][:500] if isinstance(adopted, list) else []}


class Runs:
    def __init__(self, config):
        self.prefix, self.names, self.files = config.prefix, config.names, RunFiles(config.folder)

    def of_board(self, db, slug, since):
        """The runs on this board that are not finished, or finished after `since`: rows of tasks with their place."""
        if not self.prefix:
            return []
        tenants = db.execute("SELECT DISTINCT tenant FROM tasks WHERE tenant > ? AND tenant < ? AND status != 'archived'",
                             (self.prefix, self.prefix + "\U0010ffff")).fetchall()
        names = self.files.adopting(slug).union(row["tenant"][len(self.prefix):] for row in tenants)
        found = (self._run(db, slug, name, since) for name in sorted(names))
        return [run for run in found if run]

    def _run(self, db, slug, name, since):
        tenant, state = self.prefix + name, self.files.read(name)
        if state and state["board"] not in ("", slug):
            state = {}
        adopted, final = state.get("adopted", []), state.get("verify_id", "")
        rows = db.execute(f"SELECT {COLUMNS}, tenant FROM tasks WHERE tenant = ? OR id IN ({self._marks([final, *adopted])}) "
                          "ORDER BY created_at, rowid", (tenant, final, *adopted)).fetchall()
        if all(row["tenant"] != tenant for row in rows) and (state.get("board"), state.get("tenant")) != (slug, tenant):
            return None             # only adopted cards, and the file can be a copy of that of another run
        rows = [row for row in rows if row["id"] != state.get("gate_id")]
        mine = [row for row in rows if row["tenant"] == tenant or row["id"] in adopted]
        cards = {row["id"]: row for row in mine if row["status"] != "archived"}
        # A card that was done and then archived has no station, but it still says when the run ended.
        counted = [row for row in mine if row["id"] in cards or row["completed_at"]]
        check = next((row for row in counted if row["id"] == final), None)
        passed = check["completed_at"] or 0 if check and check["status"] in CLOSED else 0
        if not cards or passed <= since and self._ends(db, final, passed, counted):
            return None             # like most runs after a while, so save the work on its links
        places = route(tuple(cards), self._links(db, cards))
        if check:
            ahead = self._ahead(places, final) if final in cards else set()
            later = self._reach(db, final, "parent_id", "child_id") - ahead - {final}
            counted = [row for row in counted if row["id"] not in later]
            if later & cards.keys():
                cards = {card: row for card, row in cards.items() if card not in later}
                places = route(tuple(cards), self._links(db, cards))
        if not cards:
            return None
        over = self._ends(db, final, passed, counted)
        if not over and (passed or not final):
            final = self._last(places)              # nobody named the final check, or it is that of an earlier try
        waiting = any(row["id"] == final and row["status"] not in CLOSED for row in rows)   # also a check that nobody adopted
        end = passed if over else None if waiting else self._end(counted)
        if end is not None and end <= since:
            return None
        if not check and state.get("verify_id") and state["status"] != "completed":
            end = None              # nobody can say any more that the run is good
        # The final check is the end of the line, also when somebody forgot to link a card to it.
        order = sorted(places, key=lambda card: card == final)
        deepest = max(depth for depth, _ in places.values())
        returned = dict(db.execute(f"SELECT task_id, count(*) FROM task_events WHERE kind != 'heartbeat' AND "
                                   f"kind = 'changes_requested' AND task_id IN ({self._marks(cards)}) GROUP BY task_id",
                                   tuple(cards)).fetchall())
        status = "finished" if end else state["status"] if state.get("status") in HALTED else "running"
        return {"name": name, "title": self.names.get(name) or state.get("title", "").strip() or name, "status": status,
                "finished": end or 0, "started": min(row["created_at"] or 0 for row in mine),
                "final": final if final in cards else "",
                "stations": [{"row": cards[card], "depth": deepest if card == final else places[card][0], "after": places[card][1],
                              "returned": returned.get(card, 0)} for card in order]}

    @staticmethod
    def _marks(values):
        return ",".join("?" * len(values))

    def _links(self, db, cards):
        """Who waits for whom, also over cards that are not on the line."""
        marks = self._marks(cards)
        rows = db.execute(
            f"WITH RECURSIVE up(parent, child) AS (SELECT parent_id, child_id FROM task_links WHERE child_id IN ({marks}) "
            "UNION SELECT link.parent_id, up.child FROM up JOIN task_links link ON link.child_id = up.parent "
            f"WHERE up.parent NOT IN ({marks})) SELECT parent, child FROM up ORDER BY parent, child",
            (*cards, *cards)).fetchall()
        return tuple((row["parent"], row["child"]) for row in rows if row["parent"] in cards)

    def _ends(self, db, check, passed, rows):
        """Whether a final check that was done at this time ends the run. Cards that came since then are another try, but not
        work that was put in front of the check and is done."""
        if not passed:
            return False
        newer = {row["id"]: row for row in rows if (row["created_at"] or 0) >= passed and row["id"] != check}
        return not newer or (all(row["status"] in CLOSED for row in newer.values())
                             and newer.keys() <= self._reach(db, check, "child_id", "parent_id"))

    @staticmethod
    def _end(rows):
        """When the last card was done, or None while one is open."""
        if any(row["status"] not in CLOSED for row in rows):
            return None
        return max(row["completed_at"] or 0 for row in rows)

    @staticmethod
    def _reach(db, card, start, end):
        """Every card that the links lead to from this one, also over cards that are not on the line."""
        return {row["card"] for row in db.execute(
            f"WITH RECURSIVE found(card) AS (SELECT {end} FROM task_links WHERE {start} = ? UNION "
            f"SELECT link.{end} FROM task_links link JOIN found ON link.{start} = found.card) SELECT card FROM found", (card,))}

    @staticmethod
    def _ahead(places, card):
        found, left = set(), [card]
        while left:
            for parent in places[left.pop()][1]:
                if parent not in found:
                    found.add(parent)
                    left.append(parent)
        return found

    def _last(self, places):
        """The card that all others lead to, or nothing. It is the final check of a run without a state file."""
        waited = {parent for _, direct in places.values() for parent in direct}
        ends = [card for card in places if card not in waited]
        return ends[0] if len(ends) == 1 and len(places) > 1 else ""
