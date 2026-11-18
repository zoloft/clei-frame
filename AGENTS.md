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

## Current state

Planning only. There is no code, no Makefile and no CI yet; milestone M0 in the
plan creates them. Update this file when that changes (task M0-08).

The remote is `git@github.com:zoloft/clei-frame.git` (private). Work happens
on `main`.

## Repository map

| Path | Content |
| --- | --- |
| `brain/plan.md` | Milestones, tasks, gates, risks |
| `brain/decisions.md` | Decision log |
| `brain/open-questions.md` | Questions waiting for the user or for a measurement, and resolved ones |
| `brain/hardware.md` | Board audit, pin map, known hardware problems, experiment log |
| `brain/validation/` | Signed-off validation records (created in M2 and M4) |

The planned layout for code (`backend/`, `api/`, `api-tests/`, `image/`,
`tools/`, `app/`) is described in section 4.1 of the plan.

## The development board

```
ssh dietpi@192.168.1.71
```

- Key login, passwordless `sudo`.
- It is a **Pi Zero W** (ARMv6, one core), not a Zero 2 W. Commands are slow:
  `apt-cache` takes seconds per package, importing FastAPI takes 15 s. Use
  generous timeouts.
- Shell quoting over SSH is fragile. Write a script locally and run it with
  `ssh dietpi@192.168.1.71 bash -s < script.sh`.
- `i2cdetect` and friends are in `/usr/sbin`; use `sudo`.
- Logs are kept in RAM and vanish at power-off.
- Until task M1-01 is done, the old `clei-frame 0.2.0` prototype is installed
  and running on port 8000. It is not this project's code.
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
  not add FastAPI (decision T1).
- **Layering:** `domain/` and `imaging/` stay free of hardware and network
  imports; every hardware or system dependency has a simulator.
- **Gates:** do not start work beyond a gate (G1, G2) that has not been met.
  In particular, no companion app work before G2.

## Ending a session

1. Update the status table in `brain/plan.md` (position, next task, blockers).
2. Make sure experiment results and decisions are written down.
3. Leave the working tree clean and committed.
