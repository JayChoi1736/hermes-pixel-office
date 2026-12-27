"""Settings: one JSON file, everything optional. Private names and addresses belong there, not in the repository."""
from __future__ import annotations

import json
import re
from dataclasses import MISSING, dataclass, field, fields, replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
LANGUAGES = {path.stem: path for path in sorted((HERE / "lang").glob("*.json"))}
JSON_TYPES = {tuple: list, type(Path()): str}
TYPE_NAMES = {str: "a text", int: "a number", bool: "true or false", list: "a list", dict: "an object"}


class ConfigError(Exception):
    """The settings file cannot be used. The message is meant for the person who wrote it."""


@dataclass(frozen=True)
class Marks:
    """How a card comment starts when it is a question, a hold, a reason for a block, or an answer."""
    question: str = "[QUESTION]"
    hold: str = "[ON HOLD]"
    reason: str = "[BLOCKED]"
    decision: tuple = ("[DECIDED]",)


@dataclass(frozen=True)
class Lan:
    enabled: bool = False
    port: int = 8114
    hosts: tuple = ()


@dataclass(frozen=True)
class Runs:
    """Cards whose tenant starts with `prefix` are one run each. `folder` may have a <name>/state.json for it."""
    prefix: str = ""
    folder: str = ""
    names: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Meetings:
    """How the card comments start that open and close a meeting, how the line with a conclusion starts, the channel with
    the meetings that have no card, and which profile each id in `participants=` is. The first three `conclusions` are green,
    red and yellow on the page."""
    start: str = ""
    result: str = ""
    conclusion: str = ""
    conclusions: tuple = ()
    channel: str = ""
    participants: dict = field(default_factory=dict)


NESTED = (Marks, Lan, Runs, Meetings)


@dataclass(frozen=True)
class Config:
    folder: Path
    title: str = "Hermes Pixel Office"
    language: str = "en"
    port: int = 8113
    hermes_home: Path = Path("~/.hermes")
    boards_dir: Path = Path("~/.hermes/kanban/boards")
    profiles: dict = field(default_factory=dict)
    hidden_profiles: tuple = ()
    lead: str = ""
    projects: dict = field(default_factory=dict)
    jira_base_url: str = ""
    ticket_pattern: str = r"\[([A-Z][A-Z0-9]*-\d+)\]"
    marks: Marks = Marks()
    lan: Lan = Lan()
    runs: Runs = Runs()
    workshop: dict = field(default_factory=dict)
    meetings: Meetings = Meetings()
    signals: str = ""
    replay: bool = False


def _expect(ok, message):
    if not ok:
        raise ConfigError(message)


def _checked(cls, data, where):
    """The known settings of `cls` in `data`, each with the JSON type of its default value."""
    _expect(isinstance(data, dict), f"{where} must be an object")
    kinds = {f.name: type(f.default if f.default is not MISSING else f.default_factory())
             for f in fields(cls) if f.default is not MISSING or f.default_factory is not MISSING}
    values = {}
    for key, value in data.items():
        _expect(key in kinds, f"{where}: unknown setting {key!r}")
        kind = JSON_TYPES.get(kinds[key], kinds[key])
        _expect(kind in NESTED or type(value) is kind, f"{where}: {key} must be {TYPE_NAMES.get(kind)}")
        if kind is list:
            _expect(all(isinstance(item, str) and item for item in value), f"{where}: {key} must be a list of texts")
            value = tuple(value)
        values[key] = value
    return values


def load(path: Path | None) -> Config:
    """Read the settings file. Relative folders count from the file, and `~` works."""
    folder, data = HERE, {}
    if path:
        folder = path.resolve().parent
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise ConfigError(f"cannot read {path}: {error}") from None
    data = _checked(Config, data, "config")
    home = folder / Path(data.pop("hermes_home", "~/.hermes")).expanduser()
    boards = folder / Path(data.pop("boards_dir", home / "kanban" / "boards")).expanduser()
    marks = Marks(**_checked(Marks, data.pop("marks", {}), "marks"))
    lan = Lan(**_checked(Lan, data.pop("lan", {}), "lan"))
    runs = Runs(**_checked(Runs, data.pop("runs", {}), "runs"))
    if runs.folder:
        runs = replace(runs, folder=str(folder / Path(runs.folder).expanduser()))
    meetings = Meetings(**_checked(Meetings, data.pop("meetings", {}), "meetings"))
    if data.get("signals"):
        data["signals"] = str(folder / Path(data["signals"]).expanduser())
    config = Config(folder=folder, hermes_home=home, boards_dir=boards, marks=marks, lan=lan, runs=runs, meetings=meetings, **data)

    _expect(config.language in LANGUAGES, f"language must be one of {', '.join(LANGUAGES)}")
    _expect(0 <= config.port < 65536 and 0 <= lan.port < 65536, "a port must be between 0 and 65535")
    _expect(all(isinstance(name, str) and name for name in config.profiles.values()), "profiles must map profile to name")
    for slug, project in config.projects.items():
        _expect(isinstance(project, dict) and set(project) <= {"name", "color"},
                f'projects: {slug} must look like {{"name": "...", "color": "#a1b2c3"}}')
        _expect(re.fullmatch(r"#[0-9a-fA-F]{6}", str(project.get("color", "#000000"))),
                f"projects: the colour of {slug} must look like #a1b2c3")
    _expect(not config.jira_base_url or re.match(r"https?://[^/]", config.jira_base_url),
            "jira_base_url must start with https:// or http://")
    _expect(marks.question and marks.hold and marks.reason and marks.decision, "marks must not be empty")
    _expect(runs.prefix or runs == Runs(), "runs.prefix must say how the tenant of a run starts")
    _expect(all(isinstance(name, str) and name for name in runs.names.values()), "runs.names must map run to name")
    _expect(all(isinstance(chats, list) and all(isinstance(chat, str) and chat for chat in chats)
                for chats in config.workshop.values()), 'workshop must look like {"profile": ["chat id"]}')
    _expect(bool(meetings.start) == bool(meetings.result), "meetings.start and meetings.result belong together")
    _expect(meetings.start or meetings.channel or meetings == Meetings(), "meetings needs start and result, or channel")
    _expect(all(isinstance(name, str) and name for name in meetings.participants.values()),
            "meetings.participants must map id to profile")
    _expect(all(re.fullmatch(r"[A-Za-z0-9.-]+", host) for host in lan.hosts),
            "lan.hosts entries are host names or IPv4 addresses, without port and without https://")
    _expect(lan.hosts or not lan.enabled, "lan.hosts must name this computer when lan.enabled is true")
    try:
        _expect(re.compile(config.ticket_pattern).groups == 1, "ticket_pattern needs exactly one group")
    except re.error as error:
        raise ConfigError(f"ticket_pattern: {error}") from None
    return config
