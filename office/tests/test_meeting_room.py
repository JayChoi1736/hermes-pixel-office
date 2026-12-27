import json
import unittest
from urllib.parse import urlencode

from office.demo import close_meeting, open_meeting, open_talk, speak
from office.server import App
from office.tests import PageCase
from office.tests.test_meetings import MEETINGS

LONG = "\uae34 \ubb38\uc7a5\uc785\ub2c8\ub2e4 " * 12
THREE = ["artist", "checker", "maker"]


class MeetingRoom(PageCase):
    """The player itself looks for people who wait in each other, and for somebody who leaves a card for a meeting."""
    settings = {"meetings": MEETINGS, "profiles": {"lead": "Olive", "maker": "Pip", "checker": "Moss", "artist": "Juno", "scout": "Bram", "writer": "Fern"}}

    def meet(self, title="[KITE-7] A paper lantern"):
        return open_meeting(self.demo, self.demo.card("shop", title, "scout", "triage"))

    def enter(self, seconds=1, number=0):
        self.look(seconds)
        self.steps[-1]["open"] = urlencode({"meeting": self.steps[-1]["state"]["meetings"][number]["id"]})

    def test_they_leave_together_and_come_back_with_the_result(self):
        self.look(2)
        meeting = self.meet()
        self.look(20)
        self.look(5)
        close_meeting(self.demo, meeting)
        self.look(5)
        self.look(30)
        for width in (390, 1440):
            steps, self.storage = self.steps[:], {}
            before, out, during, result, back = self.page(width)
            self.steps = steps
            self.assertEqual((before["sign"], before["away"]), ("", []))
            self.assertEqual((out["sign"], out["gathered"], out["inDoor"], out["away"]), ("Meeting", 4, [*THREE[:2], "lead", "maker"], [*THREE[:2], "lead", "maker"]))
            self.assertEqual((during["inDoor"], during["moving"]), ([], 0))
            self.assertEqual((result["sign"], result["inDoor"]), ("Meeting", []))
            self.assertEqual((back["sign"], back["away"], back["moving"], back["inDoor"]), ("", [], 0, [*THREE[:2], "lead", "maker"]))
            self.assertEqual(back["size"], before["size"])

    def test_no_worker_leaves_a_card_and_a_handoff_goes_on(self):
        card = self.work()
        self.look(2)
        meeting = self.meet()
        self.look(20)
        self.send(card)
        self.look(30)
        self.give_back(card)
        self.look(30)
        close_meeting(self.demo, meeting)
        self.look(45)
        before, out, sent, returned, back = self.page()
        self.assertEqual((before["desks"], out["desks"]), ([[card, 0]], [[card, 0]]))
        self.assertEqual(out["away"], [*THREE[:2], "lead", "maker"])
        self.assertEqual(sent["captions"], ["Review request"])
        self.assertIn("maker holds", sent["files"])
        self.assertEqual((returned["captions"], returned["files"][-1]), (["Returned \u00b7 1\u00d7"], "maker walks with returned"))
        self.assertEqual((back["size"], back["away"], back["desks"]), (before["size"], [], [[card, 0]]))

    def test_an_open_meeting_is_there_without_a_walk(self):
        self.work()
        self.meet()
        self.look(5)
        [step] = self.page()
        self.assertEqual((step["sign"], step["inDoor"], step["gathered"], step["moving"], step["away"]),
                         ("Meeting", [], 0, 0, [*THREE[:2], "lead", "maker"]))
        self.assertIsNone(step["room"])

    def test_the_room_says_what_the_records_say(self):
        meeting = self.meet()
        self.enter()
        speak(self.demo, meeting, "checker", f"{LONG}.\n\nConclusion: owner decides")
        speak(self.demo, meeting, "maker", "It fits. More later.\n\nConclusion: no")
        self.look(1)
        self.clock.sleep(60)
        speak(self.demo, meeting, "maker", "Now it is fine.\n\nConclusion: yes")
        speak(self.demo, meeting, "artist", "I only have a question.")
        self.look(1)
        close_meeting(self.demo, meeting)
        self.look(1)
        self.look(30)
        silent, two, all_, result, over = [step["room"] for step in self.page()]
        self.assertEqual((silent["topic"], silent["project"], silent["result"], silent["host"], silent["tabs"]), ("[KITE-7] A paper lantern", "Kite Shop", "", 1, 0))
        thinks = ["thinks", "\u2022 \u2022 \u2022", ""]
        self.assertEqual(silent["guests"], [["maker", "left", *thinks], ["checker", "right", *thinks], ["artist", "left", *thinks]])
        self.assertEqual(two["guests"][0], ["maker", "left", "no", "It fits.", "Conclusion: no"])
        gist = self.steps_gist(LONG)
        self.assertEqual(two["guests"][1], ["checker", "right", "owner", gist, "Conclusion: owner decides"])
        self.assertEqual(two["guests"][2], ["artist", "left", *thinks])
        self.assertEqual(all_["guests"][0], ["maker", "left", "yes", "Now it is fine.", "Conclusion: yes"])
        self.assertEqual(all_["guests"][2], ["artist", "left", "", "I only have a question.", ""])
        self.assertTrue(all_["lasts"].startswith("Running for 1"))
        self.assertEqual((result["result"], over["result"]), ("Result: yes: 2 of 3 for it",) * 2)      # nobody is sent out of the room

    @staticmethod
    def steps_gist(text):
        return text[:79].rstrip() + "\u2026"

    def test_two_meetings_and_none(self):
        first = self.meet("First")
        self.look(1)
        open_talk(self.demo)
        self.enter(20, number=1)
        close_meeting(self.demo, first)
        self.look(30)
        one, two, after = self.page()
        self.assertEqual((one["sign"], two["sign"], after["sign"]), ("Meeting", "Meeting \u00d72", "Meeting"))
        self.assertEqual((two["room"]["topic"], two["room"]["tabs"], two["room"]["host"]), ("Meeting without a card", 2, 0))
        self.assertEqual((after["room"]["tabs"], after["away"]), (0, ["scout", "writer"]))
        self.work()
        self.look(1, open="meeting=shop%2Fnothing")
        [none] = self.page()
        self.assertEqual((none["sign"], none["room"]), ("Meeting", None))

    def test_the_address_of_a_meeting_that_is_over_opens_no_room(self):
        meeting = self.meet()
        self.enter()
        address = self.steps[-1]["open"]
        close_meeting(self.demo, meeting)
        self.look(30)
        self.look(1, open=address)
        self.look(1, open="")
        self.look(1, open=address)
        _, over, inside, left, again = self.page()
        for step in (over, inside):
            self.assertEqual((step["sign"], step["room"] and step["room"]["result"]), ("", "Result: yes: 2 of 3 for it"))
        self.assertEqual((left["room"], again["room"]), (None, None))
        self.look(1, open=address)
        [visit] = self.page()
        self.assertEqual((len(self.state()["meetings"]), visit["sign"], visit["room"]), (1, "", None))

    def test_a_locked_database_does_not_end_a_meeting(self):
        self.meet()
        self.look(1)
        for _ in range(2):
            self.look(1)
            self.steps[-1]["state"]["meetings"] = []
        self.look(1)
        self.assertEqual([len(step["away"]) for step in self.page()], [4] * 4)

    def test_the_page_gets_the_order_of_the_colours(self):
        config = self.configure(meetings={**MEETINGS, "conclusions": ["Yes", "No"]})
        self.assertEqual(json.loads(App(config).answer("/text", {})[2])["conclusions"], ["Yes", "No"])

    def test_reduced_motion_shows_nobody_on_the_way(self):
        self.look(1)
        meeting = self.meet()
        self.look(1)
        close_meeting(self.demo, meeting)
        self.look(5)
        self.look(10)
        before, out, _, back = self.page(reduced=True)
        self.assertEqual((out["inDoor"], out["gathered"], len(out["away"])), ([], 0, 4))
        self.assertEqual((back["away"], back["moving"], back["size"]), ([], 0, before["size"]))


if __name__ == "__main__":
    unittest.main()
