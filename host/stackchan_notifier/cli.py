"""Best-effort CLI: one second normally, under two seconds with a summary."""

import argparse
import getpass
import json
import queue
import sys
import threading

from .client import (CONFIG, DEVICE_TIMEOUT, SUMMARY_NOTIFY_TIMEOUT, SUMMARY_TIMEOUT,
                     NotifyError, SOURCES, STATES, request, settings, summarize, validate_event, write_pair)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise NotifyError("invalid arguments; see --help")


def bounded(operation, timeout=1.0):
    results = queue.Queue(maxsize=1)
    def run():
        try:
            results.put((True, operation()))
        except Exception as error:
            results.put((False, error))
    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    try:
        ok, value = results.get(timeout=timeout)
    except queue.Empty:
        raise TimeoutError() from None
    if not ok:
        raise value
    return value


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    strict = "--strict" in argv
    parser = Parser(prog="stackchan-notify")
    parser.add_argument("command", nargs="?", choices=("pair",))
    parser.add_argument("--source", choices=SOURCES)
    parser.add_argument("--state", choices=STATES)
    parser.add_argument("--title", default="")
    parser.add_argument("--id")
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--summarize", action="store_true")
    parser.add_argument("--model", help="xAI model; required for --summarize unless summary_model is configured")
    parser.add_argument("--last-response-stdin", action="store_true", help="read the last response text from stdin")
    try:
        args = parser.parse_args(argv)
        if args.command == "pair":
            # Human input is outside the network deadline, and never echoed.
            host = input("Device host (for example stackchan.local): ").strip()
            token = getpass.getpass("Token shown on device: ").strip()
            bounded(lambda: write_pair(host, token, CONFIG))
            print("Paired; owner-only configuration saved.")
            return 0
        if not args.source or not args.state:
            raise NotifyError("--source and --state are required")
        event = {"source": args.source, "state": args.state, "title": args.title}
        if args.id is not None:
            event["id"] = args.id
        validate_event(event)
        def send():
            values = settings()
            if args.summarize:
                model = args.model or values.get("summary_model")
                if not model:
                    raise NotifyError("--summarize requires --model or summary_model")
                def summary_title():
                    text = sys.stdin.read(4000) if args.last_response_stdin else ""
                    return summarize(text, args.title, model)
                try:
                    event["title"] = bounded(summary_title, timeout=SUMMARY_TIMEOUT)
                except Exception:
                    pass  # A stalled summarizer still leaves time for the LAN event.
            delivery_timeout = DEVICE_TIMEOUT if args.summarize else 1.0
            return bounded(lambda: request(values, "POST", "/event", event, timeout=delivery_timeout),
                           timeout=delivery_timeout)
        bounded(send, timeout=SUMMARY_NOTIFY_TIMEOUT if args.summarize else 1.0)
        return 0
    except (Exception, KeyboardInterrupt) as error:
        # Never interpolate exceptions from HTTP, JSON, paths or user data.
        message = str(error) if isinstance(error, NotifyError) else type(error).__name__
        print("stackchan-notify: " + message, file=sys.stderr)
        return 1 if strict else 0


if __name__ == "__main__":
    sys.exit(main())
