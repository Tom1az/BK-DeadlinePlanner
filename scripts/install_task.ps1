# Registers the "BK Study Hub" scheduled task: runs at 09:00, 15:00, 21:00 daily.
# If the PC was off at a scheduled time, it runs as soon as you log in (StartWhenAvailable).
# Usage (from WSL):  ./scripts/install_task.sh        Remove:  ./scripts/install_task.sh --uninstall
param(
  [Parameter(Mandatory = $true)][string]$Distro,
  [Parameter(Mandatory = $true)][string]$RunScript,
  [string[]]$Times = @("09:00", "15:00", "21:00"),
  [switch]$Uninstall
)
$ErrorActionPreference = "Stop"
$TaskName = "BK Study Hub"

# Remove tasks registered under the app's old names, if any.
foreach ($old in "bk-morning", "BK-DeadlinePlanner") {
  if (Get-ScheduledTask -TaskName $old -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $old -Confirm:$false
    Write-Host "Removed old task $old"
  }
}

if ($Uninstall) {
  Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
  Write-Host "Removed task $TaskName"
  exit 0
}

# Hidden PowerShell window -> wsl.exe -> run.sh (no console flashing on screen)
$wslCmd = "wsl.exe -d '$Distro' -- bash -lc '$RunScript'"
$action = New-ScheduledTaskAction -Execute "powershell.exe" `
  -Argument "-NoProfile -NonInteractive -WindowStyle Hidden -Command `"$wslCmd`""

$triggers = $Times | ForEach-Object { New-ScheduledTaskTrigger -Daily -At $_ }

$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries `
  -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 15) `
  -MultipleInstances IgnoreNew

# Interactive = only while you're logged in, so the toast/browser show up on your desktop.
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $triggers -Settings $settings `
  -Principal $principal -Description "Daily HCMUT deadline + teacher mail dashboard" -Force | Out-Null

Write-Host "Registered task '$TaskName' at $($Times -join ', ') (distro: $Distro)"
Write-Host "Test now:  Start-ScheduledTask -TaskName '$TaskName'"
