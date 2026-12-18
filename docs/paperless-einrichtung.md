# Paperless-ngx für den Sortierer einrichten

Diese Anleitung beschreibt, was in Paperless-ngx vorhanden sein muss, damit der Sortierer arbeiten kann, und welche
Rechte er braucht. Geprüft mit Paperless-ngx 3.6.1. Die Bezeichnungen der Oberfläche können je nach Version und Sprache
leicht abweichen (in Klammern die englischen Begriffe).

## 1. Was der Sortierer tut – und was nie

Der Sortierer holt alle Dokumente mit einem **Posteingangs-Tag** (z. B. `#unsortiert`), lässt sie von einer KI lesen und
setzt je nach Einstellung:

| Aktion | Was in Paperless geändert wird | abschaltbar |
|---|---|---|
| Titel | neuer Titel für Dokumente im Posteingang („Rechnung Stadtwerke 03/2026“); bei späteren Prüfungen nur noch Scan-/Dateinamen-Titel | ja |
| Kategorie | ein benutzerdefiniertes Feld vom Typ „Auswahl“ | ja |
| Person | Speicherpfad der angeschriebenen Person | ja |
| Korrespondent anlegen | fehlender Absender wird neu angelegt | ja |
| Korrespondent ersetzen | falscher Absender wird ersetzt, wenn der richtige eindeutig im Dokument steht | ja |
| Notizen | unsichere Dokumente bekommen eine Notiz mit dem Grund; erledigte Sortierer-Notizen werden entfernt | ja |
| Tags | sichere Dokumente: Posteingangs-Tag weg, `#ki-zugeordnet` dazu; unsichere: bleiben im Posteingang mit `#prüfen` | nein |

**Nie:** Dokumente löschen, den Dokumenttyp ändern, den Besitzer oder Berechtigungen ändern, Tags/Typen/Pfade löschen
oder zusammenführen. Jede Änderung steht in `data/aenderungen.jsonl` und lässt sich zurücknehmen (README, „Rückgängig“).

## 2. Eigenen Benutzer für den Sortierer anlegen

### Automatisch (empfohlen)

Im Sortierer unter **Einstellungen → Paperless-Verbindung → „Benutzer für den Sortierer in Paperless automatisch anlegen“**
die Paperless-Adresse sowie Benutzername und Passwort eines Paperless-**Admins** (Superuser) eintragen und den Namen des
neuen Benutzers wählen (Standard `sortierer`). Der Sortierer

- legt den Benutzer an – ohne Admin- und Superuser-Status, mit genau den Rechten aus der Tabelle unten und einem
  Zufallspasswort, das niemand kennen muss,
- holt dessen API-Token, speichert es verschlüsselt und verbindet sich damit,
- meldet, wie viele Dokumente der neue Benutzer sieht. Sind es weniger als beim Admin, weiter mit Abschnitt 3.

Die Admin-Zugangsdaten werden nur für diesen Vorgang benutzt und weder gespeichert noch protokolliert. Gibt es den
Benutzer schon, kann er mit einem Häkchen **übernommen** werden: Er bekommt dann ein neues Zufallspasswort und genau die
Mindestrechte (weitere Rechte und der Admin-Status werden entfernt). Superuser werden nie übernommen. Abschnitt 4 entfällt.

Hat das Admin-Konto eine Zwei-Faktor-Anmeldung, kann es sein, dass Paperless die Anmeldung über die Schnittstelle
ablehnt; dann den Benutzer von Hand anlegen.

### Von Hand

Unter **Einstellungen → Benutzer & Gruppen** (Settings → Users & Groups) einen neuen Benutzer anlegen, z. B. `sortierer`.

- **Kein Superuser** und **kein Admin** (Staff): Superuser sehen und dürfen alles; der Sortierer braucht das nicht.
- Neue Benutzer haben in Paperless zunächst **keine** Rechte. Folgende Rechte vergeben (Spalte „Rechte“ im Benutzerdialog):

| Bereich (englisch) | Rechte | wofür |
|---|---|---|
| Dokument (Document) | Anzeigen, Ändern | Text lesen, Titel/Kategorie/Person/Korrespondent/Tags setzen |
| Tag | Anzeigen, Hinzufügen | Posteingang erkennen; `#ki-zugeordnet` und `#prüfen` anlegen, falls sie fehlen |
| Korrespondent (Correspondent) | Anzeigen, Hinzufügen | Absender zuordnen; fehlende anlegen (nur wenn „Fehlende Korrespondenten anlegen“ an ist) |
| Dokumenttyp (DocumentType) | Anzeigen | Dokumenttyp lesen (wird nie geändert) |
| Speicherpfad (StoragePath) | Anzeigen | Personen-Speicherpfade setzen |
| Benutzerdefiniertes Feld (CustomField) | Anzeigen | Kategorie-Feld und seine Werte lesen |
| Notiz (Note) | Anzeigen, Hinzufügen, Löschen | Notizen bei unsicheren Dokumenten; erledigte Sortierer-Notizen entfernen |
| UI-Einstellungen (UISettings) | Anzeigen | nur nötig, damit sich der Benutzer einmal anmelden und sein Token erzeugen kann |

**Nicht** nötig: alle „Löschen“-Rechte außer bei Notizen, Benutzer, Gruppen, Workflows, E-Mail, App-Konfiguration.
Ohne „Notiz löschen“ funktioniert alles bis auf das Aufräumen alter Sortierer-Notizen – dann die Aktion „Notizen“
in den Sortierer-Einstellungen ausschalten oder das Recht geben.

## 3. Dokumente für den Benutzer freigeben

Paperless hat neben den Rechten oben **Rechte je Objekt** (Besitzer, Anzeigen, Bearbeiten):

- Dokumente **ohne Besitzer** sind für alle Benutzer sichtbar. Dokumente, die über den Consume-Ordner eingelesen werden,
  haben laut Paperless-Dokumentation standardmäßig **keinen** Besitzer – dann ist nichts weiter zu tun.
- Dokumente **mit Besitzer** sind nur für den Besitzer sichtbar und bearbeitbar. Für sie:
  - **Bestehende Dokumente:** in der Dokumentliste auswählen → **Berechtigungen** (Permissions) → dem Benutzer
    `sortierer` (oder seiner Gruppe) **Bearbeiten** geben.
  - **Neue Dokumente:** unter **Workflows** einen Ablauf mit Auslöser „Dokument hinzugefügt“ (Document Added) und der
    Aktion **Zuweisung** (Assignment) anlegen, die dem Benutzer bzw. der Gruppe Bearbeiten-Rechte gibt.
  - **Einschränkung:** Laut Paperless dürfen nur Besitzer benutzerdefinierte Felder **hinzufügen oder entfernen**.
    Bei Dokumenten mit anderem Besitzer kann der Sortierer die Kategorie deshalb nur setzen, wenn das Feld schon am
    Dokument hängt (z. B. per Workflow-Zuweisung „Benutzerdefiniertes Feld“ ohne Wert).

Korrespondenten und Tags, die der Sortierer anlegt, bekommen ab Version 1.2.0 **keinen Besitzer** und sind damit für alle
Paperless-Benutzer sichtbar. Ältere Versionen machten den Sortierer-Benutzer zum Besitzer; andere Benutzer sahen diese
Einträge dann als „Privat“. Abhilfe: in Paperless unter **Korrespondenten** bzw. **Tags** die Einträge auswählen →
**Berechtigungen** → Besitzer entfernen (nur Superuser oder der bisherige Besitzer).

Prüfen: In den Sortierer-Einstellungen **Verbindungen testen** zeigt „verbunden, N Dokumente sichtbar“. Ist N kleiner als
erwartet, fehlen Objektrechte.

## 4. API-Token erzeugen

1. Als `sortierer` in Paperless anmelden.
2. Oben rechts im Benutzermenü **Mein Profil** (My Profile) öffnen und beim API-Token auf den **kreisförmigen Pfeil**
   klicken. Das erzeugt ein neues Token (ein altes wird damit ungültig).
3. Token kopieren und im Sortierer unter **Einstellungen → Paperless-Verbindung** zusammen mit der Adresse
   (z. B. `http://192.168.1.10:8000`) eintragen und „Verbindung speichern und testen“ klicken. Alternativ als
   `PAPERLESS_URL`/`PAPERLESS_TOKEN` in der Unraid-Vorlage bzw. `.env` (dann Container neu starten); Einträge in der
   Oberfläche haben Vorrang.

Alternativ legt ein Paperless-Admin das Token im Django-Admin an. Das Token ist so viel wert wie das Passwort des
Benutzers: nicht weitergeben, nicht in Tickets oder Screenshots zeigen. Wird es bekannt, im Profil neu erzeugen.

## 5. Posteingang

1. Unter **Verwalten → Tags** einen Tag anlegen, z. B. `#unsortiert`, und **Posteingangs-Tag** (Inbox tag) ankreuzen.
   Paperless hängt ihn an jedes neu eingelesene Dokument.
2. Der Sortierer bearbeitet nur Dokumente mit einem Posteingangs-Tag. Gibt es mehrere, zählen alle.
3. Die Tags für „fertig“ (Standard `#ki-zugeordnet`) und „bitte prüfen“ (Standard `#prüfen`) legt der Sortierer selbst
   an, wenn sie fehlen – oder du legst sie vorher an und wählst sie in den Einstellungen. Diese beiden dürfen **keine**
   Posteingangs-Tags sein.

## 6. Kategorie (optional)

1. Unter **Verwalten → Benutzerdefinierte Felder** (Custom Fields) ein Feld vom Typ **Auswahl** (Select) anlegen,
   z. B. „Kategorie“, mit Werten wie Belege, Arbeit, Versicherung, Bank, Behörden, Sonstiges.
2. Im Sortierer unter **Einstellungen → Kategorie** das Feld wählen. Zu jedem Wert kann eine kurze Erklärung für die KI
   stehen („Belege: Rechnungen und Kaufbelege von Händlern“). Der Sortierer lernt zusätzlich aus deinen schon
   sortierten Dokumenten, welche Absender und Dokumenttypen zu welcher Kategorie gehören.
3. Ohne Kategorie-Feld: Aktion „Kategorie setzen“ ausschalten.

## 7. Personen über Speicherpfade (optional)

Für Haushalte, in denen Unterlagen mehreren Personen gehören:

1. Unter **Verwalten → Speicherpfade** je Person einen Pfad anlegen (z. B. `Anna/{{ created_year }}/{{ title }}`) und
   einen für gemeinsame Unterlagen (z. B. `Haushalt/…`).
2. Im Sortierer unter **Einstellungen → Personen** je Person Vorname und Speicherpfad wählen, den Nachnamen des
   Haushalts und den gemeinsamen Pfad eintragen.
3. Der Sortierer ordnet ein Dokument einer Person zu, wenn deren **voller Name** darin steht (Adressfeld, Kontoinhaber).
   Pfade, die in der Liste nicht vorkommen (z. B. „Gewerbe“), verschiebt er nie.

## 8. Sortierer einstellen und vorsichtig starten

1. Container starten, `http://<host>:3014` öffnen, mit `admin`/`admin` anmelden und ein eigenes Passwort setzen.
2. **Einstellungen:** Paperless-Verbindung (Abschnitt 2), KI (eigener Ollama-Server empfohlen), Tags, Kategorie, Personen, erlaubte Aktionen.
   **Verbindungen testen** muss für Paperless und KI grün sein.
3. Für den Anfang **„Posteingang: Dokumente je Lauf“ klein** setzen (z. B. 5) und „Bestand prüfen“ auf 0.
4. Auf der Statusseite **Jetzt starten** und das Live-Protokoll ansehen; in Paperless die Ergebnisse prüfen.
5. Passt es, die Grenzen erhöhen. Falsches lässt sich zurücknehmen (README, „Rückgängig“).
6. Optional **E-Mail** (SMTP) und **Berichte** einrichten: Der Sortierer meldet dann z. B. täglich die Dokumente, die du
   selbst prüfen musst, und wöchentlich oder monatlich eine Statistik.

**Eigene Anweisungen an die KI** (Einstellungen → KI) ergänzen die Regeln, z. B.:
- „Rechnungen von Amazon immer Kategorie Belege.“
- „Schreiben der Gemeinde Musterstadt sind Kategorie Behörden.“
- „Titel immer mit dem Kurznamen des Absenders, z. B. ‚Telekom‘ statt ‚Telekom Deutschland GmbH‘.“
Sie gelten nur, solange sie dem festen Antwortformat nicht widersprechen; Rechte in Paperless erweitern sie nie.

## 9. Fehlersuche

| Anzeige | Ursache / Lösung |
|---|---|
| Verbindungstest: `HTTP Error 401` | Token falsch oder neu erzeugt → unter Einstellungen → Paperless-Verbindung neu eintragen oder den Benutzer erneut automatisch einrichten (übernehmen) |
| Verbindungstest: `HTTP Error 403` oder Lauf bricht beim Lesen ab | ein Recht aus Abschnitt 2 fehlt |
| „0 Dokumente sichtbar“ bzw. weniger als erwartet | Objektrechte fehlen (Abschnitt 3) |
| Namen erscheinen in Paperless als „Privat“ | Benutzer darf das Objekt nicht sehen (Objektrechte); bei Korrespondenten/Tags aus Version < 1.2.0 den Besitzer entfernen (Abschnitt 3) |
| Lauf: „0 offen im Posteingang“, obwohl Dokumente da sind | kein Tag als Posteingangs-Tag markiert, oder die Dokumente tragen ihn nicht |
| Kategorie wird nicht gesetzt | Feld nicht gewählt, Aktion aus, oder Dokument gehört einem anderen Benutzer (Abschnitt 3) |
| Protokoll: „Ollama nicht erreichbar – Lauf beendet“ | Ollama-Rechner aus oder Modell nicht installiert; der nächste Lauf macht weiter |
| Lauf endet: „KI außerhalb des eigenen Netzes ohne Einverständnis“ | Cloud oder externe Adresse gewählt → Einverständnis unter Einstellungen → KI |

Quellen: Paperless-ngx-Dokumentation (docs/usage.md: Permissions, Workflows, Custom Fields; docs/api.md: Token
authentication), Stand Dezember 2026.
