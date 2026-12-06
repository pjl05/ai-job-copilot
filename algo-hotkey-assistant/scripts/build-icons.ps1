# Generates app-icon.png + icon.ico for the Tauri app.
#  - app-icon.png : 1024x1024 PNG (source image)
#  - icon.ico     : Multi-size ICO with BMP-DIB entries (16,24,32,48,64,128,256)
#                   Using classic BMP-in-ICO format for maximum compatibility
#                   with Tauri's `ico` crate and Windows shell.
#
# Design (system-tray friendly):
#   - All glyphs centered around (50%, 58%) so the bottom portion of the canvas
#     is the primary visual mass — Windows tray can render only the lower half
#     of an icon at 16x16 (100% DPI), and only a smaller band at higher DPI.
#   - "C" is a thick open ring occupying the canvas from ~12% to ~100% height,
#     with the opening at the right side so the cross (+) sits inside the gap.
#   - "+" overlaps the C's opening in the right side, around vertical center.
#   - Inverted palette: white background + black foreground for clear contrast
#     in both light and dark Windows tray themes.

param(
    [string]$IconsDir = "$PSScriptRoot\..\src-tauri\icons",
    [string]$AppIconPng = "$PSScriptRoot\..\app-icon.png"
)

Add-Type -AssemblyName System.Drawing
$ErrorActionPreference = "Stop"

function New-LogoBitmap {
    param([int]$Size)

    $bmp = New-Object System.Drawing.Bitmap $Size, $Size
    $bmp.SetResolution(72, 72)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $g.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
    # White background (fully opaque) — gives the icon a strong, readable
    # "card" appearance on any tray theme.
    $bgColor = [System.Drawing.Color]::FromArgb(255, 255, 255, 255)
    $bg = New-Object System.Drawing.SolidBrush $bgColor
    $g.FillRectangle($bg, 0, 0, $Size, $Size)

    # --- C: thick open ring, centered around (40%, 56%) ---
    # Layout so the ring spans ~12% to ~100% of canvas height (visible bottom mass)
    # and the opening is on the RIGHT side (so the cross fits in the gap).
    $cx = [int]($Size * 0.42)
    $cy = [int]($Size * 0.58)
    $outerR = [int]($Size * 0.46)
    $innerR = [int]($Size * 0.30)

    # Opening on the right: start angle -90 (top), sweep 270, leaves 90° gap on right
    $startAngle = -90
    $sweepAngle = 270

    $cPath = New-Object System.Drawing.Drawing2D.GraphicsPath
    $cPath.AddArc(
        (New-Object System.Drawing.RectangleF ($cx - $outerR), ($cy - $outerR), (2 * $outerR), (2 * $outerR)),
        $startAngle, $sweepAngle
    )
    $cPath.AddArc(
        (New-Object System.Drawing.RectangleF ($cx - $innerR), ($cy - $innerR), (2 * $innerR), (2 * $innerR)),
        ($startAngle + $sweepAngle), (-$sweepAngle)
    )
    $cPath.CloseFigure()

    # Foreground: black for maximum contrast against the white background.
    $fgBrush = New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(255, 0, 0, 0))
    $g.FillPath($fgBrush, $cPath)

    # --- + : cross in the right opening of the C ---
    # Place at the right edge of the C ring, vertically centered on C
    $plusCx = [int]($Size * 0.78)
    $plusCy = [int]($Size * 0.58)
    $plusArm = [int]($Size * 0.13)
    $plusThick = [int]($Size * 0.10)

    $plusPath = New-Object System.Drawing.Drawing2D.GraphicsPath
    $hRect = New-Object System.Drawing.RectangleF `
        ($plusCx - $plusArm), ($plusCy - ($plusThick / 2.0)), `
        (2 * $plusArm), $plusThick
    $plusPath.AddRectangle($hRect)
    $vRect = New-Object System.Drawing.RectangleF `
        ($plusCx - ($plusThick / 2.0)), ($plusCy - $plusArm), `
        $plusThick, (2 * $plusArm)
    $plusPath.AddRectangle($vRect)
    $plusPath.FillMode = [System.Drawing.Drawing2D.FillMode]::Winding
    $g.FillPath($fgBrush, $plusPath)

    $g.Dispose()
    $bg.Dispose()
    $fgBrush.Dispose()
    return $bmp
}

# --- 1. Save 1024x1024 PNG source ---
$big = New-LogoBitmap -Size 1024
$big.Save($AppIconPng, [System.Drawing.Imaging.ImageFormat]::Png)
$big.Dispose()
Write-Host "Generated $AppIconPng (1024x1024)"

# --- 2. Save icon.png (1024x1024) into icons dir ---
$iconPng = Join-Path $IconsDir "icon.png"
Copy-Item -Path $AppIconPng -Destination $iconPng -Force
Write-Host "Copied to $iconPng"

# --- 3. Generate BMP-in-ICO ---
$icoSizes = @(16, 24, 32, 48, 64, 128, 256)
$icoPath = Join-Path $IconsDir "icon.ico"

# For each size, encode bitmap as DIB (BITMAPINFOHEADER + BGRA pixels + AND mask).
# Tauri / ico crate reads these as classic BMP entries.
$icoEntries = @()
foreach ($s in $icoSizes) {
    $bmp = New-LogoBitmap -Size $s

    # Convert to 32bpp ARGB so we can read raw pixel data
    $argb = New-Object System.Drawing.Bitmap $s, $s, ([System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $rg = [System.Drawing.Graphics]::FromImage($argb)
    $rg.DrawImage($bmp, 0, 0, $s, $s)
    $rg.Dispose()
    $bmp.Dispose()

    # Read BGRA pixels (top-down)
    $rect = New-Object System.Drawing.Rectangle 0, 0, $s, $s
    $bmpData = $argb.LockBits($rect, [System.Drawing.Imaging.ImageLockMode]::ReadOnly, $argb.PixelFormat)
    $pixelBytes = [System.Math]::Abs($bmpData.Stride) * $s
    $rawPixels = New-Object byte[] $pixelBytes
    [System.Runtime.InteropServices.Marshal]::Copy($bmpData.Scan0, $rawPixels, 0, $pixelBytes)
    $argb.UnlockBits($bmpData)
    $argb.Dispose()

    # Swap R and B channels to go from GDI BGR -> BMP BGRA
    # In .NET Format32bppArgb is actually stored as BGRA in memory
    # so we can use rawPixels as-is, just need to ensure we mask out the
    # bottom row stride padding and produce XOR rows in BOTTOM-UP order

    # XOR mask: bottom-up rows of BGRA. Width padded to 4-byte boundary = $s (already 32-bit).
    # Use $s bytes per row in memory (already 32-bit aligned since 32bpp * $s = multiple of 4 when $s is even).
    $xorRowBytes = $s * 4   # 32bpp = 4 bytes per pixel, no padding needed
    $xorMask = New-Object byte[] ($xorRowBytes * $s)

    # AND mask: 1 bit per pixel, rows padded to 4-byte boundary. For 32bpp icons, AND mask is typically
    # all zeros (meaning use the alpha channel from XOR). We still emit zeros for compatibility.
    $andRowBytes = [int][Math]::Ceiling($s / 32.0) * 4   # 1bpp padded to 4-byte boundary
    $andMask = New-Object byte[] ($andRowBytes * $s)     # all zeros

    # Copy rows in REVERSE (bottom-up) order
    for ($y = 0; $y -lt $s; $y++) {
        $srcStart = $y * $xorRowBytes
        $dstStart = ($s - 1 - $y) * $xorRowBytes
        [Array]::Copy($rawPixels, $srcStart, $xorMask, $dstStart, $xorRowBytes)
    }

    # Build DIB header (BITMAPINFOHEADER)
    # For 32bpp ARGB icons, the alpha channel lives in the XOR mask; the AND
    # mask is typically omitted (biHeight = biWidth, not 2*biWidth). This is
    # what `ico` crate / Windows Shell resource loader both support.
    $dib = New-Object System.IO.MemoryStream
    $dbw = New-Object System.IO.BinaryWriter $dib
    # BITMAPINFOHEADER (40 bytes)
    $dbw.Write([uint32]40)                   # biSize
    $dbw.Write([int32]$s)                    # biWidth
    $dbw.Write([int32]$s)                    # biHeight (XOR only; alpha in 32-bit pixels)
    $dbw.Write([uint16]1)                    # biPlanes
    $dbw.Write([uint16]32)                   # biBitCount
    $dbw.Write([uint32]0)                    # biCompression (BI_RGB)
    $dbw.Write([uint32]$xorMask.Length)      # biSizeImage
    $dbw.Write([int32]0)                     # biXPelsPerMeter
    $dbw.Write([int32]0)                     # biYPelsPerMeter
    $dbw.Write([uint32]0)                    # biClrUsed
    $dbw.Write([uint32]0)                    # biClrImportant
    $dbw.Write($xorMask)
    # No AND mask for 32bpp
    $dbw.Flush()
    $dibBytes = $dib.ToArray()
    $dib.Dispose()
    $dbw.Dispose()

    $icoEntries += [pscustomobject]@{
        Size   = $s
        Width  = [byte]($s -band 0xFF)
        Height = [byte]($s -band 0xFF)
        Bytes  = $dibBytes
    }
}

# Write ICO container — assemble in memory first to avoid FileStream seek/buffer issues.
# Use a raw byte array directly (no BinaryWriter) so PowerShell type coercion
# can't trip up multi-byte writes like uint32. Little-endian byte order is
# written explicitly (least significant byte first).
$icoBytes = New-Object System.Collections.Generic.List[byte]

# Helper: write a u16 in little-endian byte order
function Write-LE-U16([System.Collections.Generic.List[byte]] $List, [uint16] $Value) {
    $List.Add([byte]($Value -band 0xFF))
    $List.Add([byte](($Value -shr 8) -band 0xFF))
}

# Helper: write a u32 in little-endian byte order
function Write-LE-U32([System.Collections.Generic.List[byte]] $List, [uint32] $Value) {
    $List.Add([byte]($Value -band 0xFF))
    $List.Add([byte](($Value -shr 8) -band 0xFF))
    $List.Add([byte](($Value -shr 16) -band 0xFF))
    $List.Add([byte](($Value -shr 24) -band 0xFF))
}

# Header (6 bytes)
Write-LE-U16 $icoBytes 0            # Reserved
Write-LE-U16 $icoBytes 1            # Type: 1 = icon
Write-LE-U16 $icoBytes ([uint16]$icoEntries.Count)

# Compute offsets: 6-byte header + 16-byte per entry
$headerSize = 6 + 16 * $icoEntries.Count
$runningOffset = $headerSize

# Write entries (header portion only; data appended after all entries)
foreach ($e in $icoEntries) {
    $icoBytes.Add([byte]$e.Width)   # width (0 means 256)
    $icoBytes.Add([byte]$e.Height)
    $icoBytes.Add([byte]0)          # color palette count
    $icoBytes.Add([byte]0)          # reserved
    Write-LE-U16 $icoBytes 1        # color planes
    Write-LE-U16 $icoBytes 32       # bits per pixel
    Write-LE-U32 $icoBytes ([uint32]$e.Bytes.Length)
    Write-LE-U32 $icoBytes ([uint32]$runningOffset)
    $runningOffset += $e.Bytes.Length
}

# Append all image data in order
foreach ($e in $icoEntries) {
    $icoBytes.AddRange($e.Bytes)
}

[System.IO.File]::WriteAllBytes($icoPath, $icoBytes.ToArray())

Write-Host "Generated $icoPath ($($icoEntries.Count) sizes: $($icoSizes -join ', '))"
Write-Host "Done."