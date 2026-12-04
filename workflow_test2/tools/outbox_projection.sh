#!/bin/bash
set -u
export OUTBOX_PROJECTION_DELAY_MINUTES="${OUTBOX_PROJECTION_DELAY_MINUTES:-2}"
cd /home/ubuntu/workflow_test2 || exit 1
out="$(/home/ubuntu/whats_server/venv/bin/python tools/outbox_projection.py --apply 2>&1)"
rc=$?
if [ "$rc" -ne 0 ] || ! printf '%s' "$out" | grep -q 'projected=0 '; then
  mkdir -p /home/ubuntu/logs
  printf '\n%s\n%s\n' "$(date -Is)" "$out" >> /home/ubuntu/logs/outbox_projection.log
fi
exit 0
