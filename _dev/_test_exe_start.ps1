# v4.2.15 startup smoke test (ASCII only: PS5.1 reads .ps1 as ANSI)
$ErrorActionPreference = 'Continue'
$exe = 'L:\' + [char]0x5DE5 + [char]0x4F5C + [char]0x6D41 + '\' + [char]0x5C0F + [char]0x5DE5 + [char]0x5177 + '\' + [char]0x5168 + [char]0x80FD + [char]0x7F51 + [char]0x9875 + [char]0x52A9 + [char]0x624B + '\dist\' + [char]0x5168 + [char]0x80FD + [char]0x7F51 + [char]0x9875 + [char]0x52A9 + [char]0x624B + '_GUI_v4.2.15.exe'
Write-Output ("EXE exists: " + (Test-Path $exe))
if (-not (Test-Path $exe)) { exit 1 }

$p = Start-Process -FilePath $exe -PassThru
Start-Sleep -Seconds 10

$kids = @()
try { $kids = @(Get-CimInstance Win32_Process -Filter ("ParentProcessId=" + $p.Id) | Select-Object -ExpandProperty ProcessId) } catch {}
$all = @($p.Id) + $kids
$found = 0
foreach ($procId in $all) {
    $pr = Get-Process -Id $procId -ErrorAction SilentlyContinue
    if ($pr) {
        Write-Output ("  pid=" + $procId + " title=" + $pr.MainWindowTitle)
        if ($pr.MainWindowTitle -like '*v4.2.15*') { $found = 1 }
    }
}
if ($found -eq 1) { Write-Output 'RESULT: OK title has v4.2.15' } else { Write-Output 'RESULT: FAIL no v4.2.15 title' }

foreach ($procId in $all) {
    $pr = Get-Process -Id $procId -ErrorAction SilentlyContinue
    if ($pr -and $pr.ProcessName -like '*v4.2.15*') {
        Stop-Process -Id $procId -Force -Confirm:$false -ErrorAction SilentlyContinue
    }
}
Write-Output 'CLEANED: killed only the pids started by this test'
