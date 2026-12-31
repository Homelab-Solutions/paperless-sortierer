#!/usr/bin/env python3
"""Paperless-Sortierer als Dienst: Zeitplan, Statusseite, Einstellungen, Konten.

- Startet sortierer/sortierer.py im Takt aus data/einstellungen.json (nie zwei Läufe gleichzeitig, Zeitlimit je Lauf).
- Weboberfläche mit Konten (Argon2, optional 2FA/TOTP, Registrierung, Passwort-Wiederherstellung), Rollen admin/nutzer,
  Sicherheitsoptionen nach docs/security.md der AppFactory. Daten: data/konten.db.
- /healthz ohne Anmeldung (nur "ok").
"""
import gzip, json, os, re, subprocess, sys, threading, time, secrets
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, quote

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HIER, 'sortierer'))
sys.path.insert(0, HIER)
import einstellungen, logdatei
from web import anfrageschutz, speicher, schutz, mail, quellen, ansicht, einstellungen_seite, paperless_konto, bericht, berichte_seite, sicherung

DATEN = os.environ.get('DATEN_DIR', os.path.join(HIER, 'data'))
os.environ['DATEN_DIR'] = DATEN
PORT = int(os.environ.get('PORT', '3014'))
STARTVERZOEGERUNG = int(os.environ.get('STARTVERZOEGERUNG_SEKUNDEN', '120'))
PAUSE_DATEI = os.path.join(DATEN, 'pausiert')
os.makedirs(DATEN, exist_ok=True)


def zeitplan_werte():
    """(Intervall in min, Limit Posteingang, Limit Bestand) – bei jedem Lauf frisch aus den Einstellungen."""
    try:
        z = einstellungen.lade(DATEN)['zeitplan']
        return max(5, int(z['intervall_minuten'])), int(z['limit_posteingang']), int(z['limit_bestand'])
    except (OSError, ValueError, KeyError, TypeError):
        return 30, 120, 120


INTERVALL = zeitplan_werte()[0]
ENV_PAPERLESS = (os.environ.get('PAPERLESS_URL', ''), os.environ.get('PAPERLESS_TOKEN', ''))   # Rückfall aus .env/Vorlage


def paperless_zugang():
    """(Adresse, Token, Herkunft): aus den Einstellungen (Token verschlüsselt), sonst aus PAPERLESS_URL/PAPERLESS_TOKEN."""
    url, token, herkunft = speicher.option('paperless_url') or ENV_PAPERLESS[0], '', 'env'
    v = speicher.option('paperless_token')
    if v:
        try: token, herkunft = schutz.entschluessele(v, 'paperless'), 'einstellungen'
        except Exception: token = ''
    return url, token or ENV_PAPERLESS[1], (herkunft if token else ('env' if ENV_PAPERLESS[1] else 'fehlt'))


def wende_paperless_an():
    """Setzt die Umgebung, die Sortierer, Rückgängig und die Auswahllisten lesen."""
    url, token, _ = paperless_zugang()
    for k, w in (('PAPERLESS_URL', url), ('PAPERLESS_TOKEN', token)):
        if w: os.environ[k] = w
        else: os.environ.pop(k, None)
    quellen._cache.clear()

zustand = {'laeuft': False, 'letzter_start': None, 'letztes_ende': None, 'letzter_code': None,
           'naechster': datetime.now() + timedelta(seconds=STARTVERZOEGERUNG)}
sperre = threading.Lock()
wecker = threading.Event()


def pausiert():
    return os.path.exists(PAUSE_DATEI)


def lauf():
    if not sperre.acquire(blocking=False):
        return
    try:
        zustand.update(laeuft=True, letzter_start=datetime.now())
        intervall = zeitplan_werte()[0]
        zeitlimit = max(60, intervall * 60 - 60)          # Lauf endet spätestens 1 min vor dem nächsten
        cmd = [sys.executable, '-I', os.path.join(HIER, 'sortierer', 'sortierer.py')]
        try:
            # Ausgabe schreibt der Sortierer selbst nach data/lauf.log
            umgebung = dict(os.environ)
            if ki_schluessel(): umgebung['OLLAMA_API_KEY'] = ki_schluessel()
            erg = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=zeitlimit, text=True, env=umgebung)
            code = erg.returncode
            if code:
                fehler = (erg.stderr or '').strip().splitlines()[-1:] or ['?']
                schreibe_log(f'Lauf mit Fehler beendet (Code {code}): {fehler[0][:300]}')
        except subprocess.TimeoutExpired:
            code = 'zeitlimit'
            schreibe_log(f'Lauf nach {zeitlimit // 60} min beendet (Zeitlimit), nächster Lauf macht weiter')
        zustand.update(letzter_code=code)
    finally:
        zustand.update(laeuft=False, letztes_ende=datetime.now(),
                       naechster=zustand['letzter_start'] + timedelta(minutes=zeitplan_werte()[0]))
        sperre.release()


def schreibe_log(text):
    logdatei.schreibe(os.path.join(DATEN, 'lauf.log'), f'{datetime.now():%Y-%m-%d %H:%M:%S} [Dienst] {text}')


def zeitplan():
    while True:
        warte = (zustand['naechster'] - datetime.now()).total_seconds()
        if warte > 0 and wecker.wait(timeout=warte):
            wecker.clear()            # "Jetzt starten"
        elif pausiert():
            zustand['naechster'] = datetime.now() + timedelta(minutes=zeitplan_werte()[0])
            continue
        lauf()


# ---------- Statusseite ----------
def lies(datei, standard):
    try:
        with open(os.path.join(DATEN, datei)) as f:
            return f.read() if standard == '' else json.load(f)
    except (OSError, ValueError):
        return standard


def letzte_zeilen(text, n):
    return text.splitlines()[-n:]


def log_ende(n=150):
    """Letzte n Zeilen von lauf.log, ohne die (wachsende) Datei ganz zu lesen."""
    return logdatei.ende(os.path.join(DATEN, 'lauf.log'), n)


def zeit(dt):
    return dt.strftime('%d.%m.%Y %H:%M') if dt else '–'


def live(ab):
    """Neue Logzeilen ab Byte-Position `ab` + aktueller Zustand (für das Live-Log)."""
    pfad = os.path.join(DATEN, 'lauf.log')
    try:
        groesse = os.path.getsize(pfad)
        if ab < 0 or ab > groesse:          # erster Abruf oder Log neu: letzte 150 Zeilen
            zeilen = log_ende(150)
        else:
            with open(pfad, 'rb') as f:
                f.seek(ab); zeilen = f.read(256 * 1024).decode('utf-8', 'replace').splitlines()
    except OSError:
        groesse, zeilen = 0, []
    aktuell = None
    if zustand['laeuft']:
        a = lies('aktuell.json', {})
        if a.get('seit') and zustand['letzter_start'] and a['seit'] >= zustand['letzter_start'].isoformat(timespec='seconds'):
            aktuell = a
    return {'pos': groesse, 'zeilen': zeilen, 'laeuft': zustand['laeuft'], 'pausiert': pausiert(),
            'start': zeit_s(zustand['letzter_start']) if zustand['laeuft'] else None,
            'naechster': zeit(zustand['naechster']), 'aktuell': aktuell}


def zeit_s(dt):
    return dt.strftime('%H:%M:%S') if dt else None




# ======================= Konten und Weboberfläche =======================
SITZUNG_LEERLAUF = 12 * 3600                 # Sitzung ohne „Angemeldet bleiben“: 12 h ohne Aktivität
MONAT = 30 * 86400
PROXYS = [p.strip() for p in os.environ.get('VERTRAUTER_PROXY', '').split(',') if p.strip()]
EMAIL_RE = re.compile(r'^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,}$')
STATISCH = {n: os.path.join(HIER, 'web', 'statisch', n) for n in ('stil.css', 'formular.js', 'status.js', 'thema.js', 'icon.svg')}
STATISCH_TYP = {'.css': 'text/css; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.svg': 'image/svg+xml'}
KOMPRIMIERBAR = ('text/', 'application/json', 'image/svg+xml')
_pruefung_smtp = {}


def starte_konten():
    speicher.oeffne(os.path.join(DATEN, 'konten.db'))
    herkunft = schutz.lade_schluessel(os.environ.get('SCHLUESSEL', ''), os.path.join(DATEN, '.schluessel'))
    if herkunft == 'datei':
        print('Hinweis: Schlüssel liegt in data/.schluessel (für mehr Schutz SCHLUESSEL in der .env setzen)', flush=True)
    if not speicher.eins('SELECT id FROM benutzer LIMIT 1'):
        # Erster Start (docs/security.md, Abschnitt 0): ADMIN_USER (Standard admin), ADMIN_PASSWORD (leer = admin),
        # Wechsel des Passworts ist Pflicht. INITIAL_PASSWORD/ADMIN_EMAIL gelten als ältere Namen weiter.
        name = (os.environ.get('ADMIN_USER') or os.environ.get('ADMIN_EMAIL') or 'admin').strip()[:200]
        pw = os.environ.get('ADMIN_PASSWORD') or os.environ.get('INITIAL_PASSWORD') or ''
        standard = not pw
        speicher.einfuegen('INSERT INTO benutzer(email, name, pw_hash, rolle, bestaetigt, passwort_wechseln, erstellt) '
                           'VALUES(?,?,?,?,1,1,?)', name, 'Administrator', schutz.passwort_hash(pw or 'admin'), 'admin', time.time())
        speicher.setze_option('erstzugang_standard', standard)
        speicher.protokolliere('Erstes Admin-Konto angelegt', name, None, 'Standardpasswort' if standard else 'Passwort aus der Umgebung')
        if not standard:
            print(f'Erstes Admin-Konto „{name}“ mit dem Passwort aus ADMIN_PASSWORD angelegt – beim ersten Anmelden neues Passwort setzen', flush=True)
    e = erstzugang()
    if e:
        print(f'Erstzugang: Benutzer „{e}“, Passwort „admin“ – sofort anmelden und ein eigenes Passwort setzen. '
              'Bis dahin kann jeder mit Zugriff auf diese Seite das Konto übernehmen.', flush=True)
    wende_paperless_an()


def erstzugang():
    """Anmeldename, solange das Standardpasswort des Erst-Admins gilt (sonst None)."""
    if not speicher.option('erstzugang_standard'): return None
    b = speicher.eins("SELECT email FROM benutzer WHERE rolle='admin' AND passwort_wechseln=1 ORDER BY id LIMIT 1")
    return b['email'] if b else None


def benutzer_von(bid):
    return speicher.eins('SELECT * FROM benutzer WHERE id=?', bid)


def basis_adresse(handler=None):
    a = speicher.option('oeffentliche_adresse').rstrip('/')
    if a or handler is None: return a
    return f"http://{handler.headers.get('Host', f'localhost:{PORT}')}"   # nur für die Anzeige an Admins


def mail_moeglich():
    return mail.eingerichtet() and bool(speicher.option('oeffentliche_adresse'))


def status_daten():
    z = lies('zustand.json', {})
    angelegt = [json.loads(l) for l in lies('korrespondenten_angelegt.jsonl', '').splitlines() if l.strip()]
    log = log_ende(150)
    lm = next((l for l in reversed(log) if 'Lauf beendet' in l or 'Bestandsprüfung:' in l), '–')
    if zustand['laeuft']: st, kl = 'läuft gerade', 'gruen'
    elif pausiert(): st, kl = 'pausiert', 'gelb'
    else: st, kl = f"wartet, nächster Lauf {zeit(zustand['naechster'])}", 'grau'
    hinweis = None
    if not os.environ.get('PAPERLESS_TOKEN') or not os.environ.get('PAPERLESS_URL'):
        hinweis = ('warn', 'Keine Verbindung zu Paperless eingerichtet – unter Einstellungen → Paperless-Verbindung eintragen.')
    return {'status': st, 'klasse': kl, 'laeuft': zustand['laeuft'], 'pausiert': pausiert(), 'zp': zeitplan_werte(),
            'letzter': zeit(zustand['letzter_start']), 'geprueft': len(z.get('geprueft', [])), 'angelegt': angelegt,
            'fehlgeschlagen': sum(1 for v in z.get('fehler', {}).values() if v >= 3),
            'letzte_meldung': lm[20:] if len(lm) > 20 else lm, 'log': '\n'.join(log), 'hinweis': hinweis}


class Fehler(Exception):
    pass


def schutz_meldung(eintraege):
    """Sammelmeldung bei Sperren (höchstens eine je Stunde): Protokoll und, falls eingerichtet, Mail an die Admins."""
    zeilen = [f"{e['adresse']}: {e['grund']}" + (f" (gesperrt bis {e['bis']})" if e.get('bis') else '') for e in eintraege]
    for z in zeilen:
        schreibe_log('Schutz: ' + z)
        speicher.protokolliere('Schutz: Adresse gesperrt oder Grenze erreicht', None, None, z)
    if not mail.eingerichtet():
        return
    for an in admin_adressen():
        try:
            mail.sende(an, 'Paperless-Sortierer: Adressen gesperrt', 'Der Schutz hat angeschlagen:\n\n' + '\n'.join(zeilen) +
                       '\n\nEntsperren: Adresse in data/entsperren.txt schreiben oder den Container neu starten.')
        except Exception as ex:
            speicher.protokolliere('Mail fehlgeschlagen', None, None, mail.fehlertext(ex))


waechter = anfrageschutz.Schutz(melde=schutz_meldung, entsperr_datei=os.path.join(DATEN, 'entsperren.txt'))

# Nur diese Wege gibt es; alles andere bekommt eine leere 404 und zählt als Suchlauf.
WEGE_GET = re.compile(r'^/(|index\.html|healthz|api/auth/erststart|statisch/[^/]+|favicon\.ico|anmelden|anmelden/2fa|registrieren|'
                      r'passwort-vergessen|passwort-neu|einladung|bestaetigen|sperren|entsperren|live|konto|einstellungen|'
                      r'admin/(benutzer|sicherheit|mail|berichte|protokoll)|admin/berichte/[0-9a-f]{8}/vorschau)$')
WEGE_POST = re.compile(r'^/(anmelden|anmelden/2fa|registrieren|passwort-vergessen|passwort-neu|einladung|sperren|entsperren|'
                       r'abmelden|jetzt|pause|konto/(2fa/(einrichten|an|aus|codes)|passwort|daten|abmelden-ueberall)|'
                       r'einstellungen(/(test|paperless|paperless-benutzer))?|admin/sicherheit|admin/mail/(speichern|pruefen|test)|'
                       r'admin/berichte/(neu|[0-9a-f]{8}/(speichern|senden|loeschen))|'
                       r'admin/benutzer/(einladen|\d+/(rolle|aktiv|reset|einmal|2fa-aus|loeschen|freigeben)))$')


class Server(ThreadingHTTPServer):
    """Höchstzahl gleichzeitiger Anfragen; darüber wird die Verbindung sofort geschlossen."""
    plaetze = threading.BoundedSemaphore(64)

    def process_request(self, request, client_address):
        if not self.plaetze.acquire(blocking=False):
            return self.shutdown_request(request)
        try:
            super().process_request(request, client_address)
        except Exception:
            self.plaetze.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.plaetze.release()


class Handler(BaseHTTPRequestHandler):
    server_version = 'sortierer'
    sys_version = ''
    timeout = 30                    # langsame/hängende Verbindungen nicht ewig offen halten

    def log_message(self, *a):
        pass

    # ---------- Schutz (docs/schutzstandard.md) ----------
    def leer(self, code, warte=0):
        """Knappe Antwort ohne Seite und ohne Einzelheiten."""
        self.close_connection = True
        self.send_response(code)
        if warte: self.send_header('Retry-After', str(warte))
        self.send_header('Content-Length', '0')
        self.send_header('Connection', 'close')
        self.end_headers()

    def vorpruefung(self, wege):
        """True = weiterverarbeiten. Sonst ist die Antwort schon gesendet."""
        pfad = self.path.split('?')[0]
        status, warte = waechter.pruefe(self.ip(), pfad, self.headers.get('User-Agent', ''))
        if status:
            self.leer(status, warte); return False
        if not wege.match(pfad):
            waechter.vermerke(self.ip(), 'unbekannt', pfad)
            self.leer(404); return False
        return True

    def abgewiesen(self):
        waechter.vermerke(self.ip(), 'abgewiesen')

    def send_error(self, code, message=None, explain=None):
        # Unbekannte Methoden und kaputte Anfragen: keine Fehlerseite der Standardbibliothek
        if getattr(self, 'headers', None) is not None:
            waechter.vermerke(self.ip(), 'unbekannt', getattr(self, 'path', ''))
        self.leer(404 if code == 501 else code)

    # ---------- Grundlagen ----------
    def ip(self):
        ip = self.client_address[0]
        if ip in PROXYS and getattr(self, 'headers', None) is not None:
            weiter = [x.strip() for x in self.headers.get('X-Forwarded-For', '').split(',') if x.strip()]
            if weiter: ip = weiter[-1]
        return ip[7:] if ip.startswith('::ffff:') else ip

    def https(self):
        return os.environ.get('HTTPS', '').lower() == 'true' or (
            self.client_address[0] in PROXYS and self.headers.get('X-Forwarded-Proto') == 'https')

    def cookie(self, name):
        for teil in self.headers.get('Cookie', '').split(';'):
            k, _, v = teil.strip().partition('=')
            if k == name: return v
        return ''

    def setze_cookie(self, name, wert, max_age=None):
        c = f'{name}={wert}; Path=/; HttpOnly; SameSite=Lax'
        if self.https(): c += '; Secure'
        if max_age is not None: c += f'; Max-Age={int(max_age)}'
        return c

    def antwort(self, code, text, typ='text/html; charset=utf-8', extra=None, cookies=(), csp=None, cache='no-store'):
        daten = text.encode() if isinstance(text, str) else text
        gz = len(daten) > 1024 and typ.startswith(KOMPRIMIERBAR) and 'gzip' in self.headers.get('Accept-Encoding', '')
        if gz: daten = gzip.compress(daten, 6)
        self.send_response(code)
        self.send_header('Content-Type', typ)
        self.send_header('Content-Length', str(len(daten)))
        if gz: self.send_header('Content-Encoding', 'gzip')
        self.send_header('Vary', 'Accept-Encoding')
        self.send_header('Cache-Control', cache)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'same-origin')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Permissions-Policy', 'camera=(), microphone=(), geolocation=(), interest-cohort=()')
        self.send_header('Cross-Origin-Opener-Policy', 'same-origin')
        self.send_header('Content-Security-Policy', csp or ("default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; "
                         "img-src 'self' data:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"))
        for k, v in (extra or {}).items(): self.send_header(k, v)
        for c in cookies: self.send_header('Set-Cookie', c)
        self.end_headers()
        if self.command != 'HEAD': self.wfile.write(daten)

    def umleiten(self, ort, cookies=()):
        self.send_response(303)
        self.send_header('Location', ort)
        self.send_header('Content-Length', '0')
        self.send_header('Cache-Control', 'no-store')
        for c in cookies: self.send_header('Set-Cookie', c)
        self.end_headers()

    def gleiche_herkunft(self):
        sfs = self.headers.get('Sec-Fetch-Site')
        if sfs: return sfs in ('same-origin', 'none')
        h = self.headers.get('Origin') or self.headers.get('Referer') or ''
        return bool(h) and h != 'null' and urlparse(h).netloc == self.headers.get('Host', '')

    def formular(self):
        try: laenge = int(self.headers.get('Content-Length') or 0)
        except ValueError: raise Fehler('Ungültige Anfrage')
        if laenge < 0: raise Fehler('Ungültige Anfrage')
        if laenge > 200_000: raise Fehler('Anfrage zu groß')
        roh = self.rfile.read(laenge).decode('utf-8', 'replace')
        f = parse_qs(roh, keep_blank_values=True)
        return {k: [x.replace('\r\n', '\n') for x in v] for k, v in f.items()}

    def audit(self, ereignis, wer=None, details=''):
        speicher.protokolliere(ereignis, wer, self.ip(), details)

    # ---------- Sitzung ----------
    def nutzer(self):
        """Angemeldetes Konto (dict) oder None. Berücksichtigt die Whitelist."""
        t = self.cookie('sitzung')
        if t:
            z = speicher.eins('SELECT s.*, b.email, b.name, b.rolle, b.totp_aktiv, b.passwort_wechseln FROM sitzungen s JOIN benutzer b ON b.id=s.benutzer_id '
                              'WHERE s.token_hash=? AND s.ablauf>? AND b.aktiv=1 AND b.bestaetigt=1 AND b.vorlaeufig_gesperrt=0', schutz.token_hash(t), time.time())
            if z:
                if not z['dauerhaft']:
                    speicher.sql('UPDATE sitzungen SET ablauf=? WHERE token_hash=?', time.time() + SITZUNG_LEERLAUF, z['token_hash'])
                return {'id': z['benutzer_id'], 'email': z['email'], 'name': z['name'], 'rolle': z['rolle'],
                        'totp_aktiv': z['totp_aktiv'], 'csrf': z['csrf'], 'token_hash': z['token_hash'], 'whitelist': False,
                        'wechseln': bool(z['passwort_wechseln'])}
        if speicher.option('whitelist_wirkung') == 'ohne_anmeldung' and schutz.ip_in(self.ip(), speicher.option('whitelist_netze')):
            b = benutzer_von(speicher.option('whitelist_benutzer_id'))
            if b and b['aktiv'] and b['bestaetigt'] and not b['vorlaeufig_gesperrt']:
                return {'id': b['id'], 'email': b['email'], 'name': b['name'], 'rolle': b['rolle'], 'totp_aktiv': b['totp_aktiv'],
                        'csrf': schutz.signiere('whitelist:' + self.ip()), 'token_hash': None, 'whitelist': True, 'wechseln': False}
        return None

    def neue_sitzung(self, b, bleiben):
        t, h = schutz.neues_token()
        monate = speicher.option('angemeldet_bleiben_monate')
        dauer = monate * MONAT if bleiben and monate else SITZUNG_LEERLAUF
        speicher.einfuegen('INSERT INTO sitzungen(token_hash, benutzer_id, erstellt, ablauf, dauerhaft, csrf, ip, browser) VALUES(?,?,?,?,?,?,?,?)',
                           h, b['id'], time.time(), time.time() + dauer, 1 if bleiben and monate else 0, secrets.token_urlsafe(24),
                           self.ip(), (self.headers.get('User-Agent') or '')[:200])
        speicher.sql('UPDATE benutzer SET letzte_anmeldung=? WHERE id=?', time.time(), b['id'])
        self.audit('Anmeldung', b['email'], 'angemeldet bleiben' if bleiben and monate else '')
        return self.setze_cookie('sitzung', t, dauer if bleiben and monate else None)

    def bleiben_erlaubt(self):
        if not speicher.option('angemeldet_bleiben_monate'): return 0
        if speicher.option('whitelist_wirkung') == 'lange_anmeldung' and not schutz.ip_in(self.ip(), speicher.option('whitelist_netze')):
            return 0
        return speicher.option('angemeldet_bleiben_monate')

    def zwei_fa_fehlt(self, n):
        return speicher.option('zwei_fa') == 'pflicht' and not n['totp_aktiv'] and not n['whitelist']

    # ---------- GET ----------
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        try:
            if not self.vorpruefung(WEGE_GET): return
            self._get()
        except Exception as ex:
            print(f'Fehler GET {self.path[:80]}: {type(ex).__name__}: {ex}', flush=True)
            self.antwort(500, 'Interner Fehler', 'text/plain; charset=utf-8')

    def _get(self):
        u = urlparse(self.path)
        p, q = u.path, parse_qs(u.query)
        if p == '/healthz': return self.antwort(200, 'ok', 'text/plain')
        if p == '/api/auth/erststart':
            e = erstzugang()
            return self.antwort(200, json.dumps({'standardzugang': bool(e), 'benutzer': e or ''}), 'application/json; charset=utf-8')
        if p.startswith('/statisch/'):
            datei = STATISCH.get(p[10:])
            if not datei: return self.antwort(404, 'nicht gefunden', 'text/plain; charset=utf-8')
            # Links tragen ?v=<Inhalts-Hash> (ansicht.statisch_url) → lange zwischenspeichern
            cache = 'public, max-age=31536000, immutable' if q.get('v') == [ansicht.statisch_version(p[10:])] else 'public, max-age=300'
            with open(datei, 'rb') as f: return self.antwort(200, f.read(), STATISCH_TYP[os.path.splitext(datei)[1]], cache=cache)
        if p == '/favicon.ico': return self.umleiten('/statisch/icon.svg')
        offen = {'/anmelden': self.s_anmelden, '/anmelden/2fa': self.s_2fa, '/registrieren': self.s_registrieren,
                 '/passwort-vergessen': self.s_vergessen, '/passwort-neu': self.s_passwort_neu, '/einladung': self.s_einladung,
                 '/bestaetigen': self.s_bestaetigen, '/sperren': self.s_sperren, '/entsperren': self.s_entsperren}
        if p in offen: return offen[p](q)
        n = self.nutzer()
        if not n: return self.umleiten('/anmelden')
        if n['wechseln'] and p != '/konto': return self.umleiten('/konto')
        if self.zwei_fa_fehlt(n) and p != '/konto': return self.umleiten('/konto')
        if p in ('/', '/index.html'):
            return self.antwort(200, ansicht.status(n, n['csrf'], status_daten()))
        if p == '/live':
            try: ab = int(q.get('ab', ['-1'])[0])
            except ValueError: ab = -1
            return self.antwort(200, json.dumps(live(ab), ensure_ascii=False), 'application/json; charset=utf-8')
        if p == '/konto': return self.s_konto(n)
        if n['rolle'] != 'admin': return self.antwort(403, ansicht.einfache_seite('Kein Zugriff', 'Diese Seite ist Administratoren vorbehalten.', ('/', 'Zum Status'), 'fehler', n, n['csrf']))
        if p == '/einstellungen': return self.s_einstellungen(n)
        if p == '/admin/benutzer': return self.s_benutzer(n)
        if p == '/admin/sicherheit': return self.s_sicherheit(n)
        if p == '/admin/mail':
            return self.antwort(200, ansicht.mail_seite(n, n['csrf'], speicher.option('smtp'), mail.ANBIETER, pruef=_pruefung_smtp.pop(n['id'], None)))
        if p == '/admin/berichte': return self.s_berichte(n)
        m_b = re.fullmatch(r'/admin/berichte/([0-9a-f]{8})/vorschau', p)
        if m_b:
            b = finde_bericht(m_b.group(1))
            if not b: return self.antwort(404, 'Bericht nicht gefunden', 'text/plain; charset=utf-8')
            jetzt = datetime.now()
            _, html, _ = bericht.baue(b, bericht.sammle(b, *bericht.zeitraum(b, jetzt)), basis_adresse(self))
            # Mail-HTML nutzt Inline-Stile; keine Skripte, keine fremden Quellen
            return self.antwort(200, html, csp="default-src 'none'; style-src 'unsafe-inline'; img-src data:; frame-ancestors 'none'; base-uri 'none'")
        if p == '/admin/protokoll':
            return self.antwort(200, ansicht.protokoll(n, n['csrf'], speicher.sql('SELECT * FROM audit ORDER BY id DESC LIMIT 300')))
        self.antwort(404, 'nicht gefunden', 'text/plain; charset=utf-8')

    # ---------- POST ----------
    def do_POST(self):
        try:
            if not self.vorpruefung(WEGE_POST): return
            self._post()
        except Fehler as ex:
            self.antwort(400, str(ex), 'text/plain; charset=utf-8')
        except Exception as ex:
            print(f'Fehler POST {self.path[:80]}: {type(ex).__name__}: {ex}', flush=True)
            self.antwort(500, 'Interner Fehler', 'text/plain; charset=utf-8')

    def _post(self):
        if not self.gleiche_herkunft():
            schreibe_log(f"Aktion abgelehnt: fremde Herkunft ({(self.headers.get('Origin') or '-')[:80]})")
            return self.antwort(403, 'Herkunft nicht erlaubt', 'text/plain; charset=utf-8')
        u = urlparse(self.path)
        p, q = u.path, parse_qs(u.query)
        f = self.formular()
        g = lambda k, s='': (f.get(k) or [s])[0]
        offen = {'/anmelden': self.p_anmelden, '/anmelden/2fa': self.p_2fa, '/registrieren': self.p_registrieren,
                 '/passwort-vergessen': self.p_vergessen, '/passwort-neu': self.p_passwort_neu, '/einladung': self.p_einladung,
                 '/sperren': self.p_sperren, '/entsperren': self.p_entsperren}
        if p in offen: return offen[p](f, g, q)
        n = self.nutzer()
        if not n: return self.umleiten('/anmelden')
        if not secrets.compare_digest(g('csrf'), n['csrf'] or ''):
            return self.antwort(403, 'Formular abgelaufen – bitte die Seite neu laden.', 'text/plain; charset=utf-8')
        if p == '/abmelden':
            if n['token_hash']: speicher.sql('DELETE FROM sitzungen WHERE token_hash=?', n['token_hash'])
            self.audit('Abmeldung', n['email'])
            return self.umleiten('/anmelden', [self.setze_cookie('sitzung', '', 0)])
        if n['wechseln'] and p != '/konto/passwort': return self.umleiten('/konto')
        if p.startswith('/konto'):
            if n['whitelist']: return self.antwort(403, ansicht.einfache_seite('Mein Konto', 'Ohne Anmeldung (Whitelist) kann das Konto nicht geändert werden.', ('/', 'Zum Status'), 'warn', n, n['csrf']))
            return self.p_konto(n, p, f, g)
        if self.zwei_fa_fehlt(n): return self.umleiten('/konto')
        if n['rolle'] != 'admin': return self.antwort(403, 'Nur für Administratoren', 'text/plain; charset=utf-8')
        if p == '/jetzt':
            if not zustand['laeuft']:
                zustand['naechster'] = datetime.now(); wecker.set()
                schreibe_log('Lauf über die Statusseite angestoßen')
                for _ in range(20):
                    if zustand['laeuft']: break
                    time.sleep(0.1)
            return self.umleiten('/')
        if p == '/pause':
            if pausiert(): os.remove(PAUSE_DATEI); schreibe_log('Zeitplan fortgesetzt (Statusseite)')
            else: open(PAUSE_DATEI, 'w').close(); schreibe_log('Zeitplan pausiert (Statusseite)')
            return self.umleiten('/')
        if p == '/einstellungen': return self.p_einstellungen(n, f)
        if p == '/einstellungen/test': return self.p_einstellungen_test(n)
        if p == '/einstellungen/paperless': return self.p_paperless(n, g)
        if p == '/einstellungen/paperless-benutzer': return self.p_paperless_benutzer(n, g)
        if p == '/admin/sicherheit': return self.p_sicherheit(n, f, g)
        if p.startswith('/admin/mail'): return self.p_mail(n, p, f, g)
        if p.startswith('/admin/berichte'): return self.p_berichte(n, p, f, g)
        if p.startswith('/admin/benutzer'): return self.p_benutzer(n, p, g)
        self.antwort(404, 'nicht gefunden', 'text/plain; charset=utf-8')

    # ---------- Anmeldung ----------
    def s_anmelden(self, q, m=None, email=''):
        if self.nutzer(): return self.umleiten('/')
        einmal = speicher.option('anmeldemodus') == 'nur_einmalzugang' or q.get('einmal') == ['1']
        return self.antwort(200 if not m else 400, ansicht.anmelden(m, email, einmal, self.bleiben_erlaubt(), erstzugang=erstzugang()))

    def p_anmelden(self, f, g, q):
        email = g('email').strip()[:200]
        if schutz.zu_oft('login:ip:' + self.ip(), 30, 900) or schutz.zu_oft('login:konto:' + email.lower(), 10, 900):
            self.audit('Anmeldung gesperrt (zu viele Versuche)', email)
            self.abgewiesen()
            return self.s_anmelden(q, 'Zu viele Versuche. Bitte 15 Minuten warten.', email)
        b = speicher.eins('SELECT * FROM benutzer WHERE email=?', email)
        ok = False
        if 'einmal' in f:
            t = speicher.eins("SELECT * FROM tokens WHERE token_hash=? AND art='einmal' AND ablauf>?", schutz.token_hash(g('einmal').strip()), time.time())
            ok = bool(b and t and t['benutzer_id'] == b['id'])
            if ok: speicher.sql('DELETE FROM tokens WHERE token_hash=?', t['token_hash'])
            art = 'Einmalpasswort'
        elif speicher.option('anmeldemodus') == 'nur_einmalzugang':
            return self.s_anmelden(q, 'Anmeldung nur mit Einmalpasswort.', email)
        else:
            ok = schutz.passwort_ok(b['pw_hash'] if b else None, g('passwort'))
            art = 'Passwort'
        if not ok or not b['aktiv'] or not b['bestaetigt'] or b['vorlaeufig_gesperrt']:
            self.audit('Anmeldung fehlgeschlagen', email[:80], art)
            self.abgewiesen()
            return self.s_anmelden(q, 'Anmeldung fehlgeschlagen. E-Mail, Passwort oder Konto prüfen.', email)
        bleiben = g('bleiben') == '1' and bool(self.bleiben_erlaubt())
        if b['totp_aktiv']:
            t, h = schutz.neues_token()
            speicher.sql("DELETE FROM tokens WHERE art='vor2fa' AND benutzer_id=?", b['id'])
            speicher.einfuegen("INSERT INTO tokens(token_hash, art, benutzer_id, ablauf, daten) VALUES(?, 'vor2fa', ?, ?, ?)",
                               h, b['id'], time.time() + 300, json.dumps({'bleiben': bleiben}))
            return self.umleiten('/anmelden/2fa', [self.setze_cookie('vor2fa', t, 300)])
        return self.umleiten('/', [self.neue_sitzung(b, bleiben)])

    def s_2fa(self, q, m=None):
        if not self.cookie('vor2fa'): return self.umleiten('/anmelden')
        return self.antwort(200 if not m else 400, ansicht.zweiter_faktor(m))

    def p_2fa(self, f, g, q):
        t = speicher.eins("SELECT * FROM tokens WHERE token_hash=? AND art='vor2fa' AND ablauf>?", schutz.token_hash(self.cookie('vor2fa')), time.time())
        if not t: return self.umleiten('/anmelden')
        b = benutzer_von(t['benutzer_id'])
        if schutz.zu_oft('2fa:' + str(b['id']), 8, 900) or schutz.zu_oft('2fa:ip:' + self.ip(), 20, 900):
            speicher.sql('DELETE FROM tokens WHERE token_hash=?', t['token_hash'])
            self.audit('2FA gesperrt (zu viele Versuche)', b['email'])
            self.abgewiesen()
            return self.antwort(429, ansicht.einfache_seite('Zwei-Faktor-Anmeldung', 'Zu viele Versuche. Bitte 15 Minuten warten.', art='fehler'))
        if not self.zweiter_faktor_ok(b, g('code')):
            self.audit('2FA-Code falsch', b['email'])
            self.abgewiesen()
            return self.s_2fa(q, 'Code ungültig.')
        speicher.sql('DELETE FROM tokens WHERE token_hash=?', t['token_hash'])
        return self.umleiten('/', [self.neue_sitzung(b, json.loads(t['daten']).get('bleiben')), self.setze_cookie('vor2fa', '', 0)])

    def zweiter_faktor_ok(self, b, code):
        """TOTP oder Wiederherstellungscode (wird verbraucht)."""
        code = (code or '').strip().lower()
        if b['totp_geheim']:
            s = schutz.totp_pruefe(schutz.entschluessele(b['totp_geheim'], 'totp'), code, b['totp_letzter_schritt'])
            if s:
                speicher.sql('UPDATE benutzer SET totp_letzter_schritt=? WHERE id=?', s, b['id'])
                return True
        codes = json.loads(b['wiederherstellung'] or '[]')
        h = schutz.token_hash(code)
        if h in codes:
            codes.remove(h)
            speicher.sql('UPDATE benutzer SET wiederherstellung=? WHERE id=?', json.dumps(codes), b['id'])
            self.audit('Wiederherstellungscode benutzt', b['email'], f'{len(codes)} übrig')
            return True
        return False

    # ---------- Registrierung ----------
    def registrierung_offen(self):
        return speicher.option('registrierung_offen') and mail_moeglich()

    def stempel(self):
        ts = str(int(time.time()))
        return ts + '.' + schutz.signiere('reg:' + ts)

    def s_registrieren(self, q, m=None, werte=None):
        return self.antwort(200 if not m else 400, ansicht.registrieren(m, self.registrierung_offen(), werte, self.stempel()))

    def p_registrieren(self, f, g, q):
        if not self.registrierung_offen(): return self.s_registrieren(q)
        werte = {'name': g('name').strip()[:100], 'email': g('email').strip()[:200]}
        ts, _, sig = g('stempel').partition('.')
        alter = time.time() - int(ts) if ts.isdigit() else -1
        if g('webseite') or not secrets.compare_digest(sig, schutz.signiere('reg:' + ts)) or not 3 <= alter <= 3600:
            self.audit('Registrierung abgewiesen (Bot-Schutz)')
            return self.s_registrieren(q, 'Bitte das Formular erneut ausfüllen.', werte)
        if schutz.zu_oft('reg:ip:' + self.ip(), 5, 3600) or schutz.zu_oft('reg:mail:' + werte['email'].lower(), 3, 3600):
            self.abgewiesen()
            return self.s_registrieren(q, 'Zu viele Registrierungen. Bitte später erneut versuchen.', werte)
        if not EMAIL_RE.match(werte['email']) or not werte['name']:
            return self.s_registrieren(q, 'Bitte Name und eine gültige E-Mail-Adresse angeben.', werte)
        fehler = schutz.passwort_fehler(g('passwort'), werte['email']) or (g('passwort') != g('passwort2') and 'Die Passwörter stimmen nicht überein.')
        if fehler: return self.s_registrieren(q, fehler, werte)
        if not waechter.registrierung(self.ip(), speicher.option('registrierungen_je_stunde')):
            return self.antwort(429, ansicht.einfache_seite('Registrieren', anfrageschutz.REGISTRIERUNG_GESPERRT, art='fehler'))
        if not speicher.eins('SELECT id FROM benutzer WHERE email=?', werte['email']):
            bid = speicher.einfuegen('INSERT INTO benutzer(email, name, pw_hash, rolle, bestaetigt, erstellt) VALUES(?,?,?,?,0,?)',
                                     werte['email'], werte['name'], schutz.passwort_hash(g('passwort')), 'nutzer', time.time())
            t, h = schutz.neues_token()
            speicher.einfuegen("INSERT INTO tokens(token_hash, art, benutzer_id, ablauf) VALUES(?, 'bestaetigung', ?, ?)", h, bid, time.time() + 86400)
            try:
                mail.sende(werte['email'], 'Paperless-Sortierer: Konto bestätigen',
                           f"Hallo {werte['name']},\n\nbitte bestätige dein Konto (Link gilt 24 Stunden):\n{basis_adresse()}/bestaetigen?t={t}\n\n"
                           'Wenn du dich nicht registriert hast, ignoriere diese Mail.')
                self.audit('Registrierung', werte['email'])
            except Exception as ex:
                self.audit('Registrierungs-Mail fehlgeschlagen', werte['email'], mail.fehlertext(ex))
        return self.antwort(200, ansicht.einfache_seite('Registrieren', 'Fast fertig: Wenn die Adresse gültig ist, kommt eine E-Mail mit einem Bestätigungslink.'))

    def s_bestaetigen(self, q):
        t = speicher.eins("SELECT * FROM tokens WHERE token_hash=? AND art='bestaetigung' AND ablauf>?", schutz.token_hash((q.get('t') or [''])[0]), time.time())
        if not t: return self.antwort(400, ansicht.einfache_seite('Bestätigung', 'Der Link ist ungültig oder abgelaufen.', art='fehler'))
        speicher.sql('UPDATE benutzer SET bestaetigt=1 WHERE id=?', t['benutzer_id'])
        speicher.sql('DELETE FROM tokens WHERE token_hash=?', t['token_hash'])
        b = benutzer_von(t['benutzer_id'])
        self.audit('Konto bestätigt', b['email'] if b else None)
        return self.antwort(200, ansicht.einfache_seite('Bestätigung', 'Konto bestätigt. Du kannst dich jetzt anmelden.'))

    # ---------- Passwort vergessen / neu / Einladung ----------
    def s_vergessen(self, q, m=None):
        return self.antwort(200, ansicht.passwort_vergessen(m, mail_moeglich()))

    def p_vergessen(self, f, g, q):
        if not mail_moeglich(): return self.s_vergessen(q)
        email = g('email').strip()[:200]
        neutral = ('ok', 'Wenn ein Konto zu dieser Adresse gehört, ist eine E-Mail unterwegs.')
        if schutz.zu_oft('reset:ip:' + self.ip(), 10, 3600) or schutz.zu_oft('reset:mail:' + email.lower(), 3, 3600):
            self.abgewiesen()
            return self.s_vergessen(q, neutral)
        b = speicher.eins('SELECT * FROM benutzer WHERE email=? AND aktiv=1 AND bestaetigt=1 AND vorlaeufig_gesperrt=0', email)
        if b and EMAIL_RE.match(b['email']):
            t = self.reset_token(b['id'])
            sperr_t, sperr_h = schutz.neues_token()
            speicher.einfuegen("INSERT INTO tokens(token_hash, art, benutzer_id, ablauf) VALUES(?, 'sperre', ?, ?)", sperr_h, b['id'], time.time() + 7 * 86400)
            try:
                mail.sende(b['email'], 'Paperless-Sortierer: Passwort zurücksetzen',
                           f"Hallo,\n\nmit diesem Link legst du ein neues Passwort fest (gilt 1 Stunde, nur einmal):\n{basis_adresse()}/passwort-neu?t={t}\n\n"
                           f"Das warst du nicht? Dann sperre das Konto vorläufig (alle Links und Anmeldungen werden ungültig):\n"
                           f"{basis_adresse()}/sperren?t={sperr_t}\n")
                self.audit('Passwort-Link angefordert', b['email'])
            except Exception as ex:
                self.audit('Passwort-Mail fehlgeschlagen', b['email'], mail.fehlertext(ex))
        return self.s_vergessen(q, neutral)

    def reset_token(self, bid, dauer=3600):
        t, h = schutz.neues_token()
        speicher.sql("DELETE FROM tokens WHERE art='reset' AND benutzer_id=?", bid)
        speicher.einfuegen("INSERT INTO tokens(token_hash, art, benutzer_id, ablauf) VALUES(?, 'reset', ?, ?)", h, bid, time.time() + dauer)
        return t

    def token(self, art, t):
        return speicher.eins('SELECT * FROM tokens WHERE token_hash=? AND art=? AND ablauf>?', schutz.token_hash(t), art, time.time())

    def s_passwort_neu(self, q, m=None):
        t = (q.get('t') or [''])[0]
        z = self.token('reset', t)
        if not z: return self.antwort(400, ansicht.einfache_seite('Neues Passwort', 'Der Link ist ungültig oder abgelaufen.', art='fehler'))
        return self.antwort(200 if not m else 400, ansicht.neues_passwort(t, m, email=benutzer_von(z['benutzer_id'])['email']))

    def p_passwort_neu(self, f, g, q):
        t = g('t')
        z = self.token('reset', t)
        if not z: return self.s_passwort_neu({'t': [t]})
        b = benutzer_von(z['benutzer_id'])
        fehler = schutz.passwort_fehler(g('passwort'), b['email']) or (g('passwort') != g('passwort2') and 'Die Passwörter stimmen nicht überein.')
        if fehler: return self.s_passwort_neu({'t': [t]}, fehler)
        speicher.sql('UPDATE benutzer SET pw_hash=? WHERE id=?', schutz.passwort_hash(g('passwort')), b['id'])
        speicher.sql('DELETE FROM tokens WHERE token_hash=?', z['token_hash'])
        speicher.sql('DELETE FROM sitzungen WHERE benutzer_id=?', b['id'])
        self.audit('Passwort zurückgesetzt (Link)', b['email'])
        return self.antwort(200, ansicht.einfache_seite('Neues Passwort', 'Passwort gespeichert. Bitte neu anmelden.'))

    def s_einladung(self, q, m=None):
        t = (q.get('t') or [''])[0]
        z = self.token('einladung', t)
        if not z: return self.antwort(400, ansicht.einfache_seite('Einladung', 'Der Link ist ungültig oder abgelaufen.', art='fehler'))
        return self.antwort(200 if not m else 400, ansicht.neues_passwort(t, m, 'Einladung annehmen', True, json.loads(z['daten'])['email']))

    def p_einladung(self, f, g, q):
        t = g('t')
        z = self.token('einladung', t)
        if not z: return self.s_einladung({'t': [t]})
        d = json.loads(z['daten'])
        name = g('name').strip()[:100]
        fehler = (not name and 'Bitte einen Namen angeben.') or schutz.passwort_fehler(g('passwort'), d['email']) or \
            (g('passwort') != g('passwort2') and 'Die Passwörter stimmen nicht überein.')
        if fehler: return self.s_einladung({'t': [t]}, fehler)
        if speicher.eins('SELECT id FROM benutzer WHERE email=?', d['email']):
            speicher.sql('DELETE FROM tokens WHERE token_hash=?', z['token_hash'])
            return self.antwort(400, ansicht.einfache_seite('Einladung', 'Zu dieser Adresse gibt es schon ein Konto.', art='fehler'))
        speicher.einfuegen('INSERT INTO benutzer(email, name, pw_hash, rolle, bestaetigt, erstellt) VALUES(?,?,?,?,1,?)',
                           d['email'], name, schutz.passwort_hash(g('passwort')), d['rolle'], time.time())
        speicher.sql('DELETE FROM tokens WHERE token_hash=?', z['token_hash'])
        self.audit('Einladung angenommen', d['email'], d['rolle'])
        return self.antwort(200, ansicht.einfache_seite('Einladung', 'Konto angelegt. Du kannst dich jetzt anmelden.'))

    # ---------- Sperr-Link (docs/security.md, Abschnitt 2) ----------
    def s_sperren(self, q, m=None):
        return self.antwort(200, ansicht.sperren_bestaetigen((q.get('t') or [''])[0], m))

    def p_sperren(self, f, g, q):
        if schutz.zu_oft('sperre:ip:' + self.ip(), 20, 3600):
            self.abgewiesen()
            return self.antwort(429, 'Zu viele Versuche', 'text/plain; charset=utf-8')
        z = self.token('sperre', g('t'))
        if z:
            b = benutzer_von(z['benutzer_id'])
            speicher.sql('UPDATE benutzer SET vorlaeufig_gesperrt=1 WHERE id=?', z['benutzer_id'])
            speicher.sql("DELETE FROM tokens WHERE benutzer_id=? AND art IN ('reset', 'sperre', 'vor2fa', 'einmal', 'totp_neu')", z['benutzer_id'])
            speicher.sql('DELETE FROM sitzungen WHERE benutzer_id=?', z['benutzer_id'])
            self.audit('Konto vorläufig gesperrt (Sperr-Link aus Reset-Mail)', b['email'] if b else None)
        return self.antwort(200, ansicht.einfache_seite('Konto sperren', 'Erledigt. Falls der Link gültig war, ist das Konto jetzt vorläufig gesperrt.'))

    def s_entsperren(self, q, m=None, email=''):
        return self.antwort(200 if not m else 400, ansicht.entsperren(m, email))

    def p_entsperren(self, f, g, q):
        email = g('email').strip()[:200]
        if schutz.zu_oft('entsp:ip:' + self.ip(), 10, 900) or schutz.zu_oft('entsp:' + email.lower(), 5, 900):
            self.abgewiesen()
            return self.s_entsperren(q, 'Zu viele Versuche. Bitte 15 Minuten warten.', email)
        b = speicher.eins('SELECT * FROM benutzer WHERE email=?', email)
        if not (b and b['vorlaeufig_gesperrt'] and b['totp_aktiv'] and b['totp_geheim']):
            return self.s_entsperren(q, 'Freigabe nicht möglich. Ohne Zwei-Faktor-Anmeldung kann nur ein Administrator freigeben.', email)
        s = schutz.totp_pruefe(schutz.entschluessele(b['totp_geheim'], 'totp'), g('code'), b['totp_letzter_schritt'])
        if not s:
            self.audit('Selbstfreigabe fehlgeschlagen', b['email'])
            self.abgewiesen()
            return self.s_entsperren(q, 'Code ungültig.', email)
        speicher.sql('UPDATE benutzer SET vorlaeufig_gesperrt=0, totp_letzter_schritt=? WHERE id=?', s, b['id'])
        self.audit('Vorläufige Sperre aufgehoben (2FA-Code)', b['email'])
        return self.antwort(200, ansicht.einfache_seite('Konto freigeben', 'Konto freigegeben. Bitte jetzt das Passwort ändern, falls es jemand kennen könnte.'))

    # ---------- Mein Konto ----------
    def s_konto(self, n, m=None, codes=None):
        b = benutzer_von(n['id'])
        n = dict(n, zwei_fa_pflicht=speicher.option('zwei_fa') == 'pflicht')
        einrichtung = None
        neu = speicher.eins("SELECT * FROM tokens WHERE art='totp_neu' AND benutzer_id=? AND ablauf>?", n['id'], time.time())
        if neu and not b['totp_aktiv']:
            import segno
            geheim = schutz.entschluessele(json.loads(neu['daten'])['geheim'], 'totp')
            einrichtung = {'geheim': geheim, 'svg': segno.make(schutz.totp_uri(geheim, b['email']), error='m').svg_inline(scale=4, border=2)}
        if speicher.option('zwei_fa') == 'aus' and not b['totp_aktiv'] and not einrichtung:
            m = m or ('ok', 'Die Zwei-Faktor-Anmeldung ist vom Administrator ausgeschaltet.')
        return self.antwort(200, ansicht.konto(n, n['csrf'], b, m, einrichtung, codes, self.zwei_fa_fehlt(n),
                                               zwei_fa_aus=speicher.option('zwei_fa') == 'aus', wechseln=n.get('wechseln', False)))

    def p_konto(self, n, p, f, g):
        b = benutzer_von(n['id'])
        if p == '/konto/2fa/einrichten':
            if speicher.option('zwei_fa') == 'aus' or b['totp_aktiv']: return self.umleiten('/konto')
            speicher.sql("DELETE FROM tokens WHERE art='totp_neu' AND benutzer_id=?", b['id'])
            t, h = schutz.neues_token()
            speicher.einfuegen("INSERT INTO tokens(token_hash, art, benutzer_id, ablauf, daten) VALUES(?, 'totp_neu', ?, ?, ?)", h, b['id'],
                               time.time() + 900, json.dumps({'geheim': schutz.verschluessele(schutz.totp_geheimnis(), 'totp')}))
            return self.umleiten('/konto')
        if p == '/konto/2fa/an':
            neu = speicher.eins("SELECT * FROM tokens WHERE art='totp_neu' AND benutzer_id=? AND ablauf>?", b['id'], time.time())
            if not neu: return self.s_konto(n, 'Die Einrichtung ist abgelaufen. Bitte neu starten.')
            if schutz.zu_oft('2fa:' + str(b['id']), 8, 900): return self.s_konto(n, 'Zu viele Versuche. Bitte 15 Minuten warten.')
            verschl = json.loads(neu['daten'])['geheim']
            s = schutz.totp_pruefe(schutz.entschluessele(verschl, 'totp'), g('code'))
            if not s: return self.s_konto(n, 'Code ungültig. Uhrzeit des Telefons prüfen und erneut versuchen.')
            codes, hashes = schutz.wiederherstellungscodes()
            speicher.sql('UPDATE benutzer SET totp_geheim=?, totp_aktiv=1, totp_letzter_schritt=?, wiederherstellung=? WHERE id=?',
                         verschl, s, json.dumps(hashes), b['id'])
            speicher.sql("DELETE FROM tokens WHERE art='totp_neu' AND benutzer_id=?", b['id'])
            self.audit('2FA eingeschaltet', b['email'])
            return self.s_konto(dict(n, totp_aktiv=1), ('ok', 'Zwei-Faktor-Anmeldung ist eingeschaltet.'), codes)
        if p in ('/konto/2fa/aus', '/konto/2fa/codes'):
            if not b['totp_aktiv']: return self.umleiten('/konto')
            if schutz.zu_oft('2fa:' + str(b['id']), 8, 900): return self.s_konto(n, 'Zu viele Versuche. Bitte 15 Minuten warten.')
            if not self.zweiter_faktor_ok(b, g('code')): return self.s_konto(n, 'Code ungültig.')
            if p == '/konto/2fa/aus':
                if speicher.option('zwei_fa') == 'pflicht': return self.s_konto(n, 'Die Zwei-Faktor-Anmeldung ist Pflicht.')
                speicher.sql("UPDATE benutzer SET totp_geheim=NULL, totp_aktiv=0, wiederherstellung='[]' WHERE id=?", b['id'])
                self.audit('2FA ausgeschaltet', b['email'])
                return self.s_konto(dict(n, totp_aktiv=0), ('ok', 'Zwei-Faktor-Anmeldung ist ausgeschaltet.'))
            codes, hashes = schutz.wiederherstellungscodes()
            speicher.sql('UPDATE benutzer SET wiederherstellung=? WHERE id=?', json.dumps(hashes), b['id'])
            self.audit('Neue Wiederherstellungscodes', b['email'])
            return self.s_konto(n, ('ok', 'Neue Codes erzeugt; die alten gelten nicht mehr.'), codes)
        if self.zwei_fa_fehlt(n) and not n['wechseln']: return self.umleiten('/konto')
        if p == '/konto/passwort':
            if schutz.zu_oft('pwwechsel:' + str(b['id']), 10, 900): return self.s_konto(n, 'Zu viele Versuche. Bitte 15 Minuten warten.')
            if not schutz.passwort_ok(b['pw_hash'], g('alt')): return self.s_konto(n, 'Das aktuelle Passwort stimmt nicht.')
            fehler = schutz.passwort_fehler(g('passwort'), b['email']) or (g('passwort') != g('passwort2') and 'Die neuen Passwörter stimmen nicht überein.')
            if fehler: return self.s_konto(n, fehler)
            if schutz.passwort_ok(b['pw_hash'], g('passwort')): return self.s_konto(n, 'Bitte ein neues Passwort wählen.')
            speicher.sql('UPDATE benutzer SET pw_hash=?, passwort_wechseln=0 WHERE id=?', schutz.passwort_hash(g('passwort')), b['id'])
            if n['wechseln']: speicher.setze_option('erstzugang_standard', False)
            speicher.sql('DELETE FROM sitzungen WHERE benutzer_id=? AND token_hash<>?', b['id'], n['token_hash'])
            self.audit('Passwort geändert', b['email'], 'Pflichtwechsel' if n['wechseln'] else '')
            if n['wechseln']: return self.umleiten('/')
            return self.s_konto(n, ('ok', 'Passwort geändert. Andere Geräte wurden abgemeldet.'))
        if p == '/konto/daten':
            if schutz.zu_oft('kontodaten:' + str(b['id']), 10, 900): return self.s_konto(n, 'Zu viele Versuche. Bitte 15 Minuten warten.')
            if not schutz.passwort_ok(b['pw_hash'], g('alt')): return self.s_konto(n, 'Das aktuelle Passwort stimmt nicht.')
            name, email = g('name').strip()[:100], g('email').strip()[:200]
            if not name or not (EMAIL_RE.match(email) or email == b['email']): return self.s_konto(n, 'Bitte Name und eine gültige E-Mail-Adresse angeben.')
            andere = speicher.eins('SELECT id FROM benutzer WHERE email=? AND id<>?', email, b['id'])
            if andere: return self.s_konto(n, 'Diese E-Mail-Adresse ist schon vergeben.')
            speicher.sql('UPDATE benutzer SET name=?, email=? WHERE id=?', name, email, b['id'])
            self.audit('Kontodaten geändert', email, f'vorher {b["email"]}' if email != b['email'] else '')
            return self.s_konto(dict(n, email=email, name=name), ('ok', 'Gespeichert.'))
        if p == '/konto/abmelden-ueberall':
            speicher.sql('DELETE FROM sitzungen WHERE benutzer_id=? AND token_hash<>?', b['id'], n['token_hash'])
            self.audit('Andere Sitzungen beendet', b['email'])
            return self.s_konto(n, ('ok', 'Andere Sitzungen beendet.'))
        self.antwort(404, 'nicht gefunden', 'text/plain; charset=utf-8')

    # ---------- Admin: Einstellungen ----------
    def s_einstellungen(self, n, m=None, E=None, tests=None):
        E = E or einstellungen.lade(DATEN)
        return self.antwort(200 if not m or m[0] == 'ok' else 400,
                            ansicht_einstellungen(n, E, m, tests))

    def p_einstellungen(self, n, f):
        alt = einstellungen.lade(DATEN)
        neu = einstellungen_seite.aus_formular(alt, f)
        fehler = einstellungen.pruefe(neu)
        g = lambda k: (f.get(k) or [''])[0]
        schluessel_neu, loeschen = g('ki_schluessel').strip(), g('ki_schluessel_loeschen') == '1'
        if len(schluessel_neu) > 500 or any(c.isspace() for c in schluessel_neu): fehler.append('API-Schlüssel ungültig')
        hat_schluessel = bool(schluessel_neu) or (bool(ki_schluessel()) and not loeschen)
        if neu['ki']['anbieter'] == 'ollama_cloud' and not hat_schluessel: fehler.append('Für Ollama Cloud den API-Schlüssel eintragen')
        if fehler: return self.s_einstellungen(n, ('fehler', 'Nicht gespeichert: ' + '; '.join(fehler)), neu)
        einstellungen.speichere(DATEN, neu)
        geaendert = [k for k in neu if neu[k] != alt.get(k)]
        if schluessel_neu:
            speicher.setze_option('ki_api_schluessel', schutz.verschluessele(schluessel_neu, 'ki')); geaendert.append('API-Schlüssel (neu)')
        elif loeschen:
            speicher.setze_option('ki_api_schluessel', ''); geaendert.append('API-Schlüssel (gelöscht)')
        if neu['ki'] != alt['ki'] and einstellungen.ki_extern(neu['ki']):
            self.audit('KI außerhalb des eigenen Netzes eingestellt (Einverständnis bestätigt)', n['email'], einstellungen.ki_adresse(neu['ki']))
        self.audit('Sortierer-Einstellungen geändert', n['email'], ', '.join(geaendert) or 'keine Änderung')
        return self.s_einstellungen(n, ('ok', 'Gespeichert. Gilt ab dem nächsten Lauf.'))

    def p_einstellungen_test(self, n):
        E = einstellungen.lade(DATEN)
        ok_p, t_p = quellen.paperless_test()
        modelle, fehler = ki_modelle(E)
        if fehler: ok_k, t_k = False, fehler
        elif E['ki']['modell'] in modelle: ok_k, t_k = True, f"erreichbar, Modell {E['ki']['modell']} vorhanden"
        else: ok_k, t_k = False, f"erreichbar, aber Modell {E['ki']['modell']} fehlt ({len(modelle)} andere installiert)"
        quellen.paperless_listen(neu=True)
        return self.s_einstellungen(n, tests=[('Paperless', ok_p, t_p), ('KI (Ollama)', ok_k, t_k)])

    def p_paperless(self, n, g):
        url, zugangswert, loeschen = g('pl_url').strip().rstrip('/'), g('pl_token').strip(), g('pl_token_loeschen') == '1'
        if url and not re.match(r'^https?://[^\s/?#]+(/[^\s?#]*)?$', url):
            return self.s_einstellungen(n, ('fehler', 'Die Paperless-Adresse muss mit http:// oder https:// beginnen.'))
        if len(zugangswert) > 200 or any(c.isspace() for c in zugangswert):
            return self.s_einstellungen(n, ('fehler', 'Das Token ist ungültig.'))
        geaendert = []
        if url != speicher.option('paperless_url'): speicher.setze_option('paperless_url', url); geaendert.append('Adresse')
        if zugangswert: speicher.setze_option('paperless_token', schutz.verschluessele(zugangswert, 'paperless')); geaendert.append('Token (neu)')
        elif loeschen: speicher.setze_option('paperless_token', ''); geaendert.append('Token (gelöscht)')
        wende_paperless_an()
        self.audit('Paperless-Verbindung geändert', n['email'], ', '.join(geaendert) or 'keine Änderung')
        ok, t = quellen.paperless_test()
        return self.s_einstellungen(n, ('ok' if ok else 'warn', ('Gespeichert. ' if geaendert else '') + 'Test: ' + t))

    def p_paperless_benutzer(self, n, g):
        url = (g('pl_url').strip() or paperless_zugang()[0]).rstrip('/')
        admin, pw, name = g('pl_admin').strip(), g('pl_admin_passwort'), g('pl_name').strip() or 'sortierer'
        if not re.match(r'^https?://[^\s/?#]+(/[^\s?#]*)?$', url):
            return self.s_einstellungen(n, ('fehler', 'Zuerst die Paperless-Adresse eintragen (http:// oder https://).'))
        if not admin or not pw: return self.s_einstellungen(n, ('fehler', 'Admin-Benutzer und -Passwort von Paperless eintragen.'))
        if schutz.zu_oft('pl-einrichtung', 10, 3600):
            return self.s_einstellungen(n, ('fehler', 'Zu viele Versuche – bitte in einer Stunde erneut.'))
        try:
            erg = paperless_konto.einrichten(url, admin, pw, name, g('pl_uebernehmen') == '1')
        except paperless_konto.EinrichtungsFehler as ex:
            self.audit('Paperless-Benutzer einrichten fehlgeschlagen', n['email'], str(ex)[:200])
            return self.s_einstellungen(n, ('fehler', str(ex)))
        speicher.setze_option('paperless_url', url)
        speicher.setze_option('paperless_token', schutz.verschluessele(erg['token'], 'paperless'))
        speicher.setze_option('paperless_benutzer', erg['name'])
        wende_paperless_an()
        self.audit('Paperless-Benutzer eingerichtet', n['email'], f"{erg['name']} ({'neu' if erg['neu'] else 'übernommen'}), Mindestrechte")
        text = (f"Benutzer „{erg['name']}“ in Paperless {'angelegt' if erg['neu'] else 'übernommen'}, Mindestrechte gesetzt, "
                f"Token gespeichert. Er sieht {erg['sichtbar']} Dokumente")
        if erg['gesamt'] is not None and erg['sichtbar'] != erg['gesamt']:
            return self.s_einstellungen(n, ('warn', text + f" von {erg['gesamt']}. Die übrigen gehören anderen Benutzern – "
                                                   'freigeben wie in der Anleitung (Abschnitt 3) beschrieben.'))
        return self.s_einstellungen(n, ('ok', text + '.'))

    # ---------- Admin: Sicherheit ----------
    def s_sicherheit(self, n, m=None):
        o = {k: speicher.option(k) for k in speicher.OPTIONEN_STANDARD}
        liste = speicher.sql('SELECT id, email, rolle FROM benutzer WHERE aktiv=1 AND bestaetigt=1 ORDER BY email')
        return self.antwort(200 if not m or m[0] == 'ok' else 400,
                            ansicht.sicherheit(n, n['csrf'], o, liste, m, mail.eingerichtet(), self.ip()))

    def p_sicherheit(self, n, f, g):
        netze, falsch = [], []
        for z in g('whitelist_netze').split('\n'):
            if not z.strip(): continue
            x = schutz.netz_gueltig(z)
            (netze.append(x) if x else falsch.append(z.strip()))
        if falsch: return self.s_sicherheit(n, ('fehler', 'Ungültige Netzbereiche: ' + ', '.join(falsch[:5])))
        monate = int(g('angemeldet_bleiben_monate', '0')) if g('angemeldet_bleiben_monate', '0').isdigit() else -1
        wirkung, zwei, modus = g('whitelist_wirkung'), g('zwei_fa'), g('anmeldemodus')
        wl_id = int(g('whitelist_benutzer_id')) if g('whitelist_benutzer_id').isdigit() else None
        adresse = g('oeffentliche_adresse').strip().rstrip('/')
        if monate not in (0, 1, 3, 6, 9, 12) or wirkung not in ('aus', 'ohne_anmeldung', 'lange_anmeldung') \
                or zwei not in ('aus', 'optional', 'pflicht') or modus not in ('normal', 'nur_einmalzugang'):
            return self.s_sicherheit(n, ('fehler', 'Ungültige Auswahl.'))
        if adresse and not re.match(r'^https?://[^\s/?#]+(/[^\s?#]*)?$', adresse):
            return self.s_sicherheit(n, ('fehler', 'Die öffentliche Adresse muss mit http:// oder https:// beginnen.'))
        if wirkung != 'aus' and not netze:
            return self.s_sicherheit(n, ('fehler', 'Für die Whitelist mindestens einen Netzbereich eintragen.'))
        if wirkung == 'ohne_anmeldung' and not (wl_id and benutzer_von(wl_id)):
            return self.s_sicherheit(n, ('fehler', 'Für Zugriffe ohne Anmeldung ein Konto wählen.'))
        reg = g('registrierung_offen') == '1'
        je_stunde = g('registrierungen_je_stunde').strip() or str(speicher.option('registrierungen_je_stunde'))
        if not (je_stunde.isdigit() and int(je_stunde) <= 1000):
            return self.s_sicherheit(n, ('fehler', 'Registrierungen je Stunde: bitte eine Zahl von 0 bis 1000.'))
        if reg and not (mail.eingerichtet() and adresse):
            return self.s_sicherheit(n, ('fehler', 'Selbstregistrierung braucht eingerichtete E-Mail und die öffentliche Adresse.'))
        neu = {'registrierungen_je_stunde': int(je_stunde), 'registrierung_offen': reg, 'zwei_fa': zwei, 'angemeldet_bleiben_monate': monate, 'whitelist_netze': netze,
               'whitelist_wirkung': wirkung, 'whitelist_benutzer_id': wl_id, 'anmeldemodus': modus, 'oeffentliche_adresse': adresse}
        alt = {k: speicher.option(k) for k in neu}
        for k, v in neu.items(): speicher.setze_option(k, v)
        details = '; '.join(f'{k}: {json.dumps(alt[k], ensure_ascii=False)} → {json.dumps(v, ensure_ascii=False)}' for k, v in neu.items() if alt[k] != v)
        self.audit('Sicherheitseinstellungen geändert', n['email'], details or 'keine Änderung')
        return self.s_sicherheit(n, ('ok', 'Gespeichert.'))

    # ---------- Admin: E-Mail ----------
    def p_mail(self, n, p, f, g):
        if p == '/admin/mail/speichern':
            s = speicher.option('smtp')
            port = g('port').strip()
            s.update(host=g('host').strip()[:200], port=int(port) if port.isdigit() and 0 < int(port) < 65536 else s['port'],
                     benutzer=g('benutzer').strip()[:200], von=g('von').strip()[:200], ssl=g('ssl') == '1')
            if g('passwort'):
                s['passwort_verschl'] = schutz.verschluessele(g('passwort'), 'smtp')
            speicher.setze_option('smtp', s)
            self.audit('E-Mail-Einstellungen geändert', n['email'], f"{s['host']}:{s['port']}" + (', Passwort neu' if g('passwort') else ''))
            if 'application/json' in self.headers.get('Accept', ''):
                return self.antwort(200, json.dumps({'ok': True, 'meldung': f'Gespeichert ({datetime.now():%H:%M:%S})'}), 'application/json')
            return self.umleiten('/admin/mail')
        if p == '/admin/mail/pruefen':
            try:
                _pruefung_smtp[n['id']] = (True, 'Verbindung und Anmeldung in Ordnung: ' + mail.pruefe(), datetime.now().strftime('%d.%m.%Y %H:%M:%S'))
            except Exception as ex:
                _pruefung_smtp[n['id']] = (False, 'Fehlgeschlagen: ' + mail.fehlertext(ex), datetime.now().strftime('%d.%m.%Y %H:%M:%S'))
            return self.umleiten('/admin/mail')
        if p == '/admin/mail/test':
            an = g('an').strip()
            if not EMAIL_RE.match(an): return self.antwort(400, ansicht.mail_seite(n, n['csrf'], speicher.option('smtp'), mail.ANBIETER, 'Ungültige Empfängeradresse.'))
            if schutz.zu_oft('testmail:' + str(n['id']), 10, 3600): return self.antwort(429, 'Zu viele Test-Mails', 'text/plain; charset=utf-8')
            try:
                mail.sende(an, 'Paperless-Sortierer: Test-Mail', 'Diese Test-Mail bestätigt, dass der E-Mail-Versand funktioniert.')
                m = ('ok', f'Test-Mail an {an} gesendet.')
                self.audit('Test-Mail gesendet', n['email'], an)
            except Exception as ex:
                m = ('fehler', 'Senden fehlgeschlagen: ' + mail.fehlertext(ex))
            return self.antwort(200, ansicht.mail_seite(n, n['csrf'], speicher.option('smtp'), mail.ANBIETER, m))
        self.antwort(404, 'nicht gefunden', 'text/plain; charset=utf-8')

    # ---------- Admin: Berichte ----------
    def s_berichte(self, n, m=None, code=200):
        return self.antwort(code, berichte_seite.seite(n, n['csrf'], speicher.option('berichte'), mail.eingerichtet(), admin_adressen(), m))

    def p_berichte(self, n, p, f, g):
        if p == '/admin/berichte/neu':
            with _berichte_sperre:
                liste = speicher.option('berichte')
                if len(liste) >= bericht.MAX_BERICHTE: return self.s_berichte(n, 'Höchstens 10 Berichte.', 400)
                b = bericht.neu(g('vorlage'))
                liste.append(b); speicher.setze_option('berichte', liste)
            self.audit('Bericht angelegt', n['email'], b['name'])
            return self.s_berichte(n, ('ok', f"Bericht „{b['name']}“ angelegt und eingeschaltet ({bericht.beschreibe(b)})."))
        m_b = re.fullmatch(r'/admin/berichte/([0-9a-f]{8})/(speichern|senden|loeschen)', p)
        if not m_b or not finde_bericht(m_b.group(1)): return self.antwort(404, 'Bericht nicht gefunden', 'text/plain; charset=utf-8')
        bid, aktion = m_b.groups()
        if aktion == 'loeschen':
            with _berichte_sperre:
                liste = speicher.option('berichte'); alt = next(x for x in liste if x['id'] == bid)
                speicher.setze_option('berichte', [x for x in liste if x['id'] != bid])
            self.audit('Bericht gelöscht', n['email'], alt.get('name', ''))
            return self.s_berichte(n, ('ok', 'Bericht gelöscht.'))
        if aktion == 'senden':
            if schutz.zu_oft('bericht:' + str(n['id']), 10, 3600): return self.s_berichte(n, 'Zu viele Versuche – bitte später.', 429)
            ok, text = sende_bericht(finde_bericht(bid), datetime.now(), planmaessig=False)
            self.audit('Bericht gesendet' if ok else 'Bericht fehlgeschlagen', n['email'], text)
            return self.s_berichte(n, ('ok' if ok else 'fehler', text))
        # speichern
        name = g('name').strip()[:60]
        rhythmus, uhrzeit = g('rhythmus'), g('uhrzeit').strip()
        empf = [x.strip() for x in g('empfaenger').replace(';', ',').split(',') if x.strip()]
        falsch = [x for x in empf if not EMAIL_RE.match(x)]
        if not name: return self.s_berichte(n, 'Bitte einen Namen angeben.', 400)
        if rhythmus not in dict(bericht.RHYTHMEN): return self.s_berichte(n, 'Unbekannter Rhythmus.', 400)
        if not bericht.UHR_RE.match(uhrzeit): return self.s_berichte(n, 'Uhrzeit bitte als HH:MM.', 400)
        if falsch: return self.s_berichte(n, 'Ungültige Empfänger: ' + ', '.join(falsch[:5]), 400)
        if len(empf) > 20: return self.s_berichte(n, 'Höchstens 20 Empfänger.', 400)
        wt = g('wochentag'); mt = g('monatstag')
        inhalte = [k for k, _ in bericht.INHALTE if g('inhalt_' + k) == '1']
        if not inhalte: return self.s_berichte(n, 'Bitte mindestens einen Inhalt wählen.', 400)
        with _berichte_sperre:
            liste = speicher.option('berichte')
            for b in liste:
                if b['id'] != bid: continue
                war_aktiv = b.get('aktiv')
                b.update(name=name, aktiv=g('aktiv') == '1', rhythmus=rhythmus, uhrzeit=uhrzeit, empfaenger=empf,
                         wochentag=int(wt) if wt.isdigit() and int(wt) < 7 else 0,
                         monatstag=min(28, max(1, int(mt))) if mt.isdigit() else 1, inhalte=inhalte,
                         mit_titeln=g('mit_titeln') == '1', nur_bei_aufgaben=g('nur_bei_aufgaben') == '1')
                if b['aktiv'] and not war_aktiv:     # beim Einschalten nicht sofort einen alten Termin nachholen
                    b['letzter_versand'] = datetime.now().isoformat(timespec='seconds')
            speicher.setze_option('berichte', liste)
        self.audit('Bericht geändert', n['email'], f'{name}: {rhythmus} {uhrzeit}, {len(empf)} Empfänger')
        return self.s_berichte(n, ('ok', f'„{name}“ gespeichert.'))

    # ---------- Admin: Benutzer ----------
    def s_benutzer(self, n, m=None, einmal=None):
        liste = speicher.sql('SELECT * FROM benutzer ORDER BY rolle, email')
        return self.antwort(200, ansicht.benutzer_liste(n, n['csrf'], liste, m, einmal))

    def p_benutzer(self, n, p, g):
        if p == '/admin/benutzer/einladen':
            email, rolle = g('email').strip()[:200], g('rolle')
            if not EMAIL_RE.match(email) or rolle not in ('admin', 'nutzer'): return self.s_benutzer(n, 'Bitte eine gültige E-Mail-Adresse angeben.')
            if speicher.eins('SELECT id FROM benutzer WHERE email=?', email): return self.s_benutzer(n, 'Zu dieser Adresse gibt es schon ein Konto.')
            t, h = schutz.neues_token()
            speicher.einfuegen("INSERT INTO tokens(token_hash, art, email, ablauf, daten) VALUES(?, 'einladung', ?, ?, ?)",
                               h, email, time.time() + 7 * 86400, json.dumps({'email': email, 'rolle': rolle}))
            link = f'{basis_adresse(self)}/einladung?t={t}'
            gemailt = self.versuche_mail(email, 'Einladung zum Paperless-Sortierer',
                                         f'Hallo,\n\ndu wurdest zum Paperless-Sortierer eingeladen. Mit diesem Link legst du Name und Passwort fest (gilt 7 Tage):\n{link}\n')
            self.audit('Einladung erstellt', n['email'], f'{email} ({rolle})')
            return self.s_benutzer(n, None, {'titel': f'Einladungslink für {email}', 'wert': link, 'gemailt': gemailt,
                                             'hilfe': 'Gilt 7 Tage und nur einmal. Sicher weitergeben.'})
        m = re.match(r'^/admin/benutzer/(\d+)/(rolle|aktiv|reset|einmal|2fa-aus|loeschen|freigeben)$', p)
        if not m: return self.antwort(404, 'nicht gefunden', 'text/plain; charset=utf-8')
        b, aktion = benutzer_von(int(m.group(1))), m.group(2)
        if not b: return self.s_benutzer(n, 'Konto nicht gefunden.')
        selbst = b['id'] == n['id']
        if selbst and aktion in ('rolle', 'aktiv', '2fa-aus', 'loeschen'):
            return self.s_benutzer(n, 'Das eigene Konto lässt sich hier nicht ändern (Schutz vor Aussperren).')
        if aktion == 'freigeben':
            speicher.sql('UPDATE benutzer SET vorlaeufig_gesperrt=0 WHERE id=?', b['id'])
            self.audit('Vorläufige Sperre aufgehoben (Admin)', n['email'], b['email'])
            return self.s_benutzer(n, ('ok', f"{b['email']} freigegeben."))
        if aktion == 'rolle':
            rolle = g('rolle')
            if rolle not in ('admin', 'nutzer'): return self.s_benutzer(n, 'Ungültige Rolle.')
            speicher.sql('UPDATE benutzer SET rolle=? WHERE id=?', rolle, b['id'])
            self.audit('Rolle geändert', n['email'], f"{b['email']}: {b['rolle']} → {rolle}")
            return self.s_benutzer(n, ('ok', f"{b['email']} ist jetzt {'Administrator' if rolle == 'admin' else 'Nutzer'}."))
        if aktion == 'aktiv':
            neu = 0 if b['aktiv'] else 1
            speicher.sql('UPDATE benutzer SET aktiv=?, bestaetigt=CASE WHEN ?=1 THEN 1 ELSE bestaetigt END WHERE id=?', neu, neu, b['id'])
            if not neu: speicher.sql('DELETE FROM sitzungen WHERE benutzer_id=?', b['id'])
            self.audit('Konto gesperrt' if not neu else 'Konto entsperrt', n['email'], b['email'])
            return self.s_benutzer(n, ('ok', f"{b['email']} {'gesperrt' if not neu else 'entsperrt'}."))
        if aktion == '2fa-aus':
            speicher.sql("UPDATE benutzer SET totp_geheim=NULL, totp_aktiv=0, wiederherstellung='[]' WHERE id=?", b['id'])
            speicher.sql('DELETE FROM sitzungen WHERE benutzer_id=?', b['id'])
            self.audit('2FA durch Admin zurückgesetzt', n['email'], b['email'])
            return self.s_benutzer(n, ('ok', f"2FA von {b['email']} zurückgesetzt; das Konto muss sie neu einrichten."))
        if aktion == 'loeschen':
            speicher.sql('DELETE FROM sitzungen WHERE benutzer_id=?', b['id'])
            speicher.sql('DELETE FROM tokens WHERE benutzer_id=?', b['id'])
            speicher.sql('DELETE FROM benutzer WHERE id=?', b['id'])
            if speicher.option('whitelist_benutzer_id') == b['id']:
                speicher.setze_option('whitelist_benutzer_id', None); speicher.setze_option('whitelist_wirkung', 'aus')
            self.audit('Konto gelöscht', n['email'], b['email'])
            return self.s_benutzer(n, ('ok', f"{b['email']} gelöscht."))
        if aktion == 'reset':
            t = self.reset_token(b['id'], 24 * 3600)
            link = f'{basis_adresse(self)}/passwort-neu?t={t}'
            gemailt = self.versuche_mail(b['email'], 'Paperless-Sortierer: Passwort festlegen',
                                         f'Hallo,\n\nein Administrator hat dir einen Link zum Festlegen eines neuen Passworts erstellt (gilt 24 Stunden):\n{link}\n')
            self.audit('Passwort-Link durch Admin erstellt', n['email'], b['email'])
            return self.s_benutzer(n, None, {'titel': f"Link zum Zurücksetzen für {b['email']}", 'wert': link, 'gemailt': gemailt,
                                             'hilfe': 'Gilt 24 Stunden und nur einmal.'})
        if aktion == 'einmal':
            code = '-'.join(secrets.token_hex(3) for _ in range(3))
            speicher.einfuegen("INSERT INTO tokens(token_hash, art, benutzer_id, ablauf) VALUES(?, 'einmal', ?, ?)",
                               schutz.token_hash(code), b['id'], time.time() + 86400)
            self.audit('Einmalpasswort ausgegeben', n['email'], b['email'])
            return self.s_benutzer(n, None, {'titel': f"Einmalpasswort für {b['email']}", 'wert': code,
                                             'hilfe': f'Gilt 24 Stunden für eine Anmeldung unter {basis_adresse(self)}/anmelden?einmal=1 '
                                                      '(2FA bleibt nötig, falls eingeschaltet).'})

    def versuche_mail(self, an, betreff, text):
        if not mail_moeglich() or not EMAIL_RE.match(an): return False
        try:
            mail.sende(an, betreff, text); return True
        except Exception as ex:
            self.audit('Mail fehlgeschlagen', None, mail.fehlertext(ex)); return False


def ki_schluessel():
    """Ollama-Cloud-Schlüssel: aus den Einstellungen (verschlüsselt), sonst aus OLLAMA_API_KEY."""
    v = speicher.option('ki_api_schluessel')
    if v:
        try: return schutz.entschluessele(v, 'ki')
        except Exception: return ''
    return os.environ.get('OLLAMA_API_KEY', '')


def ki_modelle(E):
    cloud = E['ki'].get('anbieter') == 'ollama_cloud'
    if cloud and not ki_schluessel(): return [], 'API-Schlüssel fehlt'
    return quellen.ollama_modelle(einstellungen.ki_adresse(E['ki']), ki_schluessel() if cloud else '')


def ansicht_einstellungen(n, E, m, tests):
    url, _, herkunft = paperless_zugang()
    return einstellungen_seite.seite(n, n['csrf'], E, quellen.paperless_listen(), ki_modelle(E), m, tests,
                                     schluessel_da=bool(ki_schluessel()),
                                     paperless={'url': url, 'herkunft': herkunft, 'benutzer': speicher.option('paperless_benutzer')})


# ---------- Berichte per E-Mail ----------
_berichte_sperre = threading.Lock()


def finde_bericht(bid):
    return next((b for b in speicher.option('berichte') if b['id'] == bid), None)


def admin_adressen():
    return [r['email'] for r in speicher.sql("SELECT email FROM benutzer WHERE rolle='admin' AND aktiv=1 ORDER BY id")
            if EMAIL_RE.match(r['email'] or '')]


def sende_bericht(b, jetzt, planmaessig=True):
    """Baut und sendet einen Bericht. planmaessig: Zeitraum endet am fälligen Termin. Rückgabe (ok, Meldung)."""
    if not mail.eingerichtet(): return False, 'E-Mail-Versand ist nicht eingerichtet (Admin → E-Mail).'
    an = b.get('empfaenger') or admin_adressen()
    if not an: return False, 'Keine Empfänger: bitte Empfänger eintragen oder einem Administrator eine E-Mail-Adresse geben.'
    ende = bericht.faellig_zeit(b, jetzt) if planmaessig else jetzt
    d = bericht.sammle(b, *bericht.zeitraum(b, ende))
    if planmaessig and b.get('nur_bei_aufgaben') and not bericht.aufgaben_anzahl(d):
        return True, 'nichts zu tun – nicht gesendet'
    betreff, html, text = bericht.baue(b, d, basis_adresse())
    fehler = []
    for x in an:
        try: mail.sende(x, betreff, text, html)
        except Exception as ex: fehler.append(f'{x}: {mail.fehlertext(ex)}')
    if fehler: return False, 'Senden fehlgeschlagen – ' + '; '.join(fehler)[:400]
    return True, f"„{b.get('name')}“ an {len(an)} Empfänger gesendet."


def berichte_schleife():
    time.sleep(30)
    while True:
        try:
            jetzt = datetime.now()
            for b in speicher.option('berichte'):
                if not bericht.ist_faellig(b, jetzt): continue
                ok, text = sende_bericht(b, jetzt)
                with _berichte_sperre:          # Termin gilt als erledigt, auch bei Fehler (kein Mail-Sturm)
                    liste = speicher.option('berichte')
                    for x in liste:
                        if x['id'] == b['id']:
                            x['letzter_versand'] = jetzt.isoformat(timespec='seconds')
                            x['letzter_fehler'] = '' if ok else text[:300]
                    speicher.setze_option('berichte', liste)
                schreibe_log(f"Bericht {b.get('name')}: {text}")
                speicher.protokolliere('Bericht gesendet' if ok else 'Bericht fehlgeschlagen', 'Zeitplan', None, text)
        except Exception as ex:
            print(f'Berichte: {type(ex).__name__}: {ex}', flush=True)
        time.sleep(60)


def aufraeum_schleife():
    while True:
        try: speicher.aufraeumen()
        except Exception as ex: print(f'Aufräumen: {ex}', flush=True)
        try:
            neu = sicherung.taeglich(DATEN)        # eine Sicherung je Tag unter data/sicherungen/, die letzten 7 bleiben
            if neu: schreibe_log(f'Automatische Sicherung: {os.path.basename(neu)}')
        except Exception as ex: schreibe_log(f'Automatische Sicherung fehlgeschlagen: {type(ex).__name__}: {str(ex)[:200]}')
        time.sleep(3600)


if __name__ == '__main__':
    starte_konten()
    threading.Thread(target=zeitplan, daemon=True).start()
    threading.Thread(target=aufraeum_schleife, daemon=True).start()
    threading.Thread(target=berichte_schleife, daemon=True).start()
    print(f'Paperless-Sortierer: Port {PORT}, alle {INTERVALL} min', flush=True)
    Server(('0.0.0.0', PORT), Handler).serve_forever()
