# Bluetooth Low Energy protocol

The fallback transport, for when the frame cannot be reached on the LAN — a
frame with no Wi-Fi yet, or a network that blocks clients. The design rule is
the one from decision T7: **BLE carries the same API as HTTP**, so handlers,
validation and authentication exist once.

Companion documents: [`openapi.yaml`](openapi.yaml) for the API itself,
[`../brain/security.md`](../brain/security.md) for the threat model.

## Shape of the link

The frame is a GATT **peripheral**; the app is the central. BlueZ on the frame
exposes the service through D-Bus, driven by `dbus-fast` (decision T6).

| Role | UUID |
| --- | --- |
| Service | `c1e1f0a0-0001-4a00-8000-000000000000` |
| Request characteristic (write, write-without-response) | `c1e1f0a0-0002-4a00-8000-000000000000` |
| Response characteristic (notify) | `c1e1f0a0-0003-4a00-8000-000000000000` |
| Information characteristic (read) | `c1e1f0a0-0004-4a00-8000-000000000000` |

The information characteristic is a small JSON blob, readable before pairing:

```json
{"id": "<uuid>", "short_id": "1a2b3c4d", "name": "eink-1a2b3c4d", "api": 1, "paired": true}
```

Advertising carries the local name `eink-<short id>` and the service UUID, so a
scan can filter without connecting. Advertising stops when the frame shuts down;
a powered-off frame is invisible, which is correct — pressing the switch wakes
it and it starts advertising within a few seconds.

## Messages

Every message is one JSON object, framed as a 2-byte little-endian length
followed by that many bytes of UTF-8 JSON:

```
frame := length (2 bytes LE) | payload (length bytes)
```

A frame is split across as many GATT writes as the negotiated MTU requires
(`mtu - 3` bytes of payload per write), and the receiver accumulates until the
declared length is satisfied. Messages larger than 8 KiB are refused: the frame
has 475 MB of RAM and no reason to buffer more.

A request looks like a call to the API:

```json
{"token": "<bearer>", "command": "photos.list", "args": {}}
```

and the answer mirrors it:

```json
{"ok": true, "result": {"photos": []}}
{"ok": false, "error": "no photo with id ...", "code": "not_found"}
```

`command` uses the same names the control socket uses — `status`,
`photos.list`, `photos.add`, `display.next`, `screen`, `power.status` — which
is why there is one dispatcher rather than two.

## Authentication

`POST /v1/pairing` becomes `{"command": "pair", "args": {...}}`, allowed
without a token while the pairing window is open. The answer carries the
token, the client id and `key`, the public key that seals Wi-Fi passphrases:

```json
{"token": "...", "client_id": "...", "key": "<base64 X25519 public key>"}
```

`key` matters most here: a frame with no network cannot answer an HTTP
pairing request, so this is the only way the app can seal a passphrase during
Bluetooth provisioning. The same key is in the information characteristic, so
an already paired client can seal later without pairing again.

Everything else carries a token in the envelope.

BLE's own pairing ("Just Works" on most phones) is **not** relied on for
authorisation: it has no man-in-the-middle protection, so the code on the panel
is what authenticates. This is the same reasoning as the HTTP side.

## Provisioning Wi-Fi over Bluetooth

A frame with no network is the case Bluetooth exists for, so these commands
are part of the tunnel even though HTTP has them too. They go through the
shared dispatcher.

| Command | Meaning |
| --- | --- |
| `wifi.status` | `{}` → `{"connected": bool, "ssid": "...", "address": "...", "signal": n, "last_result": {...}}` |
| `wifi.scan` | `{}` → `{"networks": [{"ssid": "...", "signal": dBm, "secured": bool}]}` |
| `wifi.join` | `{"ssid": "...", "password": "<sealed>", "country": "DE"}` → `{"ssid": "...", "joined": true, "address": "192.168.1.50"}` |

`password` is **sealed to the key from pairing**, not sent in the clear: the
link is unencrypted and the Wi-Fi passphrase is the one secret worth
protecting (the same rule as `POST /v1/wifi`). A plaintext password is refused.

`wifi.scan` triggers a scan rather than reading `wpa_cli scan_results`' cache,
because a frame that has never joined a network has no cache to read. On the
Zero W a scan takes about **13 seconds**, so the app should show progress
rather than assume a timeout.

`wifi.join` applies synchronously and returns the outcome, unlike HTTP which
answers `202` and applies in the background because the interface drops
mid-request. Over Bluetooth the interface dropping does not cut the link, and
the client needs to know whether it worked before it goes looking for the frame
on the LAN.

The frame answers when the interface has an address, or after **45 seconds**
without one, so a client must wait longer than that. A failure rolls the
configuration back and says which kind it was:

| `error` contains | Meaning |
| --- | --- |
| `refused the passphrase` | the access point answered and rejected the key |
| `not found or is out of range` | no association was attempted |
| `no address` | associated, but DHCP gave nothing |
| `no wlan0 interface` | the frame has no usable radio |
| `8 to 63 printable characters` | not a valid WPA passphrase; nothing was changed |

An empty password joins an open network.

`logs` (`{"limit": n}` → `{"lines": [...]}`) returns the newest daemon log
lines that fit one message. On a frame with no network it is the only way to
learn more than the error string.

`time.set` (`{"unix_time": n}` → `{"unix_time": n}`) sets the frame's clock,
the Bluetooth form of `PUT /v1/time`. A frame has no clock of its own that
survives being off, so the app should send the time whenever it connects to a
frame that has no network. After a successful `wifi.join` the frame asks NTP
by itself. Values outside the years 2024 to 2100 are refused.

## Large payloads: explicit chunks, not a byte stream

A photo is hundreds of kilobytes and BLE gives a few kilobytes per second on a
Zero W (its chip has no data length extension). Sending it as one 2 KiB-limit
stream would mean implementing flow control and resume in the framing layer.

Instead, the tunnel stays a request/response channel and the photo is uploaded
in numbered chunks:

| Command | Meaning |
| --- | --- |
| `upload.begin` | `{"size": n, "sha256": "...", "title": "..."}` → `{"upload_id": "..."}` |
| `upload.chunk` | `{"upload_id": "...", "offset": n, "data": "<base64>"}` → `{"received": n}` |
| `upload.commit` | `{"upload_id": "..."}` → the photo, as `POST /v1/photos` returns it |
| `upload.abort` | `{"upload_id": "..."}` |

Chunks are idempotent by offset: after a dropped connection the app asks
`{"command": "upload.status", "args": {"upload_id": "..."}}`, which answers how
many bytes arrived, and resumes from there. No stream state survives a
disconnect, which is exactly what a flaky radio needs.

The app downsizes to panel resolution before sending — a 1600×1200 JPEG is
worth sending over this link, a 12-megapixel one is not.

## Limits, measured where it matters

| Thing | Limit | Why |
| --- | --- | --- |
| Message size | 8 KiB | bounds memory on the frame |
| Chunk size | client-chosen, ≤ 512 bytes (server cap) | bigger is better once the MTU is known: see "Measured" |
| Concurrent uploads | 1 | one panel, one job queue |
| Idle disconnect | 60 s without traffic | the app reconnects when it has something to say |

Throughput is measured, not assumed: `tools/ble_client.py --benchmark` reports
it for the frame it is talking to, and the result is recorded in
`brain/hardware.md`.

## Measured, and one trap

| | |
| --- | --- |
| Reported MTU (bleak's default) | 23 |
| Largest write the link accepts | at least 500 bytes |
| Throughput, 20-byte writes, ack per chunk | 0.08 KiB/s |
| Throughput, 500-byte framing, 512-byte chunks, window 4 | **2.79 KiB/s** |
| Round trip | 256 ms |

**Never trust a reported MTU.** `BleakClient.mtu_size` on Linux returns a
default of 23 unless asked; probing with an actual write is the only truthful
answer. The app must do the same before it chooses a chunk size.

## What is deliberately absent

- **No streaming of the display.** The panel is the output; the app gets a
  thumbnail over the tunnel if it wants one, and that is a normal request.
- **No OTA updates.** Package upgrades go through apt on the frame, or through
  the image.
- **No custom L2CAP channel.** It would be faster, but support across Android
  and iOS is inconsistent, and the chunked upload already avoids the worst of
  the framing cost.
