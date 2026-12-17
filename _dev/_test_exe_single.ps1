# v4.2.15 single-instance smoke test (ASCII only)
$ErrorActionPreference = 'Continue'
$exe = 'L:\' + [char]0x5DE5 + [char]0x4F5C + [char]0x6D41 + '\' + [char]0x5C0F + [char]0x5DE5 + [char]0x5177 + '\' + [char]0x5168 + [char]0x80FD + [char]0x7F51 + [char]0x9875 + [char]0x52A9 + [char]0x624B + '\dist\' + [char]0x5168 + [char]0x80FD + [char]0x7F51 + [char]0x9875 + [char]0x52A9 + [char]0x624B + '_GUI_v4.2.15.exe'
if (-not (Test-Path $exe)) { Write-Output 'EXE missing'; exit 1 }

$p1 = Start-Process -FilePath $exe -PassThru
Start-Sleep -Seconds 9
$p2 = Start-Process -FilePath $exe -PassThru
Start-Sleep -Seconds 9

$alive1 = @(Get-Process -Id $p1.Id -ErrorAction SilentlyContinue).Count
$alive2 = @(Get-Process -Id $p2.Id -ErrorAction SilentlyContinue).Count
$wins = @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowTitle -like '*v4.2.15*' })
Write-Output ("instance1 alive=" + $alive1 + "  instance2 alive=" + $alive2 + "  windows=" + $wins.Count)
if ($alive1 -eq 1 -and $alive2 -eq 0 -and $wins.Count -eq 1) {
    Write-Output 'RESULT: OK second instance exited, only one window'
} else {
    Write-Output 'RESULT: FAIL single-instance not enforced'
}

$killed = 0
foreach ($pr in (Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessName -like '*v4.2.15*' })) {
    Stop-Process -Id $pr.Id -Force -Confirm:$false -ErrorAction SilentlyContinue
    $killed++
}
Write-Output ("CLEANED: killed " + $killed + " v4.2.15 process(es) started by this test")
