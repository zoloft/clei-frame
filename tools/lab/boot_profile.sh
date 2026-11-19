#!/bin/bash
# Boot-time baseline for plan task M1-15, and again after M3-09.
#
# Run on the frame:  sudo bash boot_profile.sh
#
# The point is to know what we are starting from, and what can be dropped,
# because every second between the switch press and the ready screen is a
# second the user stands in front of an unchanged panel.

set -u

echo "=== version"
uname -srm
. /etc/os-release 2>/dev/null && echo "$PRETTY_NAME"

echo
echo "=== total"
systemd-analyze

echo
echo "=== slowest units"
systemd-analyze blame | head -25

echo
echo "=== critical chain"
systemd-analyze critical-chain

echo
echo "=== running services"
systemctl list-units --type=service --state=running --no-pager --no-legend | awk '{print $1}'

echo
echo "=== enabled units"
systemctl list-unit-files --state=enabled --no-pager --no-legend | awk '{print $1}'

echo
echo "=== daemon start (clei-frame)"
systemctl show clei-frame.service -p ActiveEnterTimestamp -p ExecMainStartTimestamp -p NRestarts 2>/dev/null
