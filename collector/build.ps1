param(
    [string]$Version = "0.1.0"
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
py -m pip install --upgrade pyinstaller
py -m PyInstaller --noconfirm --clean --onefile --name SentinelTraceCollector `
    --hidden-import=psutil `
    --hidden-import=keyring `
    collector\main.py
$exe = Join-Path $PSScriptRoot "dist\SentinelTraceCollector.exe"
if (-not (Test-Path $exe)) { throw "Collector executable was not created." }
$hash = (Get-FileHash -Algorithm SHA256 $exe).Hash.ToLower()
$size = (Get-Item $exe).Length
Set-Content -Path (Join-Path $PSScriptRoot "dist\SentinelTraceCollector.version.txt") -Value "$Version"
Set-Content -Path (Join-Path $PSScriptRoot "dist\SentinelTraceCollector.sha256.txt") -Value "$hash"
Write-Output "SentinelTraceCollector.exe"
Write-Output "Size=$size"
Write-Output "SHA256=$hash"
