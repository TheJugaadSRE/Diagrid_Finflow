# Stops the FinFlow backend + its sidecar (does NOT touch placement/scheduler).
Get-CimInstance Win32_Process | Where-Object {
  $_.Name -in 'dapr.exe','daprd.exe' -or ($_.Name -eq 'python.exe' -and $_.CommandLine -like '*app.main:app*') } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
