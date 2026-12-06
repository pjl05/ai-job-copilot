[CmdletBinding()]
param(
    [string]$Notes = '修复问题并改进使用体验。',
    [string]$OssDestination = $(if ($env:OSS_DESTINATION) { $env:OSS_DESTINATION } else { 'oss://your-bucket/face-assistant' }),
    [string]$PublicBaseUrl = $(if ($env:OSS_PUBLIC_BASE_URL) { $env:OSS_PUBLIC_BASE_URL } else { 'https://oss.example.com/face-assistant' }),
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$ProjectDir = $PSScriptRoot
$PythonExe = Join-Path $ProjectDir 'venv\Scripts\python.exe'
if (-not (Test-Path $PythonExe -PathType Leaf)) {
    throw '没有找到 venv。请先运行 build-update.ps1。'
}

$Arguments = @(
    'scripts\release.py', 'publish',
    '--notes', $Notes,
    '--oss-destination', $OssDestination,
    '--public-base-url', $PublicBaseUrl
)
if ($DryRun) {
    $Arguments += '--dry-run'
}

Set-Location $ProjectDir
& $PythonExe @Arguments
if ($LASTEXITCODE -ne 0) {
    throw "发布失败，退出码 $LASTEXITCODE"
}
