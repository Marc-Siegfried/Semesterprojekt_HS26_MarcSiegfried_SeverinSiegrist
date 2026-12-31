@echo off
setlocal
set "IFC_APP_DIR=%~dp0"
powershell.exe -NoProfile -Command ^
  "$ErrorActionPreference = 'Stop'; $lock = $null;" ^
  "try {" ^
  "  $envDir = Join-Path $env:IFC_APP_DIR '.venv-machbarkeit'; $record = Join-Path $envDir 'ifc-launch.json';" ^
  "  if (!(Test-Path -LiteralPath $envDir -PathType Container)) { Write-Host 'Kein Starter-Prozess vorhanden.'; exit 0 };" ^
  "  $lock = [IO.File]::Open((Join-Path $envDir 'ifc-launch.lock'), 'OpenOrCreate', 'ReadWrite', 'None');" ^
  "  if (!(Test-Path -LiteralPath $record)) { Write-Host 'Kein Starter-Prozess vorhanden.'; exit 0 };" ^
  "  $saved = Get-Content -Raw -LiteralPath $record | ConvertFrom-Json;" ^
  "  $app = Get-Process -Id $saved.pid -ErrorAction SilentlyContinue;" ^
  "  if ($app -and $app.StartTime.ToUniversalTime().Ticks.ToString() -eq $saved.started) {" ^
  "    & taskkill.exe /PID $app.Id /T /F;" ^
  "    if ($LASTEXITCODE -ne 0 -and !$app.HasExited) { throw 'Streamlit konnte nicht beendet werden.' };" ^
  "    [void]$app.WaitForExit(5000);" ^
  "    if (!$app.HasExited) { throw 'Streamlit laeuft noch.' };" ^
  "  };" ^
  "  Remove-Item -LiteralPath $record; Write-Host 'Webseite gestoppt.';" ^
  "} catch { Write-Host $_.Exception.Message; exit 1 } finally { if ($lock) { $lock.Dispose() } }"
if errorlevel 1 (
    pause
    exit /b 1
)
