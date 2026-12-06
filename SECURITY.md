# Security

This is a trusted-LAN notifier, not an Internet-facing service. Do not forward
port 80 or expose it through a tunnel. HTTP bearer tokens and titles travel in
plaintext; anyone able to observe that LAN traffic can steal the token or replay
an event. IDs prevent accidental duplicate gestures, not hostile replay.

The device generates a 256-bit token using the ESP32 hardware RNG, stores it in
NVS and shows it once during first setup. It never serves or logs the token.
NVS is not encrypted by this firmware; physical flash access can recover stored
credentials. Hold the screen for five seconds during boot to erase this app's
Wi-Fi settings and token, then pair again. Factory reset does not alter servo
calibration or other applications' namespaces. If the one-time display is lost
before the token is saved, reset and pair again.

The setup AP uses a fresh random password shown on the screen. Anyone given
that AP password can set Wi-Fi credentials during provisioning. Perform setup
near the device and hide the one-time token screen after saving it. The setup
portal is disabled once the device joins Wi-Fi.

The host refuses configuration unless it is a regular file owned by the current
UID with exactly mode 600, and refuses symlinks. Environment overrides are
allowed but do not bypass an existing insecure file. Keep shell history and
process environments private. Pairing reads tokens with a hidden prompt and
refuses to overwrite an existing configuration.

Device destinations are RFC1918 IPv4, IPv6 ULA or loopback addresses. `.local`
names must resolve entirely to these ranges. Connections use a checked numeric
address, ignore HTTP proxy environment variables and never follow redirects.
There is no public-address override. The optional summarizer uses a separate
fixed HTTPS xAI endpoint and only the `XAI_API_KEY` environment variable. When
enabled, it sends up to 4,000 characters of the last response to xAI; it is off
by default. Do not enable it for responses containing secrets.

Oversized bodies, malformed Unicode and control characters are rejected.
Authentication has fixed work for a 64-character token and a short failure
delay. This is not protection against LAN denial of service; socket limits and
timeouts only bound resource use. The fake device binds to loopback only.

Report a suspected vulnerability through the repository's private vulnerability
reporting channel if enabled. Otherwise request a private contact route from
the maintainer without posting exploit details or credentials in an issue.
