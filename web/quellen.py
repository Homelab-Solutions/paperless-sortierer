"""Lesende Abfragen an Paperless (Auswahllisten) und Ollama (Modelle). Kurzer Zwischenspeicher."""
import json, os, time, urllib.request

_cache = {}


def _hole(url, kopf=None, zeit=10):
    with urllib.request.urlopen(urllib.request.Request(url, headers=kopf or {}), timeout=zeit) as r:
        return json.load(r)


def paperless_kopf():
    return {'Authorization': 'Token ' + os.environ.get('PAPERLESS_TOKEN', ''), 'Accept': 'application/json'}


def _alle(pfad):
    basis = os.environ.get('PAPERLESS_URL', '').rstrip('/')
    url, erg = f'{basis}/api/{pfad}/?page_size=100', []
    while url:
        d = _hole(url, paperless_kopf())
        erg += d['results']
        url = d.get('next')
        if url and not url.startswith(basis): url = None      # nur derselbe Server
    return erg


def paperless_listen(neu=False):
    """{tags, speicherpfade, felder (nur Auswahl), typen, korrespondenten} oder {'fehler': ...}."""
    if not neu and 'paperless' in _cache and _cache['paperless'][0] > time.time() - 60:
        return _cache['paperless'][1]
    if not os.environ.get('PAPERLESS_URL') or not os.environ.get('PAPERLESS_TOKEN'):
        return {'fehler': 'noch keine Verbindung eingerichtet'}
    try:
        felder = _alle('custom_fields')
        erg = {'tags': sorted(((t['id'], t['name']) for t in _alle('tags')), key=lambda x: x[1].lower()),
               'speicherpfade': sorted(((p['id'], p['name']) for p in _alle('storage_paths')), key=lambda x: x[1].lower()),
               'felder': [(f['id'], f['name'], [o['label'] for o in (f.get('extra_data') or {}).get('select_options') or []])
                          for f in felder if f.get('data_type') == 'select'],
               'typen': sorted((t['name'] for t in _alle('document_types')), key=str.lower),
               'korrespondenten': sorted((k['name'] for k in _alle('correspondents')), key=str.lower)}
    except Exception as e:
        erg = {'fehler': f'{type(e).__name__}: {str(e)[:200]}'}
    _cache['paperless'] = (time.time(), erg)
    return erg


def paperless_test():
    basis = os.environ.get('PAPERLESS_URL', '').rstrip('/')
    if not basis or not os.environ.get('PAPERLESS_TOKEN'):
        return False, 'Adresse oder Token fehlt (Einstellungen → Paperless-Verbindung)'
    try:
        d = _hole(f'{basis}/api/documents/?page_size=1&fields=id', paperless_kopf())
        return True, f"verbunden, {d.get('count', '?')} Dokumente sichtbar"
    except Exception as e:
        return False, f'{type(e).__name__}: {str(e)[:200]}'


def ollama_modelle(url, schluessel=''):
    try:
        d = _hole(url.rstrip('/') + '/api/tags', {'Authorization': 'Bearer ' + schluessel} if schluessel else None, zeit=8)
        return sorted(m['name'] for m in d.get('models', [])), None
    except Exception as e:
        return [], f'{type(e).__name__}: {str(e)[:200]}'
