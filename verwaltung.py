#!/usr/bin/env python3
"""Notfall-Verwaltung über die Konsole (nur mit Zugriff auf den Server/Container).

  docker exec -it paperless-sortierer_app python -I verwaltung.py <befehl> [...]

Befehle:
  liste                       Konten anzeigen
  passwort <konto>            neues Zufallspasswort setzen (wird einmal angezeigt), alle Sitzungen beenden
  admin-anlegen <e-mail>      neues Admin-Konto mit Zufallspasswort
  2fa-aus <konto>             Zwei-Faktor-Anmeldung des Kontos zurücksetzen
  entsperren <konto>          Sperre und vorläufige Sperre aufheben, Rolle bleibt
  einmal <konto>              Einmalpasswort (24 h) für die Anmeldung ausgeben
  anmeldung-normal            Anmeldeart auf „E-Mail und Passwort“ und Whitelist auf „keine“ zurücksetzen
  sicherung                   Sicherung jetzt anlegen (data/sicherungen/, automatisch zusätzlich einmal täglich)
  sicherungen                 vorhandene Sicherungen anzeigen
  wiederherstellen <datei>    Sicherung zurückspielen (Name aus „sicherungen“ oder Pfad); danach Container neu starten
"""
import os, secrets, sys, time
HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HIER)
from web import speicher, schutz, sicherung

DATEN = os.environ.get('DATEN_DIR', os.path.join(HIER, 'data'))
speicher.oeffne(os.path.join(DATEN, 'konten.db'))
schutz.lade_schluessel(os.environ.get('SCHLUESSEL', ''), os.path.join(DATEN, '.schluessel'))


def konto(name):
    b = speicher.eins('SELECT * FROM benutzer WHERE email=?', name)
    if not b: sys.exit(f'Konto „{name}“ nicht gefunden (Befehl „liste“ zeigt alle).')
    return b


def zufall():
    return secrets.token_urlsafe(12)


def main(a):
    if not a or a[0] in ('hilfe', '-h', '--help'):
        print(__doc__); return
    befehl, rest = a[0], a[1:]
    if befehl == 'liste':
        for b in speicher.sql('SELECT * FROM benutzer ORDER BY email'):
            st = 'aktiv' if b['aktiv'] and b['bestaetigt'] and not b['vorlaeufig_gesperrt'] else 'gesperrt/unbestätigt'
            print(f"{b['email']:40} {b['rolle']:7} {st:20} 2FA: {'ja' if b['totp_aktiv'] else 'nein'}")
        return
    if befehl == 'sicherung':
        print('Sicherung angelegt:', sicherung.erstellen(DATEN)); return
    if befehl == 'sicherungen':
        namen = sicherung.liste(DATEN)
        for n in namen: print(n, f"{os.path.getsize(os.path.join(DATEN, sicherung.ORDNER, n)) // 1024} KB")
        if not namen: print('Keine Sicherungen vorhanden.')
        return
    if befehl == 'wiederherstellen':
        if not rest: sys.exit('Datei fehlt („sicherungen“ zeigt die vorhandenen).')
        datei = rest[0] if os.sep in rest[0] else os.path.join(DATEN, sicherung.ORDNER, rest[0])
        if not os.path.isfile(datei): sys.exit(f'Datei „{rest[0]}“ nicht gefunden.')
        try: vorher = sicherung.wiederherstellen(DATEN, datei)
        except (ValueError, OSError) as ex: sys.exit(f'Nicht zurückgespielt: {ex}')
        print(f'Zurückgespielt. Bisheriger Stand: {vorher}\nJetzt den Container neu starten (docker restart paperless-sortierer_app).'); return
    if befehl == 'anmeldung-normal':
        speicher.setze_option('anmeldemodus', 'normal'); speicher.setze_option('whitelist_wirkung', 'aus')
        speicher.protokolliere('Anmeldeart über die Konsole zurückgesetzt'); print('Anmeldeart: E-Mail und Passwort; Whitelist: keine.'); return
    if not rest: sys.exit('Konto fehlt. „hilfe“ zeigt die Befehle.')
    if befehl == 'admin-anlegen':
        if speicher.eins('SELECT id FROM benutzer WHERE email=?', rest[0]): sys.exit('Konto gibt es schon.')
        pw = zufall()
        speicher.einfuegen('INSERT INTO benutzer(email, name, pw_hash, rolle, bestaetigt, passwort_wechseln, erstellt) VALUES(?,?,?,?,1,1,?)',
                           rest[0], 'Administrator', schutz.passwort_hash(pw), 'admin', time.time())
        speicher.protokolliere('Admin-Konto über die Konsole angelegt', rest[0])
        print(f'Admin „{rest[0]}“ angelegt. Passwort (nur jetzt sichtbar; bei der Anmeldung muss ein eigenes gesetzt werden): {pw}'); return
    b = konto(rest[0])
    if befehl == 'passwort':
        pw = zufall()
        speicher.sql('UPDATE benutzer SET pw_hash=?, passwort_wechseln=1 WHERE id=?', schutz.passwort_hash(pw), b['id'])
        speicher.sql('DELETE FROM sitzungen WHERE benutzer_id=?', b['id'])
        speicher.protokolliere('Passwort über die Konsole zurückgesetzt', b['email'])
        print(f'Neues Passwort für {b["email"]} (nur jetzt sichtbar; bei der Anmeldung muss ein eigenes gesetzt werden): {pw}')
    elif befehl == '2fa-aus':
        speicher.sql("UPDATE benutzer SET totp_geheim=NULL, totp_aktiv=0, wiederherstellung='[]' WHERE id=?", b['id'])
        speicher.protokolliere('2FA über die Konsole zurückgesetzt', b['email']); print('2FA zurückgesetzt.')
    elif befehl == 'entsperren':
        speicher.sql('UPDATE benutzer SET aktiv=1, bestaetigt=1, vorlaeufig_gesperrt=0 WHERE id=?', b['id'])
        speicher.protokolliere('Konto über die Konsole entsperrt', b['email']); print('Entsperrt.')
    elif befehl == 'einmal':
        code = '-'.join(secrets.token_hex(3) for _ in range(3))
        speicher.einfuegen("INSERT INTO tokens(token_hash, art, benutzer_id, ablauf) VALUES(?, 'einmal', ?, ?)",
                           schutz.token_hash(code), b['id'], time.time() + 86400)
        speicher.protokolliere('Einmalpasswort über die Konsole ausgegeben', b['email'])
        print(f'Einmalpasswort (24 h, eine Anmeldung, Seite /anmelden?einmal=1): {code}')
    else:
        sys.exit('Unbekannter Befehl. „hilfe“ zeigt die Befehle.')


if __name__ == '__main__':
    main(sys.argv[1:])
