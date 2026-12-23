"""python3 -m office [--config FILE] [serve | set-password | fingerprint]"""
from __future__ import annotations

import argparse
import getpass
import sys
import threading
from pathlib import Path

from . import lan
from .config import HERE, ConfigError, load
from .server import App, LanServer, LocalServer


def set_password(config):
    if not sys.stdin.isatty():
        raise lan.LanError("Run this in a terminal: the password is typed there and never shown.")
    first = getpass.getpass(f"New password for the phone page (at least {lan.MIN_PASSWORD} characters): ")
    if first != getpass.getpass("Again: "):
        raise lan.LanError("The two entries differ. Nothing was changed.")
    lan.Password(config.folder).store(first)
    lan.Sessions(config.folder).forget_all()
    print("Password saved. Every device has to log in again.")


def fingerprint(config):
    certificate = lan.Certificate(config.folder, config.lan.hosts)
    if not certificate.cert.is_file():
        raise lan.LanError("There is no certificate yet. It is made when the phone page starts for the first time.")
    print(certificate.fingerprint())


def serve(config):
    app = App(config)
    try:
        local = LocalServer(app)
    except OSError as error:
        raise lan.LanError(f"Port {config.port} is not free: {error}") from None
    print(f"Office: http://127.0.0.1:{local.server_port}", flush=True)
    if config.lan.enabled:
        try:
            phone = LanServer(app)
        except (lan.LanError, OSError) as error:
            print(f"The phone page did not start. {error}", file=sys.stderr, flush=True)
        else:
            for host in config.lan.hosts:
                print(f"Phone:  https://{host}:{phone.server_port}")
            print(f"{'New certificate' if phone.new_certificate else 'Certificate'} fingerprint (SHA-256):\n"
                  f"  {phone.certificate.fingerprint()}", flush=True)
            threading.Thread(target=phone.serve_forever, daemon=True).start()
    try:
        local.serve_forever()
    except KeyboardInterrupt:
        pass


def main():
    commands = {"serve": serve, "set-password": set_password, "fingerprint": fingerprint}
    parser = argparse.ArgumentParser(prog="python3 -m office", description="A pixel office for Hermes Kanban boards.")
    parser.add_argument("--config", type=Path, help="settings file (default: office/config.json if it exists)")
    parser.add_argument("command", nargs="?", choices=commands, default="serve")
    options = parser.parse_args()
    usual = HERE / "config.json"
    try:
        commands[options.command](load(options.config or (usual if usual.is_file() else None)))
    except (ConfigError, lan.LanError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
