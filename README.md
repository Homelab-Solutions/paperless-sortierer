# Paperless-Sortierer

Sortiert Dokumente in Paperless-ngx vor: Kategorie (Custom Field), Titel, Person (Speicherpfad), fehlende Korrespondenten.
Die KI läuft über Ollama – empfohlen auf einem eigenen Rechner, weil die Dokumente vertraulich sind; Ollama Cloud nur mit
ausdrücklichem Einverständnis. Sichere Dokumente werden abgeschlossen (Posteingangs-Tag entfernt, `#ki-zugeordnet` gesetzt),
unsichere bekommen `#prüfen` und eine Notiz.

**Einrichtung in Paperless (Benutzer, Rechte, Token, Posteingang, Kategorie, Personen):**
[docs/paperless-einrichtung.md](docs/paperless-einrichtung.md)

![Startansicht](docs/screenshots/01-startseite.png)

## Screenshots

Die Bilder zeigen eine Demo-Instanz mit erfundenen Daten.

- [`01-startseite.png`](docs/screenshots/01-startseite.png): Statusseite mit Zeitplan, Kennzahlen und den Schaltflächen Starten und Pausieren.
- [`02-live-protokoll.png`](docs/screenshots/02-live-protokoll.png): Live-Protokoll eines Laufs mit Posteingang, Zuordnung je Dokument und Abschluss.
- [`03-korrespondenten.png`](docs/screenshots/03-korrespondenten.png): Zuletzt angelegte Korrespondenten mit der Nummer des auslösenden Dokuments.

## Betrieb (AppFactory-Projekt, Port 3014)
- Container `paperless-sortierer_app`; Weboberfläche `http://<host>:3014/`.
- **Erste Anmeldung:** Benutzer `admin`, Passwort `admin` (änderbar über `ADMIN_USER`/`ADMIN_PASSWORD` vor dem ersten Start).
  Danach muss sofort ein eigenes Passwort gesetzt werden; vorher ist nichts anderes möglich. Die Anmeldeseite zeigt den
  Zugang, solange er gilt. **Sicherheitshinweis:** Bis zur ersten Anmeldung kann jeder mit Zugriff auf die Seite das Konto
  übernehmen – gleich nach der Installation anmelden oder vorher `ADMIN_PASSWORD` setzen, und die App vorher nicht ins Internet freigeben.
- Zeitplan im Container (Takt aus den Einstellungen), nie zwei Läufe gleichzeitig, Zeitlimit = Intervall − 1 min.
  Erster Lauf 2 min nach dem Start. Status: „Jetzt starten“, „Pausieren/Fortsetzen“, Live-Protokoll (alle 2 s).
- Ist der Ollama-Rechner aus, endet ein Lauf sofort; der nächste macht weiter.
- Daten in `./data`: `einstellungen.json`, `konten.db` (Konten, Sitzungen, Sicherheitsoptionen, Protokoll), `zustand.json`,
  `aenderungen.jsonl`, `lauf.log`, `korrespondenten_angelegt.jsonl`, `pausiert`.

## Konten und Sicherheit (Sicherheitsstandard der AppFactory, Anmeldemaske Schema 2)
- Rollen: **Administrator** (alles) und **Nutzer** (nur Status und Live-Protokoll). Passwörter mit Argon2.
- Zwei-Faktor-Anmeldung (TOTP, QR-Code, 10 Wiederherstellungscodes); Admin wählt aus/optional/Pflicht und kann 2FA zurücksetzen.
- Registrierung (nur mit E-Mail-Bestätigung, Bot-Schutz, vom Admin einschaltbar), Einladungslinks, „Passwort vergessen“
  per E-Mail (mit Sperr-Link „Das war ich nicht“; Freigabe mit 2FA-Code oder durch den Admin), ohne SMTP über die Konsole.
- Admin unter „Sicherheit“: Angemeldet bleiben (nur Sitzung / 1–12 Monate), Whitelist-Netze (ohne Anmeldung als gewähltes Konto
  oder „angemeldet bleiben“ nur von dort), Anmeldung nur per Einmalpasswort, öffentliche Adresse für Mail-Links.
- „E-Mail“: SMTP mit Anbieter-Vorschlägen, automatischem Speichern, Verbindungsprüfung ohne Versand, Test-Mail.
  Passwort und 2FA-Geheimnisse AES-GCM-verschlüsselt (`SCHLUESSEL` in `.env`).
- „Protokoll“: Anmeldungen und Änderungen ohne Geheimnisse.
- Konsole (Notfall): `docker exec -it paperless-sortierer_app python -I verwaltung.py hilfe`
  (`passwort`, `admin-anlegen`, `2fa-aus`, `entsperren`, `einmal`, `anmeldung-normal`, `liste`).
- Hinter einem HTTPS-Proxy `VERTRAUTER_PROXY` (und ggf. `HTTPS=true`) setzen, damit Adressen und `Secure`-Cookies stimmen.

## Berichte per E-Mail
- Admin → **Berichte**: beliebig viele Bericht-Mails (bis 10), je mit Rhythmus (täglich, wöchentlich mit Wochentag, monatlich
  mit Tag 1–28), Uhrzeit, Empfängern (leer = alle Administratoren mit E-Mail-Adresse) und Inhalten:
  Statistik (bearbeitete Dokumente, Vergleich zum vorigen Zeitraum, Verlauf je Tag bzw. Woche), offene Aufgaben (Dokumente zum
  Prüfen mit Grund und Link nach Paperless, unbearbeitete, übersprungene, Fehler), neue Korrespondenten, Läufe und Fehler.
- Vorlagen: Wochenbericht, tägliche Aufgaben-Mail (nur wenn etwas zu tun ist), Monatsbericht. Vorschau im Browser und Sofortversand.
- Optional nur Zahlen ohne Dokumenttitel (die Mail läuft über den eigenen Mail-Anbieter). Voraussetzung: SMTP unter „E-Mail“.

## KI
- **Eigener Ollama-Server (empfohlen):** Adresse im eigenen Netz, z. B. `http://192.168.1.20:11434`. Die Dokumenttexte bleiben im Netz.
- **Ollama Cloud direkt:** `https://ollama.com` mit API-Schlüssel (ollama.com → Settings → API keys), wird verschlüsselt gespeichert
  (alternativ `OLLAMA_API_KEY` in der Umgebung). Cloud-Modelle lassen sich auch über den eigenen Server nutzen
  (Namen mit `-cloud`/`:cloud`, dort `ollama signin`).
- **Datenschutz:** Bei Ollama Cloud oder einer Server-Adresse außerhalb des eigenen Netzes gehen Dokumenttexte (Kontoauszüge,
  Gehalts-, Gesundheitsunterlagen) an fremde Rechner. Das lässt sich nur mit ausdrücklichem Einverständnis speichern; ohne
  bricht der Sortierer den Lauf ab. Ollama gibt an, Eingaben nicht zu speichern (Zero Data Retention), prüfen lässt sich das nicht.
- Cloud-Modelle unterstützen laut Ollama keine strukturierten Ausgaben. Der Sortierer schickt das Schema deshalb als Anweisung
  mit und prüft jede Antwort (Felder, Typen, erlaubte Werte); passt sie nicht, gilt das Dokument als Fehler und kommt im nächsten Lauf erneut dran.

## Konfiguration
- Paperless-Verbindung in der Weboberfläche (Einstellungen → Paperless-Verbindung): Adresse und Token von Hand, oder
  den Sortierer-Benutzer mit den Mindestrechten automatisch anlegen lassen (Paperless-Admin-Daten werden nicht gespeichert,
  das Token verschlüsselt). Ersatzweise `PAPERLESS_URL`/`PAPERLESS_TOKEN` in der `.env` (Vorlage `.env.example`);
  Einträge in der Oberfläche haben Vorrang. Optional: `ADMIN_USER`, `ADMIN_PASSWORD`, `SCHLUESSEL`.
- Alle Regeln über „Einstellungen“ in der Weboberfläche (Auswahllisten aus Paperless), gespeichert in `data/einstellungen.json` (Aufbau und Standardwerte: `sortierer/einstellungen.py`):
  KI (Adresse, Modell, eigene Anweisungen), Zeitplan, Tags, erlaubte Aktionen (Titel, Kategorie, Person,
  Korrespondent anlegen/umstellen, Notizen), Kategorie-Feld und -Hinweise, Personen (Vorname → Speicherpfad,
  Nachnamen, gemeinsamer Pfad), Kontoauszug-Regel, Korrespondenten-Aliase. Fehlt die Datei, wird sie beim Start
  aus Standardwerten (und alten Umgebungsvariablen) angelegt. Änderungen gelten ab dem nächsten Lauf.

## Rückgängig
```
docker exec paperless-sortierer_app python -I sortierer/rueckgaengig.py <id> [<id> ...]
```
Setzt Titel, Tags, Kategorie, Speicherpfad und Korrespondent auf den ältesten protokollierten Stand. Angelegte
Korrespondenten und Notizen bleiben bestehen.

## Regeln
- Nie gelöscht; Dokumenttyp und ein bereits gesetzter Korrespondent werden nie automatisch geändert.
- Speicherpfad nur für Person/Haushalt-Korrekturen (Haushalt/Gewerbe werden nie verschoben).
- Korrespondent wird angelegt, zugeordnet oder umgestellt, wenn der Name eindeutig im Dokument steht und der bisher eingetragene nicht (sonst #prüfen). Eigene Schreiben (Personen und Nachnamen aus den Einstellungen) gelten nie als Absender.
- Testaufruf ohne Schreiben: `docker exec paperless-sortierer_app python -I sortierer/sortierer.py --trocken --nur <ids>`.

## Betrieb als Container

Image: `ghcr.io/homelab-solutions/paperless-sortierer` (linux/amd64). Unraid-Vorlage: `templates/paperless-sortierer.xml`.
Weboberfläche auf Port 3014, Daten unter `/app/data` (PUID/PGID, Standard 99:100).

Paperless-Adresse und -Token in der Weboberfläche oder als `PAPERLESS_URL`/`PAPERLESS_TOKEN`. Erste Anmeldung mit `admin`/`admin` (oder `ADMIN_USER`/`ADMIN_PASSWORD`), danach eigenes Passwort.

Update: neues Image ziehen und den Container neu erstellen. Sicherung: den Datenordner kopieren.
Zurück auf eine frühere Version: den entsprechenden Versions-Tag verwenden.

## Support

E-Mail: info@mildenberger.ms
