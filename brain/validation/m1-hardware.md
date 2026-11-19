# Hands-on session 1: panel and power

Everything here needs the user in front of the frame. Each step is one plan
task; record the result in the table at the end and copy anything surprising
into [`brain/hardware.md`](../../hardware.md).

Do the steps in order. Stop as soon as one fails and record it: the next step
assumes the previous one worked.

## Preparation (agent, before the session)

Copy the lab scripts to the frame and check they run:

```sh
scp tools/lab/*.py tools/lab/*.sh dietpi@192.168.1.71:~/lab/
ssh dietpi@192.168.1.71 'mkdir -p ~/lab/out && sudo ~/lab-venv/bin/python ~/lab/witty_dump.py | head -5'
```

Have a phone camera ready: the panel looks different from every angle, and
photos are the only record of colour and ghosting quality.

## Step 1 (M1-04): does the panel refresh at all?

```sh
ssh dietpi@192.168.1.71
sudo ~/lab-venv/bin/python ~/lab/panel_test.py --pattern bars --text "M1-04"
```

- A real refresh takes tens of seconds and flashes through several colours.
- A return after about 9 s with no visible change means it did not refresh.
- Record the reported time and what the panel showed.

## Step 2 (M1-05): if it did not refresh

Try in this order, stopping at the first success:

1. Slower SPI clock, the reported fix for this stack:
   `--spi-hz 2000000`, then `--spi-hz 500000`.
2. `--speed fast` (changes the panel's frame rate).
3. Pi powered from its own micro-USB port with the Witty Pi left in the stack
   but unpowered. This tests whether the Witty Pi's supply is the problem.
4. If none work, the remaining option is rerouting the BUSY line to a free
   GPIO, which needs cutting a header pin. That is a hardware change and
   needs a decision (O3).

## Step 3 (M1-06): refresh time and image quality

With the working configuration, for each speed:

```sh
sudo ~/lab-venv/bin/python ~/lab/panel_test.py --pattern bars --speed normal --text "normal"
sudo ~/lab-venv/bin/python ~/lab/panel_test.py --pattern gradient --text "gradient"
sudo ~/lab-venv/bin/python ~/lab/panel_test.py --pattern solid --colour black --repeat 3 --text "ghost"
```

- Time per refresh, and whether the image is acceptable.
- `gradient` shows dithering and banding.
- The `solid` repeats show ghosting.

This decides O4: whether a dialogue can afford two refreshes per wake.

## Step 4 (M1-09): does the Witty Pi cut power?

```sh
sudo ~/lab-venv/bin/python ~/lab/sysup_and_halt.py --no-halt   # pulse only, stays up
sudo ~/lab-venv/bin/python ~/lab/sysup_and_halt.py             # pulse, then shutdown
```

Watch the board: it should cut power a few seconds after the Pi halts. Time
it with a phone stopwatch. Then power on again with the switch and repeat with
`--no-pulse` to learn whether the pulse is required.

If power is never cut, the TXD question (M1-08) is the cause, and the next
step tries the alternatives.

## Step 5 (M1-08): the TXD question

If step 4 fails, the Pi's TXD must go low at halt. Bluetooth currently owns
that UART, so the options are tried on the bench, one boot-configuration
change at a time, with the current `config.txt` backed up first:

| Option | Change | Cost |
| --- | --- | --- |
| Leave as is | nothing | power may never be cut |
| Enable the UART | `enable_uart=1` | Bluetooth keeps the port; may not change TXD at halt |
| Move Bluetooth aside | `dtoverlay=miniuart-bt` | Bluetooth runs on the mini-UART: slower, clock-dependent |
| Drive the pin ourselves | disable the serial console, use GPIO14 as an output | needs code in the daemon, and loses the BT UART |

Each option: `sudo reboot`, wait, run step 4, record whether power was cut.

## Step 6 (M1-10, M1-11): the switch

- Power off. Press the switch. Measure from press to SSH answering:
  `while ! ssh -o ConnectTimeout=1 dietpi@192.168.1.71 true; do sleep 0.5; done`.
- Then, while running, press the switch once and watch what happens. Nothing
  is running that would shut the system down yet, so this shows what the
  firmware does on its own.
- Read the reason register after the next boot:
  `sudo ~/lab-venv/bin/python ~/lab/witty_dump.py | grep action_reason`.

## Step 7 (M1-12): buttons and LED

```sh
sudo ~/lab-venv/bin/python ~/lab/buttons_watch.py --seconds 60
```

Press A, B, C and D in turn; each should print once, with no repeats.
Then `sudo ~/lab-venv/bin/python ~/lab/led_blink.py --blinks 5`.

## Step 8 (M1-13): the clock

```sh
sudo ~/lab-venv/bin/python ~/lab/witty_rtc.py --set
```

Power off, wait ten minutes, power on, then `~/lab/witty_rtc.py` again: the
time should have advanced by about ten minutes, not restarted from 2000.

## Step 9 (M1-02): describe the stack

Fill in: board order top to bottom, header type, where power enters, whether a
battery or a power bank, and how the panel is mounted.

## Results

Session run on 2026-11-19. The detailed evidence is in
[`../hardware.md`](../hardware.md); this is the summary.

| Step | Task | Result | Notes |
| --- | --- | --- | --- |
| 1 | M1-04 | Panel did not change | `show()` returned after 8.4 s instead of ~19 s |
| 2 | M1-05 | Fixed in software | Waiting for a stable BUSY high; no clock change, no hardware change |
| 3 | M1-06 | normal 22.0 s, medium 15.9 s, fast 11.0 s | User chose fast (D17) |
| 4 | M1-09 | Power cut works | Cut a few seconds after halt |
| 5 | M1-08 | TXD held by a kernel LED | Frame no longer cut short after power-on |
| 6 | M1-10, M1-11 | Wake in ~45 s; switch pulses GPIO4 for 260 ms | Reason register reads "button" |
| 7 | M1-12 | All four buttons and the LED work | C is GPIO25; A double-registered once |
| 8 | M1-13 | RTC keeps time across power-off | System clock does **not** read it at boot |
| 9 | M1-02 | | |

**Gate G1** is met when ten consecutive cycles of "switch press, boot, refresh
the panel, halt, power cut" succeed without manual intervention beyond the
press. The soak is `tools/lab/soak_cycles.sh`.
