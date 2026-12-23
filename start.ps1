$ErrorActionPreference = "Stop"
$exe = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $exe)) { throw "Run .\scripts\setup.ps1 first." }
& $exe -B -X utf8 (Join-Path $PSScriptRoot "studio\server.py") @args
if ($LASTEXITCODE -ne 0) { throw "Handwrite Studio stopped ($LASTEXITCODE)" }
