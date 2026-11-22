# Hands-on: reroute the panel's BUSY line

One solder joint, done once. This is the hardware half of O14; the software half
is already in place (`display.busy_pin`, `power.send_sysup`, `power.low_voltage`,
`tools/lab/witty_set.py`).

## Why

GPIO17 carries two signals: the panel's BUSY output and the Witty Pi's SYS_UP
input. Measured behaviour (`../hardware.md`):

- a powered Witty Pi on its own is harmless — the line floats;
- one SYS_UP pulse makes the MCU hold the line low, which clamps BUSY, makes
  every refresh look unfinished, and wedges the panel until it is left
  unpowered for a couple of minutes.

Rerouting BUSY removes the conflict: the panel stops depending on GPIO17, and
the Witty may use it freely.

## Before you start

- Power everything off and unplug it. A panel refresh in progress while you cut
  power latches the controller.
- Have a soldering iron with a fine tip, thin wire (≤10 cm), tape, and a
  multimeter if you have one.
- Know the pin: **physical pin 11 = GPIO17**, and the target is
  **physical pin 16 = GPIO23**.

## Steps

1. **Cut the male pin 11 on the Witty Pi's pass-through header.** Not on the
   Inky: the panel is the expensive board, and the Witty's pin is easier to
   replace. Cut flush so it cannot contact the Inky's socket.
2. **Solder a wire from the Inky's pin-11 socket contact to the Witty's pin 16**
   (GPIO23). Keep it short, route it away from the SPI clock (pin 23, GPIO11),
   and tape it down so it cannot move when the board is refitted.
3. **Continuity check** with a multimeter if you have one: Inky pin 11 → Pi pin
   16 should buzz; Inky pin 11 → Pi pin 11 must not.
4. **Refit** the stack and power the Pi directly (mains) for the first test.

## Software to match

In `/etc/clei-frame/config.toml`:

```toml
[display]
busy_pin = 23

[power]
send_sysup = true
low_voltage = 4.6     # or sized to your supply; 0 disables
```

Then `make deploy` (or edit the file and `systemctl restart clei-frame`).

## Verification, in order

1. `sudo ~/lab-venv/bin/python panel_health.py --refresh` →
   expects `GPIO17 ... floating` (or whatever the Witty does now — it no longer
   matters) and `verdict panel looks healthy`, with BUSY high after the refresh.
2. `sudo clei-framectl power status` → firmware, input voltage, cut delay 25 s,
   low voltage as configured.
3. `sudo ~/lab-venv/bin/python sysup_and_halt.py` with the Pi on Witty power →
   the pulse must no longer disturb the panel, and power must be cut after the
   halt.
4. Power on with the switch, draw a test pattern, and confirm the caption.
   Repeat ten times with `tools/lab/soak_cycles.sh`, this time **looking at the
   panel each cycle**: the previous soak passed while the panel never updated.

## If it goes wrong

- **BUSY intermittent** → the wire or joint. Refit and re-check continuity; the
  daemon survives a missed BUSY by falling back to a timed wait, so the symptom
  is a slow refresh, not a dead frame.
- **Panel latched** (EEPROM answers, no refresh, BUSY stuck) → power off for two
  minutes; that has cleared it every time.
- **Pin 11 cut on the wrong board** → bridge the cut pin with solder and restore
  `busy_pin = 17`; nothing else in the software changed.
