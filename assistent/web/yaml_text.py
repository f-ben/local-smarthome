"""config.yaml als Text ändern: Abschnitte finden, ohne Kommentare und Reihenfolge anzufassen."""
from __future__ import annotations

import re


def abschnitt(zeilen: list[str], name: str) -> tuple[int, int] | None:
    """(Zeile mit „name:“, erste Zeile hinter dem Abschnitt) oder None. Kommentare am linken Rand gehören noch dazu."""
    kopf = next((i for i, z in enumerate(zeilen) if re.match(rf"^{re.escape(name)}:\s*(#.*)?$", z)), None)
    if kopf is None:
        return None
    return kopf, next((i for i in range(kopf + 1, len(zeilen)) if zeilen[i].strip() and not zeilen[i][0].isspace()
                       and not zeilen[i].lstrip().startswith("#")), len(zeilen))


def einrueckung(zeilen: list[str], kopf: int, ende: int) -> str:
    """So weit ist der erste Eintrag des Abschnitts eingerückt; ist er leer, zwei Leerzeichen."""
    return next((re.match(r"^(\s+)", zeilen[i]).group(1) for i in range(kopf + 1, ende)
                 if zeilen[i].strip() and not zeilen[i].lstrip().startswith("#")), "  ")
