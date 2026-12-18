"""Seite „Einstellungen“ des Sortierers: Formular aus data/einstellungen.json mit Auswahllisten aus Paperless."""
import copy
from html import escape as e
from .ansicht import rahmen, feld, haken, auswahl, csrf, meldung
import einstellungen as _E


def _zahl(text, standard):
    try:
        return int(str(text).strip())
    except (TypeError, ValueError):
        return standard


def _liste(text):
    return [t.strip() for t in str(text or '').replace('\n', ',').split(',') if t.strip()]


def seite(nutzer, csrf_token, E, L, modelle, m=None, tests=None, schluessel_da=False, paperless=None):
    c = csrf(csrf_token)
    fehler_l = L.get('fehler')
    pfade = L.get('speicherpfade', [])
    teile = [meldung(m)]
    if fehler_l:
        teile.append(meldung(('warn', f'Paperless-Listen nicht abrufbar ({fehler_l}). IDs können trotzdem eingegeben werden.')))
    if tests:
        teile.append(''.join(f'<div class="meldung {"ok" if ok else "fehler"}" role="status">{e(n)}: {e(t)}</div>' for n, ok, t in tests))
    teile.append(_paperless(c, paperless or {'url': '', 'herkunft': 'fehlt', 'benutzer': ''}))
    ki = E['ki']
    if modelle[0]:
        opts = [(x, x + (' (Cloud)' if _E.ist_cloud_modell(x) else '')) for x in modelle[0]] + \
               ([] if ki['modell'] in modelle[0] else [(ki['modell'], ki['modell'] + ' (nicht vorhanden)')])
        modell = auswahl('Modell', 'ki_modell', opts, ki['modell'], 'Empfohlen: ein Modell mit gutem Deutsch, z. B. qwen3:14b.')
    else:
        modell = feld('Modell', 'ki_modell', ki['modell'], 'text', f'Modellliste nicht abrufbar: {modelle[1] or "keine Modelle"}', required=True)
    teile.append(f'''<form method="post" action="/einstellungen">{c}
<fieldset><legend>KI (Ollama)</legend>
{auswahl('Anbieter', 'ki_anbieter', [('ollama', 'Eigener Ollama-Server (empfohlen)'), ('ollama_cloud', 'Ollama Cloud direkt (ollama.com, API-Schlüssel)')], ki['anbieter'],
  'Nach einem Wechsel speichern – danach erscheint die passende Modellliste.')}
{feld('Adresse des eigenen Ollama-Servers', 'ki_url', ki['url'], 'url', 'Nur für „Eigener Ollama-Server“, z. B. http://192.168.1.20:11434')}
{feld('API-Schlüssel für Ollama Cloud', 'ki_schluessel', '', 'password',
  'hinterlegt – zum Ändern neu eingeben' if schluessel_da else 'Nur für „Ollama Cloud direkt“. Erstellen unter ollama.com → Settings → API keys.', autocomplete='off')}
{haken('Hinterlegten API-Schlüssel löschen', 'ki_schluessel_loeschen', False) if schluessel_da else ''}
{modell}
<div class="raster2">{feld('Kontextlänge (Token)', 'ki_kontext', ki['kontext'], 'number', min=2048, max=131072)}
{feld('Zeitlimit je Dokument (Sekunden)', 'ki_zeitlimit', ki['zeitlimit_sekunden'], 'number', min=30, max=1800)}</div>
<div class="meldung {'warn' if _E.ki_extern(ki) else 'ok'}"><b>Datenschutz:</b> {'Mit der aktuellen Einstellung gehen die Texte deiner Dokumente an einen Rechner außerhalb deines Netzes.' if _E.ki_extern(ki) else 'Die Dokumenttexte bleiben in deinem Netz.'}
Bei Ollama Cloud (Anbieter „Ollama Cloud direkt“ oder Modelle mit „-cloud“/„:cloud“ auf dem eigenen Server) und bei einer
Server-Adresse außerhalb des eigenen Netzes verlassen die Texte deiner Dokumente – oft Kontoauszüge, Gehalts-, Steuer- und
Gesundheitsunterlagen – dein Netz. Ollama gibt an, Eingaben nicht zu speichern; überprüfen kannst du das nicht. Für
vertrauliche Unterlagen einen eigenen Ollama-Rechner verwenden.</div>
{haken('Ich bin einverstanden, dass Dokumenttexte an einen KI-Dienst außerhalb meines Netzes gehen', 'ki_cloud_erlaubt', ki.get('cloud_erlaubt', False),
  'Ohne dieses Häkchen lässt sich eine Cloud- oder externe Einstellung nicht speichern, und der Sortierer arbeitet nicht damit.')}
{feld('Eigene Anweisungen an die KI', 'ki_eigene', ki['eigene_anweisungen'], 'textarea',
  'Freitext, wird an jede Anfrage angehängt, z. B. „Rechnungen von Amazon immer Kategorie Belege“. Leer lassen, wenn nicht gebraucht.', maxlength=4000)}
</fieldset>
<fieldset><legend>Zeitplan</legend><div class="raster2">
{feld('Alle … Minuten', 'zp_intervall', E['zeitplan']['intervall_minuten'], 'number', min=5, max=1440)}
{feld('Posteingang: Dokumente je Lauf', 'zp_posteingang', E['zeitplan']['limit_posteingang'], 'number', min=0, max=5000)}
{feld('Bestand prüfen: Dokumente je Lauf', 'zp_bestand', E['zeitplan']['limit_bestand'], 'number',
  '0 = aus. Läuft nur, wenn der Posteingang leer ist; prüft bereits sortierte Dokumente.', min=0, max=5000)}</div>
</fieldset>
<fieldset><legend>Tags</legend>
<p class="hilfe">Der Posteingang ist der Tag, der in Paperless als „Posteingangs-Tag“ markiert ist. Fehlende Tags legt der Sortierer an.</p>
<datalist id="tagliste">{''.join(f'<option value="{e(n)}">' for _, n in L.get('tags', []))}</datalist>
<div class="raster2">{feld('Tag für bearbeitete Dokumente', 'tag_fertig', E['tags']['fertig'], 'text', list='tagliste', required=True)}
{feld('Tag „bitte prüfen“', 'tag_pruefen', E['tags']['pruefen'], 'text', 'Unsichere Dokumente bleiben im Posteingang und bekommen diesen Tag und eine Notiz.', list='tagliste', required=True)}</div>
</fieldset>
<fieldset><legend>Was der Sortierer ändern darf</legend>
<p class="hilfe">Nie: Dokumente löschen, den Dokumenttyp oder den Besitzer ändern.</p>
{haken('Titel setzen (nur Scan-/Dateinamen-Titel werden später nochmals ersetzt)', 'akt_titel', E['aktionen']['titel'])}
{haken('Kategorie setzen (benutzerdefiniertes Auswahlfeld)', 'akt_kategorie', E['aktionen']['kategorie'])}
{haken('Person zuordnen (Speicherpfad je Person)', 'akt_person', E['aktionen']['person'])}
{haken('Fehlende Korrespondenten anlegen', 'akt_korr_anlegen', E['aktionen']['korrespondent_anlegen'], 'Braucht in Paperless das Recht „Korrespondent hinzufügen“.')}
{haken('Falschen Korrespondenten ersetzen (wenn der Absender eindeutig im Dokument steht)', 'akt_korr_umstellen', E['aktionen']['korrespondent_umstellen'])}
{haken('Notizen schreiben und erledigte Sortierer-Notizen entfernen', 'akt_notizen', E['aktionen']['notizen'])}
</fieldset>
{_kategorie(E, L)}
{_personen(E, pfade)}
<fieldset><legend>Kontoauszüge</legend>
{haken('Bei Kontoauszügen zählt der Kontoinhaber im Kopf, nicht Namen in den Umsätzen', 'ka_aktiv', E['kontoauszug']['aktiv'])}
{feld('Merkwörter für den Beginn der Umsätze', 'ka_woerter', ', '.join(E['kontoauszug']['umsatz_merkwoerter']), 'text', 'Komma-getrennt.')}
</fieldset>
<fieldset><legend>Titel</legend>
{feld('Beispiele für die KI', 'titel_beispiele', E['titel']['beispiele'], 'textarea', 'Zeigt der KI, wie Titel aussehen sollen.')}
<p><b>Dokumenttypen mit Monatstitel</b> <small>(MM/JJJJ statt Tagesdatum)</small></p><div class="spalten">{''.join(haken(t, 'titel_typen', t in E['titel']['monatlich_dokumenttypen']).replace('value="1"', f'value="{e(t)}"') for t in sorted(set(L.get('typen', [])) | set(E['titel']['monatlich_dokumenttypen']), key=str.lower))}</div>
{feld('Wörter im Titel, die ebenfalls einen Monatstitel bewirken', 'titel_woerter', ', '.join(E['titel']['monatlich_woerter']), 'text', 'Komma-getrennt.')}
</fieldset>
{_korrespondenten(E, L)}
<div class="aktionen"><button>Speichern</button><small>Änderungen gelten ab dem nächsten Lauf.</small></div></form>
<form method="post" action="/einstellungen/test">{c}<div class="aktionen"><button class="zweit">Verbindungen testen (Paperless und KI)</button></div></form>''')
    return rahmen('Einstellungen', ''.join(teile), nutzer, csrf_token, '/einstellungen')



def _paperless(c, p):
    stand = {'einstellungen': 'Token hinterlegt' + (f' (Benutzer „{p["benutzer"]}“)' if p.get('benutzer') else ''),
             'env': 'Token kommt aus PAPERLESS_TOKEN (Container-Variable)', 'fehlt': 'noch kein Token'}[p['herkunft']]
    return f"""<fieldset><legend>Paperless-Verbindung</legend>
<p class="hilfe">Stand: {e(stand)}. Einfachster Weg: unten „Benutzer automatisch anlegen“. Die Admin-Daten werden nur dafür benutzt und nicht gespeichert.</p>
<form method="post" action="/einstellungen/paperless">{c}
{feld('Adresse von Paperless', 'pl_url', p['url'], 'url', 'z. B. http://192.168.1.10:8000', id='f-pl_url')}
{feld('API-Token (von Hand)', 'pl_token', '', 'password', 'hinterlegt – zum Ändern neu eingeben' if p['herkunft'] != 'fehlt' else 'Nur nötig, wenn du den Benutzer selbst angelegt hast (Paperless → Mein Profil).', autocomplete='off')}
{haken('Hinterlegtes Token löschen', 'pl_token_loeschen', False) if p['herkunft'] == 'einstellungen' else ''}
<div class="aktionen"><button class="zweit">Verbindung speichern und testen</button></div></form>
<details{' open' if p['herkunft'] == 'fehlt' else ''}><summary>Benutzer für den Sortierer in Paperless automatisch anlegen</summary>
<form method="post" action="/einstellungen/paperless-benutzer">{c}
<p class="hilfe">Legt einen eigenen Paperless-Benutzer (kein Admin) mit genau den Rechten an, die der Sortierer braucht: Dokumente ansehen und ändern;
Tags und Korrespondenten ansehen und anlegen; Dokumenttypen, Speicherpfade und benutzerdefinierte Felder ansehen; Notizen ansehen, anlegen und löschen.
Er bekommt ein Zufallspasswort, das niemand kennen muss; gespeichert wird nur sein Token (verschlüsselt).</p>
{feld('Adresse von Paperless', 'pl_url', p['url'], 'url', id='f-pl_url2', required=True)}
{feld('Paperless-Admin: Benutzername', 'pl_admin', '', 'text', autocomplete='off')}
{feld('Paperless-Admin: Passwort', 'pl_admin_passwort', '', 'password', autocomplete='off')}
{feld('Name des Sortierer-Benutzers', 'pl_name', p.get('benutzer') or 'sortierer', 'text', 'Buchstaben, Ziffern und . @ + - _')}
{haken('Vorhandenen Benutzer dieses Namens übernehmen', 'pl_uebernehmen', False, 'Setzt bei einem schon vorhandenen Benutzer ein neues Zufallspasswort und genau die Mindestrechte (weitere Rechte werden entfernt, Admin-Status aus). Superuser werden nie übernommen.')}
<div class="aktionen"><button>Benutzer anlegen und verbinden</button></div></form></details>
</fieldset>"""


def _kategorie(E, L):
    felder = L.get('felder', [])
    k = E['kategorie']
    wahl = auswahl('Benutzerdefiniertes Feld für die Kategorie', 'kat_feld', [(i, n) for i, n, _ in felder]
                   or ([(k['feld_id'], f"Feld {k['feld_id']}")] if k['feld_id'] else []), k['feld_id'], leer='– keine Kategorie –',
                   hilfe='Nur Felder vom Typ „Auswahl“. Die KI wählt genau einen der Werte.')
    labels = next((o for i, _, o in felder if i == k['feld_id']), list(k['hinweise']))
    hinweise = ''.join(feld(f'Erklärung für „{lab}“', 'kat_hinweis', k['hinweise'].get(lab, ''), 'text', id=f'f-kh-{n}')
                       + f'<input type="hidden" name="kat_label" value="{e(lab)}">' for n, lab in enumerate(labels))
    if labels:
        hinweise = f'<h3>Erklärungen für die KI</h3><p class="hilfe">Optional. Die KI sieht außerdem typische Dokumenttypen und Absender jeder Kategorie aus deinen bisherigen Dokumenten.</p>{hinweise}'
    return f'<fieldset><legend>Kategorie</legend>{wahl}{hinweise}</fieldset>'


def _personen(E, pfade):
    P = E['personen']
    popts = [(i, n) for i, n in pfade] or [(p['speicherpfad_id'], f"Pfad {p['speicherpfad_id']}") for p in P['liste']]
    def pfad_select(name, wert, leer):
        o = f'<option value="">{e(leer)}</option>' + ''.join(
            f'<option value="{i}"{" selected" if i == wert else ""}>{e(n)}</option>' for i, n in popts)
        return f'<select name="{name}" aria-label="Speicherpfad">{o}</select>'
    zeilen = ''.join(f'<tr><td><input type="text" name="p_vorname" value="{e(p["vorname"])}" aria-label="Vorname"></td>'
                     f'<td>{pfad_select("p_pfad", p["speicherpfad_id"], "– Speicherpfad –")}</td></tr>'
                     for p in P['liste'] + [{'vorname': '', 'speicherpfad_id': None}])
    return f'''<fieldset><legend>Personen</legend>
<p class="hilfe">Jede Person bekommt einen eigenen Speicherpfad. Steht der volle Name (Vorname + Nachname) im Dokument, gehört es dieser
Person. Speicherpfade, die hier nicht vorkommen (z. B. „Gewerbe“), verschiebt der Sortierer nie. Zum Entfernen den Vornamen leeren.</p>
<table class="zeilen-tabelle"><thead><tr><th>Vorname</th><th>Speicherpfad</th></tr></thead><tbody id="personen">{zeilen}</tbody></table>
<button type="button" class="zweit" data-zeile-plus="personen">Weitere Person</button>
{feld('Nachname(n) des Haushalts', 'p_nachnamen', ', '.join(P['nachnamen']), 'text', 'Komma-getrennt. Eigene Schreiben gelten nie als Korrespondent.')}
<label for="f-p_gemeinsam">Speicherpfad für gemeinsame Unterlagen</label>{pfad_select("p_gemeinsam", P["gemeinsam_speicherpfad_id"], "– keiner –").replace('<select ', '<select id="f-p_gemeinsam" ')}
<p class="hilfe">Für Gemeinschaftskonten oder Schreiben an mehrere Personen. Ohne Eintrag kommen solche Dokumente zur Prüfung.</p>
</fieldset>'''


def _korrespondenten(E, L):
    K = E['korrespondenten']
    dl = f'<datalist id="korrliste">{"".join(f"<option value=\"{e(n)}\">" for n in L.get("korrespondenten", []))}</datalist>'
    zeilen = ''.join(f'<tr><td><input type="text" name="al_text" value="{e(a["text"])}" aria-label="Text im Dokument"></td>'
                     f'<td><input type="text" name="al_korr" value="{e(a["korrespondent"])}" list="korrliste" aria-label="Korrespondent"></td></tr>'
                     for a in K['aliase'] + [{'text': '', 'korrespondent': ''}])
    return f'''<fieldset><legend>Korrespondenten</legend>{dl}
<p class="hilfe">Kurznamen: steht der linke Text im erkannten Absender, wird der rechte Korrespondent genommen.</p>
<table class="zeilen-tabelle"><thead><tr><th>Text im Absender</th><th>Korrespondent</th></tr></thead><tbody id="aliase">{zeilen}</tbody></table>
<button type="button" class="zweit" data-zeile-plus="aliase">Weiterer Kurzname</button>
{feld('Allgemeine Wörter (nie ein Absender)', 'korr_allgemein', ', '.join(K['allgemeine_woerter']), 'textarea', 'Komma-getrennt, z. B. bank, praxis, kundenservice.')}
</fieldset>'''


def aus_formular(E, f):
    """f: parse_qs-Ergebnis (Listen). -> neues Einstellungs-Objekt."""
    g = lambda k, s='': (f.get(k) or [s])[0]
    n = copy.deepcopy(E)
    n['ki'].update(anbieter=g('ki_anbieter', 'ollama'), cloud_erlaubt=g('ki_cloud_erlaubt') == '1',
                   url=g('ki_url').strip().rstrip('/'), modell=g('ki_modell').strip(),
                   kontext=_zahl(g('ki_kontext'), 8192), zeitlimit_sekunden=_zahl(g('ki_zeitlimit'), 300),
                   eigene_anweisungen=g('ki_eigene').strip()[:4000])
    n['zeitplan'].update(intervall_minuten=_zahl(g('zp_intervall'), 30), limit_posteingang=_zahl(g('zp_posteingang'), 120),
                         limit_bestand=_zahl(g('zp_bestand'), 0))
    n['tags'].update(fertig=g('tag_fertig').strip(), pruefen=g('tag_pruefen').strip())
    for schluessel, name in (('titel', 'akt_titel'), ('kategorie', 'akt_kategorie'), ('person', 'akt_person'),
                             ('korrespondent_anlegen', 'akt_korr_anlegen'), ('korrespondent_umstellen', 'akt_korr_umstellen'),
                             ('notizen', 'akt_notizen')):
        n['aktionen'][schluessel] = g(name) == '1'
    feld_id = _zahl(g('kat_feld'), None)
    hinweise = {lab: t.strip() for lab, t in zip(f.get('kat_label', []), f.get('kat_hinweis', [])) if t.strip()}
    n['kategorie'] = {'feld_id': feld_id, 'hinweise': hinweise if feld_id == E['kategorie']['feld_id'] else {}}
    personen = [{'vorname': v.strip(), 'speicherpfad_id': _zahl(p, None)}
                for v, p in zip(f.get('p_vorname', []), f.get('p_pfad', [])) if v.strip()]
    n['personen'] = {'liste': personen, 'nachnamen': _liste(g('p_nachnamen')),
                     'gemeinsam_speicherpfad_id': _zahl(g('p_gemeinsam'), None)}
    n['kontoauszug'] = {'aktiv': g('ka_aktiv') == '1', 'umsatz_merkwoerter': _liste(g('ka_woerter'))}
    typen_alt = E['titel']['monatlich_dokumenttypen']
    typen = [t for t in typen_alt if t in f.get('titel_typen', [])] + [t for t in f.get('titel_typen', []) if t not in typen_alt]
    n['titel'] = {'beispiele': g('titel_beispiele').strip(), 'monatlich_dokumenttypen': typen,
                  'monatlich_woerter': _liste(g('titel_woerter'))}
    n['korrespondenten'] = {'aliase': [{'text': t.strip(), 'korrespondent': k.strip()} for t, k in
                                       zip(f.get('al_text', []), f.get('al_korr', [])) if t.strip() and k.strip()],
                            'allgemeine_woerter': _liste(g('korr_allgemein'))}
    return n
