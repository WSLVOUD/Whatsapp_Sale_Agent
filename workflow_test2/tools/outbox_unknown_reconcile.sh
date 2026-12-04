#!/bin/bash
set -u
cd /home/ubuntu/workflow_test2 || exit 1
out="$(/home/ubuntu/whats_server/venv/bin/python tools/outbox_unknown_reconcile.py 2>&1)"
if ! printf '%s' "$out" | grep -q 'fixed=0'; then
  mkdir -p /home/ubuntu/logs
  printf '\n%s\n%s\n' "$(date -Is)" "$out" >> /home/ubuntu/logs/outbox_unknown_reconcile.log
fi
exit 0
