$arr = [byte[]](0,1)
Write-Host "Length: $($arr.Length)"
for ($i = 0; $i -lt $arr.Length; $i++) {
    Write-Host "  [$i] = $($arr[$i]) (0x$($arr[$i].ToString('X2')))"
}