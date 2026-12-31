# Changelog

## [1.4.0] - 2026-12-31

- Schutz gegen Suchläufe und Angriffe: Köderwege (`/.env`, `/wp-login.php` …), viele unbekannte Adressen oder viele
  abgewiesene Anmeldungen sperren eine fremde Adresse zeitweise (1 Stunde, bei Wiederholung länger). Geräte im eigenen
  Netz werden nie gesperrt. Entsperren: Adresse in `data/entsperren.txt` schreiben oder neu starten.
- Höchstzahl der Registrierungen je Stunde (Standard 10), unter Admin → Sicherheit einstellbar.
- Unbekannte Adressen und Methoden erhalten eine leere Antwort ohne Einzelheiten; höchstens 64 Anfragen gleichzeitig.
- Container mit Grenzen für Speicher, CPU und Prozesse (docker-compose).

## [1.3.0] - 2026-12-20

- Neue Designs: Automatisch, Dunkel, Hell, Papier, Tinte (Auswahl unten auf jeder Seite, im Browser gemerkt); Überschriften
  mit Serifenschrift, Bedienelemente mindestens 44 px hoch, Kontrast aller Designs ≥ 4,5:1 (per Test geprüft), App-Symbol als Favicon.
- Sicherung und Wiederherstellung: automatisch einmal täglich nach `data/sicherungen/` (die letzten 7 bleiben), von Hand mit
  `verwaltung.py sicherung`, Rückspielen mit `verwaltung.py wiederherstellen <name>` (Archiv wird geprüft, alter Stand bleibt erhalten).
- Schneller: die Statusseite liest nur noch das Ende von `lauf.log` statt der ganzen Datei; Seiten und Dateien werden komprimiert
  (gzip), Stile und Skripte im Browser zwischengespeichert. `lauf.log` wird ab 5 MB gedreht (wuchs vorher unbegrenzt).
- Sicherheit: ungültige Längenangaben in Anfragen werden abgewiesen (eine negative Länge ließ eine Verbindung hängen),
  hängende Verbindungen werden nach 30 s getrennt, Änderung der Kontodaten ist gegen Durchprobieren des Passworts begrenzt,
  zusätzliche Sicherheits-Kopfzeilen.
- Basis-Image Python 3.15 (vorher 3.12).
- Tests im Ordner `test/` (Ablauf gegen eigene Instanz mit Paperless-Nachbau, Sicherung, Log, Kontrast).
- README neu und kürzer.

## [1.2.0] - 2026-12-18

- Paperless-Verbindung in der Weboberfläche: Adresse und Token eintragen (Token verschlüsselt), oder den Sortierer-Benutzer
  mit den Mindestrechten automatisch in Paperless anlegen bzw. übernehmen lassen; die Paperless-Admin-Daten werden nicht gespeichert.
- Berichte per E-Mail (Admin → Berichte): Rhythmus, Uhrzeit, Empfänger und Inhalte je Bericht einstellbar; übersichtliche
  HTML-Mail mit Statistik, offenen Aufgaben (mit Link nach Paperless), neuen Korrespondenten sowie Läufen und Fehlern.
- Bibliothek `cryptography` auf 51.0.1 (behebt bekannte Sicherheitslücken der Version 46.0.5).
- Neue Korrespondenten und Tags werden ohne Besitzer angelegt und sind damit für alle Paperless-Benutzer sichtbar (vorher „Privat“).
- `PAPERLESS_URL`/`PAPERLESS_TOKEN` sind nicht mehr Pflicht; „Rückgängig“ nutzt dieselbe Verbindung wie die Oberfläche.

## [1.1.0] - 2026-12-17

- Weboberfläche mit Konten statt Basis-Anmeldung: Rollen, Zwei-Faktor-Anmeldung, Registrierung, „Passwort vergessen“ mit Sperr-Link, Whitelist, E-Mail-Einrichtung, Protokoll.
- Erste Anmeldung mit `admin`/`admin` (änderbar über `ADMIN_USER`/`ADMIN_PASSWORD`), danach muss ein eigenes Passwort gesetzt werden.
- Alle Regeln in der Weboberfläche einstellbar, mit Auswahllisten aus Paperless.
- Anleitung zur Einrichtung von Paperless (Benutzer, Rechte, Token, Posteingang, Kategorie, Personen): `docs/paperless-einrichtung.md`.
- KI wahlweise eigener Ollama-Server oder Ollama Cloud (API-Schlüssel verschlüsselt); Cloud und Server außerhalb des eigenen Netzes nur mit ausdrücklichem Einverständnis.

## [1.0.2] - 2026-12-16

- Support-Adresse info@mildenberger.ms in der README ergänzt.

## [1.0.1] - 2026-12-16

- Image-Bau: Basis-Image kommt aus dem Spiegel mirror.gcr.io, weil die Anmeldung bei Docker Hub auf GitHub scheiterte.

## [1.0.0] - 2026-12-16

- Erste Version mit veröffentlichbarem Container-Image und Unraid-Vorlage.
