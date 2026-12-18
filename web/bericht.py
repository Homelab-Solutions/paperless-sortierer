"""Bericht-Mails: Statistik aus dem Änderungsprotokoll, offene Aufgaben aus Paperless, Zeitplan je Bericht.

Der Admin legt unter „Berichte“ beliebig viele Berichte an (Rhythmus, Uhrzeit, Inhalte, Empfänger).
Gelesen wird nur: data/aenderungen.jsonl, data/korrespondenten_angelegt.jsonl, data/lauf.log, data/zustand.json
und lesende Paperless-Abfragen. Die Mail enthält Titel und Sortierer-Notizen offener Dokumente, keine Dokumentinhalte.
"""
import calendar, json, os, re, secrets, urllib.parse, urllib.request
from datetime import datetime, timedelta
from html import escape as e

RHYTHMEN = [('taeglich', 'Täglich'), ('woechentlich', 'Wöchentlich'), ('monatlich', 'Monatlich')]
WOCHENTAGE = ['Montag', 'Dienstag', 'Mittwoch', 'Donnerstag', 'Freitag', 'Samstag', 'Sonntag']
INHALTE = [('statistik', 'Statistik: bearbeitete Dokumente, Vergleich zum vorigen Zeitraum, Verlauf'),
           ('aufgaben', 'Offene Aufgaben: Dokumente, die du selbst prüfen musst (mit Grund und Link)'),
           ('korrespondenten', 'Neu angelegte Korrespondenten'),
           ('laeufe', 'Läufe und Fehler des Sortierers')]
VORLAGEN = {
    'woche': {'name': 'Wochenbericht', 'rhythmus': 'woechentlich', 'wochentag': 0, 'uhrzeit': '08:00',
              'inhalte': [k for k, _ in INHALTE], 'nur_bei_aufgaben': False},
    'tag': {'name': 'Tägliche Aufgaben', 'rhythmus': 'taeglich', 'uhrzeit': '07:30',
            'inhalte': ['aufgaben', 'laeufe'], 'nur_bei_aufgaben': True},
    'monat': {'name': 'Monatsbericht', 'rhythmus': 'monatlich', 'monatstag': 1, 'uhrzeit': '08:00',
              'inhalte': ['statistik', 'korrespondenten', 'laeufe'], 'nur_bei_aufgaben': False},
}
MAX_BERICHTE = 10
MAX_LISTE = 25
UHR_RE = re.compile(r'^([01]\d|2[0-3]):[0-5]\d$')


def daten_ordner():
    return os.environ.get('DATEN_DIR', 'data')


# ---------- Berichte (Konfiguration) ----------
def neu(vorlage='woche'):
    b = {'id': secrets.token_hex(4), 'name': 'Bericht', 'aktiv': True, 'rhythmus': 'woechentlich', 'wochentag': 0,
         'monatstag': 1, 'uhrzeit': '08:00', 'empfaenger': [], 'inhalte': [k for k, _ in INHALTE],
         'nur_bei_aufgaben': False, 'mit_titeln': True, 'letzter_versand': datetime.now().isoformat(timespec='seconds'), 'letzter_fehler': ''}
    b.update(json.loads(json.dumps(VORLAGEN.get(vorlage, VORLAGEN['woche']))))
    return b


def faellig_zeit(b, jetzt):
    """Letzter planmäßiger Zeitpunkt <= jetzt."""
    h, m = (int(x) for x in (b.get('uhrzeit') or '08:00').split(':'))
    heute = jetzt.replace(hour=h, minute=m, second=0, microsecond=0)
    if b['rhythmus'] == 'taeglich':
        return heute if heute <= jetzt else heute - timedelta(days=1)
    if b['rhythmus'] == 'woechentlich':
        t = heute - timedelta(days=(jetzt.weekday() - int(b.get('wochentag', 0))) % 7)
        return t if t <= jetzt else t - timedelta(days=7)
    tag = min(int(b.get('monatstag', 1)), 28)
    t = heute.replace(day=tag)
    if t > jetzt:
        j, mo = (t.year, t.month - 1) if t.month > 1 else (t.year - 1, 12)
        t = t.replace(year=j, month=mo)
    return t


def naechste_zeit(b, jetzt):
    t = faellig_zeit(b, jetzt)
    if b['rhythmus'] == 'taeglich': return t + timedelta(days=1)
    if b['rhythmus'] == 'woechentlich': return t + timedelta(days=7)
    j, mo = (t.year, t.month + 1) if t.month < 12 else (t.year + 1, 1)
    return t.replace(year=j, month=mo)


def zeitraum(b, ende):
    if b['rhythmus'] == 'taeglich': return ende - timedelta(days=1), ende
    if b['rhythmus'] == 'woechentlich': return ende - timedelta(days=7), ende
    j, mo = (ende.year, ende.month - 1) if ende.month > 1 else (ende.year - 1, 12)
    return ende.replace(year=j, month=mo, day=min(ende.day, calendar.monthrange(j, mo)[1])), ende


def ist_faellig(b, jetzt):
    if not b.get('aktiv'): return False
    try: letzt = datetime.fromisoformat(b.get('letzter_versand') or '1970-01-01T00:00:00')
    except ValueError: letzt = datetime(1970, 1, 1)
    return letzt < faellig_zeit(b, jetzt)


def beschreibe(b):
    u = b.get('uhrzeit', '08:00')
    if b['rhythmus'] == 'taeglich': return f'täglich um {u} Uhr'
    if b['rhythmus'] == 'woechentlich': return f"jeden {WOCHENTAGE[int(b.get('wochentag', 0))]} um {u} Uhr"
    return f"monatlich am {int(b.get('monatstag', 1))}. um {u} Uhr"


# ---------- Daten ----------
def _jsonl(datei):
    try:
        with open(os.path.join(daten_ordner(), datei), encoding='utf-8') as f:
            for z in f:
                if z.strip():
                    try: yield json.loads(z)
                    except ValueError: pass
    except OSError:
        return


def _zeit(text):
    try: return datetime.fromisoformat(text)
    except (TypeError, ValueError): return None


def statistik(start, ende, pruefen_id):
    """Zählt Protokolleinträge im Zeitraum [start, ende)."""
    s = {k: 0 for k in ('posteingang_fertig', 'posteingang_pruefen', 'nachgeprueft_fertig', 'nachgeprueft_pruefen',
                        'bestand_zurueck', 'bestand_still', 'person', 'titel', 'korrespondent', 'sonstig')}
    dokumente, je_tag, notizen = set(), {}, {}
    for d in _jsonl('aenderungen.jsonl'):
        t = _zeit(d.get('zeit'))
        if d.get('notiz'): notizen[d.get('id')] = d['notiz']          # letzte Notiz je Dokument (für offene Aufgaben)
        if not t or not (start <= t < ende): continue
        neu_, art = d.get('neu') or {}, d.get('art')
        pr = (pruefen_id in (neu_.get('tags') or [])) if pruefen_id is not None else bool(d.get('notiz'))
        if art == 'posteingang': s['posteingang_pruefen' if pr else 'posteingang_fertig'] += 1
        elif art == 'neupruefung': s['nachgeprueft_pruefen' if pr else 'nachgeprueft_fertig'] += 1
        elif art == 'pruefung': s['bestand_zurueck'] += 1
        elif art == 'bestand-still': s['bestand_still'] += 1
        else: s['sonstig'] += 1
        if 'storage_path' in neu_: s['person'] += 1
        if 'title' in neu_: s['titel'] += 1
        if 'correspondent' in neu_: s['korrespondent'] += 1
        dokumente.add(d.get('id'))
        je_tag[t.date()] = je_tag.get(t.date(), 0) + 1
    s['dokumente'] = len(dokumente)
    s['je_tag'] = je_tag
    s['notizen'] = notizen
    s['korrespondenten'] = [k.get('name', '') for k in _jsonl('korrespondenten_angelegt.jsonl')
                            if (lambda t: t and start <= t < ende)(_zeit(k.get('zeit')))]
    return s


def laeufe(start, ende):
    erg = {'laeufe': 0, 'fehler': [], 'letzter_ok': None}
    try:
        with open(os.path.join(daten_ordner(), 'lauf.log'), encoding='utf-8', errors='replace') as f:
            zeilen = f.readlines()
    except OSError:
        return erg
    for z in zeilen:
        t = _zeit(z[:19].replace(' ', 'T'))
        if not t: continue
        if 'Lauf beendet' in z and t < ende: erg['letzter_ok'] = t
        if not (start <= t < ende): continue
        if 'Lauf beendet' in z: erg['laeufe'] += 1
        elif re.search(r'Fehler|Zeitlimit|abgebrochen|Traceback', z) and 'Lauf über die Statusseite' not in z:
            erg['fehler'].append(z.strip()[:220])
    return erg


def paperless_aufgaben(notizen):
    """Offene Aufgaben aus Paperless: Dokumente mit dem Prüf-Tag, unbearbeitete im Posteingang."""
    import einstellungen as E_mod
    basis = os.environ.get('PAPERLESS_URL', '').rstrip('/')
    zugangswert = os.environ.get('PAPERLESS_TOKEN', '')
    erg = {'fehler': None, 'pruefen': [], 'pruefen_anzahl': 0, 'unbearbeitet': 0, 'basis': basis, 'pruefen_id': None,
           'fehlgeschlagen': 0}
    try:
        z = json.load(open(os.path.join(daten_ordner(), 'zustand.json')))
        erg['fehlgeschlagen'] = sum(1 for v in (z.get('fehler') or {}).values() if v >= 3)
    except (OSError, ValueError):
        pass
    if not basis or not zugangswert:
        erg['fehler'] = 'keine Verbindung zu Paperless eingerichtet'
        return erg
    kopf = {'Authorization': 'Token ' + zugangswert, 'Accept': 'application/json'}

    def hole(pfad):
        with urllib.request.urlopen(urllib.request.Request(basis + pfad, headers=kopf), timeout=20) as r:
            return json.load(r)
    try:
        E = E_mod.lade(daten_ordner())
        tags, url = [], '/api/tags/?page_size=100'
        while url:
            d = hole(url); tags += d['results']
            n = d.get('next'); url = n[len(basis):] if n and n.startswith(basis) else None
        name_id = {t['name']: t['id'] for t in tags}
        pid, fid = name_id.get(E['tags']['pruefen']), name_id.get(E['tags']['fertig'])
        erg['pruefen_id'] = pid
        if pid is not None:
            d = hole(f'/api/documents/?tags__id__all={pid}&page_size={MAX_LISTE}&ordering=-added&fields=id,title,added')
            erg['pruefen_anzahl'] = d.get('count', 0)
            erg['pruefen'] = [{'id': x['id'], 'titel': x.get('title') or f"Dokument {x['id']}",
                               'grund': notizen.get(x['id']) or '', 'link': f"{basis}/documents/{x['id']}/details"}
                              for x in d.get('results', [])]
        q = 'is_in_inbox=true' + (f'&tags__id__none={fid}' if fid is not None else '')
        erg['unbearbeitet'] = hole(f'/api/documents/?{q}&page_size=1&fields=id').get('count', 0)
    except Exception as ex:
        erg['fehler'] = f'Paperless nicht erreichbar ({type(ex).__name__})'
    return erg


def sammle(b, start, ende):
    """Alle Werte für einen Bericht. Ohne Paperless-Verbindung bleiben die Aufgaben leer (mit Hinweis)."""
    a = paperless_aufgaben({})
    s = statistik(start, ende, a['pruefen_id'])
    for x in a['pruefen']: x['grund'] = s['notizen'].get(x['id'], '')
    dauer = ende - start
    v = statistik(start - dauer, start, a['pruefen_id'])
    return {'s': s, 'v': v, 'a': a, 'l': laeufe(start, ende), 'start': start, 'ende': ende}


def aufgaben_anzahl(d):
    a = d['a']
    return a['pruefen_anzahl'] + a['unbearbeitet'] + a['fehlgeschlagen'] + (1 if d['l']['fehler'] else 0)


# ---------- Mail ----------
FARBE = {'akzent': '#2f6f62', 'rand': '#e3e6e8', 'fl': '#f6f8f8', 'text': '#1f2a30', 'leise': '#66737b',
         'warn': '#a35d00', 'warn_fl': '#fff4e0', 'ok': '#2e7d32', 'ok_fl': '#e9f5ea', 'fehler': '#b3261e'}


def _zr(start, ende, rhythmus):
    letzt = ende - timedelta(seconds=1)
    if rhythmus == 'taeglich': return f'{start:%d.%m.%Y %H:%M} – {ende:%d.%m.%Y %H:%M}'
    return f'{start:%d.%m.} – {letzt:%d.%m.%Y}'


def _diff(neu_, alt):
    if alt == neu_: return 'wie zuvor'
    return f"{'+' if neu_ > alt else '−'}{abs(neu_ - alt)} zum Vorzeitraum"


def _kachel(zahl, text, unten):
    F = FARBE
    return (f'<td style="padding:6px;width:33%" valign="top"><div style="background:{F["fl"]};border:1px solid {F["rand"]};'
            f'border-radius:8px;padding:12px"><div style="font-size:26px;font-weight:700;color:{F["text"]}">{zahl}</div>'
            f'<div style="font-size:13px;color:{F["text"]}">{e(text)}</div>'
            f'<div style="font-size:12px;color:{F["leise"]};margin-top:2px">{e(unten)}</div></div></td>')


def _abschnitt(titel):
    return (f'<h2 style="font-size:17px;margin:26px 0 8px;color:{FARBE["text"]};border-bottom:2px solid {FARBE["akzent"]};'
            f'padding-bottom:4px">{e(titel)}</h2>')


def _verlauf(d, rhythmus):
    """Balken je Tag (Woche) bzw. je Woche (Monat)."""
    if rhythmus == 'taeglich': return ''
    je_tag, start, ende = d['s']['je_tag'], d['start'], d['ende']
    gruppen = []
    t, letzt = start.date(), (ende - timedelta(seconds=1)).date()
    if rhythmus == 'woechentlich':
        while t <= letzt:
            gruppen.append((f"{WOCHENTAGE[t.weekday()][:2]} {t:%d.%m.}", je_tag.get(t, 0))); t += timedelta(days=1)
    else:
        while t <= letzt:
            bis = min(t + timedelta(days=6), letzt)
            gruppen.append((f'{t:%d.%m.}–{bis:%d.%m.}', sum(n for k, n in je_tag.items() if t <= k <= bis)))
            t = bis + timedelta(days=1)
    hoechst = max([n for _, n in gruppen] + [1])
    zeilen = ''.join(
        f'<tr><td style="font-size:12px;color:{FARBE["leise"]};padding:2px 8px 2px 0;white-space:nowrap">{e(k)}</td>'
        f'<td style="width:100%;padding:2px 0"><table role="presentation" cellpadding="0" cellspacing="0" width="100%"><tr>'
        + (f'<td style="background:{FARBE["akzent"]};height:12px;border-radius:3px;width:{max(1, round(n * 100 / hoechst))}%"></td>' if n else '')
        + f'<td style="font-size:12px;padding-left:6px;color:{FARBE["text"]}">{n}</td></tr></table></td></tr>'
        for k, n in gruppen)
    return (f'<p style="font-size:13px;color:{FARBE["leise"]};margin:12px 0 4px">Änderungen je '
            f'{"Tag" if rhythmus == "woechentlich" else "Woche"}</p><table role="presentation" width="100%" cellpadding="0" cellspacing="0">{zeilen}</table>')


def baue(b, d, status_adresse=''):
    """(Betreff, HTML, Text) für einen Bericht."""
    F, s, v, a, l = FARBE, d['s'], d['v'], d['a'], d['l']
    inh = set(b.get('inhalte') or [])
    zr = _zr(d['start'], d['ende'], b['rhythmus'])
    offen = aufgaben_anzahl(d)
    betreff = f"Paperless-Sortierer: {b.get('name') or 'Bericht'} {zr} – " + (
        f"{offen} offene Aufgabe{'n' if offen != 1 else ''}" if offen else 'nichts zu tun')
    h, t = [], [f"{b.get('name') or 'Bericht'} – {zr}", '']

    # Zusammenfassung oben
    if offen:
        h.append(f'<div style="background:{F["warn_fl"]};border-left:4px solid {F["warn"]};padding:10px 14px;border-radius:6px;'
                 f'font-size:15px"><b>Für dich zu tun: {offen}</b> – Einzelheiten unter „Offene Aufgaben“.</div>')
        t.append(f'Für dich zu tun: {offen}')
    else:
        h.append(f'<div style="background:{F["ok_fl"]};border-left:4px solid {F["ok"]};padding:10px 14px;border-radius:6px;'
                 f'font-size:15px"><b>Alles erledigt</b> – keine Dokumente warten auf dich.</div>')
        t.append('Alles erledigt – keine Dokumente warten auf dich.')
    if a['fehler'] and ('aufgaben' in inh or offen == 0):
        h.append(f'<p style="color:{F["fehler"]};font-size:13px">Hinweis: {e(a["fehler"])} – offene Aufgaben konnten nicht abgefragt werden.</p>')
        t.append(f"Hinweis: {a['fehler']}")

    if 'statistik' in inh:
        fertig = s['posteingang_fertig'] + s['nachgeprueft_fertig']
        vfertig = v['posteingang_fertig'] + v['nachgeprueft_fertig']
        pruef = s['posteingang_pruefen'] + s['nachgeprueft_pruefen'] + s['bestand_zurueck']
        vpruef = v['posteingang_pruefen'] + v['nachgeprueft_pruefen'] + v['bestand_zurueck']
        h.append(_abschnitt('Statistik'))
        h.append('<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>'
                 + _kachel(s['dokumente'], 'Dokumente bearbeitet', _diff(s['dokumente'], v['dokumente']))
                 + _kachel(fertig, 'automatisch abgeschlossen', _diff(fertig, vfertig))
                 + _kachel(pruef, 'an dich zum Prüfen', _diff(pruef, vpruef)) + '</tr></table>')
        details = [('Posteingang abgeschlossen', s['posteingang_fertig']), ('Posteingang zum Prüfen markiert', s['posteingang_pruefen']),
                   ('Nach erneuter Prüfung abgeschlossen', s['nachgeprueft_fertig']),
                   ('Bestand: still korrigiert', s['bestand_still']), ('Bestand: zurück in den Posteingang', s['bestand_zurueck']),
                   ('Titel gesetzt', s['titel']), ('Korrespondent gesetzt/geändert', s['korrespondent']),
                   ('Person (Speicherpfad) korrigiert', s['person']), ('Neue Korrespondenten', len(s['korrespondenten']))]
        h.append(f'<p style="font-size:13px;color:{F["leise"]};margin:12px 0 2px">Einzelne Schritte (ein Dokument kann mehrere haben)</p>')
        h.append('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="font-size:13px">'
                 + ''.join(f'<tr><td style="padding:4px 0;border-bottom:1px solid {F["rand"]};color:{F["text"]}">{e(k)}</td>'
                           f'<td align="right" style="padding:4px 0;border-bottom:1px solid {F["rand"]};font-weight:600">{n}</td></tr>'
                           for k, n in details) + '</table>')
        h.append(_verlauf(d, b['rhythmus']))
        t += ['', 'STATISTIK', f"Dokumente bearbeitet: {s['dokumente']} ({_diff(s['dokumente'], v['dokumente'])})",
              f"Automatisch abgeschlossen: {fertig}", f"An dich zum Prüfen: {pruef}"] + [f'  {k}: {n}' for k, n in details]

    if 'aufgaben' in inh:
        h.append(_abschnitt('Offene Aufgaben'))
        t += ['', 'OFFENE AUFGABEN']
        punkte = []
        if a['pruefen_anzahl']: punkte.append(f"{a['pruefen_anzahl']} Dokument{'e' if a['pruefen_anzahl'] != 1 else ''} zum Prüfen – die KI war sich nicht sicher")
        if a['unbearbeitet']: punkte.append(f"{a['unbearbeitet']} Dokument{'e' if a['unbearbeitet'] != 1 else ''} im Posteingang noch nicht bearbeitet (folgen beim nächsten Lauf)")
        if a['fehlgeschlagen']: punkte.append(f"{a['fehlgeschlagen']} Dokument{'e' if a['fehlgeschlagen'] != 1 else ''} nach drei Versuchen übersprungen (z. B. KI nicht erreichbar oder Text leer)")
        if l['fehler']: punkte.append('Der Sortierer meldete Fehler – siehe „Läufe und Fehler“')
        if not punkte and not a['fehler']: punkte.append('Keine – der Posteingang ist leer.')
        h.append('<ul style="font-size:14px;padding-left:20px;margin:6px 0">' + ''.join(f'<li style="margin:3px 0">{e(p)}</li>' for p in punkte) + '</ul>')
        t += [f'- {p}' for p in punkte]
        if a['pruefen'] and b.get('mit_titeln', True):
            h.append(f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="font-size:13px;margin-top:6px">'
                     f'<tr><th align="left" style="padding:5px 6px;background:{F["fl"]};border-bottom:1px solid {F["rand"]}">Dokument</th>'
                     f'<th align="left" style="padding:5px 6px;background:{F["fl"]};border-bottom:1px solid {F["rand"]}">Warum prüfen?</th></tr>'
                     + ''.join(f'<tr><td valign="top" style="padding:6px;border-bottom:1px solid {F["rand"]};width:40%">'
                               f'<a href="{e(x["link"])}" style="color:{F["akzent"]};font-weight:600">{e(x["titel"][:120])}</a>'
                               f'<div style="color:{F["leise"]};font-size:11px">#{x["id"]}</div></td>'
                               f'<td valign="top" style="padding:6px;border-bottom:1px solid {F["rand"]};color:{F["text"]}">'
                               f'{e(x["grund"][:400]) or "–"}</td></tr>' for x in a['pruefen']) + '</table>')
            t += [f"  #{x['id']} {x['titel'][:120]} – {x['grund'][:200] or '–'}\n    {x['link']}" for x in a['pruefen']]
            if a['pruefen_anzahl'] > len(a['pruefen']):
                rest = a['pruefen_anzahl'] - len(a['pruefen'])
                h.append(f'<p style="font-size:12px;color:{F["leise"]}">… und {rest} weitere.</p>')
                t.append(f'  … und {rest} weitere')
        if a['pruefen_anzahl'] and a['basis'] and a['pruefen_id'] is not None:
            h.append(f'<p style="font-size:13px"><a href="{e(a["basis"])}/documents?tags__id__all={a["pruefen_id"]}" '
                     f'style="color:{F["akzent"]}">Alle zum Prüfen in Paperless öffnen</a></p>')
            h.append(f'<p style="font-size:12px;color:{F["leise"]}">So geht’s: Dokument öffnen, Angaben korrigieren, dann den Posteingangs-Tag entfernen. '
                     'Den Prüf-Tag entfernt der Sortierer beim nächsten Lauf selbst.</p>')
            t.append(f"  Alle zum Prüfen: {a['basis']}/documents?tags__id__all={a['pruefen_id']}")

    if 'korrespondenten' in inh:
        h.append(_abschnitt('Neue Korrespondenten'))
        k = s['korrespondenten']
        h.append('<p style="font-size:13px">' + (', '.join(e(x) for x in k[:60]) + (f' … und {len(k) - 60} weitere' if len(k) > 60 else '')
                                                if k else 'Keine.') + '</p>')
        t += ['', 'NEUE KORRESPONDENTEN', ', '.join(k) if k else 'Keine.']

    if 'laeufe' in inh:
        h.append(_abschnitt('Läufe und Fehler'))
        lo = f"{l['letzter_ok']:%d.%m.%Y %H:%M}" if l['letzter_ok'] else 'noch keiner'
        h.append(f'<p style="font-size:13px">{l["laeufe"]} Läufe im Zeitraum, letzter vollständiger Lauf: {e(lo)}.</p>')
        t += ['', 'LÄUFE UND FEHLER', f"{l['laeufe']} Läufe, letzter vollständiger Lauf: {lo}"]
        if l['fehler']:
            h.append(f'<p style="font-size:13px;color:{F["fehler"]}">{len(l["fehler"])} Fehlermeldung(en), die letzten:</p>'
                     f'<pre style="font-size:11px;background:{F["fl"]};padding:8px;border-radius:6px;white-space:pre-wrap">'
                     + e('\n'.join(l['fehler'][-5:])) + '</pre>')
            t += l['fehler'][-5:]
        else:
            h.append(f'<p style="font-size:13px;color:{F["ok"]}">Keine Fehler.</p>')
            t.append('Keine Fehler.')

    fuss = f"Bericht „{e(b.get('name') or '')}“, {e(beschreibe(b))}."
    if status_adresse:
        fuss += f' Ändern unter <a href="{e(status_adresse)}/admin/berichte" style="color:{F["leise"]}">Sortierer → Berichte</a>.'
        t += ['', f'Ändern unter {status_adresse}/admin/berichte']
    html = (f'<!doctype html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{e(betreff)}</title></head><body style="margin:0;padding:0;background:#eef1f2">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#eef1f2"><tr><td align="center" style="padding:16px 8px">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:640px;background:#ffffff;border-radius:10px;'
            f'font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:{F["text"]}">'
            f'<tr><td style="background:{F["akzent"]};color:#ffffff;padding:16px 20px;border-radius:10px 10px 0 0">'
            f'<div style="font-size:13px;opacity:.85">Paperless-Sortierer</div>'
            f'<div style="font-size:20px;font-weight:700">{e(b.get("name") or "Bericht")}</div>'
            f'<div style="font-size:13px;opacity:.85">{e(zr)}</div></td></tr>'
            f'<tr><td style="padding:16px 20px 20px">{"".join(h)}'
            f'<p style="font-size:11px;color:{F["leise"]};margin-top:28px;border-top:1px solid {F["rand"]};padding-top:8px">{fuss}</p>'
            f'</td></tr></table></td></tr></table></body></html>')
    return betreff, html, '\n'.join(t)
