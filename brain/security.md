# Security design

Written before the code, because a wrong choice here is expensive to undo.
Scope: version 1 of the API described in [`../api/openapi.yaml`](../api/openapi.yaml).

## What we are protecting

| Asset | Why it matters | Where it lives |
| --- | --- | --- |
| The photo library | private pictures, possibly of people's homes and families | `/var/lib/clei-frame/photos`, the database |
| The Wi-Fi passphrase | it opens the whole network, not just the frame | `wpa_supplicant.conf` / NetworkManager, root only |
| Control of the frame | changing photos and settings is a nuisance done by a stranger | the API |
| The pairing code | short-lived, but it is the key to everything above | the panel, deliberately visible |

## Who might attack, and what stops them

| Adversary | Capability | Defence |
| --- | --- | --- |
| A guest on the same Wi-Fi | can reach the HTTP port | bearer token; nothing but `/v1/info` and `/v1/pairing` without one |
| A neighbour with a phone | can see Bluetooth advertisements | BLE requests need a token; pairing needs the code on the panel |
| Someone who reads the SD card | has the database and the files | tokens are stored hashed; the Wi-Fi file is root-only |
| A passer-by looking at the frame | sees the panel | the panel shows a pairing code **only** during a pairing window |
| Passive network sniffer | sees traffic on the LAN | **not defended in v1** — see "Known limits" |

Out of scope: someone with physical possession of the frame and a screwdriver,
and anyone who can flash malicious firmware. Nothing here survives that, and
pretending otherwise would be dishonest.

## Pairing

The panel is the out-of-band channel. That is the whole idea: the code proves
that whoever is pairing can *see* the frame, which a remote attacker cannot.

1. A pairing window opens on first boot, or when button **C** is pressed. It
   lasts five minutes or until one client pairs successfully.
2. The frame draws a six-digit code and a QR on the panel. The QR carries the
   device UUID, the API version, and the frame's X25519 public key.
3. The app calls `POST /v1/pairing` with the code, a client name and its own
   public key. This works over HTTP or over the Bluetooth tunnel; the rule is
   the same on both.
4. The frame checks the code in constant time, then issues:
   - a **token**: 32 random bytes, base64url, returned once and never again;
   - a **client id**;
   - confirmation of its own public key, so the app can encrypt secrets to it.
5. The frame stores `sha256(token)` with the client name, so a database copy
   does not yield working tokens.

Rate limiting: five attempts per window, then the window closes and the frame
asks for a button press. A wrong code costs a walk to the frame, which is the
right cost.

## Secrets in transit

The Wi-Fi passphrase is the only secret the app sends *to* the frame. It is
encrypted with the frame's X25519 public key using a libsodium-style sealed box
(X25519 + XChaCha20-Poly1305, via the `cryptography` package), so a sniffer on
the LAN sees ciphertext even though the transport is plain HTTP.

Everything else the app sends is either public (photo bytes, titles) or a
token, which is a bearer credential already.

## What a token may do

All tokens are equal in v1: a paired client may read the library, add photos,
change settings above the safety floor, and revoke other clients. Fine-grained
roles are not worth the complexity for a family frame.

Two things a token may **not** do:

- change `power.send_sysup` or `display.busy_pin` — those are hardware wiring
  facts, and getting them wrong wedges the panel (O14). They stay in
  `/etc/clei-frame/config.toml`, owner-editable.
- raise the power-off behaviour above what the hardware can actually do.

## Known limits

- **Plain HTTP on the LAN (O6).** Tokens and photos are visible to a passive
  sniffer on the same network. The alternatives are pinned self-signed TLS
  (more moving parts, certificate lifetime to manage) or per-request HMAC
  (protects integrity, not confidentiality). Recommendation for v1: keep HTTP,
  document it, and revisit when the app has a certificate store.
- **Bluetooth pairing is "Just Works"** at the OS layer, so it has no
  man-in-the-middle protection; the pairing code supplies that at the
  application layer instead, which is why it exists on both transports.
- **The code is on the panel**, so anyone in the room during a pairing window
  can pair. That is intentional: it matches "whoever is holding the frame".
- **No audit beyond the log**, which is capped and local.

## Operational rules for the backend

- Never log a token, a code, or a Wi-Fi passphrase. Log the client id instead.
- Compare codes and tokens in constant time.
- The database is `0600` and owned by root; the service runs as root (T10).
- A pairing window that expires must clear the code from memory and redraw the
  photo, so a stale code cannot be read off the panel later.
- Revoking a client takes effect immediately: tokens are looked up per request,
  not cached in memory.
