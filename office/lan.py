"""What the phone listener needs: certificate, password, login limits, sessions, and who may connect at all.

Everything secret lives in files next to the settings file, readable by the owner only.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import ssl
import subprocess
import tempfile
import threading
import time
from pathlib import Path

MIN_PASSWORD = 10
SESSION_SECONDS = 30 * 24 * 3600
MAX_SESSIONS = 50
CLIENT_TRIES, ALL_TRIES, WAIT_SECONDS = 5, 20, 60
CERTIFICATE_DAYS = 800      # phones refuse certificates that are valid for more than 825 days
SCRYPT = {"n": 2 ** 15, "r": 8, "p": 1}

# (first address, prefix length): the three home and office ranges, link-local, and this computer.
PRIVATE_NETWORKS = [ipaddress.IPv4Network(net) for net in (
    (0x0A000000, 8), (0xAC100000, 12), (0xC0A80000, 16), (0xA9FE0000, 16), (0x7F000000, 8))]


class LanError(Exception):
    """The phone listener cannot start. The message is meant for the person who runs it."""


def is_private_client(address):
    try:
        ip = ipaddress.IPv4Address(address)
    except ValueError:
        return False
    return any(ip in network for network in PRIVATE_NETWORKS)


def write_private(path: Path, text):
    """Replace a file in one step. It is readable by the owner only from its first moment."""
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name)     # mkstemp creates it with mode 600
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(text)
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise


class Password:
    def __init__(self, folder: Path):
        self.path = folder / "lan-password.json"

    def require(self):
        """The phone page must not start without a password that this Python can check."""
        self._need_scrypt()
        if not self.path.is_file():
            raise LanError("No password is set yet. Run the set-password command first.")
        self.path.chmod(0o600)

    def store(self, password):
        self._need_scrypt()
        if len(password) < MIN_PASSWORD:
            raise LanError(f"The password needs at least {MIN_PASSWORD} characters.")
        salt = secrets.token_bytes(16)
        found = self._hash(password, salt, SCRYPT)
        write_private(self.path, json.dumps({**SCRYPT, "salt": salt.hex(), "hash": found.hex()}))

    def matches(self, password):
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            found = self._hash(password, bytes.fromhex(saved["salt"]), saved)
            return hmac.compare_digest(found, bytes.fromhex(saved["hash"]))
        except (OSError, ValueError, KeyError):
            return False

    @staticmethod
    def _need_scrypt():
        if not hasattr(hashlib, "scrypt"):
            raise LanError("This Python has no scrypt. Use one built with OpenSSL, for example from python.org.")

    @staticmethod
    def _hash(password, salt, cost):
        return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=cost["n"], r=cost["r"], p=cost["p"],
                              maxmem=256 * cost["n"] * cost["r"], dklen=32)


class Sessions:
    """Logged-in browsers. The file holds only hashes of the cookies, so reading it does not log anyone in."""

    def __init__(self, folder: Path, clock=time.time):
        self.path, self.clock, self.lock = folder / "lan-sessions.json", clock, threading.Lock()

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return {key: until for key, until in data.items() if until > self.clock()}
        except (OSError, ValueError, AttributeError, TypeError):
            return {}

    @staticmethod
    def _key(token):
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def create(self):
        token = secrets.token_urlsafe(32)
        with self.lock:
            kept = sorted(self._load().items(), key=lambda item: item[1])[-(MAX_SESSIONS - 1):]
            write_private(self.path, json.dumps({**dict(kept), self._key(token): self.clock() + SESSION_SECONDS}))
        return token

    def valid(self, token):
        key = self._key(token)
        return any([hmac.compare_digest(key, known) for known in self._load()])

    def forget_all(self):
        with self.lock:
            write_private(self.path, "{}")


class Attempts:
    """Slows down guessing: per client, and over all clients together."""

    def __init__(self, clock=time.monotonic):
        self.clock, self.lock = clock, threading.Lock()
        self.wrong = {}         # client -> times of its latest wrong tries

    def try_login(self, client, check):
        """(accepted, seconds to wait). `check` runs only when this client may try now, one at a time."""
        with self.lock:
            now = self.clock()
            wait = self._wait(client, now)
            if wait > 0:
                return False, wait
            if check():
                self.wrong.pop(client, None)
                return True, 0
            self.wrong.setdefault(client, []).append(now)
            return False, self._wait(client, now)

    def _wait(self, client, now):
        # A client's tries count until it has been quiet for the waiting time.
        self.wrong = {who: times for who, times in self.wrong.items() if now - times[-1] < WAIT_SECONDS}
        mine = self.wrong.get(client, ())
        if len(mine) >= CLIENT_TRIES:
            return mine[-1] + WAIT_SECONDS - now
        recent = sorted(at for times in self.wrong.values() for at in times if now - at < WAIT_SECONDS)
        return recent[-ALL_TRIES] + WAIT_SECONDS - now if len(recent) >= ALL_TRIES else 0


class Certificate:
    def __init__(self, folder: Path, hosts):
        self.cert, self.key = folder / "lan-cert.pem", folder / "lan-key.pem"
        self.hosts = [host.lower() for host in hosts]

    def ensure(self):
        """Make a certificate if there is none for these hosts. Returns True when a new one was made."""
        if self.key.is_file() and self._fits():
            for path in (self.cert, self.key):
                path.chmod(0o600)
            return False
        names = ",".join(f"{'IP' if re.fullmatch(r'[0-9.]+', host) else 'DNS'}:{host}" for host in self.hosts)
        settings = ("[req]\nprompt=no\ndistinguished_name=who\nx509_extensions=web\n[who]\nCN=Pixel Office\n[web]\n"
                    "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
                    f"extendedKeyUsage=serverAuth\nsubjectAltName={names}\n")
        with tempfile.TemporaryDirectory(dir=self.cert.parent) as folder:      # mode 700, same disk
            config, cert, key = (Path(folder) / name for name in ("openssl.cnf", "cert.pem", "key.pem"))
            config.write_text(settings, encoding="ascii")
            self._openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-sha256", "-days", str(CERTIFICATE_DAYS),
                          "-config", str(config), "-keyout", str(key), "-out", str(cert))
            for made, path in ((key, self.key), (cert, self.cert)):
                made.chmod(0o600)
                os.replace(made, path)
        return True

    def _fits(self):
        if not self.cert.is_file():
            return False
        try:
            text = self._openssl("x509", "-in", str(self.cert), "-noout", "-text", "-checkend", str(24 * 3600))
        except LanError:
            return False
        names = {name.lower() for name in re.findall(r"(?:DNS|IP Address):([^\s,]+)", text)}
        return names == set(self.hosts)

    @staticmethod
    def _openssl(*arguments):
        try:
            return subprocess.run(["openssl", *arguments], check=True, capture_output=True, text=True, timeout=60).stdout
        except FileNotFoundError:
            raise LanError("The openssl command is missing. It is needed once, to make the certificate.") from None
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            raise LanError(f"openssl {arguments[0]} failed: {error}") from None

    def fingerprint(self):
        der = ssl.PEM_cert_to_DER_cert(self.cert.read_text(encoding="ascii"))
        return ":".join(f"{byte:02X}" for byte in hashlib.sha256(der).digest())

    def context(self):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(self.cert, self.key)
        return context
