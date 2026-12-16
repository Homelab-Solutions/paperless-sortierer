#!/bin/sh
# AppFactory - Image-Vorlage: Startskript. Wird im Projekt zu "docker-entrypoint.sh" (unveraendert uebernehmen; Datenpfad ueber DATA_DIR im Dockerfile).
# Unraid legt den appdata-Ordner als root an; ein chown im Image wirkt nicht auf Bind-Mounts. Deshalb: als root starten,
# Besitzer nur bei Bedarf anpassen, dann die App als PUID:PGID ausfuehren. PUID/PGID 0 wird abgelehnt (die App laeuft nie als root).
set -eu

# Container bereits ohne root gestartet (docker --user): nichts aendern
[ "$(id -u)" = "0" ] || exec "$@"

PUID="${PUID:-99}"
PGID="${PGID:-100}"
for wert in "$PUID" "$PGID"; do
  case "$wert" in
    ''|*[!0-9]*|0) echo "PUID und PGID muessen Zahlen groesser 0 sein." >&2; exit 1 ;;
  esac
done

DATA_DIR="${DATA_DIR:?DATA_DIR fehlt}"
mkdir -p "$DATA_DIR"
if [ -n "$(find "$DATA_DIR" \( ! -user "$PUID" -o ! -group "$PGID" \) -print | head -n 1)" ]; then
  chown -R "$PUID:$PGID" "$DATA_DIR"
fi

exec gosu "$PUID:$PGID" "$@"
