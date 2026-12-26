import json
import shutil
import sqlite3
import subprocess
import unittest
from contextlib import closing
from pathlib import Path

from office.config import ConfigError
from office.demo import fill_runs
from office.records import MASK
from office.runs import route
from office.tests import OfficeCase

PLAN = {"sew": ("Sew", ()), "dye": ("Dye", ("sew",)), "fold": ("Fold", ("sew",)), "fly": ("Fly", ("dye", "fold", "sew")),
        "check": ("Final check", ())}
DAY = 86400


class RunCase(OfficeCase):
    settings = {"runs": {"prefix": "run-", "folder": "home/runs", "names": {"named": "Big kite"}}}

    def lines(self):
        return self.state()["lines"]

    def line(self, name="kite"):
        return next(line for line in self.lines() if line["name"] == name)

    def shown(self, name="kite"):
        """title -> what its station shows, without the "[run]" in front."""
        return {station["title"].split("] ")[-1]: station["state"] for station in self.line(name)["stations"]}

    def state_file(self, text, name="kite"):
        path = self.folder / "home/runs" / name / "state.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


class Members(RunCase):
    def test_a_line_has_every_card_once_in_order_with_direct_links_only(self):
        cards = self.demo.run("shop", "kite", PLAN)
        line = self.line()
        self.assertEqual((line["id"], line["board"], line["status"], line["final"]), ("shop/kite", "shop", "running", cards["check"]))
        names = {card: key for key, card in cards.items()}
        self.assertEqual([(names[s["id"]], s["depth"], [names[card] for card in s["after"]]) for s in line["stations"]],
                         [("sew", 0, []), ("dye", 1, ["sew"]), ("fold", 1, ["sew"]), ("fly", 2, ["dye", "fold"]), ("check", 3, ["fly"])])

    def test_adopted_cards_belong_to_it_and_archived_later_and_gate_cards_do_not(self):
        cards = self.demo.run("shop", "kite", PLAN)
        adopted = self.demo.card("shop", "Adopted", "maker", tenant="other")
        gate = self.demo.card("shop", "Gate", "maker", "blocked", tenant="run-kite")
        gone = self.demo.card("shop", "Gone", "maker", "archived", tenant="run-kite")
        later, latest = (self.demo.card("shop", title, "maker", tenant="run-kite") for title in ("Later", "Latest"))
        for parent, child in ((adopted, "check"), (gate, "fly"), (gate, "check")):
            self.demo.link(parent, cards[child])
        self.demo.link(cards["check"], gone)        # what waits for the final check over an archived card waits for it too
        self.demo.link(gone, later)
        self.demo.link(later, latest)
        self.demo.run_file("kite", adopted=[adopted.split("/")[1], gone.split("/")[1], "t_00009999"], gate_id=gate.split("/")[1])
        self.assertEqual(list(self.shown()), ["Sew", "Adopted", "Dye", "Fold", "Fly", "Final check"])

    def test_without_a_file_the_card_that_all_others_lead_to_is_the_final_check(self):
        cards = self.demo.run("shop", "kite", PLAN)
        shutil.rmtree(self.folder / "home/runs")
        self.assertEqual((self.line()["final"], self.line()["title"], len(self.line()["stations"])), (cards["check"], "kite", 5))
        self.demo.card("shop", "Loose", "maker", tenant="run-kite")
        self.assertEqual(self.line()["final"], "")

    def test_cards_without_links_and_cards_in_a_circle(self):
        for name in "ab":
            self.demo.card("shop", name, "maker", tenant="run-loose")
        self.assertEqual([(s["depth"], s["after"]) for s in self.line("loose")["stations"]], [(0, []), (0, [])])
        cards = self.demo.run("shop", "kite", PLAN)
        self.demo.link(cards["fly"], cards["sew"])
        self.demo.link(cards["check"], cards["dye"])
        self.demo.link(cards["dye"], cards["dye"])
        self.assertEqual(list(self.shown()), ["Sew", "Dye", "Fold", "Fly", "Final check"])

    def test_a_circle_through_the_final_check_leaves_nothing_behind_it(self):
        cards = self.demo.run("shop", "kite", PLAN)
        fix = self.demo.card("shop", "Fix", "maker", tenant="run-kite")
        self.demo.link(cards["check"], fix)
        self.demo.link(fix, cards["check"])
        stations = self.line()["stations"]
        for number, station in enumerate(stations):
            self.assertLessEqual(set(station["after"]), {before["id"] for before in stations[:number]})
        self.assertEqual(stations[-1]["id"], cards["check"])

    def test_a_card_that_is_not_shown_still_holds_back_what_waits_for_it(self):
        cards = [self.demo.card("shop", title, "maker", tenant="run-kite") for title in ("Sew", "Gate", "Dye")]
        self.demo.link(cards[0], cards[1])
        self.demo.link(cards[1], cards[2])
        self.demo.run_file("kite", gate_id=cards[1].split("/")[1])
        self.assertEqual([(s["title"], s["depth"], s["after"]) for s in self.line()["stations"]],
                         [("Sew", 0, []), ("Dye", 1, [cards[0]])])

    def test_a_circle_is_opened_at_its_oldest_card(self):
        self.assertEqual(route(("a", "b", "c"), (("a", "b"), ("b", "c"), ("c", "a"))), {"a": (0, ()), "b": (1, ("a",)), "c": (2, ("b",))})

    def test_a_new_run_appears_and_the_order_stays(self):
        self.demo.run("shop", "first", PLAN)
        self.demo.run_file("first", status="stopped")
        self.clock.sleep(10)
        self.demo.run("default", "second", PLAN)
        self.assertEqual([line["id"] for line in self.lines()], ["default/second", "shop/first"])
        self.clock.sleep(10)
        self.demo.run("shop", "named", PLAN)
        self.assertEqual([line["title"] for line in self.lines()], ["second", "Big kite", "first"])


class Stations(RunCase):
    def test_what_a_station_shows_and_where_a_train_is(self):
        cards = self.demo.run("shop", "kite", PLAN)

        def sew():
            station = self.line()["stations"][0]
            return station["state"], station["train"], station["returned"], station["who"]

        self.assertEqual(sew(), ("waiting", False, 0, "Pip"))
        self.demo.start(cards["sew"], "maker")
        self.assertEqual(sew(), ("development", True, 0, "Pip"))
        self.demo.request_review(cards["sew"], "checker")
        self.assertEqual(sew(), ("review", True, 0, "Moss"))
        self.demo.start(cards["sew"], "checker", reviewing=True)
        self.demo.request_changes(cards["sew"], "maker")
        self.assertEqual(sew(), ("development", True, 1, "Pip"))        # waits for its bot, but it is under way
        self.demo.start(cards["sew"], "maker")
        self.demo.complete(cards["sew"])
        self.assertEqual(sew(), ("done", False, 1, "Pip"))

    def test_a_question_a_hold_and_a_block(self):
        cards = self.demo.run("shop", "kite", PLAN)
        self.demo.start(cards["sew"], "maker")
        self.demo.block(cards["sew"], "[QUESTION] Which thread?")
        self.demo.block(cards["dye"], "[BLOCKED] no dye")
        self.demo.set(cards["fold"], status="triage")             # an idea, and nobody has begun it
        self.assertEqual(self.shown(), {"Sew": "question", "Dye": "blocked", "Fold": "waiting", "Fly": "waiting", "Final check": "waiting"})
        self.assertEqual([s["train"] for s in self.line()["stations"]], [True, False, False, False, False])
        self.clock.sleep(1)
        self.demo.comment(cards["sew"], "[ON HOLD] next week")
        self.assertEqual(self.shown()["Sew"], "blocked")
        self.demo.set(cards["sew"], status="triage")              # Hermes moves a card there that is blocked again and again
        self.assertEqual((self.shown()["Sew"], self.line()["stations"][0]["train"]), ("blocked", True))

    def test_a_card_that_was_begun_and_parked_keeps_its_train(self):
        cards = self.demo.run("shop", "kite", PLAN)
        self.demo.start(cards["sew"], "maker")
        for status in ("scheduled", "todo", "ready"):
            self.demo.set(cards["sew"], status=status)
            self.assertEqual((self.shown()["Sew"], self.line()["stations"][0]["train"]), ("development", True), status)

    def test_the_records_of_a_hand_off_appear_at_once(self):
        cards, seen = self.demo.run("shop", "kite", PLAN), []
        self.demo.start(cards["sew"], "maker")
        event = self.demo.event
        self.demo.event = lambda *values, **more: seen.append(self.shown()["Sew"]) or event(*values, **more)
        self.demo.complete(cards["sew"])
        self.assertEqual((seen, self.shown()["Sew"]), (["development"], "done"))

    def test_an_old_card_of_a_run_is_still_a_station(self):
        cards = self.demo.run("shop", "kite", PLAN)
        self.demo.finish_card(cards["sew"], returned=2, ago=5 * 86400)
        self.assertNotIn("[kite] Sew", [card["title"] for card in self.state()["cards"]])
        self.assertEqual([(s["state"], s["returned"], s["stage"]) for s in self.line()["stations"][:2]], [("done", 2, "done"), ("waiting", 0, "waiting")])


class Files(RunCase):
    def test_a_stalled_run_and_its_title(self):
        self.demo.run("shop", "kite", PLAN)
        self.demo.run("shop", "named", PLAN)
        for status, shown in (("stalled", "stalled"), ("stopped", "stopped"), ("running", "running"), ("something new", "running")):
            self.demo.run_file("kite", status=status, title="Kite with sk-" + "demo" * 6)
            self.assertEqual((self.line()["status"], self.line()["title"]), (shown, f"Kite with {MASK}"))
        self.demo.run_file("named", title="not used")
        self.assertEqual(self.line("named")["title"], "Big kite")
        self.demo.run_file("kite", title="  ")
        self.assertEqual(self.line()["title"], "kite")

    def test_a_missing_half_written_or_wrong_file_breaks_nothing(self):
        self.demo.run("shop", "kite", PLAN)
        adopted = self.demo.card("shop", "Adopted", "maker").split("/")[1]
        self.demo.run_file("kite", adopted=[adopted], status="stalled")
        whole = (self.folder / "home/runs/kite/state.json").read_text()
        self.assertEqual((len(self.shown()), self.line()["status"]), (6, "stalled"))
        path = self.folder / "home/runs/kite/state.json"
        for broken in (whole[:-30].encode(), whole[:-30].encode() + "\ud55c".encode()[:2],
                       whole.replace("stalled", "\u00e9").encode("latin-1")):
            path.write_bytes(broken)
            self.assertEqual((len(self.shown()), self.line()["status"]), (6, "stalled"))    # as before, until it is complete
        self.state_file('{"title": "\\ud83d", "adopted": ["\\ud83d"], "gate_id": "\\ud83d", "verify_id": "\\ud83d"}')
        self.assertEqual((len(self.shown()), self.line()["title"]), (5, "?"))
        json.dumps(self.state(), ensure_ascii=False).encode()
        for text in ("[]", "null", "7", '{"adopted": {"a": 1}, "status": [], "verify_id": 5, "completed_at": "soon", "board": null}',
                     '{"adopted": [1, null, ["x"]], "completed_at": true, "status": "stalled ", "gate_id": {}}'):
            self.state_file(text)
            self.assertEqual(len(self.state()["lines"]) and len(self.shown()), 5, text)
        (self.folder / "home/runs/kite/state.json").unlink()
        self.assertEqual((len(self.shown()), self.line()["status"]), (5, "running"))
        self.state_file("{")
        self.assertEqual(len(self.shown()), 5)

    def test_a_file_about_another_board_or_outside_the_folder_is_not_used(self):
        self.demo.run("shop", "kite", PLAN)
        other = self.demo.card("shop", "Not adopted", "maker")
        self.demo.run_file("kite", board="default", status="stalled", adopted=[other.split("/")[1]])
        self.assertEqual((self.line()["status"], len(self.shown())), ("running", 5))
        self.demo.card("shop", "Sly", "maker", tenant="run-../kite")
        self.state_file(json.dumps({"status": "stalled"}), "../kite")
        self.assertEqual(self.line("../kite")["status"], "running")

    def test_a_final_check_that_nobody_adopted(self):
        check = self.demo.card("shop", "Check from another team", "checker", tenant="other")
        self.clock.sleep(60)
        began, cards = int(self.clock()), self.demo.run("shop", "kite", PLAN)
        self.demo.link(check, self.demo.card("shop", "Later", "maker", tenant="run-kite"))
        self.demo.run_file("kite", verify_id=check.split("/")[1])
        self.demo.start(cards["check"], "checker", reviewing=True)
        self.clock.sleep(60)
        self.demo.finish_card(check)
        self.assertEqual((self.line()["status"], self.shown()["Final check"]), ("running", "review"))      # the wrong card is done
        self.demo.set(check, status="review")
        for card in cards.values():
            self.demo.finish_card(card)
        for status, pause in (("running", 0), ("completed", 0), ("running", 3 * DAY)):
            self.demo.run_file("kite", status=status)
            self.clock.sleep(pause)
            line = self.line()
            self.assertEqual((line["status"], line["final"], line["started"], len(line["stations"])), ("running", "", began, 5))
        self.demo.set(check, status="done", completed_at=int(self.clock()))
        self.assertEqual(self.lines(), [])

    def test_a_final_check_that_is_lost(self):
        cards = self.demo.run("shop", "kite", PLAN)
        self.demo.link(cards["check"], self.demo.card("shop", "Later", "maker", "done", tenant="run-kite", completed_at=int(self.clock())))
        for key in ("sew", "dye", "fold", "fly"):
            self.demo.finish_card(cards[key])
        self.assertEqual(len(self.shown()), 5)
        self.demo.set(cards["check"], status="archived")
        for check, stations in ((cards["check"].split("/")[1], {"Sew", "Dye", "Fold", "Fly"}), ("t_0000dead", {"Sew", "Dye", "Fold", "Fly", "Later"})):
            for status, shown in (("running", "running"), ("completed", "finished")):
                self.demo.run_file("kite", verify_id=check, status=status)
                self.assertEqual((self.line()["status"], self.shown().keys()), (shown, stations), (check, status))

    def test_a_final_check_in_a_circle_that_is_lost(self):
        cards = self.demo.run("shop", "kite", PLAN)
        self.demo.link(cards["check"], cards["sew"])
        self.demo.set(cards["check"], status="archived")
        self.assertEqual(list(self.shown()), ["Sew", "Dye", "Fold", "Fly"])


class Ends(RunCase):
    """The cards decide when a run ends. What its file says about the end can be left over from an earlier try."""

    def setUp(self):
        super().setUp()
        self.cards = self.demo.run("shop", "kite", PLAN)
        self.clock.sleep(60)

    def finish(self, *keys, ago=0):
        for key in keys:
            self.demo.finish_card(self.cards[key], ago=ago)

    def file_says_it_ended(self, ago, **state):
        self.demo.run_file("kite", status="completed", completed_at=int(self.clock()) - ago, **state)

    def end(self):
        """(status, seconds since the end) of the line, or None if it is not shown."""
        for line in self.lines():
            if line["name"] == "kite":
                return line["status"], self.clock() - line["finished"] if line["finished"] else None

    def assert_ends_now_and_stays_for_a_day(self):
        self.assertEqual(self.end(), ("finished", 0))
        self.clock.sleep(DAY - 1)
        self.assertEqual(self.end(), ("finished", DAY - 1))
        self.clock.sleep(1)
        self.assertIsNone(self.end())

    def test_an_old_end_in_the_file_hides_no_run(self):
        self.finish("sew", "dye", "fold", "fly")
        self.demo.start(self.cards["check"], "checker", reviewing=True)
        for ago in (3 * DAY, DAY, 0, -DAY):
            self.file_says_it_ended(ago)
            self.assertEqual((self.end(), self.shown()["Final check"]), (("running", None), "review"), ago)
        self.file_says_it_ended(3 * DAY)
        self.demo.complete(self.cards["check"])
        self.assert_ends_now_and_stays_for_a_day()

    def test_a_new_end_in_the_file_brings_no_old_run_back(self):
        self.finish(*PLAN, ago=DAY - 1)
        for ago in (3 * DAY, DAY, 0, -DAY):
            self.file_says_it_ended(ago)
            self.assertEqual(self.end(), ("finished", DAY - 1), ago)
        self.clock.sleep(1)
        for ago in (3 * DAY, DAY, 0, -DAY):
            self.file_says_it_ended(ago)
            self.assertIsNone(self.end(), ago)

    def test_a_file_that_names_the_final_check_of_an_earlier_try_ends_nothing(self):
        for check in (self.demo.card("shop", "Old check", "checker", "archived", tenant="run-kite", completed_at=int(self.clock()) - 3 * DAY),
                      self.demo.card("shop", "Check of another team", "checker", "done", completed_at=int(self.clock()) - 3 * DAY), "shop/t_0000dead"):
            self.file_says_it_ended(3 * DAY, verify_id=check.split("/")[1])
            self.assertEqual(self.end(), ("running", None), check)
        self.finish("sew", "dye", "fold", "fly")
        self.demo.start(self.cards["check"], "checker", reviewing=True)
        self.assertEqual(self.end(), ("running", None))
        self.demo.complete(self.cards["check"])
        self.assert_ends_now_and_stays_for_a_day()

    def test_a_run_without_one_last_card_ends_with_all_its_cards(self):
        loose = self.demo.card("shop", "Loose", "maker", tenant="run-kite")
        self.finish(*PLAN, ago=2 * DAY)
        self.demo.start(loose, "maker")
        self.file_says_it_ended(3 * DAY, verify_id=None)
        self.assertEqual(self.end(), ("running", None))
        self.demo.complete(loose)
        self.assert_ends_now_and_stays_for_a_day()

    def test_the_cards_of_a_second_try_are_shown_although_the_file_is_that_of_the_first(self):
        for archived, pause in ((True, 0), (True, 60), (False, 0), (False, 60)):
            with self.subTest(archived=archived, pause=pause):
                for card in self.cards.values():
                    self.demo.set(card, status="archived")
                first = self.cards = self.demo.run("shop", "kite", PLAN)
                self.clock.sleep(60)
                self.finish(*PLAN)
                self.file_says_it_ended(0)
                self.assertEqual(self.end(), ("finished", 0))
                self.clock.sleep(pause)
                self.cards = {key: self.demo.card("shop", key, "maker", tenant="run-kite") for key in ("cut", "test")}
                self.demo.link(self.cards["cut"], self.cards["test"])
                for card in first.values() if archived else ():
                    self.demo.set(card, status="archived")
                self.assertEqual(self.end(), ("running", None))
                self.clock.sleep(3 * DAY)
                self.demo.start(self.cards["cut"], "maker")
                self.assertEqual((self.end(), self.shown()["cut"]), (("running", None), "development"))
                self.assertEqual(self.line()["final"], self.cards["test"] if archived else "")
                self.demo.complete(self.cards["cut"])
                self.assertEqual(self.end(), ("running", None))
                self.finish("test")
                self.assert_ends_now_and_stays_for_a_day()

    def test_work_that_is_added_before_a_final_check_that_is_done_opens_the_run_again(self):
        self.demo.finish_card(self.demo.card("shop", "Loose", "maker", tenant="run-kite"))
        self.clock.sleep(60)
        self.finish(*PLAN)
        self.clock.sleep(3 * DAY)
        self.assertIsNone(self.end())
        fix = self.demo.card("shop", "Fix", "maker", tenant="run-kite")
        self.demo.link(fix, self.cards["check"])
        self.demo.start(fix, "maker")
        self.assertEqual((self.end(), self.shown()["Fix"]), (("running", None), "development"))
        self.assertEqual(self.line()["final"], self.cards["check"])
        self.demo.complete(fix)
        self.assertEqual(self.end(), ("finished", 0))
        self.demo.set(fix, status="archived")
        self.assert_ends_now_and_stays_for_a_day()

    def test_a_run_that_ended_does_not_come_back_when_its_cards_are_archived(self):
        later = self.demo.card("shop", "Later", "maker", tenant="run-kite")
        self.demo.link(self.cards["check"], later)
        self.finish(*PLAN)
        self.assertEqual((self.end(), list(self.shown())), (("finished", 0), ["Sew", "Dye", "Fold", "Fly", "Final check"]))
        self.demo.set(self.cards["check"], status="archived")
        for status in ("running", "stalled", "stopped", "completed"):
            self.demo.run_file("kite", status=status)
            self.assertEqual((self.end(), list(self.shown())), (("finished", 0), ["Sew", "Dye", "Fold", "Fly"]), status)
        self.clock.sleep(DAY)
        self.demo.link(self.cards["check"], self.demo.card("shop", "Later still", "maker", tenant="run-kite"))
        for card in self.cards.values():
            for status in ("running", "stalled", "stopped", "completed"):
                self.demo.run_file("kite", status=status)
                self.assertIsNone(self.end(), status)
            self.demo.set(card, status="archived")
        self.assertIsNone(self.end())


class Archived(RunCase):
    """Archiving a card takes its station off the line, and nothing else."""

    def setUp(self):
        super().setUp()
        self.own = self.demo.card("shop", "Sew", "maker", tenant="run-kite")
        self.clock.sleep(60)
        self.adopted = self.demo.card("shop", "Check", "checker", tenant="other")
        self.demo.run_file("kite", adopted=[self.adopted.split("/")[1]])
        self.clock.sleep(60)

    def final_check(self, card):
        self.demo.run_file("kite", verify_id=card.split("/")[1])

    def names(self):
        return [line["name"] for line in self.lines()]

    def assert_only_stations_go(self, status, finished):
        """Archives the cards that are done, one by one and then all of them. At least one card is still there."""
        line = self.line()
        self.assertEqual((line["status"], line["finished"]), (status, finished))
        began = line["started"]
        stations = [station["id"] for station in line["stations"]]
        done = [station["id"] for station in line["stations"] if station["state"] == "done"]
        for gone in [[card] for card in done] + [done[-(len(stations) - 1):]]:
            for card in gone:
                self.demo.set(card, status="archived")
            line = self.line()
            self.assertEqual((line["status"], line["finished"], line["started"], {station["id"] for station in line["stations"]}),
                             (status, finished, began, set(stations) - set(gone)))
            for card in gone:
                self.demo.set(card, status="done")

    def test_a_run_is_shown_as_long_as_an_adopted_card_is_left(self):
        self.demo.link(self.own, self.adopted)
        self.final_check(self.adopted)
        self.demo.finish_card(self.own)
        self.demo.start(self.adopted, "checker", reviewing=True)
        for status, shown in (("archived", {"Check": "review"}), ("done", {"Sew": "done", "Check": "review"})) * 2:
            self.demo.set(self.own, status=status)
            self.assertEqual((self.shown(), self.line()["status"], self.line()["final"]), (shown, "running", self.adopted))
            self.assertEqual([station["id"] for station in self.line()["stations"] if station["train"]], [self.adopted])
        self.demo.set(self.own, status="archived")
        self.demo.complete(self.adopted)
        self.assertEqual((self.shown(), self.line()["status"]), ({"Check": "done"}, "finished"))
        self.clock.sleep(DAY - 1)
        self.assertEqual(self.names(), ["kite"])
        self.clock.sleep(1)
        self.assertEqual(self.names(), [])

    def test_a_run_without_any_card_is_not_shown(self):
        self.final_check(self.adopted)
        self.demo.start(self.adopted, "checker", reviewing=True)
        self.demo.set(self.own, status="archived")
        self.assertEqual(self.names(), ["kite"])
        self.demo.set(self.adopted, status="archived")
        for status in ("running", "stalled", "stopped", "completed"):
            self.demo.run_file("kite", status=status)
            self.assertEqual(self.names(), [], status)

    def test_a_run_whose_own_cards_are_deleted_is_found_by_its_file(self):
        self.demo.run("shop", "other", PLAN)
        self.demo.start(self.adopted, "checker", reviewing=True)
        self.demo.on_board("shop", ("DELETE FROM tasks WHERE tenant = 'run-kite'", ()))
        self.demo.run_file("copy of kite", board="shop", tenant="run-kite", adopted=[self.adopted.split("/")[1]])
        self.demo.run_file("kite2", board="shop", tenant="run-kite", adopted=[self.adopted.split("/")[1]])
        for board, tenant, names in (("shop", "", ["other"]), ("", "run-kite", ["other"]), ("default", "run-kite", ["other"]),
                                     ("shop", "run-kite", ["kite", "other"])):
            self.demo.run_file("kite", board=board, tenant=tenant)
            self.assertEqual(sorted(self.names()), names, (board, tenant))
        self.assertEqual(self.shown(), {"Check": "review"})

    def test_a_run_with_only_a_gate_card_of_its_own(self):
        self.final_check(self.adopted)
        self.demo.set(self.own, status="blocked")
        self.demo.run_file("kite", gate_id=self.own.split("/")[1])
        for status in ("blocked", "archived"):
            self.demo.set(self.own, status=status)
            self.assertEqual(self.shown(), {"Check": "waiting"}, status)

    def test_a_line_keeps_its_place(self):
        for name in ("second", "third", "fourth"):
            self.clock.sleep(10)
            self.demo.run("shop", name, PLAN)
        self.demo.finish_card(self.own)
        self.demo.finish_card(self.adopted)
        self.clock.sleep(10)
        check = self.demo.card("shop", "Check from another team", "checker", "review", tenant="other")
        self.demo.run_file("kite", adopted=[self.adopted.split("/")[1], check.split("/")[1]], verify_id=check.split("/")[1])
        self.assertEqual(self.names(), ["kite", "second", "third", "fourth"])
        for card in (self.own, self.adopted):
            self.demo.set(card, status="archived")
            self.assertEqual(self.names(), ["kite", "second", "third", "fourth"])
        self.assertEqual(self.shown(), {"Check from another team": "review"})

    def test_a_card_that_was_given_up_opens_no_run_again(self):
        self.final_check(self.own)
        for card in (self.adopted, self.own):
            self.demo.finish_card(card)
        for status, shown in (("todo", "running"), ("archived", "finished")):
            mistake = self.demo.card("shop", "Mistake", "maker", status, tenant="run-kite")
            self.assertEqual(self.line()["status"], shown)
            self.demo.set(mistake, status="archived")
            self.assertEqual((self.line()["status"], self.line()["finished"]), ("finished", int(self.clock())))

    def test_an_adopted_card_that_is_newer_than_the_end_opens_the_run_again(self):
        self.final_check(self.own)
        for card in (self.adopted, self.own):
            self.demo.finish_card(card)
        self.assertEqual(self.line()["status"], "finished")
        fix = self.demo.card("shop", "Fix", "maker", tenant="other")
        self.demo.run_file("kite", adopted=[self.adopted.split("/")[1], fix.split("/")[1]])
        self.assertEqual((self.line()["status"], self.shown()), ("running", {"Sew": "done", "Check": "done", "Fix": "waiting"}))

    def test_a_review_that_is_open_in_a_second_try(self):
        for pause in (7200, 3 * DAY):
            with self.subTest(pause=pause):
                check = self.demo.card("shop", "Check of the first try", "checker", tenant="run-kite")
                self.final_check(check)
                self.clock.sleep(60)
                self.demo.finish_card(check)
                self.demo.set(check, status="archived")
                self.clock.sleep(pause)
                self.demo.finish_card(self.demo.card("shop", "Sew again", "maker", tenant="run-kite"))
                self.demo.finish_card(self.own)
                self.demo.start(self.adopted, "checker", reviewing=True)
                self.assert_only_stations_go("running", 0)

    def test_the_end_of_a_run_without_a_final_check_in_its_file(self):
        self.demo.link(self.own, self.adopted)
        for card in (self.own, self.adopted):
            self.demo.finish_card(card, ago=2 * DAY)
        self.assertEqual(self.names(), [])
        fix = self.demo.card("shop", "Fix", "maker", tenant="run-kite")
        self.demo.link(fix, self.adopted)
        self.demo.finish_card(fix)
        self.assert_only_stations_go("finished", int(self.clock()))

    def test_a_line_without_an_open_card_is_gone_after_a_day(self):
        self.final_check("shop/t_0000dead")
        self.demo.set(self.own, status="archived")
        self.demo.finish_card(self.adopted)
        for pause, names in ((0, ["kite"]), (DAY - 1, ["kite"]), (1, [])):
            self.clock.sleep(pause)
            for status in ("running", "stalled", "stopped"):
                self.demo.run_file("kite", status=status)
                self.assertEqual(self.names(), names, (pause, status))
                if names:
                    self.assertEqual((self.line()["status"], self.line()["finished"]), (status, 0))


class Reopened(RunCase):
    """Cards that were done and are open again. Their old times stay in the records."""

    def setUp(self):
        super().setUp()
        self.cards = {}
        for name in ("near", "far", "near-control", "far-control"):
            work = self.demo.card("shop", "Sew", "maker", tenant=f"run-{name}")
            check = self.demo.card("shop", "Check", "checker", tenant=f"run-{name}")
            self.demo.run_file(name, verify_id=check.split("/")[1])
            self.cards[name] = work, check
        self.clock.sleep(5 * DAY)
        for name, (work, check) in self.cards.items():
            ago = 3600 if name.startswith("near") else 25 * 3600
            self.demo.finish_card(work, ago=ago + 600)
            self.demo.finish_card(check, ago=ago)

    def reopen(self, card):
        """What Hermes writes when somebody puts a card back: what waited for it is taken back too."""
        self.demo.event(card, "status", status="ready")
        self.demo.set(card, status="ready")

    def seen(self):
        """name -> (status, cards that are done, titles of the cards with a train)."""
        return {line["name"]: (line["status"], sum(station["state"] == "done" for station in line["stations"]),
                               [station["title"] for station in line["stations"] if station["train"]]) for line in self.lines()}

    def test_a_run_is_open_while_a_card_is_open_again(self):
        done = {"near": ("finished", 2, []), "near-control": ("finished", 2, [])}
        self.assertEqual(self.seen(), done)
        for name in ("near", "far"):
            self.reopen(self.cards[name][0])
        waits = {"near": ("running", 1, []), "far": ("running", 1, []), "near-control": done["near-control"]}
        self.assertEqual(self.seen(), waits)
        for name in ("near", "far"):
            self.demo.start(self.cards[name][0], "maker")
        works = {**waits, "near": ("running", 1, ["Sew"]), "far": ("running", 1, ["Sew"])}
        for status, shown in (("completed", "running"), ("stalled", "stalled"), ("running", "running")):
            for name in ("near", "far"):
                self.demo.run_file(name, status=status, completed_at=int(self.clock()) - 3 * DAY)
            self.assertEqual(self.seen(), {**works, **{name: (shown, 1, ["Sew"]) for name in ("near", "far")}})
        self.assertEqual((self.line("far")["final"], self.shown("far")), (self.cards["far"][1], {"Sew": "development", "Check": "done"}))
        for name in ("near", "far"):
            self.demo.complete(self.cards[name][0])
        self.assertEqual(self.seen(), {**done, "far": done["near"]})
        self.assertEqual([self.line(name)["finished"] for name in ("near", "far")], [int(self.clock())] * 2)
        self.clock.sleep(DAY - 1)
        self.assertEqual(self.seen(), {"near": done["near"], "far": done["near"]})
        self.clock.sleep(1)
        self.assertEqual(self.seen(), {})

    def test_an_adopted_card_that_is_open_again(self):
        for name in ("near", "far"):
            work, _ = self.cards[name]
            self.demo.set(work, tenant="other")
            self.demo.run_file(name, adopted=[work.split("/")[1]])
            self.reopen(work)
            self.demo.start(work, "maker")
            self.assertEqual(self.seen()[name], ("running", 1, ["Sew"]))

    def test_work_that_is_open_again_and_then_archived(self):
        for name in ("near", "far"):
            self.reopen(self.cards[name][0])
            self.demo.set(self.cards[name][0], status="archived")
        self.assertEqual(self.seen(), {"near": ("finished", 1, []), "near-control": ("finished", 2, [])})
        self.assertEqual(self.line("near")["finished"], self.clock() - 3600)

    def test_a_final_check_that_is_open_again_has_not_passed(self):
        for _, check in self.cards.values():
            self.demo.link(check, self.demo.card("shop", "Later", "maker", tenant=self.demo.get(check, "tenant")))
        for begin, train in ((lambda card: self.reopen(card), []), (lambda card: self.demo.start(card, "checker", reviewing=True), ["Check"])):
            for name in ("near", "far"):
                work, check = self.cards[name]
                begin(check)
                self.assertEqual(self.seen()[name], ("running", 1, train))
                self.demo.set(check, status="archived")
                self.demo.set(work, completed_at=int(self.clock()))
                self.assertEqual((self.seen()[name], self.line(name)["final"]), (("running", 1, []), ""))
                self.demo.set(check, status="ready")
                self.demo.start(check, "checker", reviewing=True)
                self.demo.complete(check)
                self.demo.set(check, status="archived")
                self.assertEqual(self.seen()[name], ("finished", 1, []))
                self.demo.set(check, status="done")
        self.demo.set(check, status="archived")
        self.demo.on_board("shop", ("DELETE FROM task_events WHERE kind = 'completed'", ()))
        self.assertEqual(self.seen()[name], ("finished", 1, []))        # nothing says that it was opened after it was done

    def test_a_final_check_that_is_open_again_is_still_the_end_of_the_line(self):
        self.reopen(self.cards["near"][1])
        self.demo.card("shop", "Fix", "maker", tenant="run-near")
        self.assertEqual((self.line("near")["final"], list(self.shown("near"))), (self.cards["near"][1], ["Sew", "Fix", "Check"]))

    def test_whose_train_rides_to_the_flag(self):
        def riders(name="kite"):
            return self.line(name)["riders"]

        cards = self.demo.run("shop", "kite", PLAN)
        self.assertEqual(riders(), [cards["check"]])
        self.demo.run_file("kite", verify_id="t_0000dead")
        self.assertEqual(riders(), [])
        self.demo.run_file("kite", verify_id=None)
        self.assertEqual(riders(), [cards["check"]])            # all others lead to it
        self.demo.finish_card(cards["check"])
        self.demo.set(cards["check"], status="archived")
        self.assertEqual(riders(), [cards["check"]])
        for name, (work, check) in self.cards.items():
            self.reopen(work)
            self.assertEqual(riders(name), [check])
            fix, test = (self.demo.card("shop", title, "maker", tenant=f"run-{name}") for title in ("Fix", "Test"))
            self.assertEqual(riders(name), [check])             # two cards that came later, and none is the last
            self.demo.link(fix, test)
            self.assertEqual(riders(name), [check, test])       # another try with a final check of its own
            self.demo.finish_card(fix)
            self.demo.set(fix, status="archived")
            self.assertEqual(riders(name), [check, test])
            self.demo.set(fix, status="todo", completed_at=None)
            self.demo.set(test, status="archived")
            self.demo.set(check, status="archived")
            self.assertEqual(riders(name), [check])
            self.demo.run_file(name, verify_id=None)
            self.assertEqual(riders(name), [])
            for card in (work, fix):
                self.demo.finish_card(card)
            self.assertEqual(riders(name), [fix])               # in the same second as the other one, but after it

    def test_cards_that_wait_again_have_no_train(self):
        cards = self.demo.run("shop", "kite", PLAN)
        for card in cards.values():
            self.demo.finish_card(card, returned=1)
        self.reopen(cards["dye"])
        for key in ("fly", "check"):
            self.demo.event(cards[key], "status", status="todo", reason="ancestor_reopened")
            self.demo.set(cards[key], status="todo", completed_at=None)
        waits = {"Sew": "done", "Dye": "waiting", "Fold": "done", "Fly": "waiting", "Final check": "waiting"}
        self.assertEqual((self.shown(), self.seen()["kite"]), (waits, ("running", 2, [])))
        self.demo.start(cards["dye"], "maker")
        self.assertEqual((self.shown(), self.seen()["kite"]), ({**waits, "Dye": "development"}, ("running", 2, ["[kite] Dye"])))
        self.demo.block(cards["fly"], "[BLOCKED] no wind")
        self.assertEqual((self.shown()["Fly"], self.seen()["kite"][2]), ("blocked", ["[kite] Dye"]))
        self.demo.request_review(cards["dye"], "checker")
        self.demo.start(cards["dye"], "checker", reviewing=True)
        self.demo.request_changes(cards["dye"], "maker")
        self.assertEqual(self.seen()["kite"], ("running", 2, ["[kite] Dye"]))


class Safety(RunCase):
    def test_a_board_without_tenants_or_a_locked_one_only_has_no_runs(self):
        self.demo.run("shop", "kite", PLAN)
        self.demo.run("default", "cake", PLAN)
        path = self.folder / "home/kanban/boards/shop/kanban.db"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("ALTER TABLE task_links RENAME TO elsewhere")
        state = self.state()
        self.assertEqual(([line["name"] for line in state["lines"]], len(state["cards"])), (["cake"], 10))
        self.assertTrue(all(board["ok"] for board in state["boards"]))
        with closing(sqlite3.connect(path, isolation_level=None)) as db:
            db.execute("PRAGMA locking_mode=EXCLUSIVE")
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute("BEGIN EXCLUSIVE")
            self.assertEqual([line["name"] for line in self.lines()], ["cake"])

    def test_without_the_setting_there_are_no_runs(self):
        self.demo.run("shop", "kite", PLAN)
        self.assertEqual(len(self.lines()), 1)
        self.records = type(self.records)(self.configure(), self.clock)
        self.assertEqual((self.lines(), len(self.state()["cards"])), ([], 5))

    def test_mistakes_in_the_setting_are_named(self):
        for runs in ({"folder": "runs"}, {"prefix": 1}, {"prefix": "run-", "names": {"kite": ""}}, {"prefix": "run-", "colour": "red"}):
            with self.assertRaisesRegex(ConfigError, "runs"):
                self.configure(runs=runs)

    def test_the_invented_runs_are_one_of_each_kind(self):
        fill_runs(self.demo)
        self.assertEqual({line["name"]: (line["status"], sum(s["train"] for s in line["stations"])) for line in self.lines()},
                         {"night-market": ("running", 2), "window-show": ("running", 1), "cake-card": ("finished", 0)})
        self.assertIn("blocked", self.shown("window-show").values())


@unittest.skipUnless(shutil.which("node"), "needs Node")
class Trains(RunCase):
    """What the page makes of the states of the server. Each look() is one more state that an open page gets."""

    def setUp(self):
        super().setUp()
        self.web = self.folder / "web"
        shutil.copytree(Path(__file__).parents[1] / "web", self.web)
        (self.web / "package.json").write_text('{"type": "module"}')
        self.looks, self.newest = [], 0
        self.cards = self.demo.run("shop", "kite", PLAN)
        self.demo.start(self.cards["sew"], "maker")
        self.look()

    def look(self):
        state = self.state()
        self.looks.append({"state": state, "played": {event["card"]: event["kind"] for event in state["handoffs"] if event["event"] > self.newest}})
        self.newest = state["cursors"]["shop"]

    def page(self, looks):
        """[line id -> what it says and its trains], for each of these looks."""
        player = subprocess.run(["node", str(Path(__file__).with_name("play_lines.mjs")), str(self.web)], input=json.dumps(looks),
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(player.stderr, "")
        return json.loads(player.stdout)

    def trains(self):
        """[title of the card -> (red, moved)], for each look."""
        titles = {card: PLAN[key][0] for key, card in self.cards.items()}
        return [{titles.get(key, key): (train["red"], train["places"] > 1) for key, train in shown["shop/kite"]["trains"].items()}
                for shown in self.page(self.looks)]

    def test_trains_pass_behind_the_stations(self):
        self.assertEqual(self.page(self.looks)[0]["shop/kite"]["layers"], ["rails", "trains", "stops"])

    def test_a_halted_run_says_so_in_a_place_of_its_own(self):
        """At the end of the count it would be the first thing that a small window cuts off."""
        for status, halted in (("stalled", ["Stalled"]), ("stopped", ["Stopped"]), ("running", [])):
            self.demo.run_file("kite", status=status)
            self.look()
            line = self.page(self.looks)[-1]["shop/kite"]
            self.assertEqual(line["texts"], ["kite", "0/5 done", *halted, "Sew", "In development · Pip"])
            self.assertIn(f"kite. {' · '.join(['0/5 done', *halted])}. Sew.", line["says"])

    def test_a_card_that_is_created_and_started_between_two_looks_gets_the_train(self):
        self.demo.complete(self.cards["sew"])
        patch = self.demo.card("shop", "Patch", "maker", tenant="run-kite")
        self.demo.link(self.cards["sew"], patch)
        self.demo.start(patch, "maker")
        self.look()
        self.assertEqual(self.trains()[1], {patch: (False, True)})

    def test_a_card_that_comes_back_to_the_line_in_progress_does_not_ride(self):
        self.demo.complete(self.cards["sew"])
        self.demo.start(self.cards["dye"], "maker")
        self.demo.set(self.cards["dye"], status="archived")
        for status in ("archived", "archived", "running"):
            self.demo.set(self.cards["dye"], status=status)
            self.look()
        self.assertEqual(self.trains()[-1], {"Dye": (False, False)})

    def test_a_card_that_gets_stuck_on_the_way_stands_at_its_station(self):
        self.demo.complete(self.cards["sew"])
        self.demo.start(self.cards["dye"], "maker")
        self.look()
        self.demo.block(self.cards["dye"], "[QUESTION] Which dye?")
        self.look()
        self.demo.set(self.cards["dye"], status="ready")
        self.look()
        self.assertEqual(self.trains(), [{"Sew": (False, False)}, {"Dye": (False, True)}, {"Dye": (True, False)}, {"Dye": (False, False)}])

    def test_a_card_that_starts_and_gets_stuck_between_two_looks_does_not_ride(self):
        self.demo.complete(self.cards["sew"])
        self.demo.start(self.cards["dye"], "maker")
        self.demo.block(self.cards["dye"], "[BLOCKED] no dye")
        self.look()
        self.assertEqual(self.trains()[1], {"Dye": (True, False)})

    def test_a_returned_card_that_gets_stuck_does_not_roll_back(self):
        self.demo.request_review(self.cards["sew"], "checker")
        self.demo.start(self.cards["sew"], "checker", reviewing=True)
        self.demo.request_changes(self.cards["sew"], "maker")
        self.look()
        self.demo.block(self.cards["sew"], "[BLOCKED] no thread")
        self.look()
        self.assertEqual(self.trains()[1:], [{"Sew": (False, True)}, {"Sew": (True, False)}])

    def test_a_hand_off_between_two_cards_of_two_runs_is_played_in_one_of_them(self):
        self.demo.run("shop", "tents", {"check": ("Check", ())})
        self.demo.run_file("tents", adopted=[self.cards[key].split("/")[1] for key in ("sew", "dye")])
        self.look()
        self.demo.complete(self.cards["sew"])
        self.demo.start(self.cards["dye"], "maker")
        self.look()
        shown = self.page(self.looks)[-1]
        self.assertEqual({name: shown[f"shop/{name}"]["trains"][self.cards["dye"]]["places"] > 1 for name in ("kite", "tents")},
                         {"kite": True, "tents": False})

    def test_the_cards_of_several_runs_move_no_more_than_three_trains(self):
        parts = {f"{step}{number}": (f"{step} {number}", (f"cut{number}",) if step == "sew" else ()) for step in ("cut", "sew") for number in range(3)}
        cards = self.demo.run("shop", "tails", {**parts, "check": ("Check", ())})
        for name in ("tents", "flags"):
            self.demo.run("shop", name, {"check": ("Check", ())})
            self.demo.run_file(name, adopted=[cards[part].split("/")[1] for part in parts])
        self.demo.set(self.cards["sew"], status="archived")
        for number in range(3):
            self.demo.start(cards[f"cut{number}"], "maker")
        self.look()
        for number in range(3):
            self.demo.complete(cards[f"cut{number}"])
            self.demo.start(cards[f"sew{number}"], "maker")
        self.look()
        shown = self.page(self.looks)[-1]
        moved = [train["places"] > 1 for line in shown.values() for train in line["trains"].values()]
        self.assertEqual((sum(moved), len(moved) > 3), (3, True))

    def test_the_last_train_reaches_the_flag_although_the_file_has_an_old_end(self):
        for key in ("sew", "dye", "fold", "fly"):
            self.demo.finish_card(self.cards[key])
        self.demo.start(self.cards["check"], "checker", reviewing=True)
        self.look()
        self.demo.run_file("kite", status="completed", completed_at=int(self.clock()) - 3 * DAY)
        self.look()
        self.demo.complete(self.cards["check"])
        self.look()
        shown = [look["shop/kite"] for look in self.page(self.looks)[2:]]
        self.assertIn("kite. 4/5 done. Final check. In review", shown[0]["says"])
        self.assertIn("kite. 5/5 done. Finished", shown[1]["says"])
        self.assertGreater(shown[1]["trains"]["flag"]["places"], 1)

    def begin(self, name, **state):
        """A new page with only this run: two cards that are in progress and do not wait for each other."""
        cards = self.demo.run("shop", name, {key: PLAN[key] for key in ("sew", "check")})
        self.demo.on_board("shop", ("DELETE FROM task_links", ()), ("UPDATE tasks SET status = 'archived', completed_at = NULL WHERE tenant != ?", (f"run-{name}",)))
        self.demo.run_file(name, **state)
        self.clock.sleep(60)
        self.demo.start(cards["sew"], "maker")
        self.demo.start(cards["check"], "checker", reviewing=True)
        self.looks = []
        self.look()
        return cards

    def later(self, name, seconds=5):
        """What the line shows in the next seconds: its trains, those that moved, and how often confetti began."""
        for _ in range(seconds):
            self.look()
        shown = [look[f"shop/{name}"] for look in self.page(self.looks)[-seconds:]]
        moved = {key for look in shown for key, train in look["trains"].items() if train["places"] > 1}
        return list(shown[-1]["trains"]), moved, sum(look["confetti"] for look in shown)

    def test_a_final_check_that_passes_is_one_ride_and_one_burst_whatever_else_is_open(self):
        for name, order, named in (("check-first", ("check", "sew"), True), ("check-last", ("sew", "check"), True),
                                   ("at-once", ("both",), True), ("without-a-check", ("check", "sew"), False)):
            with self.subTest(name):
                cards = self.begin(name, **({} if named else {"verify_id": None}))
                left = dict(cards)
                for step in order:
                    for key in list(cards) if step == "both" else [step]:
                        self.demo.complete(left.pop(key))
                    passes = step in ("check", "both") if named else not left
                    self.assertEqual(self.later(name), ([*left.values()] or ["flag"], {"flag"} if passes else set(), int(passes)), step)
                    new_page = self.page(self.looks[-1:])[0][f"shop/{name}"]
                    self.assertEqual((list(new_page["trains"]), new_page["confetti"]), ([*left.values()] or ["flag"], 0), step)

    def test_other_cards_do_not_disturb_a_ride_to_the_flag(self):
        cards = self.begin("kites")
        self.demo.complete(cards["check"])
        self.assertEqual(self.later("kites", 1), ([cards["sew"], "flag"], {"flag"}, 0))
        self.demo.block(cards["sew"], "[QUESTION] Which thread?")
        self.demo.run_file("kites", status="stalled")
        self.clock.sleep(1)
        self.demo.card("shop", "Loose", "maker", tenant="run-kites")
        self.assertEqual(self.later("kites", 1), ([cards["sew"], "flag"], {"flag"}, 0))
        self.demo.finish_card(cards["sew"])
        self.assertEqual(self.later("kites"), ([], {"flag"}, 1))

    def test_a_final_check_that_passes_just_before_a_new_card_is_there(self):
        cards = self.begin("kites")
        self.demo.complete(cards["check"])
        self.clock.sleep(1)
        self.demo.card("shop", "Loose", "maker", tenant="run-kites")
        self.assertEqual(self.later("kites", 4), ([cards["sew"], "flag"], {"flag"}, 1))
        self.assertEqual(self.later("kites", 1), ([cards["sew"]], set(), 0))            # the train leaves with the confetti
        self.clock.sleep(1)
        self.demo.event(cards["check"], "status", status="ready")
        self.demo.start(cards["check"], "checker", reviewing=True)
        self.demo.complete(cards["check"])
        self.assertEqual(self.later("kites"), ([cards["sew"]], {"flag"}, 1))

    def test_a_card_that_is_done_after_the_final_check_gets_no_ride(self):
        for name in ("archived", "newer"):
            with self.subTest(name):
                cards = self.begin(name)
                self.demo.complete(cards["check"])
                self.assertEqual(self.later(name), ([cards["sew"]], {"flag"}, 1))
                self.clock.sleep(1)
                if name == "archived":
                    self.demo.set(cards["check"], status="archived")
                else:
                    self.demo.finish_card(self.demo.card("shop", "Loose", "maker", tenant=f"run-{name}"))
                self.demo.complete(cards["sew"])
                self.assertEqual(self.later(name), (["flag"], set(), 0))

    def test_a_card_that_is_no_longer_the_final_check_gets_no_ride(self):
        cards = self.begin("kites")
        self.demo.complete(cards["check"])
        self.demo.run_file("kites", verify_id=self.demo.card("shop", "Check again", "checker", tenant="run-kites").split("/")[1])
        self.assertEqual(self.later("kites"), ([cards["sew"]], set(), 0))

    def test_the_train_leaves_the_flag_when_the_final_check_is_open_again_during_the_confetti(self):
        cards = self.begin("kites")
        self.demo.complete(cards["check"])
        self.assertEqual(self.later("kites", 3), ([cards["sew"], "flag"], {"flag"}, 1))
        self.demo.event(cards["check"], "status", status="ready")
        self.demo.start(cards["check"], "checker", reviewing=True)
        self.assertEqual(self.later("kites", 1), ([cards["sew"], cards["check"]], set(), 0))

    def test_the_card_that_was_done_last_is_in_the_train_of_a_run_without_a_final_check(self):
        cards = self.begin("kites", verify_id=None)
        self.demo.complete(cards["check"])
        self.look()
        self.demo.complete(cards["sew"])
        self.assertEqual(self.later("kites"), (["flag"], {"flag"}, 1))
        self.assertEqual({look["shop/kites"]["trains"]["flag"]["card"] for look in self.page(self.looks)[-5:]}, {cards["sew"]})

    def test_a_run_that_is_stopped_when_its_final_check_passes_is_not_hidden_before_the_ride(self):
        cards = self.begin("kites")
        for name in ("a", "b", "c"):
            self.demo.run("shop", name, PLAN)
        self.look()
        self.demo.complete(cards["check"])
        self.demo.run_file("kites", status="stopped")
        self.assertEqual(self.later("kites", 4), ([cards["sew"], "flag"], {"flag"}, 1))

    def test_the_train_of_the_last_card_goes_on_towards_a_card_that_was_added_behind_it(self):
        cards = self.begin("kites", verify_id=None)
        self.demo.link(cards["sew"], cards["check"])
        self.demo.complete(cards["sew"])
        self.look()
        self.demo.complete(cards["check"])
        self.demo.link(cards["check"], self.demo.card("shop", "Fly", "maker", tenant="run-kites"))
        self.assertEqual(self.later("kites"), ([], {f"{cards['check']} leaves"}, 0))

    def test_a_final_check_that_is_also_a_station_of_another_run_rides_to_the_flag(self):
        cards = self.begin("kites")
        other = self.demo.run("shop", "all-kites", {"end": ("End", ())})
        self.demo.run_file("all-kites", adopted=[cards["check"].split("/")[1]])
        self.demo.link(cards["check"], other["end"])
        self.look()
        self.assertEqual(self.later("all-kites", 1), ([cards["check"]], set(), 0))      # the line above that of the kites
        self.demo.complete(cards["check"])
        self.clock.sleep(1)
        self.demo.card("shop", "Loose", "maker", tenant="run-kites")
        self.assertEqual(self.later("all-kites", 1), ([], set(), 0))
        self.assertEqual(self.later("kites"), ([cards["sew"]], {"flag"}, 1))

    def test_two_final_checks_that_pass_at_once_ride_although_one_is_a_station_of_the_other_run(self):
        cards = self.begin("kites")
        other = self.demo.run("shop", "all-kites", {"end": ("End", ()), "check": ("Check of all", ())})
        self.demo.run_file("all-kites", adopted=[cards["check"].split("/")[1]])
        self.demo.link(cards["check"], other["end"])
        self.demo.start(other["check"], "checker", reviewing=True)
        self.look()
        self.demo.complete(cards["check"])
        self.demo.complete(other["check"])
        self.assertEqual(self.later("all-kites", 1), (["flag"], {"flag"}, 0))
        self.assertEqual(self.later("kites"), ([cards["sew"]], {"flag"}, 1))

    def test_a_final_check_that_is_open_again_calls_its_train_back(self):
        cards = self.begin("kites")
        self.demo.complete(cards["check"])
        self.assertEqual(self.later("kites", 1), ([cards["sew"], "flag"], {"flag"}, 0))
        self.demo.event(cards["check"], "status", status="ready")
        self.demo.start(cards["check"], "checker", reviewing=True)
        self.assertEqual(self.later("kites"), ([cards["sew"], cards["check"]], set(), 0))
        self.demo.complete(cards["check"])
        self.assertEqual(self.later("kites"), ([cards["sew"]], {"flag"}, 1))

    def test_a_card_that_is_done_and_open_again_between_two_looks_sends_no_train(self):
        self.demo.complete(self.cards["sew"])
        self.demo.event(self.cards["sew"], "status", status="ready")
        self.demo.set(self.cards["sew"], status="ready")
        self.look()
        self.demo.start(self.cards["sew"], "maker")
        self.look()
        self.assertEqual(self.trains()[1:], [{}, {"Sew": (False, False)}])

    def test_a_finished_run_whose_first_card_is_open_again_has_only_the_train_of_that_card(self):
        self.clock.sleep(60)
        for card in self.cards.values():
            self.demo.finish_card(card)
        for _ in range(5):              # until the ride to the flag is over
            self.look()
        self.demo.on_board("shop", ("DELETE FROM task_links", ()))
        self.demo.event(self.cards["sew"], "status", status="ready")
        self.demo.start(self.cards["sew"], "maker")
        self.look()
        self.demo.complete(self.cards["sew"])
        self.look()
        shown = [look["shop/kite"] for look in self.page(self.looks)[5:]]
        for look, says, trains in zip(shown, ("5/5 done. Finished", "4/5 done. Sew. In development · Pip", "5/5 done. Finished"),
                                      ("flag", self.cards["sew"], "flag")):
            self.assertIn(f"kite. {says}", look["says"])
            self.assertEqual(list(look["trains"]), [trains])

    def test_the_train_of_an_adopted_card_stays_while_the_own_cards_come_and_go(self):
        self.demo.complete(self.cards["sew"])
        for key in ("dye", "fold", "fly", "check"):
            self.demo.set(self.cards[key], status="archived")
        adopted = self.demo.card("shop", "Adopted check", "checker", tenant="other")
        self.demo.link(self.cards["sew"], adopted)
        self.demo.start(adopted, "checker", reviewing=True)
        self.demo.run_file("kite", adopted=[adopted.split("/")[1]], verify_id=adopted.split("/")[1])
        self.look()
        for status in ("archived", "done", "archived"):
            self.demo.set(self.cards["sew"], status=status)
            self.look()
        for shown, count in zip(self.page(self.looks)[2:], ("0/1", "1/2", "0/1")):
            self.assertIn(f"kite. {count} done. Adopted check. In review · Moss", shown["shop/kite"]["says"])
            self.assertEqual(list(shown["shop/kite"]["trains"]), [adopted])

    def test_a_final_check_that_is_not_on_the_line_breaks_no_line(self):
        self.demo.run("shop", "other", PLAN)
        for card in self.cards.values():
            self.demo.finish_card(card)
        for card, says in ((self.cards["check"].split("/")[1], "Finished"), ("t_0000dead", "Final check. Not on the line")) * 2:
            self.demo.run_file("kite", verify_id=card)
            self.look()
            for shown in (self.page(self.looks)[-1], self.page(self.looks[-1:])[0]):        # an open page and a new one
                self.assertIn(f"kite. 5/5 done. {says}.", shown["shop/kite"]["says"])
                self.assertIn("other. 0/5 done. Sew. Next.", shown["shop/other"]["says"])


class Layout(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "needs Node")
    def test_nothing_overlaps_in_the_office_or_on_the_map(self):
        check = subprocess.run(["node", str(Path(__file__).with_name("route_check.mjs"))], capture_output=True, text=True, timeout=120)
        self.assertRegex(check.stdout + check.stderr, r"\A\d{4,} layouts\n\Z")


if __name__ == "__main__":
    unittest.main()
