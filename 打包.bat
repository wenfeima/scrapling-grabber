@echo off
chcp 65001 >nul 2>nul
setlocal enabledelayedexpansion
cd /d "%~dp0"

set "PY="
call :try "%LOCALAPPDATA%\Programs\Python\Python315\python.exe"
call :try "%LOCALAPPDATA%\Programs\Python\Python314\python.exe"
call :try "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
call :try "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
call :try "%~dp0_build_env315b\Scripts\python.exe"
if defined PY goto :havepy
where python >nul 2>nul
if errorlevel 1 goto :nopy
python -c "import sys" >nul 2>nul
if errorlevel 1 goto :nopy
set "PY=python"

:havepy
%PY% -c "import PyInstaller" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] PyInstaller not installed for this Python.
    echo Run: %PY% -m pip install pyinstaller
    pause
    exit /b 1
)

rem pick the newest .spec under _specs
set "SPEC="
for /f "delims=" %%f in ('dir /b /o-d "%~dp0_specs\*.spec" 2^>nul') do (
    if not defined SPEC set "SPEC=%~dp0_specs\%%f"
)
if not defined SPEC (
    echo [ERROR] No .spec found in _specs\
    pause
    exit /b 1
)

echo Using python: %PY%
echo Using spec  : %SPEC%
echo Output      : %~dp0dist
echo.

%PY% -m PyInstaller --noconfirm --distpath "%~dp0dist" --workpath "%~dp0_build_tmp" "%SPEC%"
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" (
    echo [OK] Build finished. Check the dist folder.
) else (
    echo [FAIL] Exit code %RC%
)
pause
exit /b %RC%

:try
if defined PY goto :eof
if not exist "%~1" goto :eof
"%~1" -c "import sys" >nul 2>nul
if errorlevel 1 goto :eof
set "PY=%~1"
goto :eof

:nopy
echo [ERROR] No usable Python 3 found. Install Python 3.8+ first.
pause
exit /b 1
