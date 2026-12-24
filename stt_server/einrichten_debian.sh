#!/usr/bin/env bash
# Spracherkennung und Sprachausgabe als Dienste einrichten: auf Debian, Ubuntu oder Raspberry Pi OS (64-bit).
# Läuft auf dem Assistenten selbst (ab etwa 4 GB RAM) oder auf einem anderen Rechner im Heimnetz, z. B. einer VM.
# Mehrfach ausführbar: aktualisiert Programm und Dienste, die Einstellungen in
# /etc/local-smarthome-sprachserver.env bleiben, wie sie sind.
#
#   sudo bash einrichten_debian.sh                  beides: Phonon und Parakeet
#   sudo bash einrichten_debian.sh --parakeet       nur Spracherkennung mit Parakeet (Port 8190, ca. 2 GB RAM)
#   sudo bash einrichten_debian.sh --vosk           nur Spracherkennung mit Vosk (Port 8190, ca. 300 MB RAM, ungenauer)
#   sudo bash einrichten_debian.sh --sprachausgabe  nur Sprachausgabe mit Phonon (Port 8191)
# Kombinieren geht auch, z. B.  --sprachausgabe --vosk
#
# Phonon braucht einen HuggingFace-Token. Er wird aus der Umgebungsvariable HF_TOKEN übernommen oder später eingetragen.
# Bequemer für alle Dienste zusammen: oneclickinstall.sh im Projektordner.
set -euo pipefail

NAME=local-smarthome-sprachserver
ZIEL=/opt/$NAME
EINSTELLUNGEN=/etc/$NAME.env
HOEREN=local-smarthome-spracherkennung
SPRECHEN=local-smarthome-sprachausgabe
QUELLE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MOTOR=""
AUSGABE=""
for option in "$@"; do
    case "$option" in
        --parakeet) MOTOR=parakeet ;;
        --vosk) MOTOR=vosk ;;
        --sprachausgabe) AUSGABE=ja ;;
        *) echo "Unbekannte Option: $option (erlaubt: --sprachausgabe, --parakeet, --vosk)" >&2; exit 1 ;;
    esac
done
if [ $# -eq 0 ]; then
    MOTOR=parakeet
    AUSGABE=ja
fi

if [ "$(id -u)" -ne 0 ]; then
    echo "Bitte als root oder mit sudo starten: sudo bash $0 $*" >&2
    exit 1
fi

echo "== Pakete"
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip >/dev/null

echo "== Programm nach $ZIEL"
mkdir -p "$ZIEL"
cp "$QUELLE/server.py" "$QUELLE/tts_server.py" "$ZIEL/"
[ -d "$ZIEL/.venv" ] || python3 -m venv "$ZIEL/.venv"
"$ZIEL/.venv/bin/pip" install -q --upgrade pip
PAKETE=(numpy)
[ -z "$AUSGABE" ] || PAKETE+=("ptts>=0.8.5")
# Immer beide Motoren, damit ein Wechsel von STT_MOTOR von Hand genügt
[ -z "$MOTOR" ] || PAKETE+=("onnx-asr[cpu,hub]" "vosk>=0.3.45")
"$ZIEL/.venv/bin/pip" install -q "${PAKETE[@]}"

echo "== Einstellungen in $EINSTELLUNGEN"
if [ ! -f "$EINSTELLUNGEN" ]; then
    (umask 077; cat > "$EINSTELLUNGEN" <<EOF
# Einstellungen für Spracherkennung und Sprachausgabe von local-smarthome. Nach Änderungen:
#   sudo systemctl restart $HOEREN $SPRECHEN

# Phonon-Modell: Token vom Typ "Read" von https://huggingface.co/settings/tokens,
# vorher auf huggingface.co/gradium/phonon-40m-de den Bedingungen zustimmen.
HF_TOKEN=
# Oder das Modell als Ordner ablegen (config.json, tokenizer.json, model.q8.gguf, default-voice.safetensors),
# dann ist kein HF_TOKEN nötig:
PHONON_MODELL=

# Optional: Schlüssel, den der Assistent mitschicken muss (dort gleich in der .env eintragen)
TTS_API_KEY=
STT_API_KEY=

TTS_PORT=8191
STT_PORT=8190
THREADS=4

# Spracherkennung: parakeet (genauer, ca. 2 GB RAM) oder vosk (kleines Modell, ca. 300 MB RAM)
STT_MOTOR=parakeet
EOF
    )
    echo "   neu angelegt"
else
    echo "   vorhanden, eigene Werte bleiben"
fi
chmod 600 "$EINSTELLUNGEN"
# Fehlt der Eintrag in einer vorhandenen Datei, wird er ergänzt, ohne eigene Werte anzurühren
if ! grep -q '^STT_MOTOR=' "$EINSTELLUNGEN"; then
    printf '\nSTT_MOTOR=parakeet\n' >> "$EINSTELLUNGEN"
fi
if [ -n "$MOTOR" ]; then
    sed -i "s/^STT_MOTOR=.*/STT_MOTOR=$MOTOR/" "$EINSTELLUNGEN"
fi
# Ein mitgegebener Token füllt nur ein leeres Feld, ein vorhandener bleibt
if [ -n "${HF_TOKEN:-}" ] && grep -q '^HF_TOKEN=$' "$EINSTELLUNGEN"; then
    if [[ "$HF_TOKEN" =~ ^[A-Za-z0-9_-]+$ ]]; then
        sed -i "s/^HF_TOKEN=$/HF_TOKEN=$HF_TOKEN/" "$EINSTELLUNGEN"
        echo "   HF_TOKEN eingetragen"
    else
        echo "   HF_TOKEN sieht nicht wie ein Token aus und wurde nicht übernommen" >&2
    fi
fi
wert() { sed -n "s/^$1=//p" "$EINSTELLUNGEN" | tail -n1; }

echo "== Dienste"
# DynamicUser: die Dienste laufen als vorübergehender Nutzer ohne Root-Rechte und ohne Login.
# Derselbe Name in beiden Diensten = dieselbe Nutzerkennung, sonst streiten sie sich um /var/lib/$NAME.
if [ -n "$AUSGABE" ]; then
    cat > "/etc/systemd/system/$SPRECHEN.service" <<EOF
[Unit]
Description=local-smarthome: Sprachausgabe (Phonon)
After=network-online.target
Wants=network-online.target

[Service]
EnvironmentFile=$EINSTELLUNGEN
Environment=HF_HOME=/var/lib/$NAME/hf
DynamicUser=yes
User=$NAME
StateDirectory=$NAME
ExecStart=$ZIEL/.venv/bin/python $ZIEL/tts_server.py --port \${TTS_PORT} --threads \${THREADS}
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
fi
if [ -n "$MOTOR" ]; then
    cat > "/etc/systemd/system/$HOEREN.service" <<EOF
[Unit]
Description=local-smarthome: Spracherkennung (Parakeet oder Vosk)
After=network-online.target
Wants=network-online.target

[Service]
EnvironmentFile=$EINSTELLUNGEN
Environment=HF_HOME=/var/lib/$NAME/hf
DynamicUser=yes
User=$NAME
StateDirectory=$NAME
ExecStart=$ZIEL/.venv/bin/python $ZIEL/server.py --motor \${STT_MOTOR} --port \${STT_PORT} --threads \${THREADS}
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
fi
systemctl daemon-reload

IP="$(hostname -I | awk '{print $1}')"
echo
if [ -n "$MOTOR" ]; then
    systemctl enable "$HOEREN" >/dev/null 2>&1
    systemctl restart "$HOEREN"
    echo "Spracherkennung ($MOTOR) gestartet. Im Webinterface des Assistenten eintragen:"
    echo "   Einstellungen → Spracherkennung → Eigener Server → http://$IP:$(wert STT_PORT)/v1"
    echo "   Beim ersten Start lädt der Dienst das Modell: journalctl -u $HOEREN -f"
fi
if [ -n "$AUSGABE" ]; then
    systemctl enable "$SPRECHEN" >/dev/null 2>&1
    if grep -Eq '^(HF_TOKEN|PHONON_MODELL)=.+' "$EINSTELLUNGEN"; then
        systemctl restart "$SPRECHEN"
        echo "Sprachausgabe (Phonon) gestartet. Im Webinterface des Assistenten eintragen:"
        echo "   Einstellungen → Stimme → Phonon (eigener Server) → http://$IP:$(wert TTS_PORT)/v1"
        echo "   Beim ersten Start lädt der Dienst das Modell: journalctl -u $SPRECHEN -f"
    else
        systemctl stop "$SPRECHEN" 2>/dev/null || true
        echo "Sprachausgabe (Phonon) ist eingerichtet, startet aber erst mit HF_TOKEN oder PHONON_MODELL:"
        echo "   sudo nano $EINSTELLUNGEN   und danach   sudo systemctl restart $SPRECHEN"
    fi
fi
