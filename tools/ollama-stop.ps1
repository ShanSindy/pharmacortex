$root = Split-Path -Parent $PSScriptRoot
$pidFile = "$root\.local\ollama.pid"
if (Test-Path $pidFile) { $id = [int](Get-Content $pidFile); $p = Get-Process -Id $id -ErrorAction SilentlyContinue
  if ($p -and $p.Path -like "$root\.local\ollama\*") { Stop-Process -Id $id -Force; "stopped $id" } else { "pid $id not a project ollama" } }
# runner child processes started by that server
Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -like "$root\.local\ollama\*" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force; "stopped child $($_.ProcessId)" }
