# Clei Frame: implementation plan

| | |
| --- | --- |
| Last updated | 2026-11-24 |
| Current position | M6: `v0.1.0-rc1` is published with the `.deb` and both images; a version tag now publishes automatically. Hardware validation is still pending. |
| Next task | Fix what the rc3 card showed (status Wi-Fi placeholder, clock never set, `PUT /v1/time` missing), then a way to reopen pairing from the frame |
| Blocked on | M6-05 and M6-07 need the user at the frame with the flashed card; M6-02 and M6-08 need more hardware; battery operation needs the GPIO17 solder joint (O14) |

Keep this table current: it is the first thing read when work resumes.

**How to read this plan**

- Tasks are numbered `M<milestone>-<nn>` and ticked here when done.
- `D` and `T` numbers refer to entries in [`decisions.md`](decisions.md):
  product decisions and technical decisions.
- `O` numbers refer to [`open-questions.md`](open-questions.md).
- Hardware facts and measurements are in [`hardware.md`](hardware.md).
- **(hands)** means someone must be physically at the frame (press a button,
  look at the panel, move a wire).
- **(confirm)** means the task changes the development board in a way that is
  awkward to undo. Ask before doing it.
- A **gate** is a point where work stops until its condition is met.

---

## 1. What is being built

A battery-powered e-ink photo frame:

- **Hardware:** Raspberry Pi Zero W or Zero 2 WH, Pimoroni Inky Impression
  13.3" (1600×1200, six colours), UUGear Witty Pi 4 Mini (power switch and
  clock).
- **Backend:** a Python daemon on the Pi that stores a photo library, drives
  the panel, manages power, and exposes one API over HTTP on the local network
  and over Bluetooth Low Energy.
- **Deliverables, first phase:** a Debian package installable on any Raspberry
  Pi, and flashable DietPi images with the package preinstalled.
- **Deliverable, second phase:** a Kotlin Multiplatform companion app for
  Android, iOS and macOS that finds the frame, pairs with it, sets up its
  Wi-Fi and manages its photos.

The second phase does not start until the backend has been validated over HTTP
and photo display has been validated on the real panel (D11).

## 2. How the frame behaves

The Pi is off almost all the time. The panel keeps showing the last photo
without power.

1. The user presses the Witty Pi switch. The Witty Pi powers the Pi.
2. The system boots and the daemon starts hardware first (power board, clock,
   panel, buttons), then network services (Wi-Fi, mDNS, HTTP, BLE).
3. When the services are up, the panel shows a **ready dialogue** with the
   frame's name and connection state. Five seconds after it has appeared, the
   panel returns to the current photo.
4. The frame is now **awake**:
   - Inky buttons switch pictures. Proposed default mapping (O9): A next,
     B previous, C information and pairing code, D power off.
   - The app can connect over the LAN or BLE to add, remove, reorder or show
     photos and change settings.
5. An idle timer runs while awake (its length is O10). Button presses,
   authenticated API calls, running transfers and running refreshes reset it.
   When it expires, or on
   button D, or on a second press of the Witty Pi switch, or on request from
   the app, the daemon finishes any refresh, shuts the system down, and the
   Witty Pi cuts power.

On a frame with no Wi-Fi and no paired app, step 3 shows a **setup screen**
with a pairing code and QR instead, and it stays on the panel.

There are no scheduled wake-ups (D2). The Witty Pi clock is read at boot to set
the system time and written back when the system has network time.

**Cost of the ready dialogue.** The panel has no partial refresh. Showing the
dialogue and then restoring the photo is two full refreshes, each reported at
roughly 20–30 s. With today's 42 s boot, the frame would become usable about a
minute after the switch press on the Zero W, and spend another refresh
removing the dialogue. M1 measures the real numbers; O4 revisits the dialogue
with them. The Inky board has an LED (GPIO13) that can signal "ready"
instantly if the measured cost is unacceptable.

## 3. Constraints found during planning

Details and sources are in `hardware.md`. The ones that shape the plan:

1. **The development board is a Pi Zero W, not a Zero 2 W.** Single ARMv6
   core. Python start-up cost is the dominant delay, which rules out FastAPI
   (T1) and pushes image processing to upload time (T5).
2. **The Witty Pi and the 13.3" Inky both use GPIO17**, and several users
   report the panel never refreshing with a Witty Pi 4 attached on Zero-class
   boards. Nobody has yet confirmed the panel refreshes in this stack. This is
   the largest risk in the project and is tested first (M1).
3. **The Witty Pi needs a TXD signal and a SYS_UP pulse** to cut power after
   shutdown. Neither is configured. Without them the battery drains.
4. **A prototype package (`clei-frame 0.2.0`) is running on the board.** It is
   removed in M1 (D5).
5. **DietPi manages Wi-Fi with ifupdown**, Raspberry Pi OS with
   NetworkManager. Both need support (T9).
6. **The Bluetooth address is a placeholder** shared by every board until
   fixed.
7. **DietPi keeps logs in RAM.** A device that powers itself off loses them,
   so the daemon keeps its own small persistent session log.
8. **A fresh image has no network**, so the package and all its dependencies
   must be installed when the image is built, not on first boot.
9. **Remote work on a device that powers itself off** needs a stay-awake
   switch from day one (T11).

## 4. Architecture

### 4.1 Repository layout

```
clei-frame/
├── AGENTS.md                  how to resume work
├── README.md                  user-facing overview (M0)
├── LICENSE                    MIT (D13)
├── Makefile                   single entry point for every routine action (M0)
├── devcontainer/              Debian 13 container for development, tests and CI
├── brain/                     plan, decisions, open questions, hardware notes,
│                              validation records
├── api/
│   ├── openapi.yaml           HTTP contract, written by hand (T2)
│   ├── ble-protocol.md        BLE contract
│   └── ble-test-vectors.json  framing vectors shared by Python and Kotlin
├── backend/
│   ├── pyproject.toml
│   ├── src/clei_frame/
│   │   ├── app.py             composition root and staged start-up
│   │   ├── cli.py             clei-framectl
│   │   ├── api.py             Starlette routes, built from api/openapi.yaml
│   │   ├── control.py         the application object every transport calls
│   │   ├── http_auth.py       pairing window and token store
│   │   ├── config.py  identity.py  paths.py  storage.py  logbuffer.py
│   │   ├── domain/            pure logic: library, jobs, buttons, lifecycle
│   │   ├── imaging/           pipeline, palette, screens
│   │   ├── hw/                display, wittypi, buttons, led (+ simulators)
│   │   ├── net/               wifi backends, mdns, hostname (M4-10 onwards)
│   │   └── ble/               GATT server, framing, tunnel (M5)
│   ├── tests/                 unit, contract, hil
│   └── debian/                packaging
├── image/                     DietPi image builder
├── api-tests/                 Bruno collection and environments
├── tools/                     deploy script, lab experiments, BLE test client
├── app/                       Kotlin Multiplatform companion app (phase B)
└── .github/workflows/
```

Rules that keep this maintainable:

- `domain/` and `imaging/` never import hardware or network modules. They are
  tested on any machine.
- Every hardware or system dependency sits behind an interface in `hw/` or
  `net/` with a real adapter and a simulator. The simulators make the whole
  daemon runnable on a laptop and in CI (`--sim`).
- `http/` and `ble/` are transports over one application object (T7). No
  business logic lives in a route handler.
- The Pi only ever runs code installed from the `.deb`. No copying of source
  files onto the board.

### 4.2 Files on the device

| Path | Content |
| --- | --- |
| `/usr/lib/clei-frame/` | Application code and vendored libraries (T3) |
| `/usr/bin/clei-frame`, `/usr/bin/clei-framectl` | Daemon and control CLI |
| `/usr/sbin/clei-frame-setup` | Checks and applies boot configuration |
| `/usr/lib/systemd/system/clei-frame.service` | Unit file |
| `/etc/clei-frame/config.toml` | Administrator settings (conffile) |
| `/var/lib/clei-frame/clei-frame.db` | Library, run-time settings, paired clients |
| `/var/lib/clei-frame/photos/{original,rendered,thumb}/` | Photo files |
| `/var/lib/clei-frame/log/` | Last few wake sessions |
| `/run/clei-frame/api.sock` | Local control socket used by the CLI |

### 4.3 HTTP API outline (version 1)

The authoritative definition will be `api/openapi.yaml` (M4-01). JSON bodies,
errors as `application/problem+json`, asynchronous work reported as jobs.

| Area | Endpoints |
| --- | --- |
| Identity | `GET /v1/info` (no auth: device ID, name, versions, paired, pairing open) |
| Pairing | `POST /v1/pairing`; `GET /v1/clients`; `DELETE /v1/clients/{id}` |
| Status | `GET /v1/status` (state, current photo, power readings, Wi-Fi, idle deadline, storage) |
| Settings | `GET /v1/settings`; `PATCH /v1/settings` (name, hostname, orientation, fit, tone, idle timeout, buttons) |
| Photos | `GET /v1/photos`; `POST /v1/photos` (raw image body); `GET`, `PATCH`, `DELETE /v1/photos/{id}`; `GET /v1/photos/{id}/thumbnail`; `GET /v1/photos/{id}/preview`; `PUT /v1/photos/order` |
| Display | `GET /v1/display`; `POST /v1/display/show`; `POST /v1/display/next`; `POST /v1/display/previous` |
| Wi-Fi | `GET /v1/wifi`; `GET /v1/wifi/networks`; `PUT /v1/wifi` |
| Power | `POST /v1/power/off`; `POST /v1/power/keep-awake` |
| Clock | `PUT /v1/time` (lets an offline frame take the time from the app) |
| Diagnostics | `GET /v1/logs`; `GET /v1/jobs/{id}` |

### 4.4 BLE outline

- One custom GATT service with a project-specific 128-bit UUID: a write
  characteristic, a notify characteristic, and a read-only information
  characteristic.
- Advertised only while awake, with local name `eink-<short id>` and service
  data carrying the short ID and state flags (provisioned, paired).
- A framing layer splits messages to the negotiated packet size, acknowledges
  in windows, and can resume an interrupted upload.
- Messages are the HTTP API's requests and responses (T7).
- Expected speed on the Zero W is a few kilobytes per second because its
  Bluetooth 4.1 chip lacks data length extension. The app therefore downsizes
  a photo to panel resolution before sending it over BLE. M5 measures this.

### 4.5 Security outline

Baseline to be turned into a reviewed design in M4-02:

- Pairing needs sight of the panel: the setup code is shown only on first
  boot or after pressing an Inky button.
- The app exchanges the code for a per-client token. Tokens are stored hashed
  and can be listed and revoked.
- HTTP requests carry the token. BLE sessions prove possession of it.
- Secrets in transit (the Wi-Fi passphrase) are encrypted to a key the app
  learned during pairing, on both transports.
- Whether the LAN side also needs TLS in the first release is O6.

### 4.6 Test strategy

| Level | What | Where it runs |
| --- | --- | --- |
| Unit | Domain logic, image pipeline against golden images, framing, drivers against simulators | Dev machine and CI, inside a `debian:trixie` container so library versions match the target |
| Contract | Every response checked against `api/openapi.yaml` | Dev machine and CI |
| API | Bruno collection, `sim` and `pi` environments | CI against the simulator; `make api-test ENV=pi` against the frame |
| Hardware-in-loop | pytest marked `hil`, run over SSH | The development board |
| BLE | `tools/ble_client.py` (bleak) from the dev machine, which has a Bluetooth adapter | Dev machine against the frame |
| Visual | Checklists in `brain/validation/`, signed off by the user | At the frame |

---

## 5. Milestones

### Phase A: backend, package, image

#### M0. Repository foundation

- [x] **M0-01** Initialise git; add `brain/` documents, `AGENTS.md`,
  `.gitignore`.
- [x] **M0-02** Add the MIT `LICENSE` (D13). Create the private repository
  `zoloft/clei-frame` with `gh` and push `main` (D12).
- [x] **M0-03** `README.md`: what the project is, hardware list, pointers to
  `brain/`.
- [x] **M0-04** Backend skeleton: `backend/pyproject.toml`, package
  `clei_frame`, version defined in one place, ruff and pytest configuration,
  one trivial test.
- [x] **M0-05** Development container: `debian:trixie` plus the same
  `python3-*` packages the `.deb` depends on. Tests and builds run in it.
- [x] **M0-06** `Makefile` with `lint`, `test`, `deb`, `deploy`, `logs`,
  `hil`, `api-test`, `image`. Targets that have nothing to do yet fail with a
  clear message.
- [x] **M0-07** `ci.yml`: lint and unit tests in the container on every push.
- [x] **M0-08** Update `AGENTS.md` with the real commands.

*Done when:* `make lint test` passes locally and in CI.

#### M1. Hardware bring-up (gate G1)

Purpose: prove, with throwaway scripts, that this hardware stack can do the
wake cycle at all, and record the exact configuration that works. Scripts live
in `tools/lab/` and are committed so every experiment can be repeated. Results
go in the experiment log in `hardware.md`.

The user will be at the frame for the **(hands)** tasks (D15). They are
grouped into one ordered session in
[`validation/m1-hardware.md`](validation/m1-hardware.md), which is followed
top to bottom and filled in as it runs.

- [x] **M1-01** Stop and disable the legacy service; purge
  `clei-frame 0.2.0`; remove `/opt/clei-frame` and the old
  `/var/lib/clei-frame`. Done 2026-11-19; `apt autoremove` was previewed and
  deliberately not run, see findings in `hardware.md`.
- [x] **M1-02 (hands)** Physical stack recorded in `hardware.md`: Inky on top of
  the Witty Pi on top of the Pi, soldered header, power into the Witty Pi's
  USB-C, no battery yet.
- [x] **M1-03** Lab environment on the Pi: `~/lab-venv` with `inky` 2.6.0.
  `tools/lab/panel_test.py` draws colour bars and logs every BUSY transition
  with a timestamp; options for BUSY pin, SPI clock and refresh speed. The
  EEPROM reports Spectra 6, 1600x1200, display variant 21.
- [x] **M1-04 (hands)** Experiment: does the panel refresh in the stack as it
  is today? No: `show()` returned after 8.4 s, panel unchanged.
- [x] **M1-05 (hands)** Resolved without a clock change or a hardware change:
  the panel works, but the driver returns mid-refresh. Waiting for BUSY to be
  continuously high for 500 ms gives correct refreshes every time (T17). The
  reported SPI-clock fix was not needed.
- [x] **M1-06 (hands)** Measured with the debounced wait: normal 22.0 s,
  medium 15.9 s, fast 11.0 s per refresh. The user chose fast for everything
  (D17), so the ready dialogue costs about 11 s per refresh.
- [x] **M1-07** `tools/lab/witty_dump.py`: read-only dump of firmware ID and
  revision, voltages, current, temperature, RTC time, last action reason,
  alarms, power cut delay. Results in `hardware.md`: firmware `0x36` rev 1,
  RTC never set, power cut delay 5.0 s.
- [x] **M1-08** Give the Witty Pi its TXD signal. Resolved without
  `miniuart-bt`: `dtoverlay=gpio-led,gpio=14,label=witty-txd,trigger=default-on`
  makes the kernel hold GPIO14 high from boot, and Bluetooth keeps the PL011
  (T18). A `gpio=14=op,dh` firmware directive does not survive kernel pinctrl
  setup; details in `hardware.md`.
- [x] **M1-09 (hands)** Send SYS_UP, power off, confirm the power cut. Works:
  power is cut a few seconds after halt, and the kernel drops TXD itself, so
  the backend does not have to. Before the TXD fix the next boot was cut short
  after ~5 s; after it, the frame stays up.
- [x] **M1-10 (hands)** Switch with the Pi off: SSH answers about 45 s after
  power-on, and the reason register reads "button".
- [x] **M1-11 (hands)** Switch while running: a clean 260 ms pulse on GPIO4
  and nothing else. The daemon must act on that edge (M3-05).
- [x] **M1-12 (hands)** All four Inky buttons register (C is GPIO25 on this
  panel), the LED blinks on GPIO13, and one press of A produced two events
  255 ms apart, so the handler debounces (T19).
- [x] **M1-13 (hands)** RTC written and checked across a power cycle: it kept
  time. The system clock does **not** read it at boot, it restores
  fake-hwclock's last shutdown time and is minutes slow until NTP, which is
  why M3-02 sets the clock from the RTC first.
- [x] **M1-14** Bluetooth address. Cause: the BCM43430A1 firmware patch was
  missing. `bluez-firmware` installed; address is now `B8:27:EB:13:AC:30`.
  Recorded as decision T15.
- [x] **M1-15** Boot-time baseline recorded in `hardware.md`: 42.1 s total,
  13.8 s of it `NetworkManager`, which manages nothing here. Trimming is O13.
- [x] **M1-16** Outcome written up: `hardware.md` sections 2, 5 and 6, decisions
  T17, T18 and T19, and the runbook results in `validation/m1-hardware.md`.
  No hardware change was needed.

**Gate G1: met for boot, halt and power cut; the refresh criterion was not actually met.** Ten cycles each booted in ~45 s, halted, and had power cut in 9-10 s, with one
press each. The panel did **not** change during those cycles: the refresh wait
returned between internal phases and the image was never written, which the
captions showed afterwards. The refresh path was fixed later (T21) and
validated on a real photo, but the ten-cycle soak has not been repeated with
the fix in place. Treat the boot/halt/cut half as proven and the refresh half
as validated separately.

#### M2. Display pipeline and photo library

Everything here works without a network. Control is through the CLI over SSH.

- [x] **M2-01** Packaging skeleton in `backend/debian/`: `Architecture: all`,
  dependencies per T3 plus `fonts-dejavu-core` (the board has no fonts),
  vendoring of hash-pinned `inky` and `gpiodevice`, launchers, unit file,
  conffile. `make deb` builds in the container and runs lintian.
- [x] **M2-02** `make deploy`: copy the `.deb`, `apt install` it, restart the
  service, follow the log. Done against the frame on 2026-11-19.
- [x] **M2-03** `clei-frame-setup --check | --apply | --revert`: maintains a
  marked block in `config.txt` (SPI, I2C, `spi0-0cs`, and whatever G1
  requires), says when a reboot is needed. Called from `postinst`; the block
  is removed on purge.
- [x] **M2-04** Settings: typed model, layering per T14, unit tests.
- [x] **M2-05** Device identity: UUID derived from the Pi serial number so it
  survives reflashing, random and persisted if no serial; short ID; default
  hostname string.
- [x] **M2-06** Storage: SQLite schema with versioned migrations, photo file
  layout, atomic file writes. Tests include interrupted writes.
- [x] **M2-07** Display interface with two implementations: the inky adapter
  (pins, SPI clock and speed from settings; exclusive access; timing metrics)
  and a simulator that writes PNG files.
- [x] **M2-08** Image pipeline: bounded decode (size limits, reduced-size JPEG
  decoding), EXIF orientation, frame orientation, fit modes (cover, contain
  with background), resize, tone controls, six-colour dithering to a
  palettised PNG, thumbnail. Golden-image tests.
- [x] **M2-09** Screen renderer: ready dialogue, setup screen with QR and
  code, information screen, error screen. Golden-image tests.
- [x] **M2-10** Job queue: one worker serialises ingest and refresh jobs,
  merges repeated button presses, reports progress.
- [x] **M2-11** Library service: add, list, delete, reorder, current, next,
  previous (wrapping), show.
- [x] **M2-12** Inky buttons and LED in the daemon: a thread reads edges,
  `domain/buttons.py` debounces and maps them, and the app runs the action
  (next, previous, info, power off). The LED is lit while the panel refreshes.
  Mapping is a setting, defaulting to O9's proposal. Power off refuses to act
  while SYS_UP is disabled, and says so on the panel, because halting without
  a power cut leaves a powered, unreachable Pi.
- [x] **M2-13** Application skeleton serving only the local control socket,
  and `clei-framectl` as its client: `status`, `photo add|list|rm|show|next|prev`,
  `screen ready|setup|info`, `display test-pattern`. M4 later adds the network
  listener to the same application.
- [x] **M2-14** Ready-dialogue sequence per D3: show, wait five seconds after
  the refresh completes, restore the photo. A button press during the dialogue
  goes straight to the requested photo.
- [ ] **M2-15** Measure on the Zero W: ingest time for a 12-megapixel JPEG,
  peak memory, button press to refresh start. Record in `hardware.md`.
- [ ] **M2-16** Settle O4 with the measurements from M1-06 and M2-15.
- [ ] **M2-17 (hands)** Visual validation, recorded in
  `brain/validation/display.md`: colour bars, gradients, a portrait with skin
  tones, black text, landscape and portrait sources, cover and contain, twenty
  refreshes in a row for ghosting. Tune default tone settings. User signs off.

*Done when:* with the daemon installed from the `.deb`, photos added with the
CLI appear correctly on the panel, the Inky buttons cycle them, and the user
has signed the display checklist.

**Status 2026-11-19:** photos added over the CLI appear on the panel and the
user accepted the quality at normal speed; buttons in the daemon, the ingest
timing measurement (M2-15), the O4 decision (M2-16) and the full checklist
(M2-17) are still open.

#### M3. Power lifecycle

- [x] **M3-01** Witty Pi driver: register map, verified writes with read-back,
  detection, cut delay and low-voltage threshold, plus the SYS_UP pulse.
  Unit tests against a fake bus. The RTC half moves to M3-02 and the alarm
  handling to the milestone that needs it.
- [ ] **M3-02** Start-up, hardware stage: detect the board, set the system
  clock from the RTC when the RTC is valid, read the wake reason, send SYS_UP
  as established in G1, clear alarms and alarm flags (D2).
- [ ] **M3-03** Lifecycle state machine as pure code: booting, starting
  services, ready, awake, shutting down. Idle timer (default per O10),
  activity sources, keep-awake leases. Unit tests for every transition.
- [ ] **M3-04** Shutdown sequence: refuse new jobs, let a running refresh
  finish (a cut mid-refresh latches the panel: measured, it needs ~2 minutes
  unpowered to recover), write network time to the RTC, close the database,
  save the session log, power off. **Blocked on O14**: with BUSY on GPIO17 the
  SYS_UP pulse that the power cut needs also wedges the panel, so the reroute
  in [`validation/reroute-busy.md`](validation/reroute-busy.md) comes first.
- [ ] **M3-05** Witty Pi switch while running: a falling edge on GPIO4
  requests power-off. Ignore the line while it settles after boot.
- [ ] **M3-06** Stay-awake controls (T11): a setting, a flag file on the boot
  partition that can be created from any computer, and
  `clei-framectl keep-awake`. Power backend `none` when no Witty Pi is found.
- [ ] **M3-07** Supply monitoring: expose voltage and current in status; set
  the low-voltage threshold; show a low-battery note on the ready dialogue.
  Only if M1-07 shows the readings mean something on the Mini.
- [ ] **M3-08** Persistent session log: the last few wake sessions, size
  capped.
- [ ] **M3-09** Start-up time: start before the network is up, import heavy
  modules after the hardware stage, trim services listed in M1-15 per O13.
  Record before and after in `hardware.md`.
- [ ] **M3-10 (hands)** Soak test, twenty wake cycles: press, ready dialogue,
  change photo with a button, idle power-off. No missed refresh, no failed
  power cut, clock still right.

*Done when:* without any network the frame wakes on the switch, shows the
ready dialogue, changes photos on the Inky buttons, powers itself off, and can
be held awake for development.

#### M4. HTTP API, discovery, pairing, Wi-Fi (gate G2)

- [x] **M4-01** Write `api/openapi.yaml` version 1: 22 paths, the error model,
  and the compatibility rule (additive changes only within `/v1`). Its
  invariants are asserted in `tests/test_openapi.py`.
- [x] **M4-02** `brain/security.md`: threat model, pairing protocol, token
  storage, secret encryption, and a written position on O6 (plain HTTP in v1,
  with the reasons and the upgrade path).
- [x] **M4-03** Network listener: port from settings, 40 MB body limit, uploads
  written to a temp file, problem-detail error handlers, access log off (the
  ring buffer and the journal are enough). Activity feeding the idle timer
  waits for M3-03.
- [ ] **M4-04** Contract tests: each route's responses validated against the
  spec; spec lint in CI.
- [x] **M4-05** Routes: info, status, settings (with wiring keys refused).
- [x] **M4-06** Routes: photos — list, upload as a raw body, rename, delete,
  reorder, thumbnail and preview. Jobs are reported inline for now; a job
  endpoint arrives with the upload-progress work.
- [x] **M4-07** Routes: display — current, show, next, previous.
- [x] **M4-08** Routes: power off (refusing with 409 when it cannot cut power),
  keep-awake leases, logs. The clock route is still open.
- [x] **M4-09** Pairing: window with a five-minute life and five attempts, code
  and QR on the panel, token issued once and stored hashed, client list and
  revoke, bearer auth on everything else.
- [x] **M4-10** mDNS: `_clei-frame._tcp` with TXT records for ID, API version,
  package version, name and paired state; address record for
  `<hostname>.local`; re-announced after pairing. Verified with
  `tools/mdns-smoke.py` against a running daemon.
- [x] **M4-11** Hostname: `eink-<short id>` applied when it differs, written to
  `/etc/hostname` and `/etc/hosts` together, with a validated override in
  settings. DietPi's own record is reported, not rewritten.
- [x] **M4-12** Wi-Fi backends (T9): status, scan and apply for ifupdown
  (DietPi) and NetworkManager, detected at start, with a null backend. An apply
  keeps the previous configuration and restores it when `ifup` fails, verified
  by tests. Applying on a real frame is still unproven — that is part of M4-16.
- [x] **M4-13** Routes: Wi-Fi status, scan and join. The passphrase must arrive
  sealed to the key from the pairing response (X25519 + HKDF + ChaCha20-Poly1305),
  so it never crosses the LAN in clear text even though the transport is HTTP.
- [ ] **M4-14** Simulator mode: `clei-frame --sim` runs the whole daemon on
  the dev machine and in CI.
- [x] **M4-15** Bruno collection in `api-tests/`: OpenCollection YAML, 12
  requests, environments `sim` and `pi`, chained pairing and assertions on
  every request. `make api-test` runs it against a throwaway simulator and CI
  does the same. Wi-Fi join is the one gap, because sealing a passphrase needs
  crypto the YAML runner cannot do.
- [x] **M4-16 (hands)** Validation on the real frame, recorded in
  `brain/validation/backend.md`: the full Bruno run passed 12/12 against the
  frame, pairing and re-advertisement worked, discovery worked from the LAN,
  and the hostname landed. Four defects were found by deploying and fixed. Not
  covered: the Wi-Fi join (needs the sealed-secret path the app will use), and
  the panel-quality checklist below.

**Gate G2 (D11).** The Bruno suite passes against the real frame, and the user
has signed both validation records (`display.md`, `backend.md`). Phase B does
not start before this.

#### M5. BLE transport

- [x] **M5-01** Write `api/ble-protocol.md`: UUIDs, advertising payload,
  framing, acknowledgement and resume, mapping to the API, session security,
  limits, version negotiation.
- [x] **M5-02** Spike on the Zero W, done with the vendored `bless` rather
  than a hand-written D-Bus layer: discovery, info, pairing, commands and a
  chunked upload all worked from the host's adapter. Throughput is the problem
  it exposed: 0.08 KiB/s at MTU 23 with a round trip per chunk (T22).
- [x] **M5-03** Bluetooth prerequisites: a controller with the placeholder
  address `AA:AA:AA:AA:AA:AA` is reported and not advertised (tested against a
  fake sysfs); the package Recommends `bluez` and `bluez-firmware`; the unit is
  ordered after `bluetooth.service` but does not require it, so a frame without
  a controller still runs. Measured on the frame: real address
  `B8:27:EB:13:AC:30` once `bluez-firmware` was installed.
- [x] **M5-04** Framing library as pure Python with test vectors in
  `api/ble-test-vectors.json`; the app and the tools share them.
- [x] **M5-05** GATT server and the tunnel into the application; session
  authentication; a queue so the write handler never blocks the radio. The
  transport optimisations in T22 are still open.
- [x] **M5-06** `tools/ble_client.py`: any API call, photo upload, MTU probing,
  windowed pipelining and a benchmark, run from the dev machine.
- [~] **M5-07 (hands)** Wi-Fi control moved into the service, so
  `wifi.status`, `wifi.scan` and `wifi.join` work over the tunnel with the
  passphrase sealed to the pairing key. Validated live against the frame for
  the read-only half: status reports the real SSID and address, and a scan
  finds six networks in ~13 s. Two defects found on the way: ifupdown's
  `status()` depended on `iwgetid`, which DietPi does not install, and `scan()`
  only read the supplicant's cache. Both fixed. The join half is not exercised
  yet: a failed change leaves the frame unreachable until someone touches it,
  so it is a hands-on step.
- [~] **M5-08** Photo upload over BLE works, and at 2.79 KiB/s a 40 KB photo
  takes about fifteen seconds (T22). Resume after a dropped connection is
  implemented by offset but not yet exercised; the panel-sized JPEG size the
  app should send is still to be chosen.
- [x] **M5-09** Wi-Fi and BLE together on the shared radio: uploads, commands
  and a Wi-Fi scan all completed while the frame was associated, with no stall
  in either direction. The scan itself takes ~13 s; the event loop keeps
  serving because it runs in a thread.

*Done when:* using only BLE from the dev machine, a frame with no Wi-Fi is
provisioned and displays an uploaded photo.

#### M6. Release engineering

- [x] **M6-01** Package hardening. Lintian is clean with no overrides and
  manual pages cover all three commands. Install, reinstall (the path
  `make deploy` uses), remove and purge were exercised: data and settings
  survive reinstall and remove, purge removes both. The unit is sandboxed
  (T10); `PrivateTmp` stays off because it breaks `wpa_cli`'s control socket,
  which Wi-Fi status and scanning use.
- [ ] **M6-02 (hands)** Install test on Raspberry Pi OS 13 Lite, which
  exercises the NetworkManager backend. Needs a second SD card.
- [x] **M6-03** Image spike: reproduced DietPi's preinstalled-edition method
  for ARMv6 under `qemu-arm` in a privileged container. The package installs,
  the daemon runs and answers `/v1/info` under emulation, and the image is
  marked stage 10 with firstboot disabled. Documented in `image/README.md`
  with the base image pin and the measured obstacles. Two package defects
  surfaced: `clei-frame-setup` dropped SPI/I2C lines when the Witty Pi was
  added to an existing block, and a build machine has no I²C bus to detect it
  (new `CLEI_FRAME_ASSUME_WITTYPI`, T23).
- [x] **M6-04** `image/build.sh`: the base is pinned by URL, date, SHA-256 and
  a vendored signing key, and both checks run (T23). The `.deb` and
  `bluez-firmware` are installed under `qemu-arm`, `clei-frame-setup --apply`
  runs with the Witty Pi assumed, and there is no `apt autoremove` anywhere
  (T16). Logs, caches, apt lists, SSH keys and the machine ID are cleared.
  The script shrinks the filesystem, rewrites the partition table, truncates,
  compresses with `xz` and writes a checksum; it also boots the daemon inside
  the image and requires `/v1/info` to answer. Output: 255 MiB compressed,
  1.47 GiB unpacked, about ten minutes per build.
- [~] **M6-05** First boot of a flashed card: unique ID and hostname,
  filesystem resize, new host keys, setup screen appears. First attempt
  (rc2, 2026-11-24): the card booted, showed the pairing code and paired over
  Bluetooth, then `wifi.join` failed with `ifup: unknown interface wlan0`,
  because DietPi declares `wlan0` in the first-boot service the image
  disables. Fixed in rc3 together with scanning before any supplicant runs,
  the interface restart moving to its own systemd unit, and named join
  failures; record in `brain/validation/first-boot.md`. Second attempt (rc3):
  pairing, the Wi-Fi join over Bluetooth, mDNS and a photo upload over the
  LAN all worked. Still to observe: filesystem resize and host keys (SSH is
  off on that card). Three defects found: `/v1/status` reports Wi-Fi as
  disconnected (placeholder), the clock is never set after a join, and
  `PUT /v1/time` has no route. Pre-seeding Wi-Fi through `dietpi-wifi.txt`
  does not work on this image.
- [x] **M6-06** Image security (O5, T24): no password is accepted over the
  network. Dropbear is off in release images, runs with `-s` (passwords
  refused), and is enabled only by an `ssh` file on the boot partition, with
  `authorized_keys` beside it. Host keys are generated on the device. The
  `-dev` image pre-seeds the building user's key. Verified by mounting both
  images and running the opt-in with a stand-in `systemctl`: release logs the
  disable call and creates no keys; dev installs three host keys and the
  authorised key.
- [ ] **M6-07 (hands)** ARMv6 image: flash a spare card, boot the dev board,
  provision over BLE, push a photo.
- [ ] **M6-08 (hands)** ARMv8 image on the Zero 2 WH, including a rerun of the
  G1 cycle test on that board. Needs the board (O11).
- [x] **M6-09** Release workflow: `.github/workflows/release.yml` checks the
  tag against `backend/debian/changelog`, builds the `.deb`, then the ARMv6
  and ARMv8 images in parallel (registering binfmt and loop devices on the
  runner), verifies the checksums, writes `SHA256SUMS` and publishes a GitHub
  Release. A manual run does everything except publish. Tags with a suffix are
  pre-releases. `v0.1.0-rc1` was published this way with the package, both
  images and their checksums; the companion app joins the same release from
  M9-02 (D19).
- [ ] **M6-10** User documentation: assembly notes from G1, flashing,
  installing the `.deb` on an existing system, troubleshooting.

*Done when:* a tagged GitHub Release carries the `.deb` and two images, and a
freshly flashed card has passed M6-07.

### Phase B: companion app

Starts only after gate G2. Detailed tasks are refined when the phase begins,
against the API and BLE contracts as they then stand.

#### M7. App foundation and LAN path

- [ ] **M7-01** Set up the app toolchain on the user's Mac (D16): JDK,
  Android SDK, Xcode, a free Apple ID for signing development builds. The
  Linux dev machine builds Android and desktop only. Without a developer
  account, builds on the iPhone expire after seven days and must be
  reinstalled.
- [ ] **M7-02** Scaffold `app/`: shared module, Compose Multiplatform UI
  module, iOS wrapper, version catalog, lint, CI builds for Android and
  desktop on Linux and for iOS on a macOS runner.
- [ ] **M7-03** Time-boxed spikes: Kable scanning and connecting from a
  packaged JVM app on macOS, including the Bluetooth permission; dns-sd-kt
  discovery on all three platforms. Confirms or reopens T13.
- [ ] **M7-04** API client matching `api/openapi.yaml`, tested in CI against
  the simulator backend.
- [ ] **M7-05** Discovery: browse mDNS, list frames by ID and name, manual
  address entry.
- [ ] **M7-06** Pairing: scan the QR on Android and iOS, type the code
  anywhere; token kept in the platform's secure storage.
- [ ] **M7-07** Dashboard: status, current photo, keep the frame awake while
  the app is in front, power off.
- [ ] **M7-08** Library: thumbnails, add from gallery or files, crop to the
  frame's aspect ratio, upload with progress, delete, reorder, show now.
- [ ] **M7-09** Settings: name and hostname, orientation, fit, idle timeout,
  Wi-Fi.
- [ ] **M7-10** Sleeping-frame experience: tell the user to press the switch;
  queue changes and deliver them on the next connection.

*Done when:* on Android, iOS and macOS, over the LAN, a user can pair, upload,
show and manage photos.

#### M8. App BLE path

- [ ] **M8-01** BLE scan merged with LAN results by device ID; choose the LAN
  when available, BLE otherwise.
- [ ] **M8-02** Kotlin framing implementation passing
  `api/ble-test-vectors.json`.
- [ ] **M8-03** BLE tunnel as a Ktor engine, with session security.
- [ ] **M8-04** First-time setup: find an unprovisioned frame, pair, set up
  Wi-Fi, switch to the LAN.
- [ ] **M8-05** Photo upload over BLE: downsize to panel resolution,
  progress, resume.
- [ ] **M8-06** Permission flows and failure states on each platform.

*Done when:* a freshly flashed frame is set up and loaded with a photo from
each platform, with no SSH.

#### M9. App release

- [ ] **M9-01** Signing and distribution for each platform (store, TestFlight,
  direct download; macOS notarisation). The iOS and macOS parts need an Apple
  developer account (O8). Android distribution does not.
- [ ] **M9-02** App release workflow: build the Android, iOS and macOS
  artifacts and attach them to the same GitHub Release as the `.deb` and the
  images (D19). The release job already downloads every artifact, so this adds
  jobs and a `needs:` entry, not a second release.
- [ ] **M9-03** User guide and an end-to-end acceptance checklist run by the
  user.

---

## 6. Risks

| Risk | Effect | Response |
| --- | --- | --- |
| Panel does not refresh with the Witty Pi attached | No product on this hardware | M1 first; software options, then O3 (hardware change) |
| Shared GPIO17 breaks SYS_UP or BUSY | Battery drain or unreliable refresh | M1-09; reroute BUSY if needed |
| Power not cut after shutdown | Battery drain | M1-08, M1-09, soak test M3-10 |
| Ready dialogue makes every wake slow | Poor experience, more battery per wake | Measure in M1-06; O4; LED as alternative |
| Zero W too slow for ingest or start-up | Sluggish frame | T1, T5; budgets recorded in M2-15 and M3-09 |
| BLE throughput on the Zero W | Uploads over BLE take about a minute | Downsize in the app; resume; measure in M5-08 |
| Hand-written BLE layer on BlueZ misbehaves | Unreliable fallback path | Spike M5-02 before committing |
| DietPi preinstalled-image procedure is brittle | No offline first boot | Spike M6-03; fall back to DietPi's own build script |
| Remote session lost when the frame powers off | Stalled development | Stay-awake controls M3-06; flag file works from the SD card |
| JVM Bluetooth on macOS | No macOS BLE | Spike M7-03; fallback in T13 |
| GPIO17 shared with the Witty Pi | No power cut, or a wedged panel; blocks battery operation | Never drive it (T20); hardware reroute in O14 |
| No Apple developer account | iOS and macOS apps cannot be distributed; iPhone test builds expire weekly | Develop with a free Apple ID; O8 before M9-01 |
| GitHub Actions minutes on a private repository | Image and macOS builds exhaust the monthly allowance | Build images only on tags; keep every build runnable locally; O12 |

## 7. Working rules for this plan

- Tick a task in the same commit that completes it.
- When a task turns out to be several, split it here before starting.
- A measurement or surprise goes in `hardware.md`; a choice goes in
  `decisions.md`; anything that needs the user's answer goes in
  `open-questions.md`. The plan links to them and does not duplicate them.
- Do not start a milestone past a gate that has not been met.
