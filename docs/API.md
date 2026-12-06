# LAN API v0.1

HTTP port 80; UTF-8 JSON; maximum request body **1,024 bytes**, including
whitespace, on both endpoints. Connections close after each response. API calls
require `Authorization: Bearer <device-token>`. There is no browser CORS access.
Neither endpoint returns the token, Wi-Fi credentials or event titles.

## GET /status

```json
{"version":"0.1.0","uptime_s":120,"agents":{"grok":"working","claude":"idle","codex":"done","other":"idle"},"queue":0}
```

`idle` means that no event has been displayed for that source since boot. Agent
states change when the display consumes a queued event. `queue` is the number
waiting, excluding the current face. Uptime is seconds since boot.

## POST /event

Use `Content-Type: application/json`.

```json
{"source":"grok","state":"done","title":"tests passed","id":"build-42-done"}
```

| Field | Allowed values |
| --- | --- |
| source | `grok`, `claude`, `codex`, `other` |
| state | `working`, `done`, `needs_input`, `error` |
| title | Required string, 0–40 Unicode code points |
| id | Optional string, 0–64 Unicode code points; empty means no deduplication |

Only these fields are allowed. Unknown/duplicate keys, non-string values,
trailing JSON, invalid UTF-8, unpaired surrogate escapes, C0/C1 control characters
and excessive lengths are rejected. Lengths count Unicode code points, not
bytes or grapheme clusters. The body cap still applies after JSON encoding.

Successful calls return `200 {"ok":true,"duplicate":false}`. The most recent 32
nonempty IDs are remembered in RAM, globally across sources, including events
still queued. A repeated ID returns `200 {"ok":true,"duplicate":true}` without
changing the display, queue or gesture. Use distinct IDs for working/done/input
events. Reboot clears this history. There is no retry loop in the host CLI.

| Status | Meaning |
| --- | --- |
| 200 | Status returned, or event accepted/already seen |
| 400 | Invalid JSON, encoding, field, media type or body length |
| 401 | Missing/incorrect bearer token; fixed-work comparison and 35 ms delay |
| 404 | Unknown route or method |
| 429 | Eight-event queue full; ID is not remembered, so a later retry is possible |

Events display in arrival order, at least 1.2 seconds apart. The latest state of
each source stays on its colored name chip. Input/error events show a speech
balloon; touching the screen closes it without changing the agent state. Done
smiles and nods; working looks thoughtful; input opens the eyes; error looks sad.

## Provisioning interface

Before Wi-Fi setup, the password-protected `StackChan-XXXX` AP serves a captive
Wi-Fi page. Its DNS answers point to the AP. `POST /configure` accepts a flat
JSON object containing only `ssid` (1–32 UTF-8 bytes) and `password` (empty for an
open network, or 8–63 bytes), subject to the same 1 KiB cap. This interface is
available only in AP setup mode; the LAN API becomes available after joining
Wi-Fi. Setup waits until the one-time token screen is acknowledged before
leaving AP mode. HTTPS captive-portal probes are not intercepted; open the HTTP
address printed on the device if the captive window does not appear.

The fake device implements only the authenticated LAN API, applies events
immediately (`queue: 0`) and writes the corresponding face to the terminal. It
does not emulate AP provisioning, touch, NVS or physical servos.
