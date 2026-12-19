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

## Stand: Release 2 (Unterkunft)

| Bereich | Inhalt | Anforderungen |
| --- | --- | --- |
| Hotels & Kontingente | Hotel, Kategorie (EZ/DZ/Studio/Apartment), Kontingent je Nacht, atomare Prüfung gegen Überbuchung | V05, TK13, TK14, PD35 |
| Buchungen | Einheit mit Mitbewohnern, Gastgeberzeitraum vs. Aufenthalt, Kosten einmal pro Einheit, Buchungsnummer | U01–U03, V06, V07, V14, N02, N07, N11, PD41 |
| Zusatznächte | Anfrage bindet Kontingent, persönliche Zustimmung aller Volljährigen (Login oder Link), Angebotsversionen, Bestätigung durch Admin, Wiedervorlage | N01, N05, PD11, PD12, PD15, V08, V12, TK15, TK16, H04 |
| Zahlungen | Soll, hotelbestätigte Eingänge, Restbetrag, Überzahlung, Gastmeldung, Fälligkeit 14 Tage vor Anreise, Bankdaten/Verwendungszweck | N08–N10, PD16, PD17, PD20, TK18 |
| Parken | Fahrzeuge mit Personen, Unterkunft, Zeitraum, Status (Admin) | N06, PD18 |
| Listen | Hotelliste je Hotel (Excel), Dashboard-Zahlen zu Bedarf/Einheiten/Zahlungen | E01, V04 |

Entscheidungen: H02 nach dem Vorschlag der Prüfung (Einreichung je Person). H05 (19.12.2026, Sven):
Gäste können Zusatznacht-Anfragen nur stellen oder zurückziehen; alle anderen Änderungen
(Teilstorno, Personenwechsel, andere Daten) machen Lena/Sven/Eventmanager im Adminbereich.

Noch nicht enthalten (Release 3): WhatsApp, Reminder, eigener Login der Begleitperson,
Bildfreigaben, Medien/Galerie, PDF-Exporte, Kontaktverzeichnis, Fahrzeugerfassung durch Gäste.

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
