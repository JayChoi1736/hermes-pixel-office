import hashlib
import http.client
import json
import re
import socket
import ssl
import stat
import threading
import time
import unittest
from urllib.parse import urlencode

from office import lan
from office.config import HERE, LANGUAGES
from office.server import COOKIE, FILES, App, LanServer, LocalServer
from office.tests import Clock, OfficeCase

PASSWORD = "paper moon over the cafe"


class ServerCase(OfficeCase):
    def serve(self, server):
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def ask(self, method, path, body=None, host=None, **headers):
        connection = self.connect()
        self.addCleanup(connection.close)
        connection.putrequest(method, path, skip_host=True)
        connection.putheader("Host", host or f"localhost:{self.server.server_port}")
        if body is not None:
            connection.putheader("Content-Length", str(len(body)))
        for name, value in headers.items():
            connection.putheader(name, value)
        connection.endheaders(body)
        answer = connection.getresponse()
        answer.text = answer.read().decode()
        return answer


class LocalPage(ServerCase):
    def setUp(self):
        super().setUp()
        self.server = self.serve(LocalServer(App(self.config, self.records), 0))

    def connect(self):
        return http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)

    def test_page_and_data_have_a_strict_policy(self):
        for path in ("/", "/office.js", "/scene.js", "/office.css", "/text", "/state", "/bot?profile=maker"):
            answer = self.ask("GET", path)
            self.assertEqual(answer.status, 200, path)
            self.assertIn("default-src 'none'; script-src 'self'", answer.headers["Content-Security-Policy"])
        self.assertEqual(json.loads(self.ask("GET", "/state").text)["residents"][0], {"profile": "lead", "name": "Olive"})

    def test_only_this_computer_by_name(self):
        for host in ("office.example.com", f"office.example.com:{self.server.server_port}", "localhost", "127.0.0.1:1"):
            self.assertEqual(self.ask("GET", "/state", host=host).status, 403, host)
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_view_only(self):
        for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"):
            self.assertEqual(self.ask(method, "/state", b"x").status, 405, method)
        self.assertEqual(self.ask("BREW", "/state").status, 501)
        self.assertEqual(self.ask("GET", "/state", b"GET /state HTTP/1.1").status, 400)
        self.assertEqual(self.ask("GET", "http://[").status, 400)

    def test_unknown_things_are_not_found(self):
        for path in ("/login", "/config.json", "/../config.json", "/%2e%2e/config.py", "/card?id=shop/none", "/card?id=../x/y", "/statement?meeting=a&id=b"):
            self.assertEqual(self.ask("GET", path).status, 404, path)


@unittest.skipUnless(hasattr(hashlib, "scrypt"), "this Python has no scrypt, so the phone page does not start")
class LanPage(ServerCase):
    settings = {"title": "Paper <Moon>", "lan": {"enabled": True, "hosts": ["localhost", "127.0.0.1"]}}

    def setUp(self):
        super().setUp()
        lan.Password(self.folder).store(PASSWORD)
        self.start()

    def start(self):
        self.server = self.serve(LanServer(App(self.config, self.records), 0))
        self.server.attempts = lan.Attempts(self.clock)
        self.server.sessions.clock = self.clock

    def connect(self):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(self.folder / "lan-cert.pem")
        return http.client.HTTPSConnection("localhost", self.server.server_port, timeout=5, context=context)

    def login(self, password, **headers):
        return self.ask("POST", "/login", urlencode({"password": password}).encode(), **headers)

    def test_nothing_but_the_login_form_without_a_session(self):
        self.assertEqual(self.ask("GET", "/").headers["Location"], "/login")
        for path in ("/state", "/text", *(set(FILES) - {"/"}), "/card?id=a/b", "/bot?profile=maker", "/statement?meeting=a&id=b", "/x"):
            answer = self.ask("GET", path)
            self.assertEqual((answer.status, answer.text), (401, "login needed"), path)
            self.assertEqual(self.ask("GET", path, Cookie=f"{COOKIE}=guess").status, 401, path)
        form = self.ask("GET", "/login")
        self.assertIn("Paper &lt;Moon&gt;", form.text)
        self.assertNotIn("script-src", form.headers["Content-Security-Policy"])

    def test_login_opens_the_office_for_thirty_days(self):
        answer = self.login(PASSWORD)
        self.assertEqual((answer.status, answer.headers["Location"]), (303, "/"))
        cookie = answer.headers["Set-Cookie"]
        for part in ("; Path=/", "; Max-Age=2592000", "; Secure", "; HttpOnly", "; SameSite=Strict"):
            self.assertIn(part, cookie)
        mine = {"Cookie": cookie.split(";")[0]}
        self.assertEqual(self.ask("GET", "/state", **mine).status, 200)
        self.assertEqual(self.ask("GET", "/state", Cookie=f"other[1]=a b; {mine['Cookie']}").status, 200)
        self.assertEqual(self.ask("GET", "/login", **mine).headers["Location"], "/")
        self.start()        # a restart does not log anyone out
        self.assertEqual(self.ask("GET", "/state", **mine).status, 200)
        self.assertNotIn(cookie.split("=")[1].split(";")[0], (self.folder / "lan-sessions.json").read_text())
        self.clock.sleep(lan.SESSION_SECONDS)
        self.assertEqual(self.ask("GET", "/state", **mine).status, 401)

    def test_a_new_password_logs_everyone_out(self):
        mine = {"Cookie": self.login(PASSWORD).headers["Set-Cookie"].split(";")[0]}
        old = self.server.password.edition()
        lan.Password(self.folder).store("another long password")
        self.assertEqual(self.ask("GET", "/state", **mine).status, 401)
        late = self.server.sessions.create(old)     # a login that was checked just before the change
        self.assertEqual(self.ask("GET", "/state", Cookie=f"{COOKIE}={late}").status, 401)
        self.assertEqual(self.login(PASSWORD).status, 403)
        self.assertEqual(self.login("another long password").status, 303)

    def test_guessing_is_slowed_down(self):
        self.assertEqual([self.login("wrong").status for _ in range(5)], [403] * 4 + [429])
        answer = self.login(PASSWORD)
        self.assertEqual((answer.status, answer.headers["Retry-After"]), (429, "61"))
        self.clock.sleep(61)
        self.assertEqual(self.login(PASSWORD).status, 303)

    def test_the_form_is_the_only_post_and_only_from_here(self):
        self.assertEqual(self.ask("POST", "/state", b"x").status, 405)
        self.assertEqual(self.login(PASSWORD, Origin="https://office.example.com").status, 403)
        self.assertEqual(self.login(PASSWORD, Origin=f"https://localhost:{self.server.server_port}").status, 303)
        self.assertEqual(self.login(PASSWORD, host=f"office.example.com:{self.server.server_port}").status, 403)
        self.assertEqual(self.login("x" * 5000).status, 413)

    def test_damaged_files_keep_the_door_closed(self):
        mine = {"Cookie": self.login(PASSWORD).headers["Set-Cookie"].split(";")[0]}
        for damage in ("", "[]", "{}", '{"sessions": [1]}', '{"salt": 5, "hash": null}', '{"salt": "zz"}'):
            (self.folder / "lan-sessions.json").write_text(damage)
            self.assertEqual(self.ask("GET", "/state", **mine).status, 401, damage)
        for damage in ("", "[]", '{"salt": 5, "hash": null}', '{"salt": "zz"}'):
            (self.folder / "lan-password.json").write_text(damage)
            self.server.attempts = lan.Attempts()
            self.assertEqual(self.login(PASSWORD).status, 403, damage)

    def test_one_device_cannot_use_up_all_connections(self):
        idle = [socket.create_connection(("127.0.0.1", self.server.server_port), timeout=5) for _ in range(lan.CLIENT_CONNECTIONS)]
        with self.assertRaises((ssl.SSLError, ConnectionError)):
            self.ask("GET", "/login")
        for connection in idle:
            connection.close()
        for _ in range(100):
            if not self.server.connections.open:
                break
            time.sleep(0.05)
        self.assertEqual(self.ask("GET", "/login").status, 200)

    def test_plain_http_gets_no_answer(self):
        with socket.create_connection(("127.0.0.1", self.server.server_port), timeout=5) as plain:
            plain.sendall(b"GET /login HTTP/1.1\r\nHost: localhost\r\n\r\n")
            try:
                answer = plain.recv(100)
            except ConnectionResetError:
                answer = b""
        self.assertNotIn(b"HTTP", answer)

    def test_a_public_client_is_turned_away_before_the_handshake(self):
        accept = self.server.get_request
        self.server.get_request = lambda: (accept()[0], ("203.0.113.9", 50000))
        with self.assertRaises((ssl.SSLError, ConnectionError)):
            self.ask("GET", "/login")

    def test_secrets_are_readable_by_the_owner_only(self):
        self.login(PASSWORD)
        files = sorted(self.folder.glob("lan-*"))
        self.assertEqual([p.name for p in files], ["lan-cert.pem", "lan-key.pem", "lan-password.json", "lan-sessions.json"])
        self.assertEqual({stat.S_IMODE(p.stat().st_mode) for p in files}, {0o600})
        self.assertNotIn(PASSWORD, "".join(p.read_text() for p in files))

    def test_the_certificate_is_kept_until_the_names_change(self):
        first = self.server.certificate.fingerprint()
        self.assertRegex(first, r"^([0-9A-F]{2}:){31}[0-9A-F]{2}$")
        same = lan.Certificate(self.folder, ["LOCALHOST", "127.0.0.1"])
        self.assertFalse(same.ensure())
        other = lan.Certificate(self.folder, ["localhost"])
        self.assertTrue(other.ensure())
        self.assertNotEqual(other.fingerprint(), first)


@unittest.skipUnless(hasattr(hashlib, "scrypt"), "this Python has no scrypt, so the phone page does not start")
class LanRules(OfficeCase):
    settings = LanPage.settings

    def test_no_start_without_a_password(self):
        with self.assertRaisesRegex(lan.LanError, "set-password"):
            LanServer(App(self.config, self.records), 0)
        with self.assertRaisesRegex(lan.LanError, "10 characters"):
            lan.Password(self.folder).store("too short")
        self.assertEqual(list(self.folder.glob("lan-*")), [])

    def test_private_addresses(self):
        def address(*parts):
            return ".".join(map(str, parts))

        for private in (address(10, 1, 2, 3), address(172, 16, 0, 1), address(172, 31, 255, 254), address(192, 168, 0, 7),
                        address(169, 254, 1, 1), address(127, 0, 0, 1)):
            self.assertTrue(lan.is_private_client(private), private)
        for public in ("8.8.8.8", "203.0.113.9", address(172, 32, 0, 1), address(192, 169, 0, 1), "100.64.0.1", "0.0.0.0",
                       "::1", "", "localhost"):
            self.assertFalse(lan.is_private_client(public), public)

    def test_guesses_from_many_clients_share_a_limit(self):
        clock = Clock()
        attempts = lan.Attempts(clock)
        for number in range(lan.ALL_TRIES):
            self.assertFalse(attempts.try_login(f"client {number}", lambda: "")[0])
        self.assertEqual(attempts.try_login("somebody new", lambda: "yes"), ("", 60))
        clock.sleep(60)
        self.assertEqual(attempts.try_login("somebody new", lambda: "yes"), ("yes", 0))


SCRIPTS = "".join(path.read_text(encoding="utf-8") for path in sorted((HERE / "web").glob("*.js")))


class Page(unittest.TestCase):
    def test_every_script_that_a_script_needs_is_served(self):
        self.assertLessEqual({f"/{name}" for name in re.findall(r'from "\./(\w+\.js)"', SCRIPTS)} | {"/office.js"}, set(FILES))
        self.assertTrue(all((HERE / "web" / name).is_file() for name, _ in FILES.values()))

    def test_every_text_exists_in_every_language(self):
        texts = {name: json.loads(path.read_text(encoding="utf-8")) for name, path in LANGUAGES.items()}
        english = texts["en"]
        for name, table in texts.items():
            self.assertEqual(sorted(table), sorted(english), name)
            for key, text in table.items():
                self.assertEqual(set(re.findall(r"\{\w+\}", text)), set(re.findall(r"\{\w+\}", english[key])), f"{name} {key}")
        used = set(re.findall(r"""["'`]((?:header|panel|card|team|stage|source|step|log|activity|run|stop|handoff|alerts|gauge|helper|meeting|tour)\.\w+)["'`]""", SCRIPTS))
        self.assertLessEqual(used, set(english))
        unused = {key for key in english if key not in used and not re.match(r"(stage|source|step|log|activity|login|stop|handoff|tour)\.|run\.(stalled|stopped)|alerts\.(warning|critical)|gauge\.(good|low|critical|old)$", key)}
        self.assertEqual(unused, set())

    def test_card_text_never_becomes_markup(self):
        self.assertNotRegex(SCRIPTS, r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\b")


if __name__ == "__main__":
    unittest.main()
