#!/bin/bash
# Give the Witty Pi the two signals it needs, in the vendor's configuration.
#
# The board powers the Pi on and then waits for two things before it will cut
# power again:
#   - SYS_UP: a short pulse on GPIO17, sent by the Pi once it is up;
#   - TXD (GPIO14) high while the Pi runs, low once it has halted.
#
# On this image Bluetooth owns the PL011 on GPIO14/15, and TXD does not hold
# high from early boot, so the board sees "Pi is off" and cuts power a few
# seconds after power-on. Moving Bluetooth to the mini-UART frees the PL011,
# which is what UUGear's own installer does.
#
# This is a lab script: clei-frame-setup (M2-03) will own these lines.
#
# Run as root on the frame:  sudo bash apply_txd_config.sh [--revert]
set -euo pipefail

CONFIG=/boot/firmware/config.txt
BACKUP="$CONFIG.clei-lab-backup"
MARKER="# clei-frame lab: Witty Pi TXD"

if [ "${1:-}" = "--revert" ]; then
  [ -f "$BACKUP" ] || { echo "no backup at $BACKUP" >&2; exit 1; }
  cp "$BACKUP" "$CONFIG"
  echo "restored $CONFIG from $BACKUP; reboot to apply"
  exit 0
fi

[ -f "$BACKUP" ] || cp "$CONFIG" "$BACKUP"

# enable_uart=1 turns the PL011 on so its TX line idles high.
sed -i 's/^enable_uart=.*/enable_uart=1/' "$CONFIG"
grep -q '^enable_uart=' "$CONFIG" || echo 'enable_uart=1' >> "$CONFIG"

# miniuart-bt moves Bluetooth to the mini-UART, freeing the PL011.
if ! grep -qxF 'dtoverlay=miniuart-bt' "$CONFIG"; then
  printf '%s\ndtoverlay=miniuart-bt\n' "$MARKER" >> "$CONFIG"
fi

echo "--- changes"
diff "$BACKUP" "$CONFIG" || true
echo "--- reboot to apply: sudo reboot"
