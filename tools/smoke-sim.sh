#!/bin/bash
# End-to-end smoke test: daemon in simulation mode, driven through the CLI.
set -u
export CLEI_FRAME_ROOT=/tmp/cf
export PYTHONPATH=/src/backend/src

rm -rf "$CLEI_FRAME_ROOT"
mkdir -p "$CLEI_FRAME_ROOT"

python3 - <<'PY'
from PIL import Image
Image.new("RGB", (2400, 1600), (200, 60, 40)).save("/tmp/cf/photo1.jpg", quality=90)
Image.new("RGB", (800, 1200), (30, 120, 200)).save("/tmp/cf/photo2.png")
PY

python3 -m clei_frame --sim --skip-ready >/tmp/cf/daemon.log 2>&1 &
daemon=$!
sleep 4

sock="$CLEI_FRAME_ROOT/run/clei-frame/api.sock"
echo "=== http"
python3 /src/tools/http-smoke.py
echo "=== status"
python3 -m clei_frame.cli --socket "$sock" status || true

echo "=== add two photos"
python3 -m clei_frame.cli --socket "$sock" photos add /tmp/cf/photo1.jpg || true
python3 -m clei_frame.cli --socket "$sock" photos add /tmp/cf/photo2.png --title "Blue" || true

echo "=== list"
python3 -m clei_frame.cli --socket "$sock" photos list || true

echo "=== next / previous"
python3 -m clei_frame.cli --socket "$sock" display next || true
python3 -m clei_frame.cli --socket "$sock" display previous || true

echo "=== screens"
python3 -m clei_frame.cli --socket "$sock" screen ready && echo "ready ok" || true
python3 -m clei_frame.cli --socket "$sock" display test-pattern || true

echo "=== files"
ls "$CLEI_FRAME_ROOT"/run/clei-frame/frames | tail -5
ls "$CLEI_FRAME_ROOT"/var/lib/clei-frame/photos/*/ | head -8

echo "=== status again"
python3 -m clei_frame.cli --socket "$sock" status || true

echo "=== log"
tail -5 /tmp/cf/daemon.log

kill "$daemon" 2>/dev/null
wait "$daemon" 2>/dev/null
echo "smoke test finished"
