# Sicherheit der Auszugsdruck-Box

Diese Seite erklärt, wovor die Box schützt, wie sie das tut und wo die Grenzen sind.
Sie richtet sich an Vertrauenspersonen und Fachleute.

## Was geschützt werden muss

- **Zugangsdaten:** Anmeldename, PIN und die gespeicherte Bank-Sitzung (FinTS-Zustand).
  Mit Anmeldename und PIN allein kann niemand überweisen; dafür braucht es immer eine TAN.
  Trotzdem darf niemand sie lesen.
- **Kontoauszüge:** Sie zeigen Kontostand und Umsätze.
- **Das Heimnetz:** Die Box darf kein Einfallstor sein.

## Wovor die Box schützt (Bedrohungsmodell)

Ein Bedrohungsmodell beschreibt, wer angreifen könnte und wie.

| Bedrohung | Schutz |
|---|---|
| Jemand stiehlt die Speicherkarte, findet eine weggeworfene Karte oder kopiert ihren Inhalt | PIN, Anmeldename und Bank-Sitzung sind mit einem Schlüssel aus dem Chip des Raspberry Pi 4 oder 5 verschlüsselt. Ohne genau diesen Pi sind sie nicht lesbar. (Nicht auf Pi 3B+ und Zero 2 W, siehe unten.) (Andere Daten auf der Karte schon, siehe unten.) |
| Ein Fehler im Programm löst eine Zahlung aus | Die Box enthält keine Zahlungsfunktion. Ein Test verhindert, dass jemand eine einbaut. |
| Jemand im Heimnetz will Einstellungen ändern | Admin-Bereich mit Passwort, Sperre nach falschen Versuchen. |
| Ein Angreifer aus dem Internet | Die Firewall nimmt nur Verbindungen aus privaten Netzen an. Die Box ist kein Router. |
| Eine Webseite im Browser greift die Box an | Schutz gegen CSRF und DNS-Rebinding (siehe unten). |
| PIN landet in einer Protokolldatei | Protokoll-Filter schwärzt PIN, TAN und Passwörter. |
| Jemand rät die PIN, die Bank sperrt den Zugang | Nach einer abgelehnten Anmeldung versucht die Box es nicht automatisch noch einmal. |

## Maßnahmen im Einzelnen

### Nur lesend

Der Abruf (`sync/`) nutzt aus python-fints nur `get_sepa_accounts`, `get_statements` und
`get_statement`. Der Test `tests/test_readonly.py` durchsucht den Programmcode
(`common`, `sync`, `printer`, `assistant`) und schlägt fehl, wenn dort Aufrufe wie
`simple_sepa_transfer`, `sepa_debit`, `add_payment` oder Namen mit `sepa_` bzw. `transfer`
vorkommen. Bei jedem Push läuft dieser Test in der CI (automatische Prüfung auf GitHub).

### Verschlüsselte Zugangsdaten

Die Zugangsdaten liegen in `/var/lib/auszugsdruck/secrets.bin` (nur für den Dienstbenutzer
lesbar, Rechte 0600). Verschlüsselt wird mit AES-256-GCM.

OTP heißt „one-time programmable“: ein kleiner Speicher im Chip des Raspberry Pi 4 und 5 (BCM2711 und BCM2712, auch 400, 500, CM4, CM5), den man nur
einmal beschreiben kann. Beim ersten Start schreibt `firstboot.sh` dort einen zufälligen
Schlüssel hinein (`rpi-otp-private-key`). Das lässt sich nicht rückgängig machen.

**Woher der Schlüssel kommt**, in dieser Reihenfolge:

1. **OTP** auf Raspberry Pi 4 und 5 (mit Raspberry Pi OS, also dem Abbild).
2. **TPM 2.0** auf anderen Rechnern und VMs ([installation-debian.md](installation-debian.md)):
   `firstboot.sh` erzeugt einmal einen zufälligen Schlüssel, bindet ihn mit
   `systemd-creds --with-key=tpm2` an das TPM und legt ihn in
   `/var/lib/auszugsdruck-key/device.cred` (nur root). Bei jedem Start entschlüsselt root ihn
   und leitet daraus den Geräteschlüssel ab, wie beim OTP. In einer VM liegt der Zustand des
   vTPM auf dem Host: Wer den Host verwaltet, kann alles lesen.
3. **Schlüsseldatei** auf der Karte oder Platte, wenn es weder OTP noch TPM gibt (siehe
   „Ersatzschlüssel“ unten). Die Statusseite zeigt dann einen Hinweis.

Bei **jedem** Start liest root den OTP-Schlüssel, leitet daraus einen Geräteschlüssel ab
(HMAC-SHA256) und legt ihn in `/run/auszugsdruck/device.key` (Rechte 0640, Gruppe
`auszugsdruck`). `/run` liegt nur im Arbeitsspeicher, nie auf der Karte. Der Dienstbenutzer kann
den OTP-Speicher selbst nicht lesen. Aus dem Geräteschlüssel macht die Box mit HKDF den
AES-Schlüssel.

**Wovor das schützt:** Wer nur die Speicherkarte hat (gestohlen, verloren, weggeworfen oder eine
Kopie davon), kann PIN, Anmeldenamen und Bank-Sitzung nicht lesen.

**Wovor das nicht schützt:**

- **Programm, das als Dienstbenutzer läuft:** Die Weboberfläche und der Abruf laufen als
  `auszugsdruck` und dürfen den Geräteschlüssel lesen. Ein Fehler in der Weboberfläche kann
  also die PIN entschlüsseln.
- **Diebstahl der ganzen Box:** Pi und Karte zusammen starten ganz normal und entschlüsseln
  die Daten selbst.
- **Veränderte Karte („evil maid“):** Wer die Karte kurz herausnimmt, verändert und wieder
  einsteckt, kann beim nächsten Start mitlesen. Tipp: ein Siegel-Aufkleber über den
  Kartenschlitz, der beim Herausziehen sichtbar reißt.

**Warum nicht Python-Keyring?** Die Box muss jeden Morgen ohne Menschen abrufen. Also muss sie
die PIN selbst entschlüsseln können. Ein Keyring auf einer verschlüsselten Datei bräuchte
dafür ein Passwort, und das läge wieder auf der Speicherkarte. Folge der OTP-Lösung: Die Daten
lassen sich nur auf genau diesem Pi entschlüsseln. Eine Sicherung auf ein anderes Gerät ist
nicht möglich (siehe [betrieb.md](betrieb.md#sicherung)).

**Ersatzschlüssel nur auf Geräten ohne OTP-Schlüssel:** Auf Raspberry Pi 4 und 5 (und
Varianten) verweigert die Box eine Schlüsseldatei auf der Karte. Fehlt dort der
Geräteschlüssel, speichert sie keine Zugangsdaten („Geräteschlüssel nicht lesbar“). Auf
Geräten ohne OTP und ohne TPM (Pi 3B+, Zero 2 W, Rechner oder VM ohne TPM) erzeugt sie eine
zufällige Schlüsseldatei `/var/lib/auszugsdruck/secret.key` (0600). Die Box funktioniert dann,
aber das Versprechen „die Karte allein ist wertlos“ gilt **nicht**: Wer die Karte hat, hat
auch die Schlüsseldatei und kann PIN und Bank-Sitzung entschlüsseln. Die Statusseite zeigt
einen Hinweis. Wer die Box nutzen will, sollte dort einen Pi 4 oder 5 nehmen.

**Unverschlüsselt auf der Karte** liegen: die gedruckten Auszüge als PDF (`gedruckt/`, werden
nach 90 Tagen gelöscht), die Liste der abgerufenen Auszüge (`state.db`), IBAN und Bank in
`/etc/auszugsdruck/config.yaml` und das Heim-WLAN-Passwort (NetworkManager-Datei in
`/etc/NetworkManager/system-connections/`, nur für root lesbar). `config.yaml` enthält vom WLAN
nur die Bewertung (Art der Verschlüsselung, Stärke des Passworts), nie das Passwort.

Die Konfiguration enthält keine PIN. Das Admin-Passwort steht dort nur als scrypt-Hash (eine
Einwegumrechnung; das Passwort lässt sich daraus nicht zurückgewinnen).

### FinTS-Produkt-ID

Die Produkt-ID steht in `/etc/default/auszugsdruck` (gehört root, der Dienstbenutzer kann sie
nicht ändern). Sie kommt beim Bau aus dem GitHub-Secret `FINTS_PRODUCT_ID`. Sie ist **kein
Geheimnis**: Jeder kann sie aus dem öffentlichen Abbild lesen. Bei einer Installation aus dem
Quellcode trägt der Betreiber seine eigene ID dort ein (`AUSZUGSDRUCK_PRODUCT_ID=…`, siehe
[installation-debian.md](installation-debian.md#produkt-id-für-fints)).

### Rechte-Trennung und Root-Helfer

Alle Dienste laufen als eigener Benutzer `auszugsdruck`, nicht als root (der Administrator mit
allen Rechten). Abruf und Druck laufen zusätzlich mit systemd-Schutz (`ProtectSystem=strict`,
`NoNewPrivileges=yes`, Schreibrecht nur auf `/var/lib/auszugsdruck`).

Was root braucht (WLAN, Hotspot, Zeitplan, SSH, Neustart), erledigt ein einziges Skript:
`/usr/local/lib/auszugsdruck/helper`. Die sudoers-Regel erlaubt dem Benutzer `auszugsdruck`
nur dieses Skript. Das Skript kennt nur feste Aktionen (`wifi-scan`, `wifi-test`,
`wifi-connect`, `hotspot-on`, `hotspot-off`, `apply`, `setup-mode`, `reboot`) und prüft jedes
Argument. Das WLAN-Passwort bekommt es über die Standardeingabe, nie als Befehlsargument,
damit andere Prozesse es nicht sehen.

**Schwäche:** Ein einziger Dienstbenutzer hält Weboberfläche und Zugangsdaten. Eine Trennung
in zwei Benutzer steht auf der [Roadmap](roadmap.md).

Der Assistent selbst darf `sudo` aufrufen. Deshalb hat er weniger systemd-Schutz als Abruf und
Druck.

### Netzwerk und Firewall (nftables)

Eingehend (alles andere wird verworfen):

- Port 80 und 443 (Weboberfläche, HTTPS) und Port 22 (SSH, nur wenn eingeschaltet) nur aus privaten Netzen
  (10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, Link-Local, IPv6 ULA),
- mDNS (UDP 5353, für `auszugsbox.local`),
- im Setup-WLAN: DHCP und DNS, **nur solange es läuft**. `hotspot-on` lädt diese Regeln
  (`nftables-hotspot.nft`) in die Kette `hotspot`, `hotspot-off` leert sie. Nach der Einrichtung
  ist die Kette leer.

Achtung: `systemctl reload nftables` (auch `update.sh`) lädt die ganze Firewall neu und leert
dabei die Kette `hotspot`. Läuft gerade die Einrichtung über das Setup-WLAN, bekommen Handys
dann keine Adresse mehr, bis der Hotspot neu startet (nach einer WLAN-Prüfung oder einem
Neustart).

Weiterleiten ist verboten: Die Box verbindet das Setup-WLAN nicht mit dem Internet.

Ausgehend sperrt die Firewall nichts. Die Box selbst verbindet sich nur mit:

- der Bank (FinTS über HTTPS). Die Box nimmt nur geprüfte `https://`-Adressen mit öffentlichem
  Namen und folgt keiner Weiterleitung, damit die PIN nicht woanders landet.
- dem Drucker. Meldet der Drucker eine verschlüsselte Verbindung (`ipps://`), nimmt die Box
  diese statt `ipp://`.
- einem Zeitserver (NTP),
- den Sicherheits-Updates von Debian (`unattended-upgrades`, nur Sicherheits-Updates, kein
  automatischer Neustart). Kernel und Firmware von Raspberry Pi werden **nicht** automatisch
  aktualisiert; dafür gibt es ein neues Abbild.

### Sicherheitsanzeige

Die Statusseite zeigt für alle ein Wort: **gut**, **mittel** oder **schwach**. Der Bereich für
Vertrauenspersonen zeigt die Einzelheiten und bei Bedarf „Was tun?“. Das schlechteste Ergebnis
bestimmt das Wort (`assistant/security.py`). Geprüft wird:

| Punkt | Woher | Bewertung |
|---|---|---|
| Verbindung jetzt (Kabel oder WLAN) | `nmcli device` | nur Anzeige |
| WLAN-Verschlüsselung | Liste der WLAN-Suche beim Eintragen | WPA3 oder WPA2 gut, veraltet (WPA/WEP) oder offen schwach. Von Hand eingetippte WLANs gelten als WPA2. |
| WLAN-Passwort | beim Eintippen bewertet; gespeichert wird nur die Bewertung | gut ab 20 Zeichen, oder ab 12 Zeichen mit 3 von 4 Zeichenarten; mittel ab 8 Zeichen; sonst schwach |
| Kein WLAN-Rückfall („Ich habe kein WLAN“) | `config.yaml` | mittel |
| Firewall | `systemctl is-active nftables` | an gut, sonst schwach |
| SSH | `config.yaml` | aus gut, an mittel |
| Offenes Setup-WLAN | Marker `/run/auszugsdruck/hotspot-active` | aus gut, an mittel |
| Drucker | Drucker-Adresse | `ipps://` oder USB gut, sonst mittel |
| Bank | fest | immer verschlüsselt (TLS) |
| Weboberfläche | HTTPS-Zustand (Zertifikat, nginx) | gut mit HTTPS, Hinweis ohne, schlecht bei kaputtem oder abgelaufenem Zertifikat |
| Geräte im Netz | ARP-Tabelle (`ip -4 neigh`) | nur Anzeige: Geräte, die die Box zuletzt gesehen hat |

Die Box sucht nicht aktiv im Netz (kein Scan). Sie liest nur, was sie ohnehin weiß. Ein
Netzwerkdrucker ohne `ipps` ergibt deshalb schon „mittel“.

### Weboberfläche

- Schutz gegen CSRF (fremde Webseiten können keine Formulare an die Box schicken).
- Schutz gegen DNS-Rebinding: Im Heimnetz antwortet die Box nur auf `auszugsbox.local`,
  `auszugsbox`, eine IP-Adresse oder den Namen ihres HTTPS-Zertifikats.
- **HTTPS (optional, empfohlen):** Zertifikat von Let's Encrypt über DNS-01 (lego), siehe
  [betrieb.md](betrieb.md#https-einrichten). Nach dem ersten Aufruf über https leitet HTTP
  um, Formulare (Passwort, PIN) über HTTP werden abgelehnt, HSTS ist gesetzt, mindestens TLS 1.2,
  Cookies mit `Secure`. Ausnahmen: Einrichtungs-WLAN und Reset-Taste. Den DNS-Token sieht nur
  root (`/etc/auszugsdruck-tls/privat`, nicht im Verzeichnis des Dienstbenutzers); er geht nur
  über stdin an den Helfer und nur als Umgebungsvariable an lego.
- **nginx vorne:** Port 80 und 443 bedient nginx; der Assistent lauscht nur auf
  `127.0.0.1:8080` und braucht kein Recht auf niedrige Ports. TLS (mindestens 1.2, HTTP/2) macht
  nginx mit `live/pair.pem` (Schlüssel und Kette in einer Datei, atomar ersetzt). Den
  443-Block (`/etc/nginx/auszugsdruck/https.conf`) schreibt der Root-Helfer nur, wenn das
  Zertifikat gültig ist und `nginx -t` es annimmt; vor jedem Start von nginx prüft er das
  erneut (Drop-in `nginx.service.d/auszugsdruck.conf`). Ein kaputtes oder abgelaufenes
  Zertifikat nimmt also nur 443 weg, nie Port 80. nginx überschreibt `X-Forwarded-For` und
  `X-Forwarded-Proto`; der Assistent glaubt ihnen nur von 127.0.0.1 (waitress
  `trusted_proxy`).
- Strenge Content-Security-Policy, Cookies nur für die Box (`SameSite=Strict`, `HttpOnly`).
- Admin-Passwort: mindestens 10 Zeichen. Anmeldung: 5 Fehlversuche je Adresse → 5 Minuten
  Sperre; höchstens 50 Fehlversuche pro Stunde insgesamt.
- PIN und WLAN-Passwort liegen während der Einrichtung nur im Arbeitsspeicher und werden nach
  15 Minuten Untätigkeit verworfen.
- Einen schon eingerichteten Assistenten öffnet nur, wer das Admin-Passwort kennt oder die
  Reset-Taste beim Einschalten drückt (körperlich anwesend ist). Der Merker dafür verfällt
  nach 2 Stunden (Admin) bzw. 24 Stunden (Reset-Taste).

### Keine Cloud, keine Fernwartung

Die Box sendet keine Telemetrie und hat keinen Fernzugang. Raspberry Pi Connect und cloud-init
werden beim Bau entfernt. SSH ist aus; `sshswitch` ist gesperrt (maskiert), eine Datei `ssh` auf
der Boot-Partition schaltet SSH also **nicht** ein. Der vom Bau angelegte Benutzer `auszugsbox`
hat ein gesperrtes Passwort. Programm-Updates gibt es nur über ein neues Abbild oder
`scripts/update.sh` (lokal). `update.sh` nimmt ein Archiv nur mit passender Prüfsumme
`<archiv>.sha256` an, einen Ordner nur, wenn er root gehört, für niemanden sonst beschreibbar ist
und keine symbolischen Links enthält. Danach lädt es die Firewall neu.

### Lieferkette

- Bankliste (FinTS-Adressen) von HBCI4Java: auf einen Commit und eine SHA-256-Prüfsumme
  festgelegt (`build/fetch-blz.py`). Die Adressen entscheiden, wohin die PIN geht.
- Python-Pakete: aus Debian oder mit Hash aus `requirements.lock` (`pip --require-hashes`).
- GitHub Actions auf Commits festgelegt; pi-gen selbst nur auf den Zweig `arm64`.
- Jedes Release hat `SHA256SUMS` als eigene Datei und einen Herkunftsnachweis von GitHub
  (build provenance attestation). Prüfen:

  ```bash
  gh attestation verify auszugsdruck-box-kontoauszug-vX.Y.Z.zip -R b3nb0x/RPi-Helper
  unzip auszugsdruck-box-kontoauszug-vX.Y.Z.zip
  sha256sum -c SHA256SUMS
  ```

- v0.1.0 ist ohne Produkt-ID erschienen und als Vorabversion (pre-release) markiert: nicht
  nutzbar.

### Protokolle

Ein Filter in `common/logsafe.py` schwärzt in jeder Protokollzeile alles nach den Wörtern
„pin“, „tan“ oder „passw…“. PIN und TAN werden auch nie in Fehlerseiten zurückgegeben.
Ein Test (`tests/test_logsafe.py`) prüft das.

## Bekannte Grenzen

- **Offenes Setup-WLAN:** „Auszugsbox-Setup“ hat kein Passwort. Wer in der Nähe ist, kann sich
  während der Einrichtung verbinden und das Heim-WLAN-Passwort mitlesen. Die erste Einrichtung
  ist ungeschützt. Bankdaten gehen nie über dieses WLAN. Abhilfe: Schritt 1 kurz halten oder
  LAN-Kabel benutzen. Eine eingerichtete Box öffnet das Setup-WLAN nur nach der Reset-Taste, nie
  von selbst, wenn das Netz fehlt.
- **HTTPS nur nach Einrichtung:** Ohne Zertifikat (Standard, und immer bei der ersten
  Einrichtung) ist die Verbindung zwischen Handy und Box unverschlüsselt. Jedes Gerät im
  Heimnetz könnte PIN und Admin-Passwort mitlesen. Richten Sie HTTPS ein
  ([betrieb.md](betrieb.md#https-einrichten)). Auch danach bleiben Einrichtungs-WLAN und
  Reset-Taste unverschlüsselt, und der allererste Aufruf von http://auszugsbox.local kann
  umgelenkt werden, bis der Browser die sichere Adresse kennt (HSTS).
- **DNS-Token bei der Einrichtung:** Der erste Token geht zwangsläufig noch unverschlüsselt
  an die Box. Wer ihn mitliest, kann Zertifikate für den Namen ausstellen lassen. Nach der
  Einrichtung über die sichere Adresse anmelden und dort „Zertifikat holen“ mit einem **neuen
  Token** wiederholen, den alten beim Anbieter löschen. Beim Ausschalten von HTTPS den Token
  ebenfalls beim Anbieter löschen.
- **Umstellung nur durch den Besitzer:** Erst eine Anmeldung über https://&lt;Name&gt; schaltet
  auf „nur noch verschlüsselt“. Startet HTTPS nicht (Schlüssel kaputt, Port belegt) oder ist das
  Zertifikat abgelaufen, bleibt bzw. wird die Box wieder per HTTP erreichbar, damit sich
  niemand aussperrt; die Sicherheitsanzeige steht dann auf Rot.
- **Erste Einrichtung ohne Passwort:** Bis das Admin-Passwort gesetzt ist, kann jeder im Heimnetz
  den Assistenten öffnen.
- **Drucker per mDNS-Name:** Die Box merkt sich den Drucker unter seinem Netzwerknamen, nicht
  unter seiner IP-Adresse. So druckt sie weiter, wenn der Router dem Drucker eine neue Adresse
  gibt. Dafür könnte sich ein anderes Gerät im Heimnetz als Drucker ausgeben und Auszüge
  erhalten.
- **Ein Dienstbenutzer für alles:** Weboberfläche und Zugangsdaten teilen sich den Benutzer
  `auszugsdruck` (siehe oben).
- **Wer die Box hat, hat die Daten:** Wer das ganze Gerät mitnimmt, kann es starten. Ohne TAN
  kann damit aber niemand überweisen, und die Box hat ohnehin keine Zahlungsfunktion.
- **Veränderte Karte:** siehe oben (Siegel über den Kartenschlitz).
- **Systempartition unverschlüsselt:** siehe nächster Abschnitt.

## Folgeaufgabe: Verschlüsselung der Systempartition

Bisher ist nur `secrets.bin` verschlüsselt. Konfiguration, Statusdateien, WLAN-Passwort und
**die gedruckten Auszüge in `gedruckt/`** liegen unverschlüsselt auf der Karte. Wer die Karte
ausliest, sieht also Bankname, IBAN und die PDF-Auszüge, aber nicht die PIN.

Warum ist das noch nicht umgesetzt?

- Die Box muss nach einem Stromausfall **ohne Eingabe** wieder starten. Eine verschlüsselte
  Partition bräuchte ein Passwort beim Start, oder den Schlüssel automatisch aus dem
  OTP-Speicher in einer frühen Startphase (initramfs). Das ist auf dem Pi 4 und 5 möglich, aber
  aufwendig und schwer zu testen.
- Ein Fehler dabei macht die Box unbrauchbar. Gerade für Menschen ohne Technikwissen ist das
  schlimmer als das Risiko.
- Das pi-gen-Abbild müsste dafür beim ersten Start die Partition umbauen.

Schon umgesetzt: Gedruckte Auszüge werden nach 90 Tagen gelöscht. Später denkbar: sie
ebenfalls mit dem Geräteschlüssel verschlüsseln. Siehe [roadmap.md](roadmap.md).
