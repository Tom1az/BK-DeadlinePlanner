#!/usr/bin/env bash
# Creates a "BK-DeadlinePlanner" shortcut on the Windows Desktop that opens the control panel.
# The server runs hidden (no console window) and stops by itself ~10 minutes after the last
# browser tab is closed. Clicking the shortcut again while it runs just reopens the browser.
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ICO_WSL="$(wslpath -w "$DIR/assets/icon.ico")"
# Icon + launcher live in %LOCALAPPDATA%: Explorer doesn't reliably load icons from \\wsl$ paths,
# and wscript.exe running a .vbs with window style 0 is the way to start wsl.exe fully hidden
# (Windows Terminal ignores a shortcut's "minimized" setting).
cd /mnt/c && powershell.exe -NoProfile -Command "
\$dir = Join-Path \$env:LOCALAPPDATA 'BK-DeadlinePlanner';
New-Item -ItemType Directory -Force -Path \$dir | Out-Null;
Copy-Item -Force '$ICO_WSL' (Join-Path \$dir 'icon.ico');
\$vbs = Join-Path \$dir 'launch.vbs';
Set-Content -Encoding ASCII -Path \$vbs -Value 'CreateObject(\"WScript.Shell\").Run \"wsl.exe -d $WSL_DISTRO_NAME -- $DIR/bk ui --background\", 0, False';
\$s = (New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop') + '\BK-DeadlinePlanner.lnk');
\$s.TargetPath = 'wscript.exe';
\$s.Arguments = '\"' + \$vbs + '\"';
\$s.WorkingDirectory = \$dir;
\$s.IconLocation = (Join-Path \$dir 'icon.ico');
\$s.Description = 'BK-DeadlinePlanner control panel';
\$s.Save(); Write-Host 'Shortcut created on Desktop'"
