@echo off
rem ASCII only on purpose: cmd.exe parses .bat with the OEM code page,
rem so non-ASCII text would be garbled or break the parser.
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] .venv not found. Please run setup.bat first.
  echo         ^(run setup.bat by double-clicking it^)
  pause
  exit /b 1
)

if /i "%~1"=="debug" goto debug
start "" ".venv\Scripts\pythonw.exe" -m app.main
exit /b 0

:debug
echo Starting in debug mode, console stays open...
".venv\Scripts\python.exe" -X faulthandler -m app.main
echo.
echo [app exited with code %errorlevel%]
pause
