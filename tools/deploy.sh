#!/bin/bash
# Install the freshly built package on the frame.
#
#   tools/deploy.sh [path/to/clei-frame_*.deb]
#
# The frame may be powered off: this reaches it over the network, so press the
# Witty Pi switch first if it is dark.
set -eu

HOST=${HOST:-dietpi@192.168.1.71}
REPO=$(cd "$(dirname "$0")/.." && pwd)
DEB=${1:-}

if [ -z "$DEB" ]; then
    DEB=$(ls -t "$REPO"/clei-frame_*.deb 2>/dev/null | head -1 || true)
fi
[ -n "$DEB" ] && [ -f "$DEB" ] || { echo "no .deb found; run make deb first" >&2; exit 1; }

echo "deploying $(basename "$DEB") to $HOST"
scp -q "$DEB" "$HOST:/tmp/clei-frame.deb"
ssh "$HOST" 'sudo -n apt-get install -y /tmp/clei-frame.deb 2>&1 | tail -5; rm -f /tmp/clei-frame.deb'

echo "--- boot configuration"
ssh "$HOST" 'sudo -n clei-frame-setup --check || true'

echo "--- service"
ssh "$HOST" 'sudo -n systemctl restart clei-frame; sleep 2; systemctl is-active clei-frame; sudo -n journalctl -u clei-frame -n 10 --no-pager'
