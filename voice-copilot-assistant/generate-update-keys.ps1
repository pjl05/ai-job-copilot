[CmdletBinding()]
param(
    [string]$PrivateKey = $(if ($env:FACE_ASSISTANT_PRIVATE_KEY_PATH) { $env:FACE_ASSISTANT_PRIVATE_KEY_PATH } else { '.\secrets\face-assistant-update-private.pem' }),
    [string]$PublicKey = $(if ($env:FACE_ASSISTANT_PUBLIC_KEY_PATH) { $env:FACE_ASSISTANT_PUBLIC_KEY_PATH } else { '.\secrets\face-assistant-update-public.pem' })
)

$ErrorActionPreference = 'Stop'
$ProjectDir = $PSScriptRoot
$VenvDir = Join-Path $ProjectDir 'venv'
$PythonExe = Join-Path $VenvDir 'Scripts\python.exe'

Set-Location $ProjectDir
if (-not $env:FACE_ASSISTANT_SIGNING_PRIVATE_KEY_PASSWORD) {
    throw '请先设置 FACE_ASSISTANT_SIGNING_PRIVATE_KEY_PASSWORD 环境变量。'
}
if (-not (Test-Path $PythonExe -PathType Leaf)) {
    $PyLauncher = Get-Command 'py.exe' -ErrorAction SilentlyContinue
    if (-not $PyLauncher) {
        throw '未找到 Windows Python Launcher。请先安装 Python 3.11 x64。'
    }
    & $PyLauncher.Source -3.11 -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) {
        throw '无法创建 Python 3.11 虚拟环境。'
    }
}

& $PythonExe -m pip install 'cryptography>=42.0'
if ($LASTEXITCODE -ne 0) {
    throw '无法安装 cryptography。'
}
& $PythonExe scripts\release.py generate-keys `
    --private-key $PrivateKey `
    --public-key $PublicKey
if ($LASTEXITCODE -ne 0) {
    throw "密钥生成失败，退出码 $LASTEXITCODE"
}
