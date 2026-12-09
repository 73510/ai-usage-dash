param([string]$DataRoot, [string]$Python, [string]$Entry)
$ErrorActionPreference = 'Stop'
$env:PSModulePath = Join-Path $PSHOME 'Modules'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$Icon = New-Object System.Windows.Forms.NotifyIcon
$Icon.Icon = [System.Drawing.Icon]::new((Join-Path (Split-Path $Entry) 'web\icon.ico'))
$Icon.Text = 'AI Usage Dash'
$Menu = New-Object System.Windows.Forms.ContextMenuStrip
$Open = $Menu.Items.Add('Open dashboard')
$Open.add_Click({
    $EntryArg = '"' + $Entry + '"'
    $RootArg = '"' + $DataRoot + '"'
    Start-Process -FilePath $Python -ArgumentList @($EntryArg, '--browser', '--data-dir', $RootArg)
})
$Update = $Menu.Items.Add('Quit for update (keep connections)')
$Update.add_Click({
    try {
        $State = Get-Content -LiteralPath (Join-Path $DataRoot 'agent.json') -Raw -Encoding UTF8 | ConvertFrom-Json
        Invoke-RestMethod -Uri "http://127.0.0.1:$($State.port)/api/agent/update-stop" -Method POST -ContentType 'application/json' -Headers @{'X-AIUsage-Request'='1'} -Body '{}' | Out-Null
    } catch { [System.Windows.Forms.MessageBox]::Show('Could not stop the engine. Open the dashboard to review its status.') }
})
$Stop = $Menu.Items.Add('Restore connections and quit')
$Stop.add_Click({
    try {
        $State = Get-Content -LiteralPath (Join-Path $DataRoot 'agent.json') -Raw -Encoding UTF8 | ConvertFrom-Json
        Invoke-RestMethod -Uri "http://127.0.0.1:$($State.port)/api/agent/quit" -Method POST -ContentType 'application/json' -Headers @{'X-AIUsage-Request'='1'} -Body '{}' | Out-Null
    } catch { [System.Windows.Forms.MessageBox]::Show('Could not restore connections. Open the dashboard to review settings.') }
})
$Icon.ContextMenuStrip = $Menu
$Icon.add_DoubleClick({ $Open.PerformClick() })
$Timer = New-Object System.Windows.Forms.Timer
$Timer.Interval = 500
$Timer.add_Tick({ if (Test-Path -LiteralPath (Join-Path $DataRoot 'agent.stop')) { [System.Windows.Forms.Application]::Exit() } })
$Icon.Visible = $true
[IO.File]::WriteAllText((Join-Path $DataRoot 'tray.ready'), '{}')
$Timer.Start()
try { [System.Windows.Forms.Application]::Run() } finally { $Icon.Dispose(); $Timer.Dispose() }
