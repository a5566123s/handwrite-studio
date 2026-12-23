param(
    [string]$Python = "",
    [string]$Packs = "",
    [string]$Wheels = "",
    [string]$BaseUrl = "",
    [switch]$Offline
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$venv = Join-Path $root ".venv"
$exe = Join-Path $venv "Scripts\python.exe"
function Invoke-StudioSetupStep {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program failed ($LASTEXITCODE)" }
}
if (-not (Test-Path -LiteralPath $exe)) {
    if ($Python) { Invoke-StudioSetupStep $Python @("-m","venv",$venv) }
    elseif (Get-Command py -ErrorAction SilentlyContinue) { Invoke-StudioSetupStep "py" @("-3.12","-m","venv",$venv) }
    else { Invoke-StudioSetupStep "python" @("-m","venv",$venv) }
}
$pipArgs = @("-m","pip","install","--disable-pip-version-check","-r",(Join-Path $root "requirements.txt"))
if ($Wheels) { $pipArgs += @("--find-links",$Wheels) }
if ($Offline) { $pipArgs += "--no-index" }
Invoke-StudioSetupStep $exe $pipArgs
$assetArgs = @("-X","utf8",(Join-Path $PSScriptRoot "download_assets.py"))
if ($Packs) { $assetArgs += @("--packs",$Packs) }
if ($BaseUrl) { $assetArgs += @("--base-url",$BaseUrl) }
if ($Offline) { $assetArgs += "--offline" }
Invoke-StudioSetupStep $exe $assetArgs
Invoke-StudioSetupStep $exe @("-X","utf8",(Join-Path $PSScriptRoot "check_environment.py"))
