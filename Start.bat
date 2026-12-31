@echo off
setlocal
set "IFC_APP_DIR=%~dp0"
set "IFC_APP_OPEN_BROWSER=1"
if /i "%~1"=="--no-browser" set "IFC_APP_OPEN_BROWSER=0"
powershell.exe -NoProfile -Command ^
  "$ErrorActionPreference = 'Stop'; $lock = $null;" ^
  "try {" ^
  "  $envDir = Join-Path $env:IFC_APP_DIR '.venv'; $python = Join-Path $envDir 'Scripts\python.exe';" ^
  "  if (!(Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Python-Umgebung .venv fehlt. Folgt der Windows-Einrichtung in README.md.' };" ^
  "  $lock = [IO.File]::Open((Join-Path $envDir 'ifc-launch.lock'), 'OpenOrCreate', 'ReadWrite', 'None');" ^
  "  $record = Join-Path $envDir 'ifc-launch.json'; $log = Join-Path $envDir 'ifc-streamlit.log';" ^
  "  $url = 'http://127.0.0.1:8510'; $app = $null;" ^
  "  if (Test-Path -LiteralPath $record) {" ^
  "    $saved = Get-Content -Raw -LiteralPath $record | ConvertFrom-Json;" ^
  "    $app = Get-Process -Id $saved.pid -ErrorAction SilentlyContinue;" ^
  "    if ($app -and $app.StartTime.ToUniversalTime().Ticks.ToString() -ne $saved.started) { $app = $null };" ^
  "  };" ^
  "  if (!$app) {" ^
  "    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 8510);" ^
  "    $listener.ExclusiveAddressUse = $true;" ^
  "    try { $listener.Start() } catch { throw 'Port 8510 ist bereits belegt. Schliesse die Anwendung, die diesen Port verwendet.' } finally { $listener.Stop() };" ^
  "    $app = Start-Process -FilePath $python -ArgumentList '-B -m streamlit run Main.py --server.address 127.0.0.1 --server.port 8510 --server.headless true --browser.gatherUsageStats false' -WorkingDirectory $env:IFC_APP_DIR -WindowStyle Hidden -RedirectStandardOutput $log -RedirectStandardError (Join-Path $envDir 'ifc-streamlit-error.log') -PassThru;" ^
  "    @{pid = $app.Id; started = $app.StartTime.ToUniversalTime().Ticks.ToString()} | ConvertTo-Json | Set-Content -LiteralPath $record -Encoding UTF8;" ^
  "  };" ^
  "  $ready = $false; $deadline = (Get-Date).AddSeconds(40);" ^
  "  do {" ^
  "    if ($app.HasExited) { throw ('Streamlit wurde beendet. Details: ' + (Join-Path $envDir 'ifc-streamlit-error.log')) };" ^
  "    try { $ready = (Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 -Uri ($url + '/_stcore/health')).Content.Trim() -eq 'ok' } catch { Start-Sleep -Milliseconds 400 };" ^
  "  } until ($ready -or (Get-Date) -ge $deadline);" ^
  "  if (!$ready) { throw ('Die Webseite ist noch nicht erreichbar. Details: ' + $log) };" ^
  "  if ($env:IFC_APP_OPEN_BROWSER -eq '1') { Start-Process $url }; Write-Host $url;" ^
  "} catch { Write-Host $_.Exception.Message; exit 1 } finally { if ($lock) { $lock.Dispose() } }"
if errorlevel 1 (
    if "%IFC_APP_OPEN_BROWSER%"=="1" pause
    exit /b 1
)
