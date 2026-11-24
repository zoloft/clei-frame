# Open questions

Questions only the user can answer, or that need a measurement before they can
be answered. Each has a number (`O<n>`) that the plan refers to.

When a question is answered: move it to the resolved table with the date, and
record the answer as a decision in [`decisions.md`](decisions.md).

## Open

### O14. How should GPIO17 be resolved, now that it blocks battery operation?

- **What happened:** one SYS_UP pulse on GPIO17, which is what the Witty Pi
  needs before it will cut power, makes the MCU hold that line low. It is the
  panel's BUSY line, so every refresh then looks unfinished, the panel is
  powered down mid-refresh, and it stops answering until the MCU is
  power-cycled. A powered Witty without a pulse is harmless. All measured with
  `tools/lab/panel_health.py`; see `hardware.md` sections 3 and 6.
- **Also measured:** the Waveshare SW6106 HAT cannot cut power in software, and
  its 40 mA sleep cut-off did not fire when the Pi halted, so a battery alone
  does not switch the frame off.
- **Options:** mains only for now; cut the Inky's GPIO17 pin and wire BUSY to a
  free GPIO (about ten minutes with a soldering iron, and the driver takes
  `busy_pin` as a parameter); a series resistor in the SYS_UP path (cheap,
  unproven); or a small board between the two.
- **Status 2026-11-24:** the Witty Pi is out of the stack until pogo pins
  arrive. The user plans to connect it through the affected pins only, which
  may avoid GPIO17 entirely, but that has to be checked before it is powered:
  a connection that still reaches GPIO17 carries the same risk.
- **Recommendation:** the reroute. It is the only option that keeps both the
  battery story and the panel, and it is reversible in software.
- **Status 2026-11-22:** the software half is done — `display.busy_pin`
  (default 17), `power.send_sysup`, `power.low_voltage`, a verified Witty
  register driver and `clei-framectl power status`. The remaining work is the
  one solder joint described in `validation/reroute-busy.md`.
- **Tested and rejected:** raising the power cut delay to 25 s. It changes
  nothing about the shared BUSY line (measured 2026-11-20), though the setting
  is kept because it does protect the boot.
- **Needed by:** M3-04, because a shutdown sequence that nothing acts on is
  pointless.

### O4. Does the ready dialogue stay as specified now that its cost is known?

- **Measured:** at the chosen fast speed a full refresh takes about 11 s, so
  showing the dialogue and then restoring the photo is roughly 22 s of panel
  time on top of the ~45 s boot.
- **Options:** keep as specified (D3); show the dialogue with the LED alone;
  leave the dialogue up until the first button press; accept it, since the
  frame is not in a hurry.
- **Recommendation:** decide once the backend can draw the dialogue (M2-14),
  so the cost can be felt rather than read.
- **Needed by:** M2-16.

### O6. Does HTTP on the LAN need TLS in the first release?

- **Why it matters:** without TLS, the access token crosses the local network
  in clear text. The Wi-Fi passphrase is encrypted separately either way.
  TLS on a device with no public name means a self-signed certificate that the
  app pins during pairing, which adds work on both sides.
- **Recommendation:** to be made in the security design, M4-02.
- **Needed by:** M4-02.

### O8. When is an Apple developer account obtained?

- **Why it matters:** development and testing on the user's own Mac and
  iPhone work without one (builds signed with a free Apple ID expire after
  seven days on the phone). TestFlight, the App Store and notarised macOS
  downloads all need the paid account.
- **Status:** deferred by the user on 2026-11-19. It blocks only M9-01.
- **Needed by:** M9-01.

### O9. Default Inky button mapping

- **Proposal:** A next photo, B previous photo, C information and pairing
  code, D power off. The Witty Pi switch powers on, and powers off when
  pressed while running.
- **Needed by:** M2-12.

### O10. How long does the frame stay awake when idle?

- **Why it matters:** longer is more convenient for the app; shorter saves
  battery. The timer restarts on every button press, API call and transfer.
- **Proposal:** a setting, default three minutes, to be tuned once the wake
  cycle can be tried in M3.
- **Needed by:** M3-03.

### O11. When is the Pi Zero 2 WH available for testing?

- **Why it matters:** the ARMv8 image and the hardware cycle test on that
  board (M6-08) cannot be validated without it. Everything before that is
  developed on the Zero W.
- **Needed by:** M6-08.

### O12. When does the repository become public?

- **Why it matters:** it is private for now (D12). Private repositories have a
  monthly allowance of GitHub Actions minutes, and macOS runners count ten
  times; image builds under emulation and iOS builds will use it up quickly.
  Going public removes the limit and makes the releases downloadable by
  others.
- **Status:** releases now exist (`v0.1.0-rc1`), but while the repository is
  private only collaborators can download them. Decide before announcing a
  release to anyone else.
- **Needed by:** not blocking. Revisit at M6-09.

### O13. May the frame's boot path be trimmed?

- **Why it matters:** boot takes 42 s, and the critical chain spends 13.8 s in
  `NetworkManager`, which manages nothing on this system (`wlan0` is unmanaged;
  ifupdown owns it). Dropping it, `NetworkManager-wait-online`,
  `console-setup`, `keyboard-setup` and the tty1 getty, and starting the
  daemon before `network-online.target`, could remove most of the delay
  between the switch press and the ready screen.
- **Risk:** changing network or boot configuration on the only reachable
  board. Needs a way back: a second SD card, or a boot-partition flag that
  restores defaults.
- **Recommendation:** yes, but done in M3-09 with a prepared rollback, one
  unit at a time, measuring after each.
- **Needed by:** M3-09.

## Resolved

| ID | Question | Answer | Date | Decision |
| --- | --- | --- | --- | --- |
| O1 | GitHub owner, repository name, visibility | `zoloft/clei-frame`, private for now | 2026-11-19 | D12 |
| O2 | Licence | MIT | 2026-11-19 | D13 |
| O7 | Access to a Mac, an iPhone and an Apple developer account | Mac and iPhone available; no developer account yet, deferred (see O8) | 2026-11-19 | D16 |
| O3 | Is a hardware change acceptable if the panel will not work otherwise? | Not needed for the panel itself, but the same pin blocks SYS_UP: see O14 | 2026-11-19 | T17, T20 |
| O5 | Do release images ship with SSH disabled? | Yes: key-only, off unless a file on the boot partition asks for it; a `-dev` image pre-seeds a key | 2026-11-23 | T24 |
