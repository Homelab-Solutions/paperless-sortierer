"""HTML-Seiten (serverseitig, ohne Inline-Skripte/-Stile; CSS/JS unter /statisch/)."""
import hashlib, json, os
from html import escape as e
from datetime import datetime

_HIER = os.path.dirname(os.path.abspath(__file__))
_versionen = {}


def statisch_version(name):
    """Kurzer Inhalts-Hash einer Datei unter web/statisch/ (für ?v= in Links; der Browser darf sie lange zwischenspeichern)."""
    if name not in _versionen:
        try:
            with open(os.path.join(_HIER, 'statisch', name), 'rb') as f: _versionen[name] = hashlib.sha256(f.read()).hexdigest()[:10]
        except OSError:
            _versionen[name] = '0'
    return _versionen[name]


def statisch_url(name):
    return f'/statisch/{name}?v={statisch_version(name)}'


def _app_version():
    try:
        with open(os.path.join(_HIER, '..', 'package.json'), encoding='utf-8') as f: return json.load(f).get('version', '')
    except (OSError, ValueError):
        return ''


VERSION = _app_version()
THEMEN = (('auto', 'Automatisch'), ('dunkel', 'Dunkel'), ('hell', 'Hell'), ('papier', 'Papier'), ('tinte', 'Tinte'))

AUGE = ('<button type="button" class="auge" aria-label="Passwort anzeigen" aria-pressed="false">'
        '<svg class="auf" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">'
        '<path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7S1 12 1 12z"/><circle cx="12" cy="12" r="3"/></svg>'
        '<svg class="zu" hidden viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">'
        '<path d="M17.9 17.9A10.4 10.4 0 0 1 12 19C5 19 1 12 1 12a18.5 18.5 0 0 1 5.1-5.9M9.9 5.2A9.5 9.5 0 0 1 12 5'
        'c7 0 11 7 11 7a18.6 18.6 0 0 1-2.2 3.2M14.1 14.1a3 3 0 1 1-4.2-4.2M1 1l22 22"/></svg></button>')


def zeit(ts):
    return datetime.fromtimestamp(ts).strftime('%d.%m.%Y %H:%M') if ts else '–'


def meldung(m):
    if not m: return ''
    art, text = m if isinstance(m, tuple) else ('fehler', m)
    return f'<div class="meldung {art}" role="{"alert" if art == "fehler" else "status"}">{e(text)}</div>'


def feld(label, name, wert='', typ='text', hilfe='', id=None, **attr):
    zusatz = ''.join(f' {k}="{e(str(v))}"' if v is not True else f' {k}'
                     for k, v in attr.items() if v is not None and v is not False and v != '')
    fid = id or 'f-' + name
    h = f'<p class="hilfe" id="{fid}-h">{e(hilfe)}</p>' if hilfe else ''
    beschr = f' aria-describedby="{fid}-h"' if hilfe else ''
    if typ == 'password':
        return (f'<label for="{fid}">{e(label)}</label><div class="pwfeld"><input type="password" id="{fid}" name="{name}"'
                f'{beschr}{zusatz}>{AUGE}</div>{h}')
    if typ == 'textarea':
        return f'<label for="{fid}">{e(label)}</label><textarea id="{fid}" name="{name}"{beschr}{zusatz}>{e(str(wert))}</textarea>{h}'
    return f'<label for="{fid}">{e(label)}</label><input type="{typ}" id="{fid}" name="{name}" value="{e(str(wert))}"{beschr}{zusatz}>{h}'


def haken(label, name, an, hilfe=''):
    h = f'<p class="hilfe">{e(hilfe)}</p>' if hilfe else ''
    return f'<label class="haken"><input type="checkbox" name="{name}" value="1"{" checked" if an else ""}><span>{e(label)}</span></label>{h}'


def auswahl(label, name, optionen, gewaehlt, hilfe='', leer=None, mehrfach=False):
    """optionen: [(wert, text)]"""
    gew = {str(g) for g in (gewaehlt if mehrfach else [gewaehlt])}
    o = (f'<option value="">{e(leer)}</option>' if leer is not None else '') + ''.join(
        f'<option value="{e(str(w))}"{" selected" if str(w) in gew else ""}>{e(t)}</option>' for w, t in optionen)
    h = f'<p class="hilfe">{e(hilfe)}</p>' if hilfe else ''
    return (f'<label for="f-{name}">{e(label)}</label><select id="f-{name}" name="{name}"'
            f'{" multiple size=6" if mehrfach else ""}>{o}</select>{h}')


def csrf(token):
    return f'<input type="hidden" name="csrf" value="{e(token)}">'


def rahmen(titel, inhalt, nutzer=None, csrf_token='', aktiv='', schmal=False, skripte=('formular.js',)):
    nav = ''
    if nutzer:
        punkte = [('/', 'Status'), ('/konto', 'Mein Konto')]
        if nutzer['rolle'] == 'admin':
            punkte[1:1] = [('/einstellungen', 'Einstellungen'), ('/admin/benutzer', 'Benutzer'),
                           ('/admin/sicherheit', 'Sicherheit'), ('/admin/mail', 'E-Mail'), ('/admin/berichte', 'Berichte'),
                           ('/admin/protokoll', 'Protokoll')]
        links = ''.join(f'<a href="{h}"{" aria-current=page" if h == aktiv else ""}>{e(t)}</a>' for h, t in punkte)
        abmelden = ('' if nutzer.get('whitelist') else
                    f'<form method="post" action="/abmelden">{csrf(csrf_token)}<button class="zweit">Abmelden</button></form>')
        nav = (f'<nav class="kopf" aria-label="Hauptmenü"><span class="marke"><img src="{statisch_url("icon.svg")}" alt="">'
               f'Paperless-Sortierer</span>{links}{abmelden}</nav>')
    else:
        nav = (f'<header class="kopf-allein"><img src="{statisch_url("icon.svg")}" alt="" width="40" height="40">'
               '<span class="marke">Paperless-Sortierer</span></header>')
    js = ''.join(f'<script src="{statisch_url(s)}"></script>' for s in skripte)
    wahl = ''.join(f'<option value="{w}">{t}</option>' for w, t in THEMEN)
    fuss = (f'<footer class="fuss"><span>Paperless-Sortierer{" " + e(VERSION) if VERSION else ""}</span>'
            f'<span><label for="thema-wahl">Design</label> <select id="thema-wahl">{wahl}</select></span></footer>')
    return (f'<!doctype html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{e(titel)} – Paperless-Sortierer</title><link rel="icon" href="{statisch_url("icon.svg")}" type="image/svg+xml">'
            f'<script src="{statisch_url("thema.js")}"></script><link rel="stylesheet" href="{statisch_url("stil.css")}"></head><body>{nav}'
            f'<main{" class=schmal" if schmal else ""}><h1>{e(titel)}</h1>{inhalt}</main>{fuss}{js}</body></html>')


# ---------- Anmeldung ----------
def anmelden(m=None, email='', nur_einmal=False, bleiben_monate=0, registrierung=False, erstzugang=None):
    hinweis = (f'''<div class="meldung warn"><b>Erster Start:</b> Anmeldung mit Benutzer <code>{e(erstzugang)}</code> und Passwort
<code>admin</code>. Danach musst du ein eigenes Passwort setzen. Bis dahin kann jeder mit Zugriff auf diese Seite das Konto
übernehmen – also jetzt anmelden.</div>''' if erstzugang and not nur_einmal else '')
    if nur_einmal:
        felder = (feld('E-Mail oder Benutzername', 'email', email, 'text', autocomplete='username', required=True) +
                  feld('Einmalpasswort', 'einmal', '', 'password', 'Vom Administrator ausgegeben, gilt nur einmal.',
                       autocomplete='one-time-code', required=True))
    else:
        felder = (feld('E-Mail oder Benutzername', 'email', email, 'text', autocomplete='username', required=True, autofocus=True) +
                  feld('Passwort', 'passwort', '', 'password', autocomplete='current-password', required=True))
    bleiben = haken(f'Angemeldet bleiben ({bleiben_monate} Monat{"e" if bleiben_monate != 1 else ""})', 'bleiben', False) if bleiben_monate else ''
    return rahmen('Anmelden', f'''{hinweis}{meldung(m)}<form method="post" action="/anmelden">{felder}{bleiben}
<div class="aktionen"><button>Anmelden</button></div></form>
<p><a href="/passwort-vergessen">Passwort vergessen?</a> · <a href="/registrieren">Registrieren</a></p>
<p class="hilfe"><a href="/entsperren">Konto vorläufig gesperrt? Mit 2FA-Code freigeben</a>{'' if nur_einmal else ' · <a href="/anmelden?einmal=1">Mit Einmalpasswort anmelden</a>'}</p>''', schmal=True)


def zweiter_faktor(m=None):
    return rahmen('Zwei-Faktor-Anmeldung', f'''{meldung(m)}<form method="post" action="/anmelden/2fa">
{feld('Code aus der Authenticator-App', 'code', '', 'text', 'Oder einen Wiederherstellungscode (xxxx-xxxx-xxxx).',
      inputmode='numeric', autocomplete='one-time-code', required=True, autofocus=True)}
<div class="aktionen"><button>Bestätigen</button><a class="knopf zweit" href="/anmelden">Abbrechen</a></div></form>''', schmal=True)


def registrieren(m=None, offen=False, werte=None, stempel=''):
    if not offen:
        return rahmen('Registrieren', f'''{meldung(m)}<p>Die Selbstregistrierung ist ausgeschaltet. Ein Administrator kann dir
einen Einladungslink schicken.</p><p><a href="/anmelden">Zur Anmeldung</a></p>''', schmal=True)
    w = werte or {}
    return rahmen('Registrieren', f'''{meldung(m)}<form method="post" action="/registrieren">
<input type="hidden" name="stempel" value="{e(stempel)}">
<div class="versteckt" aria-hidden="true"><label for="f-webseite">Webseite</label><input type="text" id="f-webseite" name="webseite" tabindex="-1" autocomplete="off"></div>
{feld('Name', 'name', w.get('name', ''), 'text', autocomplete='name', required=True)}
{feld('E-Mail', 'email', w.get('email', ''), 'email', autocomplete='email', required=True)}
{feld('Passwort', 'passwort', '', 'password', 'Mindestens 10 Zeichen.', autocomplete='new-password', required=True, minlength=10)}
{feld('Passwort wiederholen', 'passwort2', '', 'password', autocomplete='new-password', required=True)}
<div class="aktionen"><button>Registrieren</button></div></form>
<p class="hilfe">Du bekommst eine E-Mail mit einem Bestätigungslink. Erst danach ist das Konto aktiv; ein Administrator
legt fest, was du sehen darfst.</p><p><a href="/anmelden">Zur Anmeldung</a></p>''', schmal=True)


def lokale_wiederherstellung():
    return '''<div class="kasten"><p><b>Ohne E-Mail-Versand: Wiederherstellung über die Konsole</b> (nur mit Zugriff auf den Server).</p>
<pre>docker exec -it paperless-sortierer_app python -I verwaltung.py passwort &lt;E-Mail oder Benutzername&gt;</pre>
<p class="hilfe">Setzt ein neues Zufallspasswort und zeigt es einmal an. Weitere Befehle: <code>verwaltung.py hilfe</code>.
Andere Benutzer können auch einen Administrator bitten, einen Link zum Zurücksetzen zu erzeugen.</p></div>'''


def passwort_vergessen(m=None, per_mail=False):
    if not per_mail:
        return rahmen('Passwort vergessen', meldung(m) + lokale_wiederherstellung() + '<p><a href="/anmelden">Zur Anmeldung</a></p>', schmal=True)
    return rahmen('Passwort vergessen', f'''{meldung(m)}<form method="post" action="/passwort-vergessen">
{feld('E-Mail', 'email', '', 'email', autocomplete='email', required=True)}
<div class="aktionen"><button>Link anfordern</button></div></form>
<p class="hilfe">Wenn ein Konto zu dieser Adresse gehört, kommt ein Link, der 1 Stunde gilt.</p>
<details><summary>Keine E-Mail erhalten?</summary>{lokale_wiederherstellung()}</details>
<p><a href="/anmelden">Zur Anmeldung</a></p>''', schmal=True)


def neues_passwort(token, m=None, titel='Neues Passwort festlegen', mit_name=False, email=''):
    name = feld('Name', 'name', '', 'text', autocomplete='name', required=True) if mit_name else ''
    hinweis = f'<p>Konto: <b>{e(email)}</b></p>' if email else ''
    return rahmen(titel, f'''{meldung(m)}{hinweis}<form method="post">
<input type="hidden" name="t" value="{e(token)}">{name}
{feld('Neues Passwort', 'passwort', '', 'password', 'Mindestens 10 Zeichen.', autocomplete='new-password', required=True, minlength=10)}
{feld('Passwort wiederholen', 'passwort2', '', 'password', autocomplete='new-password', required=True)}
<div class="aktionen"><button>Speichern</button></div></form>''', schmal=True)


def einfache_seite(titel, text, link=('/anmelden', 'Zur Anmeldung'), art='ok', nutzer=None, csrf_token=''):
    return rahmen(titel, meldung((art, text)) + (f'<p><a href="{link[0]}">{e(link[1])}</a></p>' if link else ''),
                  nutzer, csrf_token, schmal=not nutzer)


# ---------- Status ----------
def status(nutzer, csrf_token, d):
    e_ = e
    knoepfe = ''
    if nutzer['rolle'] == 'admin':
        knoepfe = f'''<p><form class="zeile" method="post" action="/jetzt">{csrf(csrf_token)}<button id="jetzt"{' disabled' if d['laeuft'] else ''}>Jetzt starten</button></form>
<form class="zeile" method="post" action="/pause">{csrf(csrf_token)}<button class="zweit">{'Fortsetzen' if d['pausiert'] else 'Pausieren'}</button></form></p>'''
    zeilen = ''.join(f'<tr><td>{e_(a.get("zeit", "")[:16].replace("T", " "))}</td><td>{e_(a.get("name", ""))}</td>'
                     f'<td>#{e_(str(a.get("dokument", "")))}</td></tr>' for a in reversed(d['angelegt'][-30:]))
    hinweis = d.get('hinweis') or ''
    return rahmen('Status', f'''{meldung(hinweis) if hinweis else ''}
<p>Status: <strong id="status" class="{d['klasse']}">{e_(d['status'])}</strong> · alle {d['zp'][0]} min, je Lauf bis {d['zp'][1]} Posteingang / {d['zp'][2]} Bestand</p>
{knoepfe}
<div class="karten">
<div class="karte">Letzter Lauf<b>{e_(d['letzter'])}</b></div>
<div class="karte">Bestand geprüft<b>{d['geprueft']}</b></div>
<div class="karte">Korrespondenten angelegt<b>{len(d['angelegt'])}</b></div>
<div class="karte">Dauerhaft fehlgeschlagen<b>{d['fehlgeschlagen']}</b></div>
</div>
<p>Letzte Meldung: {e_(d['letzte_meldung'])}</p>
<p id="aktuell" class="aktuell" hidden></p>
<h2>Live-Protokoll <small>(aktualisiert sich alle 2 s, neueste unten)</small></h2>
<pre id="log" aria-live="polite">{e_(d['log'])}</pre>
<h2>Zuletzt angelegte Korrespondenten</h2>
<div class="tabelle"><table>{zeilen or '<tr><td>noch keine</td></tr>'}</table></div>''',
                  nutzer, csrf_token, '/', skripte=('formular.js', 'status.js'))


# ---------- Mein Konto ----------
def konto(nutzer, csrf_token, b, m=None, einrichtung=None, codes=None, zwang=False, zwei_fa_aus=False, wechseln=False):
    c = csrf(csrf_token)
    if wechseln:
        return rahmen('Passwort festlegen', f'''{meldung(m or ('warn', 'Bitte zuerst ein eigenes Passwort festlegen. Vorher ist nichts anderes möglich.'))}
<form method="post" action="/konto/passwort">{c}
{feld('Aktuelles Passwort', 'alt', '', 'password', 'Beim ersten Start „admin“ bzw. das Passwort aus ADMIN_PASSWORD.', autocomplete='current-password', required=True)}
{feld('Neues Passwort', 'passwort', '', 'password', 'Mindestens 10 Zeichen.', autocomplete='new-password', required=True, minlength=10)}
{feld('Neues Passwort wiederholen', 'passwort2', '', 'password', autocomplete='new-password', required=True)}
<div class="aktionen"><button>Passwort speichern</button></div></form>
<form method="post" action="/abmelden">{c}<button class="zweit">Abmelden</button></form>''', None, csrf_token, '/konto', schmal=True)
    if zwang:
        m = m or ('warn', 'Für dieses System ist die Zwei-Faktor-Anmeldung Pflicht. Bitte jetzt einrichten.')
    teile = [meldung(m)]
    if codes:
        teile.append(f'''<div class="kasten"><h2>Wiederherstellungscodes</h2><p>Jeder Code gilt einmal, falls das Telefon fehlt.
Bitte jetzt sicher aufbewahren – sie werden nicht noch einmal angezeigt.</p><ul class="codes">{''.join(f'<li>{e(x)}</li>' for x in codes)}</ul></div>''')
    if b['totp_aktiv']:
        tf = f'''<p class="gruen">Zwei-Faktor-Anmeldung ist eingeschaltet.</p>
<form method="post" action="/konto/2fa/codes">{c}{feld('Aktueller Code', 'code', '', 'text', inputmode='numeric', autocomplete='one-time-code', required=True, id='f-code1')}
<div class="aktionen"><button class="zweit">Neue Wiederherstellungscodes</button></div></form>'''
        if not zwang_pflicht(nutzer):
            tf += f'''<form method="post" action="/konto/2fa/aus" data-frage="Zwei-Faktor-Anmeldung wirklich ausschalten?">{c}
{feld('Aktueller Code', 'code', '', 'text', inputmode='numeric', autocomplete='one-time-code', required=True, id='f-code2')}
<div class="aktionen"><button class="gefahr">Ausschalten</button></div></form>'''
    elif einrichtung:
        tf = f'''<p>1. Scanne den QR-Code mit einer Authenticator-App (z. B. Aegis, 2FAS, Google oder Microsoft Authenticator).</p>
<div class="qr">{einrichtung['svg']}</div>
<p class="hilfe">Ohne Kamera: Schlüssel manuell eingeben: <code class="geheim">{e(einrichtung['geheim'])}</code></p>
<form method="post" action="/konto/2fa/an">{c}<p>2. Gib den angezeigten Code ein.</p>
{feld('Code', 'code', '', 'text', inputmode='numeric', autocomplete='one-time-code', required=True, autofocus=True)}
<div class="aktionen"><button>Einschalten</button></div></form>'''
    elif zwei_fa_aus:
        tf = '<p>Vom Administrator ausgeschaltet.</p>'
    else:
        tf = f'''<p>Zwei-Faktor-Anmeldung ist ausgeschaltet. Sie schützt das Konto zusätzlich mit einem Code aus einer App.</p>
<form method="post" action="/konto/2fa/einrichten">{c}<button>Einrichten</button></form>'''
    teile.append(f'<h2>Zwei-Faktor-Anmeldung</h2>{tf}')
    if not zwang:
        teile.append(f'''<h2>Passwort ändern</h2><form method="post" action="/konto/passwort">{c}
{feld('Aktuelles Passwort', 'alt', '', 'password', autocomplete='current-password', required=True)}
{feld('Neues Passwort', 'passwort', '', 'password', 'Mindestens 10 Zeichen.', autocomplete='new-password', required=True, minlength=10)}
{feld('Neues Passwort wiederholen', 'passwort2', '', 'password', autocomplete='new-password', required=True)}
<div class="aktionen"><button>Passwort ändern</button></div></form>
<h2>Name und E-Mail</h2><form method="post" action="/konto/daten">{c}<div class="raster2">
{feld('Name', 'name', b['name'], 'text', autocomplete='name', required=True)}{feld('E-Mail', 'email', b['email'], 'text', autocomplete='email', required=True)}</div>
{feld('Aktuelles Passwort zur Bestätigung', 'alt', '', 'password', autocomplete='current-password', required=True, id='f-alt2')}
<div class="aktionen"><button class="zweit">Speichern</button></div></form>
<h2>Sitzungen</h2><form method="post" action="/konto/abmelden-ueberall">{c}<p>Meldet alle anderen Geräte ab.</p>
<button class="zweit">Andere Sitzungen beenden</button></form>''')
    kopf = f'<p>{e(b["name"] or b["email"])} · {e(b["email"])} · Rolle: {"Administrator" if b["rolle"] == "admin" else "Nutzer"}</p>'
    return rahmen('Mein Konto', kopf + ''.join(teile), nutzer, csrf_token, '/konto')


def zwang_pflicht(nutzer):
    return nutzer.get('zwei_fa_pflicht', False)


# ---------- Admin: Benutzer ----------
def benutzer_liste(nutzer, csrf_token, liste, m=None, einmal=None):
    c = csrf(csrf_token)
    zeilen = []
    for b in liste:
        selbst = b['id'] == nutzer['id']
        rolle_neu = 'nutzer' if b['rolle'] == 'admin' else 'admin'
        akt = [] if selbst else [
            f'<form class="zeile" method="post" action="/admin/benutzer/{b["id"]}/rolle">{c}<input type="hidden" name="rolle" value="{rolle_neu}"><button class="zweit">{"Zum Nutzer machen" if rolle_neu == "nutzer" else "Zum Admin machen"}</button></form>',
            f'<form class="zeile" method="post" action="/admin/benutzer/{b["id"]}/aktiv">{c}<button class="zweit">{"Sperren" if b["aktiv"] else "Entsperren"}</button></form>']
        akt += [f'<form class="zeile" method="post" action="/admin/benutzer/{b["id"]}/reset">{c}<button class="zweit">Link zum Zurücksetzen</button></form>',
                f'<form class="zeile" method="post" action="/admin/benutzer/{b["id"]}/einmal">{c}<button class="zweit">Einmalpasswort</button></form>']
        if b['totp_aktiv'] and not selbst:
            akt.append(f'<form class="zeile" method="post" action="/admin/benutzer/{b["id"]}/2fa-aus" data-frage="2FA dieses Kontos zurücksetzen?">{c}<button class="zweit">2FA zurücksetzen</button></form>')
        if not selbst:
            akt.append(f'<form class="zeile" method="post" action="/admin/benutzer/{b["id"]}/loeschen" data-frage="Konto {e(b["email"])} endgültig löschen?">{c}<button class="gefahr">Löschen</button></form>')
        status = 'aktiv' if b['aktiv'] and b['bestaetigt'] else ('unbestätigt' if not b['bestaetigt'] else 'gesperrt')
        if b['vorlaeufig_gesperrt']:
            status = 'vorläufig gesperrt (Sperr-Link)'
            akt.insert(0, f'<form class="zeile" method="post" action="/admin/benutzer/{b["id"]}/freigeben">{c}<button>Freigeben</button></form>')
        zeilen.append(f'''<tr><td>{e(b["email"])}<br><small>{e(b["name"])}</small></td><td>{"Admin" if b["rolle"] == "admin" else "Nutzer"}</td>
<td>{status}</td><td>{"ja" if b["totp_aktiv"] else "nein"}</td><td>{zeit(b["letzte_anmeldung"])}</td><td><div class="aktionen">{"".join(akt) or "<small>eigenes Konto</small>"}</div></td></tr>''')
    einmal_html = ''
    if einmal:
        einmal_html = f'''<div class="kasten"><p><b>{e(einmal["titel"])}</b> – wird nur jetzt angezeigt{', wurde zusätzlich per E-Mail verschickt' if einmal.get('gemailt') else ''}:</p>
<p><code class="geheim">{e(einmal["wert"])}</code></p><p class="hilfe">{e(einmal["hilfe"])}</p></div>'''
    return rahmen('Benutzer', f'''{meldung(m)}{einmal_html}
<div class="tabelle"><table><thead><tr><th>Konto</th><th>Rolle</th><th>Status</th><th>2FA</th><th>Letzte Anmeldung</th><th>Aktionen</th></tr></thead>
<tbody>{"".join(zeilen)}</tbody></table></div>
<h2>Einladen</h2><form method="post" action="/admin/benutzer/einladen">{c}<div class="raster2">
{feld('E-Mail', 'email', '', 'email', required=True)}{auswahl('Rolle', 'rolle', [('nutzer', 'Nutzer (sieht nur den Status)'), ('admin', 'Administrator')], 'nutzer')}</div>
<div class="aktionen"><button>Einladungslink erzeugen</button></div>
<p class="hilfe">Der Link gilt 7 Tage; die Person legt damit Name und Passwort selbst fest. Mit eingerichteter E-Mail wird er zusätzlich verschickt.</p></form>''',
                  nutzer, csrf_token, '/admin/benutzer')


# ---------- Admin: Sicherheit ----------
def sicherheit(nutzer, csrf_token, o, benutzer, m=None, smtp_ok=False, eigene_ip=''):
    c = csrf(csrf_token)
    return rahmen('Sicherheit', f'''{meldung(m)}<form method="post" action="/admin/sicherheit">{c}
<fieldset><legend>Anmeldung</legend>
{auswahl('Anmeldeart', 'anmeldemodus', [('normal', 'E-Mail und Passwort (Standard)'), ('nur_einmalzugang', 'Nur Einmalpasswort vom Administrator (Passwort-Anmeldung aus)')], o['anmeldemodus'],
  'Bei „nur Einmalpasswort“ gibt ein Administrator unter „Benutzer“ je Anmeldung ein Einmalpasswort aus. Notfallzugang immer über die Konsole (verwaltung.py).')}
{auswahl('Zwei-Faktor-Anmeldung', 'zwei_fa', [('aus', 'aus (nicht anbieten)'), ('optional', 'optional (jeder entscheidet selbst)'), ('pflicht', 'Pflicht für alle')], o['zwei_fa'])}
{auswahl('Angemeldet bleiben', 'angemeldet_bleiben_monate', [(0, 'nur für die Sitzung')] + [(n, f'{n} Monat' + ('e' if n > 1 else '')) for n in (1, 3, 6, 9, 12)], o['angemeldet_bleiben_monate'],
  'Wie lange die Anmeldung per Cookie erhalten bleibt, wenn „Angemeldet bleiben“ gewählt wird.')}
{haken('Selbstregistrierung erlauben', 'registrierung_offen', o['registrierung_offen'],
  'Neue Konten werden erst nach dem Bestätigungslink aktiv und sind dann „Nutzer“ (nur Status). Braucht eingerichtete E-Mail.' + ('' if smtp_ok else ' – E-Mail ist noch nicht eingerichtet.'))}
{feld('Registrierungen je Stunde (ganze Installation)', 'registrierungen_je_stunde', o['registrierungen_je_stunde'], 'number', 'Ist die Zahl erreicht, sind bis zum Ablauf der Stunde keine neuen Konten möglich.', min=0, max=1000)}
</fieldset>
<fieldset><legend>Vertrauenswürdige Netze (Whitelist)</legend>
{feld('Netzbereiche, je Zeile einer', 'whitelist_netze', chr(10).join(o['whitelist_netze']), 'textarea',
  f'z. B. 192.168.1.0/24. 0.0.0.0/0 ist nicht erlaubt. Deine aktuelle Adresse: {eigene_ip}. Hinter einem Reverse-Proxy gilt die Adresse nur, wenn VERTRAUTER_PROXY gesetzt ist.')}
{auswahl('Wirkung', 'whitelist_wirkung', [('aus', 'keine'), ('ohne_anmeldung', 'aus diesen Netzen ohne Anmeldung (als unten gewähltes Konto)'),
  ('lange_anmeldung', '„Angemeldet bleiben“ nur aus diesen Netzen')], o['whitelist_wirkung'])}
{auswahl('Konto für Zugriffe ohne Anmeldung', 'whitelist_benutzer_id', [(b['id'], f"{b['email']} ({'Admin' if b['rolle'] == 'admin' else 'Nutzer'})") for b in benutzer], o['whitelist_benutzer_id'], leer='– bitte wählen –')}
</fieldset>
<fieldset><legend>Adresse für Links in E-Mails</legend>
{feld('Öffentliche Adresse dieser Seite', 'oeffentliche_adresse', o['oeffentliche_adresse'], 'url',
  'z. B. https://sortierer.example.org oder http://192.168.1.10:3014. Ohne Eintrag werden keine Links verschickt (Schutz vor gefälschten Adressen).')}
</fieldset>
<div class="aktionen"><button>Speichern</button></div></form>''', nutzer, csrf_token, '/admin/sicherheit')


# ---------- Admin: E-Mail ----------
def mail_seite(nutzer, csrf_token, s, anbieter, m=None, pruef=None):
    c = csrf(csrf_token)
    opt = '<option value="">– Anbieter wählen –</option>' + ''.join(
        f'<option data-host="{e(h)}" data-port="{p}" data-ssl="{1 if ssl else 0}">{e(n)}</option>' for n, h, p, ssl in anbieter) + \
        '<option data-host="" >Eigener Server</option>'
    pruef_html = ''
    if pruef:
        pruef_html = f'<div class="meldung {"ok" if pruef[0] else "fehler"}" role="status">{e(pruef[1])}<br><small>Stand {e(pruef[2])}</small></div>'
    return rahmen('E-Mail (SMTP)', f'''{meldung(m)}
<p>Wird für Passwort-Links, Einladungen und Bestätigungen gebraucht. Änderungen werden automatisch gespeichert.</p>
<form id="smtp-form" method="post" action="/admin/mail/speichern">{c}
<label for="anbieter">Vorschlag bekannter Anbieter</label><select id="anbieter">{opt}</select>
<div class="raster2">
{feld('SMTP-Host', 'host', s['host'], 'text', id='host', autocomplete='off')}
{feld('SMTP-Port', 'port', s['port'], 'number', id='port', min=1, max=65535)}
{feld('Benutzername', 'benutzer', s['benutzer'], 'text', autocomplete='off')}
{feld('Passwort', 'passwort', '', 'password', id='passwort', autocomplete='new-password',
      placeholder='hinterlegt – zum Ändern neu eingeben' if s.get('passwort_verschl') else '')}
{feld('Von-Adresse', 'von', s['von'], 'email')}
</div>
<label class="haken"><input type="checkbox" id="ssl" name="ssl" value="1"{" checked" if s.get('ssl') else ""}><span>SSL/TLS</span></label>
<p class="hilfe">Port 465 nutzt immer SSL, Port 587 immer STARTTLS; die Auswahl „SSL/TLS“ gilt nur für andere Ports.</p>
<p id="smtp-status" class="hilfe" role="status"></p>
<noscript><button>Speichern</button></noscript></form>
<form method="post" action="/admin/mail/pruefen">{c}<div class="aktionen"><button class="zweit">Verbindung prüfen</button><small>prüft Server und Anmeldung, sendet keine Mail</small></div></form>
{pruef_html}
<h2>Test-Mail</h2><form method="post" action="/admin/mail/test">{c}
{feld('Empfänger für die Test-Mail', 'an', nutzer.get('email', ''), 'email', required=True)}
<div class="aktionen"><button class="zweit">Test-Mail senden</button></div></form>''', nutzer, csrf_token, '/admin/mail')


# ---------- Admin: Protokoll ----------
def protokoll(nutzer, csrf_token, eintraege):
    z = ''.join(f'<tr><td>{zeit(a["zeit"])}</td><td>{e(a["ereignis"])}</td><td>{e(a["benutzer"] or "–")}</td>'
                f'<td>{e(a["ip"] or "")}</td><td>{e(a["details"] or "")}</td></tr>' for a in eintraege)
    return rahmen('Protokoll', f'''<p>Anmeldungen, Konto- und Einstellungsänderungen (neueste oben, ohne Passwörter oder Codes).</p>
<div class="tabelle"><table><thead><tr><th>Zeit</th><th>Ereignis</th><th>Konto</th><th>Adresse</th><th>Details</th></tr></thead>
<tbody>{z or '<tr><td colspan=5>noch keine Einträge</td></tr>'}</tbody></table></div>''', nutzer, csrf_token, '/admin/protokoll')


def sperren_bestaetigen(token, m=None):
    return rahmen('Konto sperren', f'''{meldung(m)}<p>Du hast kein neues Passwort angefordert? Dann sperre das Konto vorläufig.
Alle offenen Links und Anmeldungen werden sofort ungültig. Freigeben kannst du es danach mit einem Code aus deiner
Authenticator-App (falls eingerichtet), sonst nur ein Administrator.</p>
<form method="post" action="/sperren"><input type="hidden" name="t" value="{e(token)}">
<div class="aktionen"><button class="gefahr">Das war ich nicht – Konto sperren</button></div></form>''', schmal=True)


def entsperren(m=None, email=''):
    return rahmen('Konto freigeben', f'''{meldung(m)}<p>Ein vorläufig gesperrtes Konto lässt sich mit einem gültigen Code aus der
Authenticator-App wieder freigeben. Ohne eingerichtete Zwei-Faktor-Anmeldung kann das nur ein Administrator.</p>
<form method="post" action="/entsperren">
{feld('E-Mail oder Benutzername', 'email', email, 'text', autocomplete='username', required=True)}
{feld('Code aus der Authenticator-App', 'code', '', 'text', inputmode='numeric', autocomplete='one-time-code', required=True)}
<div class="aktionen"><button>Freigeben</button></div></form><p><a href="/anmelden">Zur Anmeldung</a></p>''', schmal=True)
