# Register (or remove with -Uninstall) the task that runs heal-stale-sidecars.ps1.
# Local env only; current user, no admin needed. Runbook: docs/runbooks/multi-env-local.md 5.2.
#
# The script is copied to %LOCALAPPDATA%\efn so the task keeps working when the repo
# folder switches to a branch without it (the 7 Dec install broke that way).
# Trigger: at logon, then every 2 minutes. conhost --headless avoids a window flash.
param([switch]$Uninstall)

$taskName = 'EFN heal stale sidecars'
if ($Uninstall) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    "removed: $taskName"
    exit 0
}

$dir = Join-Path $env:LOCALAPPDATA 'efn'
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$script = Join-Path $dir 'heal-stale-sidecars.ps1'
Copy-Item -Force (Join-Path $PSScriptRoot 'heal-stale-sidecars.ps1') $script

$action = New-ScheduledTaskAction -Execute 'conhost.exe' `
    -Argument "--headless powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$script`""
# The logon trigger's repetition only starts at the next logon; the -Once trigger covers the current session.
$every = New-TimeSpan -Minutes 2
$now = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval $every
$logon = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$logon.Repetition = $now.Repetition
$trigger = @($logon, $now)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings `
    -Description 'Restart Docker sidecars with a stale network namespace (efn-platform local envs)' `
    -Force | Out-Null
"registered: $taskName -> $script (logon + every 2 min)"
