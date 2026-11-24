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
host keys (SSH is off on this card).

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
