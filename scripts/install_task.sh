#!/usr/bin/env bash
# Register (or with --uninstall remove) the Windows scheduled task from inside WSL.
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PS1_WIN="$(wslpath -w "$DIR/scripts/install_task.ps1")"
EXTRA=()
[[ "$1" == "--uninstall" ]] && EXTRA=(-Uninstall)
cd /mnt/c && powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$PS1_WIN" \
  -Distro "$WSL_DISTRO_NAME" -RunScript "$DIR/run.sh" "${EXTRA[@]}"
