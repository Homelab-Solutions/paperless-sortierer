"""Konten, Sitzungen, Einmal-Tokens, Sicherheitsoptionen und Audit in SQLite (data/konten.db)."""
import json, os, sqlite3, threading, time

_sperre = threading.RLock()
_db = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS benutzer (
  id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE COLLATE NOCASE, name TEXT NOT NULL DEFAULT '',
  pw_hash TEXT, rolle TEXT NOT NULL DEFAULT 'nutzer', aktiv INTEGER NOT NULL DEFAULT 1,
  bestaetigt INTEGER NOT NULL DEFAULT 0, totp_geheim TEXT, totp_aktiv INTEGER NOT NULL DEFAULT 0,
  totp_letzter_schritt INTEGER NOT NULL DEFAULT 0, wiederherstellung TEXT NOT NULL DEFAULT '[]',
  vorlaeufig_gesperrt INTEGER NOT NULL DEFAULT 0,
  erstellt REAL NOT NULL, letzte_anmeldung REAL);
CREATE TABLE IF NOT EXISTS sitzungen (
  token_hash TEXT PRIMARY KEY, benutzer_id INTEGER NOT NULL, erstellt REAL NOT NULL, ablauf REAL NOT NULL,
  dauerhaft INTEGER NOT NULL DEFAULT 0, zweiter_faktor INTEGER NOT NULL DEFAULT 0, csrf TEXT NOT NULL,
  ip TEXT, browser TEXT);
CREATE TABLE IF NOT EXISTS tokens (
  token_hash TEXT PRIMARY KEY, art TEXT NOT NULL, benutzer_id INTEGER, email TEXT, ablauf REAL NOT NULL,
  daten TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS optionen (schluessel TEXT PRIMARY KEY, wert TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY, zeit REAL NOT NULL, ereignis TEXT NOT NULL, benutzer TEXT, ip TEXT, details TEXT);
"""

# Konservative Standardwerte (docs/security.md, Abschnitt 5)
OPTIONEN_STANDARD = {
    'erstzugang_standard': False,          # Erst-Admin mit bekanntem Standardpasswort, Wechsel noch offen
    'registrierung_offen': False,          # Selbstregistrierung (nur mit SMTP und Bestätigungslink)
    'registrierungen_je_stunde': 10,       # Höchstzahl für die ganze Installation (docs/schutzstandard.md)
    'zwei_fa': 'optional',                 # aus | optional | pflicht
    'angemeldet_bleiben_monate': 0,        # 0 = nur Sitzung; sonst 1/3/6/9/12
    'whitelist_netze': [],                 # z. B. ["192.168.1.0/24"], nie 0.0.0.0/0
    'whitelist_wirkung': 'aus',            # aus | ohne_anmeldung | lange_anmeldung
    'whitelist_benutzer_id': None,         # Konto, als das ein Gerät aus der Whitelist ohne Anmeldung gilt
    'anmeldemodus': 'normal',              # normal | nur_einmalzugang (Passwort-Anmeldung aus)
    'oeffentliche_adresse': '',
    'paperless_url': '',                   # leer = PAPERLESS_URL aus der Umgebung
    'paperless_token': '',                 # AES-GCM-verschlüsselt (Zweck „paperless“); leer = PAPERLESS_TOKEN
    'paperless_benutzer': '',              # Name des über die Oberfläche eingerichteten Paperless-Benutzers (nur Anzeige)
    'ki_api_schluessel': '',               # Ollama-Cloud-Schlüssel, AES-GCM-verschlüsselt (Zweck „ki“)            # für Links in E-Mails (z. B. https://sortierer.example.org)
    'berichte': [],                        # Bericht-Mails (web/bericht.py): Rhythmus, Inhalte, Empfänger je Bericht
    'smtp': {'host': '', 'port': 587, 'benutzer': '', 'passwort_verschl': '', 'von': '', 'ssl': False},
}


def oeffne(pfad):
    global _db
    with _sperre:
        _db = sqlite3.connect(pfad, check_same_thread=False, isolation_level=None)
        _db.row_factory = sqlite3.Row
        _db.executescript(SCHEMA)
        spalten = {r[1] for r in _db.execute('PRAGMA table_info(benutzer)')}
        if 'passwort_wechseln' not in spalten:      # Erstzugang: Passwortwechsel erzwingen (docs/security.md, Abschnitt 0)
            _db.execute('ALTER TABLE benutzer ADD COLUMN passwort_wechseln INTEGER NOT NULL DEFAULT 0')
        try:
            os.chmod(pfad, 0o600)
        except OSError:
            pass


def sql(befehl, *werte):
    with _sperre:
        return _db.execute(befehl, werte).fetchall()


def eins(befehl, *werte):
    z = sql(befehl, *werte)
    return z[0] if z else None


def einfuegen(befehl, *werte):
    with _sperre:
        return _db.execute(befehl, werte).lastrowid


def option(name):
    z = eins('SELECT wert FROM optionen WHERE schluessel=?', name)
    if z is None:
        return json.loads(json.dumps(OPTIONEN_STANDARD[name]))
    return json.loads(z['wert'])


def setze_option(name, wert):
    sql('INSERT INTO optionen(schluessel, wert) VALUES(?, ?) ON CONFLICT(schluessel) DO UPDATE SET wert=excluded.wert',
        name, json.dumps(wert, ensure_ascii=False))


def protokolliere(ereignis, benutzer=None, ip=None, details=''):
    """Audit ohne Geheimnisse."""
    einfuegen('INSERT INTO audit(zeit, ereignis, benutzer, ip, details) VALUES(?,?,?,?,?)',
              time.time(), ereignis, benutzer, ip, (details or '')[:500])
    sql('DELETE FROM audit WHERE id <= (SELECT MAX(id) FROM audit) - 5000')


def aufraeumen():
    jetzt = time.time()
    sql('DELETE FROM sitzungen WHERE ablauf < ?', jetzt)
    sql('DELETE FROM tokens WHERE ablauf < ?', jetzt)
    # unbestätigte Selbstregistrierungen nach 48 h entfernen
    sql('DELETE FROM benutzer WHERE bestaetigt=0 AND erstellt < ?', jetzt - 48 * 3600)
