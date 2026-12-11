# Restart sidecars whose shared network namespace went stale (local env only).
#
# Sidecar *-tls containers use `network_mode: service:<app>`. When Docker Desktop
# boots, it starts every `unless-stopped` container without honouring compose
# `depends_on`; the parent app (e.g. odoo) may crash-restart after its sidecar is
# up, leaving the sidecar attached to a dead namespace (503 -> Traefik "Bad
# Gateway"). This script waits for Docker, then for a few minutes restarts any
# running sidecar whose parent started later than the sidecar itself.
# Runbook: docs/runbooks/multi-env-local.md section 5.2.
param(
    [int]$WatchMinutes = 10,
    [int]$DockerWaitMinutes = 15
)

$logDir = Join-Path $env:LOCALAPPDATA 'efn'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir 'heal-stale-sidecars.log'
function Write-Log($msg) { "$(Get-Date -Format s) $msg" | Add-Content -Path $log }

$deadline = (Get-Date).AddMinutes($DockerWaitMinutes)
while ($true) {
    docker info *> $null
    if ($LASTEXITCODE -eq 0) { break }
    if ((Get-Date) -gt $deadline) { Write-Log 'docker not ready, giving up'; exit 1 }
    Start-Sleep -Seconds 10
}
Write-Log 'docker ready, watching sidecars'

$end = (Get-Date).AddMinutes($WatchMinutes)
do {
    $ids = @(docker ps -q)
    if ($ids.Count -gt 0) {
        $rows = docker inspect --format '{{.Name}}|{{.HostConfig.NetworkMode}}|{{.State.StartedAt}}' $ids
        foreach ($row in $rows) {
            $name, $mode, $started = $row.Split('|')
            if ($mode -notlike 'container:*') { continue }
            $parent = $mode.Substring('container:'.Length)
            $parentStarted = docker inspect --format '{{.State.StartedAt}}' $parent 2>$null
            if ($LASTEXITCODE -ne 0 -or -not $parentStarted) { continue }
            # RFC3339 timestamps; compare at second precision (fraction length varies).
            if ($parentStarted.Substring(0, 19) -gt $started.Substring(0, 19)) {
                $n = $name.TrimStart('/')
                docker restart $n *> $null
                Write-Log "restarted stale sidecar $n (exit $LASTEXITCODE)"
            }
        }
    }
    if ((Get-Date) -lt $end) { Start-Sleep -Seconds 15 }
} while ((Get-Date) -lt $end)
Write-Log 'done'
