$ErrorActionPreference = 'Stop'

$repo = Split-Path -Parent $MyInvocation.MyCommand.Path
$backend = Join-Path $repo 'backend'

$hostAddr = if ($env:HOST) { $env:HOST } else { '127.0.0.1' }
$port = if ($env:PORT) { [int]$env:PORT } else { 5000 }

function Get-ListenerProcessId([int]$p) {
  $conn = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($null -ne $conn) { return [int]$conn.OwningProcess }
  return $null
}

$procId = Get-ListenerProcessId $port
if ($procId) {
  Write-Output "Server already running on http://$hostAddr`:$port (PID=$procId)"
  Start-Process "http://$hostAddr`:$port/login"
  return
}

$logsDir = Join-Path $backend 'logs'
New-Item -ItemType Directory -Path $logsDir -Force | Out-Null
$outLog = Join-Path $logsDir 'server.out.log'
$errLog = Join-Path $logsDir 'server.err.log'

Write-Output "Starting website server..."
Write-Output "Backend: $backend"
Write-Output "URL: http://$hostAddr`:$port/login"

if (-not $env:GOOGLE_MAPS_API_KEY) {
  Write-Output "NOTE: GOOGLE_MAPS_API_KEY is not set, so the dashboard will NOT use Google Maps (it will fall back to the non-Google map renderer)."
}

# Start as a detached process so it keeps running.
Start-Process -FilePath 'py' -ArgumentList @('-3.11','app.py') -WorkingDirectory $backend -RedirectStandardOutput $outLog -RedirectStandardError $errLog -WindowStyle Normal | Out-Null

# Wait until it responds.
$ok = $false
for ($i = 0; $i -lt 60; $i++) {
  Start-Sleep -Milliseconds 500
  try {
    $resp = Invoke-WebRequest -UseBasicParsing "http://$hostAddr`:$port/health" -TimeoutSec 2
    if ($resp.StatusCode -eq 200) { $ok = $true; break }
  } catch {
    # keep waiting
  }
}

if (-not $ok) {
  Write-Output "Server did not become ready in time."
  Write-Output "Check logs: $outLog and $errLog"
  exit 1
}

Start-Process "http://$hostAddr`:$port/login"
Write-Output "Ready. Opened browser to /login."
