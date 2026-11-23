# Server der pdfa11y-API

Dies ist Weg A zur API: der gemeinsame Server. Weg B ist der lokale Docker-Container (`Dockerfile`,
`docker-compose.yml`, D41; Anleitung in `docs/ANLEITUNG.md` Abschnitt 12). Die VM nutzt den Container nicht: Dort
läuft pdfa11y nativ mit denselben Ubuntu-Paketen.

## Neuer Server: Uni-OpenStack-VM (seit 2026-11-09)

**Stand:** läuft, aber **nur aus dem Uni-Netz erreichbar** (auch über Uni-VPN). Aus dem Internet ist die VM nicht
erreichbar. Geprüft am 2026-11-09 (ivv2-nat) und 2026-11-10 (cit-nat): Let's Encrypt meldete „Unable to contact …“, und
öffentliche IPv4-Adressen (Floating IPs) sind für das Projekt gesperrt („create_floatingip is disallowed by
policy“). Für eine öffentliche API muss die Uni **„Netze mit öffentlich erreichbaren Adressen“** freischalten.
Bis dahin bleibt der alte 1&1-Server (unten) in Betrieb.

- **Adresse (nur Uni-Netz):** https://2001-4cf0-8-8010--3af.sslip.io (Zertifikat der internen Caddy-CA, daher
  Browser-Warnung; `curl -k`). Nach der Freischaltung die Zeile `tls internal` in `/etc/caddy/Caddyfile` entfernen
  und `systemctl reload caddy` ausführen, dann holt Caddy ein Let's-Encrypt-Zertifikat.
- **SSH:** `ssh pdfa11y-uni` (Alias in `~/.ssh/config`, Benutzer `ubuntu`, Schlüssel `~/.ssh/id_ed25519`).
- **Code aktualisieren:** `deploy/server/update.sh` (Standardziel `pdfa11y-uni`; Positivliste der Dateien). Zuletzt am 2026-11-22 (Stand mit D48–D74 und pdfeval-Katalog 2.2.0; Sicherungen `/opt/pdfa11y/backup/app-src-before-D74-2026-11-22-1423.tgz`, `pdfa11y.sqlite3.bak-2026-11-22-1423`, `/etc/pdfa11y/env.bak-2026-11-22-1423-D74`; Datenbank um `key_grants.label` ergänzt (D70); Test: `german.pdf` baseline 6 s, `scanned.pdf` baseline 23 s mit TableFormer 18 s, beide PDF/UA-1-konform; erster TableFormer-Lauf 85 s für Umgebung und Modell). Davor 2026-11-17 (D40–D47, R-29, Katalog 1.5.0); Abgleich vorher mit `rsync -n --checksum` (siehe Entwicklungslog).
- **Admin-Schlüssel:** `sudo cat /root/pdfa11y-admin-key.txt` (nur root).

| Bereich | Einrichtung |
|---|---|
| OpenStack | Projekt `u_pdf_accessibility` (bis 2026-11-10 `d_pdf_accessibility`, Betreuer Jonathan), Region `wwu1`; VM `pdfa11y-api`, Flavor `xlarge` (8 vCPU, 16 GB), Ubuntu 24.04 |
| Speicher | Boot-Volume `pdfa11y-root` 45 GB (`replicated_gold`); Daten-Volume `pdfa11y-data` 100 GB (`replicated_bronze`) unter `/srv/data`, eingebunden als `/var/lib/pdfa11y` |
| Netz | `cit-nat` (seit 2026-11-10, vorher `ivv2-nat`), Port `pdfa11y-cit`: IPv6 `2001:4cf0:8:8010::3af`, IPv4 intern `10.0.242.81` (ausgehend per NAT); Karte `ens8`, Netplan `/etc/netplan/60-cit-nat.yaml`. Eigene Netze, Router und Floating IPs sind für das Projekt nicht erlaubt |
| Firewall (OpenStack) | Gruppe `pdfa11y-api`: 22 nur aus `128.176.0.0/16` und `2001:4cf0::/32`; 80 und 443 für alle |
| Firewall (Host, ufw) | dieselben Regeln als zweite Ebene; eingehend sonst alles gesperrt |
| SSH | nur Schlüssel, kein Root-Login, nur Benutzer `ubuntu`, `MaxAuthTries 3`; fail2ban |
| Updates | `unattended-upgrades` aktiv |
| pdfa11y | Benutzer `pdfa11y` ohne Login; Code `/opt/pdfa11y/app` (für den Dienst schreibgeschützt), Daten und Caches `/var/lib/pdfa11y`, Einstellungen `/etc/pdfa11y/env` (root:pdfa11y, 640) |
| Werkzeuge | Java 21, veraPDF 1.30.3 (`/opt/verapdf`, vom alten Server übernommen), Tesseract 5 (deu, eng), uv 0.13.7 (offizielles Release, Prüfsumme geprüft), Caddy 2.6.2, `libgl1` (seit 2026-11-14; OpenCV in der Paddle-Umgebung braucht `libGL.so.1`, sonst scheitern PaddleOCR und `formula_recognition`). PP-OCRv5 und PP-DocLayout laufen ohne oneDNN (`paddle_runner.py`, R-24) |
| Dienste | `pdfa11y-api` (nur 127.0.0.1:8000, systemd-Härtung, `MemoryMax=14G`), `caddy`, `pdfa11y-cleanup.timer` (7 Tage) |
| KI (seit 2026-11-09) | uniGPT über LiteLLM 1.105.3 + Postgres 16.4 (Docker, nur 127.0.0.1:4000). Server-Schlüssel nur in `/etc/pdfa11y/litellm.env` (root, 600). Virtueller Schlüssel `pdfa11y-api`: 10 Credits je 30 Tage, 60 Anfragen/min, nur gemma-4 und DeepSeek-V4-Flash. Obergrenze je Lauf 0,25 Credits bzw. 2 USD (eigene Schlüssel). Eigene Schlüssel der Nutzer (`X-AI-Key`) gehen direkt zum Anbieter |
| Grenzen | Schlüsselpflicht, KI für jeden Schlüssel außer `--no-ai` (D49, seit 2026-11-19), 25 MB, 200 Seiten, 2 Läufe gleichzeitig (seit 2026-11-20, vorher 1; `PDFA11Y_WORKER_CONCURRENCY=2`, Sicherung `/etc/pdfa11y/env.bak-2026-11-20-concurrency`), 1800 s pro Lauf |
| Eingeschaltet | PaddleOCR, Docling, EasyOCR (isolierte uv-Umgebungen, Modelle beim ersten Einsatz). Standard-OCR seit 2026-11-17 ist RapidOCR (D47; Modelle 133 MB in `/var/lib/pdfa11y/models/rapidocr`), PaddleOCR und Tesseract sind Fallback. Test nach dem Einspielen: GPT.pdf mit `baseline` 17 s für die Scanseite (vorher PaddleOCR 92–112 s), dieselben 23 Zeilen; seit 2026-11-18 mit Box-Vergrößerung 1,5 (Fehler auf GPT.pdf S. 13 behoben, Sicherung davor `/opt/pdfa11y/backup/app-src-D47-2026-11-18.tgz`); Sicherung vor D47 `/opt/pdfa11y/backup/app-src-before-D47-2026-11-17.tgz` und `/etc/pdfa11y/env.bak-2026-11-17-D47`; pdfeval installiert (`/opt/pdfa11y/app/pdfeval/.venv`, 2026-11-16), aber **nicht automatisch nach jedem Lauf**: `PDFA11Y_PDFEVAL=off` in `/etc/pdfa11y/env` (Entscheidung des Autors 2026-11-16; Sicherung `env.bak-2026-11-16`). Testlauf `fixtures/pilot/german.pdf` mit `baseline`: 7 s, veraPDF-konform, pdfeval nicht ausgeführt |

Geprüft am 2026-11-09: Testlauf `fixtures/pilot/german.pdf` mit `auto` → `baseline`, veraPDF-konform; ohne oder mit
falschem Schlüssel 401; nach außen lauschen nur 22, 80, 443. KI: `hybrid` auf dem Test File
„Beispiel_PDF-mit-Titel“ erfolgreich und konform, 1 Aufruf gemma-4 über den Proxy, 0,000564 Credits (im Lauf und
im Proxy-Budget gleich); `X-AI-Key` ohne `ai_provider` und umgekehrt → 422.

Verbrauch ansehen (auf der VM): `sudo bash -c 'set -a; . /etc/pdfa11y/litellm.env; curl -s -H "Authorization: Bearer $LITELLM_MASTER_KEY" "http://127.0.0.1:4000/key/info?key=$(grep ^PDFA11Y_LITELLM_KEY= /etc/pdfa11y/env | cut -d= -f2-)"'`
oder Dashboard per Tunnel: `ssh -L 4000:127.0.0.1:4000 pdfa11y-uni`, dann `http://localhost:4000/ui`.

---

## Alter Server: 1&1 (weiter in Betrieb)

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
curl -H "X-API-Key: pa11y_..." $U/runs/<run-id>                                            # kurzer Status (?details=true: alles)
curl -H "X-API-Key: pa11y_..." -o barrierefrei.pdf $U/runs/<run-id>/artifacts/output_pdf   # Ergebnis
curl -H "X-API-Key: pa11y_..." -F file=@datei.pdf $U/jobs/evaluate                         # nur prüfen
```

## Code aktualisieren (vom Mac)

```bash
PDFA11Y_SERVER=root@82.165.179.189 deploy/server/update.sh   # überträgt nur Code, installiert Abhängigkeiten, startet die API neu
```

## Logs und Fehlersuche (auf dem Server)

```bash
systemctl status pdfa11y-api
journalctl -u pdfa11y-api -f            # API und Worker
tail -f /var/log/caddy/pdfa11y-access.log
journalctl -u caddy -n 50               # Zertifikat und HTTPS
```

## KI auf dem Server (vorbereitet, noch nicht eingerichtet)

Stand 2026-11-08. Die Dateien liegen in [`litellm/`](litellm/). Auf diesem und auf dem späteren Uni-Server gilt
dieselbe Aufteilung:

| Anbieter | Schlüssel | Weg |
|---|---|---|
| uniGPT (gemma-4 für die Reparatur, DeepSeek-V4-Flash für die Bewertung) | ein Server-Schlüssel für alle Nutzer, nur in `/etc/pdfa11y/litellm.env` | pdfa11y → LiteLLM-Proxy (127.0.0.1:4000) → uniGPT, mit Budget |
| OpenAI, Anthropic, Gemini | bringen Nutzer selbst mit (Header `X-AI-Key`), liegen **nie** auf dem Server | pdfa11y → Anbieter direkt, Schlüssel nur im Speicher des Laufs |

```
Internet ─443─> Caddy ─> pdfa11y-api (127.0.0.1:8000)
                           ├─ uniGPT-Pipelines ─> LiteLLM (127.0.0.1:4000) + Postgres ─> uniGPT
                           └─ X-AI-Key ────────────────────────────────────────────────> OpenAI / Anthropic / Gemini
```

**Warum uniGPT über LiteLLM, eigene Schlüssel aber direkt:**

- Der uniGPT-Schlüssel liegt nur beim Proxy. Die API kennt nur einen virtuellen Schlüssel mit Budget. Wird die API
  kompromittiert, ist der Schaden auf dieses Budget begrenzt.
- Der Proxy zählt alle uniGPT-Kosten zentral und stoppt am Monatsbudget, unabhängig von der Zahl der Nutzer.
- Nutzer-Schlüssel gehen nicht durch den Proxy: In LiteLLM ist ein Fehler offen, bei dem Anfragen mit dem
  Schlüssel eines anderen Clients geroutet werden konnten ([Issue #17115](https://github.com/BerriAI/litellm/issues/17115),
  ohne Fix geschlossen). Für sie bringt der Proxy auch keinen Budget-Vorteil, die Kosten trägt der Nutzer.

**Einrichten (auf dem Server, als root):**

```bash
# 1. Docker installieren (Ubuntu 24.04), danach:
install -m 600 /dev/null /etc/pdfa11y/litellm.env
nano /etc/pdfa11y/litellm.env          # Vorlage: litellm/litellm.env.example
cd /opt/pdfa11y/app/deploy/server/litellm
docker compose --env-file /etc/pdfa11y/litellm.env up -d
# 2. virtuellen Schlüssel mit Budget anlegen (Budget in uniGPT-Credits, Beispielwert)
BUDGET=20 PERIOD=30d ./create_key.sh
# 3. Zeilen aus litellm/pdfa11y.env.ai.example in /etc/pdfa11y/env übernehmen, dann
systemctl restart pdfa11y-api
# 4. Schlüssel anlegen: KI ist seit D49 (2026-11-19) Standard, hybrid gehört zu den Standard-Pipelines
$P keys create --name "Lehrstuhl X"
```

Mit `--no-ai` bleibt ein Schlüssel ohne KI, auch mit eigenem `X-AI-Key`. Alle KI-Schlüssel teilen sich das Budget des einen virtuellen LiteLLM-Schlüssels (L-OPS-17). Das Proxy-Dashboard öffnest du per
Tunnel: `ssh -L 4000:127.0.0.1:4000 root@<server>`, dann `http://localhost:4000/ui` (Master-Key).

Geprüft am 2026-11-08 nur lokal: LiteLLM 1.105.3 lädt `litellm/config.yaml`, pdfa11y liest die Modell-Infos und
erhält von uniGPT eine Antwort samt Kosten in Credits. Ohne Postgres, also ohne Budgets: Docker war lokal nicht
installiert. Budgets und Schlüssel sind damit **nicht live getestet**.

## Eigene Domain (später)

1. Bei 1&1 einen A-Eintrag anlegen, z. B. `api.deine-domain.de` → `82.165.179.189`.
2. In `/etc/caddy/Caddyfile` den Namen `82-165-179-189.sslip.io` ersetzen und `systemctl reload caddy` ausführen. Caddy holt das Zertifikat selbst.

## Noch offen

- **Datenschutzerklärung und Impressum.** Wenn Fremde Dokumente hochladen, sind sie Pflicht (DSGVO).
- **KI auf dem Server einrichten** (Abschnitt „KI auf dem Server“). Entscheidung des Autors (2026-11-08): Ein uniGPT-Schlüssel gilt für alle Nutzer. Ob ein persönlicher Schlüssel dafür genutzt werden darf, regeln die uniGPT-Nutzungsbedingungen. Ein Dienst-Schlüssel der Uni wäre die sauberere Lösung.
- **Mehr Arbeitsspeicher** (8–16 GB), falls PaddleOCR, Docling oder Formelerkennung auch auf dem Server laufen sollen.
