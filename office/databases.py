"""Read-only looks at SQLite files. What a question got from a file is kept until the file changes."""
from __future__ import annotations

import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

SETTLED_SECONDS = 2
STEP_SECONDS = 600


def coarse(moment):
    """An earlier moment that stays the same for ten minutes, for the values of a query. Filter its rows by the exact one."""
    return moment - moment % STEP_SECONDS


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


def version_of(path):
    """Something that is different after every write to this database, or None while nobody can be sure of that.

    A write goes to the -wal file or to the database itself. Two writes in quick succession can leave the same time and
    size, so a file counts only when it has been left alone for a while. Readers see a write only when its writer has
    finished, which takes longer on a busy disk. So the version also changes 4, 8, 16 and so on seconds after a write:
    whatever took long to finish is then seen after twice that time at the latest.
    """
    found = []
    for name in (path, f"{path}-wal"):
        try:
            about = os.stat(name)
        except OSError:
            found.append(None)
            continue
        age = (time.time_ns() - about.st_mtime_ns) // 1_000_000_000
        if age < SETTLED_SECONDS:
            return None
        found.append((about.st_ino, about.st_mtime_ns, about.st_size, age.bit_length()))
    return tuple(found)


class NotKept(Exception):
    """A question asks for more than it did the last time."""


class Rows(list):
    """All rows of one query. They can be read again and again, unlike those of a cursor."""

    def fetchall(self):
        return self

    def fetchone(self):
        return self[0] if self else None


class Answers:
    """What a question gets instead of a connection. Without a database it knows only the rows of an earlier look."""

    def __init__(self, rows, db=None):
        self.rows, self.db = rows, db           # rows: (query, its values) -> Rows

    def execute(self, query, values=()):
        key = query, tuple(values)
        if key not in self.rows:
            if self.db is None:
                raise NotKept
            self.rows[key] = Rows(self.db.execute(query, key[1]))
        return self.rows[key]


class Databases:
    def __init__(self):
        self.kept = {}          # (file, name of the question) -> (version of the file, rows)

    def ask(self, path, name, question):
        """The result of `question(db)`, all of it from one view of the file.

        Only rows are kept. The question itself runs every time, so whatever depends on the clock belongs into its Python
        and not into its queries: a query with the present time in it is a new one at every look. It can run twice in one
        look, so it must not add to anything outside.
        """
        version = version_of(path)
        kept_version, rows = self.kept.get((path, name), (None, None))
        if version and version == kept_version:
            try:
                return question(Answers(rows))
            except NotKept:
                pass
        rows = {}
        with read_only(path) as db:
            result = question(Answers(rows, db))
        if version:
            self.kept[path, name] = version, rows
        return result
