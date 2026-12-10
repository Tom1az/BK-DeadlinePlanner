#!/usr/bin/env bash
# Creates a "BK-DeadlinePlanner" shortcut on the Windows Desktop that opens the control panel.
# (Closing the console window that appears stops the panel.)
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ICO_WSL="$(wslpath -w "$DIR/assets/icon.ico")"
# The icon is copied to %LOCALAPPDATA% because Explorer doesn't reliably load icons from \\wsl$ paths.
cd /mnt/c && powershell.exe -NoProfile -Command "
\$dir = Join-Path \$env:LOCALAPPDATA 'BK-DeadlinePlanner';
New-Item -ItemType Directory -Force -Path \$dir | Out-Null;
Copy-Item -Force '$ICO_WSL' (Join-Path \$dir 'icon.ico');
\$s = (New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop') + '\BK-DeadlinePlanner.lnk');
\$s.TargetPath = 'wsl.exe';
\$s.Arguments = '-d $WSL_DISTRO_NAME -- $DIR/bk ui';
\$s.WindowStyle = 7;
\$s.IconLocation = (Join-Path \$dir 'icon.ico');
\$s.Description = 'BK-DeadlinePlanner control panel';
\$s.Save(); Write-Host 'Shortcut created on Desktop'"
