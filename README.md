Demo GIF placeholder: `docs/demo.gif` (not recorded yet).

# StackChan Agent Notifier

A desk robot that shows when **Grok Build** is working, finished or asking for
attention. Claude Code and Codex can send events too. Faces, colored agent-name
chips, speech balloons and small head gestures work on your LAN, without a
cloud service. [한국어](README.ko.md)

## What you need

- M5Stack StackChan K151 with CoreS3, USB-C power and 2.4 GHz Wi-Fi.
- Servos are optional: a bare CoreS3 can display the same notifications.
- PlatformIO Core **6.1.18** for firmware; Python **3.9+** on macOS or Linux for
  the host. Host tools use the standard library only.

## Build and flash

From the repository root:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install platformio==6.1.18
.venv/bin/pio test -e native
.venv/bin/pio run -e cores3
# When ready to replace the device firmware:
.venv/bin/pio run -e cores3 -t upload
```

For a CoreS3 without the K151 base, use environment `cores3-screen` instead of
`cores3`. It skips the base/servo initialization. Library and framework versions
are pinned in [platformio.ini](platformio.ini). The K151 implementation uses the
official M5StackChan BSP's motion API; see [third-party notices](THIRD_PARTY_NOTICES.md).
Hardware operation has not yet been verified for this release. Gestures use
small, slow moves; the physical calibration must be checked before routine use.

## Pair

1. On first boot, join the device's `StackChan-XXXX` AP: scan the Wi-Fi QR code
   on its screen with a phone camera, or type the 16-digit AP password shown in
   groups of four. Open its captive Wi-Fi page, or the HTTP address shown there.
   The QR code appears once the pairing token is hidden (step 2).
2. Save the **one-time pairing token** from the device screen privately. It is
   generated on the device, stored in NVS and never returned through HTTP.
   Touch to hide it, enter Wi-Fi credentials in the captive page, then rejoin
   the same LAN as the device. The host will use `stackchan.local`.
   If you miss the token, hold the screen for 5 seconds at boot to reset.
3. Use the absolute executable path to pair. Replace `/ABSOLUTE/PATH` with
   this checkout's location:

   ```sh
   /ABSOLUTE/PATH/host/stackchan-notify pair
   /ABSOLUTE/PATH/host/stackchan-notify --source grok --state done --title "tests passed" --strict
   ```

Pairing prompts for the host and token, verifies `/status`, then creates
`~/.config/stackchan-agent-notifier/config.toml` with mode **600**. An existing
file is never overwritten. A token is never requested as a command-line option.
The configuration accepts top-level `host`, `token` and optional `summary_model`
strings, using single/double quoted strings and optional comments; arrays,
tables and multiline TOML are not supported on the Python 3.9-compatible reader.

`STACKCHAN_HOST` and `STACKCHAN_TOKEN` override file values. An existing file
with the wrong permissions, owner or type is refused even with overrides.
Use only a private IP or `.local` name; an optional `:port` is supported for the
fake device. `.local` must resolve entirely to private/loopback addresses.
IPv6 ULA/loopback literals use brackets, for example `[::1]:8765`.

Hold the screen for **five seconds during boot** to erase this application's
credentials and generate a new token. Reset success is shown only after storage
and driver credentials have been erased and read back. A reset or Wi-Fi
activation failure stops on an error screen without using a token. This is also the recovery path if the
one-time token was lost. Wi-Fi connection failure does not expose a new setup
AP automatically; check the network or reset to provision again.
Incomplete saved Wi-Fi settings return to setup mode at boot; the completion
marker is written only after both values have been saved and verified.

### Try without a robot

In one shell, generate a temporary in-memory demo token and start the simulator:

```sh
export STACKCHAN_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
export STACKCHAN_HOST=127.0.0.1:8765
host/fake-device &
demo_pid=$!
/ABSOLUTE/PATH/host/stackchan-notify --source grok --state working --title "Running tests"
/ABSOLUTE/PATH/host/stackchan-notify --source grok --state done --title "tests passed" --strict
kill "$demo_pid"
unset STACKCHAN_TOKEN STACKCHAN_HOST
```

The fake device binds to loopback and prints faces to the terminal. Give it a
moment to start before sending the first event. It uses no real Wi-Fi settings
and does not simulate provisioning or servos.

## Connect Grok Build

Manually copy [hooks/grok.json](hooks/grok.json) into
`~/.grok/hooks/stackchan.json`. Replace every
`/ABSOLUTE/PATH/host/stackchan-notify` placeholder with the executable's absolute
path; hook commands must not depend on PATH lookup. Quote the path if it contains
spaces. No installer edits your
agent settings. Inspect loaded hooks in Grok's `/hooks` interface.

The example maps `UserPromptSubmit` to working, `Stop` to done,
`Notification` to needs_input and `StopFailure` to error. Its JSON command-hook
structure and these event names were checked on **2026-12-06** against the
[official Terminal UI hooks reference](https://docs.x.ai/build/features/hooks)
(currently redirects to [docs.grok.com](https://docs.grok.com/build/features/hooks)).
Hook input is JSON on stdin; the simple commands do not forward its contents.

**미확인 / unverified:** execution inside an installed Grok Build session;
whether every pending permission/input request emits `Notification`; any
notification subtype or last-response payload field. The reference describes
`Notification` generically, so all such notifications mean “check Grok” here.
No undocumented `PermissionRequest` event or payload key is assumed. The
examples cover the Terminal UI, not the separate Agents Window.

## Connect Claude Code

Manually merge the `hooks` entries from
[hooks/claude.settings.json](hooks/claude.settings.json) into your existing
`~/.claude/settings.json`. Keep any other hooks. `UserPromptSubmit`, `Stop` and
`Notification` map to working, done and needs_input respectively. These are
absolute-path command examples: replace `/ABSOLUTE/PATH/host/stackchan-notify`
in every entry, quoting paths with spaces. The hooks are
passive alerts and do not print blocking decisions. See the
[official hook reference](https://code.claude.com/docs/en/hooks).

## Connect Codex

At the top level of `~/.codex/config.toml`, merge the example from
[hooks/codex.config.toml](hooks/codex.config.toml), replacing its placeholder
path. **If `notify` is already configured**, first copy its exact original
command array into `EXISTING_NOTIFY` in your copy of
[hooks/codex_notify.py](hooks/codex_notify.py). The wrapper invokes that command
first, with the original JSON argument, then sends the StackChan event. It
preserves the original arguments and runtime, while removing `XAI_API_KEY` from
the original program's environment copy. The wrapper keeps the key available
for its own optional summary. Only the additional notifier has a deadline:
one second normally, 1.9 seconds with summarization. Never point the original array
back at the wrapper.

The documented `notify` event is `agent-turn-complete`, so this adapter sends
**done only**. Start/permission alerts are not claimed for Codex. See the
[official advanced configuration reference](https://developers.openai.com/codex/config-advanced/).
The wrapper does not transmit prompts, paths or response content by default.

### Optional xAI one-line summary (off by default)

**When enabled, up to the first 4,000 characters of the last response are sent
to xAI.** The API key is read only from `XAI_API_KEY`; keep it out of files,
examples and logs. Supply a model available to your account using `--model` or
`summary_model` in the owner-only configuration. A current default model was
not established; no model name is guessed.

```sh
# Pipe only the last response text, not a transcript:
printf '%s' "Tests passed; build completed" | /ABSOLUTE/PATH/host/stackchan-notify \
  --source grok --state done --title "Turn complete" \
  --summarize --last-response-stdin --model YOUR_XAI_MODEL
```

For Codex, add `"--summarize", "--model", "YOUR_XAI_MODEL"` after the wrapper
path in the `notify` array. It reads the documented `last-assistant-message`
field. Grok/Claude examples do not assume a last-response field: supply plain
last-response text explicitly when using this optional CLI feature. Summary
failure keeps the original title. Output is a single line of at most 40 Unicode
code points. Summarization has a **1.2-second** wall-clock budget (including
stdin input), followed by **0.6 seconds** for device delivery, including DNS.
The overall summary-enabled notifier deadline is **1.9 seconds**, leaving room
inside the examples' **2-second** hook timeout. A stalled summary falls back to
the original title and still attempts delivery. A missing model
is a configuration error. No live xAI call was made during verification.
The request uses the documented [chat-completions API](https://docs.grok.com/developers/rest-api-reference/inference/chat-completions).

## API

`GET /status` and `POST /event` on LAN port 80 require the bearer token. Events:

```json
{"source":"grok","state":"needs_input","title":"Review permission request","id":"turn-42-input"}
```

Bodies are at most 1 KiB, titles at most 40 characters, IDs at most 64. Recent
32 IDs prevent repeat gestures. Touch closes the speech balloon. Read
[docs/API.md](docs/API.md) for state transitions, authentication, responses and
queue limits.

## Security and verification

Keep the robot on a trusted LAN. HTTP is plaintext; do not expose it publicly.
The host ignores proxies, pins checked private DNS addresses and refuses
redirects. Normal failures return exit code 0 with one stderr line; `--strict`
returns failure. Normal notifications have a one-second wall-clock budget;
summary-enabled notifications use the budgets above. No retries block the
agent. See [SECURITY.md](SECURITY.md).

```sh
python3 -m unittest discover -s host/tests
.venv/bin/pio test -e native
.venv/bin/pio run -e cores3
.venv/bin/pio run -e cores3-screen
```

Provisioning, screen layout, touch, servo calibration, physical device behavior
and real agent hook execution remain unverified until hardware/session tests.
No browser test is required. OTA, cameras, SD storage, alarms, light sensors and
multi-device synchronization are outside v0.1.

## License

[MIT](LICENSE). Dependency versions, authors and licenses are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
