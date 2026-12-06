[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$PrivateKey,

    [Parameter(Mandatory = $true)]
    [string]$ModelVersion,

    [string]$ModelDir = '',
    [string]$OssDestination = $(if ($env:OSS_DESTINATION) { $env:OSS_DESTINATION } else { 'oss://your-bucket/face-assistant' }),
    [string]$PublicBaseUrl = $(if ($env:OSS_PUBLIC_BASE_URL) { $env:OSS_PUBLIC_BASE_URL } else { 'https://oss.example.com/face-assistant' }),
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$ProjectDir = $PSScriptRoot
$PythonExe = Join-Path $ProjectDir 'venv\Scripts\python.exe'
if (-not (Test-Path $PythonExe -PathType Leaf)) {
    throw '没有找到 venv。请先运行 build.ps1 安装依赖。'
}
if (-not $ModelDir) {
    $ModelDir = Join-Path $ProjectDir 'models\small'
}
if (-not (Test-Path $PrivateKey -PathType Leaf)) {
    throw "更新私钥不存在：$PrivateKey"
}
if (-not $env:FACE_ASSISTANT_SIGNING_PRIVATE_KEY_PASSWORD) {
    throw '请先设置 FACE_ASSISTANT_SIGNING_PRIVATE_KEY_PASSWORD 环境变量。'
}

$Arguments = @(
    'scripts\release.py', 'publish-model',
    '--model-dir', $ModelDir,
    '--model-version', $ModelVersion,
    '--private-key', $PrivateKey,
    '--oss-destination', $OssDestination,
    '--public-base-url', $PublicBaseUrl
)
if ($DryRun) {
    $Arguments += '--dry-run'
}

Set-Location $ProjectDir
& $PythonExe @Arguments
if ($LASTEXITCODE -ne 0) {
    throw "模型发布失败，退出码 $LASTEXITCODE"
}
