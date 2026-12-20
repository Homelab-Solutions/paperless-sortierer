"""lauf.log: anhängen mit Rotation (sonst wächst die Datei unbegrenzt) und das Ende lesen, ohne alles zu laden."""
import os

MAX_BYTES = 5 * 1024 * 1024        # ab 5 MB wird lauf.log zu lauf.log.1 (eine ältere Datei bleibt)


def schreibe(pfad, zeile):
    try:
        if os.path.getsize(pfad) > MAX_BYTES:
            os.replace(pfad, pfad + '.1')
    except OSError:
        pass
    with open(pfad, 'a') as f:
        f.write(zeile + '\n')


def ende(pfad, n=150, block=64 * 1024):
    """Letzte n Zeilen; liest nur so viele Blöcke vom Dateiende wie nötig."""
    try:
        with open(pfad, 'rb') as f:
            f.seek(0, os.SEEK_END)
            pos, daten = f.tell(), b''
            while pos > 0 and daten.count(b'\n') <= n:
                schritt = min(block, pos)
                pos -= schritt
                f.seek(pos)
                daten = f.read(schritt) + daten
    except OSError:
        return []
    zeilen = daten.decode('utf-8', 'replace').splitlines()
    if pos > 0: zeilen = zeilen[1:]          # erste Zeile ist evtl. abgeschnitten
    return zeilen[-n:]
