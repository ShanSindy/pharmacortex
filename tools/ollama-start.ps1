# Starts the project-local Ollama bound to loopback only. State stays under .local. Stop with tools\ollama-stop.ps1.
$root = Split-Path -Parent $PSScriptRoot
$env:OLLAMA_HOST = '127.0.0.1:11437'
$env:OLLAMA_MODELS = "$root\.local\models"
$env:OLLAMA_NO_CLOUD = '1'
$env:OLLAMA_ORIGINS = 'http://127.0.0.1:11437'
$env:OLLAMA_KEEP_ALIVE = '5m'
$env:OLLAMA_CONTEXT_LENGTH = '8192'   # server default; the OpenAI-compatible path used by Ruflo cannot set num_ctx per request
$env:OLLAMA_TMPDIR = "$root\.local\tmp"
$env:TEMP = "$root\.local\tmp"; $env:TMP = "$root\.local\tmp"
$p = Start-Process -FilePath "$root\.local\ollama\ollama.exe" -ArgumentList 'serve' -WorkingDirectory "$root\.local" `
  -RedirectStandardOutput "$root\.local\logs\ollama.out.log" -RedirectStandardError "$root\.local\logs\ollama.err.log" -WindowStyle Hidden -PassThru
Set-Content "$root\.local\ollama.pid" $p.Id
"started pid $($p.Id)"
