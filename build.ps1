$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

Write-Host "Installing dependencies..."
python -m pip install -r requirements.txt

Write-Host "Building exe..."
python -m PyInstaller --noconfirm --clean --onefile --noconsole `
  --name 4sAutoMonitorPC `
  --icon "assets\icon.ico" `
  --add-data "assets;assets" `
  --hidden-import pystray._win32 `
  --collect-all win11toast `
  main.py

$outDir = Join-Path (Split-Path $PSScriptRoot -Parent) "release_pc"
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
Copy-Item "dist\4sAutoMonitorPC.exe" (Join-Path $outDir "4sAutoMonitorPC-v1.0.1.exe") -Force
Write-Host "Done:"
Write-Host (Join-Path $outDir "4sAutoMonitorPC-v1.0.1.exe")
