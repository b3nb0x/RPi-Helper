# Auszugsdruck-Box – Bauplan (Entwurf v1)

Status: freigegeben am 03.12.2026.

Entscheidungen (03.12.2026): Produkt-ID einstellbar (Platzhalter, Nutzer beantragt) · alle TAN-Verfahren von python-fints · nur echte PDF-Auszüge, keine selbst erzeugte Umsatzliste · Wiederaufruf über LAN-Statusseite **und** GPIO-Taste.

## Ablageort (Änderung 03.12.2026)
Kein eigenes Repo: alles liegt im öffentlichen Repo `b3nb0x/RPi-Helper` im Ordner `Kontoauszug/`
(der „Repo-Root“ unten = `Kontoauszug/`). Ausnahme: GitHub-Workflows müssen in
`/.github/workflows/kontoauszug-*.yml` liegen (mit `working-directory: Kontoauszug`, `paths: Kontoauszug/**`).
Lizenz: Apache-2.0 wie das ganze Repo (Root-`LICENSE`), Entscheidung 03.12.2026. README = `Kontoauszug/Readme.md`
mit Titelbild `docs/img/auszugsbox.svg`. Status: freigegeben.

## 0. Grundentscheidungen

| Thema | Entscheidung | Begründung |
|---|---|---|
| Basis | Raspberry Pi OS Lite 64-bit (Trixie), pi-gen über `usimd/pi-gen-action` | offizieller Weg, eigener Stage-Ordner reicht |
| Sprache | Python 3, ein venv `/opt/auszugsdruck` (`--system-site-packages`) | Debian-Pakete für Flask, PyYAML, cryptography, python3-libgpiod; nur `fints` per pip (gepinnt) |
| Banking | `fints` 5.0.x (python-fints) | kann `get_statements`/`get_statement` (HKEKA, PDF), pushTAN (decoupled), bringt Flicker-Parser `fints.hhd.flicker` mit, den wir nutzen statt selbst zu schreiben |
| Fallback | Hibiscus/HBCI4Java nur in `docs/fallback-hibiscus.md` beschrieben, nicht gebaut | Wunsch aus der Anforderung |
| Zeitplan | systemd-Timer `auszugsdruck-sync.timer`, `OnCalendar` aus der Konfiguration (Standard `*-*-* 08:30:00`), `Persistent=true` | holt verpasste Läufe nach dem Einschalten nach |
| Queue-Wächter | systemd-`.path`-Unit (`DirectoryNotEmpty=`, nutzt intern inotify) startet `auszugsdruck-print.service`; zusätzlich Retry-Timer alle 15 min | kein eigener Daemon-Loop, robust bei Neustart; die Druck-Logik bleibt eine testbare Python-Funktion |
| Web-UI | Flask, serverseitig gerendert, kein JavaScript nötig (nur für Flicker-Animation) | einfach, barrierearm, läuft auf alten Handys |
| Hotspot | NetworkManager (`nmcli` Hotspot, `ipv4.method shared`) + DNS-Umleitung über `/etc/NetworkManager/dnsmasq-shared.d/` → Captive-Portal | kein hostapd/eigener dnsmasq nötig, NM ist im Image schon drin |
| Lizenz | Apache-2.0 (python-fints ist LGPL-3.0 und wird nur als Abhängigkeit installiert, nicht eingebettet) | Vorgabe des Nutzers |

### Geheimnisse – Abweichung von „Python-Keyring“ (Begründung)

Die Box muss unbeaufsichtigt abrufen, also muss der Schlüssel auf der Box liegen.
Ein Keyring auf einer verschlüsselten Datei hätte das Passwort dafür ebenfalls auf
der SD-Karte – das schützt bei Diebstahl der Karte nicht.

Vorschlag: **AES-256-GCM-Datei `/var/lib/auszugsdruck/secrets.bin` (0600), Schlüssel
abgeleitet (HKDF) aus dem gerätegebundenen OTP-Schlüssel des Pi 4/5 (BCM2711/2712)**
(`rpi-otp-private-key`, wird beim ersten Start einmalig erzeugt). Folge: Die SD-Karte
allein ist wertlos; Nutzerkennung, PIN und der FinTS-Client-Zustand lassen sich nur
auf genau diesem Pi entschlüsseln. Fehlt OTP (Pi 3B+, Zero 2 W, Test), Fallback auf eine
Schlüsseldatei mit Warnung im Status. Bibliothek: `cryptography` (Debian-Paket).

## 1. Repo-Struktur

```
auszugsdruck-box/
├── README.md  LICENSE  pyproject.toml  .github/workflows/{ci.yml,release.yml}
├── common/            # gemeinsam: config.py, status.py, secrets.py, paths.py
├── sync/              # fints_client.py, run.py (Einstieg), store.py (SQLite)
├── printer/           # discover.py (ippfind/driverless/HPLIP), queue.py (Druck + Verschieben), run.py
├── assistant/         # app.py (Flask), steps/*.py, templates/, static/, network.py (nmcli), blz.py
│   └── data/blz.csv   # BLZ → Name, BIC, FinTS-URL (beim Build erzeugt, siehe 3a)
├── scripts/           # firstboot.sh, hotspot.sh, apply-config.sh, update.sh, reset-button.py (GPIO), led-status.py (Beispiel, nur doku)
│   └── systemd/       # *.service, *.timer, *.path
├── build/             # stage-auszugsdruck/ (pi-gen-Stage), config, fetch-blz.py
├── tests/             # pytest: blz, queue, flicker, sync (FinTS gemockt), status, secrets
└── docs/              # einrichtung.md, betrieb.md, sicherheit.md, fallback-hibiscus.md, roadmap.md, led-erweiterung.md
```

`common/` ist ein zusätzlicher Ordner, damit Konfiguration, Status und Geheimnisse
nicht dreifach vorkommen.

## 2. Öffentliche Formate

### `/etc/auszugsdruck/config.yaml` (root:auszugsdruck, 0640, **keine Geheimnisse**)

```yaml
version: 1
bank:
  blz: "12345678"
  name: "Sparkasse Musterstadt"
  fints_url: "https://banking-xx.s-fints-pt-xx.de/fints30"
  product_id: ""            # DK-Produktregistrierung; leer = Platzhalter, Abruf meldet Fehler
  accounts: []              # IBANs; leer = alle Konten
  tan_mechanism: "912"      # beim Setup gewähltes Sicherheitsverfahren
  tan_medium: ""            # z. B. Name des TAN-Generators
sync:
  schedule: "*-*-* 08:30:00"   # systemd OnCalendar
printer:
  queue: "auszugsbox"          # CUPS-Queue
  uri: "ipp://192.168.178.20/ipp/print"
  driver: "everywhere"         # everywhere | hplip
reset_button:
  gpio: 17                     # BCM-Nummer; Taste beim Einschalten 5 s halten → Assistent/Hotspot
admin:
  password_hash: ""            # scrypt-Hash, nie Klartext
  ssh_enabled: false
```

### Geheimnisse `/var/lib/auszugsdruck/secrets.bin` (0600, verschlüsselt, s. o.)
Inhalt (entschlüsselt, nur im Speicher): `{user_id, pin, customer_id, fints_state}`.

### Status-Store `/var/lib/auszugsdruck/state.db` (SQLite)
`processed(id TEXT PRIMARY KEY, account, kind, period, fetched_at, printed_at)` –
`id` = Hash aus IBAN + Auszugsjahr + Auszugsnummer.

### Statusdateien `/var/lib/auszugsdruck/status/{network,sync,printer}.json`
Jede Komponente schreibt nur ihre eigene Datei (atomar: temp + rename) → keine Schreibkonflikte.
```json
{"state": "ok", "message": "Alles gut", "updated": "2026-12-03T08:31:02+01:00", "detail": {}}
```
`state` ∈ `ok | no_wifi | bank_unreachable | tan_required | no_printer | setup`.
Der Assistent zeigt den schlimmsten Zustand (`setup` vor allen anderen).
`tan_required` ist neu: PSD2 verlangt alle 90–180 Tage eine erneute TAN; die Box muss das melden.

### Verzeichnisse
`/var/lib/auszugsdruck/queue/` (neue PDFs) → `/var/lib/auszugsdruck/gedruckt/JJJJ-MM/`.

## 3. Ablauf

1. **Erststart** ohne `config.yaml` → `auszugsdruck-firstboot.service`: OTP-Schlüssel anlegen, WLAN scannen und Liste merken (Scan bei laufendem Hotspot ist eingeschränkt), Hotspot `Auszugsbox-Setup` starten, Assistent auf Port 80.
2. **Assistent** (eine Seite pro Schritt): a) Bank b) Zugang c) TAN d) WLAN e) Drucker + Testseite f) erste Synchronisierung.
3. **Abschluss**: Konfiguration schreiben, Hotspot aus, Haushalts-WLAN an, Timer + `.path` aktivieren.
4. **Betrieb**: Timer → `sync.run` → PDFs in `queue/` → `.path` → `printer.run` → `lpr` → `gedruckt/`. Drucker weg → PDF bleibt, `printer.json = no_printer`, Retry-Timer versucht es erneut.
5. **Wiederaufruf**: Statusseite im LAN (`http://auszugsbox.local`), Admin-Bereich mit eigenem Passwort (Assistent neu, SSH an/aus, neue TAN-Freischaltung). Zusätzlich GPIO-Taste als Notfall-Reset (auch wenn das Admin-Passwort vergessen ist): beim Einschalten 5 s gedrückt → Hotspot + Assistent; die Bankdaten bleiben erhalten, bis der Assistent neu durchlaufen ist.

### 3a) BLZ-Verzeichnis
Bundesbank-Bankleitzahlendatei (öffentlich) liefert Name/BIC, aber **keine FinTS-URLs**.
Die FinTS-URLs kommen aus der `blz.properties` von HBCI4Java (LGPL, öffentlich auf GitHub).
`build/fetch-blz.py` führt beides beim Build zu `assistant/data/blz.csv` zusammen; ein
Die LGPL-Datei wird **nicht** ins Repo eingecheckt (Apache-2.0), nur beim Build geladen; Tests nutzen eine kleine selbst geschriebene Beispieldatei. Keine URL → freundliche Meldung „Ihre Bank
unterstützt das leider nicht“. Nach der Anmeldung (Schritt c) prüft die Box zusätzlich,
ob die Bank elektronische Kontoauszüge (HKEKA) anbietet; wenn nicht: gleiche freundliche Meldung.

### 3c) TAN
- chipTAN optisch: `fints.hhd.flicker.parse()` → Flicker-Animation im Browser (Canvas, Geschwindigkeit/Größe einstellbar) **und** daneben die manuelle Anleitung („Taste TAN drücken, Startcode 1234567 eingeben, …“).
- Hinweisbox „Vertrauensperson hinzuziehen“ als eigener Modus mit kurzer Erklärung.
- chipTAN-QR / photoTAN: Grafik aus der Bankantwort (`challenge_matrix`) als Bild anzeigen.
- pushTAN / App-Freigabe (decoupled): Warteseite „Bitte in der App bestätigen“, prüft automatisch weiter.
- Andere Verfahren (z. B. smsTAN): Text-Challenge + TAN-Feld.
- Liste der Verfahren kommt aus der Bankantwort; vorausgewählt ist chipTAN, sonst das erste angebotene.

## 4. Sicherheit
- nftables: eingehend nur Port 80 (und 22, wenn SSH an ist) aus privaten Netzen, mDNS, DHCP/DNS im Hotspot; ausgehend erlaubt (Bank, Drucker, NTP, Sicherheitsupdates).
- SSH aus (`ENABLE_SSH=0`), nur über Admin-Aktion einschaltbar. Erster Benutzer mit gesperrtem Passwort.
- Keine Cloud, keine Fernwartung, keine Telemetrie. Updates nur über neues Image (Doku) bzw. `scripts/update.sh` lokal.
- Logging: eigener `logging.Filter`, der PIN/TAN-Werte schwärzt; PIN/TAN werden nie geloggt oder in Formular-Fehlerseiten zurückgegeben. Test dafür.
- **Nur lesend**: `sync/` ruft ausschließlich `get_sepa_accounts`, `get_statements`, `get_statement` auf. Ein Test prüft per AST, dass im Repo keine Aufrufe von `simple_sepa_transfer`, `sepa_transfer`, `sepa_debit`, `add_payment` o. Ä. vorkommen.
- Verschlüsselung der Systempartition: nur dokumentiert (`docs/sicherheit.md`, Folgeaufgabe).

## 5. Tests & CI
- `ci.yml` (Push/PR): ruff + pytest. Tests: BLZ-Auflösung, Queue-Logik (Drucker ok / weg / defekte Datei), Flicker-Dekodierung (bekannte Testvektoren), Sync mit gemocktem `FinTS3PinTanClient` (keine Bankverbindung), Status-Aggregation, Secrets-Roundtrip, Log-Filter, „kein Zahlungsaufruf“-Test.
- `release.yml` (Tag `v*`): pi-gen-Build → `.img.xz` gezippt → GitHub Release.
  Hinweis: Build dauert ca. 45–90 min; bei privatem Repo zählen die Actions-Minuten.

## 6. Bau-Reihenfolge (ein Commit + Push pro Modul) und Agenten

| # | Modul | Umsetzung | Review |
|---|---|---|---|
| 1 | Repo-Gerüst, `common/`, CI, Lizenz | ecc:tdd-guide | ecc:python-reviewer |
| 2 | `sync/` | ecc:tdd-guide | ecc:security-reviewer + Secrets & Credential Hygiene Engineer |
| 3 | `printer/` | ecc:tdd-guide | ecc:python-reviewer |
| 4 | `assistant/` | Frontend Developer (agency) | Accessibility Auditor (agency) + ecc:security-reviewer |
| 5 | `scripts/` + systemd + Hotspot | DevOps Automator (agency) | ecc:code-reviewer |
| 6 | `build/` + Release-Workflow | DevOps Automator (agency) | ecc:code-reviewer |
| 7 | README + `docs/` (einfache Sprache) | Technical Writer (agency) | – |

Agenten laufen nacheinander (jedes Modul baut auf dem vorigen auf).

## 7. Nicht im Umfang (bewusst)
Hibiscus-Fallback als Code, selbst erzeugte Umsatzlisten, LED-Anzeige (nur Beispielskript + Doku), Partitionsverschlüsselung,
Auto-Update über Internet, mehrere Banken gleichzeitig, HTTPS im LAN.

## 8. Nachtrag beim Bau (03.12.2026)

### Reihenfolge der Assistenten-Schritte: WLAN zuerst
Im Hotspot-Modus hat die Box kein Internet und sieht den Haushaltsdrucker nicht (der WLAN-Chip
kann nicht zuverlässig gleichzeitig Hotspot und Client sein). Deshalb:
1. **Hotspot-Phase**: nur Schritt „WLAN“ (Scan-Liste + Passwort). Die Box testet die Verbindung
   (Hotspot kurz aus → Client verbinden → IP merken → zurück in den Hotspot) und zeigt dann
   „Verbunden! Weiter unter http://auszugsbox.local (oder http://<IP>)“. Falsches Passwort → Fehlermeldung, nochmal.
   Danach endgültig umschalten; das Handy kehrt ins Haushalts-WLAN zurück.
2. **Heimnetz-Phase** (unter `http://auszugsbox.local`, weiter im Setup-Modus): Bank → Zugang → TAN →
   Drucker + Testseite → Admin-Passwort festlegen → erste Synchronisierung + Erfolgsmeldung.
Ist beim Erststart schon ein LAN-Kabel mit Internet angeschlossen (firstboot wartet bis 30 s),
entfällt die Hotspot-Phase. Der Assistent beginnt dann im Heimnetz trotzdem mit Schritt „WLAN“
(Ersatz, falls das Kabel fehlt; Handy und Kabel bleiben verbunden). „Ich habe kein WLAN“ speichert
`network.wifi: none` (Admin-Bereich: „Kein WLAN-Rückfall“, Statusseite: „Sicherheit: mittel“). Nach der Hotspot-Phase wird der Schritt
übersprungen (die Bewertung liegt in `/var/lib/auszugsdruck/network.json` bis zum Abschluss).
Im Admin-Bereich ändert „WLAN ändern“ das WLAN im Heimnetz. `config.yaml` speichert nur die
Bewertung (`network.wifi_type`, `wifi_psk`: gut/mittel/schwach), nie das Passwort;
`assistant/security.py` zeigt daraus plus Live-Fakten die Sicherheitsampel.

### Rechte-Trennung: Root-Helfer
Der Assistent läuft als Benutzer `auszugsdruck` (Gruppe `lpadmin`, Port 80 über
`AmbientCapabilities=CAP_NET_BIND_SERVICE`, Server: waitress). Alles, was Root braucht, geht über
**`sudo -n /usr/local/lib/auszugsdruck/helper <aktion> [arg]`** (sudoers erlaubt nur dieses Skript, Modul 5):

| Aktion | Wirkung |
|---|---|
| `wifi-scan` | JSON-Liste `[{"ssid","signal","security"}]` auf stdout (aus Cache, wenn Hotspot läuft) |
| `wifi-test <ssid>` | PSK von stdin; verbinden, IP auf stdout; Exit≠0 bei Fehler. Läuft der Hotspot, geht er dafür aus und danach wieder an; am Kabel bleibt alles, wie es ist |
| `wifi-connect <ssid>` | PSK von stdin; Profil „haushalt“ mit Autoconnect speichern und verbinden; Hotspot (falls an) aus, Kabel bleibt unberührt |
| `hotspot-on` / `hotspot-off` | Hotspot „Auszugsbox-Setup“ an/aus; `hotspot-on` legt den Marker `/run/auszugsdruck/hotspot-active` an, `hotspot-off` löscht ihn (daran erkennt der Assistent die Hotspot-Phase); dazu DHCP/DNS in der nft-Kette `hotspot` öffnen bzw. leeren |
| `apply` | liest config.yaml: Timer-Zeitplan setzen, Timer + Path-Unit aktivieren, SSH gemäß `admin.ssh_enabled`, Setup-Flag löschen, Hotspot aus |
| `setup-mode` | nur Setup-Flag `/var/lib/auszugsdruck/setup-mode` (Inhalt `admin`) setzen, **kein** Hotspot (Admin-Aktion „Assistent neu“: läuft im Heimnetz, beginnt bei „Bank“, mit Admin-Login) |
| `reboot` | Neustart |

Setup-Modus aktiv ⇔ keine `config.yaml` **oder** Datei `/var/lib/auszugsdruck/setup-mode` existiert
und ist jung genug: Inhalt `admin`/`wizard` 2 h, `button` (Reset-Taste, von firstboot gesetzt) 24 h.
Hotspot nur bei `button` oder ohne `config.yaml`, wenn die Box offline ist (eine eingerichtete Box ohne Netz zeigt „WLAN fehlt“, auch bei `admin`); bei `button` öffnet sich der Assistent ohne Login.
Admin-Passwort mindestens 10 Zeichen.

### Produkt-ID und Geräteschlüssel
- **Produkt-ID**: nicht in `/etc/auszugsdruck/product.env` (für den Dienstbenutzer beschreibbar →
  LD_PRELOAD-Einschleusung), sondern `AUSZUGSDRUCK_PRODUCT_ID=…` in `/etc/default/auszugsdruck`
  (root:root 0644, `EnvironmentFile=` von Assistent und Sync). Quelle: GitHub-Secret
  `FINTS_PRODUCT_ID`; Tag-Builds brechen ohne ab. Kein Geheimnis (aus dem Abbild lesbar).
- **Geräteschlüssel**: Der Dienstbenutzer kann den OTP nicht lesen. firstboot.sh (root) leitet bei
  jedem Start `HMAC-SHA256(OTP, "auszugsdruck secrets v1")` nach `/run/auszugsdruck/device.key`
  ab (tmpfs, root:auszugsdruck 0640); `common/secrets.py` macht daraus per HKDF den AES-Schlüssel.
  Auf einem Pi 4/5 ohne device.key verweigert die Box den Ersatzschlüssel `secret.key`.
Die Konfigurationsdatei schreibt der Assistent selbst (`/etc/auszugsdruck/` gehört `root:auszugsdruck`, 0770).
