param([switch]$NoLaunch)
$ErrorActionPreference = 'Stop'
$env:PSModulePath = Join-Path $PSHOME 'Modules'
. (Join-Path $PSScriptRoot 'install-core.ps1')
$HomeDir = Join-Path $env:LOCALAPPDATA 'Programs\AIUsageDash'
$LogDir = Join-Path $env:LOCALAPPDATA 'AIUsageDash'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
Start-Transcript -LiteralPath (Join-Path $LogDir 'install.log') -Append | Out-Null
$NativeArch = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
$Info = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'build-info.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($NativeArch -notin @('AMD64', 'ARM64')) { throw '64-bit Windows is required.' }
if ($Info.architecture -eq 'arm64' -and $NativeArch -ne 'ARM64') { throw 'Use the x64 installer on Intel/AMD Windows.' }

function Stop-SuiteLegacyDashboard([string]$HomeDir) {
    Get-Process AIUsageDash -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq (Join-Path $HomeDir 'AIUsageDash.exe') } | ForEach-Object {
        if (-not $_.CloseMainWindow() -or -not $_.WaitForExit(5000)) {
            throw 'Close the old AI Usage Dash window before installing. Your running engine was preserved.'
        }
    }
}

function Register-SuiteEntries([string]$HomeDir, [string]$Target, [string]$Version) {
    $Shell = New-Object -ComObject WScript.Shell
    foreach ($Folder in @([Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('Desktop'))) {
        $Link = $Shell.CreateShortcut((Join-Path $Folder 'AI Usage Dash.lnk'))
        $Link.TargetPath = Join-Path $Target 'runtime\python\pythonw.exe'
        $Link.Arguments = '-X utf8 "' + (Join-Path $Target 'desktop.py') + '" --browser'
        $Link.WorkingDirectory = $Target
        $Link.IconLocation = (Join-Path $Target 'web\icon.ico')
        $Link.Save()
    }
    $Registry = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\AIUsageDash'
    New-Item -Path $Registry -Force | Out-Null
    $Values = @{DisplayName='AI Usage Dash'; DisplayVersion=$Version; Publisher='SNU Formula'; InstallLocation=$HomeDir;
        DisplayIcon=(Join-Path $Target 'web\icon.ico');
        UninstallString=('powershell.exe -NoProfile -ExecutionPolicy Bypass -File "' + (Join-Path $Target 'uninstall.ps1') + '"')}
    foreach ($Pair in $Values.GetEnumerator()) { New-ItemProperty -Path $Registry -Name $Pair.Key -Value $Pair.Value -PropertyType String -Force | Out-Null }
}

try {
    $Target = Invoke-SuiteInstall $PSScriptRoot $HomeDir
    if (-not $NoLaunch) {
        $EntryArg = '"' + (Join-Path $Target 'desktop.py') + '"'
        Start-Process -FilePath (Join-Path $Target 'runtime\python\pythonw.exe') -ArgumentList @('-X', 'utf8', $EntryArg, '--browser')
    }
    Write-Output 'AI Usage Dash installed. Account settings and history were preserved.'
} catch { Write-Error $_; exit 1 }
finally { Stop-Transcript | Out-Null }
