import unittest

from office.tests import PageCase

TOOLS = ("web_search", "read_file", "terminal", "patch", "", "vision_analyze")
SAY = ["Researching", "Reading code", "Running a command", "Writing code", "Thinking", "Viewing an image"]


class Helpers(PageCase):
    """The player itself compares the drawn figures, the labels and "+N" with the state in every frame, and looks for figures that overlap."""

    def send_out(self, card, *tools):
        self.demo.work(card, "delegate_task")
        found = []
        for tool in tools:
            self.clock.sleep(0.01)
            found.append(self.demo.helper(card, tool))
        return found

    def end(self, *helpers):
        for profile, session in helpers:
            self.demo.end_session(profile, session)

    def test_three_are_visible_and_the_others_are_behind_a_number(self):
        for number, more in ((0, ""), (1, ""), (3, ""), (6, "+3")):
            card = self.work(f"kite {number}")
            self.look(1)
            self.send_out(card, *TOOLS[:number])
            self.look(10)
            after = self.page()[1]
            if number:
                self.assertEqual(after["helpers"][card], {"says": SAY[:min(3, number)], "more": more,
                                                         "parent": f"Working with subagents · {number}", "below": f"kite {number}"})
            else:
                self.assertNotIn(card, after["helpers"])

    def test_they_walk_out_and_back_and_the_next_one_takes_the_place(self):
        card = self.work()
        self.look(1)
        helpers = self.send_out(card, *TOOLS)
        self.look(10)
        self.look(5)
        self.end(helpers[1], helpers[4])
        self.look(10)
        self.end(*helpers)
        self.look(10)
        self.look(5)
        _, out, rest, back, home, empty = self.page()
        self.assertEqual([step["walked"] for step in (out, rest, back, home, empty)], [True, False, True, True, False])
        self.assertEqual((back["helpers"][card]["says"], back["helpers"][card]["more"]), (["Researching", "Writing code", "Running a command"], "+1"))
        self.assertEqual([step["figures"] for step in (out, back, home)], [3, 3, 0])
        self.assertEqual(empty["helpers"], {})

    def test_the_number_stays_while_their_parent_does_something_else(self):
        card = self.work()
        helpers = self.send_out(card, *TOOLS[:4])
        self.look(1)
        self.demo.work(card, "patch")
        self.look(1)
        self.end(*helpers)
        self.look(10)
        alone, both, after = self.page()
        self.assertEqual([step["helpers"][card][key] for step in (alone, both) for key in ("parent", "below")],
                         ["Working with subagents · 4", "kite", "Working with subagents · 4", "Writing code"])
        self.assertEqual(after["helpers"], {})

    def test_they_bring_the_slip_back_when_the_job_ends_with_them(self):
        ends = {"done": self.demo.complete, "handed over": self.send, "blocked": lambda card: self.demo.block(card, "[BLOCKED] no paint")}
        for others in (0, 1):
            for name, finish in ends.items():
                with self.subTest(name, others=others):
                    kept = [self.work(f"other {number}") for number in range(others)]
                    card = self.work()
                    helpers = self.send_out(card, *TOOLS[:4])
                    self.look(5)
                    self.end(*helpers)
                    finish(card)
                    self.look(30)
                    before, after = self.page()
                    self.assertEqual((before["figures"], after["figures"], after["slips"], after["moving"]), (3, 0, 1, 0))
                    for other in kept + [card] * (name == "handed over"):
                        self.demo.complete(other)

    def test_jobs_without_a_seat_count_too(self):
        cards = [self.work(f"kite {number}") for number in range(14)]
        self.look(1)
        for card in cards:
            self.send_out(card, *TOOLS[:4])
        self.look(12)
        self.assertEqual(self.page()[-1]["figures"], 36)

    def test_whoever_is_there_when_the_page_opens_does_not_walk(self):
        self.send_out(self.work(), *TOOLS)
        self.look(5)
        self.assertEqual([(step["walked"], step["figures"]) for step in self.page()], [(False, 3)])

    def test_reduced_motion_shows_them_in_place(self):
        card = self.work()
        self.look(1)
        helpers = self.send_out(card, *TOOLS[:4])
        self.look(1)
        self.end(*helpers[:2])
        self.look(1)
        self.assertEqual([(step["walked"], step["figures"]) for step in self.page(reduced=True)], [(False, 0), (False, 3), (False, 2)])

    def test_nobody_else_moves(self):
        for width in (390, 1280, 1440):
            cards = [self.work(f"kite {number}") for number in range(10)]
            self.look(1)
            helpers = [self.send_out(card, *TOOLS[:1 + number % 6]) for number, card in enumerate(cards)]
            self.look(12)
            for group in helpers:
                self.end(*group[::2])
            self.look(12)
            self.end(*(helper for group in helpers for helper in group))
            self.look(12)
            steps = self.page(width)
            for step in steps:
                self.assertEqual((step["desks"], step["areas"]), (steps[0]["desks"], steps[0]["areas"]))
            self.assertEqual(steps[-1]["figures"], 0)
            for card in cards:
                self.demo.complete(card)

    def test_beside_a_handoff_of_the_same_bot(self):
        for width in (390, 1440):
            busy, card = self.work("busy"), self.work()
            self.look(1)
            helpers = self.send_out(busy, *TOOLS[:3]) + self.send_out(card, *TOOLS[:2])
            self.look(0.5)
            self.end(*helpers[:2])
            self.send(card)
            self.look(3)
            self.end(helpers[2], *helpers[3:])
            self.give_back(card)
            self.look(30)
            last = self.page(width)[-1]
            self.assertEqual((last["figures"], last["moving"], last["files"][-1]), (0, 0, "maker walks with returned"))
            self.demo.complete(busy)
            self.demo.complete(card)


if __name__ == "__main__":
    unittest.main()
