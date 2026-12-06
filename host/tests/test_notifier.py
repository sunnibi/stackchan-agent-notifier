import contextlib
import http.client
import importlib.util
import io
import json
import os
from pathlib import Path
import secrets
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HOST = Path(__file__).resolve().parents[1]
ROOT = HOST.parent
sys.path.insert(0, str(HOST))
from stackchan_notifier import client, cli
from stackchan_notifier.fake_device import Device


class DeviceTests(unittest.TestCase):
    def setUp(self):
        self.token = secrets.token_hex(32)
        self.output = io.StringIO()
        self.server = Device(("127.0.0.1", 0), self.token, self.output)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.values = {"host": "127.0.0.1:" + str(self.server.server_port), "token": self.token}

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def event(self, **changes):
        return dict({"source": "grok", "state": "done", "title": "tests passed"}, **changes)

    def raw(self, data, authorization=None, path="/event", method="POST", extra=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=2)
        headers = {"Authorization": "Bearer " + self.token if authorization is None else authorization,
                   "Content-Type": "application/json"}
        headers.update(extra or {})
        try:
            conn.request(method, path, data, headers)
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def test_roundtrip_and_status(self):
        for source in client.SOURCES:
            for state in client.STATES:
                client.request(self.values, "POST", "/event", self.event(source=source, state=state))
                status = client.request(self.values, "GET", "/status")
                self.assertEqual(status["agents"][source], state)
                self.assertEqual(status["queue"], 0)
                self.assertEqual(status["version"], "0.1.0")
        self.assertIn(":) *nod*", self.output.getvalue())
        self.assertNotIn(self.token, self.output.getvalue())

    def test_cli_subprocess_roundtrip(self):
        with tempfile.TemporaryDirectory() as home:
            env = dict(os.environ, HOME=home, STACKCHAN_HOST=self.values["host"], STACKCHAN_TOKEN=self.token)
            run = subprocess.run([sys.executable, str(HOST / "stackchan-notify"),
                "--source", "claude", "--state", "needs_input", "--title", "Permission needed", "--strict"],
                env=env, text=True, capture_output=True, timeout=3)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stderr, "")
        self.assertEqual(client.request(self.values, "GET", "/status")["agents"]["claude"], "needs_input")

    def test_authentication_and_delay(self):
        start = time.monotonic()
        self.assertEqual(self.raw(b"{}", authorization="Bearer invalid")[0], 401)
        self.assertGreaterEqual(time.monotonic() - start, 0.03)
        self.assertEqual(self.raw(b"", authorization="", path="/status", method="GET")[0], 401)

    def test_malformed_json_unicode_and_lengths(self):
        for raw in [b"{", b"null", b"[]", b"{}", b"{\"source\":\"grok\",\"source\":\"grok\"}",
                    json.dumps(self.event(title="a" * 41)).encode(),
                    json.dumps(self.event(title="\x00")).encode(),
                    json.dumps(self.event(title="\x85")).encode(),
                    json.dumps(self.event(title="\ud800")).encode(),
                    b'{"source":"grok","state":"done","title":"\xff"}',
                    b" " * 1025]:
            with self.subTest(raw=raw[:50]):
                self.assertEqual(self.raw(raw)[0], 400)
        self.assertEqual(self.raw(json.dumps(self.event(title="한" * 40)).encode())[0], 200)
        body = json.dumps(self.event()).encode()
        self.assertEqual(self.raw(body + b" " * (1024 - len(body)))[0], 200)
        self.assertEqual(self.raw(b" " * 1025, path="/status", method="GET")[0], 400)

    def test_duplicate_id_and_eviction(self):
        event = self.event(id="same")
        self.assertFalse(client.request(self.values, "POST", "/event", event)["duplicate"])
        self.assertTrue(client.request(self.values, "POST", "/event", event)["duplicate"])
        self.assertEqual(len(self.output.getvalue().splitlines()), 1)
        for i in range(32):
            client.request(self.values, "POST", "/event", self.event(id=str(i)))
        self.assertFalse(client.request(self.values, "POST", "/event", event)["duplicate"])

    def test_pair_verifies_and_saves_owner_only(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            client.write_pair(self.values["host"], self.token, path)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(client.read_config(path), self.values)
            with self.assertRaises(client.NotifyError):
                client.write_pair(self.values["host"], self.token, path)

    def test_failed_pair_does_not_write(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            with self.assertRaises(client.NotifyError):
                client.write_pair(self.values["host"], secrets.token_hex(32), path)
            self.assertFalse(path.exists())

    def test_http_redirect_does_not_follow(self):
        with mock.patch.object(client.http.client.HTTPConnection, "getresponse") as response:
            response.return_value.status = 302
            response.return_value.read.return_value = b"{}"
            with self.assertRaises(client.NotifyError):
                client.request(self.values, "GET", "/status")


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "config.toml"
        self.token = secrets.token_hex(32)

    def write(self, text=None, mode=0o600):
        if self.path.exists():
            self.path.chmod(0o600)
        self.path.write_text(text or 'host = "stackchan.local"\ntoken = "' + self.token + '"\n')
        self.path.chmod(mode)

    def test_valid_config_and_environment(self):
        self.write()
        values = client.settings({"STACKCHAN_HOST": "127.0.0.1"}, self.path)
        self.assertEqual(values["host"], "127.0.0.1")
        self.assertEqual(values["token"], self.token)

    def test_refuses_permissions_even_with_environment(self):
        for mode in (0o644, 0o400, 0o700, 0o660):
            self.write(mode=mode)
            with self.assertRaises(client.NotifyError):
                client.settings({"STACKCHAN_HOST": "127.0.0.1", "STACKCHAN_TOKEN": self.token}, self.path)

    def test_refuses_wrong_owner(self):
        self.write()
        with mock.patch.object(client.os, "getuid", return_value=self.path.stat().st_uid + 1):
            with self.assertRaises(client.NotifyError):
                client.read_config(self.path)

    def test_refuses_symlink_and_nonregular(self):
        real = self.path.with_suffix(".real")
        real.write_text("")
        self.path.symlink_to(real)
        with self.assertRaises(client.NotifyError):
            client.read_config(self.path)
        self.path.unlink()
        os.mkfifo(self.path)
        with self.assertRaises(client.NotifyError):
            client.read_config(self.path)

    def test_bad_config(self):
        for text in ('host = 42', 'host = "one"\nhost = "two"', '[section]',
                     'token = "\\u0000"', 'host = "name" trailing', 'a' * 4097):
            self.write(text)
            with self.subTest(text=text[:40]), self.assertRaises(client.NotifyError):
                client.read_config(self.path)


class AddressTests(unittest.TestCase):
    def test_private_ranges(self):
        for address in ("10.1.2.3", "172.16.0.1", "192.168.1.1", "127.0.0.1", "::1", "fd00::1"):
            self.assertTrue(client.private_address(address), address)
        for address in ("8.8.8.8", "0.0.0.0", "169.254.169.254", "192.0.2.1", "224.0.0.1", "::", "2001:db8::1", "::ffff:127.0.0.1"):
            self.assertFalse(client.private_address(address), address)

    def test_public_and_malformed_hosts_rejected_before_dns(self):
        with mock.patch.object(client.socket, "getaddrinfo") as lookup:
            for host in ("8.8.8.8", "example.com", "http://stackchan.local", "stackchan.local/path",
                         "user@stackchan.local", "stackchan.local?x=1", "stackchan.local#x", "stackchan.local:0",
                         "stackchan.local:65536", "stackchan.local\r\nx: y", "[fe80::1%en0]"):
                with self.subTest(host=host), self.assertRaises(client.NotifyError):
                    client.target(host)
            lookup.assert_not_called()

    def test_local_name_pins_checked_address_and_rejects_mixed_answers(self):
        entry = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 80))
        with mock.patch.object(client.socket, "getaddrinfo", return_value=[entry]):
            self.assertEqual(client.target("stackchan.local"), ("127.0.0.1", 80, "stackchan.local"))
        public = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 80))
        with mock.patch.object(client.socket, "getaddrinfo", return_value=[entry, public]):
            with self.assertRaises(client.NotifyError):
                client.target("stackchan.local")


class CLITests(unittest.TestCase):
    def invoke(self, args, operation):
        stderr = io.StringIO()
        with mock.patch.object(cli, "settings", return_value={"host": "127.0.0.1", "token": secrets.token_hex(32)}), \
             mock.patch.object(cli, "request", side_effect=operation), contextlib.redirect_stderr(stderr):
            result = cli.main(["--source", "grok", "--state", "done", "--title", "ok", *args])
        return result, stderr.getvalue()

    def test_failure_is_zero_and_strict_fails_with_one_safe_line(self):
        for flags, expected in (([], 0), (["--strict"], 1)):
            code, output = self.invoke(flags, OSError("secret data must not be printed"))
            self.assertEqual(code, expected)
            self.assertEqual(output, "stackchan-notify: OSError\n")

    def test_wall_clock_deadline_including_dns(self):
        def slow(*args, **kwargs):
            time.sleep(1.3)
        start = time.monotonic()
        code, output = self.invoke([], slow)
        self.assertLess(time.monotonic() - start, 1.2)
        self.assertEqual(code, 0)
        self.assertEqual(output, "stackchan-notify: TimeoutError\n")

    def test_process_exits_despite_stuck_resolver(self):
        program = """
import sys,time
sys.path.insert(0, sys.argv[1])
from stackchan_notifier import cli
cli.settings=lambda: {}
def blocked(*a,**k): time.sleep(10)
cli.request=blocked
raise SystemExit(cli.main(['--source','grok','--state','done']))
"""
        start = time.monotonic()
        result = subprocess.run([sys.executable, "-c", program, str(HOST)], capture_output=True, timeout=2)
        self.assertEqual(result.returncode, 0)
        self.assertLess(time.monotonic() - start, 1.6)

    def test_parse_failures_do_not_block(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(cli.main(["--bad-option"]), 0)
            self.assertEqual(cli.main(["--bad-option", "--strict"]), 1)
        self.assertEqual(len(stderr.getvalue().splitlines()), 2)


class SummaryTests(unittest.TestCase):
    def test_no_opt_in_sends_no_api_request(self):
        with mock.patch.object(client.urllib.request, "build_opener") as opener:
            result, output = CLITests().invoke([], lambda *args, **kwargs: {})
            self.assertEqual((result, output), (0, ""))
            opener.assert_not_called()

    def test_summary_truncates_input_output_and_uses_environment_key(self):
        opener = mock.MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value = json.dumps(
            {"choices": [{"message": {"content": "한" * 45}}]}).encode()
        with mock.patch.object(client.urllib.request, "build_opener", return_value=opener):
            title = client.summarize("x" * 5000, "fallback", "configured-model", {"XAI_API_KEY": secrets.token_hex(32)})
        self.assertEqual(title, "한" * 40)
        request = opener.open.call_args[0][0]
        self.assertEqual(opener.open.call_args.kwargs["timeout"], 1.2)
        payload = json.loads(request.data)
        self.assertEqual(len(payload["messages"][1]["content"]), 4000)
        self.assertEqual(payload["model"], "configured-model")

    def test_failures_keep_original_title(self):
        with mock.patch.object(client.urllib.request, "build_opener", side_effect=TimeoutError):
            self.assertEqual(client.summarize("answer", "fallback", "model", {"XAI_API_KEY": "test"}), "fallback")
        self.assertEqual(client.summarize("answer", "fallback", "model", {}), "fallback")

    def invoke_summary(self, use_hook, summary, delivery):
        hook = load_codex_hook()
        stderr = io.StringIO()
        with mock.patch.object(cli, "settings", return_value={"summary_model": "configured-model"}), \
             mock.patch.object(client, "settings", return_value={"summary_model": "configured-model"}), \
             mock.patch.object(cli, "summarize", side_effect=summary), \
             mock.patch.object(client, "summarize", side_effect=summary), \
             mock.patch.object(cli.sys, "stdin", io.StringIO("last response")), \
             mock.patch.object(cli, "request", side_effect=delivery), \
             mock.patch.object(client, "request", side_effect=delivery), contextlib.redirect_stderr(stderr):
            started = time.monotonic()
            if use_hook:
                code = hook.main(["--summarize", json.dumps({"type": "agent-turn-complete",
                                                          "last-assistant-message": "last response"})])
            else:
                code = cli.main(["--source", "grok", "--state", "done", "--title", "Turn complete",
                                 "--summarize", "--last-response-stdin", "--strict"])
        return code, stderr.getvalue(), time.monotonic() - started

    def test_summary_can_finish_after_old_deadline_in_cli_and_codex(self):
        def summary(*args):
            time.sleep(0.45)
            return "Useful summary"
        for use_hook in (False, True):
            with self.subTest(codex=use_hook):
                sent = []
                def delivery(*args, **kwargs):
                    sent.append((args[-1].copy(), kwargs["timeout"]))
                code, stderr, elapsed = self.invoke_summary(use_hook, summary, delivery)
                self.assertEqual((code, stderr), (0, ""))
                self.assertEqual(sent[0][0]["title"], "Useful summary")
                self.assertEqual(sent[0][1], 0.6)
                self.assertLess(elapsed, 2.0)

    def test_stalled_summary_keeps_time_for_delivery_in_cli_and_codex(self):
        def stalled(*args):
            time.sleep(4)
            return "late summary"
        for use_hook in (False, True):
            with self.subTest(codex=use_hook):
                sent = []
                def delivery(*args, **kwargs):
                    sent.append(args[-1].copy())
                    time.sleep(0.5)
                code, stderr, elapsed = self.invoke_summary(use_hook, stalled, delivery)
                self.assertEqual((code, stderr), (0, ""))
                self.assertGreaterEqual(elapsed, 1.65)
                self.assertLess(elapsed, 2.0)
                self.assertEqual(sent[0]["title"], "Turn complete")

    def test_stalled_summary_and_device_still_finish_within_hook_timeout(self):
        def stalled(*args, **kwargs):
            time.sleep(4)
        for use_hook in (False, True):
            with self.subTest(codex=use_hook):
                code, stderr, elapsed = self.invoke_summary(use_hook, stalled, stalled)
                self.assertEqual(code, 0 if use_hook else 1)
                self.assertEqual(len(stderr.splitlines()), 1)
                self.assertGreaterEqual(elapsed, 1.75)
                self.assertLess(elapsed, 2.0)


def load_codex_hook():
    spec = importlib.util.spec_from_file_location("codex_hook", ROOT / "hooks/codex_notify.py")
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    return hook


class HookTests(unittest.TestCase):
    def test_examples_have_documented_events_and_nonblocking_commands(self):
        grok = json.loads((ROOT / "hooks/grok.json").read_text())["hooks"]
        claude = json.loads((ROOT / "hooks/claude.settings.json").read_text())["hooks"]
        self.assertEqual(set(grok), {"UserPromptSubmit", "Stop", "Notification", "StopFailure"})
        self.assertEqual(set(claude), {"UserPromptSubmit", "Stop", "Notification"})
        for example in (grok, claude):
            for groups in example.values():
                command = groups[0]["hooks"][0]["command"]
                self.assertNotIn("--strict", command)
                self.assertTrue(command.startswith("/ABSOLUTE/PATH/host/stackchan-notify "))
                self.assertEqual(groups[0]["hooks"][0]["timeout"], 2)

    def test_codex_original_command_runs_first_with_unchanged_arguments(self):
        hook = load_codex_hook()
        hook.EXISTING_NOTIFY = ["original", "--original-flag"]
        payload = json.dumps({"type": "agent-turn-complete", "turn-id": "turn", "thread-id": "thread"})
        order = []
        with mock.patch.object(hook.subprocess, "run", side_effect=lambda *a, **k: order.append(("original", a[0]))), \
             mock.patch.object(client, "settings", return_value={}), \
             mock.patch.object(client, "request", side_effect=lambda *a, **k: order.append(("device", a[-1]))):
            self.assertEqual(hook.main([payload]), 0)
        self.assertEqual(order[0], ("original", ["original", "--original-flag", payload]))
        self.assertEqual(order[1][0], "device")
        self.assertEqual(len(order[1][1]["id"]), 64)

    def test_codex_original_child_environment_omits_key_without_changing_parent(self):
        hook = load_codex_hook()
        with tempfile.TemporaryDirectory() as directory:
            result = Path(directory) / "child-result"
            program = """
import os, pathlib, sys
assert 'XAI_API_KEY' not in os.environ
assert os.environ['NOTIFY_TEST_PRESERVE'] == 'preserved'
pathlib.Path(sys.argv[1]).write_text(sys.argv[2])
"""
            hook.EXISTING_NOTIFY = [sys.executable, "-c", program, str(result)]
            payload = json.dumps({"type": "other"})
            key = secrets.token_hex(32)
            with mock.patch.dict(os.environ, {"XAI_API_KEY": key, "NOTIFY_TEST_PRESERVE": "preserved"}):
                self.assertEqual(hook.main([payload]), 0)
                self.assertEqual(os.environ["XAI_API_KEY"], key)
            self.assertEqual(result.read_text(), payload)

    def test_codex_summary_still_has_key_after_original_command(self):
        hook = load_codex_hook()
        hook.EXISTING_NOTIFY = ["original"]
        key = secrets.token_hex(32)
        def summary(*args):
            self.assertEqual(os.environ["XAI_API_KEY"], key)
            return "Summarized"
        with mock.patch.dict(os.environ, {"XAI_API_KEY": key}), \
             mock.patch.object(hook.subprocess, "run") as original, \
             mock.patch.object(client, "settings", return_value={"summary_model": "configured-model"}), \
             mock.patch.object(client, "summarize", side_effect=summary) as summarize, \
             mock.patch.object(client, "request") as delivery:
            self.assertEqual(hook.main(["--summarize", json.dumps({"type": "agent-turn-complete",
                                                                 "last-assistant-message": "answer"})]), 0)
            self.assertNotIn("XAI_API_KEY", original.call_args.kwargs["env"])
            summarize.assert_called_once()
            self.assertEqual(delivery.call_args.args[-1]["title"], "Summarized")


if __name__ == "__main__":
    unittest.main()
