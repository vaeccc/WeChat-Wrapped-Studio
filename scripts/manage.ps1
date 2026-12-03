param([ValidateSet('start','stop','diagnose')][string]$Action)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$runtime = Join-Path $root '.runtime'
$record = Join-Path $runtime 'processes.json'
if ($Action -eq 'start') {
    if (Test-Path -LiteralPath $record) { throw 'Process record exists; run stop.bat first.' }
    foreach ($port in @(18765,15173)) {
        if (Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue) { throw "Port $port is already in use." }
    }
    $python = Join-Path $root '.venv\Scripts\python.exe'
    $vite = Join-Path $root 'frontend\node_modules\vite\bin\vite.js'
    if (!(Test-Path -LiteralPath $python) -or !(Test-Path -LiteralPath $vite)) { throw 'Install dependencies first; see README.' }
    $node = (Get-Command node.exe -ErrorAction Stop).Source
    New-Item -ItemType Directory -Force -Path $runtime | Out-Null
    $started = @()
    try {
        $backend = Start-Process -FilePath $python -ArgumentList '-m','uvicorn','app.main:app','--host','127.0.0.1','--port','18765','--no-access-log' -WorkingDirectory (Join-Path $root 'backend') -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $runtime 'backend.out.log') -RedirectStandardError (Join-Path $runtime 'backend.err.log')
        $started += $backend
        $front = Start-Process -FilePath $node -ArgumentList ('"'+$vite+'"'),'--host','127.0.0.1','--port','15173','--strictPort' -WorkingDirectory (Join-Path $root 'frontend') -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $runtime 'frontend.out.log') -RedirectStandardError (Join-Path $runtime 'frontend.err.log')
        $started += $front
        $started | ForEach-Object { @{ id=$_.Id; start=$_.StartTime.ToUniversalTime().Ticks; path=$_.Path } } | ConvertTo-Json | Set-Content -LiteralPath $record -Encoding UTF8
        $ok = $false
        for ($i=0; $i -lt 30; $i++) {
            Start-Sleep -Milliseconds 500
            try { $null=Invoke-WebRequest 'http://127.0.0.1:18765/api/health' -UseBasicParsing -TimeoutSec 1; $null=Invoke-WebRequest 'http://127.0.0.1:15173/' -UseBasicParsing -TimeoutSec 1; $ok=$true; break } catch {}
        }
        if (!$ok) { throw 'Startup failed. Run stop.bat and inspect .runtime logs.' }
        Write-Host 'Running: http://127.0.0.1:15173'
        $browserCandidates = @(
            (Join-Path $env:ProgramFiles 'Google\Chrome\Application\chrome.exe'),
            (Join-Path ${env:ProgramFiles(x86)} 'Google\Chrome\Application\chrome.exe'),
            (Join-Path $env:LOCALAPPDATA 'Google\Chrome\Application\chrome.exe'),
            (Join-Path ${env:ProgramFiles(x86)} 'Microsoft\Edge\Application\msedge.exe'),
            (Join-Path $env:ProgramFiles 'Microsoft\Edge\Application\msedge.exe')
        )
        $browser = $browserCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
        if ($browser) {
            try { Start-Process -FilePath $browser -ArgumentList 'http://127.0.0.1:15173' | Out-Null }
            catch { Write-Warning 'Could not open the browser; open the URL shown above.' }
        } else { Write-Warning 'Chrome or Edge was not found; open the URL shown above.' }
    } catch {
        if (!(Test-Path -LiteralPath $record)) { $started | ForEach-Object { if (!$_.HasExited) { Stop-Process -Id $_.Id } } }
        throw
    }
} elseif ($Action -eq 'stop') {
    if (!(Test-Path -LiteralPath $record)) { Write-Host 'No process record; nothing stopped.'; exit 0 }
    $entries = Get-Content -LiteralPath $record -Raw | ConvertFrom-Json
    foreach ($entry in $entries) {
        $proc = Get-Process -Id $entry.id -ErrorAction SilentlyContinue
        if ($proc -and $proc.StartTime.ToUniversalTime().Ticks -eq [long]$entry.start -and $proc.Path -eq $entry.path) {
            # The venv launcher creates a child interpreter. Only stop children of
            # the verified, still-running launcher, never processes found by name.
            Get-CimInstance Win32_Process -Filter "ParentProcessId=$($entry.id)" | ForEach-Object {
                $child = Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue
                if ($child -and $child.StartTime -ge $proc.StartTime) { Stop-Process -Id $child.Id -ErrorAction Stop }
            }
            Stop-Process -Id $entry.id -ErrorAction Stop
            Write-Host "Stopped owned process $($entry.id)."
        } else { Write-Host "Process $($entry.id) absent or identity changed; skipped." }
    }
    Remove-Item -LiteralPath $record
} else {
    foreach ($url in @('http://127.0.0.1:18765/api/health','http://127.0.0.1:15173/','http://127.0.0.1:10392/api/health')) {
        try { $response=Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 3; Write-Host "$url HTTP $($response.StatusCode)" } catch { Write-Host "$url unavailable" }
    }
}
