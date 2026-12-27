import json
import shutil
import subprocess
import unittest
from pathlib import Path

from office.config import HERE
from office.tests import OfficeCase

INSIDE = "\nexport const inside = () => ({ people, moves, flights, room, tracks, poll });\n"
CARRIED = ["maker walks with", "maker holds", "checker holds", "checker walks with"]
RETURNED = ["checker walks with returned", "checker holds returned", "maker holds returned", "maker walks with returned"]


@unittest.skipUnless(shutil.which("node"), "needs Node")
class Handoffs(OfficeCase):
    settings = {"replay": True}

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

    def test_the_file_goes_from_hand_to_hand_and_back(self):
        card = self.work()
        self.look(1)
        for _ in range(2):
            self.send(card)
            self.look()
            self.give_back(card)
            self.look()
        self.look()
        first, sent, back, _, again, rest = self.page()
        self.assertEqual((first["files"], first["captions"]), ([], []))
        self.assertEqual((sent["files"], sent["captions"], len(sent["log"])), (CARRIED, ["Review request"], 1))
        self.assertEqual((back["files"], back["captions"], len(back["log"])), (RETURNED, ["Returned · 1×"], 1))
        self.assertEqual(again["captions"], ["Returned · 2×"])
        self.assertEqual((rest["files"], rest["log"], rest["button"]), ([], [], ""))

    def test_a_finished_card_goes_to_the_wall_without_a_caption(self):
        card = self.work()
        self.send(card)
        self.look(1)
        self.demo.complete(card)
        self.look()
        done = self.page()[1]
        self.assertEqual((done["files"], done["captions"]), (["checker walks with", "flies"], []))

    def test_until_the_reviewer_begins_the_paper_hangs_on_the_wall(self):
        card = self.work()
        self.look(1)
        self.send(card, taken=False)
        self.look()
        self.assertEqual(self.page()[1]["files"], [*CARRIED, "flies"])

    def test_somebody_else_of_the_team_brings_the_file_when_the_giver_was_not_there(self):
        mine = [self.work(f"kite {number}") for number in range(3)]
        card = self.demo.card("shop", "kite 4", "maker")
        self.look(1)
        self.demo.start(card, "maker")
        self.send(card)
        self.look()
        first, sent = self.page()
        self.assertEqual(sent["files"], CARRIED)
        self.assertEqual([desk for desk in sent["desks"] if desk[0] in mine], first["desks"])

    def test_a_bot_without_an_area_sends_the_file_through_the_air(self):
        card = self.demo.card("shop", "kite", "guest")
        self.look(1)
        self.demo.start(card, "guest")
        self.send(card)
        self.look()
        self.assertEqual(self.page()[1]["files"], ["flies"])

    def test_nobody_is_pulled_from_their_work(self):
        busy = [self.work(f"kite {number}", "checker") for number in range(3)]
        card = self.work()
        self.look(1)
        self.send(card, taken=False)
        self.look(4)
        self.look()
        first, during, after = self.page()
        for step in (during, after):
            self.assertEqual([desk for desk in step["desks"] if desk[0] in busy], [desk for desk in first["desks"] if desk[0] in busy])
        self.assertEqual(during["files"] + after["files"], [*CARRIED[:3], *CARRIED[2:], "flies"])      # the second look is in the middle

    def test_at_most_three_at_once_and_two_on_a_phone(self):
        for width, most in ((1200, 3), (390, 2)):
            pairs = {"maker": "checker", "artist": "writer", "scout": "lead", "guest": "stranger"}
            cards = {self.work("kite", giver): taker for giver, taker in pairs.items()}
            self.look(1)
            for card, taker in cards.items():
                self.send(card, to=taker)
            self.look(60)
            step = self.page(width)[1]
            self.assertEqual((step["scenes"], len(step["log"]), step["moving"]), (most, 3, 0))

    def test_handoffs_of_one_bot_follow_each_other(self):
        for pairs in ((("maker", "checker"), ("maker", "writer")), (("maker", "checker"), ("artist", "checker")), (("maker", "checker"), ("checker", "writer"))):
            cards = [(self.work("kite", giver), taker) for giver, taker in pairs]
            self.look(1)
            for card, taker in cards:
                self.send(card, to=taker)
            self.look(60)
            step = self.page()[1]
            self.assertEqual((step["scenes"], len(step["log"]), step["moving"]), (1, 2, 0))

    def test_several_handoffs_of_one_card_follow_each_other(self):
        card = self.work()
        self.look(1)
        self.send(card)
        self.give_back(card)
        self.send(card)
        self.look(60)
        self.assertEqual(self.page()[1]["files"], [*CARRIED, *RETURNED, *CARRIED])

    def test_whoever_is_on_the_way_from_or_to_the_door_still_brings_the_file(self):
        for answered in (True, False):
            card, dye = self.work(profile="lead"), self.demo.card("shop", "dye", "artist")
            self.work("other", "lead")
            question = lambda: self.demo.block(dye, "[QUESTION] Blue or red?")
            if answered:
                question()
            self.look(1)
            self.demo.comment(dye, "[DECIDED] blue") if answered else question()
            self.look(1)
            self.look(1)            # a second look asks them once more to go
            self.send(card)
            self.look(40)
            shown = self.page(390)
            self.assertEqual(shown[-1]["files"], ["lead walks with", "lead holds", "checker holds", "checker walks with"])

    def test_texts_make_room_for_whoever_walks_past(self):
        card = self.work()
        self.look(1)
        self.send(card)
        self.look(0.5)
        self.look()
        first, during, after = self.page()
        self.assertEqual((first["tracks"], during["tracks"] > 0, after["tracks"]), (0, True, 0))

    def test_reduced_motion_shows_the_result(self):
        card = self.work()
        self.look(1)
        self.send(card)
        self.look(3)
        self.look()
        _, during, after = self.page(reduced=True)
        self.assertEqual((during["files"], during["captions"]), (["checker holds"], ["Review request"]))
        self.assertEqual((after["moving"], after["desks"]), (0, [[card, 0]]))

    # -- missed ones --------------------------------------------------------------------------------------------

    def many(self, card, rounds):
        for _ in range(rounds):
            self.send(card)
            self.clock.sleep(60)
            self.give_back(card)
            self.clock.sleep(60)

    def test_the_first_visit_and_a_reload_have_nothing_to_replay(self):
        card = self.work()
        self.many(card, 2)
        self.look(5)
        self.send(card)
        self.look()
        self.assertEqual([step["button"] for step in self.page()], ["", ""])
        self.look()
        reloaded, = self.page()
        self.assertEqual((reloaded["button"], reloaded["log"], reloaded["files"]), ("", [], []))

    def test_a_closed_page_can_show_the_newest_five_again(self):
        card = self.work()
        self.look(1)
        self.page()
        self.many(card, 4)
        self.look(10)
        self.look(150, press=True)
        before, after = self.page()
        self.assertEqual((before["button"], before["log"]), ("Missed hand-offs: 8 · Replay", []))
        self.assertEqual((len(after["log"]), after["button"], after["scenes"], after["moving"]), (5, "", 1, 0))
        self.assertTrue(all("Replay · " in text for text in after["captions"] + after["log"]))
        self.assertEqual(after["desks"], [[card, 0]])
        self.look(5)
        self.assertEqual(self.page()[0]["button"], "")

    def test_captions_of_a_replay_cover_no_furniture(self):
        for width in (360, 390, 700, 1000, 1200, 1440):
            card = self.work()
            self.storage = {}
            self.look(1)
            self.page(width)
            self.many(card, 2)
            self.look(1)
            self.look(90, press=True)
            self.assertEqual(len(self.page(width)[1]["log"]), 4)

    def test_a_replay_can_be_stopped(self):
        card = self.work()
        self.look(1)
        self.page()
        self.many(card, 2)
        self.look(1)
        self.look(3, press=True)
        self.look(20, press=True)
        _, during, after = self.page()
        self.assertEqual(during["button"], "Stop the replay (1/4)")
        self.assertEqual((after["button"], after["captions"], after["moving"]), ("Missed hand-offs: 4 · Replay", [], 0))

    def test_a_new_handoff_goes_before_the_replay(self):
        card = self.work()
        self.look(1)
        self.page()
        self.many(card, 1)
        self.look(1)
        self.look(3, press=True)
        self.send(card)
        self.look(4)
        self.look(90)
        _, replay, new, rest = self.page()
        self.assertIn("Replay · ", replay["captions"][0])
        self.assertEqual((new["captions"], len(new["log"])), (["Review request"], 1))
        self.assertEqual((len(rest["log"]), rest["button"]), (2, ""))

    def test_what_happened_on_a_hidden_page_waits_for_a_click(self):
        card = self.work()
        self.look(1)
        self.send(card)
        self.look(10, hidden=True)
        self.give_back(card)
        self.look()
        _, back, new = self.page()
        self.assertEqual((back["button"], back["log"]), ("Missed hand-offs: 1 · Replay", []))
        self.assertEqual(new["captions"], ["Returned · 1×"])


if __name__ == "__main__":
    unittest.main()
