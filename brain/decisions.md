# Decision log

One entry per decision. "Owner" says who made the call: **user** decisions are
requirements; **agent** decisions are technical choices made during planning
and can be reopened if the listed trigger occurs. Add new entries at the end
of their section; never rewrite an old entry, supersede it.

## Product decisions (user, 2026-11-19)

| ID | Decision |
| --- | --- |
| D1 | Target both the Pi Zero W (dev board, ARMv6) and the Pi Zero 2 WH (ARMv8). |
| D2 | The frame is battery powered and off most of the time. The Witty Pi clock never wakes it: the only wake source is the Witty Pi switch. The RTC only keeps time. |
| D3 | Wake flow: the Witty Pi switch powers the system on. When the system is ready the panel shows a "ready" dialogue for 5 seconds, then the dialogue disappears. From then on the app can connect and the Inky buttons switch pictures. |
| D4 | The frame holds a library of photos. The displayed photo changes only when an Inky button is pressed or the app asks. No timed rotation. |
| D5 | The 0.2.0 prototype on the board is discarded. Clean rewrite, no API compatibility. |
| D6 | Companion app: Kotlin Multiplatform, shipping on Android, iOS and macOS. |
| D7 | Access control: the frame shows a setup code and QR on the panel; the app exchanges it for a token. |
| D8 | Repository on GitHub, built by GitHub Actions; releases carry the `.deb` and the images. |
| D9 | Default hostname is `eink-<first 8 hex digits of the device UUID>`. The app may override it. The full UUID is published over mDNS and BLE. |
| D10 | Deliverables: a Debian package installable on any Raspberry Pi, and a flashable DietPi-based image with the package preinstalled. |
| D11 | Order of work: the backend is validated over HTTP and photo display is validated on the panel before any companion app work starts. |
| D12 | The repository is `zoloft/clei-frame` on GitHub, private for now. |
| D13 | The project is licensed under MIT. |
| D14 | The `clei-frame 0.2.0` prototype may be purged from the development board without asking again. |
| D15 | The user will be at the frame for tasks that need hands on the hardware. |
| D16 | A Mac and an iPhone are available for app development. There is no Apple developer account yet; anything that needs one (TestFlight, App Store, notarisation) waits. |
| D17 | ~~Photos and screens use `fast`~~ Superseded by D18. |
| D18 | Photos use the panel's `normal` refresh mode (~23 s) and text screens use `fast` (~10.5 s). On a real photo the user judged fast visibly duller and normal acceptable; text does not care about saturation. |
| D19 | GitHub Releases are the distribution channel for all three deliverables: the `.deb`, the OS images, and the companion app builds (Android, iOS, macOS) once they exist. This extends D8 rather than replacing it; the app assets join the same release from M9-02. |

## Technical decisions (agent, 2026-11-19)

### T1. Starlette + uvicorn, not FastAPI

FastAPI takes 15.5 s to import on the Zero W; Starlette with uvicorn takes
3.9 s. The frame is used in short wake windows, so start-up time is the
budget that matters. Request bodies are validated with pydantic (1.0 s).
*Reopen if:* the Zero W is dropped as a target.

### T2. The HTTP contract is written by hand in `api/openapi.yaml`

FastAPI would have generated the schema; without it the spec is the source of
truth. Tests check the server against it, Bruno imports it, and the Kotlin
client is generated from or checked against it.

### T3. One architecture-independent `.deb` using distribution Python packages

`Architecture: all`. Dependencies come from Debian 13 (trixie) packages:
starlette, uvicorn, pydantic, numpy, pillow, spidev, smbus2, libgpiod,
dbus-fast, zeroconf, cryptography, qrcode. The two pure-Python libraries that
Debian lacks (`inky`, `gpiodevice`) are pinned by hash and vendored into the
package's private directory, `/usr/lib/clei-frame/vendor`. Nothing is written
to the system `dist-packages`. One artifact covers ARMv6 `armhf`, ARMv7
`armhf` and `arm64`, installs offline, and needs no compiler on the Pi.
*Consequence:* supported systems are trixie-based (Raspberry Pi OS 13,
DietPi 9.x on trixie). Bookworm ships pydantic 1.x and is not supported.
*Reopen if:* a needed library version is missing from trixie.

### T4. Use the `inky` library (2.6.0 or newer) behind an adapter

It is maintained and already carries the EL133UF1 fixes. The adapter owns the
pin and SPI settings so a rerouted BUSY pin or a lower SPI clock is
configuration, not a fork.
*Reopen if:* M1 shows the library cannot be made reliable on this stack.

### T5. Images are processed when they arrive, not when they are shown

Upload triggers decode, crop, resize and dithering once. The result is stored
as a 6-colour palettised PNG at panel resolution. Showing a photo is then only
a file read and an SPI transfer. This keeps button presses fast on the Zero W.

### T6. BLE peripheral written directly on BlueZ D-Bus with `dbus-fast`

`dbus-fast` is packaged in trixie. `bless` 0.3.0 needs `bleak>=1.1.1` while
trixie ships 0.22.3, and `bluez-peripheral` has had only alpha releases since
2022. The GATT surface needed is small (one service, three characteristics).
*Reopen if:* the M5 spike shows the hand-written layer is unreliable.

### T7. BLE carries the same API as HTTP

A framed request/response tunnel over two characteristics feeds requests into
the same application object that serves HTTP. Handlers, validation and
authentication exist once. On the app side the BLE link is a second transport
under the same client.

### T8. mDNS from inside the daemon with python-zeroconf

Service type `_clei-frame._tcp`. No avahi dependency; TXT records can change
at run time (paired state, name).

### T9. Wi-Fi configuration behind an interface with two backends

DietPi uses ifupdown + wpa_supplicant; Raspberry Pi OS uses NetworkManager.
The backend is detected at start. The ifupdown backend is built first because
it is what the image runs.

### T10. Daemon runs as root inside a systemd sandbox (first version)

It must set the clock, power off, rewrite Wi-Fi configuration, change the
hostname and register with BlueZ. A privilege-separated helper is a hardening
task for later, not a prerequisite.

The first sandbox is in the unit: no new privileges, read-only `/usr`, `/boot`
and `/etc` except the four files it writes, no home, no kernel tuning, no
namespaces. `PrivateTmp` is deliberately **not** used: with a private `/tmp`,
`wpa_cli`'s control socket times out ("STATUS command timed out"), which
breaks Wi-Fi status and scanning. Measured on the frame, 2026-11-23.

### T11. Power management degrades to "none" without a Witty Pi

If no Witty Pi answers at `0x08` the daemon never powers off. This is what
makes the package usable on "any Raspberry Pi", and it gives a development
mode. A `stay-awake` flag does the same on a board that has a Witty Pi.

### T12. API tests with Bruno

Collections are plain YAML files in the repository (OpenCollection format,
the default since Bruno 3.1), editable in the GUI and runnable with `bru run`
locally and in CI. Insomnia was rejected because its git sync uses its own
format and is tied to account tiers; Hurl has no GUI for exploratory work.

### T13. Companion app libraries

Compose Multiplatform for UI on Android, iOS and macOS (macOS as a JVM desktop
app). Kable for BLE (Android, iOS, and JVM on macOS). dns-sd-kt for mDNS.
Ktor client for HTTP, with the BLE tunnel as a custom engine.
*Reopen if:* the M7 spike shows Bluetooth permission problems for a JVM app on
macOS; the fallback is to run the iOS build on Apple Silicon Macs.

### T14. State in SQLite, settings layered

Photo library and run-time state live in one SQLite file so a power cut cannot
leave a half-written manifest. Settings resolve as: built-in defaults, then
`/etc/clei-frame/config.toml`, then values changed through the API.

### T15. Bluetooth firmware is a prerequisite, not a package dependency

BLE only works when the controller has a real address, which needs
`bluez-firmware` from the non-free section. The `.deb` does not depend on it
(a Debian package should stay installable from main alone), but the images
ship it, the documentation lists it, and the daemon refuses to advertise with
a placeholder address and reports it as a configuration error.

### T16. Never run `apt autoremove` on the frame

The base image marks `bluez`, `build-essential` and others as automatically
installed. Once the old prototype was purged, `autoremove` offered to remove
`bluez` itself. Packages the project needs are marked manual, and the build
and documentation never call `autoremove`.

### T17. The display adapter owns the refresh wait

The `inky` library's own `_refresh_wait` returns part-way through a refresh on
this panel, after which the library powers the panel down and the image is
lost. The adapter therefore implements its own wait: after the refresh
command, wait until BUSY has been continuously high for 500 ms, with a
timeout, then power the panel down. BUSY must be read from the same thread
that drives SPI; a second thread reading the same line races the driver and
fails with `EPERM`.

Measured effect: 8.4 s (wrong) versus 19.5 s at normal speed, 8.3 s at fast,
with the image correct every time. See `hardware.md`.

### T18. TXD is held by a kernel LED, not by a UART swap

`dtoverlay=gpio-led,gpio=14,label=witty-txd,trigger=default-on` makes the
kernel claim GPIO14 and drive it high from boot, which is what stops the power
board from cutting power a few seconds after power-on. The alternative in
UUGear's installer, `dtoverlay=miniuart-bt`, moves Bluetooth onto the
mini-UART; it is not needed, and Bluetooth stays on the PL011 where it belongs.

The kernel drops the line at halt, so the backend does not have to, and the
power-cut delay stays at its current 5 s.

### T19. Button presses are debounced

A single press of button A registered twice, 255 ms apart. The button handler
ignores repeats within 300 ms. The same applies to the Witty Pi switch line on
GPIO4, whose pulse is 260 ms wide.

### T20. Never drive GPIO17

GPIO17 is the panel's BUSY line and the Witty Pi's SYS_UP input. Driving it
from the Pi leaves the Witty Pi holding it low, which makes every refresh look
unfinished and wedges the panel until the stack is power-cycled. The backend
never requests that line as an output, the lab SYS_UP unit is deleted, and
battery operation needs the hardware reroute in O3.

Consequence: with the current hardware the frame cannot cut its own power. It
runs on mains until O3 is decided.

### T22. Bluetooth: probe the write size, pipeline chunks

The first measured link ran at 0.08 KiB/s, which turned out to be an artifact:
`BleakClient.mtu_size` reports 23 unless asked, while the link accepted
500-byte writes. Framing at 500 bytes with 512-byte chunks pipelined four at a
time reaches **2.79 KiB/s**, round trips of 256 ms, and a 40 KB photo in about
fifteen seconds.

Rules for the app and the tools: never trust a reported MTU, probe it with a
write (`--probe-writes`); pipeline chunks and ack in windows; keep chunking so
an interrupted transfer can resume. Chunking stays, because resuming after a
disconnect is the property that matters.

### T21. Refresh completion is a 2 s stable high, with a per-speed cap

`_refresh_wait` is replaced by: wait until BUSY has been continuously high for
2 s. A shorter window returns between internal phases and powers the panel
down mid-refresh, which is how the image got lost. If BUSY never settles, give
up at a cap just past the measured time for that mode (normal 30 s, medium
20 s, fast 15 s), warn, and power the panel down anyway: hanging the frame is
worse than a doubtful refresh.


### T23. Images are prepared from a pinned DietPi base under emulation

The release image is a pinned DietPi ARMv6/ARMv8 release, not a hand-built
root filesystem. It is prepared on an x86 machine with Docker and `qemu-arm`:
the root filesystem is grown, the package and its dependencies are installed
in a chroot, the boot configuration is applied, then the image is marked as
already set up (`.install_stage` = 10, `dietpi-firstboot` disabled) so the
first boot only resizes, creates the swap file and continues.

Consequences:

- The base image is pinned by URL, date and checksum; its detached signature
  is verified as well, because the checksum comes from the same server.
- Builds run without a board, so `clei-frame-setup` accepts
  `CLEI_FRAME_ASSUME_WITTYPI=1`. A normal package install still probes I²C.
- The image is for a frame: the Witty Pi TXD overlay is always included and
  DietPi's serial console is disabled, since both want GPIO14.
- SSH is off and the base image's shared host keys are removed (M6-06 defines
  the opt-in and the `-dev` variant).
- Preparing the image needs a privileged container for loop mounts and
  chroot; that is a build-machine requirement, not a runtime one.

### T24. SSH is off, key-only, and opt-in through the boot partition

No network service accepts a password. Dropbear is disabled in release
images and always runs with `-s`, which refuses password logins; the image's
`ssh-opt-in` unit runs at every boot and decides whether the door exists.
Creating a file named `ssh` on the boot partition enables it, and an
`authorized_keys` file next to it is installed for root; removing `ssh`
disables it again. Host keys are generated on the device, so no two images
share them.

The `-dev` image pre-seeds `ssh` and `authorized_keys` from the building
user's public key (or `--ssh-key`), which makes development access possible
without a console.

Console login still uses DietPi's default password. That is physical access,
not network access, and it keeps a recovery path; locking the accounts would
make a misconfigured image unrecoverable without a card reader. M6-10 tells
the user to change it.

### T25. A failed probe never removes the Witty Pi boot line

`clei-frame-setup` adds `dtoverlay=gpio-led,gpio=14,...` when it finds the
Witty Pi on I2C, or when an image build assumes one. Once the line is in the
managed block it stays there, whatever later probes say; only `--revert`
removes it.

The reason is what happened on the first flashed card: installing a new
package there probed I2C, found no device node (the image did not load
`i2c-dev`), concluded there was no Witty Pi and rebuilt the block without the
line. The next boot would have let the power board cut power. The two
mistakes are not equal: keeping the line on a board without a Witty Pi costs a
serial console; dropping it on a board with one makes it unbootable until the
card is edited in a reader.

### T26. Pressing the information button twice reopens pairing

A paired frame shows no code, so a frame whose only paired device is lost, or
whose token was never saved, could not be paired again without a card reader.
Being able to press the frame's buttons is the same authority as reading the
code off its panel (D7), so the frame can reopen pairing by itself.

The gesture is the information button, twice within a minute; the information
screen says so. A long press was the first idea and is not available: the
panel buttons are read as falling edges only (T19), and holding one cannot be
told from pressing it without changing edge handling that was measured on the
board. *Reopen if:* the buttons are ever read on both edges.
