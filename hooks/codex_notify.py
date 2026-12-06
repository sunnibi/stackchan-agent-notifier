#!/usr/bin/env python3
"""Preserve an existing Codex notify command, then send a best-effort LAN event."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

# If notify was already configured, copy its exact original array here first.
# Do not point this array back at this wrapper.
EXISTING_NOTIFY = []


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if EXISTING_NOTIFY:
        environ = os.environ.copy()
        environ.pop("XAI_API_KEY", None)
        try:
            subprocess.run([*EXISTING_NOTIFY, *argv[-1:]], check=False, env=environ)
        except OSError:
            print("stackchan-notify: original notify command could not run", file=sys.stderr)
    try:
        notification = json.loads(argv[-1])
        if notification.get("type") != "agent-turn-complete":
            return 0
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
        from stackchan_notifier.cli import bounded
        from stackchan_notifier.client import (DEVICE_TIMEOUT, SUMMARY_NOTIFY_TIMEOUT, SUMMARY_TIMEOUT,
                                              NotifyError, request, settings, summarize)
        event = {"source": "codex", "state": "done", "title": "Turn complete"}
        turn = notification.get("turn-id")
        if turn:
            event["id"] = hashlib.sha256((str(notification.get("thread-id", "")) + ":" + str(turn)).encode()).hexdigest()
        enabled = "--summarize" in argv[:-1]
        def send():
            values = settings()
            if enabled:
                options = argv[:-1]
                model = values.get("summary_model")
                if "--model" in options:
                    model = options[options.index("--model") + 1]
                if not model:
                    raise NotifyError("summary model is required")
                try:
                    event["title"] = bounded(lambda: summarize(notification.get("last-assistant-message", ""),
                                                              "Turn complete", model), timeout=SUMMARY_TIMEOUT)
                except Exception:
                    pass
            delivery_timeout = DEVICE_TIMEOUT if enabled else 1.0
            return bounded(lambda: request(values, "POST", "/event", event, timeout=delivery_timeout),
                           timeout=delivery_timeout)
        bounded(send, timeout=SUMMARY_NOTIFY_TIMEOUT if enabled else 1.0)
    except Exception:
        print("stackchan-notify: Codex notification unavailable", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
