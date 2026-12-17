# EXE 冒烟测试：检查窗口标题是否包含 v4.2.15
$exe = 'L:\工作流\小工具\全能网页助手\_specs\old_exe\全能网页助手_GUI_v4.2.15.exe'
Write-Host "Starting: $exe"

$proc = Start-Process $exe -ArgumentList "--help"
Start-Sleep -Seconds 3

$pid = $proc.Id

# 使用 Win32_Process 获取窗口标题
$wmi = Get-CimInstance Win32_Process -Filter "ProcessId = $pid"
$title = $wmi.Caption
Write-Host "Title: $title"

if ($title -like "*v4.2.15*") {
    Write-Host "RESULT: PASS"
    $proc.Kill()
    exit 0
} else {
    Write-Host "RESULT: FAIL no v4.2.15 title"
    $proc.Kill()
    exit 1
}
