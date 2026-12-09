$ErrorActionPreference = 'Stop'
$expected = [IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA 'Programs\AIUsageDash')).TrimEnd('\')
$actual = [IO.Path]::GetFullPath($PSScriptRoot).TrimEnd('\')
if ($actual -ne $expected) { throw 'This uninstaller only runs from the installed AIUsageDash folder.' }
$exe = Join-Path $actual 'AIUsageDash.exe'
Get-Process AIUsageDash -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe } | Stop-Process
$shell = New-Object -ComObject WScript.Shell
foreach ($folder in @([Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('Desktop'))) {
    $shortcut = Join-Path $folder 'AI Usage Dash.lnk'
    if ((Test-Path -LiteralPath $shortcut) -and $shell.CreateShortcut($shortcut).TargetPath -eq $exe) {
        Remove-Item -LiteralPath $shortcut -Force
    }
}
$registry = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\AIUsageDash'
if (Test-Path -LiteralPath $registry) { Remove-Item -LiteralPath $registry -Recurse -Force }
# $actual was checked against the one explicitly installed application directory above.
Remove-Item -LiteralPath $actual -Recurse -Force
Write-Output 'AI Usage Dash removed. Your account settings, credentials, and history are preserved.'
