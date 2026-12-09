param([string]$Core = (Join-Path $PSScriptRoot 'install-core.ps1'))
$ErrorActionPreference='Stop'
. $Core
$Root=Join-Path ([IO.Path]::GetTempPath()) ('aiusage-audit-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $Root | Out-Null
$script:Calls=[Collections.Generic.List[string]]::new()
$script:FailSetup=''
$script:FailRegister=''
function Assert-True($Value,[string]$Message) { if (-not $Value) { throw $Message } }
function Assert-Throws([scriptblock]$Action,[string]$Message) {
    $Failed=$false
    try { & $Action | Out-Null } catch { $Failed=$true }
    Assert-True $Failed $Message
}
function Invoke-SuitePython([string]$Directory,[string]$Action) {
    Assert-True (Test-Path -LiteralPath (Join-Path $Directory 'desktop.py')) 'Missing installed files before engine operation'
    $script:Calls.Add($Directory + ':' + $Action)
    if ($Action -eq '--setup' -and $Directory -eq $script:FailSetup) { throw 'Injected startup failure' }
}
function Register-SuiteEntries([string]$HomeDir,[string]$Target,[string]$Version) {
    $script:Calls.Add($Target + ':register')
    if ($Target -eq $script:FailRegister) { throw 'Injected shortcut failure' }
}
function New-Package([string]$Name) {
    $Package=Join-Path $Root ('package-' + $Name)
    New-Item -ItemType Directory -Path $Package | Out-Null
    foreach ($Name in @('desktop.py','suite.py','runtime/python/python.exe','runtime/python/pythonw.exe','router/bin/cli-proxy-api.exe','install-core.ps1','uninstall.ps1')) {
        $Path=Join-Path $Package $Name
        New-Item -ItemType Directory -Force -Path (Split-Path $Path) | Out-Null
        [IO.File]::WriteAllText($Path,'fixture-' + $Name)
    }
    @{build_id=(Split-Path $Package -Leaf); version='2.0.1'; architecture='x64'} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $Package 'build-info.json') -Encoding utf8
    Update-Manifest $Package
    return $Package
}
function Update-Manifest([string]$Package) {
    $Files=@{}
    Get-ChildItem -LiteralPath $Package -Recurse -File | Where-Object { $_.Name -ne 'bundle-files.json' } | ForEach-Object {
        $Relative=$_.FullName.Substring($Package.Length + 1).Replace('\','/')
        $Files[$Relative]=(Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    }
    $Files | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $Package 'bundle-files.json') -Encoding utf8
}
try {
    $HomeDir=Join-Path $Root "한글 사용자 & O'Brien"
    $One=New-Package 'one'
    $First=Invoke-SuiteInstall $One $HomeDir
    Assert-True ($First -is [string]) 'Installer result was polluted by process output'
    Assert-True ((Get-SuitePrevious $HomeDir).directory -eq $First) 'First install did not activate'
    $Again=Invoke-SuiteInstall $One $HomeDir
    Assert-True ($Again -eq $First) 'Identical reinstall overwrote a different directory'
    Write-Output 'PASS: first install and identical reinstall with Unicode/spaces/metacharacters'

    $Two=New-Package 'two'
    $Before=$script:Calls.Count
    [IO.File]::WriteAllText((Join-Path $Two 'suite.py'),'tampered')
    Assert-Throws { Invoke-SuiteInstall $Two $HomeDir } 'Tampering was accepted'
    Assert-True ($script:Calls.Count -eq $Before) 'Tampering stopped a healthy engine'
    Write-Output 'PASS: tampered source rejected before engine changes'
    Update-Manifest $Two

    $Before=$script:Calls.Count
    function Copy-Item([string]$LiteralPath,[string]$Destination,[switch]$Force) {
        if ((Split-Path $LiteralPath -Leaf) -eq 'suite.py') { throw 'Injected copy failure / disk full' }
        Microsoft.PowerShell.Management\Copy-Item -LiteralPath $LiteralPath -Destination $Destination -Force:$Force
    }
    try { Assert-Throws { Invoke-SuiteInstall $Two $HomeDir } 'Copy failure was ignored' }
    finally { Remove-Item Function:\Copy-Item }
    Assert-True ($script:Calls.Count -eq $Before) 'Copy failure stopped the previous engine'
    Assert-True ((Get-SuitePrevious $HomeDir).directory -eq $First) 'Copy failure changed the active version'
    Write-Output 'PASS: copy failure leaves previous engine and active record untouched'

    $Lock=[IO.File]::Open(($HomeDir + '.install.lock'),[IO.FileMode]::OpenOrCreate,[IO.FileAccess]::ReadWrite,[IO.FileShare]::None)
    try { Assert-Throws { Invoke-SuiteInstall $Two $HomeDir } 'Concurrent installer was allowed' } finally { $Lock.Dispose() }
    Write-Output 'PASS: concurrent installer excluded'

    $Target=Join-Path (Join-Path $HomeDir 'versions') 'package-two'
    $script:FailSetup=$Target
    Assert-Throws { Invoke-SuiteInstall $Two $HomeDir } 'Startup failure was ignored'
    Assert-True ((Get-SuitePrevious $HomeDir).directory -eq $First) 'Startup failure changed active version'
    Assert-True ($script:Calls.Contains($First + ':--setup')) 'Previous version was not restarted'
    $script:FailSetup=''
    Write-Output 'PASS: failed engine startup rolls back'

    $script:FailRegister=$Target
    Assert-Throws { Invoke-SuiteInstall $Two $HomeDir } 'Shortcut failure was ignored'
    Assert-True ((Get-SuitePrevious $HomeDir).directory -eq $First) 'Shortcut failure changed active version'
    $script:FailRegister=''
    Write-Output 'PASS: shortcut/registry failure rolls back'

    $Installed=Invoke-SuiteInstall $Two $HomeDir
    Assert-True ($Installed -eq $Target) 'Update target incorrect'
    [IO.File]::WriteAllText((Join-Path $Target 'suite.py'),'later-user-change')
    $Repaired=Invoke-SuiteInstall $Two $HomeDir
    Assert-True ($Repaired -ne $Target) 'Changed installed version was overwritten'
    Assert-True ((Get-Content -LiteralPath (Join-Path $Target 'suite.py') -Raw) -eq 'later-user-change') 'User edit lost'
    Write-Output 'PASS: damaged installed version repaired without overwriting edits'

    $ManifestPath=Join-Path $Two 'bundle-files.json'
    $Saved=[IO.File]::ReadAllBytes($ManifestPath)
    $Bad=@{'../outside'='0'}; $Bad | ConvertTo-Json | Set-Content -LiteralPath $ManifestPath -Encoding utf8
    Assert-Throws { Get-SuiteManifest $Two } 'Manifest traversal accepted'
    [IO.File]::WriteAllBytes($ManifestPath,$Saved)
    Write-Output 'PASS: manifest traversal rejected'

    $SavedActive=[IO.File]::ReadAllBytes((Join-Path $HomeDir 'active.json'))
    Write-SuiteActive $HomeDir @{directory=$Root;version='bad'}
    Assert-Throws { Invoke-SuiteInstall $Two $HomeDir } 'Outside active path accepted'
    [IO.File]::WriteAllBytes((Join-Path $HomeDir 'active.json'),$SavedActive)
    Write-Output 'PASS: corrupted active record cannot execute outside program versions'

    $Fresh=Join-Path $Root 'first-install-failure'
    $script:FailSetup=Join-Path (Join-Path $Fresh 'versions') 'package-two'
    Assert-Throws { Invoke-SuiteInstall $Two $Fresh } 'First startup failure was ignored'
    Assert-True ($script:Calls.Contains($script:FailSetup + ':--rollback-migration')) 'Legacy migration rollback was not requested'
    Assert-True (-not (Test-Path -LiteralPath (Join-Path $Fresh 'active.json'))) 'Failed first install created an active record'
    Write-Output 'PASS: failed first install requests legacy service recovery'
    Assert-True (-not (Get-ChildItem -LiteralPath (Join-Path $HomeDir 'versions') -Filter '.stage-*')) 'Partial staging files remained'
    Write-Output 'Installer transaction audit passed.'
} finally { Remove-Item -LiteralPath $Root -Recurse -Force }
