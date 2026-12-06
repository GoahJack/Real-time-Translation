@echo off
rem ASCII only: cmd.exe parses .bat with the OEM code page.
setlocal
cd /d "%~dp0"

if /i "%~1"=="onefile" (
  powershell -NoProfile -ExecutionPolicy Bypass -File packaging\build_exe.ps1 -OneFile
) else (
  powershell -NoProfile -ExecutionPolicy Bypass -File packaging\build_exe.ps1
)

echo.
pause
