# Richtet die Windows-App ein: eigene Python-Umgebung (windows\.venv) und mpv (windows\mpv). Mehrfach ausfuehrbar.
#   powershell -ExecutionPolicy Bypass -File windows\einrichten.ps1
# Nur ASCII: Windows PowerShell 5.1 liest Dateien ohne BOM als ANSI.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$hier = $PSScriptRoot

# Feste Fassung mit Pruefsumme: Eine ausgetauschte Datei faellt auf, und die App laeuft nicht ploetzlich mit einem anderen mpv
$mpvDatei = 'mpv-x86_64-20261210-git-afd386480c.7z'
$mpvUrl = "https://github.com/shinchiro/mpv-winbuild-cmake/releases/download/20261210/$mpvDatei"
$mpvSumme = 'f91b579ecbbf620c7dcd4de100e5a79589fb5ea224e9d2e95c78c792d5eea63a'

$python = Join-Path $hier '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    Write-Host 'Lege die Python-Umgebung an ...'
    & python -m venv (Join-Path $hier '.venv')
    if ($LASTEXITCODE -ne 0) { throw 'Python-Umgebung liess sich nicht anlegen (Python 3.11 oder neuer noetig).' }
}
& $python -m pip install --disable-pip-version-check -q -r (Join-Path $hier 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Pakete liessen sich nicht installieren.' }

$ziel = Join-Path $hier 'mpv'
$marke = Join-Path $ziel 'fassung.txt'
$da = (Test-Path -LiteralPath (Join-Path $ziel 'mpv.exe')) -and (Test-Path -LiteralPath $marke) -and
      ((Get-Content -LiteralPath $marke -Raw).Trim() -eq $mpvSumme)
if (-not $da) {
    Write-Host "Lade mpv ($mpvDatei, 33 MB) ..."
    $temp = Join-Path ([IO.Path]::GetTempPath()) ('local-smarthome-mpv-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $temp | Out-Null
    try {
        $archiv = Join-Path $temp $mpvDatei
        Invoke-WebRequest -Uri $mpvUrl -OutFile $archiv -UseBasicParsing
        $ist = (Get-FileHash -LiteralPath $archiv -Algorithm SHA256).Hash.ToLower()
        if ($ist -ne $mpvSumme) { throw "Pruefsumme von mpv stimmt nicht: $ist" }
        $aus = Join-Path $temp 'aus'
        New-Item -ItemType Directory -Path $aus | Out-Null
        & "$env:SystemRoot\System32\tar.exe" -xf $archiv -C $aus
        if ($LASTEXITCODE -ne 0) { throw 'mpv liess sich nicht auspacken.' }
        New-Item -ItemType Directory -Force -Path $ziel | Out-Null
        Copy-Item -LiteralPath (Join-Path $aus 'mpv.exe') -Destination $ziel -Force
        Set-Content -LiteralPath $marke -Value $mpvSumme -Encoding ascii
    } finally {
        Remove-Item -LiteralPath $temp -Recurse -Force -Confirm:$false
    }
}
Write-Host 'Fertig. Starten: windows\start.cmd'
