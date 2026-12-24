#!/usr/bin/env bash
# Eigene Suchmaschine (SearXNG) für die Websuche einrichten, als Docker-Container auf Port 8988.
# Läuft auf dem Assistenten selbst oder auf einem anderen Rechner im Heimnetz (Debian, Ubuntu, Raspberry Pi OS 64-bit).
#
#   sudo bash searxng_einrichten.sh
#   sudo PORT=9000 bash searxng_einrichten.sh     anderer Port
#
# Mehrfach ausführbar: holt die neueste Fassung und startet neu; die Einstellungen in /etc/local-smarthome-searxng bleiben.
# Bequemer für alle Dienste zusammen: oneclickinstall.sh im Projektordner.
set -euo pipefail

NAME=local-smarthome-searxng
ORDNER=/etc/$NAME
ABBILD=docker.io/searxng/searxng:latest
PORT="${PORT:-8988}"

[[ "$PORT" =~ ^[0-9]+$ ]] || { echo "PORT muss eine Zahl sein: $PORT" >&2; exit 1; }
if [ "$(id -u)" -ne 0 ]; then
    echo "Bitte als root oder mit sudo starten: sudo bash $0" >&2
    exit 1
fi

echo "== 1/4 Pakete"
apt-get update -qq
apt-get install -y -qq curl >/dev/null
# Ein schon vorhandenes Docker (auch aus Dockers eigener Paketquelle) bleibt, wie es ist
command -v docker >/dev/null || apt-get install -y -qq docker.io >/dev/null

echo "== 2/4 Einstellungen in $ORDNER"
mkdir -p "$ORDNER"
if [ ! -f "$ORDNER/settings.yml" ]; then
    SCHLUESSEL="$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')"
    cat > "$ORDNER/settings.yml" <<EOF
# SearXNG für local-smarthome. Nach Änderungen: sudo docker restart $NAME
use_default_settings: true
server:
  secret_key: "$SCHLUESSEL"
  limiter: false          # nur im Heimnetz erreichbar machen, nicht ins Internet freigeben
search:
  formats: [html, json]   # json braucht der Assistent
EOF
    echo "   neu angelegt"
else
    echo "   vorhanden, bleibt"
fi

echo "== 3/4 Container $NAME"
docker pull -q "$ABBILD" >/dev/null
docker rm -f "$NAME" >/dev/null 2>&1 || true
docker run -d --name "$NAME" --restart unless-stopped -p "$PORT:8080" \
    -v "$ORDNER:/etc/searxng" -v "$NAME-daten:/var/cache/searxng" "$ABBILD" >/dev/null

echo "== 4/4 Probesuche"
IP="$(hostname -I | awk '{print $1}')"
for _ in $(seq 1 30); do
    if curl -fsS -m 10 "http://127.0.0.1:$PORT/search?q=test&format=json" 2>/dev/null | grep -q '"results"'; then
        echo
        echo "Fertig. Im Webinterface des Assistenten eintragen:"
        echo "   Einstellungen → Websuche → Suchmaschine SearXNG → http://$IP:$PORT"
        exit 0
    fi
    sleep 2
done
echo "SearXNG antwortet nicht. Log: sudo docker logs $NAME" >&2
exit 1
