# Öffentliche pdfa11y-API auf dem 1&1-Server

**Adresse:** https://82-165-179-189.sslip.io

- Doku zum Ausprobieren: [`/docs`](https://82-165-179-189.sslip.io/docs)
- Status: `/health`

`sslip.io` ist ein freier Namensdienst, der auf die IP 82.165.179.189 zeigt. Für diesen Namen hat Caddy ein Zertifikat von Let's Encrypt geholt. Eine eigene Domain kannst du später in `/etc/caddy/Caddyfile` eintragen (Abschnitt „Eigene Domain“).

## Was auf dem Server eingerichtet ist (Stand 2026-11-06)

| Bereich | Einrichtung |
|---|---|
| System | Ubuntu 24.04, 4 Kerne, 3,8 GB RAM |
| Firewall (ufw) | eingehend nur 22 (SSH), 80 (nur Weiterleitung auf HTTPS und Zertifikat), 443 (HTTPS) |
| SSH | nur mit Schlüssel. Die Passwort-Anmeldung ist aus; Sicherung der alten Datei: `/root/50-cloud-init.conf.bak-2026-11-06` |
| Remote-Desktop (xrdp) | läuft weiter, ist aber von außen gesperrt. Zugang per Tunnel: `ssh -L 3389:localhost:3389 root@82.165.179.189`, dann `localhost:3389` |
| kleinanzeigen-bot | unverändert |
| pdfa11y | Benutzer `pdfa11y` ohne Login. Code in `/opt/pdfa11y/app`, Daten in `/var/lib/pdfa11y` (SQLite), Einstellungen in `/etc/pdfa11y/env` |
| Werkzeuge | Java 21, veraPDF 1.30.3 (`/opt/verapdf`), Tesseract 5.3 (deu, eng), uv |
| Dienste | `pdfa11y-api` (API mit eingebautem Worker, nur auf 127.0.0.1:8000), `caddy` (HTTPS davor), `pdfa11y-cleanup.timer` (löscht täglich Läufe, die älter als 7 Tage sind) |
| Grenzen | Schlüsselpflicht, KI aus, Uploads höchstens 25 MB und 200 Seiten, 1 Verarbeitung gleichzeitig, höchstens 900 s pro Lauf, API höchstens 2,5 GB RAM |
| Ausgeschaltet | PaddleOCR, Docling und EasyOCR (zu wenig Arbeitsspeicher). Pipelines, die sie brauchen, laufen nicht oder nur ohne die betroffene optionale Stufe |

Auf dem Server liegen **keine** `.env`, kein uniGPT-Schlüssel und keine eigenen Dokumente, nur Code und synthetische Test-PDFs (`fixtures/`).

## Schlüssel verwalten (auf dem Server)

```bash
ssh root@82.165.179.189
cat /root/pdfa11y-admin-key.txt            # dein Admin-Schlüssel (nur root kann ihn lesen)

cd /opt/pdfa11y/app && set -a && . /etc/pdfa11y/env && set +a
P="runuser -u pdfa11y --preserve-environment -- .venv/bin/pdfa11y"
$P keys create --name "Lehrstuhl X" --runs-per-day 20 --max-pages 50 --days 90
$P keys list
$P keys revoke key-xxxxxxxxxxxx
```

Den neuen Schlüssel gibst du der Person über einen sicheren Weg weiter. Er wird nur einmal angezeigt.

## Benutzen (von überall)

```bash
U=https://82-165-179-189.sslip.io
curl -H "X-API-Key: pa11y_..." -F file=@datei.pdf -F pipeline=baseline $U/jobs/remediate   # -> run_ids
curl -H "X-API-Key: pa11y_..." $U/runs/<run-id>                                            # Status
curl -H "X-API-Key: pa11y_..." -o barrierefrei.pdf $U/runs/<run-id>/artifacts/output_pdf   # Ergebnis
curl -H "X-API-Key: pa11y_..." -F file=@datei.pdf $U/jobs/evaluate                         # nur prüfen
```

## Code aktualisieren (vom Mac)

```bash
deploy/server/update.sh      # überträgt nur Code, installiert Abhängigkeiten, startet die API neu
```

## Logs und Fehlersuche (auf dem Server)

```bash
systemctl status pdfa11y-api
journalctl -u pdfa11y-api -f            # API und Worker
tail -f /var/log/caddy/pdfa11y-access.log
journalctl -u caddy -n 50               # Zertifikat und HTTPS
```

## Eigene Domain (später)

1. Bei 1&1 einen A-Eintrag anlegen, z. B. `api.deine-domain.de` → `82.165.179.189`.
2. In `/etc/caddy/Caddyfile` den Namen `82-165-179-189.sslip.io` ersetzen und `systemctl reload caddy` ausführen. Caddy holt das Zertifikat selbst.

## Noch offen

- **Datenschutzerklärung und Impressum.** Wenn Fremde Dokumente hochladen, sind sie Pflicht (DSGVO).
- **KI für ausgewählte Schlüssel.** Dafür bräuchte der Server einen KI-Zugang, der dafür ausdrücklich erlaubt ist, also **nicht** deinen persönlichen uniGPT-Schlüssel.
- **Mehr Arbeitsspeicher** (8–16 GB), falls PaddleOCR, Docling oder Formelerkennung auch auf dem Server laufen sollen.
