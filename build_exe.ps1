$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

Write-Host "Building AutoWifi exe via PyInstaller..."

$Venv = Join-Path $Root ".venv"
$Pip = Join-Path $Venv "Scripts\\pip.exe"
$Python = Join-Path $Venv "Scripts\\python.exe"

if (!(Test-Path $Python)) {
  Write-Host "Creating venv..."
  python -m venv .venv | Out-Host
}

Write-Host "Installing deps..."
& $Pip install -r requirements.txt | Out-Host
& $Pip install pyinstaller | Out-Host

Write-Host "Running PyInstaller..."
& $Python -m PyInstaller --noconfirm --clean AutoWifi.spec | Out-Host

Write-Host "Done. Output:"
Write-Host "  dist\\AutoWifi.exe"
