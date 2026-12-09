# Wrap dist\AIUsageDash into the release zip: install.bat + installer scripts + app folder.
param([Parameter(Mandatory)][string]$Label, [string]$Version = '1.0.0')
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$build = Join-Path $root 'dist\AIUsageDash'
if (-not (Test-Path -LiteralPath (Join-Path $build 'AIUsageDash.exe'))) {
    throw 'Build the app first: python -m PyInstaller --noconfirm AIUsageDash.spec'
}
$name = "AIUsageDash-$Label-windows"
$stage = Join-Path $root "dist\$name"
$zip = "$stage.zip"
foreach ($old in @($stage, $zip)) {
    if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Recurse -Force }
}
New-Item -ItemType Directory -Path $stage | Out-Null
Copy-Item -LiteralPath $build -Destination $stage -Recurse
Set-Content -LiteralPath (Join-Path $stage 'AIUsageDash\version.txt') -Value $Version -Encoding ascii
foreach ($file in @('install-app.ps1', 'uninstall-app.ps1')) { Copy-Item -LiteralPath (Join-Path $root $file) -Destination $stage }
foreach ($file in @('install.bat', 'README.txt')) { Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination $stage }
# Compress-Archive on Windows PowerShell 5.1 fails on files a scanner still holds open.
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::CreateFromDirectory($stage, $zip, [IO.Compression.CompressionLevel]::Optimal, $true)
Write-Output $zip
