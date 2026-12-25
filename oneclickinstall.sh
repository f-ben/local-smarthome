#!/usr/bin/env bash
# Installiert local-smarthome komplett: den Assistenten und auf Wunsch die Dienste, die er braucht. Spracherkennung,
# Sprachausgabe und Websuche können hier laufen oder auf einem anderen Rechner im Heimnetz – das Skript fragt danach.
#
#   bash oneclickinstall.sh                 alles auf diesem Gerät, mit Rückfragen
#   bash oneclickinstall.sh --uebersicht    zeigt alle Dienste: wofür, welches Skript, wo möglich, was hier läuft
#   bash oneclickinstall.sh --plan          zeigt nur, was installiert würde
#
# Einen Dienst auf einem anderen Server installieren (dort ausführen, das Projekt vorher dorthin kopieren):
#   bash oneclickinstall.sh --nur spracherkennung            auch mehrere: --nur spracherkennung,websuche
#
# Ohne Rückfragen, z. B. mit Spracherkennung auf einem anderen Server:
#   bash oneclickinstall.sh --ja --spracherkennung=http://192.168.1.10:8190/v1 --sprachausgabe=hier --websuche=aus
#
#   --spracherkennung=  hier (Parakeet) | vosk (hier, kleines Modell) | Adresse | aus
#   --sprachausgabe=    hier (Phonon) | Adresse | aus        (ohne: Piper spricht direkt auf dem Gerät)
#   --websuche=         hier (SearXNG) | Adresse | aus       (ohne: DuckDuckGo)
#
# Mehrfach ausführbar: vorhandenes Passwort, config.yaml und .env bleiben unangetastet.
# Umgebungsvariablen: WEB_PASSWORT (mind. 7 Zeichen, sonst zufällig), HF_TOKEN (für Phonon),
#                     WAKEWORD, STIMME, EINGANG_KARTE, AUSGANG_KARTE (gehen an install.sh).
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"
PY="$DIR/.venv/bin/python"

schritt() { printf '\n\033[1;36m######## %s\033[0m\n' "$*"; }
warnung() { printf '\033[1;33m!!  %s\033[0m\n' "$*"; }
abbruch() { printf '\033[1;31mFEHLER: %s\033[0m\n' "$*" >&2; exit 1; }
als_root() { if [ "$(id -u)" -eq 0 ]; then "$@"; else sudo --preserve-env=HF_TOKEN "$@"; fi; }

# ---------------------------------------------------------------- Dienste
DIENSTE="spracherkennung sprachausgabe websuche"      # diese drei lassen sich auslagern
declare -A TITEL=([spracherkennung]="Spracherkennung (Parakeet)" [sprachausgabe]="Sprachausgabe (Phonon)"
                  [websuche]="Websuche (SearXNG)")
declare -A WOFUER=([spracherkennung]="macht aus dem Gesprochenen Text"
                   [sprachausgabe]="natürlichere Stimme; ohne sie spricht Piper direkt auf dem Gerät"
                   [websuche]="eigene Suchmaschine; ohne sie sucht der Assistent über DuckDuckGo")
declare -A PORT=([spracherkennung]=8190 [sprachausgabe]=8191 [websuche]=8988)
declare -A PFAD=([spracherkennung]=/v1 [sprachausgabe]=/v1 [websuche]="")
# Arbeitsspeicher in MB, grob geschätzt und aufgerundet
declare -A BEDARF=([system]=300 [geraet]=500 [parakeet]=2000 [vosk]=300 [sprachausgabe]=500 [websuche]=400)
declare -A WAHL=()      # hier | vosk | aus | Adresse

ram_mb() { if [ -n "${RAM_MB:-}" ]; then echo "$RAM_MB"; else awk '/^MemTotal:/ {print int($2/1024)}' /proc/meminfo; fi; }

zustand() {   # systemd-Dienst → läuft hier / nicht hier
  if systemctl is-active --quiet "$1" 2>/dev/null; then echo "läuft hier"; else echo "läuft hier nicht"; fi
}

uebersicht() {
  local searxng="läuft hier nicht"
  if command -v docker >/dev/null && { docker ps --format '{{.Names}}' 2>/dev/null || sudo -n docker ps --format '{{.Names}}' 2>/dev/null; } | grep -qx local-smarthome-searxng; then
    searxng="läuft hier"
  fi
  cat <<EOF

AUF DEM GERÄT MIT MIKROFON UND LAUTSPRECHER (nicht auslagerbar)

  Assistent        hört zu, versteht, schaltet, antwortet; Piper als Stimme
                   install.sh · Dienst local-smarthome · $(zustand local-smarthome)
  Webinterface     Einstellungen, Logs, Updates, Zugang für die Handy-App (Port 80)
                   web_einrichten.sh · Dienst local-smarthome-web · $(zustand local-smarthome-web)
  Ton, Bluetooth   Bluetooth-Boxen, Handy als Musikquelle
                   pipewire_einrichten.sh · PipeWire und Dienst bt-agent · $(zustand bt-agent)
  Musik            spielt Musik vom NAS
                   musik_einrichten.sh · kein eigener Dienst, der Assistent spielt sie ab

HIER ODER AUF EINEM ANDEREN SERVER

  Spracherkennung  ${WOFUER[spracherkennung]} (Port ${PORT[spracherkennung]}, etwa 2 GB RAM)
                   stt_server/einrichten_debian.sh --parakeet · Dienst local-smarthome-spracherkennung · $(zustand local-smarthome-spracherkennung)
  Sprachausgabe    ${WOFUER[sprachausgabe]} (Port ${PORT[sprachausgabe]})
                   stt_server/einrichten_debian.sh --sprachausgabe · Dienst local-smarthome-sprachausgabe · $(zustand local-smarthome-sprachausgabe)
  Websuche         ${WOFUER[websuche]} (Port ${PORT[websuche]})
                   searxng_einrichten.sh · Docker-Container local-smarthome-searxng · $searxng

  Auf dem anderen Server ausführen:  bash oneclickinstall.sh --nur spracherkennung

WIRD NICHT INSTALLIERT, NUR EINGETRAGEN

  KI-Modell        versteht Fragen und wählt Werkzeuge; eigener Rechner, meist mit Grafikkarte
                   (llama.cpp, Unsloth, Ollama, vLLM …) oder Cloud · Webinterface → Einstellungen → KI-Agent
  Home Assistant   schaltet die Geräte · Webinterface → System → config.yaml (Adresse) und Schlüssel (HA_TOKEN)

EOF
}

# Adresse vervollständigen: 192.168.1.10 → http://192.168.1.10:8190/v1
adresse() {   # dienst eingabe
  local a="${2%/}" rest
  case "$a" in http://*|https://*) ;; *://*) return 1 ;; *) a="http://$a" ;; esac
  [[ "$a" =~ ^https?://[A-Za-z0-9._-]+(:[0-9]+)?(/[A-Za-z0-9._/-]*)?$ ]] || return 1
  rest="${a#*://}"
  if [[ "$rest" != *[:/]* && "$a" == http://* ]]; then a="$a:${PORT[$1]}"; fi
  if [[ "${a#*://}" != */* ]]; then a="$a${PFAD[$1]}"; fi
  echo "$a"
}

bedarf() {   # dienst wahl → MB, die er hier braucht
  case "$1:$2" in
    spracherkennung:hier) echo "${BEDARF[parakeet]}" ;;
    spracherkennung:vosk) echo "${BEDARF[vosk]}" ;;
    *:hier) echo "${BEDARF[$1]}" ;;
    *) echo 0 ;;
  esac
}

belegt() {   # was nach der bisherigen Auswahl gebraucht wird
  local summe="${BEDARF[system]}" d
  [ "$GERAET" = nein ] || summe=$((summe + BEDARF[geraet]))
  for d in $DIENSTE; do summe=$((summe + $(bedarf "$d" "${WAHL[$d]:-}"))); done
  echo "$summe"
}

passt() { [ $(( $(belegt) + $(bedarf "$1" "$2") )) -le "$RAM" ]; }

waehlen() {   # dienst wert – prüft und merkt sich die Wahl
  local a
  case "$2" in
    aus) WAHL[$1]=aus ;;
    hier|parakeet|vosk)
      local w="$2"
      [ "$w" != parakeet ] || w=hier
      [ "$w" = hier ] || [ "$1" = spracherkennung ] || { echo "$2 gibt es nur bei der Spracherkennung." >&2; return 1; }
      passt "$1" "$w" || {
        echo "Zu wenig Arbeitsspeicher für ${TITEL[$1]}: dieses Gerät hat $RAM MB, nötig wären etwa $(( $(belegt) + $(bedarf "$1" "$w") )) MB." >&2
        echo "Auf einem anderen Rechner installieren: bash oneclickinstall.sh --nur $1" >&2
        return 1
      }
      WAHL[$1]=$w ;;
    *) a="$(adresse "$1" "$2")" || { echo "Das ist keine gültige Adresse: $2" >&2; return 1; }
       WAHL[$1]=$a ;;
  esac
}

fragen() {   # dienst – Auswahl im Terminal
  local d="$1" antwort vorgabe=1 ziel
  passt "$d" hier || vorgabe=2
  printf '\n\033[1;37m%s\033[0m – %s\n' "${TITEL[$d]}" "${WOFUER[$d]}"
  if [ "$vorgabe" = 1 ]; then
    echo "  1) hier installieren"
  else
    echo "  1) hier installieren – nicht möglich, zu wenig Arbeitsspeicher ($RAM MB)"
  fi
  echo "  2) läuft auf einem anderen Server (Adresse eingeben)"
  echo "  3) weglassen, später im Webinterface einstellen"
  [ "$d" != spracherkennung ] || echo "  4) hier mit Vosk – braucht wenig Speicher, versteht aber deutlich schlechter"
  while true; do
    read -rp "Auswahl [$vorgabe]: " antwort || abbruch "Keine Eingabe. Ohne Rückfragen: --ja"
    case "${antwort:-$vorgabe}" in
      1) if waehlen "$d" hier; then return; fi ;;
      2) echo "  Noch nicht installiert? Auf dem anderen Server ausführen: bash oneclickinstall.sh --nur $d"
         read -rp "  Adresse, z. B. 192.168.1.10 (leer = zurück): " ziel || abbruch "Keine Eingabe. Ohne Rückfragen: --ja"
         if [ -n "$ziel" ] && waehlen "$d" "$ziel"; then echo "  → ${WAHL[$d]}"; return; fi ;;
      3) WAHL[$d]=aus; return ;;
      4) if [ "$d" = spracherkennung ] && waehlen "$d" vosk; then return; fi ;;
      *) echo "Bitte eine der Zahlen eingeben." ;;
    esac
  done
}

beschreiben() {   # dienst → was mit ihm passiert
  case "${WAHL[$1]:-}" in
    hier) echo "hier installieren" ;;
    vosk) echo "hier installieren, mit Vosk statt Parakeet" ;;
    aus) echo "weglassen" ;;
    "") echo "nicht Teil dieses Laufs" ;;
    *) echo "anderer Server: ${WAHL[$1]}" ;;
  esac
}

# ---------------------------------------------------------------- Optionen
GERAET=ja
JA=nein
NUR_PLAN=nein
declare -A VORGABE=()
while [ $# -gt 0 ]; do
  case "$1" in
    --uebersicht) uebersicht; exit 0 ;;
    --plan) NUR_PLAN=ja ;;
    --ja) JA=ja ;;
    --nur) [ $# -ge 2 ] || abbruch "--nur braucht einen Dienst: geraet, spracherkennung, sprachausgabe, websuche"
           NUR="$2"; shift ;;
    --nur=*) NUR="${1#*=}" ;;
    --spracherkennung=*|--sprachausgabe=*|--websuche=*)
      name="${1%%=*}"; name="${name#--}"
      [ -n "${1#*=}" ] || abbruch "--$name= braucht einen Wert: hier, aus oder eine Adresse"
      VORGABE[$name]="${1#*=}" ;;
    -h|--hilfe|--help) sed -n '2,/^set -euo/{/^set/d;s/^# \{0,1\}//;p}' "$0"; exit 0 ;;
    *) abbruch "Unbekannte Option: $1 (Hilfe: bash oneclickinstall.sh --hilfe)" ;;
  esac
  shift
done

RAM="$(ram_mb)"
FRAGEN="${FRAGEN:-nein}"                       # ja = auch ohne Terminal fragen (für Tests)
[ ! -t 0 ] || FRAGEN=ja
[ "$JA" = nein ] && [ "$NUR_PLAN" = nein ] || FRAGEN=nein

GEWAEHLT="$DIENSTE"
if [ -n "${NUR:-}" ]; then
  GERAET=nein
  GEWAEHLT=""
  for name in ${NUR//,/ }; do
    case " geraet $DIENSTE " in *" $name "*) ;; *) abbruch "Unbekannter Dienst bei --nur: $name (erlaubt: geraet $DIENSTE)" ;; esac
    if [ "$name" = geraet ]; then GERAET=ja; else GEWAEHLT="$GEWAEHLT $name"; VORGABE[$name]="${VORGABE[$name]:-hier}"; fi
  done
  for name in "${!VORGABE[@]}"; do
    case " $GEWAEHLT " in *" $name "*) ;; *) abbruch "--$name passt nicht zu --nur $NUR" ;; esac
  done
fi

# Erst was feststeht, dann der Rest: So zählt der Speicher der festen Wünsche schon mit
for name in $GEWAEHLT; do
  [ -z "${VORGABE[$name]:-}" ] || waehlen "$name" "${VORGABE[$name]}" || exit 1
done
for name in $GEWAEHLT; do
  [ -z "${WAHL[$name]:-}" ] || continue
  if [ "$FRAGEN" = ja ]; then
    fragen "$name"
  elif passt "$name" hier; then
    WAHL[$name]=hier
  else
    WAHL[$name]=aus
    warnung "${TITEL[$name]} passt nicht in den Arbeitsspeicher ($RAM MB) und wird weggelassen."
    warnung "Auf einem anderen Rechner installieren: bash oneclickinstall.sh --nur $name"
  fi
done

echo
echo "Das wird installiert ($RAM MB Arbeitsspeicher, davon etwa $(belegt) MB gebraucht):"
if [ "$GERAET" = ja ]; then echo "  Assistent, Webinterface, Ton/Bluetooth, Musik: hier installieren"; fi
for name in $GEWAEHLT; do echo "  ${TITEL[$name]}: $(beschreiben "$name")"; done
echo "  Alle Dienste erklärt: bash oneclickinstall.sh --uebersicht"
[ "$NUR_PLAN" = nein ] || exit 0

if [ "$FRAGEN" = ja ]; then
  read -rp "So installieren? [J/n] " antwort || antwort=n
  [[ ! "$antwort" =~ ^[nN] ]] || { echo "Nichts installiert."; exit 0; }
fi

# ---------------------------------------------------------------- Voraussetzungen
hier() { [ "${WAHL[$1]:-}" = hier ] || [ "${WAHL[$1]:-}" = vosk ]; }

if [ "$GERAET" = ja ]; then
  [ "$(id -u)" -ne 0 ] || abbruch "Nicht als root starten, sondern als normaler Nutzer (die Skripte rufen sudo selbst auf)."
  # Der Vorgänger braucht dasselbe Mikrofon und denselben Lautsprecher; er soll unberührt bleiben
  if systemctl cat assistent.service >/dev/null 2>&1; then
    abbruch "Auf diesem Gerät ist schon der Vorgänger (Dienst assistent) eingerichtet. Nimm für local-smarthome ein anderes Gerät oder eine zweite SD-Karte."
  fi
fi
for datei in install.sh web_einrichten.sh pipewire_einrichten.sh musik_einrichten.sh searxng_einrichten.sh stt_server/einrichten_debian.sh; do
  [ -f "$DIR/$datei" ] || abbruch "$datei fehlt im Ordner $DIR."
done

if [ "$(id -u)" -ne 0 ]; then
  command -v sudo >/dev/null || abbruch "sudo fehlt."
  # Sudo-Passwort einmal abfragen und im Hintergrund frisch halten, damit die Installation nicht mittendrin wartet
  sudo -v
  ( while true; do sudo -n true || exit; sleep 50; kill -0 "$$" || exit; done ) >/dev/null 2>&1 &
  HALTEN=$!
  trap 'kill "$HALTEN" 2>/dev/null || true' EXIT
fi

if hier sprachausgabe && [ -z "${HF_TOKEN:-}" ] && [ "$FRAGEN" = ja ] &&
   ! als_root grep -Eqs '^(HF_TOKEN|PHONON_MODELL)=.+' /etc/local-smarthome-sprachserver.env; then
  echo
  echo "Phonon braucht einen kostenlosen HuggingFace-Token (Typ „Read“, huggingface.co/settings/tokens)."
  echo "Vorher auf huggingface.co/gradium/phonon-40m-de den Bedingungen zustimmen."
  read -rsp "Token (leer = später eintragen, die Eingabe bleibt unsichtbar): " HF_TOKEN || HF_TOKEN=""
  echo
fi
export HF_TOKEN="${HF_TOKEN:-}"

FEHLER=()
ausfuehren() {   # titel befehl… – ein Fehlschlag stoppt den Rest nicht
  local titel="$1"; shift
  schritt "$titel"
  if ! "$@"; then
    FEHLER+=("$titel")
    warnung "$titel ist fehlgeschlagen. Die Installation geht weiter, am Ende steht, was zu wiederholen ist."
    return 1
  fi
}

# ---------------------------------------------------------------- Gerät
NEUES_PASSWORT=""
CONFIG_NEU=nein
if [ "$GERAET" = ja ]; then
  [ -f "$DIR/config.yaml" ] || CONFIG_NEU=ja

  schritt "Assistent (install.sh)"
  bash "$DIR/install.sh"

  schritt "Webinterface (web_einrichten.sh)"
  # Passwort ohne Rückfrage setzen, damit web_einrichten.sh nicht auf Eingabe wartet
  if [ ! -f "$DIR/daten/web_passwort" ]; then
    if [ -n "${WEB_PASSWORT:-}" ]; then
      [ "${#WEB_PASSWORT}" -ge 7 ] || abbruch "WEB_PASSWORT braucht mindestens 7 Zeichen."
      PW="$WEB_PASSWORT"
    else
      # 12 Zeichen ohne verwechselbare Zeichen (0/O, 1/l/I)
      PW="$("$PY" -c 'import secrets; a="abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"; print("".join(secrets.choice(a) for _ in range(12)))')"
      NEUES_PASSWORT="$PW"
    fi
    PW="$PW" "$PY" -c '
import os
from assistent.config import laden
from assistent.web.server import passwort_hash
cfg = laden()
datei = cfg["daten_ordner"] / "web_passwort"
datei.parent.mkdir(parents=True, exist_ok=True)
datei.write_text(passwort_hash(os.environ["PW"]))
datei.chmod(0o600)
'
    unset PW
    echo "Web-Passwort gesetzt."
  else
    echo "Es gibt schon ein Web-Passwort – es bleibt unverändert."
  fi
  # Auf die Rückfrage „Neu setzen?“ (falls ein Passwort existiert) mit Nein antworten
  echo n | bash "$DIR/web_einrichten.sh"

  ausfuehren "Ton und Bluetooth (pipewire_einrichten.sh)" bash "$DIR/pipewire_einrichten.sh" || true
  ausfuehren "Musik vom NAS (musik_einrichten.sh)" bash "$DIR/musik_einrichten.sh" || true
fi

# ---------------------------------------------------------------- Dienste, die auch woanders laufen können
declare -A FERTIG=()      # Dienst → Adresse, die in den Assistenten gehört
IP="$(hostname -I 2>/dev/null | awk '{print $1}')" || IP=""
RECHNER="127.0.0.1"
[ "$GERAET" = ja ] || RECHNER="${IP:-127.0.0.1}"
for name in $GEWAEHLT; do
  case "$name:${WAHL[$name]}" in
    *:aus) continue ;;
    spracherkennung:hier) befehl=(stt_server/einrichten_debian.sh --parakeet) ;;
    spracherkennung:vosk) befehl=(stt_server/einrichten_debian.sh --vosk) ;;
    sprachausgabe:hier) befehl=(stt_server/einrichten_debian.sh --sprachausgabe) ;;
    websuche:hier) befehl=(searxng_einrichten.sh) ;;
    *) FERTIG[$name]="${WAHL[$name]}"; continue ;;
  esac
  ausfuehren "${TITEL[$name]} (${befehl[*]})" als_root bash "$DIR/${befehl[0]}" "${befehl[@]:1}" || continue
  # Phonon startet ohne Token nicht – dann bleibt es vorerst bei Piper
  if [ "$name" = sprachausgabe ] && ! systemctl is-active --quiet local-smarthome-sprachausgabe; then
    OHNE_TOKEN=ja
    continue
  fi
  FERTIG[$name]="http://$RECHNER:${PORT[$name]}${PFAD[$name]}"
done

EINTRAGEN=()
for name in "${!FERTIG[@]}"; do EINTRAGEN+=("--$name=${FERTIG[$name]}"); done
if [ "$CONFIG_NEU" = ja ] && [ ${#EINTRAGEN[@]} -gt 0 ]; then
  ausfuehren "Adressen in config.yaml eintragen" "$PY" -m assistent.einrichten "${EINTRAGEN[@]}" || CONFIG_NEU=nein
fi

# ---------------------------------------------------------------- Abschluss
printf '\n\033[1;32m======================================================================\033[0m\n'
if [ ${#FEHLER[@]} -eq 0 ]; then
  printf '\033[1;32m  Installation abgeschlossen\033[0m\n'
else
  printf '\033[1;33m  Installation beendet, aber nicht alles hat geklappt\033[0m\n'
fi
printf '\033[1;32m======================================================================\033[0m\n\n'

if [ "$GERAET" = ja ]; then
  WEBPORT="$("$PY" -c "from assistent.config import laden; print(laden()['web']['port'])" 2>/dev/null || echo 80)"
  [ "$WEBPORT" = 80 ] && WEBPORT="" || WEBPORT=":$WEBPORT"   # 80 ist der Standard im Browser
  # Dienst kurz prüfen, damit die Adresse nicht ins Leere führt
  LAEUFT="nein"
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    if systemctl is-active --quiet local-smarthome-web; then LAEUFT="ja"; break; fi
    sleep 1
  done
  [ "$LAEUFT" = "ja" ] || warnung "Der Dienst local-smarthome-web läuft nicht – Log: journalctl -u local-smarthome-web -e"
  printf '  Webinterface:   \033[1;37mhttp://%s.local%s\033[0m\n' "$(hostname)" "$WEBPORT"
  [ -z "$IP" ] || printf '  oder:           \033[1;37mhttp://%s%s\033[0m\n' "$IP" "$WEBPORT"
  if [ -n "$NEUES_PASSWORT" ]; then
    printf '  Passwort:       \033[1;37m%s\033[0m\n' "$NEUES_PASSWORT"
    echo "                  (wird nur jetzt angezeigt – bitte notieren; ändern: $PY -m assistent.web --passwort)"
  elif [ -n "${WEB_PASSWORT:-}" ]; then
    echo "  Passwort:       das von dir mit WEB_PASSWORT gesetzte"
  else
    echo "  Passwort:       das bisherige (neu setzen: $PY -m assistent.web --passwort)"
  fi
  echo
fi

for name in $GEWAEHLT; do
  if [ -n "${FERTIG[$name]:-}" ]; then echo "  ${TITEL[$name]}: ${FERTIG[$name]}"; else echo "  ${TITEL[$name]}: $(beschreiben "$name")"; fi
done
if [ "${OHNE_TOKEN:-nein}" = ja ]; then
  warnung "Phonon wartet auf den HuggingFace-Token: sudo nano /etc/local-smarthome-sprachserver.env, dann"
  warnung "sudo systemctl restart local-smarthome-sprachausgabe. Bis dahin spricht Piper."
fi
if [ "$GERAET" = ja ] && [ "${WAHL[spracherkennung]:-}" = aus ]; then
  warnung "Ohne Spracherkennung versteht der Assistent nichts. Im Webinterface unter Einstellungen → Spracherkennung"
  warnung "einen eigenen Server, Vosk (auf dem Gerät) oder einen Cloud-Dienst wählen."
fi
if [ ${#EINTRAGEN[@]} -gt 0 ] && [ "$CONFIG_NEU" = nein ]; then
  echo
  if [ "$GERAET" = ja ]; then
    echo "  config.yaml bleibt, wie sie ist. Falls die Adressen oben noch nicht eingetragen sind:"
  else
    echo "  Diese Adressen jetzt beim Assistenten eintragen:"
  fi
  echo "  Webinterface → Einstellungen → Spracherkennung, Stimme bzw. Websuche → eigener Server"
fi
if [ "$GERAET" = ja ]; then
  cat <<EOF

  Nächste Schritte im Browser:
    1. Anmelden.
    2. KI-Modell eintragen (Einstellungen → KI-Agent), Home Assistant unter System (config.yaml und Schlüssel HA_TOKEN).
    3. Assistent starten (Webinterface oder: sudo systemctl start local-smarthome).

  Hinweis: Wurde die Gruppe "bluetooth/audio" neu zugewiesen, einmal neu starten:  sudo reboot
EOF
fi
if [ ${#FEHLER[@]} -gt 0 ]; then
  echo
  warnung "Fehlgeschlagen (das Skript in Klammern einzeln wiederholen oder oneclickinstall.sh erneut starten):"
  for name in "${FEHLER[@]}"; do warnung "  $name"; done
  exit 1
fi
