#!/usr/bin/env python3
"""Setzt Titel, Tags, Kategorie und Speicherpfad (Person) und Korrespondent auf den protokollierten alten Stand zurück.
Aufruf: rueckgaengig.py <id> [<id> ...]   oder   rueckgaengig.py --alle
Notizen des Sortierers bleiben stehen (bei Bedarf in Paperless löschen)."""
import json, os, sys, urllib.request
ORDNER = os.environ.get('DATEN_DIR') or os.path.dirname(os.path.abspath(__file__))
env = os.environ


def zugang():
    """Wie die Weboberfläche: Einstellungen → Paperless-Verbindung (data/konten.db), sonst PAPERLESS_URL/PAPERLESS_TOKEN."""
    url, zugangswert = env.get('PAPERLESS_URL', ''), env.get('PAPERLESS_TOKEN', '')
    db = os.path.join(ORDNER, 'konten.db')
    if os.path.exists(db):
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from web import speicher, schutz
        speicher.oeffne(db)
        schutz.lade_schluessel(env.get('SCHLUESSEL', ''), os.path.join(ORDNER, '.schluessel'))
        url = speicher.option('paperless_url') or url
        if speicher.option('paperless_token'): zugangswert = schutz.entschluessele(speicher.option('paperless_token'), 'paperless')
    if not url or not zugangswert: sys.exit('Paperless-Adresse oder -Token fehlt (Einstellungen → Paperless-Verbindung)')
    return url.rstrip('/'), zugangswert


BASE, _ZUGANG = zugang()
HDR = {'Authorization': 'Token ' + _ZUGANG, 'Content-Type': 'application/json', 'Accept': 'application/json'}
erste, pfad, korr = {}, {}, {}
for z in open(os.path.join(ORDNER, 'aenderungen.jsonl')):
    e = json.loads(z)
    erste.setdefault(e['id'], e['alt'])  # ältester Stand je Dokument
    if 'storage_path' in e['alt']: pfad.setdefault(e['id'], e['alt']['storage_path'])
    if 'correspondent' in e['alt']: korr.setdefault(e['id'], e['alt']['correspondent'])
ziele = list(erste) if sys.argv[1:] == ['--alle'] else [int(a) for a in sys.argv[1:]]
for did in ziele:
    alt = erste[did]
    daten = {'title': alt['title'], 'tags': alt['tags'], 'custom_fields': alt['custom_fields']}
    if did in pfad: daten['storage_path'] = pfad[did]
    if did in korr: daten['correspondent'] = korr[did]
    req = urllib.request.Request(f'{BASE}/api/documents/{did}/', headers=HDR, method='PATCH',
                                 data=json.dumps(daten).encode())
    urllib.request.urlopen(req, timeout=60).read()
    print('zurückgesetzt', did)
