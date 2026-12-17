$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

Write-Host "Installing dependencies..."
python -m pip install -r requirements.txt

Write-Host "Building app.pyz..."
python build_app.py
$version = (python -c "from version import APP_VERSION; print(APP_VERSION)").Trim()
$launcherVersion = (python -c "from launcher_version import LAUNCHER_VERSION; print(LAUNCHER_VERSION)").Trim()

Write-Host "Building launcher..."
python -m PyInstaller --noconfirm --clean --onefile --noconsole `
  --name 4sAutoMonitorPC `
  --icon "assets\icon.ico" `
  --hidden-import pystray._win32 `
  --collect-all pystray `
  --collect-all win11toast `
  --collect-all PIL `
  --collect-all cryptography `
  --hidden-import tkwebview2.tkwebview2 `
  --hidden-import webview.platforms.edgechromium `
  --hidden-import webview.platforms.winforms `
  --hidden-import clr `
  --hidden-import truststore `
  --collect-all webview `
  --collect-all tkwebview2 `
  --collect-all pythonnet `
  --collect-all clr_loader `
  launcher.py

$releaseRoot = Join-Path (Split-Path $PSScriptRoot -Parent) "release_pc"
$stage = Join-Path $releaseRoot "4sAutoMonitorPC-$version"
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Force -Path (Join-Path $stage "app") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $stage "assets") | Out-Null

Copy-Item "dist\4sAutoMonitorPC.exe" (Join-Path $stage "4sAutoMonitorPC.exe") -Force
Copy-Item "build\app.pyz" (Join-Path $stage "app\app.pyz") -Force
Copy-Item "assets\icon.ico" (Join-Path $stage "assets\icon.ico") -Force
Copy-Item "assets\icon.png" (Join-Path $stage "assets\icon.png") -Force
Copy-Item "README.md" (Join-Path $stage "使用说明.md") -Force

$updateDir = Join-Path $releaseRoot "updates"
New-Item -ItemType Directory -Force -Path $updateDir | Out-Null
$appAsset = "app-$version.pyz"
Copy-Item "build\app.pyz" (Join-Path $updateDir $appAsset) -Force
$appHash = (Get-FileHash "build\app.pyz" -Algorithm SHA256).Hash.ToLower()
$launcherHash = (Get-FileHash "dist\4sAutoMonitorPC.exe" -Algorithm SHA256).Hash.ToLower()

$manifest = @{
    version = $version
    min_launcher = [int]$launcherVersion
    app_asset = $appAsset
    app_sha256 = $appHash
    launcher_asset = "4sAutoMonitorPC.exe"
    launcher_sha256 = $launcherHash
} | ConvertTo-Json
$manifestPath = Join-Path $updateDir "manifest.json"
[System.IO.File]::WriteAllText($manifestPath, $manifest, (New-Object System.Text.UTF8Encoding($false)))

$zip = Join-Path $releaseRoot "4sAutoMonitorPC-$version.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path "$stage\*" -DestinationPath $zip -Force

Write-Host "Done:"
Write-Host $stage
Write-Host $zip
Write-Host (Join-Path $updateDir $appAsset)
Write-Host (Join-Path $updateDir "manifest.json")
