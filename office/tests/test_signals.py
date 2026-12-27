import json
import unittest

from office import signals
from office.demo import dismiss, send_helpers, set_alerts, set_gauges, weather
from office.records import MASK
from office.tests import OfficeCase

NOTHING = {"updated": None, "old": True, "alerts": [], "gauges": []}


class Signals(OfficeCase):
    settings = {"signals": "home/signals.json"}

    def signals(self):
        return self.state()["signals"]

    def write(self, data):
        (self.folder / "home/signals.json").write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())

    def test_alerts_and_gauges_are_passed_on(self):
        now = int(self.clock())
        set_gauges(self.demo, robin=82, wren=15)
        set_alerts(self.demo, "backup")
        self.assertEqual(self.signals(), {
            "updated": now, "old": False,
            "alerts": [{"id": "backup", "kind": "job", "level": "critical", "title": "Nightly copy of the recipes",
                        "detail": "The job failed twice.", "since": now}],
            "gauges": [{"id": "robin", "name": "Robin", "remaining_percent": 82, "reset_at": now + 3 * 86400, "checked_at": now},
                       {"id": "wren", "name": "Wren", "remaining_percent": 15, "reset_at": now + 3 * 86400, "checked_at": now}]})

    def test_a_file_older_than_twenty_minutes_is_called_old(self):
        set_alerts(self.demo, "wren")
        self.clock.now = int(self.clock()) + 1200
        self.assertFalse(self.signals()["old"])
        self.clock.sleep(1)
        self.assertEqual((self.signals()["old"], len(self.signals()["alerts"])), (True, 1))

    def test_a_missing_broken_or_partial_file_says_nothing(self):
        self.assertEqual(self.signals(), NOTHING)
        set_gauges(self.demo)
        set_alerts(self.demo, "backup", "wren")
        good = json.loads((self.folder / "home/signals.json").read_text())
        whole = json.dumps({**good, "alerts": [{**good["alerts"][0], "title": "연"}]}, ensure_ascii=False).encode()
        for cut in range(len(whole)):
            self.write(whole[:cut])
            self.assertEqual(self.signals(), NOTHING, cut)
        alert, gauge = good["alerts"][0], good["gauges"][0]
        for damage in ([], None, 7, {}, {"updated": 1}, {**good, "alerts": {}}, {**good, "gauges": ""}, {**good, "updated": "now"},
                       {**good, "updated": True}, {**good, "alerts": ["x"]}, {**good, "alerts": [{**alert, "level": "odd"}]},
                       {**good, "alerts": [{**alert, "kind": []}]}, {**good, "alerts": [{**alert, "title": None}]},
                       {**good, "alerts": [{**alert, "title": "\ud83d"}]}, {**good, "gauges": [{**gauge, "remaining_percent": None}]},
                       {**good, "gauges": [{**gauge, "remaining_percent": float("nan")}]}, {**good, "gauges": [{**gauge, "checked_at": 10 ** 400}]}):
            self.write(damage)
            self.assertEqual(self.signals(), NOTHING, damage)
        self.write(b"[" * 200_000)
        self.assertEqual(self.signals(), NOTHING)

    def test_keys_and_ids_are_masked_and_percent_stays_in_range(self):
        key, place = "sk-" + "demo" * 6, "9" * 18
        self.demo.signals(alerts=[{"id": "a", "kind": "job", "level": "warning", "title": f"use {key}", "detail": f"in {place}", "since": None}],
                          gauges=[{"id": "b", "name": "Wren", "remaining_percent": 100.4, "reset_at": None, "checked_at": 5}])
        found = self.signals()
        self.assertEqual((found["alerts"][0]["title"], found["alerts"][0]["detail"]), (f"use {MASK}", f"in {MASK}"))
        self.assertEqual((found["gauges"][0]["remaining_percent"], found["gauges"][0]["reset_at"]), (100, None))

    def test_the_running_day_opens_and_closes_alerts(self):
        play, seen = weather(self.demo), []
        for _ in range(5):
            next(play)
            found = signals.read(self.config.signals, self.clock())
            seen.append((len(found["alerts"]), found["gauges"][1]["remaining_percent"]))
        self.assertEqual(seen, [(0, 82), (1, 64), (2, 15), (1, 3), (0, 82)])


class Replay(OfficeCase):
    settings = {"replay": True}

    def test_the_handoffs_of_a_day_with_their_times_and_returns(self):
        card, begin = self.demo.card("shop", "[KITE-1] kite", "maker"), self.clock()
        self.demo.finish_card(self.demo.card("default", "tea", "maker"))
        self.clock.sleep(3600)
        for _ in range(2):
            self.demo.start(card, "maker")
            self.demo.request_review(card, "checker")
            self.clock.sleep(60)
            self.demo.start(card, "checker", reviewing=True)
            self.demo.request_changes(card, "maker")
        state = self.state()
        self.assertEqual([(h["board"], h["kind"], h["from"], h["to"], h["at"] - int(begin), h["returned"]) for h in state["replay"]],
                         [("default", "review_requested", "maker", "checker", 0, 0), ("default", "completed", "checker", "", 0, 0),
                          ("shop", "review_requested", "maker", "checker", 3600, 0), ("shop", "changes_requested", "checker", "maker", 3660, 1),
                          ("shop", "review_requested", "maker", "checker", 3660, 1), ("shop", "changes_requested", "checker", "maker", 3720, 2)])
        self.assertEqual(len(state["handoffs"]), 4)
        self.assertEqual([h["returned"] for h in state["handoffs"]], [0, 1, 1, 2])
        self.clock.sleep(24 * 3600 - 3700)
        self.assertEqual(len(self.state()["replay"]), 4)

    def test_a_busy_board_does_not_push_a_handoff_out(self):
        card = self.demo.card("shop", "kite", "maker")
        self.demo.start(card, "maker")
        event = self.demo.complete(card)
        self.clock.sleep(3600)
        self.demo.on_board("shop", ("WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 30000) INSERT INTO task_events "
                                    "(task_id, kind, created_at) SELECT 'busy', 'heartbeat', ? FROM n", (int(self.clock()),)))
        self.assertEqual([h["event"] for h in self.state()["replay"]], [event])

    def test_at_most_the_newest_fifty_of_all_boards(self):
        events = []
        for number in range(40):
            for slug in ("shop", "default"):
                card = self.demo.card(slug, f"card {number}", "maker")
                self.demo.start(card, "maker")
                events.append((slug, self.demo.complete(card)))
            self.clock.sleep(1)
        self.assertEqual(sorted((h["board"], h["event"]) for h in self.state()["replay"]), sorted(events[-50:]))


class Helpers(OfficeCase):
    def test_helpers_have_what_the_page_needs_and_leave_when_they_end(self):
        card = self.demo.card("shop", "one", "maker")
        self.demo.start(card, "maker")
        self.clock.sleep(5)
        helpers = send_helpers(self.demo, card, ("web_search", "patch"))
        [job] = self.state()["jobs"]
        self.assertEqual(job["helpers"], [{"id": helpers[0][1], "since": self.clock(), "activity": "research"},
                                          {"id": helpers[1][1], "since": self.clock(), "activity": "write"}])
        dismiss(self.demo, helpers[:1])
        self.assertEqual([h["id"] for h in self.state()["jobs"][0]["helpers"]], [helpers[1][1]])
        dismiss(self.demo, helpers[1:])
        self.assertEqual(self.state()["jobs"][0]["helpers"], [])


if __name__ == "__main__":
    unittest.main()
