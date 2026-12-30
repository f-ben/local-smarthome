"""Startet die Windows-App (ohne Konsolenfenster). Vorher einmal windows\\einrichten.ps1 ausführen."""
import sys
from pathlib import Path

hier = Path(__file__).resolve().parent
sys.path[:0] = [str(hier), str(hier.parent)]        # pc_app liegt hier, assistent (Musik, Suche, Radio) darüber

from pc_app.app import main  # noqa: E402

main()
