"""The two web servers: the local page without a password, and the optional HTTPS page for a phone.

Both only answer GET. The one exception is the login form of the phone page.
"""
from __future__ import annotations

import base64
import hashlib
import html
import json
import socketserver
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from . import lan
from .config import HERE, LANGUAGES, Config
from .records import Records

WEB = HERE / "web"
FILES = {"/": ("index.html", "text/html"), "/office.css": ("office.css", "text/css"),
         **{f"/{name}.js": (f"{name}.js", "text/javascript") for name in ("office", "page", "scene", "handoffs", "helpers", "lines", "meetings", "route", "rail", "signals")}}
COOKIE = "__Host-pixel-office"      # browsers accept a __Host- cookie only over HTTPS and only for this exact host
FORM_BYTES = 4096
PAGE_POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src data:; "
               "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


class App:
    """What both servers share: settings, texts, and a short-lived copy of the office state."""

    def __init__(self, config: Config, records: Records | None = None):
        self.config, self.records = config, records or Records(config)
        self.text = json.loads(LANGUAGES[config.language].read_text(encoding="utf-8"))
        self.lock, self.cached, self.cached_at = threading.Lock(), b"", 0.0

    def state(self):
        with self.lock:         # several open pages share one read per second
            if not self.cached or time.monotonic() - self.cached_at > 1:
                self.cached = json.dumps(self.records.state(), ensure_ascii=False).encode()
                self.cached_at = time.monotonic()
            return self.cached

    def answer(self, path, query):
        """(status, content type, body) for a GET that is allowed to see the office."""
        def first(name):
            return query.get(name, [""])[0]

        if path in FILES:
            name, kind = FILES[path]
            return 200, kind, (WEB / name).read_bytes()
        if path == "/state":
            return 200, "application/json", self.state()
        if path == "/text":
            data = {"title": self.config.title, "language": self.config.language, "text": self.text,
                    "conclusions": self.config.meetings.conclusions}
        elif path in ("/card", "/bot", "/statement"):
            try:
                data = (self.records.card(first("id")) if path == "/card"
                        else self.records.statement(first("meeting"), first("id")) if path == "/statement"
                        else {"activities": self.records.activities(first("profile"), query.get("session", []))})
            except sqlite3.Error:
                return 503, "text/plain", b"busy"
        else:
            data = None
        if data is None:
            return 404, "text/plain", b"not found"
        return 200, "application/json", json.dumps(data, ensure_ascii=False).encode()


class LocalHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version, sys_version = "pixel-office", ""
    timeout = 30        # an idle or stuck connection is closed

    def log_message(self, *arguments):
        pass

    def reply(self, status, kind, body, headers=(), policy=PAGE_POLICY):
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", policy)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def refuse(self, status, message, headers=()):
        self.close_connection = True
        self.reply(status, "text/plain", message.encode(), [("Connection", "close"), *headers])
        try:        # take in the unread rest of the request, or the browser may lose this answer
            self.connection.settimeout(1)
            self.rfile.read(min(max(0, int(self.headers.get("Content-Length") or 0)), 65536))
        except (OSError, ValueError):
            pass

    def known_host(self):
        return self.headers.get("Host", "").lower() in self.server.hosts

    def do_GET(self):
        if not self.known_host():
            return self.refuse(403, "unknown host")
        if self.headers.get("Content-Length", "0") != "0" or "Transfer-Encoding" in self.headers:
            return self.refuse(400, "a GET has no body")
        try:
            url = urlsplit(self.path)
        except ValueError:
            return self.refuse(400, "bad address")
        self.get(url.path, parse_qs(url.query))

    def get(self, path, query):
        self.reply(*self.server.app.answer(path, query))

    def not_allowed(self):
        if not self.known_host():
            return self.refuse(403, "unknown host")
        self.refuse(405, "view only", [("Allow", "GET")])

    do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_HEAD = do_CONNECT = do_TRACE = not_allowed


class LanHandler(LocalHandler):
    def logged_in(self):
        cookies = [part.strip().partition("=") for part in self.headers.get("Cookie", "").split(";")]
        token = next((value for name, _, value in cookies if name == COOKIE), "")
        return bool(token) and self.server.sessions.valid(token, self.server.password.edition())

    def get(self, path, query):
        if path == "/login":
            return self.go("/") if self.logged_in() else self.login_page(200, "")
        if self.logged_in():
            return super().get(path, query)
        if path == "/":
            return self.go("/login")
        self.refuse(401, "login needed")

    def go(self, place, headers=()):
        self.reply(303, "text/plain", b"", [("Location", place), *headers])

    def login_page(self, status, message, headers=()):
        text = self.server.app.text
        page = self.server.login_html
        for name, value in (("language", self.server.app.config.language), ("title", self.server.app.config.title),
                            ("password", text["login.password"]), ("enter", text["login.enter"]), ("message", message)):
            page = page.replace("{{" + name + "}}", html.escape(value))
        self.reply(status, "text/html", page.encode(), headers, self.server.login_policy)

    def do_POST(self):
        if not self.known_host() or self.path != "/login":
            return self.not_allowed()
        if self.headers.get("Origin") not in (None, f"https://{self.headers['Host'].lower()}"):
            return self.refuse(403, "foreign form")
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            length = -1
        if not 0 <= length <= FORM_BYTES:
            return self.refuse(413, "form too large")
        form = parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
        password, text = form.get("password", [""])[0], self.server.app.text
        edition, wait = self.server.attempts.try_login(
            self.client_address[0], lambda: self.server.password.check(password))
        if edition:
            token = self.server.sessions.create(edition)
            rules = f"Path=/; Max-Age={lan.SESSION_SECONDS}; Secure; HttpOnly; SameSite=Strict"
            return self.go("/", [("Set-Cookie", f"{COOKIE}={token}; {rules}")])
        if wait > 0:
            seconds = str(int(wait) + 1)
            return self.login_page(429, text["login.wait"].replace("{seconds}", seconds), [("Retry-After", seconds)])
        self.login_page(403, text["login.wrong"])


class OfficeServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, app: App, address, handler, names):
        self.app = app
        super().__init__(address, handler)
        self.hosts = {f"{name.lower()}:{self.server_port}" for name in names}

    def server_bind(self):
        # HTTPServer would also look up this computer's full name, which can take seconds.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], OSError):      # a browser that hung up or failed the handshake is not news
            super().handle_error(request, client_address)


class LocalServer(OfficeServer):
    def __init__(self, app: App, port=None):
        super().__init__(app, ("127.0.0.1", app.config.port if port is None else port), LocalHandler,
                         ("127.0.0.1", "localhost"))


class LanServer(OfficeServer):
    """The same office over HTTPS, for private-network clients that know the password."""

    def __init__(self, app: App, port=None):
        config = app.config
        self.password = lan.Password(config.folder)
        self.password.require()
        self.sessions, self.attempts = lan.Sessions(config.folder), lan.Attempts()
        self.connections = lan.Connections()
        self.certificate = lan.Certificate(config.folder, config.lan.hosts)
        self.new_certificate = self.certificate.ensure()
        self.tls = self.certificate.context()
        self.login_html = (WEB / "login.html").read_text(encoding="utf-8")
        style = self.login_html.split("<style>")[1].split("</style>")[0]
        digest = base64.b64encode(hashlib.sha256(style.encode()).digest()).decode()
        self.login_policy = (f"default-src 'none'; style-src 'sha256-{digest}'; img-src data:; form-action 'self'; "
                             "base-uri 'none'; frame-ancestors 'none'")
        super().__init__(app, ("0.0.0.0", config.lan.port if port is None else port), LanHandler, config.lan.hosts)

    def verify_request(self, request, client_address):
        return lan.is_private_client(client_address[0]) and self.connections.enter(client_address[0])

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.connections.leave(client_address[0])

    def finish_request(self, request, client_address):
        # The handshake runs in the connection's own thread, so that a silent client holds up nobody else.
        request.settimeout(10)
        with self.tls.wrap_socket(request, server_side=True) as secure:
            super().finish_request(secure, client_address)
