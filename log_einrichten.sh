#!/usr/bin/env bash
# Speichert das Systemlog dauerhaft, damit es einen Neustart übersteht – mit fester Größengrenze: Ist sie erreicht, löscht
# das System die ältesten Einträge. Ohne dieses Skript kann das Log nur im Arbeitsspeicher liegen und ist nach dem Neustart weg.
#
#   bash log_einrichten.sh                  höchstens 200 MB (bzw. die schon eingestellte Grenze)
#   bash log_einrichten.sh --groesse 500    andere Grenze in MB (50 bis 4000)
#   bash log_einrichten.sh --status         nur anzeigen, was gilt
#   bash log_einrichten.sh --aus            wieder nur im Arbeitsspeicher
#
# Mehrfach ausführbar. Gilt für das Log des ganzen Geräts, nicht nur für den Assistenten.
set -euo pipefail

ORDNER=/var/log/journal
# 90-: wird nach den Vorgaben des Systems gelesen und gewinnt deshalb; /etc/systemd/journald.conf bleibt unberührt
DATEI=/etc/systemd/journald.conf.d/90-local-smarthome.conf

abbruch() { echo "FEHLER: $*" >&2; exit 1; }

GROESSE=""
WAS=an
while [ $# -gt 0 ]; do
  case "$1" in
    --groesse) [ $# -ge 2 ] || abbruch "--groesse braucht eine Zahl in MB, z. B. --groesse 200"
               GROESSE="$2"; shift ;;
    --groesse=*) GROESSE="${1#*=}"; [ -n "$GROESSE" ] || abbruch "--groesse braucht eine Zahl in MB, z. B. --groesse=200" ;;
    --status) WAS=status ;;
    --aus) WAS=aus ;;
    -h|--hilfe|--help) sed -n '2,/^set -euo/{/^set/d;s/^# \{0,1\}//;p}' "$0"; exit 0 ;;
    *) abbruch "Unbekannte Option: $1 (Hilfe: bash log_einrichten.sh --hilfe)" ;;
  esac
  shift
done

eingestellt() { sed -n 's/^SystemMaxUse=\([0-9]*\)M$/\1/p' "$DATEI" 2>/dev/null || true; }

dauerhaft() { [ -n "$(sudo find "$ORDNER" -name system.journal 2>/dev/null)" ]; }

status() {
  local grenze
  grenze="$(eingestellt)"
  if [ -n "$grenze" ] && dauerhaft; then
    echo "Das Log wird dauerhaft gespeichert, höchstens $grenze MB."
  elif [ -n "$grenze" ]; then
    echo "Eingestellt sind $grenze MB, das Log wird aber noch nicht gespeichert: bash log_einrichten.sh"
  else
    echo "Das dauerhafte Log ist nicht eingerichtet. Einschalten: bash log_einrichten.sh"
  fi
  sudo journalctl --disk-usage || true
}

schreiben() {   # Zeilen der Einstellung
  local neu
  neu="$(mktemp)"
  { echo "# local-smarthome (log_einrichten.sh)"; echo "[Journal]"; printf '%s\n' "$@"; } > "$neu"
  sudo install -d -m 755 "$(dirname "$DATEI")"
  sudo install -m 644 "$neu" "$DATEI"
  rm -f "$neu"
}

if [ "$WAS" = status ]; then
  status
  exit 0
fi

if [ "$WAS" = aus ]; then
  schreiben "Storage=volatile"
  sudo systemctl restart systemd-journald
  echo "Das Log liegt wieder nur im Arbeitsspeicher und ist nach einem Neustart weg."
  echo "Das bisher gespeicherte Log bleibt in $ORDNER. Löschen: sudo rm -r $ORDNER"
  exit 0
fi

GROESSE="${GROESSE:-$(eingestellt)}"
GROESSE="${GROESSE:-200}"
[[ "$GROESSE" =~ ^[1-9][0-9]{1,3}$ ]] && [ "$GROESSE" -ge 50 ] && [ "$GROESSE" -le 4000 ] ||
  abbruch "Die Grenze muss eine Zahl von 50 bis 4000 sein (MB), nicht: $GROESSE"

echo "== 1/3 Einstellung: dauerhaft, höchstens $GROESSE MB"
schreiben "Storage=persistent" "SystemMaxUse=${GROESSE}M"

echo "== 2/3 Ordner $ORDNER"
sudo mkdir -p "$ORDNER"
sudo systemd-tmpfiles --create --prefix "$ORDNER" || true      # Gruppe und Leserechte, wie das System sie vorsieht
case "$(findmnt -n -o FSTYPE -T "$ORDNER" 2>/dev/null || true)" in
  tmpfs|ramfs|overlay)
    echo "!!  $ORDNER liegt nicht auf der Speicherkarte (z. B. log2ram oder schreibgeschütztes System)."
    echo "!!  Das Log kann nach einem Neustart trotzdem weg sein." ;;
esac
FREI="$(df -Pm "$ORDNER" 2>/dev/null | awk 'NR==2 {print $4}' || true)"
if [ -n "$FREI" ] && [ "$FREI" -lt "$GROESSE" ]; then
  echo "!!  Nur noch $FREI MB frei. Das System hält selbst Platz frei und speichert dann weniger als $GROESSE MB."
fi

echo "== 3/3 Übernehmen"
# Laufende Dienste behalten dabei ihre Verbindung zum Log; der Assistent muss nicht neu starten
sudo systemctl restart systemd-journald
sudo journalctl --flush                                         # was bisher im Arbeitsspeicher lag, mitnehmen
for _ in 1 2 3 4 5 6 7 8 9 10; do
  if dauerhaft; then break; fi
  sleep "${WARTEN:-1}"
done
dauerhaft || abbruch "In $ORDNER kam kein Log an. Grund: systemctl status systemd-journald"

echo
status
echo "Log vor dem letzten Neustart: journalctl -u local-smarthome -b -1"
