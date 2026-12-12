# Hardware notes

Facts about the hardware and the development board. Each entry says whether it
was **measured** on the board, **reported** by a third party, or is still
**unknown**. Update this file whenever an experiment in the plan produces a
result.

## Development board (audited 2026-11-18, read-only)

Reached with `ssh dietpi@192.168.1.71` (key login, passwordless `sudo`).

| Item | Value | Status |
| --- | --- | --- |
| Board | Raspberry Pi Zero W Rev 1.1 (BCM2835, revision `9000c1`), **not** a Zero 2 W | measured |
| CPU / RAM | ARMv6, 1 core, 475 MB RAM | measured |
| OS | DietPi 9.20.1, Raspbian 13 (trixie), `armhf`, kernel `6.12.62+rpt-rpi-v6` | measured |
| Python | 3.13.5, no `pip` | measured |
| Storage | 59 GB SD card, 2.7 GB used | measured |
| Boot time | 42 s (4 s kernel + 38 s userspace) | measured |
| Wi-Fi | `wlan0` managed by ifupdown + `wpa_supplicant.conf`. NetworkManager is installed but leaves `wlan0` unmanaged | measured |
| SSH server | Dropbear | measured |
| mDNS daemon | none (avahi is not installed) | measured |
| Logs | DietPi RAM log: the journal is lost at every power-off | measured |
| Clock | system clock only; no kernel RTC device | measured |
| I2C bus 1 | `0x08` (Witty Pi 4 Mini MCU) and `0x50` (Inky EEPROM) both answer | measured |
| SPI | `/dev/spidev0.0` present | measured |
| UART | `enable_uart=0`; no `/dev/serial*`, `/dev/ttyS0` or `/dev/ttyAMA0` | measured |
| Bluetooth | BlueZ 5.82, `hci0` up, real address `B8:27:EB:13:AC:30` after the fix below | measured |
| `dietpi` user groups | only `dietpi` (not in `spi`, `i2c`, `gpio`) | measured |

`/boot/firmware/config.txt` (non-comment lines):

```
hdmi_blanking=1
disable_overscan=1
gpu_mem_256=16
gpu_mem_512=16
gpu_mem_1024=16
disable_splash=1
dtparam=audio=off
dtparam=i2c_arm=on
dtparam=spi=on
enable_uart=0
dtparam=sd_poll_once
temp_limit=65
initial_turbo=20
dtoverlay=i2c1
dtoverlay=i2c1-pi5
dtoverlay=spi0-0cs
```

### Python import cost on the Zero W (measured, warm cache)

| Import | Time |
| --- | --- |
| bare interpreter | 0.3 s |
| `fastapi, uvicorn` | 15.5 s |
| `starlette.applications, starlette.routing, uvicorn` | 3.9 s |
| `uvicorn` | 2.9 s |
| `pydantic` | 1.0 s |
| `numpy, PIL.Image` | 2.9 s |
| `dbus_fast.aio` | 2.1 s |
| `zeroconf.asyncio` | 2.2 s |
| `smbus2, spidev, gpiod` | 1.2 s |

These numbers are why the backend uses Starlette and not FastAPI.

### Legacy package found on the board

`clei-frame 0.2.0` (maintainer "Spec Kitty", built 2026-01-27) is installed and
running as `clei-frame.service` on port 8000. Its source is not in this
repository. It is a prototype and is replaced, not extended:

- Installs a top-level Python package named `src`, plus `bless`, `inky`,
  `gpiodevice`, an `examples` directory and stray `README.md`/`LICENSE` files,
  straight into `/usr/lib/python3/dist-packages`.
- Witty Pi control is a stub: `request_shutdown()` only logs, voltage and
  temperature return `0.0`.
- Wi-Fi provisioning calls `nmcli`, which cannot work because ifupdown owns
  `wlan0`.
- The mDNS name is a new random ID on every start.
- No authentication on HTTP or BLE. BLE UUIDs sit in the Bluetooth SIG base
  range.
- Keeps one image; every upload deletes the previous one.
- Leftovers not owned by the package: `/opt/clei-frame/venv`,
  `/var/lib/clei-frame/images`.

A copy of its Python sources was read for reference only. Nothing on the board
has been changed.

## Target hardware

Current bench stack, top to bottom: **Inky Impression 13.3" → Witty Pi 4 Mini →
Raspberry Pi Zero W**, on a soldered 40-pin header. Power enters the Witty Pi's
USB-C connector; there is no battery or power bank in the setup yet, so every
measurement so far is on a 5 V supply.

| Part | Notes |
| --- | --- |
| Raspberry Pi Zero W (dev board) | ARMv6, Bluetooth 4.1 (no data length extension, so BLE transfers are slow) |
| Raspberry Pi Zero 2 WH (second target) | ARMv8, 4 cores, Bluetooth 4.2. Not yet connected or tested |
| Pimoroni Inky Impression 13.3" | Spectra 6, 1600×1200, controller EL133UF1 (two controllers, one per half) |
| UUGear Witty Pi 4 Mini | Power switch, RTC, temperature sensor behind one I2C device at `0x08` |

## Pin map (BCM numbering)

| GPIO | Inky Impression 13.3" | Witty Pi 4 Mini |
| --- | --- | --- |
| 2, 3 | I2C (EEPROM `0x50`) | I2C (MCU `0x08`) |
| 4 | | Switch line: button and MCU pull it low |
| 5 | Button A | |
| 6 | Button B | |
| 10, 11 | SPI MOSI, SCLK | |
| 13 | LED | |
| 14 (TXD) | | Monitored: must be high while running, low after halt |
| 16 | Chip select 1 | |
| **17** | **BUSY (panel drives it: high idle, low while busy)** | **SYS_UP (Pi pulses it after boot)** |
| 22 | Data/command | |
| 24 | Button D | |
| 25 | Button C (GPIO 16 on smaller panels) | |
| 26 | Chip select 0 | |
| 27 | Reset | |

Sources: `inky/inky_el133uf1.py` and `examples/spectra6/{buttons,led}.py` in
[pimoroni/inky](https://github.com/pimoroni/inky); Witty Pi 4 Mini user manual
section 15.3; `Software/wittypi/utilities.sh` and `daemon.sh` in
[uugear/Witty-Pi-4](https://github.com/uugear/Witty-Pi-4).

## Witty Pi 4 Mini behaviour (reported, to be confirmed in M1)

- **Power-on:** tapping the switch while the Pi is off makes the firmware power
  the Pi.
- **SYS_UP:** the stock daemon drives GPIO17 high-low-high-low at 100 ms steps,
  then returns it to input. Only after this does the firmware watch TXD.
- **Power-off:** after SYS_UP, when TXD stays low (system halted) the firmware
  cuts power after the "power cut delay" (register 21, default 7 s).
- **Switch while running:** the switch shorts GPIO4 to ground. The stock daemon
  reacts by shutting down. A long hold forces a power cut in firmware.
- **UART:** the stock installer adds `dtoverlay=miniuart-bt`, which moves
  Bluetooth to the mini-UART. That hurts Bluetooth and should be avoided if TXD
  can be provided another way.
- **Registers used by this project** (decimal index): 0 firmware ID, 1–2 input
  voltage, 3–4 output voltage, 5–6 output current, 11 reason for last action
  (1 alarm 1, 2 alarm 2, 3 button, 4 low voltage), 12 firmware revision,
  19 low-voltage threshold, 21 power cut delay, 27–31 alarm 1 (startup),
  32–36 alarm 2 (shutdown), 39–40 alarm flags, 50 temperature, 58–64 RTC time
  (BCD).

## Known problems with this hardware combination

### 1. GPIO17 is used by both boards

The Inky drives BUSY on GPIO17; the Witty Pi expects SYS_UP pulses from the Pi
on the same pin. Driving SYS_UP therefore fights the panel's output for about
200 ms, and BUSY activity may be misread by the Witty Pi firmware. One user
reports rerouting BUSY to GPIO19 with a cut pin and a jumper wire. The inky
driver accepts a `busy_pin` argument, so a reroute needs no library patch.

### 2. Two separate BUSY problems, and how the panel really behaves

The panel works. Getting a correct image took two fixes, and the first one was
not enough on its own.

**First: the driver returns too early.** Measured on 2026-11-19:

| Attempt | Result |
| --- | --- |
| Stock `inky` 2.6.0 waits | `show()` returns after 8.4 s, panel unchanged |
| BUSY ignored, fixed 40 s wait | **panel refreshes correctly** |
| BUSY polled in a second thread | `PermissionError` writing the DC pin |
| BUSY polled in the main thread | low at start, brief highs, settles high at 18.6 s |
| Wait for BUSY to stay high for 500 ms | 3/3 correct, ~22 s |

**Second: a 500 ms window is still too short.** At fast speed the line goes
high for a few hundred milliseconds between internal phases, so the wait
returned mid-refresh, the driver sent the panel's power-down command, and the
image was never written. Ten "successful" soak cycles produced no visible
change at all; their captions never reached the panel. The stable window is
now 2 s, with a per-speed cap as a backstop (below).

**Third, and the real cause of the long outage: GPIO17.** With the Witty Pi
stacked, pulsing SYS_UP on GPIO17 leaves the Witty Pi holding that line low.
BUSY can then never read high, every refresh looks unfinished, and the panel
is powered down mid-refresh and stops responding until the whole stack is
power-cycled. Details in section 6.

Refresh time with a 2 s stable window, and the user's verdict:

| Speed | Measured | Chosen for |
| --- | --- | --- |
| normal | 23.0 s | photos (D18); visibly better colour than fast |
| medium | 13 s | |
| fast | 10.5 s | screens and dialogues, where saturation does not matter |

### 3. The power cut works, but SYS_UP cannot be used with the panel attached

`tools/lab/sysup_and_halt.py` pulses GPIO17 as the vendor's daemon does, then
halts. With that pulse the Witty Pi cuts power about 5 s after the halt: the
first time it was tried, the Pi's LEDs and the Witty Pi's went out and the
sleep indicator started pulsing. Without the pulse, the cut has not been
observed.

The pulse is the problem. GPIO17 is the panel's BUSY line, and driving it from
the Pi fights the panel's own output. After a few pulses the Witty Pi holds
the line low permanently, and from then on:

- BUSY never reads ready, so every refresh is believed unfinished;
- the driver powers the panel down mid-refresh, which the driver documents as
  a way to latch the controller;
- the panel then ignores commands until the whole stack is power-cycled, with
  the EEPROM still answering, which looks exactly like a dead panel.

Recovery is: disable whatever drives GPIO17, remove power for ~15 s, boot.
That restored the panel twice during this session.

Consequences: the daemon must never drive GPIO17, the lab SYS_UP unit is
deleted, and battery operation needs the BUSY line rerouted to a free GPIO
(O3). With the current hardware the frame can be mains-powered only, because
nothing tells the Witty Pi to cut power.

### 4. Bluetooth controller needs a firmware patch

`hci0` came up with the placeholder address `AA:AA:AA:AA:AA:AA` because the
kernel could not find a firmware patch file:

```
Bluetooth: hci0: BCM: firmware Patch file not found, tried:
Bluetooth: hci0: BCM: 'brcm/BCM43430A1.raspberrypi,model-zero-w.hcd'
Bluetooth: hci0: BCM: 'brcm/BCM43430A1.hcd'
```

`bluez-firmware` (non-free firmware, present in the `main` index of
`archive.raspberrypi.com`) supplies `/lib/firmware/brcm/BCM43430A1.hcd`.
After installing it and rebinding the serial device the address became
`B8:27:EB:13:AC:30`.

Consequences: the image must ship `bluez-firmware`, and the daemon must treat
a placeholder address as a configuration error rather than advertise with it.
See decisions T15 and T16.

### 5. UART, GPIO14 and the TXD signal

On the Pi Zero W the Bluetooth chip is wired to the **PL011** internally, and
GPIO14/15 belong to the **mini-UART**. With `enable_uart=0` nothing drives
GPIO14 at all: the kernel reports `pin 14 (gpio14): (MUX UNCLAIMED)` and
userspace can claim it. That is why TXD floats low and the power board
concluded the Pi was off.

What does **not** work:

- `enable_uart=1` on its own: no `/dev/ttyAMA0` and no `/dev/ttyS0` appear,
  so nothing drives the pin.
- `gpio=14=op,dh` in `config.txt`: the firmware applies it, but the kernel
  resets the pad while bringing up pinctrl, and the pin ends up low again.
- `dtoverlay=gpio-led,...,default-state=on`: `default-state` is not a
  parameter of that overlay, so the overlay silently fails to load.

What works:

```
dtoverlay=gpio-led,gpio=14,label=witty-txd,trigger=default-on
```

The kernel then claims the pin (`function gpio_out group gpio14`) and drives
it high about a second into boot, and it stays controllable through
`/sys/class/leds/witty-txd/brightness`. Bluetooth is unaffected: it keeps the
PL011, so no mini-UART trade-off is needed.

Together with a SYS_UP pulse sent early in boot
(`tools/lab/lab-sysup.service`), a frame that previously died 5 s after
power-on stayed up for minutes.

**Gpiod teardown trap:** a Python process that requests GPIO lines can hang
after its work is done when run under systemd; the SYS_UP oneshot unit was
killed at its timeout *after* the pulse had been sent. Exit with `os._exit`
once the hardware work is finished.

Still open: whether the kernel drops GPIO14 at halt. If it does not, the
backend must drop TXD itself at the end of its shutdown sequence (M3-04), and
the Witty Pi's power-cut delay should be raised from the 5 s it has now so the
system finishes powering off first.

**Measured afterwards:** it does. A halt with TXD held high by the kernel LED
still ended in a power cut, so the backend does not have to drop TXD itself.
If that ever proves unreliable, the fallback is to drop it in the shutdown
sequence and raise the power-cut delay.

### 6. GPIO17: one pin, two boards, no way to share it

The Inky drives BUSY on GPIO17. The Witty Pi expects the Pi to drive SYS_UP
there. They cannot both be right: while the panel is attached, any output on
GPIO17 is a short against the panel, and the Witty Pi latches the line low
after receiving its pulse.

Options, for decision O3:

| Option | Change | Effect |
| --- | --- | --- |
| Mains only | none | Frame works, never cuts power, battery drains |
| Reroute BUSY | cut the Inky's GPIO17 pin, wire it to a free GPIO | Both work; needs a soldering iron and a driver setting |
| Series resistor | ~1 kΩ in the SYS_UP path | Cheap, may stop the latch, unproven |
| Second switch | external button on the Witty Pi | Does not solve SYS_UP |

The driver accepts `busy_pin`, so a reroute is configuration, not a patch.

### 7. The switch while running is the software's job

A short press while the Pi is running produces a clean 260 ms falling-then-
rising pulse on GPIO4. Nothing else happens: no shutdown, no power cut, because
no software is watching. The daemon must treat that falling edge as "power off
now" (M3-05), debounced, and the firmware only force-cuts on a long hold.

## Bring-up findings, 2026-11-19

The board was audited remotely. Nothing was refreshed on the panel yet: that
needs the user in front of the frame (M1-04 onwards).

### Legacy package removed (M1-01)

`clei-frame` 0.2.0 purged, its leftovers in `/opt/clei-frame`,
`/var/lib/clei-frame` and `/etc/default/clei-frame` deleted, port 8000 free,
no unit enabled.

**Never run `apt autoremove` on this board.** With the prototype gone it
offers to remove `bluez`, `build-essential`, `python3-bleak` and more: the
base image marks them as automatically installed, and they were only kept
because the prototype depended on them. `bluez`, `wpasupplicant`, `ifupdown`
and `network-manager` are now marked manual.

### Panel and buttons (M1-03, M1-12 part 1)

`~/lab-venv` with `--system-site-packages`, plus `inky` 2.6.0 and
`gpiodevice` 0.1.0 installed with `--no-deps` (numpy, Pillow, smbus2, spidev
and libgpiod come from apt).

The EEPROM answers over I2C:

```
Display: 1600x1200
Color: spectra6
PCB Variant: 10.0
Display Variant: 21
Time: b'2025-06-11 11:27:47.1'
```

`tools/lab/panel_test.py --no-show` renders both test patterns without
touching the panel, so the rendering path is known good before the first
refresh.

The four buttons are free and readable with the Witty Pi stacked: GPIO5,
GPIO6, GPIO25 and GPIO24 all idle high (released) with a pull-up. The GPIO
chip is `/dev/gpiochip4` on this kernel, which `gpiodevice` resolves. The
panel has not been refreshed yet, so this says nothing about SPI.

### Witty Pi 4 Mini (M1-07)

| Field | Value |
| --- | --- |
| Firmware | ID `0x36`, revision 1 |
| Last action reason | button |
| Input / output voltage | 4.98 V / 4.89 V |
| Output current | 1.67 A (during boot, panel refreshing) |
| Temperature | 31.0 °C |
| Low-voltage threshold | disabled (`0xFF`) |
| Power cut delay | 5.0 s |
| Default on when power connected | no (`0`) |
| Startup alarm | unset, alarm 1 flag set |
| RTC | invalid: 2000-01-01 02:41:16 |

So the RTC has never been set and must be initialised before it is useful,
and the board is currently on USB power, not a battery.

### Boot time (M1-15)

42.1 s total (4.0 s kernel, 38.1 s userspace). Slowest units:

```
13.8s NetworkManager.service
11.8s dev-mmcblk0p2.device
10.1s ifupdown-pre.service
 4.8s ifup@wlan0.service
 3.7s systemd-udev-trigger.service
 3.6s networking.service
```

The critical chain runs `dietpi-preboot` → `NetworkManager` (13.8 s) →
`NetworkManager-wait-online` → `network-online.target` → `dietpi-postboot`.
NetworkManager manages nothing here: `wlan0` is unmanaged and ifupdown owns
the interface. Removing it from the boot path is the single largest saving
available; that is proposed in O13.

Enabled units that exist only to support a desktop or a slow network:
`NetworkManager.service`, `NetworkManager-dispatcher.service`,
`NetworkManager-wait-online.service`, `getty@.service` on tty1,
`console-setup.service`, `keyboard-setup.service`, `fstrim.timer`,
`fake-hwclock-save.timer`.

## Battery experiments, 2026-11-19 evening

Hardware: Waveshare Li-ion Battery HAT (SW6106, 14500 cell) added to the stack.

### What the HAT can and cannot do

- 5 V out, about 1.8 A, battery 3.7 V nominal. Its manual is explicit that it is
  **not a UPS**: the Pi restarts when it is connected.
- **No software control.** The only actuator is its button: one press powers
  the outputs, a double press puts them in standby. The SW6106 has an I2C
  interface (`0x3C`) but it is only enabled when LED4/I2C is grounded, which
  this board does not do; `i2cdetect` shows nothing at `0x3C`.
- **The 40 mA sleep cut-off did not fire.** With the HAT feeding the 40-pin
  header and the Pi halted, the HAT kept its output up for minutes: the Pi's
  red LED went out, the HAT's capacity LEDs stayed lit, and the Witty (back-fed
  on the same rail) started its sleep blink. So a battery alone does not switch
  the frame off.

### Wiring that works without two supplies

The HAT and the Witty Pi both put 5 V on the same pins, so only one may feed the
header. The configuration used for the chain test:

```
HAT battery ── USB-A to USB-C ──> Witty USB-C ──> Pi header ──> Inky
```

with the HAT's own 40-pin 5 V pins (2 and 4) taped so it cannot feed the rail
as well. The Witty then answers at `0x08`, holds TXD high through the
`witty-txd` LED, and the rail measures 5.03 V.

### Measured behaviour of GPIO17, and what actually wedges the panel

Final state of the investigation, measured with `tools/lab/panel_health.py`:

| Condition | GPIO17 | Panel |
| --- | --- | --- |
| Witty powered, no SYS_UP since its last power cycle | **floating** | refreshes, BUSY behaves |
| Witty powered, after a SYS_UP pulse | **driven low** | no refresh at all, BUSY never goes high |
| Witty inert (back-fed), no pulse | floating | refreshes |

So a powered Witty is harmless. It is the **SYS_UP pulse** that makes the MCU
hold GPIO17 low, which clamps the panel's BUSY line; from then on every refresh
looks unfinished, the driver powers the panel down mid-refresh, and the
controller stops answering until the MCU is power-cycled. That is the O14
conflict, now measured rather than inferred.

`tools/lab/panel_health.py` prints exactly this: EEPROM answered, SPI pins
muxed, every other panel pin floating, GPIO17 "driven low", BUSY never high
during a refresh. When the frame is healthy it prints "panel looks healthy"
with BUSY high for most samples after a refresh.

### The 25 s power cut delay does not help (tested 2026-11-20)

The Witty's power cut delay (register 21) was raised from 5.0 s to the maximum
25.0 s, with read-back verification (`tools/lab/witty_set.py`). It changes
nothing about the panel: with the Pi powered through the Witty, GPIO17 was
already held low at boot, before any pulse was sent, and both refreshes failed.
The delay governs how long the board waits after TXD falls before cutting
power; it has no bearing on the shared BUSY line.

It does still remove one risk, so the setting stays: the `witty-txd` LED only
drives TXD high a second or two into boot, and 25 s leaves room for that even
if the board is watching from power-on.

### A power cut during a refresh latches the panel

Measured twice today: when power disappears while the panel is refreshing, its
controller stops answering. The signature is specific and now documented in
`tools/lab/panel_health.py`:

- the EEPROM still answers on I2C (`0x50`), so the board has power and the bus works
- GPIO17 reads **driven low** with both a pull-up and a pull-down
- a refresh returns normally but BUSY never goes high

**Recovery: leave the whole stack unpowered for about two minutes.** Thirty
seconds and one-minute blips were not enough; two minutes worked, twice. The
panel then reads "floating" on GPIO17 and refreshes normally.

That is a strong argument for the power architecture being decided before the
enclosure goes on: an unreliable power cut is not just an inconvenience, it
leaves the frame showing an old picture until someone unplugs it.

### What the fault looked like, and what it was not

The episode that cost an hour had the panel ignoring every refresh while its
EEPROM kept answering. Ruled out along the way: a lifted connector (reseating
changed nothing), a discharged latch (30 s and 5 minutes off changed nothing),
a slower SPI clock (2 MHz changed nothing), and the SPI overlay
(`spi-bcm2835 ... not valid maps` appears in healthy boots too, so it is
noise). The cause was the SYS_UP pulse, as above: the panel was fine the whole
time.

Lesson for the next fault of this kind: run `panel_health.py` first. It
separates "no power", "no SPI", "BUSY clamped" and "panel stuck" in one pass.

## Bluetooth measured, 2026-11-23

The GATT service works end to end on the frame: the host's adapter found
`eink-b6b3b87d`, read the information characteristic, paired with the panel
code, ran commands, and uploaded photos in chunks.

The first measurement was alarming and wrong, and the reason is worth keeping:

| Attempt | Throughput | Why |
| --- | --- | --- |
| As first written | **0.08 KiB/s** (17.7 KB in 213 s) | the client trusted `mtu_size`, which bleak reports as **23 by default unless asked** |
| Writes pipelined, no ATT ack per chunk | 0.24 KiB/s | removed one round trip per chunk |
| Probe the real write size | — | the link accepted **400-byte, then 500-byte writes** |
| Framing at 500 bytes, 512-byte chunks, window 4 | **2.79 KiB/s** (17.7 KB in 6.2 s) | 25–34× the first number |

Round trips fell from 648 ms to 256 ms over the same connection. A 40 KB photo
now takes about fifteen seconds, which makes Bluetooth a usable fallback rather
than a curiosity.

**The lesson:** `BleakClient.mtu_size` is not the negotiated MTU on Linux; it is
a default. The only trustworthy answer is to try a write and see. That is what
`tools/ble_client.py --probe-writes` now does, and what the app must do too.

## Wi-Fi over Bluetooth, measured 2026-11-23

The first live call told the truth about a bug HTTP had too: a frame that was
plainly on the LAN (`ssh` worked, `wlan0` had an address) answered
`"connected": false`.

- This DietPi image runs **ifupdown with wpa_supplicant**, and NetworkManager
  is installed but leaves `wlan0` **unmanaged** (`nmcli device status`).
- `detect_backend` therefore chose ifupdown, whose `status()` called
  `iwgetid`. **`iwgetid` is not installed** (wireless-tools), so every status
  check said "disconnected".
- `scan()` read `wpa_cli scan_results` without triggering a scan, so it listed
  only the network currently associated — an empty list on the frame this
  feature is for.

Both are fixed by asking `wpa_cli`, which is part of the package that owns the
config and is already used for scanning:

| Call over BLE | Result |
| --- | --- |
| `wifi.status` | `connected: true`, `Lord of the Ping`, `192.168.1.71` |
| `wifi.scan` | 6 networks in **~13 s** (real scan, not the cache) |
| Round trip, the BLE part | about 3 s on top of the scan |

## Full stack assembled, on battery, 2026-12-12

The Witty Pi 4 Mini is fitted with all pins connected **except physical pin 11
(GPIO17)**, and a battery feeds the Witty's USB-C. The frame booted, joined
Wi-Fi and served the API.

| Reading | Value |
| --- | --- |
| Witty Pi on I2C | `0x08`, firmware `0x36`, revision 1 |
| Pi rail (register 3–4) | 5.03 V |
| Output current (5–6) | 0.04 A |
| Board temperature | 26 °C |
| `vcgencmd get_throttled` | `0x0` |
| VIN (register 1–2) | 0.20 V — the P2 VIN pin is not wired |
| Last action | `button` |
| Power cut delay | 25 s, set by the daemon |

### Pin 11 out means BUSY is unread

GPIO17 is claimed by the Inky driver and reads low, because the panel's BUSY
line no longer reaches the Pi: pin 11 is the pin that was left out. Every
refresh now runs into the 30 s cap:

```
UserWarning: Busy Wait: Timed out after 1.00s
WARNING the panel never reported ready within 30s; powering it down anyway
panel refreshed in 35.0s
```

The image still appears, but this is the condition T21 warns about: the panel
is powered down on a timer rather than on its own signal. Until BUSY is wired
again, a slow refresh can end mid-update.

The fix is the reroute in `validation/reroute-busy.md`, and it is also what
unlocks SYS_UP: cut the Witty's male pin 11 so it no longer touches the Inky
socket, wire the socket to **physical pin 16 (GPIO23)**, and set
`display.busy_pin = 23`. Then the Witty's pin 11 can be connected to the Pi's
pin 11 for SYS_UP alone.

### What the battery does and does not do

The battery is a 5 V source on the Witty's USB-C, which is the supported
input. The Witty's low-voltage protection works on its **VIN** pin (P2), which
is not wired, so the frame cannot cut power on a low battery and the input
voltage register reads 0.2 V rather than the battery. The pack's own cut-off is
the only low-voltage protection.

`power off` is reported as `never`: `send_sysup` is false and pin 11 is not
connected, so the daemon would halt the Pi and leave it powered.

## The Witty Pi is out of the stack, 2026-11-24

The user confirmed the Witty Pi 4 Mini is not installed at the moment. It will
be fitted with pogo pins, connecting only the pins it needs, when they arrive.

Measured on the flashed rc3 card with `i2c-dev` loaded: bus 1 answers at
`0x50` (the panel EEPROM) and nothing at `0x08`. The daemon logs `no Witty Pi
found; power management is unavailable`, `clei-framectl status` says
`power off never`, and `power.off` stays refused. That is correct rather than
a fault.

Consequence: the shutdown sequence (M3-04) and everything battery-related
still cannot be exercised. The pogo-pin wiring has to be checked against T20
before it is powered: if SYS_UP still reaches GPIO17, the panel will wedge as
described above.

## Experiment log## Experiment log

Panel and power experiments, newest last. The commands are in
`tools/lab/` and `brain/validation/m1-hardware.md`.

| Date | Setup | Command | Observed |
| --- | --- | --- | --- |
| 2026-11-19 | stock stack | `panel_test.py --pattern bars` | no change; `show()` returned after 8.4 s |
| 2026-11-19 | BUSY ignored | `panel_test.py --timed 40 --no-trace` | bars appeared, 45.4 s |
| 2026-11-19 | BUSY monitored | `panel_test.py --monitor 50 --no-trace` | line settles high at 18.6 s and stays |
| 2026-11-19 | BUSY debounced 500 ms | `--debounce 500 --no-trace --repeat 3` | 3/3 correct, ~22 s each |
| 2026-11-19 | speed fast | `--speed fast --debounce 500` | correct, 11.0 s total |
| 2026-11-19 | speed medium | `--speed medium --debounce 500` | correct, 15.9 s total |
| 2026-11-19 | SYS_UP then halt | `sysup_and_halt.py` | SSH gone after 9 s, ping gone, Witty Pi sleep LED pulsing: **power cut** |
| 2026-11-19 | TXD held by kernel LED | `dtoverlay=gpio-led,gpio=14,...,trigger=default-on` | boot survives; frame up for minutes on Witty Pi power |
| 2026-11-19 | halt with TXD held high | `sysup_and_halt.py` | power cut again: the kernel drops GPIO14 at halt |
| 2026-11-19 | wake by switch | press | SSH answers ~45 s after boot, `action_reason` = button |
| 2026-11-19 | four Inky buttons | `buttons_watch.py` | A, B, C (GPIO25) and D all register; A fired twice 255 ms apart |
| 2026-11-19 | LED | `led_blink.py` | 12 blinks visible, GPIO13 |
| 2026-11-19 | switch while running | tap | 260 ms pulse on GPIO4, Pi stays up, reason = button |
| 2026-11-19 | RTC write | `witty_rtc.py --set` | wrote 2026-11-19 12:51:56, read back identical |
| 2026-11-19 | RTC across power-off | off 12:52:25, woken 12:57 | RTC reads 12:57:16, so it kept time; **system** clock came up 4.5 min slow |
| 2026-11-19 | ten wake cycles | `soak_cycles.sh`, one press each | 10/10 boot, halt and cut in 9-10 s; **the panel never changed**: the refresh wait returned early |
| 2026-11-19 | one light press | tap | not registered; a firm half-second press was needed |
