<#
Start or stop PostgreSQL and Redis when Docker Engine runs inside WSL.

  powershell -ExecutionPolicy Bypass -File infra\wsl\dev.ps1 up
  powershell -ExecutionPolicy Bypass -File infra\wsl\dev.ps1 down

WSL shuts Ubuntu down seconds after its last session ends, and the containers
stop with it. "up" keeps one hidden session open. "down" ends it, so Windows
gets the memory back. Database contents survive both.
#>
param([Parameter(Mandatory)][ValidateSet('up', 'down')][string]$Action)

$repo = (Resolve-Path "$PSScriptRoot\..\..").Path
$wsl = @('-d', 'Ubuntu-24.04', '-u', 'root', '--cd', $repo, '--')

if ($Action -eq 'up') {
    if (-not (Test-Path "$repo\.env")) { Write-Error 'Copy .env.example to .env first.'; exit 1 }
    # The brackets stop pgrep and pkill from matching their own command line.
    wsl @wsl pgrep -f '[r]ootcause-keepalive' | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Start-Process wsl -WindowStyle Hidden -ArgumentList '-d Ubuntu-24.04 -u root -- bash -c "exec -a rootcause-keepalive sleep infinity"'
    }
    wsl @wsl docker compose up -d --wait
    exit $LASTEXITCODE
}

wsl @wsl docker compose stop
$result = $LASTEXITCODE
wsl @wsl pkill -f '[r]ootcause-keepalive'
exit $result
