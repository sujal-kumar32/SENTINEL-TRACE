param(
    [string]$Version = "0.1.0"
)
$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
$distPath = Join-Path $PSScriptRoot "dist"
$workPath = Join-Path $PSScriptRoot "build"
$specPath = Join-Path $workPath "spec"
New-Item -ItemType Directory -Force -Path $specPath | Out-Null
Set-Location $repoRoot
py -m PyInstaller --version | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller is required. Install it with: py -m pip install pyinstaller"
}
py -m PyInstaller --noconfirm --clean --onefile --name SentinelTraceCollector `
    --paths $PSScriptRoot `
    --distpath $distPath `
    --workpath $workPath `
    --specpath $specPath `
    --hidden-import=psutil `
    --hidden-import=keyring `
    collector\main.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed to build the collector." }
$exe = Join-Path $PSScriptRoot "dist\SentinelTraceCollector.exe"
if (-not (Test-Path $exe)) { throw "Collector executable was not created." }
$hash = (Get-FileHash -Algorithm SHA256 $exe).Hash.ToLower()
$size = (Get-Item $exe).Length
Set-Content -Path (Join-Path $PSScriptRoot "dist\SentinelTraceCollector.version.txt") -Value "$Version"
Set-Content -Path (Join-Path $PSScriptRoot "dist\SentinelTraceCollector.sha256.txt") -Value "$hash"
Write-Output "SentinelTraceCollector.exe"
Write-Output "Size=$size"
Write-Output "SHA256=$hash"
