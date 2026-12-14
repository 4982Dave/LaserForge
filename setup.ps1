# LaserForge - Einrichtung auf einem neuen Rechner (einmalig ausfuehren).
# Aufruf:  powershell -ExecutionPolicy Bypass -File .\setup.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Fail($msg) { Write-Host "FEHLER: $msg" -ForegroundColor Red; exit 1 }

# --- Voraussetzungen -------------------------------------------------------
if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    Fail "Node.js fehlt. Bitte von https://nodejs.org installieren (LTS) und dieses Skript erneut starten."
}

$py = $null
foreach ($cand in @(@("py", "-3.12"), @("py", "-3.11"), @("py", "-3.13"), @("py", "-3"), @("python"))) {
    $exe = $cand[0]
    if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
    $args2 = @()
    if ($cand.Length -gt 1) { $args2 = $cand[1..($cand.Length - 1)] }
    try {
        $v = & $exe @args2 -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -eq 0 -and $v -match '^3\.(1[0-3])$') { $py = @($exe) + $args2; break }
    } catch { }
}
if (-not $py) {
    Fail "Python 3.10 bis 3.13 fehlt. Bitte Python 3.12 von https://www.python.org installieren (Haken bei 'Add to PATH')."
}
Write-Host "Python gefunden: $($py -join ' ')" -ForegroundColor Green

# --- Python-Umgebung -------------------------------------------------------
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Erstelle Python-Umgebung ..."
    & $py[0] @($py[1..($py.Length - 1)]) -m venv .venv
    if ($LASTEXITCODE -ne 0) { Fail "venv konnte nicht erstellt werden." }
}
Write-Host "Installiere Python-Pakete (dauert beim ersten Mal ein paar Minuten) ..."
& .\.venv\Scripts\python.exe -m pip install --quiet --upgrade pip
& .\.venv\Scripts\python.exe -m pip install --quiet -r requirements.txt
if ($LASTEXITCODE -ne 0) { Fail "pip install fehlgeschlagen." }

# --- Electron ----------------------------------------------------------------
Write-Host "Installiere Oberflaeche (Electron) ..."
npm install --no-audit --no-fund
if ($LASTEXITCODE -ne 0) { Fail "npm install fehlgeschlagen." }

# --- Selbsttest ----------------------------------------------------------------
Write-Host "Starte Selbsttest ..."
& .\.venv\Scripts\python.exe -m pytest -q tests
if ($LASTEXITCODE -ne 0) { Write-Host "WARNUNG: Tests fehlgeschlagen - bitte Ausgabe oben ansehen." -ForegroundColor Yellow }
else { Write-Host "Selbsttest bestanden." -ForegroundColor Green }

Write-Host ""
Write-Host "Fertig. Starten mit:  npm start   (oder Doppelklick auf start.bat)" -ForegroundColor Green
