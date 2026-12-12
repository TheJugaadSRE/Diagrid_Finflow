# Starts the FinFlow backend (FastAPI + Dapr workflow worker) with its Dapr sidecar.
$env:PYTHONUTF8 = "1"
$root = Join-Path $PSScriptRoot ".."
Set-Location (Join-Path $root "backend")
& "$env:USERPROFILE\.dapr\bin\dapr.exe" run --app-id finflow --app-port 8000 --dapr-http-port 3500 --dapr-grpc-port 50001 `
  --resources-path ..\components -- .\.venv\Scripts\python.exe -W ignore -m uvicorn app.main:app --port 8000
