param([switch]$NoLaunch)
$ErrorActionPreference = 'Stop'
# Release zip: AIUsageDash\ sits next to this script. Source checkout: dist\AIUsageDash.
$source = @((Join-Path $PSScriptRoot 'AIUsageDash'), (Join-Path $PSScriptRoot 'dist\AIUsageDash')) |
    Where-Object { Test-Path -LiteralPath (Join-Path $_ 'AIUsageDash.exe') } | Select-Object -First 1
$appDir = Join-Path $env:LOCALAPPDATA 'Programs\AIUsageDash'
$dataDir = Join-Path $env:LOCALAPPDATA 'AIUsageDash'
if (-not $source) {
    throw 'Build the app first: .venv\Scripts\python -m PyInstaller --noconfirm AIUsageDash.spec'
}
$version = '1.0.0'
$versionFile = Join-Path $source 'version.txt'
if (Test-Path -LiteralPath $versionFile) { $version = (Get-Content -LiteralPath $versionFile -TotalCount 1).Trim() }
$running = Get-Process AIUsageDash -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq (Join-Path $appDir 'AIUsageDash.exe') }
if ($running) { throw 'Close AI Usage Dash before installing an update.' }
New-Item -ItemType Directory -Force -Path $appDir,$dataDir | Out-Null
Copy-Item -Path (Join-Path $source '*') -Destination $appDir -Recurse -Force
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'uninstall-app.ps1') -Destination $appDir -Force
# Files extracted from a downloaded zip keep the internet-zone mark, and SmartScreen
# would then stop the unsigned exe. The user chose to install it by running this script.
Get-ChildItem -LiteralPath $appDir -Recurse -File | Unblock-File
# First install imports the existing dashboard. Updates preserve account edits.
if (-not (Test-Path -LiteralPath (Join-Path $dataDir 'accounts.json'))) {
    foreach ($name in @('accounts.json','pricing.json')) {
        $existing = Join-Path $PSScriptRoot $name
        if (Test-Path -LiteralPath $existing) { Copy-Item -LiteralPath $existing -Destination $dataDir }
    }
    $existingData = Join-Path $PSScriptRoot 'data'
    if (Test-Path -LiteralPath $existingData) { Copy-Item -LiteralPath $existingData -Destination $dataDir -Recurse -Force }
}
$exe = Join-Path $appDir 'AIUsageDash.exe'
$shell = New-Object -ComObject WScript.Shell
$programs = [Environment]::GetFolderPath('Programs')
$desktop = [Environment]::GetFolderPath('Desktop')
foreach ($folder in @($programs,$desktop)) {
    $link = $shell.CreateShortcut((Join-Path $folder 'AI Usage Dash.lnk'))
    $link.TargetPath = $exe
    $link.WorkingDirectory = $appDir
    $link.IconLocation = "$exe,0"
    $link.Description = 'Claude and Codex usage dashboard'
    $link.Save()
}
$registry = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\AIUsageDash'
New-Item -Path $registry -Force | Out-Null
$properties = @{
    DisplayName='AI Usage Dash'; DisplayVersion=$version; Publisher='AI Usage Dash';
    DisplayIcon="$exe,0"; InstallLocation=$appDir;
    UninstallString="powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$appDir\uninstall-app.ps1`""
}
foreach ($entry in $properties.GetEnumerator()) {
    New-ItemProperty -Path $registry -Name $entry.Key -Value $entry.Value -PropertyType String -Force | Out-Null
}
New-ItemProperty -Path $registry -Name NoModify -Value 1 -PropertyType DWord -Force | Out-Null
New-ItemProperty -Path $registry -Name NoRepair -Value 1 -PropertyType DWord -Force | Out-Null
Write-Output "Installed: $exe"
Write-Output "Data: $dataDir"
if (-not $NoLaunch) { Start-Process -FilePath $exe }
