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
        if not check:               # the run also waits for an open check that nobody adopted
            counted += [row for row in rows if row["id"] == final and row["status"] not in CLOSED]
        if not cards or self._is_past(counted, since):
            return None             # like most runs after a while, so save the work on its links
        history = self._history(db, [row for row in mine if row["id"] in cards or row["id"] == final])
        if check and check["status"] == "archived" and history[final]["reopened"]:
            check = None
        places = route(tuple(cards), self._links(db, cards))
        if final:
            ahead = self._ahead(places, final) if final in cards else self._reach(db, final, "child_id", "parent_id")
            later = self._reach(db, final, "parent_id", "child_id") - ahead - {final}
            counted = [row for row in counted if row["id"] not in later]
            if later & cards.keys():
                cards = {card: row for card, row in cards.items() if card not in later}
                places = route(tuple(cards), self._links(db, cards))
        if not cards or self._is_past(counted, since):
            return None
        end = self._end(counted)
        if not check and state.get("verify_id") and state["status"] != "completed":
            end = None              # nobody can say any more that the run is good
        newer = self._newer(db, check, counted) if check else set()
        if not final or newer:
            final = self._last(places)
        # The cards whose trains ride to the flag when they are done: the final check, also if it is archived now, and the last
        # card of another try. In a run without them it is the card that was done last.
        riders = [check["id"]] if check else []
        if newer or not state.get("verify_id"):
            known = tuple(row["id"] for row in counted if row["id"] in newer or not check)
            last = self._last(route(known, self._links(db, known)))
            riders += [last] if last else []
        if end and not riders:
            riders = [max(cards, key=lambda card: (cards[card]["completed_at"] or 0, history[card]["done"]))]
        # The final check is the end of the line, also when somebody forgot to link a card to it.
        order = sorted(places, key=lambda card: card == final)
        deepest = max(depth for depth, _ in places.values())
        status = "finished" if end else state["status"] if state.get("status") in HALTED else "running"
        return {"name": name, "title": self.names.get(name) or state.get("title", "").strip() or name, "status": status,
                "finished": end or 0, "started": min(row["created_at"] or 0 for row in mine),
                "final": final if final in cards else "", "riders": riders,
                "stations": [{"row": cards[card], "depth": deepest if card == final else places[card][0], "after": places[card][1],
                              "returned": history[card]["returned"], "begun": history[card]["begun"]} for card in order]}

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

    def _history(self, db, rows):
        """card -> how often review returned it, whether a bot has begun it, which event says that it was done, and whether
        somebody opened it again after that. Only the events tell, because Hermes keeps the old times of a card that is opened again."""
        found = {row["task_id"]: row for row in db.execute(
            "SELECT task_id, sum(kind = 'changes_requested') AS returned, max((kind = 'claimed') * id) AS claimed, "
            "max((kind IN ('claimed', 'status')) * id) AS opened, max((kind = 'completed') * id) AS done FROM task_events "
            "WHERE kind != 'heartbeat' AND kind IN ('changes_requested', 'claimed', 'completed', 'status') "
            f"AND task_id IN ({self._marks(rows)}) GROUP BY task_id", [row["id"] for row in rows])}
        none = {"returned": 0, "claimed": 0, "opened": 0, "done": 0}
        events = {row["id"]: (row, found.get(row["id"], none)) for row in rows}
        return {card: {"returned": last["returned"], "begun": bool(row["started_at"]) and last["claimed"] >= last["done"],
                       "done": last["done"], "reopened": 0 < last["done"] < last["opened"]} for card, (row, last) in events.items()}

    def _newer(self, db, check, rows):
        """The cards of another try, which came after this final check was done, or none. Work that was put in front of the check
        does not make another try."""
        done = check["status"] in CLOSED and check["completed_at"]
        newer = {row["id"] for row in rows if done and (row["created_at"] or 0) >= done and row["id"] != check["id"]}
        return newer and newer - self._reach(db, check["id"], "child_id", "parent_id")

    def _is_past(self, rows, since):
        end = self._end(rows)
        return end is not None and end <= since

    @staticmethod
    def _end(rows):
        """When the last card was done, or None while one is open. A card that is open again still has its old time."""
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
