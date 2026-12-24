"""Trägt die Adressen der Dienste (Spracherkennung, Sprachausgabe, Websuche) in config.yaml ein.

    python -m assistent.einrichten --spracherkennung http://127.0.0.1:8190/v1 --websuche http://127.0.0.1:8988

Ruft oneclickinstall.sh auf, wenn es config.yaml gerade neu angelegt hat. Kommentare und Reihenfolge bleiben, der alte
Stand liegt danach in config.yaml.vorher."""
from __future__ import annotations

import argparse
from pathlib import Path

from .config import yaml_laden
from .web.modelle import yaml_wert_setzen

# Dienst → (Abschnitt, Schlüssel, Wert); None = die Adresse
FELDER = {
    "spracherkennung": (("stt", "anbieter", "server"), ("stt", "server_url", None)),
    "sprachausgabe": (("tts", "engine", "server"), ("tts", "server_url", None)),
    "websuche": (("websuche", "anbieter", "searxng, duckduckgo"), ("websuche", "searxng_url", None)),
}


def adressen_eintragen(text: str, adressen: dict[str, str]) -> str:
    """config.yaml-Text mit den Adressen; Dienste ohne Adresse bleiben unverändert."""
    for dienst, adresse in adressen.items():
        for abschnitt, schluessel, wert in FELDER[dienst] if adresse else ():
            text = yaml_wert_setzen(text, abschnitt, schluessel, wert or adresse)
    yaml_laden(text)      # wirft, falls das Ergebnis kein gültiges YAML wäre – dann wird nichts geschrieben
    return text


def main(argumente: list[str] | None = None, datei: Path | None = None) -> int:
    p = argparse.ArgumentParser(description="Adressen der Dienste in config.yaml eintragen")
    for dienst in FELDER:
        p.add_argument(f"--{dienst}", default="", metavar="ADRESSE")
    adressen = vars(p.parse_args(argumente))
    datei = datei or Path(__file__).resolve().parent.parent / "config.yaml"
    alt = datei.read_text(encoding="utf-8")
    neu = adressen_eintragen(alt, adressen)
    if neu != alt:
        datei.with_name("config.yaml.vorher").write_text(alt, encoding="utf-8")
        datei.write_text(neu, encoding="utf-8")
    for dienst, adresse in adressen.items():
        if adresse:
            print(f"{dienst}: {adresse}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
