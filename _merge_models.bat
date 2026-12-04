@echo off
chcp 65001 >nul 2>nul
setlocal
cd /d "%~dp0"
set "PY="

call :try "%LOCALAPPDATA%\Programs\Python\Python315\python.exe"
call :try "%LOCALAPPDATA%\Programs\Python\Python314\python.exe"
call :try "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
call :try "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
call :try "%~dp0_build_env315b\Scripts\python.exe"

if defined PY goto :run
where python >nul 2>nul
if errorlevel 1 goto :nopy
python -c "import sys" >nul 2>nul
if errorlevel 1 goto :nopy
set "PY=python"

:run
echo Using python: %PY%
echo.
%PY% "%~dp0_merge_run.py"
echo.
pause
exit /b 0

:try
if defined PY goto :eof
if not exist "%~1" goto :eof
"%~1" -c "import sys" >nul 2>nul
if errorlevel 1 goto :eof
set "PY=%~1"
goto :eof

:nopy
echo.
echo [ERROR] No usable Python 3 found on this machine.
echo Install Python 3.8+ (check "Add to PATH"), then double-click this file again.
echo The bundled _build_env315b only works on the machine that created it.
echo.
pause
exit /b 1
