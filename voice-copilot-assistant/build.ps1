[CmdletBinding()]
param(
    [string]$PublicKey = '',
    [string]$ManifestUrl = $(if ($env:UPDATE_MANIFEST_URL) { $env:UPDATE_MANIFEST_URL } else { 'https://oss.example.com/face-assistant/latest.json' }),
    [string]$ModelManifestUrl = $(if ($env:MODEL_MANIFEST_URL) { $env:MODEL_MANIFEST_URL } else { '' }),
    [string]$ModelVersion = 'small-1'
)

$ErrorActionPreference = 'Stop'
$ProjectDir = $PSScriptRoot
$VenvDir = Join-Path $ProjectDir 'venv'
$PythonExe = Join-Path $VenvDir 'Scripts\python.exe'
$RequirementsFile = Join-Path $ProjectDir 'requirements.txt'
$SpecFile = Join-Path $ProjectDir 'VoiceAssistant.spec'
$LicenseFile = Join-Path $ProjectDir 'licensing.py'

Set-Location $ProjectDir

function Invoke-ProjectPython {
    param([string[]]$PythonArgs)

    & $script:PythonExe @PythonArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Python 命令执行失败（退出码 $LASTEXITCODE）：$($PythonArgs -join ' ')"
    }
}

Write-Host ''
Write-Host '============================================================'
Write-Host '  face-assistant PowerShell 打包工具'
Write-Host '============================================================'
Write-Host ''

Write-Host '[1/4] 检查 Python 虚拟环境...'
if (-not (Test-Path $PythonExe -PathType Leaf)) {
    $PyLauncher = Get-Command 'py.exe' -ErrorAction SilentlyContinue
    if (-not $PyLauncher) {
        throw '未找到 Windows Python Launcher。请先安装 Python 3.11 x64，并勾选 py launcher。'
    }

    Write-Host '      未找到 venv，正在使用 Python 3.11 创建...'
    $PyLauncherPath = $PyLauncher.Source
    & $PyLauncherPath -3.11 -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) {
        throw '无法创建 Python 3.11 虚拟环境。请确认已安装 Python 3.11 x64。'
    }
}

$PythonVersion = & $PythonExe --version 2>&1
if ($LASTEXITCODE -ne 0) {
    throw 'venv\Scripts\python.exe 无法运行，请删除 venv 后重新执行本脚本。'
}
Write-Host "      $PythonVersion"

Write-Host '[2/4] 检查发布配置...'
if ((Test-Path $LicenseFile) -and
    (Select-String -Path $LicenseFile -SimpleMatch "DEFAULT_SERVER_URL = 'https://license.example.com'" -Quiet)) {
    Write-Warning '许可证服务器仍是 https://license.example.com。测试包可以生成，但正式分发前必须替换。'
}

Write-Host '[3/4] 安装或更新打包依赖...'
Invoke-ProjectPython @('-m', 'pip', 'install', '--upgrade', 'pip')
Invoke-ProjectPython @('-m', 'pip', 'install', '-r', $RequirementsFile)
if ($PublicKey) {
    $PrepareBuildArgs = @(
        'scripts\release.py', 'prepare-build',
        '--public-key', $PublicKey,
        '--manifest-url', $ManifestUrl,
        '--model-version', $ModelVersion
    )
    if ($ModelManifestUrl) {
        $PrepareBuildArgs += @('--model-manifest-url', $ModelManifestUrl)
    }
    Invoke-ProjectPython $PrepareBuildArgs
} else {
    Remove-Item (Join-Path $ProjectDir 'generated_release_config.py') -Force -ErrorAction SilentlyContinue
}
Invoke-ProjectPython @('scripts\release.py', 'write-version-info')

Write-Host '[4/4] 开始 PyInstaller 打包（约 3-8 分钟）...'
Invoke-ProjectPython @(
    '-m', 'PyInstaller',
    '--noconfirm',
    '--clean',
    $SpecFile
)

$OutputDir = Join-Path $ProjectDir 'dist\face-assistant'
$OutputExe = Join-Path $OutputDir 'face-assistant.exe'
if (-not (Test-Path $OutputExe -PathType Leaf)) {
    throw 'PyInstaller 已结束，但没有找到预期的 face-assistant.exe。请检查上方输出。'
}

Write-Host ''
Write-Host '============================================================' -ForegroundColor Green
Write-Host '  打包完成' -ForegroundColor Green
Write-Host "  产物目录：$OutputDir"
Write-Host "  启动程序：$OutputExe"
Write-Host '  注意：正式发布请继续运行 build-update.ps1 生成并签名安装器。'
Write-Host '============================================================' -ForegroundColor Green
Write-Host ''
