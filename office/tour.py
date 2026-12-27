"""A guided tour of the office: python3 -m office.demo --tour [--port N] [--language ko]

An invented office with its own server. The scenes of SCENES write the same records as real bots would, one after the
other, and the page shows them like any others. Only this server knows the caption bar and its three buttons.
"""
from __future__ import annotations

import json
import shutil
import signal
import tempfile
import threading
import time
from pathlib import Path
from uuid import uuid4

from .config import HERE, LANGUAGES, load
from .demo import (CAKES, QUESTION, TALK, WINDOW, Demo, close_meeting, dismiss, open_meeting, send_helpers, set_alerts,
                   set_gauges, speak)
from .server import WEB, App, LocalHandler, OfficeServer

FILES = {"/tour.js": ("tour.js", "text/javascript"), "/tour.css": ("tour.css", "text/css"), "/away": ("away.html", "text/html")}
OFFICE_SCRIPT = '<script type="module" src="office.js"></script>'
WISHES = ("pause", "next", "again")
ALIVE_SECONDS = 20          # how often everybody who is at work leaves a sign of life, also during a pause
KITE, BELL = ("kite-shop", "[KITE-21] Fold the box kite flat"), ("default", "Softer bell at the cafe door")
# So short that the whole table fits on a phone.
SAID = {"maker": TALK["maker"], "checker": "I need a number for the brightness.\n\nConclusion: owner decides",
        "artist": "It is dark there today.\n\nConclusion: yes"}


class Story:
    """The invented office of the tour. Each scene yields the seconds until its next record.

    A scene can be played again at any time, so each one first makes sure that it has what it needs.

    The page sees a record up to two seconds after it was written, and then needs up to nine seconds to play a hand-off.
    """

    def __init__(self, demo: Demo):
        self.demo, self.cards, self.window = demo, {}, {}
        self.view, self.turn = "office", 0

    def look(self, view):
        """Where the page goes now: the "office", the "meeting" room, "away" from the page, or the "replay" of what it missed."""
        self.view, self.turn = view, self.turn + 1

    def opening(self):
        demo = self.demo
        demo.board("default", "Paper Moon Cafe", "#f2c14e")
        demo.board("kite-shop", "Kite Shop", "#7fc8f8")
        demo.board("tide-clock", "Tide Clock", "#a8e6a1")
        cakes = list(demo.run("default", "cake-card", CAKES).values())
        for number, card in enumerate(cakes):
            demo.finish_card(card, ago=7200 + 600 * (len(cakes) - number))
        demo.run_file("cake-card", status="completed", title="New cake card")
        demo.card("kite-shop", "[KITE-14] Let customers choose the tail colour", "maker", "ready")
        self.cards["length"] = demo.card("kite-shop", "[KITE-12] Pick the tail length", "maker")
        self.held_by("maker", "kite", KITE)
        self.held_by("checker", "bell", BELL)
        self.new_window()
        set_gauges(demo)
        set_alerts(demo)

    def put_away(self, name):
        """Takes a card of an earlier scene off the wall."""
        card = self.cards.pop(name, None)
        if card in self.demo.sessions:
            self.demo._end_run(card, "stopped", status="archived")
        elif card:
            self.demo.set(card, status="archived")

    def held_by(self, profile, name, about):
        """The card `name` while this bot works on it, a new one if it is somewhere else."""
        card = self.cards.get(name)
        if self.demo.sessions.get(card, ("",))[0] != profile:
            self.put_away(name)
            card = self.cards[name] = self.demo.card(*about, profile)
            self.demo.start(card, profile, reviewing=profile == "checker")
            self.demo.work(card, "read_file" if profile == "checker" else "patch")
        return card

    def send(self, card):
        self.demo.request_review(card, "checker")
        self.demo.start(card, "checker", reviewing=True)
        self.demo.work(card, "read_file")

    def new_window(self):
        """A run with its first card done and the second one in progress."""
        for name in list(self.window):
            self.cards[name] = self.window.pop(name)
            self.put_away(name)
        self.window = self.demo.run("tide-clock", "window-show", WINDOW)
        self.demo.finish_card(self.window["sketch"], maker="artist")
        self.demo.start(self.window["frame"], "artist")
        self.demo.work(self.window["frame"], "write_file")

    # -- the scenes ---------------------------------------------------------------------------------------------

    def wall(self):
        for name in ("reels", "sign"):
            self.put_away(name)
        yield 1
        self.cards["reels"] = self.demo.card("kite-shop", "[KITE-31] Count the reels", "scout")
        self.cards["sign"] = self.demo.card("default", "Paint the shop sign", "writer")
        yield 3
        self.demo.start(self.cards["reels"], "scout")
        self.demo.work(self.cards["reels"], "read_file")
        yield 3

    def review(self):
        card = self.held_by("maker", "kite", KITE)
        yield 0.5
        self.send(card)
        yield 13

    def returned(self):
        card = self.held_by("checker", "kite", KITE)
        yield 0.5
        self.demo.request_changes(card, "maker")
        self.demo.start(card, "maker")
        self.demo.work(card, "patch")
        yield 13

    def done(self):
        card = self.held_by("checker", "bell", BELL)
        yield 0.5
        self.demo.complete(card)
        yield 11

    def helpers(self):
        card = self.held_by("maker", "kite", KITE)
        self.demo.work(card, "delegate_task")
        helpers = send_helpers(self.demo, card, ("web_search", "read_file", "terminal", "patch", "web_search"))
        yield 6
        dismiss(self.demo, helpers)
        self.demo.work(card, "patch")
        yield 4

    def runs(self):
        if self.window["frame"] not in self.demo.sessions:
            self.new_window()
            yield 2
        yield 0.5
        self.demo.complete(self.window["frame"])
        self.demo.start(self.window["moon"], "artist")
        self.demo.work(self.window["moon"], "write_file")
        yield 5
        self.demo.end_session(*self.demo.sessions.pop(self.window["moon"]))
        self.demo.block(self.window["moon"], "[BLOCKED] The little motor is too loud for the window.")
        yield 5

    def question(self):
        self.demo.block(self.cards["length"], QUESTION)
        yield 6
        self.demo.comment(self.cards["length"], "[DECIDED] 1, a shorter tail.")
        self.demo.set(self.cards["length"], status="todo")
        self.demo.event(self.cards["length"], "unblocked")
        yield 3

    def alert(self):
        set_alerts(self.demo, "backup")
        yield 5
        set_alerts(self.demo)
        yield 3

    def gauges(self):
        for left in (15, 3, 82):
            set_gauges(self.demo, wren=left)
            yield 3

    def clothes(self):
        session = f"tour-workshop-{uuid4()}"
        self.demo.chat("lead", "discord", session, place="workshop-channel")
        self.demo.call("lead", session, "patch")
        yield 6
        self.demo.tool("lead", session, "patch")
        self.demo.end_session("lead", session)
        yield 1

    def meeting(self):
        self.put_away("idea")
        self.cards["idea"] = self.demo.card("tide-clock", "Idea: a paper lantern for the dark corner", "scout", "triage")
        meeting = open_meeting(self.demo, self.cards["idea"])
        yield 8
        self.look("meeting")
        yield 2
        for profile in meeting["sessions"]:
            speak(self.demo, meeting, profile, SAID[profile])
            yield 3
        yield 1.5
        close_meeting(self.demo, meeting)
        yield 5
        self.look("office")
        yield 4

    def idle(self):
        yield 12

    def replay(self):
        card = self.held_by("maker", "kite", KITE)
        yield 0.5
        self.look("away")
        yield 2.5
        self.send(card)
        yield 1.5
        self.look("replay")
        yield 15
        self.look("office")


SCENES = ("wall", "review", "returned", "done", "helpers", "runs", "question", "alert", "gauges", "clothes", "meeting",
          "idle", "replay")


class Tour:
    """Plays the scenes from the first visit on, and listens to the buttons."""

    def __init__(self, demo: Demo, names):
        self.id, self.demo, self.names, self.story = uuid4().hex, demo, names, Story(demo)
        self.changed = threading.Condition()
        self.number, self.wish = 0, ""
        self.begun = self.paused = self.ended = self.closed = False

    def status(self):
        with self.changed:
            return {"scene": "end" if self.ended else SCENES[self.number], "number": self.number + 1, "total": len(SCENES),
                    "paused": self.paused, "ended": self.ended, "view": self.story.view, "turn": self.story.turn, "names": self.names}

    def _set(self, **values):
        with self.changed:
            for name, value in values.items():
                setattr(self, name, value)
            self.changed.notify_all()

    def visit(self):
        self._set(begun=True)

    def press(self, wish):
        """`pause` stops the records and lets them go on, `next` leaves the scene, and `again` begins it anew, or the tour after its end."""
        with self.changed:
            if wish == "pause" and not self.ended:
                self._set(paused=not self.paused)
            elif wish == "again" or (wish == "next" and not self.ended):
                self._set(paused=False, wish=wish)

    def close(self):
        self._set(closed=True)

    def play(self):
        with self.changed:
            self.changed.wait_for(lambda: self.begun or self.closed)
        while not self.closed:
            self._play_scene()
            wish = self.wish
            if wish != "again" and self.number == len(SCENES) - 1:
                self._set(ended=True, wish="")
                self._wait(float("inf"))
                self._set(ended=False, wish="", number=0)
            else:
                self._set(wish="", number=self.number + (wish != "again"))

    def _play_scene(self):
        """After a wish the rest of its records is written at once, so that the next scene finds the same office."""
        for seconds in getattr(self.story, SCENES[self.number])():
            if not self.closed:
                self._wait(seconds)

    def _wait(self, seconds):
        """Until the time is over, not counting pauses, or until somebody wants something else."""
        while seconds > 0 and not self.wish and not self.closed:
            self.demo.keep_alive()
            with self.changed:
                paused, start = self.paused, time.monotonic()
                self.changed.wait_for(lambda: self.wish or self.closed or self.paused != paused,
                                      ALIVE_SECONDS if paused else min(seconds, ALIVE_SECONDS))
            if not paused:
                seconds -= time.monotonic() - start


class TourHandler(LocalHandler):
    def get(self, path, query):
        tour = self.server.tour
        if path == "/tour":
            tour.visit()
            return self.reply(200, "application/json", json.dumps(tour.status(), ensure_ascii=False).encode())
        if path in FILES:
            name, kind = FILES[path]
            return self.reply(200, kind, (WEB / name).read_bytes())
        if path == "/":
            tags = f'<meta name="tour" content="{tour.id}">\n<link rel="stylesheet" href="tour.css">\n<script type="module" src="tour.js"></script>\n'
            page = (WEB / "index.html").read_text(encoding="utf-8").replace(OFFICE_SCRIPT, tags + OFFICE_SCRIPT)
            return self.reply(200, "text/html", page.encode())
        super().get(path, query)

    def do_POST(self):
        """The three buttons. They only move the tour, which has no real records."""
        wish = self.path[len("/tour/"):] if self.path.startswith("/tour/") else ""
        if not self.known_host() or wish not in WISHES:
            return self.not_allowed()
        if self.headers.get("Origin") != f"http://{self.headers['Host'].lower()}":
            return self.refuse(403, "foreign button")
        if self.headers.get("Content-Length", "0") != "0" or "Transfer-Encoding" in self.headers:
            return self.refuse(400, "a button has no body")
        self.server.tour.press(wish)
        self.reply(200, "application/json", b"{}")


class TourServer(OfficeServer):
    def __init__(self, app: App, tour: Tour, port):
        self.tour = tour
        super().__init__(app, ("127.0.0.1", port), TourHandler, ("127.0.0.1", "localhost"))


def prepare(folder: Path, language="en"):
    """(tour, app) with the settings of the example file and all data in `folder`."""
    settings = json.loads((HERE / "config.example.json").read_text(encoding="utf-8"))
    path = folder / "config.json"
    path.write_text(json.dumps({**settings, "language": language}), encoding="utf-8")
    config = load(path)
    tour = Tour(Demo(config.hermes_home), config.profiles)
    tour.story.opening()
    return tour, App(config)


def remove(folder: Path):
    """An answer to the page can still be reading there, so that the first try leaves something."""
    for _ in range(10):
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            return
        time.sleep(0.2)


def interrupt(*_):
    raise KeyboardInterrupt


def run(port, language):
    """Until Ctrl-C, or until its terminal is closed."""
    ends = [getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name)]
    for end in ends:
        signal.signal(end, interrupt)
    folder, server, player = Path(tempfile.mkdtemp(prefix="pixel-office-tour-")), None, None
    try:
        tour, app = prepare(folder, language)
        try:
            server = TourServer(app, tour, port)
        except (OSError, OverflowError) as error:
            raise SystemExit(f"Port {port} is not free: {error}") from None
        player = threading.Thread(target=tour.play)
        player.start()
        print(f"Tour: http://127.0.0.1:{server.server_port}\nIt begins when you open the page. Press Ctrl-C to stop and to delete its data.",
              flush=True)
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for end in ends:            # a second Ctrl-C must not stop the cleaning
            signal.signal(end, signal.SIG_IGN)
        if player:
            tour.close()
            player.join()
        if server:
            server.server_close()
        remove(folder)


def add_options(parser):
    parser.add_argument("--tour", action="store_true", help="a guided tour of all features in less than three minutes, with its own server")
    parser.add_argument("--port", type=int, default=8121, help="port of the tour (default: 8121)")
    parser.add_argument("--language", choices=LANGUAGES, default="en", help="language of the tour (default: en)")
