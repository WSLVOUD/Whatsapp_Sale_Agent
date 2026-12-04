#!/bin/bash
set -u
cd /home/ubuntu/workflow_test2 || exit 1
out="$(/home/ubuntu/whats_server/venv/bin/python tools/quoted_msgid_backfill.py 2>&1)"
rc=$?
if [ "$rc" -ne 0 ] || ! printf '%s' "$out" | grep -q 'updated=0'; then
  mkdir -p /home/ubuntu/logs
  printf '\n%s\n%s\n' "$(date -Is)" "$out" >> /home/ubuntu/logs/quoted_msgid_backfill.log
fi
exit 0
