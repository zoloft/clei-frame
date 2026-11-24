# First boot of a flashed card (M6-05, M6-07)

A running record of what a real card did, as opposed to what the image build
checks under emulation. Board: Pi Zero W, Inky Impression 13.3", Witty Pi 4
Mini. Client: `tools/ble_client.py` on the development machine.

## 2026-11-24, `v0.1.0-rc2`, ARMv6

| Step | Result |
| --- | --- |
| Flash, boot | booted; the pairing code appeared on the panel |
| Bluetooth advertising | found as `eink-b6b3b87d` (the ID comes from the board's serial, so it matches the old card) |
| Pair over Bluetooth | worked; token issued, code left the panel |
| `wifi.join` | **failed**: `ifup failed: ifup: unknown interface wlan0` |

Not observed yet: filesystem resize, the frame on the LAN, a photo upload.

### What was wrong

The join path had only ever run on a board whose Wi-Fi DietPi had already
configured. On a fresh card four things were missing or wrong:

1. **No `wlan0` in `/etc/network/interfaces`.** DietPi writes
   `interfaces.d/wlan0.conf` in `dietpi-firstboot`, which a preinstalled image
   disables (T23). `ifup wlan0` therefore refused the interface.
2. **No `wpa_supplicant` before the first join.** `wifi.scan` asked `wpa_cli`,
   so a fresh frame would have listed no networks.
3. **`ifup` ran inside the daemon.** The supplicant and the DHCP client would
   have lived in `clei-frame.service`'s control group and been killed on every
   daemon restart, taking Wi-Fi with them.
4. **`ifup`'s exit code was the verdict.** It does not say whether the access
   point accepted the passphrase.

A fifth problem followed from the first: after the failed join the frame was
paired but offline, the code was gone, and nothing on the frame could bring it
back (see "Still open").

### What changed (rc3)

- The backend declares `wlan0` itself, in the form `dietpi-network` uses, the
  first time a network is joined, and removes it again if that join fails.
- The interface is restarted through `ifup@wlan0.service`, without waiting;
  the result is read from `wpa_cli status` and `ip addr` for up to 45 s.
- Failures are named: passphrase refused, network not found, joined without an
  address, no radio.
- `wifi.scan` falls back to `iw dev wlan0 scan` when no supplicant answers.
- The derived key is stored instead of the passphrase, and input that would
  make `wpa_supplicant` reject the whole file is refused.
- `logs` is available over Bluetooth, so a frame with no network can say why.
- After a join the daemon advertises over mDNS again. It used to give up at
  start-up when there was no address, so a frame provisioned over Bluetooth
  would have stayed invisible as `eink-<id>.local` until its next start. The
  join answer now carries the address as well.

Checked without hardware: `ifquery wlan0` inside the rc2 image answers
`unknown interface wlan0` before the change and accepts the stanza after it,
and `ifup --no-act` plans the supplicant hook and `dhclient`. The join itself
is still untested on a real card.

### Still open

- No way to reopen pairing from the frame. A paired frame with no network and
  a lost token needs a card reader or a reflash.
- `tools/ble_client.py` prints the token once and does not keep it.
- `dietpi-wifi.txt` pre-seeding does not work on a preinstalled image.

## 2026-11-24, `v0.1.0-rc3`, ARMv6

The user flashed rc3, paired and joined over Bluetooth, then handed over the
token. Checked from the development machine over the LAN.

| Step | Result |
| --- | --- |
| Pair and join over Bluetooth, fresh card | worked: `joined Wi-Fi Lord of the Ping as 192.168.1.71`, 47 s after pairing (includes typing the passphrase) |
| mDNS after the join | advertised one second later; the service browse finds it with `paired=1`, and a direct query answers the `A` record |
| `GET /v1/info`, `/v1/wifi`, `/v1/photos` | correct: paired, connected, empty library |
| Upload, 3418×2574 JPEG, 1.5 MB, over HTTP | `201` in **39.6 s**, stored as 1600×1200, shown automatically |
| Panel refresh | `panel refreshed in 22.9s`, no display error |
| SSH | port 22 refused, as a release image should |

Not checked: what the panel looks like (needs eyes), filesystem resize and
host keys (SSH is off on this card; see the SSH session below).

### Defects found

1. **`/v1/status` always says Wi-Fi is disconnected.** The `wifi` block in
   `api.py` is a hard-coded placeholder; `/v1/wifi` is right.
2. **The clock is wrong and stays wrong.** The frame's log ran about 27 hours
   behind (it showed 2026-11-23 14:19 at 2026-11-24 17:07 UTC). Nothing sets
   the time after a join, so `added_at` on photos is wrong too.
3. **`PUT /v1/time` is in `api/openapi.yaml` and has no route.** It is the
   endpoint meant for exactly that case.
4. **`eink-b6b3b87d.local` does not resolve through glibc on the development
   machine** (`curl`, `getent`), although that machine's Avahi daemon resolves
   it over D-Bus and the frame answers a direct query. Cause not found; it
   looks like the resolver setup of that machine rather than the frame.

## 2026-11-24, same card, over SSH

The user put `ssh` and `authorized_keys` on the boot partition. Login as
`root` with the key worked after the next boot.

| Check | Result |
| --- | --- |
| Filesystem resize | root is 59 G on a 59.5 G card |
| Host keys | generated on the device; the ed25519 fingerprint in `known_hosts` matches the frame's own key |
| Install stage | `2`, so DietPi's post-boot finalising ran |
| Hostname after the reboot | `eink-b6b3b87d` |
| Clock after a boot with a network | correct to the second |

So the clock defect is narrower than first recorded: the time is set at boot
when a network exists, and was only wrong in the session that booted offline.

### Defects 1 to 3, fixed and checked on the frame

| Fix | Check on the frame |
| --- | --- |
| `/v1/status` reports the real Wi-Fi state | `connected: true`, `Lord of the Ping`, `192.168.1.71` |
| `PUT /v1/time` exists | `204` with the current time, `400` for `12`, `401` without a token |
| `time.set` over Bluetooth | answered `ok`; the log shows the clock being set |
| A join asks NTP for the time | the command the daemon runs (`systemctl --no-block restart systemd-timesyncd`) synced within 15 s when run by hand; not exercised as part of a join |
| `logs` over Bluetooth | returned the newest lines |
| The client keeps the token | later commands ran with no `--token` |

### A regression caused by the first deploy, and undone

`make deploy` runs the package's install step, which runs
`clei-frame-setup --apply`. On this card that step probed I2C for the Witty
Pi, found no `/dev/i2c-1`, concluded there was no Witty Pi, and rebuilt the
managed block in `config.txt` **without**
`dtoverlay=gpio-led,gpio=14,label=witty-txd,trigger=default-on`. The image had
been built with that line (T23). The frame kept running, because the overlay
was already loaded, but the next boot would have started without it.

The line was put back within minutes with
`CLEI_FRAME_ASSUME_WITTYPI=1 clei-frame-setup --apply`, before any reboot, and
the file was compared with the backup: identical outside the block.

Two causes, both fixed:

- **The image never loaded `i2c-dev`.** `dtparam=i2c_arm=on` creates the bus,
  not the device node. DietPi's own I2C switch does both; the package only did
  the first. The package now ships `/usr/lib/modules-load.d/clei-frame.conf`,
  and the setup script loads the module before it probes.
- **A failed probe removed the line.** It is now kept once present (T25). A
  reinstall on the frame afterwards printed `boot configuration already
  complete` and left the block alone.

### The Witty Pi is not in the stack

With `i2c-dev` loaded, a scan of bus 1 finds `0x50` (the panel's EEPROM) and
nothing at `0x08`. The user confirmed on 2026-11-24 that the Witty Pi is not
installed: it waits for pogo pins and will be connected through the affected
pins only. The daemon's message and `power off never` are therefore correct.

`/v1/status` used to report `"managed": true` from the settings alone. It now
reports the board's absence (`"board": false`), and a test covers both cases.

### Not checked on hardware

- Pressing the information button twice to reopen pairing (T26): covered by
  tests that build the daemon in simulation, not yet by a finger.
- `scp` to the frame does not work: Dropbear has no SFTP. `tools/deploy.sh`
  sends the package through `ssh` instead.
