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
        return {**{key: text(found.get(key)) for key in ("board", "status", "title", "verify_id", "gate_id")},
                "adopted": [text(card) for card in adopted if text(card)][:500] if isinstance(adopted, list) else []}


class Runs:
    def __init__(self, config):
        self.prefix, self.names, self.files = config.prefix, config.names, RunFiles(config.folder)

    def of_board(self, db, slug, since):
        """The runs on this board that are not finished, or finished after `since`: rows of tasks with their place."""
        if not self.prefix:
            return []
        tenants = db.execute("SELECT DISTINCT tenant FROM tasks WHERE tenant > ? AND tenant < ? AND status != 'archived' "
                             "ORDER BY tenant", (self.prefix, self.prefix + "\U0010ffff")).fetchall()
        found = (self._run(db, slug, row["tenant"], since) for row in tenants)
        return [run for run in found if run]

    def _run(self, db, slug, tenant, since):
        name = tenant[len(self.prefix):]
        state = self.files.read(name)
        if state and state["board"] not in ("", slug):
            state = {}
        adopted = state.get("adopted", [])
        rows = db.execute(f"SELECT {COLUMNS} FROM tasks WHERE id != ? AND (tenant = ? OR id IN "
                          f"({self._marks(adopted)})) ORDER BY created_at, rowid",
                          (state.get("gate_id", ""), tenant, *adopted)).fetchall()
        cards = {row["id"]: row for row in rows if row["status"] != "archived"}
        final = state.get("verify_id", "")
        passed = next((row["completed_at"] or 0 for row in rows if row["id"] == final and row["status"] in ("done", "archived")), 0)
        if passed <= since and self._ends(passed, cards):
            return None             # like most runs after a while, so save the work on its links
        places = route(tuple(cards), self._links(db, cards))
        if final in cards or passed:
            later = self._behind(db, final) - {final} - (self._ahead(places, final) if final in cards else set())
            if later & cards.keys():
                cards = {card: row for card, row in cards.items() if card not in later}
                places = route(tuple(cards), self._links(db, cards))
        if not cards:
            return None
        over = self._ends(passed, cards)
        if not over and (passed or not final):
            final = self._last(places)              # nobody named the final check, or it is that of an earlier try
        end = passed if over else self._end(state, cards, final)
        if end is not None and end <= since:
            return None
        # The final check is the end of the line, also when somebody forgot to link a card to it.
        order = sorted(places, key=lambda card: card == final)
        deepest = max(depth for depth, _ in places.values())
        returned = dict(db.execute(f"SELECT task_id, count(*) FROM task_events WHERE kind != 'heartbeat' AND "
                                   f"kind = 'changes_requested' AND task_id IN ({self._marks(cards)}) GROUP BY task_id",
                                   tuple(cards)).fetchall())
        status = "finished" if end else state["status"] if state.get("status") in HALTED else "running"
        return {"name": name, "title": self.names.get(name) or state.get("title", "").strip() or name, "status": status,
                "finished": end or 0, "started": min(row["created_at"] or 0 for row in cards.values()),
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

    @staticmethod
    def _ends(passed, cards):
        """Whether a final check that was done at this time ends the run. Cards that came since then are another try."""
        return passed > 0 and all((row["created_at"] or 0) < passed for row in cards.values())

    @staticmethod
    def _end(state, cards, final):
        """When the run ended with its last card, or None."""
        done = {card: row["completed_at"] or 0 for card, row in cards.items() if row["status"] == "done"}
        if len(done) < len(cards) or (final and final not in cards and state.get("status") != "completed"):
            return None
        return done.get(final) or max(done.values())

    @staticmethod
    def _behind(db, card):
        """Everything that waits for this card, also over cards that are not on the line."""
        return {row["child_id"] for row in db.execute(
            "WITH RECURSIVE later(child_id) AS (SELECT child_id FROM task_links WHERE parent_id = ? UNION "
            "SELECT link.child_id FROM task_links link JOIN later ON link.parent_id = later.child_id) "
            "SELECT child_id FROM later", (card,))}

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
