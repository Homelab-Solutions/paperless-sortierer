"""Schutz gegen Suchläufe, Rateversuche, Massen-Registrierung und Überlastung (docs/schutzstandard.md der AppFactory).

Verhalten wie templates/security/schutz.cjs. Interne Quellen (LAN, Tailscale, Docker, localhost) werden nie gesperrt.
Sperren liegen im Arbeitsspeicher (Neustart löscht sie); Entsperren ohne Neustart: Adresse in data/entsperren.txt.
"""
import ipaddress, os, re, threading, time

KOEDER = re.compile(r'^/+(\.env|\.git|\.aws|\.ssh|wp-login\.php|wp-admin|wp-content|wp-includes|xmlrpc\.php|phpmyadmin|pma|vendor|'
                    r'actuator|cgi-bin|server-status)(/|$|\.)', re.I)
HARMLOS = re.compile(r'^/(favicon[^/]*|apple-touch-icon[^/]*|robots\.txt|sitemap\.xml|manifest[^/]*|site\.webmanifest|sw\.js|'
                     r'\.well-known/.*|.*\.map)$', re.I)
SAMMELBOTS = re.compile(r'(sqlmap|nikto|nmap scripting|masscan|zgrab|nuclei|dirbuster|gobuster|wpscan|GPTBot|ClaudeBot|CCBot|'
                        r'Bytespider|Amazonbot|PetalBot|SemrushBot|AhrefsBot|MJ12bot|DotBot|DataForSeoBot|Scrapy)', re.I)
STUNDE = 3600
DAUER = [STUNDE, 4 * STUNDE, 24 * STUNDE]
FENSTER = 300
MAX_QUELLEN = 20000
MAX_UNBEKANNT, MAX_ABGEWIESEN, MAX_JE_MINUTE = 20, 10, 300
REGISTRIERUNG_GESPERRT = 'Bitte melden Sie sich beim Administrator.'
_NETZE = [ipaddress.ip_network(n) for n in ('10.0.0.0/8', '127.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '169.254.0.0/16',
                                            '100.64.0.0/10', '::1/128', 'fc00::/7', 'fe80::/10')]


def ist_intern(adresse):
    try:
        a = ipaddress.ip_address(str(adresse).split('%')[0])
    except ValueError:
        return True                                   # unbekannt: nie sperren
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    return any(a in n for n in _NETZE)


class Schutz:
    def __init__(self, melde=None, entsperr_datei=None, jetzt=time.time):
        self.melde, self.entsperr_datei, self.jetzt = melde, entsperr_datei, jetzt
        self._sperre = threading.RLock()
        self.quellen = {}
        self._registrierungen = []
        self._reg_gemeldet = 0
        self._offen, self._zuletzt, self._wecker, self._datei_geprueft = [], 0, None, 0

    # ---------- Meldungen: höchstens eine Sammelmeldung je Stunde ----------
    def _sammle(self, eintrag):
        if not self.melde:
            return
        self._offen = (self._offen + [eintrag])[-50:]
        warte = self._zuletzt + STUNDE - self.jetzt()
        if warte <= 0:
            self._sende()
        elif not self._wecker:
            self._wecker = threading.Timer(warte, self._sende)
            self._wecker.daemon = True
            self._wecker.start()

    def _sende(self):
        with self._sperre:
            self._wecker = None
            if not self._offen:
                return
            liste, self._offen, self._zuletzt = self._offen, [], self.jetzt()
        threading.Thread(target=self._melde_sicher, args=(liste,), daemon=True).start()

    def _melde_sicher(self, liste):
        try:
            self.melde(liste)
        except Exception as ex:
            print(f'Schutz-Meldung: {type(ex).__name__}', flush=True)

    # ---------- Zustand ----------
    def _zustand(self, ip):
        z = self.quellen.get(ip)
        if z is None:
            if len(self.quellen) >= MAX_QUELLEN:
                self.quellen.pop(next(iter(self.quellen)))
            z = self.quellen[ip] = {'unbekannt': [], 'abgewiesen': [], 'minute': 0, 'anzahl': 0, 'bis': 0, 'stufe': 0}
        return z

    def _sperren(self, ip, z, grund, dauer=None):
        t = self.jetzt()
        if z['bis'] < t - 7 * 24 * STUNDE:
            z['stufe'] = 0
        dauer = dauer or DAUER[min(z['stufe'], len(DAUER) - 1)]
        z.update(stufe=z['stufe'] + 1, bis=t + dauer, unbekannt=[], abgewiesen=[])
        self._sammle({'adresse': ip, 'grund': grund, 'bis': time.strftime('%d.%m.%Y %H:%M', time.localtime(z['bis']))})

    def _lese_entsperrdatei(self):
        if not self.entsperr_datei or self.jetzt() - self._datei_geprueft < 5:
            return
        self._datei_geprueft = self.jetzt()
        try:
            with open(self.entsperr_datei, encoding='utf-8') as f:
                for ip in f.read(65536).split():
                    self.quellen.pop(ip, None)
            os.remove(self.entsperr_datei)
        except OSError:
            pass

    # ---------- Prüfen ----------
    def pruefe(self, ip, pfad, browser=''):
        """(0, 0) = in Ordnung, sonst (Status, Wartezeit in Sekunden)."""
        with self._sperre:
            self._lese_entsperrdatei()
            if ist_intern(ip):
                return 0, 0
            t = self.jetzt()
            z = self._zustand(ip)
            if z['bis'] > t:
                return 403, int(z['bis'] - t) + 1
            if KOEDER.match(pfad):
                self._sperren(ip, z, 'Köderweg')
                return 403, int(z['bis'] - t) + 1
            if SAMMELBOTS.search(browser or ''):
                return 403, STUNDE
            minute = int(t // 60)
            if z['minute'] != minute:
                z['minute'], z['anzahl'] = minute, 0
            z['anzahl'] += 1
            return (429, 60) if z['anzahl'] > MAX_JE_MINUTE else (0, 0)

    def vermerke(self, ip, art, pfad=''):
        """art: 'unbekannt' (Weg gibt es nicht) oder 'abgewiesen' (Anmeldung/Code falsch oder gebremst)."""
        if ist_intern(ip) or (art == 'unbekannt' and HARMLOS.match(pfad)):
            return
        with self._sperre:
            t = self.jetzt()
            z = self._zustand(ip)
            if z['bis'] > t:
                return
            z[art] = [x for x in z[art] if t - x < FENSTER] + [t]
            if art == 'unbekannt' and len(z[art]) > MAX_UNBEKANNT:
                self._sperren(ip, z, 'viele unbekannte Wege')
            if art == 'abgewiesen' and len(z[art]) >= MAX_ABGEWIESEN:
                self._sperren(ip, z, 'viele abgewiesene Anmeldungen')

    def registrierung(self, ip, je_stunde=10):
        """Vor dem Anlegen eines Kontos durch Selbstregistrierung. True = erlaubt (und gezählt)."""
        with self._sperre:
            t = self.jetzt()
            self._registrierungen = [r for r in self._registrierungen if t - r[0] < STUNDE]
            if len(self._registrierungen) < je_stunde:
                self._registrierungen.append((t, ip))
                return True
            if not ist_intern(ip):
                z = self._zustand(ip)
                if z['bis'] <= t and sum(1 for r in self._registrierungen if r[1] == ip) >= 3:
                    self._sperren(ip, z, 'Registrierungsgrenze', 24 * STUNDE)
            if t - self._reg_gemeldet >= STUNDE:
                self._reg_gemeldet = t
                self._sammle({'adresse': ip, 'grund': f'Registrierungsgrenze erreicht ({je_stunde} je Stunde)'})
            return False
