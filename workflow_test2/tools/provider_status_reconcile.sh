#!/bin/bash
set -u
cd /home/ubuntu/workflow_test2 || exit 1
out="$(/home/ubuntu/whats_server/venv/bin/python tools/provider_status_reconcile.py 2>&1)"
if ! printf '%s' "$out" | grep -q 'changed=0'; then
  mkdir -p /home/ubuntu/logs
  printf '\n%s\n%s\n' "$(date -Is)" "$out" >> /home/ubuntu/logs/provider_status_reconcile.log
fi
exit 0
