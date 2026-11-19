# Open questions

Questions only the user can answer, or that need a measurement before they can
be answered. Each has a number (`O<n>`) that the plan refers to.

When a question is answered: move it to the resolved table with the date, and
record the answer as a decision in [`decisions.md`](decisions.md).

## Open

### O3. Is a hardware change acceptable if the panel will not work otherwise?

- **Why it matters:** the Inky BUSY line and the Witty Pi SYS_UP line share
  GPIO17, and others report the panel not refreshing in this stack. If
  software settings cannot fix it, the known remedy is cutting one header pin
  and running a jumper wire so BUSY reaches a free GPIO.
- **Recommendation:** decide only after the M1 experiments show whether it is
  needed.
- **Needed by:** gate G1.

### O4. Does the ready dialogue stay as specified once its cost is measured?

- **Why it matters:** the panel has no partial refresh. Showing the dialogue
  and removing it five seconds later is two full refreshes, reported at
  20–30 s each, on every wake.
- **Options:** keep as specified (D3); show the dialogue with the fastest
  refresh mode if its quality is acceptable; signal "ready" with the Inky LED
  and skip the dialogue; leave the dialogue up until the first button press.
- **Recommendation:** none until M1-06 and M2-15 give real numbers.
- **Needed by:** M2-16.

### O5. Do release images ship with SSH disabled?

- **Why it matters:** DietPi images have well-known default passwords. An
  image others can flash should not be reachable with them.
- **Recommendation:** SSH off by default, enabled by placing a file on the
  boot partition; a separate `-dev` image with SSH on.
- **Needed by:** M6-06.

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
