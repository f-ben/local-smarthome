# Baut die eigenstaendige Windows-App: windows\dist\LocalSmarthome\LocalSmarthome.exe (braucht danach kein Python mehr).
#   powershell -ExecutionPolicy Bypass -File windows\bauen.ps1
# Nur ASCII: Windows PowerShell 5.1 liest Dateien ohne BOM als ANSI.
param([string]$Ziel = (Join-Path $PSScriptRoot 'dist'))
$ErrorActionPreference = 'Stop'
$hier = $PSScriptRoot
$exe = Join-Path $Ziel 'LocalSmarthome\LocalSmarthome.exe'
if (Get-Process -Name LocalSmarthome -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe }) {
    throw 'Die App laeuft noch. Bitte zuerst beenden: Rechtsklick auf das Symbol, Beenden.'
}
& (Join-Path $hier 'einrichten.ps1')
$python = Join-Path $hier '.venv\Scripts\python.exe'
& $python -m pip install --disable-pip-version-check -q 'pyinstaller==6.22.3'
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller liess sich nicht installieren.' }

$app = Join-Path $hier 'pc_app'
& $python -m PyInstaller --noconfirm --clean --log-level WARN --onedir --windowed --name LocalSmarthome `
    --icon (Join-Path $app 'app.ico') --paths $hier --paths (Split-Path $hier) `
    --add-data "$app\seite.html;pc_app" --add-data "$app\app.ico;pc_app" --add-data "$app\app_neu.ico;pc_app" --add-data "$hier\mpv\mpv.exe;mpv" `
    --exclude-module PIL --exclude-module numpy --exclude-module tkinter `
    --distpath $Ziel --workpath (Join-Path $hier 'bau') --specpath (Join-Path $hier 'bau') `
    (Join-Path $hier 'start.pyw')
if ($LASTEXITCODE -ne 0) { throw 'Bauen fehlgeschlagen.' }
$mb = [math]::Round((Get-ChildItem -LiteralPath (Split-Path $exe) -Recurse -File | Measure-Object Length -Sum).Sum / 1MB)
Write-Host "Fertig: $exe ($mb MB im Ordner)"
