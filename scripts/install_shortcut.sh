#!/usr/bin/env bash
# Creates a "bk-morning" shortcut on the Windows Desktop that opens the control panel.
# (Closing the console window that appears stops the panel.)
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd /mnt/c && powershell.exe -NoProfile -Command "
\$s = (New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop') + '\bk-morning.lnk');
\$s.TargetPath = 'wsl.exe';
\$s.Arguments = '-d $WSL_DISTRO_NAME -- $DIR/bk ui';
\$s.WindowStyle = 7;
\$s.Description = 'bk-morning control panel';
\$s.Save(); Write-Host 'Shortcut created on Desktop'"
