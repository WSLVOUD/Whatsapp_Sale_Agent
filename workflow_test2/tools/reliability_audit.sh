#!/bin/bash
set -u
cd /home/ubuntu/workflow_test2 || exit 1
mkdir -p /home/ubuntu/logs
out="$(/home/ubuntu/whats_server/venv/bin/python tools/reliability_audit.py 2>&1)"
rc=$?
printf '%s\n' "$out" > /home/ubuntu/logs/reliability_audit.json.tmp
mv /home/ubuntu/logs/reliability_audit.json.tmp /home/ubuntu/logs/reliability_audit.json
if [ "$rc" -ne 0 ]; then
  printf '\n%s CRITICAL\n%s\n' "$(date -Is)" "$out" >> /home/ubuntu/logs/reliability_audit.log
fi
exit 0
