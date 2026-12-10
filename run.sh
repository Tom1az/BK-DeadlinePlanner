#!/usr/bin/env bash
# Entry point for Windows Task Scheduler (via wsl.exe). Logs go to logs/bk-deadline-planner.log
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR" || exit 1
# Give the network a moment after resume/boot (task may fire right after login)
for i in $(seq 1 12); do
  curl -s -m 5 -o /dev/null https://lms.hcmut.edu.vn && break
  sleep 5
done
exec "$DIR/.venv/bin/python" -m bk_deadline_planner run "$@" >> "$DIR/logs/cron.out" 2>&1
