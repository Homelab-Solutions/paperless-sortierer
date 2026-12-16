"""Passwörter (Argon2), Verschlüsselung (AES-GCM), TOTP (RFC 6238), Einmal-Tokens, Rate-Limit, Netzbereiche."""
import base64, hashlib, hmac, ipaddress, os, secrets, struct, threading, time
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_ph = PasswordHasher()
_schluessel = None
_DUMMY = _ph.hash('keinpasswort-' + secrets.token_hex(8))


# ---------- Passwörter ----------
def passwort_hash(pw):
    return _ph.hash(pw)


def passwort_ok(hash_, pw):
    """Konstante Laufzeit auch ohne Konto (Hash-Attrappe)."""
    try:
        return _ph.verify(hash_ or _DUMMY, pw) and bool(hash_)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def passwort_fehler(pw, email=''):
    if len(pw) < 10: return 'Das Passwort muss mindestens 10 Zeichen lang sein.'
    if len(pw) > 200: return 'Das Passwort ist zu lang.'
    if email and pw.lower() == email.lower(): return 'Das Passwort darf nicht die E-Mail-Adresse sein.'
    return None


# ---------- Verschlüsselung (SMTP-Passwort, TOTP-Geheimnis) ----------
def lade_schluessel(env_wert, datei):
    """Schlüssel aus SCHLUESSEL (.env, Base64, 32 Byte); sonst einmalig erzeugt in data/.schluessel (600)."""
    global _schluessel
    if env_wert:
        k = base64.b64decode(env_wert)
        if len(k) != 32: raise ValueError('SCHLUESSEL muss 32 Byte (Base64) sein')
        _schluessel = k
        return 'umgebung'
    if not os.path.exists(datei):
        fd = os.open(datei, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as f: f.write(base64.b64encode(os.urandom(32)).decode())
    with open(datei) as f:
        _schluessel = base64.b64decode(f.read().strip())
    return 'datei'


def verschluessele(text, zweck):
    if not text: return ''
    nonce = os.urandom(12)
    return base64.b64encode(nonce + AESGCM(_schluessel).encrypt(nonce, text.encode(), zweck.encode())).decode()


def entschluessele(wert, zweck):
    if not wert: return ''
    roh = base64.b64decode(wert)
    return AESGCM(_schluessel).decrypt(roh[:12], roh[12:], zweck.encode()).decode()


# ---------- Tokens ----------
def neues_token():
    t = secrets.token_urlsafe(32)
    return t, token_hash(t)


def token_hash(t):
    return hashlib.sha256((t or '').encode()).hexdigest()


def signiere(text):
    return hmac.new(_schluessel, text.encode(), hashlib.sha256).hexdigest()[:32]


# ---------- TOTP ----------
def totp_geheimnis():
    return base64.b32encode(os.urandom(20)).decode().rstrip('=')


def _hotp(geheim, zaehler):
    k = base64.b32decode(geheim + '=' * (-len(geheim) % 8))
    h = hmac.new(k, struct.pack('>Q', zaehler), hashlib.sha1).digest()
    o = h[-1] & 15
    return '%06d' % ((struct.unpack('>I', h[o:o + 4])[0] & 0x7fffffff) % 1000000)


def totp_pruefe(geheim, code, letzter_schritt=0, jetzt=None):
    """-> verwendeter Zeitschritt oder None. ±1 Schritt Toleranz, kein zweites Mal derselbe Schritt."""
    code = ''.join(ch for ch in (code or '') if ch.isdigit())
    if len(code) != 6 or not geheim: return None
    schritt = int((jetzt or time.time()) // 30)
    for s in (schritt - 1, schritt, schritt + 1):
        if s > letzter_schritt and hmac.compare_digest(_hotp(geheim, s), code):
            return s
    return None


def totp_uri(geheim, konto, aussteller='Paperless-Sortierer'):
    from urllib.parse import quote
    return f'otpauth://totp/{quote(aussteller)}:{quote(konto)}?secret={geheim}&issuer={quote(aussteller)}&digits=6&period=30'


def wiederherstellungscodes(n=10):
    codes = ['-'.join(secrets.token_hex(2) for _ in range(3)) for _ in range(n)]
    return codes, [token_hash(c) for c in codes]


# ---------- Rate-Limit (im Speicher) ----------
_versuche, _vs = {}, threading.Lock()


def zu_oft(schluessel, max_anzahl, fenster_s):
    """Zählt einen Versuch; True, wenn das Limit im Zeitfenster überschritten ist."""
    jetzt = time.time()
    with _vs:
        liste = [t for t in _versuche.get(schluessel, []) if t > jetzt - fenster_s]
        liste.append(jetzt)
        _versuche[schluessel] = liste[-200:]
        if len(_versuche) > 20000:
            for k in list(_versuche)[:5000]: _versuche.pop(k, None)
        return len(liste) > max_anzahl


# ---------- Netzbereiche ----------
def netz_gueltig(text):
    try:
        n = ipaddress.ip_network(text.strip(), strict=False)
    except ValueError:
        return None
    if n.prefixlen == 0: return None          # nie 0.0.0.0/0 bzw. ::/0
    return str(n)


def ip_in(ip, netze):
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if a.version == 6 and a.ipv4_mapped: a = a.ipv4_mapped
    for n in netze:
        try:
            if a in ipaddress.ip_network(n, strict=False): return True
        except ValueError:
            pass
    return False
