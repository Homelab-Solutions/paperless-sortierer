"""Legt in Paperless-ngx einen eigenen Benutzer für den Sortierer mit den Mindestrechten an und holt sein API-Token.
Die Admin-Zugangsdaten werden nur für diesen einen Vorgang benutzt (HTTP-Basic) und nirgends gespeichert."""
import base64, json, re, secrets, urllib.error, urllib.parse, urllib.request

# Mindestrechte laut den Paperless-Aufrufen des Sortierers (docs/paperless-einrichtung.md, Abschnitt 2)
RECHTE = ['view_document', 'change_document',
          'view_tag', 'add_tag',
          'view_correspondent', 'add_correspondent',
          'view_documenttype', 'view_storagepath', 'view_customfield',
          'view_note', 'add_note', 'delete_note',
          'view_uisettings']
NAME_RE = re.compile(r'^[\w.@+-]{1,150}$')


class EinrichtungsFehler(Exception):
    pass


def _anfrage(basis, methode, pfad, kopf, daten=None, zeit=20):
    req = urllib.request.Request(basis + pfad, method=methode, headers={**kopf, 'Accept': 'application/json'},
                                 data=json.dumps(daten).encode() if daten is not None else None)
    if daten is not None: req.add_header('Content-Type', 'application/json')
    try:
        with urllib.request.urlopen(req, timeout=zeit) as r:
            return r.status, json.loads(r.read() or b'null')
    except urllib.error.HTTPError as ex:
        try: inhalt = json.loads(ex.read() or b'null')
        except Exception: inhalt = None
        return ex.code, inhalt
    except Exception as ex:
        raise EinrichtungsFehler(f'Paperless nicht erreichbar ({type(ex).__name__})')


def _kurz(inhalt):
    """Fehlertext von Paperless ohne Passwörter (Paperless gibt keine zurück; gekürzt)."""
    return json.dumps(inhalt, ensure_ascii=False)[:200] if inhalt else ''


def einrichten(basis, admin, admin_passwort, name, uebernehmen=False):
    """Gibt {'token', 'neu', 'sichtbar', 'gesamt'} zurück oder wirft EinrichtungsFehler (Meldung ohne Geheimnisse)."""
    basis = basis.rstrip('/')
    if not NAME_RE.match(name or ''): raise EinrichtungsFehler('Ungültiger Benutzername für den Sortierer.')
    if name == admin: raise EinrichtungsFehler('Der Sortierer braucht einen eigenen Benutzer, nicht das Admin-Konto.')
    kopf = {'Authorization': 'Basic ' + base64.b64encode(f'{admin}:{admin_passwort}'.encode()).decode()}
    code, d = _anfrage(basis, 'GET', '/api/users/?username__iexact=' + urllib.parse.quote(name), kopf)
    if code == 401: raise EinrichtungsFehler('Paperless hat die Admin-Anmeldung abgelehnt (Benutzername oder Passwort falsch).')
    if code == 403: raise EinrichtungsFehler('Dieses Paperless-Konto darf keine Benutzer verwalten. Ein Admin- bzw. Superuser-Konto verwenden.')
    if code != 200: raise EinrichtungsFehler(f'Paperless antwortet mit HTTP {code} {_kurz(d)}')
    vorhanden = next((u for u in d.get('results', []) if u.get('username', '').lower() == name.lower()), None)
    passwort = secrets.token_urlsafe(32)       # niemand muss es kennen; der Sortierer arbeitet nur mit dem Token
    daten = {'username': name, 'password': passwort, 'is_active': True, 'is_staff': False,
             'is_superuser': False, 'user_permissions': RECHTE}
    if vorhanden:
        if vorhanden.get('is_superuser'): raise EinrichtungsFehler(f'„{name}“ ist ein Superuser – dafür bitte einen anderen Namen wählen.')
        if not uebernehmen:
            raise EinrichtungsFehler(f'Den Benutzer „{name}“ gibt es schon. Zum Übernehmen das Häkchen setzen '
                                     '(Passwort und Rechte werden neu gesetzt) oder einen anderen Namen wählen.')
        code, d = _anfrage(basis, 'PATCH', f"/api/users/{vorhanden['id']}/", kopf, daten)
        if code != 200: raise EinrichtungsFehler(f'Benutzer konnte nicht geändert werden (HTTP {code}) {_kurz(d)}')
        name = vorhanden['username']
    else:
        code, d = _anfrage(basis, 'POST', '/api/users/', kopf, daten)
        if code not in (200, 201): raise EinrichtungsFehler(f'Benutzer konnte nicht angelegt werden (HTTP {code}) {_kurz(d)}')
    code, d = _anfrage(basis, 'POST', '/api/token/', {}, {'username': name, 'password': passwort})
    if code != 200 or not isinstance(d, dict) or not d.get('token'):
        raise EinrichtungsFehler(f'Token konnte nicht geholt werden (HTTP {code}). Ist für den Benutzer eine Zwei-Faktor-Anmeldung Pflicht?')
    token = d['token']
    code, s = _anfrage(basis, 'GET', '/api/documents/?page_size=1&fields=id', {'Authorization': 'Token ' + token})
    if code != 200: raise EinrichtungsFehler(f'Benutzer angelegt, aber der Dokumentabruf scheitert (HTTP {code}).')
    _, g = _anfrage(basis, 'GET', '/api/documents/?page_size=1&fields=id', kopf)
    return {'token': token, 'neu': not vorhanden, 'name': name, 'sichtbar': s.get('count'),
            'gesamt': (g or {}).get('count') if isinstance(g, dict) else None}
