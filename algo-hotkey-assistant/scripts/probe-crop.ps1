param(
    [string]$Source = "$PSScriptRoot\..\src-tauri\icons\icon.png"
)

Add-Type -AssemblyName System.Drawing

$bmp = [System.Drawing.Image]::FromFile($Source)
$w = $bmp.Width
$h = $bmp.Height
Write-Host "Source: $Source (${w}x${h})"

# Probe: 计算一行(中间高度 y=1023)的最暗像素 X 范围
$conv = New-Object System.Drawing.Bitmap $w, $h, ([System.Drawing.Imaging.PixelFormat]::Format24bppRgb)
$g = [System.Drawing.Graphics]::FromImage($conv)
$g.DrawImage($bmp, 0, 0)
$g.Dispose()

$rect = New-Object System.Drawing.Rectangle 0, 0, $w, $h
$bd = $conv.LockBits($rect, [System.Drawing.Imaging.ImageLockMode]::ReadOnly, $conv.PixelFormat)
$stride = $bd.Stride

# 在 y=1023 行扫描,亮度低于 230 的算"有内容"
$rowY = 1023
$leftDark = -1
$rightDark = -1
for ($x = 0; $x -lt $w; $x++) {
    $off = $rowY * $stride + $x * 3
    $b = [System.Runtime.InteropServices.Marshal]::ReadByte([IntPtr]$bd.Scan0, $off)
    $gV = [System.Runtime.InteropServices.Marshal]::ReadByte([IntPtr]$bd.Scan0, $off + 1)
    $r = [System.Runtime.InteropServices.Marshal]::ReadByte([IntPtr]$bd.Scan0, $off + 2)
    $lum = [int](0.299 * $r + 0.587 * $gV + 0.114 * $b)
    if ($lum -lt 230) {
        if ($leftDark -eq -1) { $leftDark = $x }
        $rightDark = $x
    }
}
Write-Host "y=$rowY dark pixels: x=$leftDark to x=$rightDark (width=$($rightDark - $leftDark + 1))"

# 同理扫描中间列 x=1024
$colX = 1024
$topDark = -1
$botDark = -1
for ($y = 0; $y -lt $h; $y++) {
    $off = $y * $stride + $colX * 3
    $b = [System.Runtime.InteropServices.Marshal]::ReadByte([IntPtr]$bd.Scan0, $off)
    $gV = [System.Runtime.InteropServices.Marshal]::ReadByte([IntPtr]$bd.Scan0, $off + 1)
    $r = [System.Runtime.InteropServices.Marshal]::ReadByte([IntPtr]$bd.Scan0, $off + 2)
    $lum = [int](0.299 * $r + 0.587 * $gV + 0.114 * $b)
    if ($lum -lt 230) {
        if ($topDark -eq -1) { $topDark = $y }
        $botDark = $y
    }
}
Write-Host "x=$colX dark pixels: y=$topDark to y=$botDark (height=$($botDark - $topDark + 1))"

# 同时: 取所有非白像素
# 在 y=1023 列扫描,所有"非白"像素(包含键帽阴影边缘)
$leftAny = -1
$rightAny = -1
for ($x = 0; $x -lt $w; $x++) {
    $off = $rowY * $stride + $x * 3
    $b = [System.Runtime.InteropServices.Marshal]::ReadByte([IntPtr]$bd.Scan0, $off)
    $gV = [System.Runtime.InteropServices.Marshal]::ReadByte([IntPtr]$bd.Scan0, $off + 1)
    $r = [System.Runtime.InteropServices.Marshal]::ReadByte([IntPtr]$bd.Scan0, $off + 2)
    $lum = [int](0.299 * $r + 0.587 * $gV + 0.114 * $b)
    if ($lum -lt 250) {
        if ($leftAny -eq -1) { $leftAny = $x }
        $rightAny = $x
    }
}
Write-Host "y=$rowY any-non-white: x=$leftAny to x=$rightAny (width=$($rightAny - $leftAny + 1))"

$conv.UnlockBits($bd)
$conv.Dispose()
$bmp.Dispose()
