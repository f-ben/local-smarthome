"""Gemeinsames für alle Tests."""
import pytest


@pytest.fixture(autouse=True)
def _werkzeuge_nativ(monkeypatch, request):
    """Die Attrappen-Server in den Tests verstehen Werkzeuge. Ohne das schickte das lokale Gehirn vor der ersten
    Frage zwei Prüfanfragen (werkzeuge: auto) und verbrauchte damit die vorbereiteten Antworten.
    Tests der Prüfung selbst setzen die Markierung @pytest.mark.werkzeuge_pruefen."""
    if request.node.get_closest_marker("werkzeuge_pruefen"):
        return
    from assistent.gehirn import GehirnLokal

    monkeypatch.setattr(GehirnLokal, "_werkzeuge_pruefen", lambda self: "nativ")


@pytest.fixture(autouse=True)
def _suche_nach_wortliste(monkeypatch, request):
    """Vor jeder Antwort fragt das lokale Gehirn das Modell, ob es suchen muss. Das verbrauchte die vorbereiteten Antworten der
    Attrappen, deshalb gibt es hier keine Auskunft, und es gilt die Wortliste. Tests der Entscheidung selbst setzen die
    Markierung @pytest.mark.such_entscheid."""
    if request.node.get_closest_marker("such_entscheid"):
        return
    from assistent.gehirn import GehirnLokal

    monkeypatch.setattr(GehirnLokal, "_such_entscheid", lambda self, text: None)


@pytest.fixture(autouse=True)
def _echt_schalten(monkeypatch):
    """Ausgeliefert ist der Trockenmodus an. Die Tests prüfen das Schalten gegen Attrappen; test_schalten_ablauf.py stellt
    ihn für seine eigenen Tests wieder ein."""
    from assistent.config import STANDARD

    monkeypatch.setitem(STANDARD["homeassistant"], "trockenmodus", False)


@pytest.fixture(autouse=True)
def _alles_freigegeben(monkeypatch):
    """Ausgeliefert ist nichts freigegeben. Die Tests des Schaltens gehen von freigegebenen Geräten aus; test_freigaben.py und
    test_freigaben_ablauf.py stellen den echten Standard wieder ein."""
    from assistent import freigaben

    monkeypatch.setattr(freigaben, "GRUND", "erlaubt")


@pytest.fixture(autouse=True)
def _keine_registrierung_aus_dem_netz(monkeypatch):
    from assistent.werkzeuge import Werkzeuge

    monkeypatch.setattr(Werkzeuge, "_registrierung", lambda self, ids: {})


@pytest.fixture
def cfg(request, tmp_path):
    """Die Standardeinstellungen, geändert um CFG aus der Testdatei (falls vorhanden). Dateien landen im Testordner."""
    from assistent.config import STANDARD, _mischen

    c = _mischen(STANDARD, getattr(request.module, "CFG", {}))
    c["daten_ordner"] = c["stimmen_ordner"] = tmp_path
    return c


def pytest_configure(config):
    config.addinivalue_line("markers", "werkzeuge_pruefen: echte Prüfung, ob der Server Werkzeuge versteht")
    config.addinivalue_line("markers", "such_entscheid: das Modell entscheidet vorab wirklich, ob gesucht wird")
