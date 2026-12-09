param([Parameter(Mandatory)][string]$Installer)
$ErrorActionPreference='Stop'
if ($env:GITHUB_ACTIONS -ne 'true') { throw 'Run this destructive install/uninstall audit only on a disposable CI runner.' }
$Installer=(Resolve-Path $Installer).Path
$HomeDir=Join-Path $env:LOCALAPPDATA 'Programs\AIUsageDash'
$DataDir=Join-Path $env:LOCALAPPDATA 'AIUsageDash'
function Run-Installer {
    $Process=Start-Process -FilePath $Installer -ArgumentList '/S' -PassThru
    if (-not $Process.WaitForExit(90000)) {
        $Process.Kill()
        Show-Diagnostics
        throw 'Installer timed out.'
    }
    if ($Process.ExitCode -ne 0) { Show-Diagnostics; throw "Installer exit code $($Process.ExitCode)" }
}
function Show-Diagnostics {
    foreach ($Name in @('install.log','desktop.log','agent.log','supervisor.log')) {
        $Log=Join-Path $DataDir $Name
        if (Test-Path -LiteralPath $Log) { Write-Output "Diagnostic: $Name"; Get-Content -LiteralPath $Log -Tail 80 -Encoding UTF8 }
    }
}
Run-Installer
$Active=Get-Content -LiteralPath (Join-Path $HomeDir 'active.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$First=$Active.directory
$Before=(Get-FileHash -LiteralPath (Join-Path $DataDir 'accounts.json')).Hash
$State=Get-Content -LiteralPath (Join-Path $DataDir 'agent.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$Health=Invoke-RestMethod "http://127.0.0.1:$($State.port)/api/router"
if (-not $Health.running) { throw 'Installed gateway unavailable.' }
$Startup=Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Startup\AIUsageDash.lnk'
if (-not (Test-Path -LiteralPath $Startup)) { throw 'Startup shortcut missing.' }
Run-Installer
$Active=Get-Content -LiteralPath (Join-Path $HomeDir 'active.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($Active.directory -ne $First) { throw 'Identical reinstall changed the immutable version directory.' }
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Active.directory 'uninstall.ps1')
if ($LASTEXITCODE -ne 0) { throw 'Native uninstaller failed.' }
if (Test-Path -LiteralPath $HomeDir) { throw 'Program files remained.' }
if (Test-Path -LiteralPath $Startup) { throw 'Startup entry remained.' }
if ((Get-FileHash -LiteralPath (Join-Path $DataDir 'accounts.json')).Hash -ne $Before) { throw 'Accounts were modified by uninstall.' }
Write-Output 'PASS: native silent installer, gateway, login startup, identical reinstall, uninstaller, data preservation'
