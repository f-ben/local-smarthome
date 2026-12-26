"""Das Gehirn: Gespräch mit Claude (inkl. Websuche) oder einem lokalen, OpenAI-kompatiblen Server. Hier wird nur ausgewählt, der Code
steht in gehirn_*.py (Übersicht: docs/ARCHITEKTUR.md)."""
from __future__ import annotations

from .gehirn_claude import Gehirn
from .gehirn_lokal import GehirnLokal, GehirnOpenAI
from .werkzeuge import Werkzeuge


def gehirn_erstellen(cfg: dict, werkzeuge: Werkzeuge):
    wahl = cfg.get("gehirn", "claude")
    if wahl == "lokal":
        return GehirnLokal(cfg, werkzeuge)
    if wahl == "openai":
        return GehirnOpenAI(cfg, werkzeuge)
    return Gehirn(cfg, werkzeuge)
