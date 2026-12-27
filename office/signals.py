"""Open alerts and quota gauges, from one JSON file that another program writes. README.md describes its format."""
from __future__ import annotations

import json
import math

from .text import clean, cut, id_filter

OLD_SECONDS = 1200              # a file that was not renewed for this long says nothing about now
FILE_BYTES = 1_000_000
TEXT = 20_000
KINDS, LEVELS = ("job", "quota"), ("warning", "critical")

without_ids = id_filter({})


def _text(entry, key, limit=300):
    if not isinstance(entry[key], str):
        raise ValueError(key)
    entry[key].encode()         # half of a surrogate pair could not be sent to the page
    return cut(without_ids(clean(entry[key], TEXT)), limit)


def _number(entry, key, optional=False):
    value = entry[key]
    if value is None and optional:
        return None
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(key)
    return value


def _choice(entry, key, choices):
    if entry[key] not in choices:
        raise ValueError(key)
    return entry[key]


def read(path, now):
    """What the file says, or nothing at all if any part of it is damaged: half a list would look like good news.
    `old` tells that the present state is not known."""
    try:
        with open(path, "rb") as file:
            data = json.loads(file.read(FILE_BYTES))
        updated = _number(data, "updated")
        if not isinstance(data["alerts"], list) or not isinstance(data["gauges"], list):
            raise ValueError("lists")
        alerts = [{"id": _text(entry, "id"), "kind": _choice(entry, "kind", KINDS), "level": _choice(entry, "level", LEVELS),
                   "title": _text(entry, "title"), "detail": _text(entry, "detail", 2000),
                   "since": _number(entry, "since", optional=True)} for entry in data["alerts"]]
        gauges = [{"id": _text(entry, "id"), "name": _text(entry, "name"),
                   "remaining_percent": min(100, max(0, _number(entry, "remaining_percent"))),
                   "reset_at": _number(entry, "reset_at", optional=True), "checked_at": _number(entry, "checked_at")}
                  for entry in data["gauges"]]
    except (OSError, ValueError, TypeError, LookupError, OverflowError, RecursionError):
        return {"updated": None, "old": True, "alerts": [], "gauges": []}
    return {"updated": updated, "old": now - updated > OLD_SECONDS, "alerts": alerts, "gauges": gauges}
