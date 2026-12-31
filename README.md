# Paperless-Sortierer

Sortiert neue Dokumente in [Paperless-ngx](https://docs.paperless-ngx.com/) vor: Kategorie (benutzerdefiniertes Feld),
Titel, Person (Speicherpfad) und fehlende Korrespondenten. Sichere Dokumente schließt er ab, unsichere bekommen `#prüfen`
und eine Notiz mit dem Grund. Die KI läuft über Ollama – am besten auf einem eigenen Rechner, weil die Dokumente vertraulich sind.

![Paperless-Sortierer](docs/screenshots/titelbild-paperless-sortierer.png)
## Funktionen

- Zeitplan im Container, nie zwei Läufe gleichzeitig, Starten/Pausieren und Live-Protokoll in der Weboberfläche.
- Alle Regeln in der Oberfläche einstellbar (Auswahllisten aus Paperless): KI, Zeitplan, Tags, erlaubte Aktionen, Kategorie,
  Personen, Kontoauszug-Regel, Korrespondenten-Aliase.
- Jede Änderung wird vorher protokolliert und lässt sich zurücknehmen. Nichts wird gelöscht.
- Konten mit Rollen (Administrator, Nutzer), Zwei-Faktor-Anmeldung mit QR-Code und Wiederherstellungscodes, „Passwort vergessen“
  mit Sperr-Link, Registrierung (abschaltbar), Einladungen, Whitelist für das eigene Netz, Protokoll.
- Berichte per E-Mail (täglich, wöchentlich, monatlich).
- Tägliche automatische Sicherung, Rückspielen über die Konsole.
- Fünf Designs: Automatisch, Dunkel, Hell, Papier, Tinte (unten auf jeder Seite, im Browser gemerkt). Läuft auf Telefon und Desktop.

## Schnellstart

```yaml
services:
  paperless-sortierer:
    image: ghcr.io/homelab-solutions/paperless-sortierer:latest
    container_name: paperless-sortierer
    restart: unless-stopped
    ports:
      - "3014:3014"
    volumes:
      - ./data:/app/data
```

`docker compose up -d`, dann `http://<server>:3014/` öffnen.

1. **Erste Anmeldung:** Benutzer `admin`, Passwort `admin`. Danach muss sofort ein eigenes Passwort gesetzt werden.
   Bis dahin kann jeder mit Zugriff auf die Seite das Konto übernehmen – also gleich anmelden oder vorher `ADMIN_PASSWORD` setzen.
2. **Paperless verbinden:** Einstellungen → Paperless-Verbindung. Am einfachsten „Benutzer automatisch anlegen“: der Sortierer
   legt in Paperless einen eigenen Benutzer mit den Mindestrechten an und speichert nur dessen Token (verschlüsselt).
   Ausführlich: [docs/paperless-einrichtung.md](docs/paperless-einrichtung.md).
3. **KI einstellen:** Adresse des eigenen Ollama-Servers (z. B. `http://192.168.1.20:11434`) und Modell (getestet: `qwen3:14b`).
4. Regeln prüfen, speichern – der erste Lauf startet 2 Minuten nach dem Start, danach im eingestellten Takt.

## Einstellungen

Fast alles steht in der Weboberfläche (`data/einstellungen.json`, Aufbau in `sortierer/einstellungen.py`).
Umgebungsvariablen (alle optional, Vorlage `.env.example`):

| Variable | Bedeutung |
|---|---|
| `ADMIN_USER`, `ADMIN_PASSWORD` | Erstes Admin-Konto (nur beim allerersten Start; leer = `admin`/`admin`) |
| `PAPERLESS_URL`, `PAPERLESS_TOKEN` | Ersatz, falls die Verbindung nicht in der Oberfläche eingetragen ist |
| `SCHLUESSEL` | 32 Byte Base64 für verschlüsselte Werte; leer = wird in `data/.schluessel` erzeugt |
| `OLLAMA_URL`, `OLLAMA_MODELL` | Startwerte für die KI beim ersten Start |
| `VERTRAUTER_PROXY`, `HTTPS` | Hinter einem HTTPS-Proxy: Adresse des Proxys bzw. `true` (für echte Adressen und `Secure`-Cookies) |
| `PUID`, `PGID` | Benutzer und Gruppe für App und Daten (Standard 99:100) |

**KI und Datenschutz:** Empfohlen ist ein eigener Ollama-Server im Heimnetz. Ollama Cloud (`https://ollama.com` mit API-Schlüssel)
oder eine Adresse außerhalb des eigenen Netzes lassen sich nur mit ausdrücklichem Einverständnis speichern – dann gehen
Dokumenttexte an fremde Rechner. Ohne Einverständnis bricht der Lauf ab.

**Regeln in Kürze:** Nie gelöscht; Dokumenttyp und Besitzer werden nie geändert. Ein Korrespondent wird angelegt oder umgestellt,
wenn der Name eindeutig im Dokument steht und der bisher eingetragene nicht. Speicherpfad nur für Person/Haushalt.

## Schutz gegen Angriffe

Fremde Adressen, die Köderwege aufrufen, viele unbekannte Seiten abfragen oder sich oft falsch anmelden, werden zeitweise
gesperrt; Administratoren bekommen höchstens eine Sammelmeldung je Stunde (Protokoll, bei eingerichtetem E-Mail-Versand per
Mail). Geräte im eigenen Netz werden nie gesperrt. Entsperren: Adresse in `data/entsperren.txt` schreiben oder den Container
neu starten. Hinter einem Reverse-Proxy `VERTRAUTER_PROXY` setzen, sonst wirkt nur die Adresse des Proxys (keine Sperren).
Eine große Überlastungsattacke auf die Leitung kann die App nicht abwehren.

## Betrieb als Container

- Image `ghcr.io/homelab-solutions/paperless-sortierer` (linux/amd64), Port 3014, Daten unter `/app/data`.
  Unraid-Vorlage: `templates/paperless-sortierer.xml`.
- **Update:** neues Image ziehen und den Container neu erstellen (`docker compose pull && docker compose up -d`).
  Zurück auf eine frühere Version: den Versions-Tag (z. B. `:v1.2.0`) verwenden.
- **Sicherung:** automatisch einmal täglich nach `data/sicherungen/` (die letzten 7 bleiben). Von Hand:
  `docker exec paperless-sortierer python -I verwaltung.py sicherung`. Die Sicherung enthält Konten, Einstellungen, Zustand,
  das Änderungsprotokoll und den Schlüssel `data/.schluessel` – also wie den Datenordner selbst schützen und zusätzlich
  außerhalb des Servers aufbewahren.
- **Wiederherstellen:**
  ```
  docker exec paperless-sortierer python -I verwaltung.py sicherungen
  docker exec paperless-sortierer python -I verwaltung.py wiederherstellen <name>
  docker restart paperless-sortierer
  ```
  Der bisherige Stand bleibt unter `data/sicherungen/vorher-<Zeit>/`.
- **Notfall** (Passwort vergessen ohne E-Mail, ausgesperrt): `docker exec -it paperless-sortierer python -I verwaltung.py hilfe`
  (`passwort`, `admin-anlegen`, `2fa-aus`, `entsperren`, `einmal`, `anmeldung-normal`, `liste`).
- **Rückgängig:** `docker exec paperless-sortierer python -I sortierer/rueckgaengig.py <id> [<id> …]` setzt Titel, Tags,
  Kategorie, Speicherpfad und Korrespondent auf den ältesten protokollierten Stand.
- **Testlauf ohne Schreiben:** `docker exec paperless-sortierer python -I sortierer/sortierer.py --trocken --nur <ids>`.
- `lauf.log` wird ab 5 MB zu `lauf.log.1` gedreht.

## Bilder

Die Bilder zeigen eine Testinstanz mit erfundenen Daten.

| Bild | Inhalt |
|---|---|
| [01-startseite](docs/screenshots/01-startseite.png) | Statusseite (Dunkel) mit Kennzahlen und Live-Protokoll |
| [02-design-papier](docs/screenshots/02-design-papier.png) | Dieselbe Seite im Design „Papier“ |
| [03-design-tinte](docs/screenshots/03-design-tinte.png) | Einstellungen im Design „Tinte“ |
| [04-anmelden-telefon](docs/screenshots/04-anmelden-telefon.png) | Anmeldung auf dem Telefon (Hell) |
| [05-status-telefon](docs/screenshots/05-status-telefon.png) | Statusseite auf dem Telefon |
| [06-sicherheit](docs/screenshots/06-sicherheit.png) | Sicherheitseinstellungen für Administratoren |

## Tests

```
docker build -t paperless-sortierer-test .
docker run --rm --network none -v "$PWD/test:/app/test:ro" paperless-sortierer-test python -m unittest discover -s test -v
```

Die Tests starten eine eigene Instanz mit leerem Datenordner und einem Paperless-Nachbau; `--network none` stellt sicher,
dass kein echter Server erreicht wird.

## Lizenz und Kontakt

MIT, siehe [LICENSE](LICENSE). Fragen und Fehler: [GitHub-Issues](https://github.com/Homelab-Solutions/paperless-sortierer/issues)
oder info@mildenberger.ms.
