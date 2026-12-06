"""Loopback-only simulator; token comes from environment or a hidden prompt."""

from collections import deque
import getpass
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import sys
import threading
import time

from . import __version__
from .client import NotifyError, SOURCES, validate_event


def strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


class Device(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, token, output=None):
        self.token = token
        self.output = sys.stdout if output is None else output
        self.started = time.monotonic()
        self.agents = {source: "idle" for source in SOURCES}
        self.ids = deque(maxlen=32)
        self.guard = threading.Lock()
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    server_version = "StackChanFake/0.1"

    def log_message(self, *args):
        pass  # Never log headers, tokens, paths or raw payloads.

    def respond(self, status, body):
        data = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def handle_api(self):
        self.connection.settimeout(1)
        lengths = self.headers.get_all("Content-Length", [])
        try:
            if len(lengths) > 1 or self.headers.get("Transfer-Encoding"):
                raise ValueError()
            raw_length = lengths[0] if lengths else "0"
            if not re.fullmatch(r"[0-9]+", raw_length):
                raise ValueError()
            length = int(raw_length)
            if length > 1024:
                raise ValueError()
        except ValueError:
            return self.respond(400, {"error": "invalid body length"})
        headers = self.headers.get_all("Authorization", [])
        supplied = headers[0] if len(headers) == 1 else ""
        if not hmac.compare_digest(supplied.encode("utf-8"), ("Bearer " + self.server.token).encode("utf-8")):
            time.sleep(0.035)
            return self.respond(401, {"error": "unauthorized"})
        if self.command == "GET" and self.path == "/status":
            with self.server.guard:
                return self.respond(200, {"version": __version__,
                    "uptime_s": int(time.monotonic() - self.server.started),
                    "agents": dict(self.server.agents), "queue": 0})
        if self.command != "POST" or self.path != "/event":
            return self.respond(404, {"error": "not found"})
        if self.headers.get("Content-Type") != "application/json":
            return self.respond(400, {"error": "expected application/json"})
        try:
            data = self.rfile.read(length)
            if len(data) != length:
                raise ValueError()
            event = validate_event(json.loads(data.decode("utf-8", "strict"), object_pairs_hook=strict_object))
        except (ValueError, NotifyError, OSError):
            return self.respond(400, {"error": "invalid event"})
        with self.server.guard:
            event_id = event.get("id")
            duplicate = bool(event_id) and event_id in self.server.ids
            if not duplicate:
                if event_id:
                    self.server.ids.append(event_id)
                self.server.agents[event["source"]] = event["state"]
                face = {"working": "(thinking)", "done": ":) *nod*",
                        "needs_input": "O_O [touch to acknowledge]", "error": ":("}[event["state"]]
                print("[{source}] {state} {face} {title}".format(face=face, **event),
                      file=self.server.output, flush=True)
            return self.respond(200, {"ok": True, "duplicate": duplicate})

    do_GET = handle_api
    do_POST = handle_api


def main():
    import argparse
    parser = argparse.ArgumentParser(prog="fake-device")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    token = os.environ.get("STACKCHAN_TOKEN") or getpass.getpass("Demo pairing token (16-64 letters/digits/_/-): ")
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", token):
        parser.error("invalid token")
    server = Device(("127.0.0.1", args.port), token)
    print("Fake device listening on 127.0.0.1:" + str(server.server_port))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
