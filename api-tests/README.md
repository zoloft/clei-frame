# API collection

A Bruno collection (OpenCollection YAML) that exercises the frame the way the
app does: read the identity, pair with the code on the panel, then drive the
library, the display and the settings with the token that comes back.

## Running it

Against a fresh simulator — no frame needed, and the right thing for CI:

```sh
make api-test
```

Against the real frame, with the code currently shown on its panel:

```sh
make api-test-pi CODE=123456
```

Or from this directory, if you want the GUI:

```sh
cd api-tests
npx @usebruno/cli run --env sim     # or: open the folder in the Bruno app
```

## Why a fresh simulator per run

A pairing window opens once and closes when it is used or after five failed
attempts — that is the design (`brain/security.md`), and it means a second run
against the same daemon would fail at step 2. `make api-test` therefore starts
a throwaway container, seeds the code with `CLEI_FRAME_PAIRING_CODE=123456`
(simulation only; on a frame the code is always random), runs the collection
and removes the container.

## What is covered

| File | Checks |
| --- | --- |
| `01-info` | the frame answers, and is unauthenticated |
| `02-pair` | the code buys a token and a key |
| `03-status` | the token works and status has the promised shape |
| `04-upload-photo` | multipart upload; the photo is stored at panel size |
| `05-list-photos` | the library lists it |
| `06-preview` | the dithered PNG the panel would draw |
| `07-show-photo` | `202` and a queued refresh |
| `08-next` | cycling works with more than zero photos |
| `09-settings` | dotted-key change is accepted and reflected |
| `10-settings-refused` | wiring keys (`display.busy_pin`) are refused with `422` |
| `11-power-off` | refused with `409` while the frame cannot cut its own power |
| `12-logs` | the ring buffer answers |

## Known gaps

- **Wi-Fi join** is not in the collection: the passphrase must be sealed to the
  frame's X25519 key, which needs crypto the YAML runner cannot do. Use the
  app, or `tools/seal-secret.py` and `curl`.
- **`power/off`** expects `409`. When the BUSY reroute is done and
  `power.send_sysup` is enabled, that request becomes a `202` and the
  assertion should change with it.
- The collection changes real settings on a real frame (`display.speed` to
  medium). That is deliberate — it proves writes work — but do not point it at
  a frame someone is using.
