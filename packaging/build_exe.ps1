param(
  [switch]$OneFile,
  [switch]$SkipIcon
)
# ASCII only: Windows PowerShell 5.1 reads .ps1 with the ANSI code page.

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$py = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) {
  Write-Host '[ERROR] .venv not found, run setup.bat first.' -ForegroundColor Red
  exit 1
}

$env:PYTHONIOENCODING = 'utf-8'

& $py -c "import PyInstaller" 2>$null
if ($LASTEXITCODE -ne 0) {
  Write-Host '[build] installing PyInstaller ...'
  & $py -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple pyinstaller
  if ($LASTEXITCODE -ne 0) {
    & $py -m pip install pyinstaller
  }
  if ($LASTEXITCODE -ne 0) {
    Write-Host '[ERROR] failed to install PyInstaller.' -ForegroundColor Red
    exit 1
  }
}

if ($OneFile) {
  $env:TT_ONEFILE = '1'
  Write-Host '[build] one-file mode'
} else {
  Remove-Item Env:TT_ONEFILE -ErrorAction SilentlyContinue
  Write-Host '[build] one-folder mode (faster startup)'
}

if (-not $SkipIcon -and -not (Test-Path 'packaging\app.ico')) {
  Write-Host '[build] generating icon ...'
  & $py packaging\make_icon.py
  if ($LASTEXITCODE -ne 0) { exit 1 }
}

Write-Host '[build] running PyInstaller (several minutes) ...'
& $py -m PyInstaller --noconfirm --clean --log-level WARN packaging\TimelyTranslation.spec
if ($LASTEXITCODE -ne 0) {
  Write-Host '[ERROR] PyInstaller failed.' -ForegroundColor Red
  exit 1
}

if ($OneFile) {
  $exe = Join-Path $root 'dist\TimelyTranslation.exe'
} else {
  $exe = Join-Path $root 'dist\TimelyTranslation\TimelyTranslation.exe'
}

if (-not (Test-Path $exe)) {
  Write-Host '[ERROR] exe not found after build.' -ForegroundColor Red
  exit 1
}

$item = Get-Item $exe
$folder = Split-Path -Parent $exe
$totalMb = if ($OneFile) {
  [math]::Round($item.Length / 1MB, 1)
} else {
  $bytes = (Get-ChildItem $folder -Recurse -File | Measure-Object -Property Length -Sum).Sum
  [math]::Round($bytes / 1MB, 1)
}

Write-Host ''
Write-Host ('[OK] exe     : ' + $exe)
Write-Host ('[OK] payload : ' + $totalMb + ' MB')
Write-Host '[OK] next    : run packaging\verify_exe.ps1 to smoke-test the build'
