#!/usr/bin/env python3
"""Paperless-Sortierer: ordnet Posteingangs-Dokumente zu (Kategorie, Titel); sichere schließt er ab (#unsortiert weg), unsichere bekommen #prüfen.

Ablauf je Lauf:
  1. Posteingang (#unsortiert, ohne #ki-zugeordnet): Kategorie + Titel setzen, Tags #ki-zugeordnet (+ #prüfen), ggf. Notiz.
  2. Nur wenn der Posteingang leer ist: einige bereits sortierte Dokumente PRÜFEN (nichts ändern außer #prüfen + Notiz).
Nie geändert: Dokumenttyp, Besitzer; nie gelöscht. Speicherpfad nur für Person/Haushalt-Korrekturen.
Korrespondent: fehlende werden angelegt/umgestellt (ähnliche Namen: Lesefehler-/KI-Abgleich); nicht bestimmbar -> eingetragener bleibt.
Person: voller Name aus dem Haushalt entscheidet; Kontoauszug: Kontoinhaber im Kopf; mehrere -> Haushalt oder #prüfen.
#prüfen-Dokumente im Posteingang werden einmal neu geprüft; erledigte Sortierer-Notizen werden entfernt.
Jede Änderung wird vorher mit dem alten Stand in aenderungen.jsonl protokolliert (rueckgaengig.py).

Einstellungen: data/einstellungen.json (siehe einstellungen.py); Zugangsdaten nur aus der Umgebung (.env).
Optionen: --limit N (Posteingang je Lauf), --pruefen N (sortierte je Lauf, 0 = aus) – Standard aus den Einstellungen; --trocken
"""
import json, sys, re, os, time, argparse, collections, difflib, urllib.request, urllib.error
from datetime import datetime, date
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I lässt den Skriptordner weg
import einstellungen

ORDNER = os.environ.get('DATEN_DIR') or os.path.dirname(os.path.abspath(__file__))
ZUSTAND = os.path.join(ORDNER, 'zustand.json')
PROTOKOLL = os.path.join(ORDNER, 'aenderungen.jsonl')
LOG = os.path.join(ORDNER, 'lauf.log')
os.umask(0o077)
E = einstellungen.lade(ORDNER)
AKT = E['aktionen']
OLLAMA = einstellungen.ki_adresse(E['ki'])
CLOUD = einstellungen.ki_cloud(E['ki'])          # Ollama Cloud: kein JSON-Schema möglich, Antwort wird selbst geprüft
KI_KOPF = {'Content-Type': 'application/json'}
if einstellungen.ki_extern(E['ki']) and E['ki'].get('cloud_erlaubt') is not True:
    sys.exit('KI außerhalb des eigenen Netzes ohne Einverständnis – Lauf abgebrochen (Einstellungen → KI)')
if E['ki'].get('anbieter') == 'ollama_cloud':
    if not os.environ.get('OLLAMA_API_KEY'): sys.exit('Ollama Cloud: API-Schlüssel fehlt (Einstellungen → KI)')
    KI_KOPF['Authorization'] = 'Bearer ' + os.environ['OLLAMA_API_KEY']
MODELL = E['ki']['modell']
KAT_FELD = E['kategorie']['feld_id'] if AKT['kategorie'] else None
TAG_FERTIG, TAG_PRUEFEN = E['tags']['fertig'], E['tags']['pruefen']
MONATLICH = set(E['titel']['monatlich_dokumenttypen'])

ap = argparse.ArgumentParser()
ap.add_argument('--limit', type=int, default=E['zeitplan']['limit_posteingang'])
ap.add_argument('--pruefen', type=int, default=E['zeitplan']['limit_bestand'])
ap.add_argument('--trocken', action='store_true')
ap.add_argument('--bestand-jetzt', action='store_true', help='Bestandsprüfung auch bei offenem Posteingang (nur zum Testen)')
ap.add_argument('--nur', default='', help='Kommagetrennte IDs (nur zum Testen)')
ARG = ap.parse_args()
NUR = {int(i) for i in ARG.nur.split(',') if i}

# Zugangsdaten aus der Umgebung: die Weboberfläche setzt sie aus Einstellungen → Paperless-Verbindung, sonst .env/Vorlage
env = os.environ
if not env.get('PAPERLESS_URL') or not env.get('PAPERLESS_TOKEN'):
    sys.exit('Paperless-Adresse oder -Token fehlt (Einstellungen → Paperless-Verbindung)')
BASE = env['PAPERLESS_URL'].rstrip('/')
HDR = {'Authorization': 'Token ' + env['PAPERLESS_TOKEN'], 'Accept': 'application/json',
       'Content-Type': 'application/json'}

def log(text):
    zeile = f"{datetime.now():%Y-%m-%d %H:%M:%S} {text}"
    print(zeile, flush=True)
    with open(LOG, 'a') as f: f.write(zeile + '\n')

def api(methode, pfad, daten=None):
    req = urllib.request.Request(BASE + pfad, headers=HDR, method=methode,
                                 data=json.dumps(daten).encode() if daten is not None else None)
    with urllib.request.urlopen(req, timeout=120) as r:
        inhalt = r.read()
        return json.loads(inhalt) if inhalt else None

def alle(pfad, params=''):
    url, erg = f'/api/{pfad}/?page_size=100{params}', []
    while url:
        d = api('GET', url); erg += d['results']
        url = d['next'][len(BASE):] if d.get('next') else None
    return erg

def ollama_da():
    try:
        with urllib.request.urlopen(urllib.request.Request(OLLAMA + '/api/tags', headers=KI_KOPF), timeout=8) as r:
            return any(m['name'] == MODELL for m in json.load(r)['models'])
    except Exception:
        return False

zustand = json.load(open(ZUSTAND)) if os.path.exists(ZUSTAND) else {'fehler': {}, 'geprueft': []}
def speichere_zustand():
    if not ARG.trocken:
        json.dump(zustand, open(ZUSTAND, 'w'))

# ---------- Stammdaten ----------
tags = alle('tags')
TAGNAME = {t['id']: t['name'] for t in tags}
INBOX = {t['id'] for t in tags if t['is_inbox_tag']}
def tag_id(name):
    for t in tags:
        if t['name'] == name: return t['id']
    if ARG.trocken: return -1
    # owner=None: ohne Besitzer anlegen, sonst sehen andere Paperless-Benutzer den Eintrag nur als „Privat“
    t = api('POST', '/api/tags/', {'name': name, 'matching_algorithm': 0, 'is_inbox_tag': False, 'owner': None,
                                   'color': '#f0ad4e' if name == TAG_PRUEFEN else '#5bc0de'})
    tags.append(t); log(f'Tag angelegt: {name} (Zuweisung: keine)')
    return t['id']

KORR = {o['id']: o['name'] for o in alle('correspondents')}
TYP = {o['id']: o['name'] for o in alle('document_types')}
if KAT_FELD:
    feld = api('GET', f'/api/custom_fields/{KAT_FELD}/')
    KAT = {o['id']: o['label'] for o in feld['extra_data']['select_options']}
else:
    KAT = {}
KAT_ID = {v: k for k, v in KAT.items()}
PFAD = {o['id']: o['name'] for o in alle('storage_paths')}
# Person = Speicherpfad (Einstellungen); unbekannte Pfade werden ignoriert
PERSONEN = {p['vorname']: p['speicherpfad_id'] for p in E['personen']['liste']
            if p['speicherpfad_id'] in PFAD} if AKT['person'] else {}
HAUSHALT = E['personen']['gemeinsam_speicherpfad_id'] if E['personen']['gemeinsam_speicherpfad_id'] in PFAD else None
docs = alle('documents', '&fields=id,correspondent,document_type,tags,custom_fields,created,title,storage_path')
kat_von = lambda x: next((f['value'] for f in x['custom_fields'] if f['field'] == KAT_FELD), None) if KAT_FELD else None

sortiert = [x for x in docs if not INBOX & set(x['tags']) and kat_von(x)]
regel = collections.defaultdict(collections.Counter)
prof = collections.defaultdict(lambda: [collections.Counter(), collections.Counter()])
for x in sortiert:
    regel[(x['correspondent'], x['document_type'])][kat_von(x)] += 1
    prof[kat_von(x)][0][TYP.get(x['document_type'])] += 1
    prof[kat_von(x)][1][KORR.get(x['correspondent'])] += 1
HINWEIS = E['kategorie']['hinweise']
def profil(k):
    t, c = prof.get(k, [collections.Counter(), collections.Counter()])
    teile = [HINWEIS.get(KAT[k], '')]
    if t: teile.append('typisch: ' + ', '.join(n for n, _ in t.most_common(3) if n))
    if c: teile.append('Absender z. B. ' + ', '.join(n for n, _ in c.most_common(5) if n and n != 'Privat'))
    return f"- {KAT[k]}: " + '; '.join(p for p in teile if p)
KAT_TEXT = '\n'.join(profil(k) for k in KAT)

# ---------- KI ----------
_eig = {'absender_im_dokument': {'type': 'string'},
        'korrespondent_passt': {'type': 'boolean'},
        'dokumentart': {'type': 'string'}}
if KAT: _eig['kategorie'] = {'type': 'string', 'enum': list(KAT.values())}
_eig['titel_ohne_datum'] = {'type': 'string'}
_eig['begruendung'] = {'type': 'string'}
if PERSONEN: _eig['empfaenger'] = {'type': 'string', 'enum': list(PERSONEN) + ['mehrere', 'unklar']}
SCHEMA = {'type': 'object', 'properties': _eig,
          'required': [k for k in ['empfaenger', 'absender_im_dokument', 'korrespondent_passt', 'dokumentart',
                                   'kategorie', 'titel_ohne_datum', 'begruendung'] if k in _eig]}
EIGENE = (E['ki'].get('eigene_anweisungen') or '').strip()

def ki_aufruf(prompt, schema, kontext, zeitlimit):
    if CLOUD: return ki_aufruf_cloud(prompt, schema, kontext, zeitlimit)
    body = json.dumps({'model': MODELL, 'prompt': prompt, 'stream': False, 'think': False, 'format': schema,
                       'options': {'temperature': 0, 'num_ctx': kontext}}).encode()
    with urllib.request.urlopen(urllib.request.Request(OLLAMA + '/api/generate', data=body,
                                headers={'Content-Type': 'application/json'}), timeout=zeitlimit) as r:
        return json.loads(json.load(r)['response'])

def ki_aufruf_cloud(prompt, schema, kontext, zeitlimit):
    # Ollama Cloud unterstützt keine strukturierten Ausgaben (docs.ollama.com/cloud): Schema in die Anweisung, Antwort prüfen.
    text = (prompt + '\n\nAntworte ausschließlich mit EINEM JSON-Objekt ohne Markdown und ohne weiteren Text, '
            'passend zu diesem JSON-Schema:\n' + json.dumps(schema, ensure_ascii=False))
    body = json.dumps({'model': MODELL, 'messages': [{'role': 'user', 'content': text}], 'stream': False,
                       'options': {'temperature': 0, 'num_ctx': kontext}}).encode()
    with urllib.request.urlopen(urllib.request.Request(OLLAMA + '/api/chat', data=body, headers=KI_KOPF), timeout=zeitlimit) as r:
        return json_aus_antwort(json.load(r)['message']['content'], schema)

def json_aus_antwort(text, schema):
    text = re.sub(r'<think>.*?</think>', '', text or '', flags=re.S)
    a, b = text.find('{'), text.rfind('}')
    if a < 0 or b < a: raise ValueError('KI-Antwort enthält kein JSON')
    d = json.loads(text[a:b + 1])
    if not isinstance(d, dict): raise ValueError('KI-Antwort ist kein JSON-Objekt')
    for k in schema.get('required', []):
        if k not in d: raise ValueError(f'KI-Antwort ohne Feld {k}')
    for k, regel in schema.get('properties', {}).items():
        if k not in d: continue
        if regel.get('type') == 'boolean' and not isinstance(d[k], bool): raise ValueError(f'KI-Antwort: {k} ist kein Wahrheitswert')
        if regel.get('type') == 'string' and not isinstance(d[k], str): raise ValueError(f'KI-Antwort: {k} ist kein Text')
        if 'enum' in regel and d[k] not in regel['enum']: raise ValueError(f'KI-Antwort: {k} nicht aus der Liste')
    return d

def ki_prompt(x, inhalt, hinweis):
    punkte = ['absender_im_dokument: Wer hat das Dokument ausgestellt (Firma/Behörde/Person, kurz)? Leer, wenn nicht erkennbar.',
              f"korrespondent_passt: Ist die Vorbelegung \"{KORR.get(x['correspondent'], 'leer')}\" derselbe Absender? (false, wenn leer oder anderer Absender)",
              'dokumentart: kurze Art, z. B. Rechnung, Kontoauszug, Gehaltsnachweis, Bescheid, Vertrag, Einladung, Arztbrief, Kreditangebot.']
    if KAT:
        punkte.append(f'kategorie: genau eine aus dieser Liste:\n{KAT_TEXT}\n{hinweis}')
    punkte += ['titel_ohne_datum: "<Dokumentart> <Absender> <Thema optional>", OHNE Datum, höchstens 60 Zeichen, deutsch,\n'
               '   Leerzeichen statt Unterstriche, keine Zeitstempel, keine Ziffernketten, keine Kontonummern, keine Dateinamen,\n'
               f'   Absender kurz (z. B. "DKB" statt "Deutsche Kreditbank AG"). Beispiele: {E["titel"]["beispiele"]}.',
               'begruendung: ein kurzer Satz, ohne persönliche Daten.']
    if PERSONEN:
        punkte.append('empfaenger: Wer ist angeschrieben bzw. betroffen (Adressfeld, Kontoinhaber, Patient, versicherte Person, Arbeitnehmer)?\n'
                      f"   Genau einer der Vornamen {', '.join(PERSONEN)}; \"mehrere\", wenn mehrere dieser Personen gemeinsam angeschrieben sind\n"
                      '   (z. B. Gemeinschaftskonto); "unklar", wenn nicht erkennbar. Absender oder Überweisungspartner zählen NICHT.')
    zusatz = (f'\nZusätzliche Anweisungen (gelten, solange sie dem JSON-Schema nicht widersprechen):\n{EIGENE}\n'
              if EIGENE else '')
    return ('Du sortierst ein privates deutsches Dokument in Paperless. Antworte nur mit JSON nach Schema.\n\n'
            + '\n'.join(f'{i}. {p}' for i, p in enumerate(punkte, 1))
            + f'\n{zusatz}\nDokumenttext (gekürzt):\n"""{inhalt[:4000]}"""')

def frage_ki(x, inhalt, hinweis):
    try:   # für das Live-Log der Statusseite: woran gerade gearbeitet wird
        with open(os.path.join(os.path.dirname(LOG), 'aktuell.json'), 'w') as f:
            json.dump({'seit': datetime.now().isoformat(timespec='seconds'), 'id': x.get('id'),
                       'titel': (x.get('title') or '')[:120]}, f, ensure_ascii=False)
    except OSError:
        pass
    return ki_aufruf(ki_prompt(x, inhalt, hinweis), SCHEMA, E['ki']['kontext'], E['ki']['zeitlimit_sekunden'])

MONAT_W = '|'.join(re.escape(w) for w in E['titel']['monatlich_woerter'] if w)
SCHLECHT = re.compile(r'\d{4}[-_.]\d{2}[-_.]\d{2}|_|\d{6,}|\.(pdf|jpe?g)$', re.I)
def baue_titel(ki, x):
    t = re.sub(r'\s+', ' ', (ki.get('titel_ohne_datum') or '')).strip(' -,')
    if not t or len(t) > 70 or SCHLECHT.search(t): return None
    try:
        dt = date.fromisoformat(x['created'][:10])
    except ValueError:
        return t
    monatlich = TYP.get(x['document_type']) in MONATLICH or (MONAT_W and re.search(MONAT_W, t, re.I))
    return f"{t} {dt:%m/%Y}" if monatlich else f"{t} {dt:%d.%m.%Y}"

def norm(s): return re.sub(r'[^a-z0-9äöüß]', '', (s or '').lower())
RECHTSFORM = re.compile(r'\b(gmbh|ag|eg|kg|se|mbh|ug|e\.?v\.?|co|und|&)\b', re.I)
def kuerzel(s):
    return ''.join(w[0] for w in re.findall(r'[A-Za-zÄÖÜäöü]+', RECHTSFORM.sub(' ', s or ''))).lower()
ALIASE = {norm(a['text']): a['korrespondent'] for a in E['korrespondenten']['aliase']
          if norm(a.get('text')) and a.get('korrespondent')}   # erkannter Name (normiert, Teilstring) -> Korrespondent
ALLGEMEIN = {norm(w) for w in E['korrespondenten']['allgemeine_woerter'] if norm(w)}
def namenswoerter(s):
    """Normierte Wörter eines Namens ohne Rechtsform ("E.ON" -> "eon", "SPD-Unterbezirk" -> "spd", "unterbezirk")."""
    return [w for w in (norm(t) for t in re.split(r'[\s,/()\-–]+', RECHTSFORM.sub(' ', s or ''))) if w]

def finde_korr(name, mit_wert=False):
    for teil, ziel in ALIASE.items():
        if teil in norm(name):
            hit = [k for k, v in KORR.items() if v == ziel]
            if hit: return (hit[0], 1.0) if mit_wert else hit[0]
    n = norm(RECHTSFORM.sub(' ', name or ''))
    if len(n) < 3: return (None, 0) if mit_wert else None
    best, wert = None, 0
    for kid, kn in KORR.items():
        m = norm(RECHTSFORM.sub(' ', kn))
        if not m: continue
        if n == m or (len(m) <= 5 and m == kuerzel(name)): return (kid, 1.0) if mit_wert else kid  # z. B. "DKB" = "Deutsche Kreditbank AG"
        kurz, lang = sorted((n, m), key=len)
        r = 0.9 if (len(kurz) >= 6 and kurz in lang and len(kurz) / len(lang) >= 0.6) else difflib.SequenceMatcher(None, n, m).ratio()
        if r > wert: best, wert = kid, r
    # Vorhandener Ein-Wort-Korrespondent ist ein Wort des erkannten Namens
    # ("Vedder" in "Möbelwerkstätten Vedder GmbH", "eon" in "E.ON Energie Deutschland") – nur wenn genau einer passt
    if wert < 0.85:
        w = set(namenswoerter(name))
        treffer = [kid for kid, kn in KORR.items() if len(namenswoerter(kn)) == 1
                   and len(namenswoerter(kn)[0]) >= 3 and namenswoerter(kn)[0] not in ALLGEMEIN and namenswoerter(kn)[0] in w]
        if len(treffer) == 1: best, wert = treffer[0], 0.95
    if mit_wert: return (best, wert)
    return best if wert >= 0.85 else None

# Haushalt als Absender (eigene Schreiben): nie als Korrespondent anlegen oder umstellen
NACHNAMEN = [n.strip() for n in E['personen']['nachnamen'] if n.strip()]
HAUSHALT_NAMEN = {norm(p['vorname']) for p in E['personen']['liste']} | {norm(n) for n in NACHNAMEN}
def ist_haushalt(name):
    return bool(HAUSHALT_NAMEN & set(namenswoerter(name)))

def steht_im_text(name, inhalt):
    """Steht der Name (ein markantes Wort davon) im Kopf des Dokuments?"""
    kopf = norm(inhalt[:4000])
    kopf_w = {norm(t) for t in re.split(r'[\s,/()\-–:;]+', inhalt[:4000])}
    woerter = [w for w in namenswoerter(name) if w not in ALLGEMEIN]
    if any(len(w) >= 4 and w in kopf for w in woerter): return True
    if any(len(w) == 3 and w in kopf_w for w in woerter): return True
    return len(norm(name)) >= 4 and norm(name) in kopf

# Korrespondent anlegen/zuordnen/umstellen (Nutzerfreigaben 2026-12-10, -12, -15).
# 2026-12-15: Posteingang klein halten. Fehlende Korrespondenten werden angelegt, auch wenn ein anderer
# eingetragen ist; bei ähnlichem vorhandenem Namen entscheidet die KI "dieselbe Firma?". Ist ein Korrespondent
# eingetragen und der Absender nicht sicher bestimmbar, bleibt der eingetragene still stehen.
_gleich_cache = {}
def gleiche_firma(a, b):
    k = (a.lower(), b.lower())
    if k not in _gleich_cache:
        prompt = (f'Sind "{a}" und "{b}" dieselbe Firma, Behörde oder Organisation (nur andere Schreibweise, '
                  f'Kurzform oder Rechtsform)? Verschiedene Firmen mit ähnlichem Namen sind NICHT gleich. Antworte nur mit JSON.')
        try:
            _gleich_cache[k] = ki_aufruf(prompt, {'type': 'object', 'properties': {'gleich': {'type': 'boolean'}},
                                                  'required': ['gleich']}, 2048, 120).get('gleich') is True
        except Exception:
            _gleich_cache[k] = None
    return _gleich_cache[k]

def korr_anlegen(name, did):
    if ARG.trocken:
        neu = -len(KORR) - 1; log(f'TROCKEN: würde Korrespondent anlegen: {name}')
    else:
        neu = api('POST', '/api/correspondents/', {'name': name, 'matching_algorithm': 6, 'is_insensitive': True,
                                                  'owner': None})['id']  # ohne Besitzer, für alle sichtbar
        with open(os.path.join(os.path.dirname(PROTOKOLL), 'korrespondenten_angelegt.jsonl'), 'a') as f:
            f.write(json.dumps({'zeit': datetime.now().isoformat(timespec='seconds'), 'id': neu, 'name': name,
                                'dokument': did}, ensure_ascii=False) + '\n')
        log(f'Korrespondent angelegt: {name} (#{neu}, für Dokument #{did})')
    KORR[neu] = name
    return neu

def korr_entscheiden(akt, ki, inhalt):
    """-> (korrespondent_id oder None, Prüfnotiz oder None)"""
    ist = akt['correspondent']
    if ist and (ki.get('korrespondent_passt') is not False or not AKT['korrespondent_umstellen']): return None, None
    name = re.sub(r'\s+', ' ', (ki.get('absender_im_dokument') or '')).strip(' "\'.,;:-')
    still = lambda notiz: (None, None if ist else notiz)     # eingetragener bleibt; nur leeres Feld wird gefragt
    if not name or norm(name) in ALLGEMEIN or all(w in ALLGEMEIN for w in namenswoerter(name)):
        return still('Korrespondent fehlt, Absender im Text nicht erkennbar')
    if ist_haushalt(name):
        return still(f'Korrespondent fehlt: KI meint "{name}" (eigenes Schreiben aus dem Haushalt)')
    if not steht_im_text(name, inhalt):
        return still(f'Korrespondent fehlt: KI meint "{name}", Name aber nicht im Text gefunden')
    if not 3 <= len(name) <= 60 or sum(ch.isdigit() for ch in name) > 3:
        return still(f'Korrespondent fehlt: KI meint "{name}" (Name ungewöhnlich)')
    kid, wert = finde_korr(name, mit_wert=True)
    if kid and kid == ist and wert >= 0.85: return None, None
    if kid and wert >= 0.85: return kid, None
    aehnlich = []
    if kid and wert >= 0.7: aehnlich.append(kid)
    erstes = next((w for w in namenswoerter(name) if len(w) >= 5), None)
    aehnlich += [k for k, kn in KORR.items() if k > 0 and erstes and erstes in namenswoerter(kn) and k not in aehnlich]
    n0 = norm(RECHTSFORM.sub(' ', name))
    for k in aehnlich[:3]:
        k0 = norm(RECHTSFORM.sub(' ', KORR[k]))
        if len(n0) >= 5 and len(n0) == len(k0) and sum(a != b for a, b in zip(n0, k0)) == 1:
            return (None, None) if k == ist else (k, None)       # ein falsch gelesener Buchstabe (Vodder/Vedder)
        if steht_im_text(KORR[k], inhalt):
            return (None, None) if k == ist else (k, None)       # vorhandener Name steht selbst im Text
        g = gleiche_firma(name, KORR[k])
        if g is None: return still(f'Korrespondent fehlt: KI meint "{name}" (Abgleich mit {KORR[k]} fehlgeschlagen)')
        if g: return (None, None) if k == ist else (k, None)
    if not AKT['korrespondent_anlegen']:
        return still(f'Korrespondent fehlt: im Dokument steht "{name}" (Anlegen ist ausgeschaltet)')
    return korr_anlegen(name, akt['id']), None

def meine_notizen(did):
    n = api('GET', f"/api/documents/{did}/notes/")
    n = n['results'] if isinstance(n, dict) else n
    return [x for x in n if (x.get('note') or '').startswith('KI-Sortierer: ')]

def schreibe(x_alt, patch, notiz, art, notizen_ersetzen=False):
    eintrag = {'zeit': datetime.now().isoformat(timespec='seconds'), 'id': x_alt['id'], 'art': art,
               'alt': {'title': x_alt['title'], 'tags': x_alt['tags'], 'custom_fields': x_alt['custom_fields'],
                       'storage_path': x_alt.get('storage_path'), 'correspondent': x_alt.get('correspondent')},
               'neu': patch, 'notiz': notiz}
    if not AKT['notizen']: notiz, notizen_ersetzen = None, False
    alte = meine_notizen(x_alt['id']) if notizen_ersetzen else []
    eintrag['alte_notizen'] = [x['note'] for x in alte]
    if ARG.trocken:
        log(f"TROCKEN #{x_alt['id']}: {json.dumps(patch, ensure_ascii=False)} | Notiz: {notiz}"
            + (f" | {len(alte)} alte Notiz(en) entfernt" if alte else '')); return
    with open(PROTOKOLL, 'a') as f: f.write(json.dumps(eintrag, ensure_ascii=False) + '\n')
    if patch: api('PATCH', f"/api/documents/{x_alt['id']}/", patch)
    for x in alte:   # erledigte bzw. überholte Sortierer-Notizen entfernen (Nutzerwunsch 2026-12-15)
        api('DELETE', f"/api/documents/{x_alt['id']}/notes/?id={x['id']}")
    if notiz:
        api('POST', f"/api/documents/{x_alt['id']}/notes/", {'note': 'KI-Sortierer: ' + notiz})

# Person (Nutzerregel 2026-12-15): Steht genau ein voller Name aus dem Haushalt im Dokument, gehört es dieser Person.
# Mehrere Namen: der Kopf (Anschrift bzw. Kontoinhaber oben, z. B. Kontoauszug mit Namen in den Umsätzen) entscheidet;
# mehrere Namen im Kopf (gemeinsam angeschrieben, Gemeinschaftskonto) -> Haushalt; sonst #prüfen.
_VN = '|'.join(re.escape(p) for p in PERSONEN)
def personen_im(text):
    gef = set()
    if not PERSONEN: return gef
    for nn in NACHNAMEN:
        nn = re.escape(nn)
        for m in re.finditer(rf'((?:\b(?:{_VN})\b\.?\s*(?:,|und|&|u\.|/)?\s*)+){nn}\b', text, re.I):
            gef |= {p for p in PERSONEN if re.search(rf'\b{p}\b', m.group(1), re.I)}
        for m in re.finditer(rf'\b{nn}\s*,\s*((?:\b(?:{_VN})\b\s*(?:,|und|&|u\.|/)?\s*)+)', text, re.I):
            gef |= {p for p in PERSONEN if re.search(rf'\b{p}\b', m.group(1), re.I)}
    return gef

_UW = [w for w in E['kontoauszug']['umsatz_merkwoerter'] if w.strip()]
UMSATZ_START = re.compile('|'.join(re.escape(w) for w in _UW), re.I) if E['kontoauszug']['aktiv'] and _UW else None
BETRAG = re.compile(r'\d,\d{2}\b')
def kontoinhaber(inhalt):
    """Kontoauszug: Namen im Kopf vor den Umsätzen; ohne Namen dort: Namenszeilen ohne Betrag (z. B. N26).
    -> (Menge der Personen, ist_kontoauszug)"""
    m = UMSATZ_START.search(inhalt[:3000]) if UMSATZ_START else None
    if not m: return set(), False
    kopf = personen_im(inhalt[:m.start()])
    if kopf: return kopf, True
    zeilen = set()
    for l in inhalt.splitlines():
        if not BETRAG.search(l): zeilen |= personen_im(l)
    return zeilen, True

def person_pruefen(akt, ki, inhalt, bestand=False):
    """Liefert (neuer Speicherpfad oder None, Prüfhinweis oder None). Haushalt/Gewerbe werden nie angefasst."""
    ist = akt.get('storage_path')
    if ist is not None and ist not in PERSONEN.values(): return None, None
    ist_person = next((p for p, i in PERSONEN.items() if i == ist), None)
    e = ki.get('empfaenger')
    inhaber, auszug = kontoinhaber(inhalt)
    ueberall, im_kopf = personen_im(inhalt), personen_im(inhalt[:1000])
    if auszug and len(inhaber) == 1:
        ziel = PERSONEN[next(iter(inhaber))]
    elif auszug and len(inhaber) >= 2 and HAUSHALT:
        ziel = HAUSHALT                                   # Gemeinschaftskonto
    elif len(ueberall) == 1:
        ziel = PERSONEN[next(iter(ueberall))]
    elif len(ueberall) >= 2 and ist_person in ueberall:
        return None, None                                 # bisherige Person ist eine der genannten: bleibt
    elif len(im_kopf) == 1:
        ziel = PERSONEN[next(iter(im_kopf))]
    elif len(im_kopf) >= 2 and HAUSHALT:
        ziel = HAUSHALT                                   # gemeinsam angeschrieben
    elif len(ueberall) >= 2:
        if e == 'mehrere' and HAUSHALT: ziel = HAUSHALT
        else: return None, f"Person: mehrere Namen im Dokument ({', '.join(sorted(ueberall))}), Empfänger/Kontoinhaber oben nicht eindeutig"
    else:   # kein voller Name: Vorname im Kopf + KI wie bisher
        kopf = inhalt[:2000]
        vk = {p for p in PERSONEN if re.search(r'\b' + p + r'\b', kopf, re.I)}
        if e in PERSONEN and vk == {e}: ziel = PERSONEN[e]
        elif e == 'mehrere' and len(vk) >= 2 and HAUSHALT: ziel = HAUSHALT
        elif ist is not None: return None, None
        else: return None, 'Person/Speicherpfad fehlt: kein Name aus dem Haushalt erkennbar'
    return (None if ziel == ist else ziel), None

def scan_titel(akt):
    t = akt['title'] or ''
    stamm = re.sub(r'\.[A-Za-z0-9]{2,4}$', '', akt.get('original_file_name') or '')
    return bool(SCHLECHT.search(t)) or (stamm and t == stamm)

def fehler_merken(did, grund):
    z = zustand['fehler'].setdefault(str(did), 0) + 1
    zustand['fehler'][str(did)] = z
    log(f'#{did} übersprungen ({grund}), Versuch {z}')

# ---------- 0. Aufräumen: #prüfen entfällt, sobald der Nutzer #unsortiert entfernt hat ----------
T_FERTIG, T_PRUEFEN = tag_id(TAG_FERTIG), tag_id(TAG_PRUEFEN)
for x in docs:
    if T_PRUEFEN in x['tags'] and not INBOX & set(x['tags']):
        akt = api('GET', f"/api/documents/{x['id']}/?fields=id,title,tags,custom_fields")
        if T_PRUEFEN in akt['tags'] and not INBOX & set(akt['tags']):
            schreibe(akt, {'tags': sorted(set(akt['tags']) - {T_PRUEFEN})}, None, 'aufraeumen')
            log(f"#{x['id']}: vom Nutzer bestätigt, #prüfen entfernt")

# ---------- 1. Posteingang ----------
# Nutzerentscheidung 2026-12-09: sichere Dokumente werden fertig abgeschlossen (#unsortiert entfernt),
# nur unsichere bleiben im Posteingang mit #prüfen. Bisher vorbelegte Dokumente ohne #prüfen werden einmal neu bewertet.
# Nutzerwunsch 2026-12-15: alle #prüfen-Dokumente im Posteingang einmal mit den neuen Regeln neu prüfen.
neu_geprueft = set(zustand.setdefault('neupruefung_20261215', []))
offen = [x for x in docs if INBOX & set(x['tags']) and zustand['fehler'].get(str(x['id']), 0) < 3
         and (T_PRUEFEN not in x['tags'] or x['id'] not in neu_geprueft)]
if NUR: offen = [x for x in offen if x['id'] in NUR]
offen.sort(key=lambda x: (T_PRUEFEN in x['tags'], -x['id']))  # neue Dokumente zuerst, dann Neuprüfung
log(f'Lauf gestartet: {len(offen)} offen im Posteingang, Limit {ARG.limit}' + (' [TROCKEN]' if ARG.trocken else ''))

if offen and not ollama_da():
    log('Ollama nicht erreichbar – Lauf beendet, nächster Versuch beim nächsten Termin')
    sys.exit(0)

erledigt = 0
for x in offen[:ARG.limit]:
    if not ollama_da():
        log('Ollama nicht mehr erreichbar – Lauf beendet'); break
    akt = api('GET', f"/api/documents/{x['id']}/?fields=id,title,tags,custom_fields,correspondent,document_type,created,content,storage_path,original_file_name")
    neupruefung = T_PRUEFEN in x['tags']
    if not INBOX & set(akt['tags']) or (T_PRUEFEN in akt['tags']) != neupruefung:
        continue  # inzwischen vom Nutzer bearbeitet
    inhalt = akt.get('content') or ''
    c = regel.get((akt['correspondent'], akt['document_type']))
    rv, hinweis = None, ''
    if c:
        top, n = c.most_common(1)[0]; basis = sum(c.values())
        rv = (top, n / basis, basis)
        hinweis = f'Hinweis: Frühere Dokumente mit gleichem Absender und Typ waren meist "{KAT.get(top)}" ({n} von {basis}). Nimm das nur, wenn der Inhalt dazu passt.'
    regel_sicher = bool(rv and rv[1] >= 0.9 and rv[2] >= 3)
    pruefen, ki = [], {}
    if inhalt.strip():
        try:
            ki = frage_ki(akt, inhalt, hinweis)
        except Exception as e:
            fehler_merken(x['id'], type(e).__name__); continue
    else:
        pruefen.append('kein Text im Dokument (OCR leer)')
    # 2026-12-15: vorhandene Kategorie bleibt; leere: sichere Regel, sonst KI (nur bei klarem Widerspruch zur Historie prüfen)
    if not KAT:
        kat_id = None                                     # Kategorie ausgeschaltet
    elif kat_von(akt):
        kat_id = kat_von(akt)
    elif regel_sicher:
        kat_id = rv[0]
    else:
        kat_id = KAT_ID.get(ki.get('kategorie'))
        if kat_id and rv and rv[0] != kat_id and rv[1] >= 0.6 and rv[2] >= 2:
            pruefen.append(f"Kategorie: KI wählt {ki['kategorie']}, bisher meist {KAT.get(rv[0])}")
    if ki and KAT and not kat_id: pruefen.append('Kategorie: keine Zuordnung möglich')
    if not akt['document_type']: pruefen.append('Dokumenttyp fehlt')
    titel = baue_titel(ki, akt) if ki and AKT['titel'] and (not neupruefung or scan_titel(akt)) else None
    if ki and AKT['titel'] and not titel and scan_titel(akt): pruefen.append('Titel nicht gesetzt (KI-Vorschlag unbrauchbar)')
    neu_korr, kn = korr_entscheiden(akt, ki, inhalt) if ki else (None, None if akt['correspondent'] else 'Korrespondent fehlt')
    if kn: pruefen.append(kn)
    neu_pfad, pn = person_pruefen(akt, ki, inhalt) if ki and PERSONEN else (None, None)
    if pn: pruefen.append(pn)

    if pruefen:
        neue_tags = set(akt['tags']) | {T_FERTIG, T_PRUEFEN}
    else:
        neue_tags = (set(akt['tags']) - INBOX - {T_PRUEFEN}) | {T_FERTIG}  # sicher: fertig, raus aus dem Posteingang
    patch = {'tags': sorted(neue_tags)}
    if titel: patch['title'] = titel
    if neu_pfad: patch['storage_path'] = neu_pfad
    if neu_korr and neu_korr > 0: patch['correspondent'] = neu_korr
    if kat_id:
        cfs = [f for f in akt['custom_fields'] if f['field'] != KAT_FELD] + [{'field': KAT_FELD, 'value': kat_id}]
        patch['custom_fields'] = cfs
    try:
        schreibe(akt, patch, '; '.join(pruefen) or None, 'neupruefung' if neupruefung else 'posteingang',
                 notizen_ersetzen=neupruefung)
    except urllib.error.HTTPError as e:
        fehler_merken(x['id'], f'HTTP {e.code}'); continue
    erledigt += 1
    if neupruefung:
        zustand['neupruefung_20261215'].append(x['id']); speichere_zustand()
    zustand.setdefault('person_ok', []).append(x['id'])
    log(f"#{x['id']}: {KAT.get(kat_id)} | {titel or '(Titel unverändert)'}"
        + (f" | Person -> {PFAD[neu_pfad]}" if neu_pfad else '')
        + (f" | Korrespondent -> {KORR[neu_korr]}" if neu_korr else '')
        + (f" | PRÜFEN: {'; '.join(pruefen)}" if pruefen else ' | sicher, abgeschlossen')
        + (' [Neuprüfung]' if neupruefung else ''))
speichere_zustand()

# (1b. Korrespondent-Nachholen: ersetzt durch die Neuprüfung der #prüfen-Dokumente in Phase 1, 2026-12-15)

# ---------- 2. Sortierte Dokumente prüfen (nur wenn Posteingang erledigt) ----------
rest = len(offen) - erledigt
# Variante B (Nutzerentscheidung 2026-12-09):
#   still:  Scan-/Dateinamen-Titel umbenennen; leere Kategorie füllen, wenn die Regel eindeutig ist
#   prüfen: abweichende Kategorie, falscher Korrespondent, leere Kategorie ohne eindeutige Regel
#           -> #unsortiert + #prüfen + #ki-zugeordnet + Notiz (vorhandene Kategorie bleibt stehen)

if (rest <= 0 or ARG.bestand_jetzt) and ARG.pruefen > 0 and ollama_da():
    geprueft = set(zustand['geprueft'])
    person_ok = set(zustand.get('person_ok', []))
    kandidaten = [x for x in docs if not INBOX & set(x['tags']) and x['id'] not in geprueft
                  and T_PRUEFEN not in x['tags'] and (T_FERTIG not in x['tags'] or x['id'] not in person_ok)]
    if NUR: kandidaten = [x for x in kandidaten if x['id'] in NUR]
    kandidaten.sort(key=lambda x: -x['id'])
    log(f'Bestandsprüfung: {len(kandidaten)} offen, Limit {ARG.pruefen}')
    still = zurueck = 0
    for x in kandidaten[:ARG.pruefen]:
        if not ollama_da():
            log('Ollama nicht mehr erreichbar – Bestandsprüfung beendet'); break
        akt = api('GET', f"/api/documents/{x['id']}/?fields=id,title,tags,custom_fields,correspondent,document_type,created,content,original_file_name,storage_path")
        if INBOX & set(akt['tags']):
            continue
        inhalt = akt.get('content') or ''
        if not inhalt.strip():
            zustand['geprueft'].append(x['id']); speichere_zustand(); continue
        c = regel.get((akt['correspondent'], akt['document_type']))
        rv = None
        if c:
            top, n = c.most_common(1)[0]; rv = (top, n / sum(c.values()), sum(c.values()))
        try:
            ki = frage_ki(akt, inhalt, '')
        except Exception as e:
            log(f"Prüfung #{x['id']} fehlgeschlagen ({type(e).__name__})"); continue
        patch, befunde = {}, []
        ist = kat_von(akt)
        ki_kat = KAT_ID.get(ki.get('kategorie'))
        if not KAT:
            pass
        elif ist:
            if ki_kat and ki_kat != ist:
                befunde.append(f"Kategorie ist {KAT.get(ist)}, KI meint {ki['kategorie']}")
        else:
            regel_sicher = bool(rv and rv[1] >= 0.9 and rv[2] >= 3)
            neu = rv[0] if regel_sicher else ki_kat
            if neu:
                patch['custom_fields'] = [f for f in akt['custom_fields'] if f['field'] != KAT_FELD] + [{'field': KAT_FELD, 'value': neu}]
                if not regel_sicher:
                    befunde.append(f"Kategorie war leer, KI hat {KAT.get(neu)} gesetzt")
        if AKT['titel'] and scan_titel(akt):
            titel = baue_titel(ki, akt)
            if titel: patch['title'] = titel
        neu_korr, kn = korr_entscheiden(akt, ki, inhalt)
        if neu_korr and neu_korr > 0: patch['correspondent'] = neu_korr
        if kn: befunde.append(kn)
        neu_pfad, pn = person_pruefen(akt, ki, inhalt, bestand=True) if PERSONEN else (None, None)
        if neu_pfad: patch['storage_path'] = neu_pfad
        if pn: befunde.append(pn)
        if befunde:
            patch['tags'] = sorted(set(akt['tags']) | {T_PRUEFEN, T_FERTIG, min(INBOX)})
        if patch:
            notiz = ('Prüfung sortiertes Dokument: ' + '; '.join(befunde)) if befunde else None
            try:
                schreibe(akt, patch, notiz, 'pruefung' if befunde else 'bestand-still')
            except urllib.error.HTTPError as e:
                log(f"Prüfung #{x['id']}: HTTP {e.code}"); continue
            if befunde: zurueck += 1
            else: still += 1
            log(f"Bestand #{x['id']}: " + (f"Titel -> {patch['title']}" if 'title' in patch else 'Titel bleibt')
                + (' | Kategorie gefüllt' if 'custom_fields' in patch else '')
                + (f" | Person -> {PFAD[neu_pfad]}" if neu_pfad else '')
                + (f" | Korrespondent -> {KORR[neu_korr]}" if neu_korr else '')
                + (f" | ZURÜCK IN POSTEINGANG: {'; '.join(befunde)}" if befunde else ''))
        zustand['geprueft'].append(x['id']); speichere_zustand()
    log(f'Bestandsprüfung: {still} still korrigiert, {zurueck} zurück in den Posteingang')

log(f'Lauf beendet: {erledigt} Posteingangs-Dokumente bearbeitet, {max(rest, 0)} noch offen')
