@echo off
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
set "PY=python"
python -c "import sys" >nul 2>nul
if errorlevel 1 goto :nopy

:run
echo 使用解释器: %PY%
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
echo [错误] 没找到可用的 Python 3。
echo 这台机器上请先装 Python 3.8+（勾选 Add to PATH），再双击本文件。
echo 随包的 _build_env315b 只能在创建它的那台机器上用，换了电脑就失效。
echo.
pause
exit /b 1
