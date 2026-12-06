[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$PublicKey,

    [Parameter(Mandatory = $true)]
    [string]$PrivateKey,

    [string]$ManifestUrl = $(if ($env:UPDATE_MANIFEST_URL) { $env:UPDATE_MANIFEST_URL } else { 'https://oss.example.com/face-assistant/latest.json' }),
    [string]$ModelManifestUrl = $(if ($env:MODEL_MANIFEST_URL) { $env:MODEL_MANIFEST_URL } else { '' }),
    [string]$ModelVersion = 'small-1',
    [string]$InnoCompiler = ''
)

$ErrorActionPreference = 'Stop'
$ProjectDir = $PSScriptRoot
$PythonExe = Join-Path $ProjectDir 'venv\Scripts\python.exe'
$GeneratedConfig = Join-Path $ProjectDir 'generated_release_config.py'

Set-Location $ProjectDir

if (-not (Test-Path $PublicKey -PathType Leaf)) {
    throw "更新公钥不存在：$PublicKey"
}
if (-not (Test-Path $PrivateKey -PathType Leaf)) {
    throw "更新私钥不存在：$PrivateKey"
}
if (-not $env:FACE_ASSISTANT_SIGNING_PRIVATE_KEY_PASSWORD) {
    throw '请先设置 FACE_ASSISTANT_SIGNING_PRIVATE_KEY_PASSWORD 环境变量。'
}

if (-not $InnoCompiler) {
    $InnoCommand = Get-Command 'ISCC.exe' -ErrorAction SilentlyContinue
    if ($InnoCommand) {
        $InnoCompiler = $InnoCommand.Source
    } else {
        $Candidates = @(
            (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'),
            (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'),
            (Join-Path $env:ProgramFiles 'Inno Setup 6\ISCC.exe')
        )
        $InnoCompiler = $Candidates | Where-Object { $_ -and (Test-Path $_ -PathType Leaf) } | Select-Object -First 1
    }
}
if (-not $InnoCompiler -or -not (Test-Path $InnoCompiler -PathType Leaf)) {
    throw '没有找到 Inno Setup 6 的 ISCC.exe。请先安装 Inno Setup 6。'
}

try {
    & (Join-Path $ProjectDir 'build.ps1') `
        -PublicKey $PublicKey `
        -ManifestUrl $ManifestUrl `
        -ModelManifestUrl $ModelManifestUrl `
        -ModelVersion $ModelVersion
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller 构建失败，退出码 $LASTEXITCODE"
    }

    $Version = & $PythonExe -c 'from version import APP_VERSION; print(APP_VERSION)'
    if ($LASTEXITCODE -ne 0 -or -not $Version) {
        throw '无法读取 version.py 中的版本号。'
    }
    $Version = $Version.Trim()
    $NumericVersion = (($Version -split '[-+]')[0]) + '.0'

    Write-Host "正在生成 Inno Setup 安装包，版本 $Version ..."
    & $InnoCompiler `
        "/DAppVersion=$Version" `
        "/DAppNumericVersion=$NumericVersion" `
        (Join-Path $ProjectDir 'installer\FaceAssistant.iss')
    if ($LASTEXITCODE -ne 0) {
        throw "Inno Setup 构建失败，退出码 $LASTEXITCODE"
    }

    $Installer = Join-Path $ProjectDir "dist\installer\FaceAssistant_${Version}_x64-setup.exe"
    if (-not (Test-Path $Installer -PathType Leaf)) {
        throw "没有找到预期安装包：$Installer"
    }

    & $PythonExe scripts\release.py sign `
        --input $Installer `
        --private-key $PrivateKey `
        --artifact-id "app:${Version}:windows-x86_64"
    if ($LASTEXITCODE -ne 0) {
        throw "安装包签名失败，退出码 $LASTEXITCODE"
    }

    Write-Host ''
    Write-Host '============================================================' -ForegroundColor Green
    Write-Host '  正式更新安装包构建完成' -ForegroundColor Green
    Write-Host "  安装包：$Installer"
    Write-Host "  签名：$Installer.sig"
    Write-Host '  测试安装包后，再运行 publish-update.ps1。'
    Write-Host '============================================================' -ForegroundColor Green
} finally {
    Remove-Item $GeneratedConfig -Force -ErrorAction SilentlyContinue
}
