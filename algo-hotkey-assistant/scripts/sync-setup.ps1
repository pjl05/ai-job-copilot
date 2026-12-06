# Sync root setup.html and choice.html into dist/ so Tauri sees the latest versions.
# Exits with code 0 on success, non-zero on failure.
param(
    [string]$Root = "$PSScriptRoot\..",
    [string]$Src = "$PSScriptRoot\..\setup.html",
    [string]$Dst = "$PSScriptRoot\..\dist\setup.html"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $Src)) {
    Write-Error "Source not found: $Src"
    exit 1
}

$dstDir = Split-Path -Parent $Dst
if (-not (Test-Path $dstDir)) {
    New-Item -ItemType Directory -Path $dstDir -Force | Out-Null
}

Copy-Item -Path $Src -Destination $Dst -Force
Write-Host "[sync-setup] setup.html -> dist/setup.html (synced)"

$choiceSrc = Join-Path $Root "choice.html"
$choiceDst = Join-Path $Root "dist\choice.html"
if (-not (Test-Path $choiceSrc)) {
    Write-Error "Source not found: $choiceSrc"
    exit 1
}
Copy-Item -Path $choiceSrc -Destination $choiceDst -Force
Write-Host "[sync-setup] choice.html -> dist/choice.html (synced)"
exit 0
