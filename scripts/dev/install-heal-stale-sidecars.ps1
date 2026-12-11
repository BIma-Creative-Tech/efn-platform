# Register (or remove with -Uninstall) the logon task that runs heal-stale-sidecars.ps1.
# Local env only; current user, no admin needed. Runbook: docs/runbooks/multi-env-local.md 5.2.
param([switch]$Uninstall)

$taskName = 'EFN heal stale sidecars'
if ($Uninstall) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    "removed: $taskName"
    exit 0
}

$script = Join-Path $PSScriptRoot 'heal-stale-sidecars.ps1'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument "-NoProfile -WindowStyle Hidden -File `"$script`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$trigger.Delay = 'PT1M'
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 40)
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings `
    -Description 'Restart Docker sidecars with a stale network namespace after boot (efn-platform)' `
    -Force | Out-Null
"registered: $taskName -> $script"
