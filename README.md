# Geburtstagswebsite Lena & Sven

Geschütztes Gästeportal für den gemeinsamen 100. Geburtstag in Kitzbühel (30.04.–02.05.2027).
Fachliche Grundlage: Anforderungsdokument Version 1.14 (Übergabepaket vom 19.12.2026).

## Stand: Release 1 (Ziel 31.01.2027)

| Bereich | Inhalt | Anforderungen |
| --- | --- | --- |
| Zugang | Registrierung, E-Mail-Bestätigung, automatische Freischaltung nur bei eindeutigem Namen + hinterlegter E-Mail, sonst manuelle Prüfung, Login mit E-Mail, Passwort-Reset, Sperren | Z01–Z09, PD01 |
| Inhalte | Öffentliche Deckseite, Startseite mit Countdown (Europe/Vienna) und News (anheftbar), Einladung je Fassung, Programm je Tag, Infoseiten, DE/EN | H01–H09, W01–W05, Z04 |
| Gästedaten | Entwurf/Einreichung je Person, Gesamt- und Eventantworten, bedingte Pflichtfelder, Allergien sofort wirksam, spätere Änderungen als Anfrage, Versionskonflikte | G01–G07, P01–P03, PD04, PD06, PD07, PD26, PD27, TK11 |
| Begleitperson | Genau eine, keine Ketten, Änderung vor Einreichung frei, danach per Anfrage | Z05, G02, PD08 |
| Admin | Rollen Gastgeber/Eventmanager/Fotograf, 2FA, Dashboard, Excel-Export mit Spaltenauswahl, Änderungsanfragen, Protokoll über Django-Admin | V01–V04, V09–V11, V13, E01–E05, Q04 |

Offene Übergabepunkte: H02 ist nach dem Vorschlag der Prüfung umgesetzt (Einreichung je Person).
Noch nicht enthalten (Release 2/3): Unterkunft/Kontingente/Zahlungen/Parken, WhatsApp, Reminder,
eigener Login der Begleitperson, Bildfreigaben, Medien/Galerie, PDF-Exporte, Kontaktverzeichnis.

## Lokal starten

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
export DJANGO_DEBUG=1
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createsuperuser
.venv/bin/python manage.py runserver
```

E-Mails erscheinen im Entwicklungsmodus in der Konsole. Im Entwicklungsmodus ist die Admin-2FA aus
(`ADMIN_REQUIRE_OTP=0`). Adminbereich: `/verwaltung/`.

## Tests

```bash
DJANGO_DEBUG=1 .venv/bin/python manage.py test tests
```

## Übersetzungen

Quelltexte sind Deutsch; Englisch liegt in `locale/en/LC_MESSAGES/django.po`.
Nach Änderungen: `manage.py makemessages -l en --ignore=.venv` und `manage.py compilemessages -i .venv`.

## Produktion

- Konfiguration nur über Umgebungsvariablen, siehe `.env.example`.
- PostgreSQL über `DATABASE_URL`, statische Dateien über WhiteNoise, Start mit
  `gunicorn config.wsgi`.
- Vor dem Start: `manage.py migrate`, `manage.py collectstatic --noinput`.
- Schritt-für-Schritt-Anleitung für Hetzner + Brevo: [DEPLOYMENT.md](DEPLOYMENT.md)
- Adminkonten anlegen und 2FA einrichten: `manage.py setup_admin_otp <email>` (QR-Code für die
  Authenticator-App plus Notfallcodes). Gruppen `Gastgeber` (Lena/Sven), `Eventmanager`, `Fotograf`
  zuweisen.
- Gäste im Adminbereich unter „Personen“ anlegen, mit `Auf Einladungsliste` und hinterlegter E-Mail –
  nur dann ist die automatische Freischaltung möglich.
- Hochgeladene Dateien (Einladungsbilder) liegen in `MEDIA_ROOT` und werden nur über geschützte
  Ansichten ausgeliefert, nie öffentlich.
