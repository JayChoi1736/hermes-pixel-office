"""Shared set-up: a temporary Hermes look-alike filled by office.demo, and a config that points to it."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from office.config import load
from office.demo import Demo
from office.records import Records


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
