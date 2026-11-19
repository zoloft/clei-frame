# Lab experiments

Throwaway-quality scripts that answer hardware questions before any of it
becomes backend code. Each one is referenced by a task in
[`brain/plan.md`](../../brain/plan.md) and its results belong in
[`brain/hardware.md`](../../brain/hardware.md).

They are committed rather than typed into a shell so that an experiment can be
repeated exactly, and re-run after a change.

## Setup on the frame

The panel library is not packaged in Debian 13, so the experiments use a
virtual environment that borrows the system packages for numpy and Pillow:

```sh
sudo apt-get install -y python3-venv python3-pip python3-smbus2 python3-libgpiod
python3 -m venv --system-site-packages ~/lab-venv
~/lab-venv/bin/pip install inky==2.6.0
```

`inky` 2.6.0 or newer is required: earlier releases read the BUSY line of the
13.3" panel with the wrong polarity and return before the refresh has
finished.

## Scripts

| Script | Task | What it does | Changes the board? |
| --- | --- | --- | --- |
| `panel_test.py` | M1-03 to M1-06 | Renders a pattern, refreshes the panel, logs the BUSY line with timestamps | Leaves an image on the panel |
| `witty_dump.py` | M1-07 | Prints every readable Witty Pi register, decoded | No, read-only |
| `witty_rtc.py` | M1-13 | Shows the RTC, or writes the system time into it | Sets the clock |
| `sysup_and_halt.py` | M1-08, M1-09 | Sends the SYS_UP pulse, then halts, to test the power cut | Shuts the Pi down |
| `buttons_watch.py` | M1-12 | Prints button presses with timestamps | No, read-only |
| `led_blink.py` | M1-12 | Blinks the panel's LED | Lights the LED |
| `boot_profile.sh` | M1-15, M3-09 | Start-up time, slowest units, critical chain | No, read-only |
| `soak_cycles.sh` | gate G1 | Runs N wake/refresh/halt cycles and stops on the first failure | Halts the frame each cycle |

The ordered session that uses them is
[`brain/validation/m1-hardware.md`](../../brain/validation/m1-hardware.md).

## Using `panel_test.py`

```sh
# What the panel should be able to show
~/lab-venv/bin/python panel_test.py --pattern bars --text "bars"

# Dithering and colour banding
~/lab-venv/bin/python panel_test.py --pattern gradient

# Ghosting: five identical refreshes in a row
~/lab-venv/bin/python panel_test.py --pattern solid --colour black --repeat 5

# A real photo
~/lab-venv/bin/python panel_test.py --pattern photo --photo ~/sample.jpg

# Candidate fixes for the shared GPIO17: another BUSY pin, a slower SPI clock
~/lab-venv/bin/python panel_test.py --pattern bars --busy-pin 19
~/lab-venv/bin/python panel_test.py --pattern bars --spi-hz 2000000
```

Each run writes the source image and the quantised image that was sent to
`out/`, so the panel can be compared against the file. `--json` prints a
machine-readable summary of the BUSY timings.

`show()` timing is reported per run. A refresh that returns in about 9 s has
almost certainly not happened; a real one takes tens of seconds.
