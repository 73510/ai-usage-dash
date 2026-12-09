# Pure file/transaction helpers are also exercised on macOS with PowerShell.
Set-StrictMode -Version 2

function Get-SuiteHash([string]$Path) {
    $Stream=[IO.File]::OpenRead($Path)
    $Hasher=[Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($Hasher.ComputeHash($Stream)).Replace('-','').ToLowerInvariant() }
    finally { $Hasher.Dispose(); $Stream.Dispose() }
}

function Get-SuiteManifest([string]$Package) {
    $Prefix = [IO.Path]::GetFullPath($Package).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
    $Info = Get-Content -LiteralPath (Join-Path $Package 'build-info.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($Info.build_id -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]{0,100}$') { throw 'Invalid build identifier.' }
    $Manifest = Get-Content -LiteralPath (Join-Path $Package 'bundle-files.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($Property in $Manifest.PSObject.Properties) {
        $Source = [IO.Path]::GetFullPath((Join-Path $Package $Property.Name))
        if ([IO.Path]::IsPathRooted($Property.Name) -or -not $Source.StartsWith($Prefix, [StringComparison]::OrdinalIgnoreCase)) { throw 'Invalid bundle path.' }
        if ((Get-Item -LiteralPath $Source).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Bundle links are not allowed.' }
        if ((Get-SuiteHash $Source) -ne $Property.Value) { throw "Checksum mismatch: $($Property.Name)" }
    }
    foreach ($Required in @('desktop.py','suite.py','runtime/python/python.exe','runtime/python/pythonw.exe','router/bin/cli-proxy-api.exe','install-core.ps1','uninstall.ps1')) {
        if (-not $Manifest.PSObject.Properties[$Required]) { throw "Required bundle file missing: $Required" }
    }
    return @{Info=$Info; Files=$Manifest}
}

function Get-SuitePrevious([string]$HomeDir) {
    $Path = Join-Path $HomeDir 'active.json'
    if (-not (Test-Path -LiteralPath $Path)) { return $null }
    $State = Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json
    $Directory = [IO.Path]::GetFullPath($State.directory)
    $Versions = [IO.Path]::GetFullPath((Join-Path $HomeDir 'versions'))
    if ([IO.Path]::GetDirectoryName($Directory) -ne $Versions -or -not (Test-Path -LiteralPath (Join-Path $Directory 'desktop.py'))) {
        throw 'Invalid installed-version record. Existing files were preserved.'
    }
    return $State
}

function Test-SuiteFiles([string]$Directory, $Manifest) {
    foreach ($Property in $Manifest.PSObject.Properties) {
        $Path = Join-Path $Directory $Property.Name
        if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $false }
        if ((Get-SuiteHash $Path) -ne $Property.Value) { return $false }
    }
    return $true
}

function Write-SuiteActive([string]$HomeDir, $Value) {
    $Path = Join-Path $HomeDir 'active.json'
    $Temporary = $Path + '.' + [guid]::NewGuid().ToString('N')
    try {
        [IO.File]::WriteAllText($Temporary, ($Value | ConvertTo-Json), [Text.UTF8Encoding]::new($false))
        if (Test-Path -LiteralPath $Path) { [IO.File]::Replace($Temporary, $Path, [NullString]::Value) }
        else { [IO.File]::Move($Temporary, $Path) }
    } finally { if (Test-Path -LiteralPath $Temporary) { Remove-Item -LiteralPath $Temporary -Force } }
}

function Copy-SuiteVersion([string]$Package, [string]$HomeDir, $Bundle) {
    $Versions = Join-Path $HomeDir 'versions'
    New-Item -ItemType Directory -Force -Path $Versions | Out-Null
    $Target = Join-Path $Versions $Bundle.Info.build_id
    if ((Test-Path -LiteralPath $Target) -and (Test-SuiteFiles $Target $Bundle.Files)) { return $Target }
    if (Test-Path -LiteralPath $Target) { $Target += '-' + [guid]::NewGuid().ToString('N') }
    $Stage = Join-Path $Versions ('.stage-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $Stage | Out-Null
    try {
        foreach ($Property in $Bundle.Files.PSObject.Properties) {
            $Destination = Join-Path $Stage $Property.Name
            New-Item -ItemType Directory -Force -Path (Split-Path $Destination) | Out-Null
            Copy-Item -LiteralPath (Join-Path $Package $Property.Name) -Destination $Destination -Force
        }
        Copy-Item -LiteralPath (Join-Path $Package 'bundle-files.json') -Destination $Stage -Force
        if (-not (Test-SuiteFiles $Stage $Bundle.Files)) { throw 'Installed file verification failed.' }
        [IO.Directory]::Move($Stage, $Target)
        return $Target
    } finally { if (Test-Path -LiteralPath $Stage) { Remove-Item -LiteralPath $Stage -Recurse -Force } }
}

function Invoke-SuitePython([string]$Directory, [string]$Action) {
    & (Join-Path $Directory 'runtime/python/python.exe') -X utf8 (Join-Path $Directory 'desktop.py') $Action | ForEach-Object { Write-Host $_ }
    if ($LASTEXITCODE -ne 0) { throw "Engine operation failed: $Action" }
}

function Invoke-SuiteInstall([string]$Package, [string]$HomeDir) {
    $Bundle = Get-SuiteManifest $Package
    New-Item -ItemType Directory -Force -Path $HomeDir | Out-Null
    $Lock = [IO.File]::Open(($HomeDir + '.install.lock'), [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
    try {
        $Previous = Get-SuitePrevious $HomeDir
        # Fully copy and verify a new immutable directory before touching the old engine.
        $Target = Copy-SuiteVersion $Package $HomeDir $Bundle
        if (Get-Command Stop-SuiteLegacyDashboard -ErrorAction SilentlyContinue) { Stop-SuiteLegacyDashboard $HomeDir }
        $Stopped = $false
        try {
            if ($Previous) { Invoke-SuitePython $Previous.directory '--stop-agent'; $Stopped = $true }
            Invoke-SuitePython $Target '--setup'
            Register-SuiteEntries $HomeDir $Target $Bundle.Info.version
            Write-SuiteActive $HomeDir @{directory=$Target; version=$Bundle.Info.version}
        } catch {
            $Failure = $_
            if ($Previous -and -not $Stopped) { throw $Failure }
            try { Invoke-SuitePython $Target '--stop-agent' } catch { Write-Warning 'Could not stop the failed version.' }
            if ($Previous -and $Stopped) {
                try {
                    Invoke-SuitePython $Previous.directory '--setup'
                    Register-SuiteEntries $HomeDir $Previous.directory $Previous.version
                    Write-SuiteActive $HomeDir $Previous
                } catch { throw "Update failed and automatic recovery failed. Previous files remain at $($Previous.directory)." }
                throw 'Update failed; the previous version was restarted. Account data was preserved.'
            }
            try { Invoke-SuitePython $Target '--rollback-migration' } catch { Write-Warning 'Legacy service recovery requires review; account files were preserved.' }
            throw $Failure
        }
        return $Target
    } finally { $Lock.Dispose() }
}
