"""Shared set-up: a temporary Hermes look-alike filled by office.demo, and a config that points to it."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from office.config import HERE, load
from office.demo import Demo
from office.records import Records

INSIDE = "\nexport const inside = () => ({ people, moves, flights, bursts, room, tracks, poll, spotOf });\n"


class Clock:
    def __init__(self, now=1_900_000_000.0):
        self.now = now

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class OfficeCase(unittest.TestCase):
    settings = {}

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        self.clock = Clock()
        self.demo = Demo(self.folder / "home", self.clock)
        self.demo.board("shop", "Kite Shop", "#7fc8f8")
        self.demo.board("default", "Cafe")
        self.config = self.configure(**self.settings)
        self.records = Records(self.config, self.clock)

    def configure(self, **settings):
        path = self.folder / "config.json"
        path.write_text(json.dumps({"hermes_home": "home", "profiles": {"lead": "Olive", "maker": "Pip", "checker": "Moss"},
                                    "lead": "lead", **settings}), encoding="utf-8")
        return load(path)

    def state(self):
        return self.records.state()

    def card(self, card_id):
        return next(card for card in self.state()["cards"] if card["id"] == card_id)


@unittest.skipUnless(shutil.which("node"), "needs Node")
class PageCase(OfficeCase):
    """Plays what the demo does to the whole page, see play_office.mjs."""

    def setUp(self):
        super().setUp()
        self.web = self.folder / "web"
        shutil.copytree(HERE / "web", self.web)
        (self.web / "package.json").write_text('{"type": "module"}', encoding="utf-8")
        with open(self.web / "office.js", "a", encoding="utf-8") as page:
            page.write(INSIDE)
        self.storage, self.steps = {}, []

    def work(self, title="[KITE-1] kite", profile="maker"):
        card = self.demo.card("shop", title, profile)
        self.demo.start(card, profile)
        return card

    def send(self, card, taken=True, to="checker"):
        self.demo.request_review(card, to)
        if taken:
            self.demo.start(card, to, reviewing=True)

    def give_back(self, card, taken=True, maker="maker"):
        self.demo.request_changes(card, maker)
        if taken:
            self.demo.start(card, maker)

    def look(self, seconds=30, **step):
        self.clock.sleep(2)
        self.steps.append({"state": self.state(), "seconds": seconds, **step})

    def page(self, width=1200, reduced=False):
        """What one page shows in these steps. The next page has its storage. Nothing wrong may happen on the way."""
        player = subprocess.run(["node", str(Path(__file__).with_name("play_office.mjs")), str(self.web)], capture_output=True, text=True, timeout=120,
                                input=json.dumps({"steps": self.steps, "storage": self.storage, "width": width, "reduced": reduced}))
        self.assertEqual(player.stderr, "")
        result, self.steps = json.loads(player.stdout), []
        self.storage = result["storage"]
        for step in result["shown"]:
            self.assertEqual(step["wrong"], [])
        return result["shown"]
