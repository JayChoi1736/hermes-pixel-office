import contextlib
import http.client
import io
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from office import tour as tours
from office.config import HERE
from office.server import App, LocalServer
from office.tests import Clock, PageCase
from office.tour import SCENES, TourServer, prepare


class TourCase(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(tours.remove, self.folder)
        self.tour, self.app = prepare(self.folder)
        self.story = self.tour.story
        self.clock = self.tour.demo.clock = self.app.records.clock = Clock(time.time())

    def state(self):
        return self.app.records.state()

    def play(self, scene):
        """What the page sees after each step of a scene."""
        seen = []
        for seconds in getattr(self.story, scene)():
            self.clock.sleep(seconds)
            self.tour.demo.keep_alive()
            seen.append(self.state())
        return seen


def handoffs(state):
    return [(event["kind"], event["from"], event["to"]) for event in state["replay"]]


class Scenes(TourCase):
    def test_every_scene_is_in_the_records(self):
        titles = lambda state, stage: [card["title"] for card in state["cards"] if card["stage"] == stage]
        seen = {(event["board"], event["event"]) for event in self.state()["replay"]}

        def new(state):
            fresh = [event for event in state["replay"] if (event["board"], event["event"]) not in seen]
            seen.update((event["board"], event["event"]) for event in fresh)
            return handoffs({"replay": fresh})

        first, papers, begun = self.play("wall")
        self.assertNotIn("[KITE-31] Count the reels", str(first))
        self.assertIn("[KITE-31] Count the reels", titles(papers, "waiting"))
        self.assertIn("[KITE-31] Count the reels", titles(begun, "development"))
        self.assertEqual(new(self.play("review")[-1]), [("review_requested", "maker", "checker")])
        self.assertEqual(new(self.play("returned")[-1]), [("changes_requested", "checker", "maker")])
        self.assertEqual(new(self.play("done")[-1]), [("completed", "checker", "")])
        self.assertEqual([sum(len(job["helpers"]) for job in state["jobs"]) for state in self.play("helpers")], [5, 0])
        station = lambda state: [stop["state"] for line in state["lines"] if line["name"] == "window-show" for stop in line["stations"]][:3]
        self.assertEqual([station(state) for state in self.play("runs")],
                         [["done", "development", "waiting"], ["done", "done", "development"], ["done", "done", "blocked"]])
        self.assertEqual([len(state["questions"]) for state in self.play("question")], [1, 0])
        self.assertEqual([len(state["signals"]["alerts"]) for state in self.play("alert")], [1, 0])
        self.assertEqual([state["signals"]["gauges"][1]["remaining_percent"] for state in self.play("gauges")], [15, 3, 82])
        self.assertEqual([[job.get("workshop") for job in state["jobs"] if job["profile"] == "lead"] for state in self.play("clothes")], [["changing"], []])
        meeting = [(len(state["meetings"][0]["statements"]), state["meetings"][0]["result"]) for state in self.play("meeting")]
        self.assertEqual((meeting[0], meeting[-1]), ((0, ""), (3, "yes: 2 of 3 for it")))
        self.assertGreaterEqual(len({"lead", "maker", "checker", "artist", "writer", "scout"} - {job["profile"] for job in self.play("idle")[-1]["jobs"]}), 3)
        self.assertEqual(new(self.play("replay")[-1]), [("completed", "artist", ""), ("review_requested", "maker", "checker")])

    def test_every_scene_can_be_played_again(self):
        for scene in SCENES:
            first, again = (self.play(scene) for _ in range(2))
            self.assertEqual(len(again[-1]["jobs"]), len(first[-1]["jobs"]), scene)
            self.assertEqual(len(again[-1]["questions"]), 0, scene)
        for scene in SCENES:            # the whole tour from the beginning
            self.play(scene)
        self.assertLess(len(self.state()["cards"]), 25)

    def test_the_view_goes_there_and_comes_back(self):
        views = {}
        for scene in SCENES:
            views[scene] = [self.story.view for _ in getattr(self.story, scene)()] + [self.story.view]
        self.assertEqual({scene for scene, seen in views.items() if set(seen) != {"office"}}, {"meeting", "replay"})
        self.assertEqual({view for seen in views.values() for view in seen}, {"office", "meeting", "away", "replay"})
        self.assertEqual({seen[-1] for seen in views.values()}, {"office"})


class Lengths(PageCase):
    def test_a_handoff_is_over_before_its_scene_ends(self):
        """Also if the page has looked for new records right before this one, and looks again two seconds later."""
        story = tours.Story(self.demo)
        story.opening()
        self.look(1)
        left = {}
        for name in ("review", "returned", "done"):
            scene = getattr(story, name)()
            self.clock.sleep(next(scene))
            left[name] = next(scene) - 2
            self.look()
        for name, step in zip(left, self.page(width=1440)[1:]):
            with self.subTest(name):
                self.assertTrue(step["files"])
                self.assertLess(step["lasted"], left[name] - 3)      # a real wall is wider than the one in this test, and a computer can be slow


class Buttons(TourCase):
    """A tour of short scenes: each takes a minute, so that only the buttons lead on."""

    def setUp(self):
        super().setUp()
        self.played = []

        def scene(name):
            def play():
                self.played.append(name)
                yield 60
                self.played.append(f"{name} rest")
            return play

        for name in SCENES:
            setattr(self.story, name, scene(name))
        thread = threading.Thread(target=self.tour.play)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.tour.close)

    def wait(self, **wanted):
        for _ in range(200):
            status = self.tour.status()
            if all(status[name] == value for name, value in wanted.items()) and not self.tour.wish:
                return status
            time.sleep(0.02)
        self.fail(f"{wanted} is not in {status}")

    def test_it_begins_with_the_first_visit(self):
        time.sleep(0.1)
        self.assertEqual(self.played, [])
        self.tour.visit()
        status = self.wait(scene="wall")
        self.assertEqual((status["number"], status["total"], status["paused"], status["ended"]), (1, 13, False, False))

    def test_next_and_again_write_the_rest_of_the_scene_first(self):
        self.tour.visit()
        self.tour.press("next")
        self.wait(scene="review")
        self.tour.press("again")
        self.wait(scene="review")
        self.assertEqual(self.played[:2], ["wall", "wall rest"])
        self.assertEqual(self.played[2:5], ["review", "review rest", "review"])

    def test_pause_holds_the_scene_and_next_goes_on(self):
        self.tour.visit()
        self.tour.press("pause")
        self.wait(scene="wall", paused=True)
        self.tour.press("pause")
        self.wait(scene="wall", paused=False)
        self.tour.press("pause")
        self.tour.press("next")
        self.wait(scene="review", paused=False)

    def test_the_end_stays_until_somebody_starts_over(self):
        self.tour.visit()
        for number in range(1, 14):
            self.wait(number=number, ended=False)
            self.tour.press("next")
        self.assertEqual(self.wait(ended=True)["scene"], "end")
        for wish in ("next", "pause"):
            self.tour.press(wish)
        self.wait(ended=True, paused=False)
        self.tour.press("again")
        self.wait(scene="wall", ended=False)


class Server(TourCase):
    def serve(self, server):
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_port

    def ask(self, port, method, path, body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        self.addCleanup(connection.close)
        connection.request(method, path, body, headers)
        answer = connection.getresponse()
        return answer.status, answer.read().decode()

    def test_only_the_tour_has_the_bar(self):
        port = self.serve(TourServer(self.app, self.tour, 0))
        status, page = self.ask(port, "GET", "/")
        self.assertEqual(status, 200)
        self.assertLess(page.index("tour.js"), page.index("office.js"))         # it forgets an old tour before the office looks
        for path in ("/tour.js", "/tour.css", "/away", "/state", "/office.js"):
            self.assertEqual(self.ask(port, "GET", path)[0], 200, path)
        self.assertEqual(json.loads(self.ask(port, "GET", "/tour")[1])["scene"], "wall")
        normal = self.serve(LocalServer(self.app, 0))
        self.assertNotIn("tour", self.ask(normal, "GET", "/")[1])
        for path in ("/tour", "/tour.js", "/tour.css", "/away"):
            self.assertEqual(self.ask(normal, "GET", path)[0], 404, path)
        self.assertEqual(self.ask(normal, "POST", "/tour/next", Origin=f"http://127.0.0.1:{normal}")[0], 405)

    def test_only_its_own_page_can_press_a_button(self):
        port = self.serve(TourServer(self.app, self.tour, 0))
        mine = {"Origin": f"http://127.0.0.1:{port}"}
        self.assertEqual(self.ask(port, "POST", "/tour/pause", Origin="http://example.com")[0], 403)
        self.assertEqual(self.ask(port, "POST", "/tour/pause")[0], 403)
        self.assertEqual(self.ask(port, "POST", "/tour/pause", b"x", **mine)[0], 400)
        for path in ("/state", "/tour", "/tour/", "/tour/stop"):
            self.assertEqual(self.ask(port, "POST", path, **mine)[0], 405, path)
        self.assertFalse(self.tour.paused)
        self.assertEqual(self.ask(port, "POST", "/tour/pause", **mine)[0], 200)
        self.assertTrue(self.tour.paused)


class Command(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "Windows has other signals")
    def test_ctrl_c_and_a_closed_terminal_delete_the_data(self):
        for sent in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with tempfile.TemporaryDirectory() as folder:
                process = subprocess.Popen([sys.executable, "-m", "office.demo", "--tour", "--port", "0"], cwd=HERE.parent, text=True,
                                           stdout=subprocess.PIPE, env={**os.environ, "TMPDIR": folder})
                address = process.stdout.readline().split()[-1]
                connection = http.client.HTTPConnection(address.partition("//")[2], timeout=10)
                connection.request("GET", "/tour")
                self.assertEqual(connection.getresponse().status, 200)
                connection.close()
                self.assertEqual(len(os.listdir(folder)), 1)
                process.send_signal(sent)
                self.assertEqual(process.wait(20), 0, sent)
                process.stdout.close()
                self.assertEqual(os.listdir(folder), [], sent)

    def test_a_port_in_use_leaves_nothing_behind(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch("tempfile.tempdir", folder), mock.patch("signal.signal"):
            with socket.create_server(("127.0.0.1", 0)) as other, contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(SystemExit, "is not free"):
                    tours.run(other.getsockname()[1], "en")
            self.assertEqual(os.listdir(folder), [])


@unittest.skipUnless(shutil.which("node"), "needs Node")
class Check(unittest.TestCase):
    """tour_check.mjs, which watches the tour in Chrome, must see what is wrong and leave nothing behind."""

    def run_script(self, name, *arguments, **environment):
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run(["node", str(HERE / "tests" / name), *arguments], capture_output=True, text=True, timeout=180,
                                  env={**os.environ, "PYTHON": sys.executable, "TMPDIR": folder, "TEMP": folder, **environment})
            self.assertEqual(os.listdir(folder), [], done.stdout + done.stderr)
        return done

    def test_it_finds_what_is_covered_or_cut_off_and_a_tour_without_an_end(self):
        done = self.run_script("tour_check_proof.mjs")
        if done.returncode == 77:
            self.skipTest("needs Chrome")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_a_failed_start_leaves_nothing_behind(self):
        for arguments, environment, message in ((["390x844", "--language", "fr"], {}, "Usage:"), (["390"], {}, "Usage:"),
                                                (["390x844"], {"PYTHON": "no-such-python"}, "the tour did not start"),
                                                (["390x844"], {"CHROME": sys.executable}, "Chrome has ended")):
            done = self.run_script("tour_check.mjs", *arguments, **environment)
            self.assertEqual(done.returncode, 1, arguments)
            self.assertIn(message, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
