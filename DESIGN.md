# Clei Frame — Companion App Design System (`DESIGN.md`)

Source of truth for the Clei Frame companion app UI (Android, iOS, and macOS via Compose Multiplatform, per `brain/decisions.md` D6 and T13).

- **Figma file:** https://www.figma.com/design/LZuEHREQH4DZg3mYCJu4XH
- **API contract:** `api/openapi.yaml` (v1)
- **BLE contract:** `api/ble-protocol.md`
- **Implementation scope:** Phase B (milestones M7–M9 in `brain/plan.md`, starting after Gate G2)

---

## 1. Visual Direction

The app mirrors the physical frame: a **13.3" 6-color Spectra e-ink gallery display** that spends most of its life powered off, quietly holding a photograph on matte paper.

- **Warm archival paper & gallery ink:** Off-white paper canvas (`#F7F5F0`), crisp white cards (`#FFFFFF`), matte passe-partout framing (`#EAE5DC`) around 4:3 photo previews, and deep botanical pine (`#1F4D3F`) as the sole primary accent.
- **Calm, low-urgency hardware UX:** E-ink refreshes take ~23 s (photos) / ~11 s (UI screens), and waking from the Witty Pi switch takes ~45 s. The UI reflects this honestly — clear status pills, sleeping-frame queuing, and resumable BLE/LAN progress — without noisy animations or false immediacy.
- **Editorial meets technical:** Warm serif display headers (`Newsreader`) paired with clean geometric UI sans (`Instrument Sans`) and crisp monospace (`JetBrains Mono`) for hostnames, IPs, voltages, and 6-digit pairing codes.

---

## 2. Design Tokens (`Clei Tokens` in Figma)

### 2.1 Colors (Light Mode)

| Token | Hex | Role |
| --- | --- | --- |
| `bg/canvas` | `#F7F5F0` | App screen background (warm archival paper) |
| `bg/surface` | `#FFFFFF` | Elevated cards, inputs, grouped settings, bottom bar |
| `bg/subtle` | `#EFECE5` | Inset pills, segmented control tracks, hint banners, icon wells |
| `bg/frame-mat` | `#EAE5DC` | Passe-partout mat framing 4:3 e-ink photo previews |
| `text/primary` | `#1A1917` | Primary headings, labels, values |
| `text/secondary` | `#66625B` | Subtitles, metadata, inactive tab icons/labels |
| `text/tertiary` | `#948F86` | Overlines, timestamps, chevrons, subtle mono metadata |
| `border/subtle` | `#E3DFD6` | Default card outlines and list dividers (1 px) |
| `border/strong` | `#CCC6B9` | Secondary button borders, matte frame edges, inactive code boxes |
| `accent/primary` | `#1F4D3F` | Primary CTAs, active tabs, selected frame border, LAN/Awake foreground |
| `accent/primary-soft` | `#E4EFEA` | Active tab pill, LAN/Awake badge background, selected Wi-Fi row |
| `accent/amber` | `#B56E04` | Sleeping/queued notice text, low-battery warnings |
| `accent/amber-soft` | `#FDF3E3` | Wake prompt banner, queued badge background |
| `accent/danger` | `#B9382C` | Power Off, Delete photo, Revoke paired client |
| `accent/danger-soft` | `#FBEAE8` | Destructive button soft fill |
| `accent/blue` | `#25589E` | Bluetooth / BLE indicator foreground |
| `accent/blue-soft` | `#E8F0FA` | Bluetooth / BLE badge background |

**Spectra 6-Color E-Ink Palette Swatches** (used on the Crop & E-Ink Preview screen):

| Token | Hex |
| --- | --- |
| `ink/black` | `#161616` |
| `ink/white` | `#F9F8F4` |
| `ink/red` | `#C23B2B` |
| `ink/yellow` | `#E5B82A` |
| `ink/green` | `#2A6E4E` |
| `ink/blue` | `#26539C` |

### 2.2 Spacing & Corner Radii

| Token | Value | Usage |
| --- | --- | --- |
| `space/xs` | `4 dp` | Tight icon/label gaps |
| `space/sm` | `8 dp` | Inline controls, code digit gaps |
| `space/md` | `12 dp` | Card internal gaps, grid gutters |
| `space/lg` | `16 dp` | Standard section spacing, card padding |
| `space/xl` | `20 dp` | Horizontal screen margins |
| `space/2xl` | `24 dp` | Major section breaks |
| `radius/sm` | `8 dp` | Inner thumbnails, swatches |
| `radius/md` | `14 dp` | Buttons, inputs, telemetry tiles |
| `radius/lg` | `20 dp` | Gallery cards, QR viewfinder, modal sheets |
| `radius/pill` | `999 dp` | Status pills, toggles, progress bars, `+ Add` CTA |

---

## 3. Typography

| Style | Family | Weight | Size / Line Height | Tracking | Usage |
| --- | --- | --- | --- | --- | --- |
| `Display/Serif` | Newsreader | Medium (500) | `28 / 34` | `-0.4` | Screen titles (`Clei Frame`, `Living Room`, `Library`, `Settings`) |
| `Title/Large` | Instrument Sans | SemiBold (600) | `22 / 28` | `-0.3` | Modal / onboarding titles |
| `Title/Medium` | Instrument Sans | SemiBold (600) | `17 / 22` | `-0.2` | Top bar navigation titles, telemetry values |
| `Title/Small` | Instrument Sans | SemiBold (600) | `15 / 20` | `-0.1` | Card titles, primary button labels |
| `Body/Medium` | Instrument Sans | Medium (500) | `14 / 20` | `0` | Settings row titles, list items, input values |
| `Body/Regular` | Instrument Sans | Regular (400) | `14 / 20` | `0` | Settings row values, body copy |
| `Caption/Medium` | Instrument Sans | Medium (500) | `12 / 16` | `+0.1` | Status pills, tab labels, segmented controls |
| `Caption/Regular` | Instrument Sans | Regular (400) | `12 / 16` | `0` | Secondary metadata, helper hints |
| `Label/Overline` | Instrument Sans | SemiBold (600) | `11 / 14` | `+0.8` | Uppercase section headers (`YOUR FRAMES`, `DISPLAY & E-INK`) |
| `Mono/Code` | JetBrains Mono | Bold (700) | `26 / 32` | `+4.0` | 6-digit pairing code digits |
| `Mono/Small` | JetBrains Mono | Medium (500) | `12 / 16` | `0` | Hostnames (`eink-b6b3b87d.local`), IPs, voltages, `1600×1200` |

---

## 4. Reusable Components (`01 · Design System`)

| Component | Purpose |
| --- | --- |
| `System/StatusBar` | Mobile top status bar placeholder (390 px reference width) |
| `Button/Primary` | Full-width botanical pine CTA (`48 dp` height, `14 dp` radius) |
| `Button/Secondary` | Full-width outlined secondary CTA on white surface |
| `Badge/StatusPill` | Dot + label pill (`LAN · Awake`, `BLE`, `Asleep`, `On Frame`, `Queued`) |
| `Navigation/BottomBar` | 3-tab bottom bar: **Frame** (Dashboard), **Library**, **Settings** |
| `List/SettingsRow` | Key-value row with trailing chevron for grouped settings cards |

---

## 5. Screen Inventory & API Mapping

### Page `02 · Onboarding & Setup`

1. **`01 · Frame Discovery`** (`M7-05`, `M8-01`)
   - Merges mDNS (`_clei-frame._tcp`) and BLE advertisements by device UUID.
   - Groups paired frames (`LAN · Awake` vs `Asleep`) above nearby unprovisioned BLE frames (`eink-<short_id>`).
   - Includes a manual address fallback (`Enter Address Manually`).
2. **`02 · Pair Frame`** (`M7-06`, `POST /v1/pairing`)
   - Camera QR viewfinder + 6-digit setup code input (`Mono/Code`) + client name input.
   - Displays the T26 hint: *"Press button C twice within a minute to reopen pairing."*
3. **`03 · Wi-Fi Setup (BLE)`** (`M8-04`, `GET /v1/wifi/networks`, `PUT /v1/wifi`)
   - Shown after BLE pairing on an unprovisioned frame.
   - Lists scanned SSIDs with signal strength and lock icons; reassures the user that the passphrase is sealed to the pairing key (X25519 + ChaCha20-Poly1305) and rolls back automatically on failure.
   - Offers *"Skip — Use Bluetooth Only"* for offline frames.

### Page `03 · Core App Flows`

4. **`04 · Dashboard (Awake)`** (`M7-07`, `GET /v1/status`, `POST /v1/display/next|previous`, `POST /v1/power/keep-awake|off`)
   - Frame switcher header + `LAN · Awake` pill.
   - Framed 4:3 e-ink gallery card (`bg/frame-mat` passe-partout) with current photo title, index, and Previous/Next controls.
   - 3-up telemetry strip: Battery (`%` + `V`), Idle Sleep countdown, Network/IP.
   - Power controls card: `Keep Frame Awake` toggle (holds lease while app is foregrounded) and `Power Off Frame Now` (disabled/hidden when `power.can_power_off` is `false`).
5. **`05 · Dashboard (Sleeping)`** (`M7-10`)
   - Calm last-displayed preview with last-seen timestamp.
   - Amber wake prompt explaining the Witty Pi switch (~45 s boot).
   - **Queued for Next Wake** list showing pending photo uploads and settings patches waiting for the next connection.
6. **`06 · Photo Library`** (`M7-08`, `M8-05`, `GET /v1/photos`, `PUT /v1/photos/order`, `POST /v1/display/show`)
   - Header with count, total storage bytes, and `+ Add` pill CTA.
   - Inline resumable transfer banner when uploading over BLE or LAN (shows `%`, throughput in `KiB/s`, and transport).
   - 2-column 4:3 thumbnail grid with drag-reorder handles, active `On Frame` indicator, and `Show Now` quick action.
7. **`07 · Crop & E-Ink Preview`** (`M7-08`, `POST /v1/photos`, `GET /v1/photos/{id}/preview`)
   - 4:3 (`1600×1200`) rule-of-thirds cropper with `Original` vs `6-Color E-Ink Preview` segmented toggle and the 6 Spectra palette dots.
   - Photo title, `Cover` / `Contain` fit mode pills, and `Tone & Saturation` slider (`0.0–1.0`).
8. **`08 · Frame Settings`** (`M7-09`, `GET/PATCH /v1/settings`, `GET/DELETE /v1/clients`, `GET /v1/logs`)
   - **Frame Identity:** Name, Hostname (`eink-<short_id>.local`)
   - **Display & E-Ink:** Photo Refresh (`normal`/`medium`/`fast`), UI Screens (`fast`), Default Fit & Tone
   - **Power & Buttons:** Idle Sleep Timeout, Inky Buttons A–D mapping
   - **Network & Access:** Wi-Fi Network, Paired Clients (list & revoke), Diagnostics & Logs

---

## 6. Multiplatform Implementation Notes (Compose Multiplatform)

- **Mobile (Android & iOS):** Reference canvas is `390×844` with `Navigation/BottomBar` (3 tabs). Respect platform safe areas (status bar / home indicator).
- **Desktop (macOS):** Reuse the exact same token palette, cards, and components inside a two-pane layout — left navigation rail (`Frame`, `Library`, `Settings` + frame switcher) and a centered/grid main canvas (`maxWidth = 960 dp`) with native file drop onto Library.
- **BLE Uploads:** Automatically downsize images to `1600×1200` on-device before sending over BLE, and surface the resumable progress banner in `Library` and `Dashboard`.
