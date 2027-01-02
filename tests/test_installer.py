"""oneclickinstall.sh und die Server-Skripte: läuft echt in bash, nur die Systembefehle sind nachgebaut."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from assistent.einrichten import adressen_eintragen, main

WURZEL = Path(__file__).resolve().parent.parent
GIT_BASH = Path("C:/Program Files/Git/bin/bash.exe")     # "bash" ist unter Windows oft nur der WSL-Platzhalter
BASH = (str(GIT_BASH) if GIT_BASH.exists() else None) if sys.platform == "win32" else shutil.which("bash")
SKRIPTE = ("install.sh", "web_einrichten.sh", "pipewire_einrichten.sh", "musik_einrichten.sh", "log_einrichten.sh",
           "searxng_einrichten.sh", "stt_server/einrichten_debian.sh")
brauchtbash = pytest.mark.skipif(not BASH, reason="braucht bash")

SUDO = """#!/bin/bash
while [[ "${1:-}" == -* ]]; do shift; done
[ $# -eq 0 ] || exec "$@"
"""
SYSTEMCTL = """#!/bin/bash
echo "systemctl $*" >> "$PROTOKOLL"
case "$1" in
  is-active) [[ " ${AKTIV:-} " == *" ${!#} "* ]] ;;
esac
"""


def _bash(attrappen: Path, *befehl) -> list[str]:
    """Attrappen erst in der Shell voranstellen: Git-Bash setzt seine eigenen Ordner sonst davor."""
    return [BASH, "-c", 'export PATH="$(cd "$0" && pwd):$PATH"; exec bash "$@"', attrappen.as_posix(), *befehl]


def _datei(pfad: Path, text: str):
    pfad.parent.mkdir(parents=True, exist_ok=True)
    pfad.write_text(text, encoding="utf-8", newline="\n")
    pfad.chmod(0o755)


class Pi:
    """Kopie des Projekts mit Attrappen statt der Einzelskripte; protokolliert, was aufgerufen wurde."""

    def __init__(self, tmp: Path):
        self.ordner, self.protokoll = tmp / "projekt", tmp / "protokoll.txt"
        shutil.copytree(WURZEL / "assistent", self.ordner / "assistent", ignore=shutil.ignore_patterns("__pycache__"))
        for datei in ("oneclickinstall.sh", "config.example.yaml"):
            shutil.copy(WURZEL / datei, self.ordner / datei)
        for skript in SKRIPTE:
            _datei(self.ordner / skript, f'#!/bin/bash\necho "{skript} $* token=${{HF_TOKEN:-}}" >> "$PROTOKOLL"\n'
                                         f'[[ " ${{KAPUTT:-}} " != *" {skript} "* ]]\n')
        with open(self.ordner / "install.sh", "a", encoding="utf-8", newline="\n") as f:
            f.write('[ -f config.yaml ] || cp config.example.yaml config.yaml\n')
        _datei(self.ordner / ".venv/bin/python", f'#!/bin/bash\nexec "{Path(sys.executable).as_posix()}" "$@"\n')
        self.bin = tmp / "bin"
        _datei(self.bin / "sudo", SUDO)
        _datei(self.bin / "systemctl", SYSTEMCTL)
        _datei(self.bin / "hostname", '#!/bin/bash\n[ "${1:-}" = -I ] && echo "192.168.1.50 " || echo pi\n')

    def __call__(self, *optionen, ram=3800, eingabe="", **umgebung):
        env = {**os.environ, "RAM_MB": str(ram),
               "PROTOKOLL": self.protokoll.as_posix(), "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1",
               "HF_TOKEN": "", "AKTIV": "local-smarthome-web", **umgebung}
        env.pop("WEB_PASSWORT", None)
        r = subprocess.run(_bash(self.bin, "oneclickinstall.sh", *optionen), cwd=self.ordner, env=env, input=eingabe.encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        return r.returncode, re.sub(r"\x1b\[[0-9;]*m", "", r.stdout.decode("utf-8"))

    @property
    def aufrufe(self) -> list[str]:
        zeilen = self.protokoll.read_text(encoding="utf-8").splitlines() if self.protokoll.exists() else []
        return [z.split(" token=")[0].strip() for z in zeilen if not z.startswith("systemctl")]

    @property
    def config(self) -> dict:
        return yaml.safe_load((self.ordner / "config.yaml").read_text(encoding="utf-8"))


@pytest.fixture
def pi(tmp_path):
    return Pi(tmp_path)


GERAET = ["install.sh", "web_einrichten.sh", "pipewire_einrichten.sh", "musik_einrichten.sh", "log_einrichten.sh"]
PARAKEET, VOSK, PHONON, SUCHE = ("stt_server/einrichten_debian.sh --parakeet", "stt_server/einrichten_debian.sh --vosk",
                                 "stt_server/einrichten_debian.sh --sprachausgabe", "searxng_einrichten.sh")
ALLE_AKTIV = "local-smarthome-web local-smarthome-sprachausgabe"


@brauchtbash
def test_installiert_alles_und_traegt_adressen_ein(pi):
    code, text = pi("--ja", HF_TOKEN="hf_test", AKTIV=ALLE_AKTIV)
    assert code == 0, text
    assert pi.aufrufe == [*GERAET, PARAKEET, PHONON, SUCHE]
    assert "token=hf_test" in pi.protokoll.read_text(encoding="utf-8") and "hf_test" not in text
    c = pi.config
    assert (c["stt"]["anbieter"], c["stt"]["server_url"]) == ("server", "http://127.0.0.1:8190/v1")
    assert (c["tts"]["engine"], c["tts"]["server_url"]) == ("server", "http://127.0.0.1:8191/v1")
    assert c["websuche"]["searxng_url"] == "http://127.0.0.1:8988"
    assert "http://192.168.1.50\n" in text and "Passwort:" in text
    assert (pi.ordner / "daten" / "web_passwort").exists()


@brauchtbash
def test_ohne_token_bleibt_piper(pi):
    code, text = pi("--ja")
    assert code == 0 and PHONON in pi.aufrufe
    assert pi.config["tts"]["engine"] == "piper" and "wartet auf den HuggingFace-Token" in text


@brauchtbash
def test_wenig_speicher_laesst_weg_und_sagt_wie_es_geht(pi):
    code, text = pi("--ja", ram=906)
    assert code == 0 and pi.aufrufe == GERAET
    assert "--nur spracherkennung" in text and "versteht der Assistent nichts" in text
    assert pi.config["stt"]["anbieter"] == "groq"


@brauchtbash
def test_ausdruecklicher_wunsch_ohne_speicher_bricht_vorher_ab(pi):
    code, text = pi("--ja", "--spracherkennung=hier", ram=906)
    assert code == 1 and "Zu wenig Arbeitsspeicher" in text and not pi.aufrufe


@brauchtbash
def test_ausgelagerte_dienste_werden_nur_eingetragen(pi):
    code, text = pi("--ja", "--spracherkennung=192.168.1.10", "--sprachausgabe=http://vm:9000/v1", "--websuche=aus", ram=906)
    assert code == 0, text
    assert pi.aufrufe == GERAET
    c = pi.config
    assert c["stt"]["server_url"] == "http://192.168.1.10:8190/v1" and c["stt"]["anbieter"] == "server"
    assert c["tts"]["server_url"] == "http://vm:9000/v1" and c["tts"]["engine"] == "server"


@brauchtbash
def test_nur_ein_dienst_auf_anderem_server(pi):
    code, text = pi("--ja", "--nur", "spracherkennung,websuche")
    assert code == 0, text
    assert pi.aufrufe == [PARAKEET, SUCHE]                   # nichts vom Gerät, auch keine config.yaml
    assert not (pi.ordner / "config.yaml").exists()
    assert "http://192.168.1.50:8190/v1" in text and "http://192.168.1.50:8988" in text


@brauchtbash
def test_vorhandene_config_bleibt(pi):
    eigene = "stt:\n  anbieter: vosk\n"
    (pi.ordner / "config.yaml").write_text(eigene, encoding="utf-8")
    code, text = pi("--ja", AKTIV=ALLE_AKTIV)
    assert code == 0 and (pi.ordner / "config.yaml").read_text(encoding="utf-8") == eigene
    assert "config.yaml bleibt, wie sie ist" in text


@brauchtbash
def test_fehlschlag_wird_gemeldet_und_nicht_eingetragen(pi):
    code, text = pi("--ja", KAPUTT="stt_server/einrichten_debian.sh musik_einrichten.sh")
    assert code == 1 and SUCHE in pi.aufrufe                 # der Rest läuft weiter
    assert "nicht alles hat geklappt" in text and "Musik vom NAS (musik_einrichten.sh)" in text.split("Fehlgeschlagen")[1]
    assert pi.config["stt"]["server_url"] == "" and pi.config["websuche"]["searxng_url"] == "http://127.0.0.1:8988"


@brauchtbash
def test_rueckfragen(pi):
    # Spracherkennung: ungültige Zahl, dann Server; Stimme: weglassen; Suche: Vorgabe (hier); bestätigen
    code, text = pi(ram=1900, eingabe="9\n2\nboese adresse;rm\n2\n192.168.1.10\n3\n\n\n", FRAGEN="ja")
    assert code == 0, text
    assert "eine der Zahlen" in text and "keine gültige Adresse" in text
    assert pi.aufrufe == [*GERAET, SUCHE] and pi.config["stt"]["server_url"] == "http://192.168.1.10:8190/v1"


@brauchtbash
def test_rueckfragen_nein_installiert_nichts(pi):
    code, text = pi(eingabe="4\n3\n3\nn\n", FRAGEN="ja")
    assert code == 0 and "mit Vosk" in text and "Nichts installiert" in text and not pi.aufrufe


@brauchtbash
@pytest.mark.parametrize("optionen", [("--quatsch",), ("--nur", "quatsch"), ("--nur",), ("--websuche=vosk",),
                                      ("--spracherkennung=",), ("--nur=websuche", "--sprachausgabe=aus"),
                                      ("--websuche=ftp://x",)])
def test_falsche_optionen(pi, optionen):
    code, _ = pi("--ja", *optionen)
    assert code == 1 and not pi.aufrufe


@brauchtbash
def test_plan_und_uebersicht_aendern_nichts(pi):
    code, text = pi("--plan")
    assert code == 0 and "Spracherkennung (Parakeet): hier installieren" in text
    code, text = pi("--uebersicht")
    assert code == 0 and not pi.aufrufe
    for skript in SKRIPTE:
        assert skript in text


# ---------------------------------------------------------------- log_einrichten.sh

class Log:
    """log_einrichten.sh mit /etc und /var unter tmp; journald ist nachgebaut und speichert nur, wenn es so eingestellt ist."""

    def __init__(self, tmp: Path):
        self.wurzel, self.skript, self.protokoll, self.bin = tmp / "wurzel", tmp / "log_einrichten.sh", tmp / "p.txt", tmp / "bin"
        self.datei = self.wurzel / "etc/systemd/journald.conf.d/90-local-smarthome.conf"
        text = (WURZEL / "log_einrichten.sh").read_text(encoding="utf-8")
        _datei(self.skript, re.sub(r"(?m)^(ORDNER|DATEI)=/", rf"\1={self.wurzel.as_posix()}/", text))
        self.wurzel.mkdir()
        merken = '#!/bin/bash\necho "$(basename "$0") $*" >> "$PROTOKOLL"\n'
        _datei(self.bin / "sudo", SUDO)
        for name in ("systemctl", "systemd-tmpfiles"):
            _datei(self.bin / name, merken)
        _datei(self.bin / "journalctl", merken + f'''cd "{self.wurzel.as_posix()}"
if [ "$1" = --flush ] && [ -z "${{KAPUTT:-}}" ] && grep -q "^Storage=persistent" etc/systemd/journald.conf.d/*; then
  mkdir -p var/log/journal/abc; touch var/log/journal/abc/system.journal
fi
''')
        _datei(self.bin / "findmnt", '#!/bin/bash\necho "${DATEISYSTEM:-ext4}"\n')
        _datei(self.bin / "df", '#!/bin/bash\nprintf "Kopf\\n/dev/root 30000 1000 %s 4%% /\\n" "${FREI_MB:-20000}"\n')

    def __call__(self, *optionen, **umgebung):
        env = {**os.environ, "PROTOKOLL": self.protokoll.as_posix(), "WARTEN": "0", **umgebung}
        r = subprocess.run(_bash(self.bin, self.skript.as_posix(), *optionen), env=env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        return r.returncode, r.stdout.decode("utf-8")

    @property
    def einstellung(self) -> list[str]:
        return self.datei.read_text(encoding="utf-8").splitlines()[1:]


@pytest.fixture
def log(tmp_path):
    return Log(tmp_path)


@brauchtbash
def test_log_dauerhaft_mit_groessengrenze(log):
    code, text = log()
    assert code == 0 and "dauerhaft gespeichert, höchstens 200 MB" in text and "!!" not in text, text
    assert log.einstellung == ["[Journal]", "Storage=persistent", "SystemMaxUse=200M"]
    protokoll = log.protokoll.read_text(encoding="utf-8")
    assert protokoll.index("systemctl restart systemd-journald") < protokoll.index("journalctl --flush")
    assert "local-smarthome" not in protokoll                # der Assistent läuft weiter


@brauchtbash
def test_log_neuer_lauf_behaelt_die_grenze(log):
    assert log("--groesse", "500")[0] == 0 and "SystemMaxUse=500M" in log.einstellung
    assert log()[0] == 0 and "SystemMaxUse=500M" in log.einstellung
    assert log("--groesse=100")[0] == 0 and log.einstellung.count("SystemMaxUse=100M") == 1 and len(log.einstellung) == 3


@brauchtbash
def test_log_ausschalten_und_status(log):
    assert "nicht eingerichtet" in log("--status")[1] and not log.datei.exists()
    log()
    assert "höchstens 200 MB" in log("--status")[1]
    code, text = log("--aus")
    assert code == 0 and log.einstellung == ["[Journal]", "Storage=volatile"]
    assert (log.wurzel / "var/log/journal/abc/system.journal").exists() and "sudo rm -r" in text     # löscht nichts selbst
    assert "nicht eingerichtet" in log("--status")[1]


@brauchtbash
@pytest.mark.parametrize("optionen", [("--groesse", "10"), ("--groesse", "9999"), ("--groesse", "200M"), ("--groesse", "0200"),
                                      ("--groesse",), ("--groesse=",), ("--quatsch",)])
def test_log_falsche_optionen_aendern_nichts(log, optionen):
    code, text = log(*optionen)
    assert code == 1 and "FEHLER" in text and not log.datei.exists() and not log.protokoll.exists()


@brauchtbash
def test_log_warnt_und_meldet_fehlschlag(log):
    code, text = log(DATEISYSTEM="tmpfs", FREI_MB="120")
    assert code == 0 and "nicht auf der Speicherkarte" in text and "Nur noch 120 MB frei" in text
    shutil.rmtree(log.wurzel / "var")
    code, text = log(KAPUTT="ja")
    assert code == 1 and "kam kein Log an" in text


# ---------------------------------------------------------------- Server-Skripte

def _server_skript(tmp: Path, skript: str, *optionen, **umgebung):
    """Führt das Skript mit /etc und /opt unter tmp aus; apt, pip, docker und systemctl sind Attrappen."""
    wurzel, ordner = tmp / "wurzel", tmp / "server"
    text = (WURZEL / skript).read_text(encoding="utf-8")
    text = re.sub(r'(?<![\w.}])/(etc/(?!searxng)|opt/)', f"{wurzel.as_posix()}/\\1", text)
    _datei(ordner / Path(skript).name, text)
    for datei in ("server.py", "tts_server.py"):
        shutil.copy(WURZEL / "stt_server" / datei, ordner)
    (wurzel / "etc/systemd/system").mkdir(parents=True, exist_ok=True)
    (wurzel / "opt").mkdir(exist_ok=True)
    b = tmp / "bin"
    merken = '#!/bin/bash\necho "$(basename "$0") $*" >> "$PROTOKOLL"\n'
    for name in ("apt-get", "docker", "systemctl", "pip"):
        _datei(b / name, merken)
    _datei(b / "id", "#!/bin/bash\necho 0\n")
    _datei(b / "hostname", '#!/bin/bash\necho "192.168.1.60 "\n')
    _datei(b / "curl", '#!/bin/bash\necho \'{"results": []}\'\n')
    _datei(b / "python3", '#!/bin/bash\nmkdir -p "$3/bin"; cp "$(dirname "$0")/pip" "$3/bin/pip"\n')
    env = {**os.environ, "HF_TOKEN": "",
           "PROTOKOLL": (tmp / "p.txt").as_posix(), **umgebung}
    r = subprocess.run(_bash(b, Path(skript).name, *optionen), cwd=ordner, env=env, stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
    return r.returncode, r.stdout.decode("utf-8"), wurzel / "etc", (tmp / "p.txt").read_text(encoding="utf-8")


@brauchtbash
def test_sprachserver_nur_gewaehlte_dienste(tmp_path):
    code, text, etc, protokoll = _server_skript(tmp_path, "stt_server/einrichten_debian.sh", "--vosk")
    assert code == 0, text
    units = sorted(p.name for p in (etc / "systemd/system").iterdir())
    assert units == ["local-smarthome-spracherkennung.service"]
    unit = (etc / "systemd/system" / units[0]).read_text(encoding="utf-8")
    assert "--motor ${STT_MOTOR} --port ${STT_PORT}" in unit
    werte = (etc / "local-smarthome-sprachserver.env").read_text(encoding="utf-8")
    assert "STT_MOTOR=vosk" in werte and "STT_PORT=8190" in werte
    assert "restart local-smarthome-spracherkennung" in protokoll and "sprachausgabe" not in protokoll
    assert "http://192.168.1.60:8190/v1" in text


@brauchtbash
def test_sprachserver_ohne_option_beides_und_token_bleibt(tmp_path):
    skript = "stt_server/einrichten_debian.sh"
    code, text, etc, protokoll = _server_skript(tmp_path, skript)
    assert code == 0 and "startet aber erst mit HF_TOKEN" in text
    assert "restart local-smarthome-spracherkennung" in protokoll and "restart local-smarthome-sprachausgabe" not in protokoll
    code, text, etc, protokoll = _server_skript(tmp_path, skript, HF_TOKEN="hf_eins")
    assert code == 0 and "restart local-smarthome-sprachausgabe" in protokoll and "hf_eins" not in text
    _server_skript(tmp_path, skript, HF_TOKEN="hf_zwei")
    assert "HF_TOKEN=hf_eins\n" in (etc / "local-smarthome-sprachserver.env").read_text(encoding="utf-8")


@brauchtbash
def test_sprachserver_ergaenzt_fehlenden_motor(tmp_path):
    """Regression: ohne STT_MOTOR in einer vorhandenen Datei startete die Spracherkennung mit leerem --motor."""
    datei = tmp_path / "wurzel/etc/local-smarthome-sprachserver.env"
    datei.parent.mkdir(parents=True)
    datei.write_text("STT_PORT=9001\n", encoding="utf-8", newline="\n")
    code, text, _, _ = _server_skript(tmp_path, "stt_server/einrichten_debian.sh", "--vosk")
    werte = datei.read_text(encoding="utf-8")
    assert code == 0 and "STT_PORT=9001" in werte and werte.count("STT_MOTOR=") == 1 and "STT_MOTOR=vosk" in werte
    assert ":9001/v1" in text


@brauchtbash
def test_searxng_einstellungen_und_neustart(tmp_path):
    code, text, etc, protokoll = _server_skript(tmp_path, "searxng_einrichten.sh")
    assert code == 0, text
    datei = etc / "local-smarthome-searxng/settings.yml"
    s = yaml.safe_load(datei.read_text(encoding="utf-8"))
    assert s["use_default_settings"] is True and s["search"]["formats"] == ["html", "json"]
    assert len(s["server"]["secret_key"]) == 64 and "-p 8988:8080" in protokoll
    vorher = datei.read_text(encoding="utf-8")
    assert _server_skript(tmp_path, "searxng_einrichten.sh")[0] == 0 and datei.read_text(encoding="utf-8") == vorher


def test_getrennt_vom_heutigen_sprachserver():
    """Dienste, Pfade und Ports dürfen dem heutigen Assistenten nicht in die Quere kommen."""
    text = (WURZEL / "stt_server/einrichten_debian.sh").read_text(encoding="utf-8")
    for alt in ("/opt/sprachserver", "/etc/sprachserver", "/var/lib/sprachserver", "system/sprachausgabe",
                "system/spracherkennung", "8090", "8091"):
        assert alt not in text


def test_adressen_eintragen_behaelt_kommentare(tmp_path):
    datei = tmp_path / "config.yaml"
    datei.write_text("stt:\n  anbieter: groq   # Kommentar\n  server_url: \"\"\ntts:\n  engine: piper\n", encoding="utf-8")
    assert main(["--spracherkennung", "http://a:8190/v1"], datei) == 0
    text = datei.read_text(encoding="utf-8")
    assert yaml.safe_load(text) == {"stt": {"anbieter": "server", "server_url": "http://a:8190/v1"}, "tts": {"engine": "piper"}}
    assert "# Kommentar" in text and "groq" in (tmp_path / "config.yaml.vorher").read_text(encoding="utf-8")
    assert adressen_eintragen(text, {"websuche": ""}) == text


def test_doku_nennt_jeden_dienst_und_jedes_skript():
    doku = (WURZEL / "docs/INSTALLATION.md").read_text(encoding="utf-8")
    for begriff in (*SKRIPTE, "oneclickinstall.sh", "local-smarthome-web", "local-smarthome-spracherkennung",
                    "local-smarthome-sprachausgabe", "local-smarthome-searxng", "bt-agent", "| 80 |", "8190", "8191", "8988",
                    "--nur spracherkennung"):
        assert begriff in doku, begriff


def test_alter_projektname_kommt_nicht_mehr_vor():
    """Regression: „Wohnzimmer-Assistent“ blieb beim Umbenennen in Doku, Diensten und Bluetooth-Namen stehen."""
    dateien = [p for p in WURZEL.glob("*") if p.suffix in (".md", ".sh", ".service") or p.name == "config.example.yaml"]
    dateien += [*WURZEL.glob("docs/*.md"), *WURZEL.glob("hardware/**/*.md"), *WURZEL.glob("assistent/**/*.py"),
                WURZEL / "assistent/web/seite.html", *WURZEL.glob("stt_server/*.*")]
    alt = re.compile(r"wohnzimmer[-_ ]assistent", re.I)
    # CLAUDE.md nennt den Ordner des Vorgängers, weil dort nichts geändert werden darf
    treffer = [p.name for p in dateien if p.name != "CLAUDE.md" and alt.search(p.read_text(encoding="utf-8"))]
    assert len(dateien) > 40 and not treffer


ALTE_CONFIG = """# meine Datei
audio:
  # Karte am USB-Anschluss
  system: alsa        # alsa oder pipewire
  eingang: "plughw:CARD=Series,DEV=0"
  lautstaerke: 40

stt:
  anbieter: groq   # bleibt
bluetooth:
  name: Küche
  empfaenger: false
"""


@pytest.mark.parametrize("vorher", [ALTE_CONFIG, "stt:\n  anbieter: groq\n", "audio:\n  system: alsa\nbluetooth:\n  name: Bad", None],
                         ids=["eigene", "ohne Abschnitte", "ohne Zeilenende", "Vorlage"])
def test_pipewire_skript_stellt_die_config_um(tmp_path, vorher):
    """Der Python-Teil aus Schritt 7 des Skripts: vier Werte ändern, alles andere samt Kommentaren behalten."""
    vorher = vorher or (WURZEL / "config.example.yaml").read_text(encoding="utf-8")
    datei = tmp_path / "config.yaml"
    datei.write_text(vorher, encoding="utf-8")
    skript = (WURZEL / "pipewire_einrichten.sh").read_text(encoding="utf-8").split('echo "== 7/7')[1]
    programm = re.search(r"<<'PY'\n(.*?)^PY$", skript, re.S | re.M).group(1)
    for _ in range(2):                                       # mehrfach ausführbar
        subprocess.run([sys.executable, "-"], input=programm.encode(), cwd=tmp_path, check=True,
                       env={**os.environ, "PYTHONPATH": str(WURZEL), "PYTHONUTF8": "1"})
        nachher = datei.read_text(encoding="utf-8")
        soll = yaml.safe_load(vorher)
        soll.setdefault("audio", {}).update(system="pipewire", eingang="default", ausgang="default")
        soll.setdefault("bluetooth", {})["empfaenger"] = True
        assert yaml.safe_load(nachher) == soll
    for zeile in vorher.splitlines():
        if zeile.lstrip().startswith("#"):
            assert zeile in nachher
