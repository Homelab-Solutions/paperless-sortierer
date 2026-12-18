"""Seite „Berichte“: Bericht-Mails anlegen, einstellen, Vorschau, Testversand, löschen (nur Admin)."""
from datetime import datetime
from html import escape as e
from .ansicht import rahmen, feld, haken, auswahl, csrf, meldung
from . import bericht


def _bericht_form(c, b, jetzt):
    bid = e(b['id'])
    try: letzt = datetime.fromisoformat(b.get('letzter_versand') or '')
    except ValueError: letzt = None
    status = (f"Nächster Versand: {bericht.naechste_zeit(b, jetzt):%d.%m.%Y %H:%M}" if b.get('aktiv') else 'Ausgeschaltet')
    status += f" · zuletzt fällig/gesendet: {letzt:%d.%m.%Y %H:%M}" if letzt else ''
    fehler = f'<div class="meldung fehler" role="status">Letzter Versand fehlgeschlagen: {e(b["letzter_fehler"])}</div>' if b.get('letzter_fehler') else ''
    inhalte = ''.join(haken(t, f'inhalt_{k}', k in (b.get('inhalte') or [])) for k, t in bericht.INHALTE)
    return f'''<fieldset><legend>{e(b.get("name") or "Bericht")}</legend>
<p class="hilfe">{e((bericht.beschreibe(b) + " · ") if b.get("aktiv") else "")}{e(status)}</p>{fehler}
<form method="post" action="/admin/berichte/{bid}/speichern">{c}
{haken('Bericht senden (eingeschaltet)', 'aktiv', b.get('aktiv'))}
{feld('Name', 'name', b.get('name', ''), 'text', 'Erscheint im Betreff, z. B. „Wochenbericht“.', id=f'n-{bid}', maxlength=60, required=True)}
<div class="raster2">
<div>{auswahl('Rhythmus', 'rhythmus', bericht.RHYTHMEN, b['rhythmus']).replace('id="f-rhythmus"', f'id="f-rhythmus-{bid}"').replace('for="f-rhythmus"', f'for="f-rhythmus-{bid}"')}</div>
<div>{feld('Uhrzeit', 'uhrzeit', b.get('uhrzeit', '08:00'), 'time', id=f'u-{bid}', required=True)}</div>
<div>{auswahl('Wochentag (bei „Wöchentlich“)', 'wochentag', list(enumerate(bericht.WOCHENTAGE)), b.get('wochentag', 0)).replace('id="f-wochentag"', f'id="f-wochentag-{bid}"').replace('for="f-wochentag"', f'for="f-wochentag-{bid}"')}</div>
<div>{feld('Tag im Monat (bei „Monatlich“, 1–28)', 'monatstag', b.get('monatstag', 1), 'number', id=f'm-{bid}', min=1, max=28)}</div>
</div>
{feld('Empfänger', 'empfaenger', ', '.join(b.get('empfaenger') or []), 'text',
      'Mehrere Adressen mit Komma trennen. Leer = alle Administratoren mit gültiger E-Mail-Adresse.', id=f'e-{bid}', maxlength=1000)}
<p><b>Inhalt</b></p>{inhalte}
{haken('Titel und Prüfgrund der Dokumente aufführen (mit Link nach Paperless)', 'mit_titeln', b.get('mit_titeln', True),
       'Die Mail läuft über deinen Mail-Anbieter. Ohne Häkchen enthält sie nur Zahlen.')}
{haken('Nur senden, wenn es offene Aufgaben gibt', 'nur_bei_aufgaben', b.get('nur_bei_aufgaben'),
       'Offene Aufgaben: Dokumente zum Prüfen, unbearbeitete im Posteingang, übersprungene Dokumente, Fehler des Sortierers.')}
<div class="aktionen"><button>Speichern</button>
<a class="knopf zweit" href="/admin/berichte/{bid}/vorschau" target="_blank" rel="noopener">Vorschau</a></div></form>
<div class="aktionen">
<form class="zeile" method="post" action="/admin/berichte/{bid}/senden">{c}<button class="zweit">Jetzt an die Empfänger senden</button></form>
<form class="zeile" method="post" action="/admin/berichte/{bid}/loeschen" data-frage="Bericht „{e(b.get('name') or '')}“ löschen?">{c}<button class="gefahr">Löschen</button></form>
</div></fieldset>'''


def seite(nutzer, csrf_token, berichte, smtp_ok, admins, m=None):
    c, jetzt = csrf(csrf_token), datetime.now()
    teile = [meldung(m)]
    if not smtp_ok:
        teile.append('<div class="meldung warn" role="status">Der E-Mail-Versand ist noch nicht eingerichtet. Berichte werden erst '
                     'gesendet, wenn unter <a href="/admin/mail">E-Mail</a> ein Server eingetragen ist.</div>')
    teile.append('<p>Berichte fassen zusammen, was der Sortierer erledigt hat, und nennen, was du selbst prüfen musst – '
                 'zum Beispiel Dokumente, die die KI nicht sicher zuordnen konnte. Du kannst mehrere Berichte mit eigenem '
                 'Rhythmus und Inhalt anlegen, etwa eine tägliche Aufgaben-Mail und einen Monatsbericht.</p>')
    teile.append('<p class="hilfe">Ohne eigene Empfänger gehen Berichte an: '
                 + (e(', '.join(admins)) if admins else '<b>niemanden</b> – kein Administrator hat eine gültige E-Mail-Adresse. Bitte Empfänger eintragen.')
                 + '</p>')
    teile += [_bericht_form(c, b, jetzt) for b in berichte]
    if len(berichte) < bericht.MAX_BERICHTE:
        teile.append(f'''<h2>Neuer Bericht</h2><form method="post" action="/admin/berichte/neu">{c}
{auswahl('Vorlage', 'vorlage', [('woche', 'Wochenbericht – Statistik, Aufgaben, Korrespondenten, Läufe (montags 8 Uhr)'),
                                ('tag', 'Tägliche Aufgaben – nur wenn etwas zu tun ist (7:30 Uhr)'),
                                ('monat', 'Monatsbericht – Statistik (am 1. um 8 Uhr)')], 'woche',
         'Alles lässt sich danach ändern.')}
<div class="aktionen"><button>Anlegen</button></div></form>''')
    return rahmen('Berichte per E-Mail', ''.join(teile), nutzer, csrf_token, '/admin/berichte')
