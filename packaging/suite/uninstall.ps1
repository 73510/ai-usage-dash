$ErrorActionPreference = 'Stop'
$env:PSModulePath = Join-Path $PSHOME 'Modules'
. (Join-Path $PSScriptRoot 'install-core.ps1')
$HomeDir = Join-Path $env:LOCALAPPDATA 'Programs\AIUsageDash'
$Expected = [IO.Path]::GetFullPath((Join-Path $HomeDir 'versions')).TrimEnd('\') + '\'
if (-not [IO.Path]::GetFullPath($PSScriptRoot).StartsWith($Expected, [StringComparison]::OrdinalIgnoreCase)) { throw 'Run the installed uninstaller.' }
$Lock = [IO.File]::Open(($HomeDir + '.install.lock'), [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
try {
$Active = Get-SuitePrevious $HomeDir
Invoke-SuitePython $Active.directory '--uninstall-router'
$Shell = New-Object -ComObject WScript.Shell
foreach ($Folder in @([Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('Desktop'))) {
    $Path = Join-Path $Folder 'AI Usage Dash.lnk'
    if ((Test-Path -LiteralPath $Path) -and $Shell.CreateShortcut($Path).TargetPath.StartsWith(($HomeDir + '\'), [StringComparison]::OrdinalIgnoreCase)) { Remove-Item -LiteralPath $Path }
}
Remove-Item -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\AIUsageDash' -Recurse -Force -ErrorAction SilentlyContinue
# User data, CLI logins and conversation histories live outside the program folder.
Remove-Item -LiteralPath $HomeDir -Recurse -Force
Write-Output 'Removed. Accounts, settings, history and backups were preserved.'
} finally { $Lock.Dispose() }
