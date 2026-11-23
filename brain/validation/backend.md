# Validation: backend on the frame (M4-16)

Run on 2026-11-22 against the development board, build `0.1.0` from commit
`eb757f4` plus the deploy fixes made during the session.

Hardware: Raspberry Pi Zero W, Pimoroni Inky Impression 13.3", UUGear Witty Pi
4 Mini (unpowered during these tests — the Pi ran from its own micro-USB).

## What was run

| Check | Command | Result |
| --- | --- | --- |
| Package installs | `make deploy` | `Unpacking clei-frame (0.1.0) over (0.1.0)`, service active |
| Identity | `GET /v1/info` | `eink-b6b3b87d`, `api_version: 1` |
| Unauthenticated surface | `GET /v1/status` without a token | `401`, `application/problem+json` |
| Discovery | `tools/mdns-smoke.py` | `eink-b6b3b87d._clei-frame._tcp.local. 192.168.1.71:8080`, TXT `paired=0` |
| Pairing | panel code `061930` | paired; window closed; panel code replaced by the photo |
| Full collection | `make api-test-pi CODE=061930` | **12/12 requests, 2/2 tests, 17/17 assertions, 94 s** |
| Re-advertisement | `tools/mdns-smoke.py` after pairing | TXT `paired=1` |
| Hostname | `/etc/hostname`, `/etc/hosts` | `eink-b6b3b87d`, loopback entry with the running name as alias |

## What the collection proved

Pairing, then, with the token: status, upload (multipart), list, dithered
preview, show, next, settings write, the refusal of wiring keys (`422`), the
refusal to power off (`409`), and logs. The refresh itself took 23 s at normal
speed, which is why the run lasted 94 s.

## Defects found by deploying, and fixed

1. **`apt-get install` silently skipped the package.** With the version
   unchanged between builds, apt considered it current and installed nothing,
   so three deploys left the old files in place while reporting success.
   `tools/deploy.sh` now uses `dpkg -i`.
2. **The buttons thread died at start.** It looked up an event loop from a
   plain thread, which raises `RuntimeError: There is no current event loop`.
   It now uses the loop captured before the thread starts; the journal is clean
   of the traceback since.
3. **The pairing screen was missing.** A duplicate-method cleanup removed the
   wrong copy of `_draw_startup_screen`, so an unpaired frame showed the photo
   instead of the code. Restored, and it now logs when the screen is drawn.
4. **`sudo` could not resolve the host** after the hostname change: the file
   said `eink-…` while the running name was still `DietPi`, and `/etc/hosts`
   had lost the old name. The loopback entry now carries both names, and the
   "current" name is read from `socket.gethostname()` rather than the file.

## Not covered here

- **Wi-Fi join.** The passphrase must be sealed to the frame's X25519 key; the
  Bruno runner cannot do that. Unit tests cover the backend; the app will cover
  the path.
- **Panel-off / power cut.** Still blocked on O14 (the BUSY reroute), so
  `power/off` correctly answers `409`.
- **The full ten-cycle soak with the panel actually changing.** The earlier
  soak proved boot and power cut but not the image; that rerun needs the power
  path settled.

## Notes for the next session

- The collection changes `display.speed`; it was restored to `normal`
  afterwards (photos use normal, screens use fast, decision D18).
- `resolvectl` on the development host cannot resolve `.local` (no nss-mdns);
  `tools/mdns-smoke.py` inside the container with `--network host` works and is
  the reliable way to check discovery.

## Regression, 2026-11-23: the simulator would not start

Moving Wi-Fi into the service assigned `service.wifi` before `Frame` had
created `self.wifi`, so every start died with `AttributeError`. Nothing in the
unit suite constructs `Frame`, and `make api-test` slept eight seconds and then
reported only `ECONNREFUSED`, which is why CI showed twelve connection failures
instead of a traceback.

`make api-test` now waits for the port and prints the container's log when it
exits early (`tools/wait-for-port.sh`), so the next such failure names itself.
