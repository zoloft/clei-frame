#!/bin/bash
# Gate G1: run N complete wake cycles and report each one.
#
# Run this on the development machine, with the user at the frame. Each cycle
#
#   1. waits for the frame to answer (the user presses the Witty Pi switch),
#   2. draws a panel test pattern and checks the script succeeded,
#   3. sends SYS_UP and halts, and waits for the power cut,
#
# and the frame must come back on its own after the next press.
#
#   CYCLES=10 bash tools/lab/soak_cycles.sh
#
# Anything other than a clean cycle stops the run: a soak that reports success
# after a failure is worse than no soak.

set -u

HOST=${HOST:-dietpi@192.168.1.71}
CYCLES=${CYCLES:-10}
WAKE_TIMEOUT=${WAKE_TIMEOUT:-240}
REFRESH_TIMEOUT=${REFRESH_TIMEOUT:-180}
CUT_TIMEOUT=${CUT_TIMEOUT:-120}

reply() { ssh -o BatchMode=yes -o ConnectTimeout=3 "$HOST" "$@" 2>/dev/null; }

wait_up() {
  local start=$SECONDS
  while [ $((SECONDS - start)) -lt "$WAKE_TIMEOUT" ]; do
    if reply true; then
      echo "  up after $((SECONDS - start))s"
      return 0
    fi
    sleep 1
  done
  echo "  did not come up within ${WAKE_TIMEOUT}s" >&2
  return 1
}

wait_down() {
  local start=$SECONDS
  while [ $((SECONDS - start)) -lt "$CUT_TIMEOUT" ]; do
    if ! reply true; then
      echo "  power cut after $((SECONDS - start))s"
      return 0
    fi
    sleep 1
  done
  echo "  still reachable after ${CUT_TIMEOUT}s: power was not cut" >&2
  return 1
}

fail=0
for cycle in $(seq 1 "$CYCLES"); do
  echo "=== cycle $cycle of $CYCLES"
  echo "  press the switch if the frame is dark"

  if ! wait_up; then fail=1; break; fi

  uptime_s=$(reply "cut -d. -f1 /proc/uptime" || echo "?")
  sysup=$(reply "systemctl show lab-sysup -p Result --value" || echo "?")
  txd=$(reply "cat /sys/class/leds/witty-txd/brightness" || echo "?")
  echo "  uptime ${uptime_s}s, sysup ${sysup}, txd ${txd}"

  echo "  drawing a test pattern"
  if ! reply "cd ~/lab && sudo -n ~/lab-venv/bin/python panel_test.py --pattern bars \
        --text 'cycle $cycle' --debounce 500 --no-trace --speed fast" \
      | grep -q "run 1: show() returned"; then
    echo "  panel refresh failed" >&2
    fail=1
    break
  fi
  echo "  panel refreshed"

  echo "  halting"
  reply "sudo -n nohup ~/lab-venv/bin/python ~/lab/sysup_and_halt.py >/tmp/halt.log 2>&1 &"
  if ! wait_down; then fail=1; break; fi
done

if [ "$fail" -ne 0 ]; then
  echo "GATE G1: FAILED at cycle $cycle"
  exit 1
fi
echo "GATE G1: $CYCLES clean cycles"
