"""Baut das Icon der Windows-App aus dem der Android-App (dieselben Vektordateien), damit beide gleich bleiben.

Nur nötig, wenn sich das Android-Icon ändert:   python windows/icon_bauen.py
Schreibt windows/pc_app/icon.svg, app.ico und app_neu.ico (mit rotem Punkt für eine neue Antwort). Zum Rastern dient Microsoft Edge (in Windows enthalten).
"""
from __future__ import annotations

import os
import re
import struct
import subprocess
import tempfile
from pathlib import Path

HIER = Path(__file__).resolve().parent
RES = HIER.parent / "android/app/src/main/res"
GROESSEN = (16, 20, 24, 32, 40, 48, 64, 256)


def svg() -> str:
    """Android zeigt vom 108er-Feld nur die mittleren 72, der Startbildschirm rundet die Ecken."""
    vorne = re.sub(r"<!--.*?-->", "", (RES / "drawable/ic_launcher_vorne.xml").read_text(encoding="utf-8"), flags=re.S)
    farben = (RES / "values/themes.xml").read_text(encoding="utf-8")
    grund = re.search(r'name="symbol_hintergrund">(#\w{6})<', farben).group(1)
    pfade = ""
    for p in re.findall(r"<path(.*?)/>", vorne, re.S):
        a = dict(re.findall(r'android:(\w+)="([^"]*)"', p))
        pfade += f'<path fill="{a["fillColor"]}" d="{a["pathData"]}"/>'
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="18 18 72 72">'
            f'<rect x="18" y="18" width="72" height="72" rx="16" fill="{grund}"/>{pfade}</svg>\n')


def mit_punkt(bild: str) -> str:
    """Roter Punkt oben rechts, mit einem schmalen durchsichtigen Rand, damit er sich bei 16 Pixeln noch abhebt."""
    kopf, rest = bild.split(">", 1)
    innen = rest.rsplit("</svg>", 1)[0]
    return (f'{kopf}><mask id="m"><rect x="18" y="18" width="72" height="72" fill="#fff"/><circle cx="77.5" cy="30.5" r="16.5"/></mask>'
            f'<g mask="url(#m)">{innen}</g><circle cx="77.5" cy="30.5" r="12.5" fill="#E8352E"/></svg>\n')


def rastern(bild: str, groesse: int, ordner: Path) -> bytes:
    seite, png = ordner / "i.html", ordner / f"{groesse}.png"
    seite.write_text(f"<style>*{{margin:0}}svg{{display:block;width:{groesse}px;height:{groesse}px}}</style>{bild}", encoding="utf-8")
    edge = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft/Edge/Application/msedge.exe"
    subprocess.run([str(edge), "--headless", "--disable-gpu", f"--user-data-dir={ordner / 'edge'}", "--hide-scrollbars",
                    "--force-device-scale-factor=1", "--default-background-color=00000000", f"--window-size={groesse},{groesse}",
                    f"--screenshot={png}", seite.as_uri()], check=True, capture_output=True, timeout=60)
    daten = png.read_bytes()
    if struct.unpack(">II", daten[16:24]) != (groesse, groesse):
        raise SystemExit(f"Edge lieferte {struct.unpack('>II', daten[16:24])} statt {groesse}")
    return daten


def ico(bilder: dict[int, bytes]) -> bytes:
    """ICO mit PNG-Bildern: Kopf, Verzeichnis, Bilder (0 steht für 256)."""
    kopf, stelle = struct.pack("<HHH", 0, 1, len(bilder)), 6 + 16 * len(bilder)
    for g, daten in bilder.items():
        kopf += struct.pack("<BBBBHHII", g % 256, g % 256, 0, 0, 1, 32, len(daten), stelle)
        stelle += len(daten)
    return kopf + b"".join(bilder.values())


if __name__ == "__main__":
    bild = svg()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        for name, motiv in (("app.ico", bild), ("app_neu.ico", mit_punkt(bild))):
            (HIER / "pc_app" / name).write_bytes(ico({g: rastern(motiv, g, Path(t)) for g in GROESSEN}))
    (HIER / "pc_app/icon.svg").write_text(bild, encoding="utf-8", newline="\n")
    print("Fertig:", ", ".join(map(str, GROESSEN)))
