@echo off
rem ASCII only on purpose: cmd.exe parses .bat with the OEM code page,
rem so non-ASCII text would be garbled or break the parser.
setlocal
cd /d "%~dp0"

echo ============================================
echo  Timely Translation - setup
echo ============================================
echo.

set "PY=python"
where python >nul 2>nul
if errorlevel 1 (
  set "PY=py"
  where py >nul 2>nul
  if errorlevel 1 (
    echo [ERROR] Python not found.
    echo Please install Python 3.10+ and tick "Add python.exe to PATH".
    echo Download: https://www.python.org/downloads/windows/
    pause
    exit /b 1
  )
)

if not exist ".venv\Scripts\python.exe" (
  echo [1/3] Creating virtual env .venv ...
  %PY% -m venv .venv
  if errorlevel 1 (
    echo [ERROR] failed to create .venv
    pause
    exit /b 1
  )
) else (
  echo [1/3] .venv already exists, skip.
)

echo.
echo [2/3] Installing dependencies (first run downloads ~150MB) ...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo.
  echo [INFO] default index failed, retrying with Tsinghua mirror ...
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
  if errorlevel 1 (
    echo [ERROR] dependency install failed, check network/proxy.
    pause
    exit /b 1
  )
)

echo.
echo [3/3] Self check ...
".venv\Scripts\python.exe" -c "import PySide6, mss, numpy, requests; import app, app.main; print('deps and code OK', app.__version__)"
if errorlevel 1 (
  echo [ERROR] import failed, please send the error above.
  pause
  exit /b 1
)
echo.
echo ============================================
echo  Done. Double-click start.bat to launch.
echo  First launch asks you to pick a region and enter the API key.
echo ============================================
pause
