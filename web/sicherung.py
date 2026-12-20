"""Sicherung und Wiederherstellung des Datenordners (tar.gz unter data/sicherungen/, Modus 600).

Gesichert werden die Dateien, ohne die der Sortierer nicht weiterarbeiten kann: Konten (konten.db, per SQLite-Sicherung
konsistent), Einstellungen, Zustand, Änderungsprotokoll (für „Rückgängig“), angelegte Korrespondenten und der Schlüssel
data/.schluessel (ohne ihn lassen sich gespeicherte Token/Passwörter nicht mehr entschlüsseln). Nicht gesichert: lauf.log.
Die Sicherung enthält damit Zugangsdaten (verschlüsselt) samt Schlüssel – wie den Datenordner selbst schützen.
"""
import os, shutil, sqlite3, tarfile, tempfile, time
from datetime import datetime

DATEIEN = ('konten.db', 'einstellungen.json', 'zustand.json', 'aenderungen.jsonl', 'korrespondenten_angelegt.jsonl', '.schluessel')
ORDNER = 'sicherungen'
PRAEFIX = 'sicherung-'
BEHALTEN = 7


def _besitzer(pfad, daten):
    """Als root (docker exec) angelegte Dateien gehören danach dem Besitzer des Datenordners (PUID:PGID), sonst kann die App sie nicht schreiben."""
    if os.geteuid() != 0: return
    st = os.stat(daten)
    try: os.chown(pfad, st.st_uid, st.st_gid)
    except OSError: pass


def ordner(daten):
    o = os.path.join(daten, ORDNER)
    os.makedirs(o, mode=0o700, exist_ok=True)
    _besitzer(o, daten)
    return o


def erstellen(daten, name=None):
    """Legt eine Sicherung an und gibt den Pfad zurück."""
    ziel = os.path.join(ordner(daten), name or f'{PRAEFIX}{datetime.now():%Y%m%d-%H%M%S}.tar.gz')
    tmp = ziel + '.tmp'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'wb') as roh, tarfile.open(fileobj=roh, mode='w:gz') as tar:
        for n in DATEIEN:
            pfad = os.path.join(daten, n)
            if not os.path.isfile(pfad) or os.path.islink(pfad): continue
            if n == 'konten.db':
                with tempfile.TemporaryDirectory() as t:
                    kopie = os.path.join(t, n)
                    quelle, dst = sqlite3.connect(pfad), sqlite3.connect(kopie)
                    try: quelle.backup(dst)
                    finally: dst.close(); quelle.close()
                    _hinzu(tar, kopie, n)
            else:
                _hinzu(tar, pfad, n)
    os.replace(tmp, ziel)
    _besitzer(ziel, daten)
    return ziel


def _hinzu(tar, pfad, name):
    with open(pfad, 'rb') as f:                  # gestreamt, nicht ganz in den Speicher
        info = tarfile.TarInfo(name)
        info.size, info.mtime, info.mode = os.fstat(f.fileno()).st_size, int(time.time()), 0o600
        tar.addfile(info, f)


def liste(daten):
    o = os.path.join(daten, ORDNER)
    if not os.path.isdir(o): return []
    return sorted((n for n in os.listdir(o) if n.startswith(PRAEFIX) and n.endswith('.tar.gz')), reverse=True)


def pruefe(datei):
    """Prüft das Archiv: nur bekannte Dateinamen, keine Pfade, Links oder Geräte. Gibt die Namen zurück."""
    namen = []
    with tarfile.open(datei, 'r:gz') as tar:
        for m in tar.getmembers():
            if not m.isfile() or m.name not in DATEIEN or m.size > 2 * 1024 ** 3:
                raise ValueError(f'Unerwarteter Inhalt im Archiv: {m.name[:80]}')
            namen.append(m.name)
    if 'konten.db' not in namen: raise ValueError('Archiv enthält keine konten.db – keine Sicherung des Sortierers')
    return namen


def wiederherstellen(daten, datei):
    """Spielt eine Sicherung zurück. Der bisherige Stand landet in data/sicherungen/vorher-<Zeit>/. Gibt diesen Ordner zurück."""
    namen = pruefe(datei)
    vorher = os.path.join(ordner(daten), f'vorher-{datetime.now():%Y%m%d-%H%M%S}')
    os.makedirs(vorher, mode=0o700)
    _besitzer(vorher, daten)
    with tempfile.TemporaryDirectory(dir=daten) as t, tarfile.open(datei, 'r:gz') as tar:
        for n in namen:
            quelle = tar.extractfile(n)
            fd = os.open(os.path.join(t, n), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'wb') as f: shutil.copyfileobj(quelle, f)
        with sqlite3.connect(os.path.join(t, 'konten.db')) as db:
            if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('konten.db im Archiv ist beschädigt')
        for n in namen:
            alt = os.path.join(daten, n)
            if os.path.isfile(alt):
                shutil.copy2(alt, os.path.join(vorher, n)); _besitzer(os.path.join(vorher, n), daten)
            _besitzer(os.path.join(t, n), daten)
            os.replace(os.path.join(t, n), alt)
    return vorher


def taeglich(daten, behalten=BEHALTEN):
    """Höchstens eine automatische Sicherung je Tag; ältere über `behalten` hinaus werden entfernt. Pfad der neuen oder None."""
    if not os.path.isfile(os.path.join(daten, 'konten.db')): return None
    heute = f'{PRAEFIX}{datetime.now():%Y%m%d}'
    neu = None
    if not any(n.startswith(heute) for n in liste(daten)):
        neu = erstellen(daten)
    for alt in liste(daten)[behalten:]:
        os.remove(os.path.join(daten, ORDNER, alt))
    return neu
