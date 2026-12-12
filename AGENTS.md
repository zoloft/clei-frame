# AGENTS.md

Clei Frame is a battery-powered e-ink photo frame: a Raspberry Pi Zero W or
Zero 2 WH, a Pimoroni Inky Impression 13.3" panel and a UUGear Witty Pi 4 Mini.
This repository will hold the Python backend, its Debian package, a DietPi
image builder, and later a Kotlin Multiplatform companion app.

## Start here

1. Read the status table at the top of `brain/plan.md`. It names the next task
   and anything blocking it.
2. Read `brain/decisions.md`. User decisions (D) are requirements. Technical
   decisions (T) say when they may be reopened.
3. Read `brain/open-questions.md`. Open questions (O) need the user's answer
   or a measurement; do not decide them alone.
4. Read `brain/hardware.md` before touching anything that involves the board.
5. Read `DESIGN.md` before designing or implementing any companion app UI.

## Current state

Milestone M4 is complete and validated on the frame: the HTTP API, pairing,
mDNS, hostname and Wi-Fi are working, and the Bruno collection passes 12/12
against the real board (`brain/validation/backend.md`).

One thing blocks battery operation: the frame cannot cut its own power, because
the Witty Pi's SYS_UP shares GPIO17 with the panel's BUSY line (O14, decision
T20). The software half of the reroute is ready; the solder joint is pending.

Milestone M1's soak proved boot, halt and power cut ten times over; the panel
refresh in those cycles was not actually happening, which was found and fixed
afterwards (T21).

The remote is `git@github.com:zoloft/clei-frame.git` (private). Work happens
on `main`.

### The frame, as it stands

Since 2026-11-24 the board runs a card flashed from the `v0.1.0-rc3` release
image, commissioned over Bluetooth, with later fixes installed by
`make deploy`. The older hand-built DietPi card (lab scripts, `~/lab-venv`,
the `dietpi` login) is with the user and is no longer what boots.

- Stack: Inky Impression 13.3" on a Witty Pi 4 Mini on a Pi Zero W, on a
  battery through the Witty's USB-C. All Witty pins are connected **except
  physical pin 11 (GPIO17)**, so SYS_UP is absent and `power off` is `never`.
  The panel's BUSY line is consequently unread and every refresh hits the
  30 s cap; the fix is the GPIO23 reroute in
  `brain/validation/reroute-busy.md`.
- Boot config: one block managed by `clei-frame-setup`, holding
  `dtparam=spi=on`, `dtparam=i2c_arm=on`, `dtoverlay=spi0-0cs` and
  `dtoverlay=gpio-led,gpio=14,label=witty-txd,trigger=default-on` (holds TXD
  high so the power board does not cut power at boot, decision T18). The
  file as DietPi shipped it is at `/boot/firmware/config.txt.clei-frame-backup`.
- Nothing may drive GPIO17 (decision T20): it is the panel's BUSY line, and
  the Witty Pi latches it low after a SYS_UP pulse, which wedges the panel
  until a power cycle.
- The daemon is installed and enabled: `clei-framectl status` shows it, and
  `make deploy` upgrades it. Deploy uses `dpkg -i`, because apt skips a package
  whose version has not changed.
- The frame is paired with one client (`tools/ble_client.py`, whose token is
  in `~/.config/clei-frame/tokens.json` on the development machine). To pair
  another, press the information button twice within a minute: the panel
  shows a new code.
- SSH is on because `ssh` and `authorized_keys` are on the boot partition
  (T24). Removing `ssh` turns it off at the next boot.

## Routine commands

Everything goes through the `Makefile`. Nothing runs on the host Python; every
target executes inside the Debian 13 development container, which carries the
same libraries the frame will run.

| Command | What it does |
| --- | --- |
| `make` | List targets |
| `make container` | Build or rebuild the development container |
| `make check` | Lint and unit tests; what CI runs |
| `make lint`, `make format` | Check, or apply, formatting and lint fixes |
| `make test`, `make types` | Unit tests, type check |
| `make logs`, `make pi` | Follow the daemon log, open a shell on the frame |
| `make deb`, `make deploy` | Build the `.deb`, install it on the frame |
| `make api-test` | Bruno collection against a throwaway simulator |
| `make image` | Build the flashable DietPi image (Docker, privileged) |

The container is the only supported way to run the backend's tests. If a
command needs a new library, add the Debian package to
`backend/apt-dependencies.txt` and rebuild the container; it fails loudly if
the list and the imports disagree.


## Repository map

| Path | Content |
| --- | --- |
| `DESIGN.md` | Companion app design system, tokens, screen inventory, and Figma link |
| `brain/plan.md` | Milestones, tasks, gates, risks |
| `brain/decisions.md` | Decision log |
| `brain/open-questions.md` | Questions waiting for the user or for a measurement, and resolved ones |
| `brain/hardware.md` | Board audit, pin map, known hardware problems, experiment log |
| `brain/validation/` | Validation records: the M1 hands-on runbook, later the signed display and API checklists |
| `backend/` | Backend package, dependency list, tests |
| `devcontainer/` | The Debian 13 container used for development, tests and CI |

The planned layout for the code that follows (`api/`, `api-tests/`, `image/`,
`tools/`, `app/`) is described in section 4.1 of the plan.

## The development board

```
ssh root@192.168.1.71
```

- Key login as `root`, no password logins at all. The server is Dropbear,
  which has no SFTP: `scp` fails, so copy files with
  `ssh root@192.168.1.71 'cat > file' < file`.
- It is a **Pi Zero W** (ARMv6, one core), not a Zero 2 W. Commands are slow:
  `apt-cache` takes seconds per package, importing FastAPI takes 15 s. Use
  generous timeouts.
- Shell quoting over SSH is fragile. Write a script locally and run it with
  `ssh root@192.168.1.71 bash -s < script.sh`.
- `/dev/i2c-1` needs the `i2c-dev` module, which the package loads at boot
  from `/usr/lib/modules-load.d/clei-frame.conf`. `i2cdetect` is not installed.
- Logs are kept in RAM and vanish at power-off.
- The lab scripts in `tools/lab/` ran from `~/lab-venv` on the old card; this
  card has no such environment.
- The old `clei-frame 0.2.0` prototype is gone, purged on 2026-11-19.
- Bluetooth only has a real address because `bluez-firmware` is installed;
  without it `hci0` comes up as `AA:AA:AA:AA:AA:AA` and BLE must not be used.
- Once power management exists, the board switches itself off when idle. Keep
  it awake before a long session (plan task M3-06), and expect to ask the user
  to press the switch if it is off.

### Rules for the board

- Ask the user before anything marked **(confirm)** in the plan: editing
  `/boot/firmware/config.txt`, changing network configuration, removing
  packages, rebooting into a new boot configuration. The one standing
  approval is purging the old `clei-frame 0.2.0` package (decision D14).
- Tasks marked **(hands)** need the user at the frame. Prepare everything
  first, then ask once.
- Never change Wi-Fi settings on the board without a tested way back. It is
  only reachable over Wi-Fi.
- Never cut power or power off during a panel refresh.
- Never run `apt autoremove` on the board (decision T16): it offers to remove
  `bluez` and other packages the base image marks as automatic.
- Once the package exists, install code on the board only through the `.deb`.

## Working conventions

- **Commits:** small and self-contained, one logical change each, in
  Conventional Commits form (`feat(backend): ...`, `docs(plan): ...`,
  `build(deb): ...`). A commit that finishes a plan task also ticks it.
- **Tests travel with the code** they cover, in the same commit.
- **Never commit** Wi-Fi credentials, tokens, pairing codes, or build outputs
  (`.deb`, images).
- **Record as you go:** measurements and surprises in `brain/hardware.md`,
  choices in `brain/decisions.md`, anything that needs the user's answer in
  `brain/open-questions.md`. Supersede old decisions; do not rewrite them.
- **Dependencies:** the backend may only use Python packages available in
  Debian 13 (trixie), plus the two vendored libraries named in decision T3. Do
  not add FastAPI (decision T1). Runtime packages go in
  `backend/apt-dependencies.txt`; that file is the single source of truth for
  both the container and the `.deb`. Development-only tools (ruff) are the
  exception and must never be imported by the backend.
- **Layering:** `domain/` and `imaging/` stay free of hardware and network
  imports; every hardware or system dependency has a simulator.
- **Gates:** do not start work beyond a gate (G1, G2) that has not been met.
  In particular, no companion app work before G2.

## Ending a session

1. Update the status table in `brain/plan.md` (position, next task, blockers).
2. Make sure experiment results and decisions are written down.
3. Leave the working tree clean and committed.
