param(
    [string]$IcoPath = "$PSScriptRoot\..\src-tauri\icons\icon.ico",
    [string]$PngPath = "$PSScriptRoot\..\src-tauri\icons\icon.png"
)

Add-Type -AssemblyName System.Drawing

Write-Host "--- icon.ico ---"
$ico = New-Object System.Drawing.Icon $IcoPath
Write-Host ("Icon handle: " + $ico.Handle)
Write-Host ("Icon size:   " + $ico.Size.Width + "x" + $ico.Size.Height)
$ico.Dispose()

Write-Host "--- icon.png ---"
$png = [System.Drawing.Image]::FromFile($PngPath)
Write-Host ("PNG size:    " + $png.Width + "x" + $png.Height)
Write-Host ("PNG format:  " + $png.PixelFormat)
$png.Dispose()

Write-Host "Done."
