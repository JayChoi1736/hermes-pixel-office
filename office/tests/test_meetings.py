import json
import sqlite3
import unittest
from contextlib import closing

from office.config import ConfigError
from office.demo import close_meeting, meetings, open_meeting, open_talk, speak
from office.records import MASK, Records
from office.server import App
from office.tests import OfficeCase
from office.text import conclusion_of, gist, reference

MEETINGS = {"start": "[MEETING]", "result": "[MEETING RESULT]", "conclusion": "Conclusion:", "channel": "meeting-channel",
            "participants": {"guest-1": "maker", "guest-2": "checker", "guest-3": "artist"}}
SNOWFLAKE = "9" * 18


class CardMeetings(OfficeCase):
    settings = {"meetings": MEETINGS}

    def setUp(self):
        super().setUp()
        self.idea = self.demo.card("shop", "[KITE-7] A paper lantern", "scout", "triage")

    def meetings(self):
        return self.state()["meetings"]

    def only(self):
        [meeting] = self.meetings()
        return meeting

    def thread(self, profile, session):
        with closing(sqlite3.connect(self.folder / f"home/profiles/{profile}/state.db")) as db:
            return db.execute("SELECT thread_id FROM sessions WHERE id=?", (session,)).fetchone()[0]

    def test_no_place_is_anywhere_in_the_state(self):
        meetings = [open_meeting(self.demo, self.idea), open_talk(self.demo)]
        shown = json.dumps(self.state())
        for meeting in meetings:
            for profile, session in meeting["sessions"].items():
                self.assertIn(reference(profile, session), shown)
                self.assertNotIn(self.thread(profile, session), shown)
        self.assertNotIn("meeting-channel", shown)

    def test_a_meeting_in_progress(self):
        begin = self.clock()
        meeting = open_meeting(self.demo, self.idea)
        self.clock.sleep(30)
        speak(self.demo, meeting, "checker", "**Yes, one evening.** It is small.\n\nConclusion: owner decides")
        shown = self.only()
        said = shown.pop("statements")
        self.assertEqual({**shown, "id": ""}, {"id": "", "card": self.idea, "title": "[KITE-7] A paper lantern", "start": begin, "end": None,
                                               "result": "", "participants": ["maker", "checker", "artist"]})
        self.assertEqual([{**s, "id": ""} for s in said], [{"id": "", "who": "checker", "at": begin + 30, "gist": "Yes, one evening.",
                                                           "conclusion": "owner decides"}])

    def test_a_result_ends_it_and_it_stays_for_ten_minutes(self):
        meeting = open_meeting(self.demo, self.idea)
        self.clock.sleep(60)
        speak(self.demo, meeting, "maker")
        self.clock.sleep(60)
        close_meeting(self.demo, meeting, "yes: 1 of 3\nmore")
        end = self.clock()
        self.clock.sleep(60)
        self.demo.say("maker", meeting["sessions"]["maker"], "One more thing.")
        self.clock.sleep(539)
        shown = self.only()
        self.assertEqual((shown["end"], shown["result"], len(shown["statements"])), (end, "yes: 1 of 3", 1))
        self.clock.sleep(1)
        self.assertEqual(self.meetings(), [])

    def test_only_the_last_ended_meeting_stays_beside_those_that_go_on(self):
        cards = [self.demo.card("default", name, "scout", "triage") for name in ("one", "two", "three")]
        first, second, _ = [open_meeting(self.demo, card) for card in cards]
        close_meeting(self.demo, first)
        self.clock.sleep(5)
        close_meeting(self.demo, second)
        self.assertEqual([(m["title"], m["end"] is None) for m in self.meetings()], [("two", False), ("three", True)])

    def test_a_participant_that_never_answered_is_there_without_a_word(self):
        self.demo.comment(self.idea, "[MEETING] thread_id=quiet-thread participants=guest-1,guest-3,stranger-5")
        shown = self.only()
        self.assertEqual((shown["participants"], shown["statements"]), (["maker", "artist"], []))
        self.assertNotIn("stranger-5", json.dumps(self.state()))

    def test_without_a_result_it_is_over_after_six_hours(self):
        open_meeting(self.demo, self.idea)
        begin = self.clock()
        self.clock.sleep(6 * 3600 - 1)
        self.assertIsNone(self.only()["end"])
        self.clock.sleep(1)
        self.assertEqual(self.only()["end"], begin + 6 * 3600)
        self.clock.sleep(600)
        self.assertEqual(self.meetings(), [])

    def test_a_second_meeting_on_the_card_ends_the_first(self):
        open_meeting(self.demo, self.idea)
        self.clock.sleep(60)
        again = open_meeting(self.demo, self.idea)
        self.clock.sleep(60)
        close_meeting(self.demo, again, "no")
        self.assertEqual([(m["start"], m["end"], m["result"]) for m in self.meetings()], [(self.clock() - 60, self.clock(), "no")])

    def test_only_finished_answers_of_the_bots_are_statements(self):
        meeting = open_meeting(self.demo, self.idea)
        session = meeting["sessions"]["maker"]
        self.demo.on_profile("maker", *(("INSERT INTO messages (session_id, role, content, timestamp, finish_reason) VALUES (?,?,?,?,?)",
                                         (session, role, text, self.clock(), reason))
                                        for role, text, reason in (("user", "The question", None), ("assistant", "I look first", "tool_calls"),
                                                                   ("assistant", " ", "stop"), ("tool", "output", "stop"))))
        self.demo.chat("maker", "discord", "elsewhere", place="cafe-thread", parent="cafe")
        self.demo.say("maker", "elsewhere", "Another place.")
        self.assertEqual(self.only()["statements"], [])

    def test_the_full_text_comes_only_from_its_route(self):
        meeting = open_meeting(self.demo, self.idea)
        speak(self.demo, meeting, "maker", "Short.\nThe long story.\nConclusion: yes")
        shown = self.only()
        self.assertNotIn("long story", json.dumps(self.state()))
        [said] = shown["statements"]
        self.assertEqual(self.records.statement(shown["id"], said["id"]),
                         {"who": "maker", "at": self.clock(), "text": "Short.\nThe long story.\nConclusion: yes", "conclusion": "yes"})
        for wrong in ((shown["id"], "maker:999"), ("shop/none:1", said["id"]), ("", "")):
            self.assertIsNone(self.records.statement(*wrong))
        self.assertIsNone(Records(self.configure(), self.clock).statement(shown["id"], said["id"]))

    def test_no_place_in_the_text_of_a_card_leaves_the_server(self):
        self.demo.chat("artist", "discord", "elsewhere", place="cafe-7002", parent="cafe-7000")
        places = (SNOWFLAKE, "cafe-7002", "cafe-7000", "idea-thread-5", "meeting-channel")
        self.demo.signals(alerts=[{"id": "a", "kind": "job", "level": "warning", "title": "In cafe-7002", "detail": "", "since": None}])
        self.records = Records(self.configure(meetings=MEETINGS, replay=True, signals="home/signals.json"), self.clock)
        words = "A long title for a line of the railway, about " + ", ".join(places)
        card = self.demo.card("shop", words, "maker", tenant="run")
        self.demo.start(card, "maker")
        stuck = self.demo.card("shop", words, "scout", "blocked", tenant="run")
        self.demo.comment(stuck, "[QUESTION] Is idea-thread-5에서 or cafe-7002 right?")
        self.demo.finish_card(self.demo.card("shop", words, "maker"))
        self.demo.comment(stuck, "[MEETING] thread_id=idea-thread-5 participants=guest-1")
        self.demo.comment(stuck, "[MEETING RESULT] yes, " + "x" * 280 + " " + SNOWFLAKE)
        state = self.state()
        self.assertTrue(state["replay"] and state["handoffs"] and state["meetings"])
        self.assertIn(stuck, [shown["id"] for shown in state["cards"]])
        for shown in (state, self.records.card(card), self.records.card(stuck)):
            text = json.dumps(shown)
            for place in (*places, SNOWFLAKE[:6]):
                self.assertNotIn(place, text)
            self.assertIn("A long title for a line", text)

    def test_keys_and_ids_are_masked(self):
        meeting, key = open_meeting(self.demo, self.idea), "sk-" + "demo" * 6
        thread = self.thread("maker", meeting["sessions"]["maker"])
        speak(self.demo, meeting, "maker", f"<@guest-2> the key {key} is in <#{SNOWFLAKE}>, not in {thread} or meeting-channel.\nConclusion: {key}")
        self.clock.sleep(1)
        speak(self.demo, meeting, "checker", f"See {SNOWFLAKE} and <@{SNOWFLAKE}>.")
        shown = self.only()
        self.assertEqual([(s["gist"][:19], s["conclusion"]) for s in shown["statements"]], [("@Moss the key •••••", MASK), ("See •••••• and @….", "")])
        texts = [self.records.statement(shown["id"], s["id"]) for s in shown["statements"]]
        for secret in (key, SNOWFLAKE, thread, "meeting-channel", "guest-"):
            self.assertNotIn(secret, json.dumps([shown, texts]))

    def said(self, meeting, text):
        """What /state and /statement show of this answer."""
        self.clock.sleep(1)
        speak(self.demo, meeting, "maker", text)
        shown = self.only()
        said = shown["statements"][-1]
        return said, self.records.statement(shown["id"], said["id"])

    def test_a_long_statement_keeps_its_end(self):
        meeting, key = open_meeting(self.demo, self.idea), "sk-" + "demo" * 6
        for story in ("", "One more word about lanterns. " * 1000):
            with self.subTest(length=len(story)):
                text = f"It folds flat. {story}\nThe last reason.\nThe key is {{}}\nConclusion: yes"
                said, full = self.said(meeting, text.format(key))
                self.assertEqual((said["gist"], said["conclusion"]), ("It folds flat.", "yes"))
                self.assertEqual((full["text"], full["conclusion"]), (text.format(MASK), "yes"))

    def test_no_place_in_a_long_statement_splits_a_key_or_an_id(self):
        meeting = open_meeting(self.demo, self.idea)
        thread = self.thread("maker", meeting["sessions"]["maker"])
        for secret in ("sk-" + "demo" * 6, thread, SNOWFLAKE):
            for place in (20_000, 24_000):
                with self.subTest(secret=secret[:3], place=place):
                    before = ("word " * place)[:place - len(secret) // 2 - 1] + " "
                    _, full = self.said(meeting, f"{before}{secret} and more.\nConclusion: yes")
                    self.assertEqual(full["text"], f"{before}{MASK} and more.\nConclusion: yes")

    def test_a_place_that_gets_known_later_is_masked_in_an_old_statement(self):
        meeting = open_meeting(self.demo, self.idea)
        said, full = self.said(meeting, "Look into cafe-7002 first.")
        self.assertEqual((said["gist"], full["text"]), ("Look into cafe-7002 first.",) * 2)
        self.demo.chat("artist", "discord", "elsewhere", place="cafe-7002")
        shown = self.only()
        [said] = shown["statements"]
        self.assertEqual((said["gist"], self.records.statement(shown["id"], said["id"])["text"]), (f"Look into {MASK} first.",) * 2)

    def test_the_chat_of_a_participant_is_marked(self):
        self.demo.chat("maker", "discord", "cafe", place="cafe-7002")
        open_meeting(self.demo, self.idea)
        state = self.state()
        jobs = {job["profile"]: job for job in state["jobs"]}
        self.assertEqual(jobs["maker"]["meeting"], state["meetings"][0]["id"])
        self.assertEqual({chat["session"] == reference("maker", "cafe"): chat.get("meeting") for chat in jobs["maker"]["chats"]},
                         {True: None, False: state["meetings"][0]["id"]})

    def test_a_session_database_that_cannot_be_read_only_silences_its_bot(self):
        meeting = open_meeting(self.demo, self.idea)
        speak(self.demo, meeting, "maker")
        speak(self.demo, meeting, "artist")
        (self.folder / "home/profiles/maker/state.db").write_bytes(b"no database")
        self.assertEqual([s["who"] for s in self.only()["statements"]], ["artist"])
        with closing(sqlite3.connect(self.folder / "home/profiles/artist/state.db")) as db:
            db.execute("ALTER TABLE sessions DROP COLUMN thread_id")
        shown = self.only()
        self.assertEqual((shown["participants"], shown["statements"]), (["maker", "checker", "artist"], []))
        self.assertIn("artist", [job["profile"] for job in self.state()["jobs"]])

    def test_a_clock_that_was_set_back_shows_the_meeting_as_it_was(self):
        begin, meeting = self.clock(), open_meeting(self.demo, self.idea)
        self.clock.sleep(20)
        speak(self.demo, meeting, "maker")
        self.clock.sleep(20)
        speak(self.demo, meeting, "checker")
        close_meeting(self.demo, meeting)
        self.clock.now = begin + 30
        shown = self.only()
        self.assertEqual((shown["end"], [s["who"] for s in shown["statements"]]), (None, ["maker"]))
        self.clock.now = begin - 1
        self.assertEqual(self.meetings(), [])

    def test_the_thread_of_a_card_meeting_is_no_other_meeting_for_a_day(self):
        begin, meeting = self.clock(), open_meeting(self.demo, self.idea)
        close_meeting(self.demo, meeting)
        self.clock.now = begin + 24 * 3600 - 1
        speak(self.demo, meeting, "maker")
        self.assertEqual(self.meetings(), [])
        self.clock.sleep(1)
        self.assertEqual([(shown["card"], shown["start"]) for shown in self.meetings()], [(None, begin + 24 * 3600 - 1)])


class ChannelMeetings(OfficeCase):
    settings = {"meetings": {"channel": "meeting-channel", "conclusion": "Conclusion:"}}

    def meetings(self):
        return self.state()["meetings"]

    def test_a_meeting_without_a_card_ends_after_fifteen_silent_minutes(self):
        begin, talk = self.clock(), open_talk(self.demo)
        self.clock.sleep(600)
        speak(self.demo, talk, "scout")
        last = self.clock()
        self.clock.sleep(899)
        [shown] = self.meetings()
        self.assertEqual((shown["card"], shown["title"], shown["start"], shown["end"], sorted(shown["participants"])),
                         (None, "", begin, None, ["scout", "writer"]))
        self.assertEqual([s["who"] for s in shown["statements"]], ["scout"])
        self.clock.sleep(1)
        [ended] = self.meetings()
        self.assertEqual((ended["id"], ended["end"]), (shown["id"], last + 900))
        self.clock.sleep(600)
        self.assertEqual(self.meetings(), [])

    def test_a_clock_that_was_set_back_knows_no_later_talk(self):
        begin, talk = self.clock(), open_talk(self.demo)
        self.clock.sleep(5000)
        speak(self.demo, talk, "writer", "Back again.")
        self.clock.now = begin + 100
        self.assertEqual([(shown["start"], shown["end"], shown["statements"]) for shown in self.meetings()], [(begin, None, [])])
        self.clock.now = begin - 1
        self.assertEqual(self.meetings(), [])

    def test_a_record_without_a_time_is_left_out(self):
        talk = open_talk(self.demo)
        speak(self.demo, talk, "scout", "Hello.")
        self.demo.on_profile("scout", ("INSERT INTO messages (session_id, role, content) VALUES (?, 'user', 'When?')", (talk["sessions"]["scout"],)),
                             ("INSERT INTO sessions (id, source, thread_id, origin_json) VALUES ('odd', 'discord', 'odd-thread', ?)",
                              ('{"parent_chat_id": "meeting-channel"}',)))
        self.assertEqual([said["gist"] for said in self.meetings()[0]["statements"]], ["Hello."])

    def test_a_thread_that_people_come_back_to_is_a_new_meeting(self):
        talk = open_talk(self.demo)
        speak(self.demo, talk, "scout")
        speak(self.demo, talk, "writer")
        old = self.meetings()[0]["id"]
        self.clock.sleep(5000)
        speak(self.demo, talk, "writer", "Back again.")
        [shown] = self.meetings()
        self.assertNotEqual(shown["id"], old)
        self.assertEqual((shown["start"], shown["participants"], [s["gist"] for s in shown["statements"]]),
                         (self.clock(), ["writer"], ["Back again."]))

    def test_two_talks_from_the_same_moment_are_told_apart(self):
        talks = [open_talk(self.demo), open_talk(self.demo)]
        for talk, text in zip(talks, ("First thread.", "Second thread.")):
            speak(self.demo, talk, "writer", text)
        state = self.state()
        ids = {m["statements"][0]["gist"]: m["id"] for m in state["meetings"]}
        self.assertEqual(len(set(ids.values())), 2)
        for talk, text in zip(talks, ("First thread.", "Second thread.")):
            [shown] = [m for m in state["meetings"] if m["id"] == ids[text]]
            self.assertEqual(self.records.statement(shown["id"], shown["statements"][0]["id"])["text"], text)
            mine = {reference(*place) for place in talk["sessions"].items()}
            marks = {chat["meeting"] for job in state["jobs"] for chat in job["chats"] if chat["session"] in mine}
            self.assertEqual(marks, {shown["id"]})
        self.clock.sleep(60)
        speak(self.demo, talks[0], "scout")
        self.assertEqual({m["id"] for m in self.meetings()}, set(ids.values()))

    def test_nobody_leaves_a_meeting_that_goes_on(self):
        begin, talks = self.clock(), [open_talk(self.demo), open_talk(self.demo)]
        for talk in talks:
            speak(self.demo, talk, "scout", "Hello.")
            speak(self.demo, talk, "writer", "Good morning.")
        ids = {meeting["id"] for meeting in self.meetings()}
        for text in ("Ten.", "Twenty."):
            self.clock.sleep(600)
            for talk in talks:
                speak(self.demo, talk, "scout", text)
        for at in (24 * 60 + 59, 25 * 60, 34 * 60 + 59):
            self.clock.now = begin + at
            shown = self.meetings()
            self.assertEqual({meeting["id"] for meeting in shown}, ids, at)
            for meeting in shown:
                self.assertEqual((meeting["start"], meeting["end"], meeting["participants"], [s["gist"] for s in meeting["statements"]]),
                                 (begin, None, ["scout", "writer"], ["Hello.", "Good morning.", "Ten.", "Twenty."]), at)
        self.clock.now = begin + 35 * 60
        [last] = self.meetings()
        self.assertIn(last["id"], ids)
        self.assertEqual((last["end"], len(last["participants"]), len(last["statements"])), (begin + 35 * 60, 2, 4))

    def test_a_long_tool_is_no_silence(self):
        begin, talk = self.clock(), open_talk(self.demo, ("scout",))
        session = talk["sessions"]["scout"]
        self.demo.call("scout", session, "terminal")
        old = self.meetings()[0]["id"]
        for _ in range(20):
            self.clock.sleep(60)
            self.demo.on_profile("scout", ("UPDATE sessions SET last_activity_at=? WHERE id=?", (self.clock(), session)))
            [shown] = self.meetings()
            self.assertEqual((shown["id"], shown["start"], shown["end"]), (old, begin, None))
        self.demo.tool("scout", session, "terminal")
        speak(self.demo, talk, "scout")
        [shown] = self.meetings()
        self.assertEqual((shown["id"], shown["start"], len(shown["statements"])), (old, begin, 1))

    def test_a_question_that_is_older_than_its_session_does_not_move_the_start(self):
        begin, talk = self.clock(), open_talk(self.demo, ("scout",))
        before = self.meetings()
        self.demo.on_profile("scout", ("INSERT INTO messages (session_id, role, content, timestamp) VALUES (?,'user','Hello?',?)",
                                       (talk["sessions"]["scout"], begin - 4)))
        self.assertEqual(self.meetings(), before)

    def status(self, talk, profile):
        self.demo.on_profile(profile, ("UPDATE sessions SET last_activity_at=? WHERE id=?", (self.clock(), talk["sessions"][profile])))

    def test_activity_after_a_silence_is_a_new_meeting_before_anything_is_stored(self):
        begin, talk = self.clock(), open_talk(self.demo)
        speak(self.demo, talk, "scout", "Opening.")
        first = self.meetings()[0]["id"]
        self.clock.sleep(1199)
        self.assertEqual([(m["id"], m["end"]) for m in self.meetings()], [(first, begin + 900)])       # only silence so far
        self.clock.sleep(1)
        self.status(talk, "scout")
        ended, again = self.meetings()
        self.assertEqual((ended["id"], ended["end"], len(ended["statements"])), (first, begin + 900, 1))
        self.assertEqual((again["start"], again["end"], again["participants"], again["statements"]), (begin + 1200, None, ["scout"], []))
        [job] = [job for job in self.state()["jobs"] if job["profile"] == "scout"]
        self.assertEqual(job["meeting"], again["id"])
        for _ in range(20):         # the status line moves on, and the meeting stays the same one
            self.clock.sleep(60)
            self.status(talk, "scout")
            self.assertEqual([(m["id"], m["start"]) for m in self.meetings() if m["end"] is None], [(again["id"], begin + 1200)])
        session = talk["sessions"]["scout"]
        self.demo.on_profile("scout", ("INSERT INTO messages (session_id, role, content, timestamp) VALUES (?,'user','Hello?',?)",
                                       (session, begin + 1196)))        # the question is stored late
        self.demo.say("scout", session, "I am back.")
        [shown] = self.meetings()
        self.assertEqual((shown["id"], shown["start"], [s["gist"] for s in shown["statements"]]), (again["id"], begin + 1200, ["I am back."]))
        self.assertEqual(self.records.statement(shown["id"], shown["statements"][0]["id"])["text"], "I am back.")
        self.clock.sleep(900)
        self.assertEqual([(m["id"], m["end"]) for m in self.meetings()], [(again["id"], self.clock())])

    def test_the_last_meeting_stays_beside_the_next_one_in_its_thread(self):
        begin, talk = self.clock(), open_talk(self.demo)
        speak(self.demo, talk, "scout", "Before.")
        self.clock.sleep(900)
        speak(self.demo, talk, "scout", "After.")
        self.assertEqual([(m["start"], m["end"], m["participants"], [s["gist"] for s in m["statements"]]) for m in self.meetings()],
                         [(begin, begin + 900, ["scout", "writer"], ["Before."]), (begin + 900, None, ["scout"], ["After."])])

    def test_an_answer_that_is_stored_twice_is_one_statement(self):
        talk = open_talk(self.demo)
        speak(self.demo, talk, "scout", "Once.")
        before = self.meetings()
        speak(self.demo, talk, "scout", "Once.")        # Hermes copies old messages when it shortens a long chat
        self.assertEqual(self.meetings(), before)

    def test_no_name_of_a_session_gives_its_place_away(self):
        places = [("thread-71", "chat-81"), ("thread-72", "chat-82")]
        for thread, chat in places:
            for profile in ("scout", "writer"):
                session = f"{thread}:{chat}:meeting-channel:{profile}"
                self.demo.chat(profile, "discord", session, place=thread, parent="meeting-channel")
                self.demo.on_profile(profile, ("UPDATE sessions SET chat_id=? WHERE id=?", (chat, session)),
                                     ("INSERT INTO sessions (id, source, parent_session_id, started_at, last_activity_at) VALUES (?,'subagent',?,?,?)",
                                      (f"helper:{session}", session, self.clock(), self.clock())))
                self.demo.tool(profile, session, "patch" if thread == "thread-71" else "terminal")
                self.demo.say(profile, session, f"{profile} {thread[-2:]}. More of it.")
        card = self.demo.card("shop", "one", "maker")
        self.demo.start(card, "maker")
        app = App(self.config, self.records)
        text = app.state().decode()
        for place in ("meeting-channel", *(place for pair in places for place in pair)):
            self.assertNotIn(place, text)

        def ask(path, **query):
            status, _, body = app.answer(path, {name: [value] for name, value in query.items()})
            self.assertEqual(status, 200)
            return json.loads(body)

        state = json.loads(text)
        jobs = {job["profile"]: job for job in state["jobs"]}
        self.assertEqual(len({helper["id"] for profile in ("scout", "writer") for helper in jobs[profile]["helpers"]}), 4)
        self.assertEqual([m["participants"] for m in state["meetings"]], [["scout", "writer"]] * 2)
        for meeting in state["meetings"]:
            number = meeting["statements"][0]["gist"][-3:-1]
            for said in meeting["statements"]:
                self.assertEqual(ask("/statement", meeting=meeting["id"], id=said["id"])["text"], f"{said['who']} {number}. More of it.")
                [chat] = [chat for chat in jobs[said["who"]]["chats"] if chat["meeting"] == meeting["id"]]
                self.assertEqual([step["activity"] for step in ask("/bot", profile=said["who"], session=chat["session"])["activities"]],
                                 ["write" if number == "71" else "run"])
        self.assertEqual(ask("/bot", profile="scout", session="thread-71:chat-81:meeting-channel:scout"), {"activities": []})
        self.assertEqual(ask("/bot", profile="maker", session=jobs["scout"]["session"]), {"activities": []})
        self.assertEqual(len(ask("/bot", profile="scout")["activities"]), 1)
        self.demo.work(card, "read_file")
        self.assertEqual([step["activity"] for step in ask("/bot", profile="maker", session=jobs["maker"]["session"])["activities"]], ["read"])

    def test_other_places_are_no_meeting_and_no_place_leaves_the_server(self):
        self.demo.chat("maker", "discord", "cafe", place="cafe-thread", parent="cafe-7002")
        self.demo.chat("maker", "discord", "alone", place="meeting-channel")
        self.assertEqual(self.meetings(), [])
        open_talk(self.demo)
        shown = json.dumps(self.state()["meetings"])
        self.assertNotIn("meeting-thread", shown)
        self.assertNotIn("meeting-channel", shown)

    def test_the_thread_of_a_card_meeting_is_not_a_second_meeting(self):
        self.records = Records(self.configure(meetings=MEETINGS), self.clock)
        meeting = open_meeting(self.demo, self.demo.card("shop", "idea", "scout", "triage"))
        speak(self.demo, meeting, "maker")
        self.assertEqual(len(self.meetings()), 1)
        close_meeting(self.demo, meeting)
        self.clock.sleep(601)
        self.assertEqual(self.meetings(), [])
        (self.folder / "home/kanban/boards/shop/kanban.db").write_bytes(b"no database")
        self.assertEqual(self.meetings(), [])


class Texts(unittest.TestCase):
    def test_the_gist_is_the_first_plain_sentence(self):
        for text, first in (("One. Two.", "One."), ("# Title\n\n**Bold title**\n\n- The *first* `point`, see [this](https://example.com). More", "The first point, see this."),
                            ("Reasons:\n1. It fits version 1.2 well! Yes", "It fits version 1.2 well!"), ("**좋습니다. 하나면 됩니다.** 끝", "좋습니다."),
                            ("```\ncode\n```\n| a | b |\n|---|---|\n> Quoted words", "Quoted words"), ("Conclusion: yes\nBecause.", "Because."),
                            ("Conclusion: yes", "Conclusion: yes"), ("# Only a title", "Only a title"), ("```\ncode", ""), ("", ""),
                            ("snake_case and 2*3*4 stay", "snake_case and 2*3*4 stay"), ("<b>x</b>", "<b>x</b>")):
            self.assertEqual(gist(text, "Conclusion:"), first, text)
        for text, first in (("First line of a\nwrapped sentence. Second sentence.", "First line of a wrapped sentence."),
                            ("> Quoted and\n> wrapped. More", "Quoted and wrapped."), ("- A **bold\n  point** here\n- Next", "A bold point here"),
                            ("No full stop\n\nNext", "No full stop"), ("No full stop\nConclusion: yes", "No full stop"),
                            ("It fits. The\nreasons:\n- one", "It fits."), ("Reasons:\nIt is\nsmall.", "It is small."),
                            ("**Title**\nIt is\nsmall.", "It is small."), ("# Title\nIt is\nsmall.", "It is small."),
                            ("One line  \nAnother line", "One line"), ("Words\n```\ncode\n```\nmore", "Words")):
            self.assertEqual(gist(text, "Conclusion:"), first, text)
        for text, first in (("첫 문장입니다.다음 문장입니다.", "첫 문장입니다."), ("**좋습니다.**다음 문장", "좋습니다."), ("될까요?네, 됩니다.", "될까요?"),
                            ("It fits.Next one.", "It fits."), ("It fits!Next one.", "It fits!"), ("はい。次です。", "はい。"),
                            ("(작습니다.)다음 문장", "(작습니다."), ("좋습니다.API를 씁니다.", "좋습니다."),
                            ("버전 1.2와 notes.txt를 봅니다.끝", "버전 1.2와 notes.txt를 봅니다."), ('"왜?"라고 물었습니다.네', '"왜?"라고 물었습니다.'),
                            ("Call `fmt.Println` or `a. b` first.Then stop.", "Call fmt.Println or a. b first."),
                            ("See https://example.com/a?Query=1.Two for it. More", "See https://example.com/a?Query=1.Two for it."),
                            ("See https://example.com/a. More", "See https://example.com/a."), ("1.첫째 항목입니다.둘째", "1.첫째 항목입니다.")):
            self.assertEqual(gist(text, "Conclusion:"), first, text)
        self.assertEqual(gist("word\n" * 40), ("word " * 40)[:79].rstrip() + "…")
        self.assertEqual(gist("word " * 40), ("word " * 40)[:79].rstrip() + "…")
        self.assertLessEqual(len(gist("a" * 5000)), 80)

    def test_the_conclusion_is_what_follows_the_mark_on_the_last_such_line(self):
        for text, word in (("Conclusion: no\nx\nConclusion: yes", "yes"), ("**Conclusion:** owner decides.", "owner decides"),
                           ("- Conclusion: **yes** — it fits", "yes"), ("No Conclusion: here", ""), ("Conclusion:", "")):
            self.assertEqual(conclusion_of(text, "Conclusion:"), word, text)
        self.assertEqual(conclusion_of("Conclusion: yes", ""), "")


class Off(OfficeCase):
    def test_without_the_settings_nothing_is_added(self):
        open_meeting(self.demo, self.demo.card("shop", "idea", "scout", "triage"))
        self.demo.signals()
        state = self.state()
        self.assertEqual(set(state), {"now", "stages", "boards", "cards", "jobs", "handoffs", "cursors", "questions", "lines", "residents", "lead"})
        self.assertNotIn("meeting", state["jobs"][0])
        self.assertNotIn("meeting", state["jobs"][0]["chats"][0])

    def test_mistakes_are_named(self):
        for settings in ({"start": "[MEETING]"}, {"conclusion": "Conclusion:"}, {"channel": "a", "participants": {"guest-1": 7}}, {"room": "a"}):
            with self.assertRaisesRegex(ConfigError, "meetings"):
                self.configure(meetings=settings)


class Demo(OfficeCase):
    settings = {"meetings": MEETINGS}

    def test_the_running_day_holds_a_meeting_with_and_without_a_card(self):
        kinds, play = set(), meetings(self.demo)
        for _ in range(16):
            self.clock.sleep(next(play))
            kinds |= {(bool(m["card"]), m["end"] is None, len(m["statements"])) for m in self.state()["meetings"]}
        self.assertLessEqual({(True, True, 0), (True, True, 3), (True, False, 3), (False, True, 2)}, kinds)


if __name__ == "__main__":
    unittest.main()
