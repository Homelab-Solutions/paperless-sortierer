"""Einstellungen des Paperless-Sortierers (data/einstellungen.json).

Alles, was ein Nutzer an seine Paperless-Instanz anpassen muss, steht hier statt im Code.
Fehlt die Datei, wird sie beim ersten Laden aus den Standardwerten und den alten Umgebungsvariablen
(OLLAMA_URL, OLLAMA_MODELL, INTERVALL_MINUTEN, LIMIT, PRUEFEN, HAUSHALT_NACHNAME) angelegt.
Zugangsdaten (Paperless-Token) stehen NICHT hier, sondern in der Umgebung (.env).
"""
import copy, ipaddress, json, os
from urllib.parse import urlparse

VERSION = 1

STANDARD = {
    'version': VERSION,
    'ki': {
        'anbieter': 'ollama',                     # ollama = eigener Ollama-Server; ollama_cloud = https://ollama.com mit API-Schlüssel
        'url': 'http://localhost:11434',          # nur für anbieter=ollama
        'cloud_erlaubt': False,                   # ausdrückliches Einverständnis, wenn Texte das eigene Netz verlassen
        'modell': 'qwen3:14b',
        'kontext': 8192,                          # num_ctx
        'zeitlimit_sekunden': 300,
        'eigene_anweisungen': '',                 # Freitext, wird an die Anweisung an die KI angehängt
    },
    'zeitplan': {
        'intervall_minuten': 30,
        'limit_posteingang': 120,                 # Dokumente je Lauf aus dem Posteingang
        'limit_bestand': 120,                     # bereits sortierte Dokumente je Lauf prüfen (0 = aus)
    },
    'tags': {
        'fertig': '#ki-zugeordnet',               # bekommt jedes bearbeitete Dokument
        'pruefen': '#prüfen',                     # unsichere Dokumente (bleiben im Posteingang)
    },
    'aktionen': {                                 # was der Sortierer in Paperless ändern darf
        'titel': True,
        'kategorie': True,
        'person': True,                           # Speicherpfad je Person
        'korrespondent_anlegen': True,
        'korrespondent_umstellen': True,          # einen schon eingetragenen Korrespondenten ersetzen
        'notizen': True,
    },
    'kategorie': {
        'feld_id': None,                          # benutzerdefiniertes Feld vom Typ "Auswahl"; None = keine Kategorie
        'hinweise': {},                           # Kategoriename -> Erklärung für die KI
    },
    'titel': {
        'beispiele': '"Kontoauszug <Bank>", "Rechnung <Händler>", "Beitragsrechnung <Versicherung>"',
        'monatlich_dokumenttypen': ['Kontoauszug', 'Gehaltsnachweis'],   # Titel mit MM/JJJJ statt TT.MM.JJJJ
        'monatlich_woerter': ['kontoauszug', 'gehalt', 'abrechnung'],
    },
    'personen': {
        'liste': [],                              # [{"vorname": "...", "speicherpfad_id": 1}]
        'nachnamen': [],                          # Nachname(n) des Haushalts
        'gemeinsam_speicherpfad_id': None,        # gemeinsame Unterlagen (mehrere Personen)
    },
    'kontoauszug': {
        'aktiv': True,                            # Kontoinhaber im Kopf entscheidet, nicht die Umsätze
        'umsatz_merkwoerter': ['alter Kontostand', 'Bu-Tag', 'Buchungstag', 'Verbuchungsdatum',
                               'Buchungsdatum', 'Wertstellung'],
    },
    'korrespondenten': {
        'aliase': [],                             # [{"text": "Deutsche Kreditbank", "korrespondent": "DKB"}]
        'allgemeine_woerter': ['privat', 'unbekannt', 'kunde', 'firma', 'absender', 'bank', 'rechnung', 'arzt',
                               'praxis', 'finanzamt', 'versicherung', 'stadt', 'gemeinde', 'verwaltung',
                               'kundenservice', 'service', 'unklar', 'nichterkennbar', 'keine', 'kein'],
    },
}


def pfad(ordner):
    return os.path.join(ordner, 'einstellungen.json')


def _mische(basis, neu):
    """Werte aus `neu` über `basis` legen (rekursiv für Objekte, unbekannte Schlüssel werden ignoriert;
    ein im Standard leeres Objekt wie `hinweise` ist frei belegbar und wird als Ganzes übernommen)."""
    erg = copy.deepcopy(basis)
    for k, v in (neu or {}).items():
        if k in erg and isinstance(erg[k], dict) and erg[k] and isinstance(v, dict):
            erg[k] = _mische(erg[k], v)
        elif k in erg:
            erg[k] = v
    return erg


def aus_umgebung(env):
    """Erste Einstellungen aus den bisherigen Umgebungsvariablen (Übernahme alter Installationen)."""
    e = copy.deepcopy(STANDARD)
    if env.get('OLLAMA_URL'): e['ki']['url'] = env['OLLAMA_URL'].rstrip('/')
    if env.get('OLLAMA_MODELL'): e['ki']['modell'] = env['OLLAMA_MODELL']
    for schluessel, ziel in (('INTERVALL_MINUTEN', 'intervall_minuten'), ('LIMIT', 'limit_posteingang'),
                             ('PRUEFEN', 'limit_bestand')):
        if (env.get(schluessel) or '').strip().isdigit():
            e['zeitplan'][ziel] = int(env[schluessel])
    e['personen']['nachnamen'] = [n.strip() for n in env.get('HAUSHALT_NACHNAME', '').split(',') if n.strip()]
    return e


CLOUD_URL = 'https://ollama.com'
LOKALE_ENDUNGEN = ('.local', '.lan', '.home', '.internal', '.home.arpa', '.fritz.box', '.localdomain')


def ki_adresse(ki):
    return CLOUD_URL if ki.get('anbieter') == 'ollama_cloud' else str(ki.get('url', '')).rstrip('/')


def ist_cloud_modell(name):
    """Cloud-Modelle über einen eigenen Ollama-Server heißen z. B. gpt-oss:120b-cloud oder gemma4:cloud."""
    n = (name or '').lower()
    return n.endswith('-cloud') or n.endswith(':cloud')


def ki_cloud(ki):
    """True, wenn die Anfragen bei Ollama Cloud landen (direkt oder über den eigenen Server)."""
    return ki.get('anbieter') == 'ollama_cloud' or ist_cloud_modell(ki.get('modell'))


def adresse_lokal(url):
    host = (urlparse(url).hostname or '').lower()
    if not host: return False
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback or ip.is_link_local
    except ValueError:
        return '.' not in host or host.endswith(LOKALE_ENDUNGEN)


def ki_extern(ki):
    """True, wenn Dokumenttexte das eigene Netz verlassen (Cloud oder öffentliche Adresse)."""
    return ki_cloud(ki) or not adresse_lokal(ki_adresse(ki))


def pruefe(e):
    """Liste von Fehlermeldungen (leer = in Ordnung)."""
    f = []
    if e['ki'].get('anbieter') not in ('ollama', 'ollama_cloud'): f.append('KI-Anbieter unbekannt')
    elif e['ki']['anbieter'] == 'ollama' and not str(e['ki'].get('url', '')).startswith(('http://', 'https://')):
        f.append('KI-Adresse muss mit http:// oder https:// beginnen')
    elif ki_extern(e['ki']) and e['ki'].get('cloud_erlaubt') is not True:
        f.append('Die KI läuft außerhalb des eigenen Netzes – dafür bitte das Einverständnis unter „KI“ bestätigen')
    if not e['ki'].get('modell'): f.append('KI-Modell fehlt')
    z = e['zeitplan']
    if not isinstance(z.get('intervall_minuten'), int) or z['intervall_minuten'] < 5: f.append('Intervall: mindestens 5 Minuten')
    for k in ('limit_posteingang', 'limit_bestand'):
        if not isinstance(z.get(k), int) or not 0 <= z[k] <= 5000: f.append(f'{k}: Zahl von 0 bis 5000')
    if not e['tags'].get('fertig') or not e['tags'].get('pruefen') or e['tags']['fertig'] == e['tags']['pruefen']:
        f.append('Tags „fertig“ und „prüfen“ müssen gesetzt und verschieden sein')
    namen = [p.get('vorname', '').strip() for p in e['personen']['liste']]
    if any(not n for n in namen) or len({n.lower() for n in namen}) != len(namen): f.append('Personen: Vornamen fehlen oder doppelt')
    if any(not isinstance(p.get('speicherpfad_id'), int) for p in e['personen']['liste']): f.append('Personen: Speicherpfad fehlt')
    if e['kategorie'].get('feld_id') is not None and not isinstance(e['kategorie']['feld_id'], int): f.append('Kategorie-Feld ungültig')
    g = e['personen'].get('gemeinsam_speicherpfad_id')
    if g is not None and not isinstance(g, int): f.append('Gemeinsamer Speicherpfad ungültig')
    if g is not None and g in [p.get('speicherpfad_id') for p in e['personen']['liste']]:
        f.append('Der gemeinsame Speicherpfad darf keiner Person gehören')
    if not isinstance(e['ki'].get('kontext'), int) or not 2048 <= e['ki']['kontext'] <= 131072: f.append('Kontextlänge: 2048 bis 131072')
    if not isinstance(e['ki'].get('zeitlimit_sekunden'), int) or not 30 <= e['ki']['zeitlimit_sekunden'] <= 1800: f.append('Zeitlimit: 30 bis 1800 Sekunden')
    if len(e['ki'].get('eigene_anweisungen') or '') > 4000: f.append('Eigene Anweisungen: höchstens 4000 Zeichen')
    return f


def lade(ordner, env=None):
    """Einstellungen lesen; fehlt die Datei, aus Standard + Umgebung anlegen."""
    p = pfad(ordner)
    if os.path.exists(p):
        with open(p) as f:
            return _mische(STANDARD, json.load(f))
    e = aus_umgebung(env if env is not None else os.environ)
    try:
        speichere(ordner, e)
    except OSError:
        pass
    return e


def speichere(ordner, e):
    p = pfad(ordner)
    tmp = p + '.neu'
    with open(tmp, 'w') as f:
        json.dump(e, f, ensure_ascii=False, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)
