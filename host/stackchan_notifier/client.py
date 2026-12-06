"""Private-address transport, owner-only configuration and optional summarization."""

import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import stat
import time
import urllib.parse
import urllib.request

CONFIG = Path.home() / ".config" / "stackchan-agent-notifier" / "config.toml"
SOURCES = ("grok", "claude", "codex", "other")
STATES = ("working", "done", "needs_input", "error")
SUMMARY_TIMEOUT = 1.2
DEVICE_TIMEOUT = 0.6
# Leave 100 ms for local work, below the examples' two-second hook timeout.
SUMMARY_NOTIFY_TIMEOUT = 1.9
NETWORKS = tuple(ipaddress.ip_network(value) for value in
                 ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7"))


class NotifyError(Exception):
    """A safe, non-secret error for the CLI."""


def valid_text(value, limit):
    if not isinstance(value, str) or len(value) > limit:
        return False
    try:
        value.encode("utf-8", "strict")
    except UnicodeError:
        return False
    return all(ord(c) >= 32 and not 127 <= ord(c) <= 159 for c in value)


def validate_event(event):
    if not isinstance(event, dict) or set(event) - {"source", "state", "title", "id"}:
        raise NotifyError("invalid event")
    if (event.get("source") not in SOURCES or event.get("state") not in STATES
            or not valid_text(event.get("title"), 40)
            or not valid_text(event.get("id", ""), 64)):
        raise NotifyError("invalid event")
    return event


def read_config(path=CONFIG):
    """Read a tiny TOML string subset on Python 3.9 as well as newer Python."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return {}
    except OSError:
        raise NotifyError("configuration cannot be opened safely") from None
    with os.fdopen(fd, "r", encoding="utf-8") as stream:
        metadata = os.fstat(stream.fileno())
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid()
                or stat.S_IMODE(metadata.st_mode) != 0o600 or metadata.st_size > 4096):
            raise NotifyError("configuration must be an owner-owned regular file with mode 600")
        try:
            text = stream.read(4097)
        except (OSError, UnicodeError):
            raise NotifyError("configuration is not readable UTF-8") from None
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r"(host|token|summary_model)\s*=\s*(.+)", line)
        if not match or match[1] in values:
            raise NotifyError("invalid configuration")
        raw = match[2]
        try:
            if raw.startswith("'"):
                end = raw.index("'", 1)
                value, remainder = raw[1:end], raw[end + 1:]
            else:
                value, end = json.JSONDecoder().raw_decode(raw)
                remainder = raw[end:]
            if (not valid_text(value, 1024)
                    or (remainder.strip() and not remainder.lstrip().startswith("#"))):
                raise ValueError()
        except (ValueError, TypeError):
            raise NotifyError("invalid configuration") from None
        values[match[1]] = value
    return values


def settings(environ=None, path=CONFIG):
    environ = os.environ if environ is None else environ
    # An existing insecure file is refused even if environment overrides exist.
    values = read_config(path)
    for key in ("host", "token"):
        if "STACKCHAN_" + key.upper() in environ:
            values[key] = environ["STACKCHAN_" + key.upper()]
    if not values.get("host") or not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", values.get("token", "")):
        raise NotifyError("host and pairing token are required")
    return values


def private_address(address):
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    # Explicit networks avoid ipaddress.is_private including documentation,
    # unspecified and special-purpose addresses on some Python versions.
    return ip.is_loopback or any(ip.version == net.version and ip in net for net in NETWORKS)


def target(host):
    if not valid_text(host, 253) or any(c.isspace() for c in host) or "%" in host:
        raise NotifyError("invalid device host")
    try:
        url = urllib.parse.urlsplit("http://" + host)
        name, port = url.hostname, url.port if url.port is not None else 80
        if (not name or url.username is not None or url.password is not None
                or url.path or url.query or url.fragment or not 1 <= port <= 65535):
            raise ValueError()
        try:
            ipaddress.ip_address(name)
            if not private_address(name):
                raise NotifyError("public device addresses are forbidden")
        except ValueError:
            if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+local", name, re.I):
                raise NotifyError("only private IP addresses and .local names are allowed") from None
        addresses = socket.getaddrinfo(name, port, type=socket.SOCK_STREAM)
        if not addresses or any(not private_address(item[4][0]) for item in addresses):
            raise NotifyError("device name resolves outside private networks")
        # Connect directly to a checked numeric address; no second DNS lookup,
        # environment proxy or redirect can forward the bearer token elsewhere.
        return addresses[0][4][0], port, host
    except (ValueError, UnicodeError):
        raise NotifyError("invalid device host") from None


def request(values, method, path, event=None, timeout=1.0):
    started = time.monotonic()
    address, port, host_header = target(values["host"])
    remaining = timeout - (time.monotonic() - started)
    if remaining <= 0:
        raise TimeoutError()
    connection = http.client.HTTPConnection(address, port, timeout=remaining)
    body = None if event is None else json.dumps(validate_event(event), ensure_ascii=False).encode("utf-8")
    if body is not None and len(body) > 1024:
        raise NotifyError("event exceeds 1024 bytes")
    try:
        connection.request(method, path, body, {"Host": host_header,
                           "Authorization": "Bearer " + values["token"],
                           "Content-Type": "application/json", "Connection": "close"})
        response = connection.getresponse()
        content = response.read(8193)
        if response.status != 200 or len(content) > 8192:
            raise NotifyError("device rejected request")
        result = json.loads(content.decode("utf-8"))
        if not isinstance(result, dict):
            raise NotifyError("invalid device response")
        if event is not None and (result.get("ok") is not True or not isinstance(result.get("duplicate"), bool)):
            raise NotifyError("invalid event acknowledgement")
        return result
    finally:
        connection.close()


def write_pair(host, token, path=CONFIG):
    values = {"host": host, "token": token}
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", token):
        raise NotifyError("invalid pairing token")
    status = request(values, "GET", "/status")
    if not {"version", "uptime_s", "agents", "queue"}.issubset(status):
        raise NotifyError("device did not return a status")
    path = Path(path)
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    metadata = path.parent.stat()
    if metadata.st_uid != os.getuid() or stat.S_IMODE(metadata.st_mode) & 0o022:
        raise NotifyError("configuration directory must not be writable by others")
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        raise NotifyError("configuration already exists; move it before pairing again") from None
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write('host = ' + json.dumps(host) + '\ntoken = ' + json.dumps(token) + '\n')
    return status


def summarize(last_response, title, model, environ=None):
    """Opt-in only; no API default model is guessed, and no content is logged."""
    environ = os.environ if environ is None else environ
    key = environ.get("XAI_API_KEY")
    if not key or not model or not last_response:
        return title
    try:
        payload = json.dumps({"model": model, "messages": [
            {"role": "system", "content": "Summarize the response in one line of at most 40 Unicode characters. Output only that line."},
            {"role": "user", "content": last_response[:4000]}], "max_completion_tokens": 80}).encode("utf-8")
        req = urllib.request.Request("https://api.x.ai/v1/chat/completions", payload,
                                     {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        # Disable proxies and redirects even for this opt-in external request.
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        with opener.open(req, timeout=SUMMARY_TIMEOUT) as response:
            result = json.loads(response.read(16384))
        text = result["choices"][0]["message"]["content"].strip().splitlines()[0][:40]
        return text if text and valid_text(text, 40) else title
    except Exception:
        return title
