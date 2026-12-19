# Website online stellen (Hetzner + Brevo)

Diese Anleitung bringt die Website auf einen eigenen kleinen Server in Deutschland.
Aufwand beim ersten Mal: etwa 1–2 Stunden. Alle Konten laufen auf Lena/Sven (Gastgeberkontrolle, TK).

Was am Ende läuft:

| Baustein | Aufgabe |
| --- | --- |
| `web` | Die Django-Anwendung (gunicorn) |
| `db` | PostgreSQL-Datenbank |
| `caddy` | HTTPS mit automatischem Let's-Encrypt-Zertifikat |
| `backup` | Tägliche Sicherung von Datenbank und Dateien, 14 Tage aufbewahrt |

## 1. Konten anlegen (Sven)

1. **Hetzner Cloud:** Konto auf hetzner.com anlegen, ein Projekt „Geburtstag“ erstellen.
2. **Domain:** Eine Domain registrieren (z. B. bei Hetzner, INWX oder einem anderen Anbieter).
3. **Brevo (E-Mail-Versand, EU-Anbieter):** Konto auf brevo.com anlegen. Unter *Senders, Domains & Dedicated IPs* die
   Domain hinzufügen und die angezeigten DNS-Einträge (SPF, DKIM, DMARC) beim Domainanbieter eintragen.
   Unter *SMTP & API* einen SMTP-Schlüssel erzeugen. Absender z. B. `event@eure-domain.at`.

## 2. Server erstellen

1. In der Hetzner Cloud Console: *Server hinzufügen*.
   - Standort: Falkenstein oder Nürnberg (Deutschland)
   - Image: Ubuntu 24.04
   - Typ: kleinster Shared-vCPU-Server (2 vCPU, 4 GB RAM reichen)
   - SSH-Schlüssel hinterlegen (kein Passwort-Login)
   - Backups: aktivieren (zusätzliche Sicherung des ganzen Servers)
2. Unter *Firewalls* eine Firewall anlegen: eingehend nur TCP 22, 80 und 443 erlauben.
3. Beim Domainanbieter einen **A-Eintrag** für die Domain (und ggf. `www`) auf die IPv4-Adresse des Servers setzen.

## 3. Server einrichten

Per SSH auf den Server (`ssh root@<server-ip>`), dann:

```bash
# Updates und automatische Sicherheitsupdates
apt update && apt -y upgrade && apt -y install unattended-upgrades git
# Docker installieren (offizielles Skript)
curl -fsSL https://get.docker.com | sh
# Code holen (GitHub fragt nach einem Token mit Lesezugriff auf das private Repository)
git clone https://github.com/SvenLindemann/geburtstagswebsite.git /opt/geburtstag
cd /opt/geburtstag
cp .env.example .env
```

## 4. Konfiguration (`.env`)

`.env` öffnen (`nano .env`) und ausfüllen:

| Variable | Wert |
| --- | --- |
| `DJANGO_SECRET_KEY` | Zufallswert: `python3 -c "import secrets; print(secrets.token_urlsafe(50))"` |
| `DJANGO_ALLOWED_HOSTS` | eure Domain, z. B. `lenaundsven.at` |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | `https://lenaundsven.at` |
| `DOMAIN` | `lenaundsven.at` |
| `POSTGRES_PASSWORD` | langer Zufallswert (wie oben erzeugen) |
| `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` | Login und SMTP-Schlüssel aus Brevo |
| `DEFAULT_FROM_EMAIL` | `Lena & Sven <event@lenaundsven.at>` |
| `HOST_NOTIFICATION_EMAILS` | eure Adressen für Hinweise (neue Registrierungen, Allergien, Änderungsanfragen) |

Die Datei enthält Geheimnisse: nie committen, nie weitergeben.

## 5. Starten

```bash
cd /opt/geburtstag
docker compose up -d --build
docker compose ps          # alle Dienste "Up", web "healthy"
```

Nach etwa einer Minute ist die Website unter `https://eure-domain` erreichbar.

## 6. Adminkonten und Zwei-Faktor-Login

```bash
docker compose exec web python manage.py createsuperuser
docker compose exec web python manage.py setup_admin_otp <eure-email>
```

Den angezeigten QR-Code mit einer Authenticator-App (z. B. Google Authenticator, 1Password) scannen.
Die Notfallcodes sicher aufbewahren. Danach im Adminbereich (`/verwaltung/`) unter *Konten*:

- Lena und Sven der Gruppe **Gastgeber** zuordnen.
- Eventmanager und Fotograf mit eigener E-Mail anlegen, *Adminzugang* setzen, Gruppe zuordnen,
  dann `setup_admin_otp` für sie ausführen.

## 7. Inhalte einpflegen

Im Adminbereich:

1. **Veranstaltungen:** Adressen, Websites, Dresscode und Wege ergänzen, bestätigte Angaben mit
   *Zeit/Ort bestätigt* markieren.
2. **Einladungen:** Bild und/oder Text für die reguläre und die Kitzbüheler Fassung hochladen.
3. **Infoseiten:** Gästeinformationen, Übernachtung, Anreise, Organisatorisches (DE/EN).
4. **Personen:** Gäste anlegen mit *Auf Einladungsliste* und hinterlegter Kontakt-E-Mail. Nur dann
   werden sie bei der Registrierung automatisch freigeschaltet. Kitzbüheler Gäste auf die
   *Kitzbüheler Fassung* stellen.
5. **News:** erste Neuigkeit veröffentlichen.

## 8. Vor dem Gästestart prüfen

- Testregistrierung mit eigener Zweitadresse: Bestätigungs-E-Mail kommt an (auch Spam-Ordner prüfen).
- Testgast auf Handy (iPhone/Samsung) durchklicken: Zusage, Entwurf, Begleitperson.
- Sicherung prüfen: `docker compose exec backup ls -lh /backups`
- Wiederherstellung einmal testen (siehe unten) und das Datum notieren.

## Betrieb

| Aufgabe | Befehl |
| --- | --- |
| Neue Version einspielen | `cd /opt/geburtstag && git pull && docker compose up -d --build` |
| Logs ansehen | `docker compose logs -f web` |
| Sicherungen auflisten | `docker compose exec backup ls -lh /backups` |
| Sicherung vom Server holen | `docker compose cp backup:/backups ./backups-kopie` und dann per `scp` auf euren Rechner |
| Wiederherstellen | `./deploy/restore.sh db_<datum>.dump [media_<datum>.tar.gz]` |
| Zurück zur vorherigen Version | `git checkout <vorheriger-commit> && docker compose up -d --build` |

Die Sicherungen liegen auf demselben Server. Deshalb zusätzlich die Hetzner-Server-Backups aktivieren
und regelmäßig eine Kopie auf einen eigenen Rechner holen.
