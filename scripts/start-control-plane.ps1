# Starts the two local Dapr control-plane services that `dapr init --slim` installs but does not launch.
# Run once per session in its own terminal; leave it running. (Windows: placement must use port 6050.)
$bin = Join-Path $env:USERPROFILE ".dapr\bin"
$data = Join-Path $PSScriptRoot "..\.dapr-data"
New-Item -ItemType Directory -Force $data | Out-Null
Start-Process "$bin\placement.exe" -ArgumentList "--port","6050","--healthz-port","8081","--metrics-port","9091","--raft-logstore-path","$data\raft" -WindowStyle Hidden `
  -RedirectStandardOutput "$data\placement.log" -RedirectStandardError "$data\placement.err.log"
Start-Process "$bin\scheduler.exe" -ArgumentList "--port","6060","--healthz-port","8082","--metrics-port","9092","--etcd-data-dir","$data\scheduler" -WindowStyle Hidden `
  -RedirectStandardOutput "$data\scheduler.log" -RedirectStandardError "$data\scheduler.err.log"
Write-Host "placement :6050  scheduler :6060  (logs in .dapr-data/)"

