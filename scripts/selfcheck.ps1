# One-click self check: compile + unit tests + UI smoke + window mode + exit + real e2e
# Usage: powershell -ExecutionPolicy Bypass -File scripts\selfcheck.ps1
#
# NOTE: keep this file ASCII-only. Windows PowerShell 5.1 reads .ps1 as ANSI
# unless the file has a BOM, which would break non-ASCII string literals.

$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$py = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) {
    Write-Host "Missing .venv - run setup.bat first." -ForegroundColor Red
    exit 1
}

New-Item -ItemType Directory -Force -Path (Join-Path $root 'artifacts') | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$log = Join-Path $root ("artifacts\selfcheck-$stamp.log")
$env:PYTHONIOENCODING = 'utf-8'

$steps = @(
    @{ name = '1/6 compile check'; args = @('-m', 'compileall', '-q', 'app', 'demo', 'tests', 'scripts') },
    @{ name = '2/6 unit tests'; args = @('-m', 'pytest', '-q') },
    @{ name = '3/6 ui render smoke'; args = @('scripts\smoke_ui.py') },
    @{ name = '4/6 window-follow capture'; args = @('scripts\window_mode_check.py') },
    @{ name = '5/6 app start/quit'; args = @('scripts\exit_check.py') },
    @{ name = '6/6 real capture + ocr + translate e2e'; args = @('scripts\e2e_check.py') }
)

$failed = @()
# Guard: tests must never touch the user's real config (a test once overwrote it)
$realCfg = Join-Path $env:APPDATA 'TimelyTranslation\config.json'
$cfgBefore = if (Test-Path -LiteralPath $realCfg) { (Get-FileHash -LiteralPath $realCfg -Algorithm SHA256).Hash } else { 'absent' }
foreach ($step in $steps) {
    $title = "===== " + $step.name + " ====="
    Write-Host $title -ForegroundColor Cyan
    Add-Content -Path $log -Value $title -Encoding utf8
    # Capture output instead of piping it: Tee-Object has no -Encoding and piping breaks $LASTEXITCODE
    $output = & $py @($step.args) 2>&1
    $code = $LASTEXITCODE
    foreach ($line in $output) { Write-Host ("  " + $line) }
    $output | ForEach-Object { "$_" } | Out-File -FilePath $log -Append -Encoding utf8
    if ($code -ne 0) {
        $failed += $step.name
        Write-Host ("[FAIL] " + $step.name) -ForegroundColor Red
        Add-Content -Path $log -Value ("[FAIL] " + $step.name) -Encoding utf8
    }
    else {
        Write-Host ("[OK] " + $step.name) -ForegroundColor Green
        Add-Content -Path $log -Value ("[OK] " + $step.name) -Encoding utf8
    }
}

$cfgAfter = if (Test-Path -LiteralPath $realCfg) { (Get-FileHash -LiteralPath $realCfg -Algorithm SHA256).Hash } else { 'absent' }
if ($cfgAfter -ne $cfgBefore) {
    $failed += 'real config untouched'
    Write-Host "[FAIL] user config was modified by a test step: $realCfg" -ForegroundColor Red
    Add-Content -Path $log -Value ("[FAIL] user config was modified by a test step: " + $realCfg) -Encoding utf8
}
else {
    Write-Host "[OK] user config untouched" -ForegroundColor Green
    Add-Content -Path $log -Value "[OK] user config untouched" -Encoding utf8
}

Write-Host ""
if ($failed.Count -gt 0) {
    Write-Host ("SELFCHECK FAILED: " + ($failed -join ', ')) -ForegroundColor Red
    Write-Host ("log: " + $log)
    exit 1
}
Write-Host "SELFCHECK PASSED" -ForegroundColor Green
Write-Host ("log: " + $log)
exit 0
