# v2ray_watchdog.ps1
# Forensics: who killed the proxy (v2rayN / v2ray)?
#   - Watches every taskkill.exe spawn: logs its PID, parent process name + PID
#     (directly reveals whether THIS tool launched it)
#   - Watches v2rayN.exe / v2ray.exe exit events with a process snapshot
# Log: v2ray_watchdog.log in the same folder. Ctrl+C to stop.

$env:V2RAY_WATCHDOG_LOG = Join-Path $PSScriptRoot 'v2ray_watchdog.log'

function Write-Log($msg) {
    $ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss.fff'
    Add-Content -Path $env:V2RAY_WATCHDOG_LOG -Value ($ts + ' ' + $msg)
}

function Handle-TaskKill($ev) {
    $e = $ev.SourceEventArgs.NewEvent
    if ($e.ProcessName -ne 'taskkill.exe') { return }
    $ppid = $e.ParentProcessId
    $pp = Get-CimInstance Win32_Process -Filter "ProcessId=$ppid" -ErrorAction SilentlyContinue
    $ppname = if ($pp) { $pp.Name } else { '(parent exited)' }
    $cl = ''
    try { $cl = (Get-CimInstance Win32_Process -Filter "ProcessId=$($e.ProcessId)" -ErrorAction SilentlyContinue).CommandLine } catch { }
    Write-Log ('[TASKKILL] selfpid=' + $e.ProcessId + ' parentpid=' + $ppid + ' parent=' + $ppname + ' cmd=' + $cl)
}

function Handle-V2rayStop($ev) {
    $e = $ev.SourceEventArgs.NewEvent
    $name = $e.ProcessName
    if ($name -notmatch 'v2rayN\.exe|v2ray\.exe') { return }
    Write-Log ('[V2RAY_STOP] name=' + $name + ' pid=' + $e.ProcessId + ' ---- snapshot at death ----')
    $tools = Get-CimInstance Win32_Process -Filter "Name LIKE '%GUI_v%' OR Name LIKE '%scrapling_grabber_gui%' OR CommandLine LIKE '%scrapling_grabber_gui%'"
    if ($tools) {
        foreach ($t in $tools) { Write-Log ('    [TOOL_RUNNING] pid=' + $t.ProcessId + ' name=' + $t.Name + ' ppid=' + $t.ParentProcessId) }
    } else {
        Write-Log '    [TOOL_RUNNING] none (this tool was NOT running at death time)'
    }
    $rel = Get-CimInstance Win32_Process -Filter "Name LIKE '%v2ray%' OR Name LIKE '%clash%' OR Name LIKE '%chrome%' OR Name LIKE '%msedge%' OR Name LIKE '%ffmpeg%' OR Name LIKE '%llama%'"
    foreach ($r in $rel) { Write-Log ('    [REL_PROC] pid=' + $r.ProcessId + ' name=' + $r.Name) }
    Write-Log '---- snapshot end ----'
}

Get-EventSubscriber -ErrorAction SilentlyContinue | Unregister-Event -ErrorAction SilentlyContinue
Write-Log ('=== Watchdog started (PID ' + $pid + ') ===')

Register-CimIndicationEvent -ClassName Win32_ProcessStartTrace -SourceIdentifier WG_TaskKill -Action { Handle-TaskKill $event }
Register-CimIndicationEvent -ClassName Win32_ProcessStopTrace -SourceIdentifier WG_V2rayStop -Action { Handle-V2rayStop $event }

Write-Log 'Monitoring ready. Reproduce (open/close tool or download); the log records the scene the moment the proxy dies.'
while ($true) { Start-Sleep -Seconds 3 }
