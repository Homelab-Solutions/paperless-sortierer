"""SMTP: Verbindung prüfen (ohne Versand) und Mails senden. Passwort nur verschlüsselt gespeichert."""
import smtplib, ssl
from email.message import EmailMessage
from email.utils import make_msgid
from . import schutz, speicher

ANBIETER = [  # Vorschläge nach öffentlichen Anbieterangaben; vor Einsatz mit „Verbindung prüfen“ testen
    ('Gmail (App-Passwort nötig)', 'smtp.gmail.com', 465, True), ('Microsoft 365 / Outlook', 'smtp.office365.com', 587, False),
    ('GMX', 'mail.gmx.net', 587, False), ('WEB.DE', 'smtp.web.de', 587, False), ('IONOS', 'smtp.ionos.de', 587, False),
    ('Strato', 'smtp.strato.de', 465, True), ('Yahoo', 'smtp.mail.yahoo.com', 465, True),
    ('iCloud', 'smtp.mail.me.com', 587, False), ('Zoho', 'smtp.zoho.eu', 465, True),
    ('mailbox.org', 'smtp.mailbox.org', 465, True), ('Posteo', 'posteo.de', 587, False),
    ('Brevo', 'smtp-relay.brevo.com', 587, False), ('Mailgun', 'smtp.mailgun.org', 587, False),
    ('SendGrid', 'smtp.sendgrid.net', 587, False),
]


def eingerichtet():
    s = speicher.option('smtp')
    return bool(s.get('host') and s.get('von'))


def verschluesselung(s):
    port = int(s.get('port') or 0)
    if port == 465: return 'SSL'
    if port == 587: return 'STARTTLS'
    return 'SSL' if s.get('ssl') else 'STARTTLS (falls angeboten)'


def _verbinde(s):
    port, ctx = int(s['port']), ssl.create_default_context()
    art = verschluesselung(s)
    if art == 'SSL':
        v = smtplib.SMTP_SSL(s['host'], port, timeout=20, context=ctx)
    else:
        v = smtplib.SMTP(s['host'], port, timeout=20)
        v.ehlo()
        if v.has_extn('starttls'):
            v.starttls(context=ctx); v.ehlo()
        elif art == 'STARTTLS':
            v.quit(); raise smtplib.SMTPException('Server bietet kein STARTTLS an')
    if s.get('benutzer'):
        v.login(s['benutzer'], schutz.entschluessele(s.get('passwort_verschl', ''), 'smtp'))
    return v


def fehlertext(e):
    """Fehlermeldung ohne Zugangsdaten."""
    s = speicher.option('smtp')
    t = f'{type(e).__name__}: {e}'
    for geheim in (s.get('benutzer'), ):
        if geheim: t = t.replace(geheim, '***')
    return t[:300]


def pruefe():
    s = speicher.option('smtp')
    v = _verbinde(s)
    v.noop(); v.quit()
    return f"{s['host']}:{s['port']}, {verschluesselung(s)}"


def sende(an, betreff, text, html=None):
    s = speicher.option('smtp')
    m = EmailMessage()
    m['From'], m['To'], m['Subject'] = s['von'], an, betreff
    m['Message-ID'] = make_msgid()
    m.set_content(text)
    if html: m.add_alternative(html, subtype='html')
    v = _verbinde(s)
    try:
        v.send_message(m)
    finally:
        try: v.quit()
        except Exception: pass
