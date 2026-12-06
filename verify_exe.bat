@echo off
rem ASCII only: cmd.exe parses .bat with the OEM code page.
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] .venv not found, run setup.bat first.
  pause
  exit /b 1
)

".venv\Scripts\python.exe" packaging\verify_exe.py %*
set "CODE=%errorlevel%"
echo.
if "%CODE%"=="0" (
  echo Verify finished, see artifacts\exe_result.json
) else (
  echo Verify FAILED, see artifacts\exe_result.json and the output above.
)
pause
exit /b %CODE%
