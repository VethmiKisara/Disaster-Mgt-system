$ErrorActionPreference = 'Stop'

$port = if ($env:PORT) { [int]$env:PORT } else { 5000 }

$conn = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($null -eq $conn) {
  Write-Output "No listener found on port $port."
  return
}

$procId = [int]$conn.OwningProcess
Write-Output "Stopping server on port $port (PID=$procId)"
Stop-Process -Id $procId -Force
