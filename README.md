# Clei Frame

A battery-powered e-ink photo frame built from a Raspberry Pi Zero class board,
a Pimoroni Inky Impression 13.3" panel and a UUGear Witty Pi 4 Mini.

The Pi is off most of the time. Pressing the switch on the Witty Pi powers it
up; the frame shows a short "ready" screen, then stays awake for a few minutes
so photos can be changed with the panel's buttons or from a phone. When it goes
idle it shuts down and the Witty Pi cuts power, leaving the last photo on the
panel.

The panel keeps its image without power, so the frame can stay asleep for
months on a battery.

## Status

Planning is finished and the repository skeleton is being built. There is no
working software yet; milestone M0 in [`brain/plan.md`](brain/plan.md) is the
current position. The table at the top of that file is always the source of
truth.

## What will be delivered

- A Debian package installable on any Raspberry Pi running a Debian 13
  (trixie) based system, including Raspberry Pi OS and DietPi.
- Flashable DietPi images, one for ARMv6 boards (Pi Zero, Zero W) and one for
  ARMv8 boards (Pi Zero 2, 3, 4), both with the package preinstalled so the
  first boot needs no network.
- A companion app for Android, iOS and macOS that finds the frame on the local
  network or over Bluetooth, pairs with it by scanning a code shown on the
  panel, sets up its Wi-Fi and manages its photos.

## Hardware

| Part | Role |
| --- | --- |
| Raspberry Pi Zero W / Zero 2 WH | Runs the backend |
| Pimoroni Inky Impression 13.3" | 1600×1200 six-colour e-ink panel |
| UUGear Witty Pi 4 Mini | Power switch, real-time clock, supply monitoring |

Pin conflicts between the two boards, the fixes for them and the measurements
taken on the development board are in [`brain/hardware.md`](brain/hardware.md).

## Repository layout

| Path | Content |
| --- | --- |
| `brain/` | Plan, decisions, open questions, hardware notes |
| `backend/` | Python backend and its Debian packaging |
| `api/` | HTTP contract, BLE contract, shared test vectors |
| `api-tests/` | Bruno collection used to validate the API |
| `image/` | DietPi image builder |
| `tools/` | Deployment script, hardware experiments, BLE test client |
| `app/` | Kotlin Multiplatform companion app |
| `devcontainer/` | The Debian 13 container everything is developed and tested in |

## Development

Every routine action goes through the `Makefile`; run `make` for the list.

```sh
make container    # build the Debian 13 development container
make check        # lint and unit tests, inside the container
```

The container matters: the backend runs on Debian 13 packages, not on whatever
Python happens to be installed on the development machine.

Hardware work uses the board reachable as `dietpi@192.168.1.71`. See
[`AGENTS.md`](AGENTS.md) for the rules around it.

## Documentation

- [`brain/plan.md`](brain/plan.md): milestones, tasks, gates and risks.
- [`brain/decisions.md`](brain/decisions.md): why things are the way they are.
- [`brain/open-questions.md`](brain/open-questions.md): what is still undecided.
- [`brain/hardware.md`](brain/hardware.md): the board, its pins and its
  quirks.
- [`AGENTS.md`](AGENTS.md): how to resume work on this project.

## Licence

MIT. See [`LICENSE`](LICENSE).
