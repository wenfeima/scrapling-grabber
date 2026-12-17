@echo off
rem Launch v2ray watchdog in its own window (close that window to stop monitoring)
start "" powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0v2ray_watchdog.ps1"
echo Watchdog started. Log: v2ray_watchdog.log in this folder.
echo Reproduce the proxy kill, then send me that .log file.
echo (The watchdog only catches the NEXT death, so start it BEFORE reproducing.)
pause
