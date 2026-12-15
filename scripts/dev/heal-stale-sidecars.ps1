# Restart sidecars whose shared network namespace went stale (local env only).
#
# Sidecar *-tls containers use `network_mode: service:<app>`. When Docker Desktop
# (re)starts, it starts every `unless-stopped` container without honouring compose
# `depends_on`; the parent app (e.g. odoo) may crash-restart after its sidecar is
# up, leaving the sidecar attached to a dead namespace (connection refused ->
# 503 -> Traefik "Bad Gateway").
#
# One pass per run; the scheduled task (install-heal-stale-sidecars.ps1) runs it at
# logon and every 2 minutes, so a Docker restart mid-session is healed too.
#   - running sidecar, parent started later  -> docker restart <sidecar>
#   - sidecar whose parent container is gone (parent recreated alone; Exited 255
#     "No such container") -> logged only: needs `compose up -d --no-deps
#     --force-recreate <sidecar>`, which this script does not guess.
# Runbook: docs/runbooks/multi-env-local.md section 5.2.

$logDir = Join-Path $env:LOCALAPPDATA 'efn'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir 'heal-stale-sidecars.log'
function Write-Log($msg) { "$(Get-Date -Format s) $msg" | Add-Content -Path $log }

docker info *> $null
if ($LASTEXITCODE -ne 0) { exit 0 }   # Docker not up yet; the next run retries.

$ids = @(docker ps -aq --filter 'label=com.docker.compose.project')
if ($ids.Count -eq 0) { exit 0 }

$rows = docker inspect --format '{{.Name}}|{{.HostConfig.NetworkMode}}|{{.State.Status}}|{{.State.StartedAt}}|{{.HostConfig.RestartPolicy.Name}}' $ids
foreach ($row in $rows) {
    $name, $mode, $status, $started, $policy = $row.Split('|')
    if ($mode -notlike 'container:*') { continue }
    $n = $name.TrimStart('/')
    $parent = $mode.Substring('container:'.Length)
    $parentInfo = docker inspect --format '{{.State.Status}}|{{.State.StartedAt}}' $parent 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $parentInfo) {
        # Only warn for sidecars that are meant to run (skip ones stopped on purpose / old stacks).
        if ($policy -ne 'no' -and $status -ne 'running') {
            $flag = Join-Path $logDir "orphan-$n.flag"
            if (-not (Test-Path $flag)) {
                Write-Log "ORPHAN sidecar $n (parent gone); fix: compose up -d --no-deps --force-recreate <sidecar>"
                New-Item -ItemType File -Path $flag | Out-Null
            }
        }
        continue
    }
    $parentStatus, $parentStarted = $parentInfo.Split('|')
    if ($status -ne 'running' -or $parentStatus -ne 'running') { continue }
    # RFC3339 timestamps; compare at second precision (fraction length varies).
    if ($parentStarted.Substring(0, 19) -gt $started.Substring(0, 19)) {
        docker restart $n *> $null
        Write-Log "restarted stale sidecar $n (exit $LASTEXITCODE)"
    }
}
