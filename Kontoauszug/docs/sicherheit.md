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
| Jemand stiehlt die Speicherkarte oder liest sie aus | Zugangsdaten sind mit einem Schlüssel verschlüsselt, der fest im Raspberry Pi 5 steckt. Die Karte allein ist wertlos. |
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
lesbar, Rechte 0600). Verschlüsselt wird mit AES-256-GCM. Den Schlüssel leitet die Box mit
HKDF aus dem **OTP-Schlüssel des Raspberry Pi 5** ab.

OTP heißt „one-time programmable“: ein kleiner Speicher im Chip, den man nur einmal
beschreiben kann. Beim ersten Start schreibt `firstboot.sh` dort einen zufälligen Schlüssel
hinein (`rpi-otp-private-key`). Das lässt sich nicht rückgängig machen. Der Schlüssel verlässt
den Pi nie und liegt nicht auf der Speicherkarte.

**Warum nicht Python-Keyring?** Die Box muss jeden Morgen ohne Menschen abrufen. Also muss sie
die PIN selbst entschlüsseln können. Ein Keyring auf einer verschlüsselten Datei bräuchte
dafür ein Passwort, und das läge wieder auf der Speicherkarte. Bei Diebstahl der Karte hätte der
Dieb beides. Der OTP-Schlüssel dagegen bleibt im Gerät. Folge: Die Daten lassen sich nur auf
genau diesem Pi entschlüsseln. Eine Sicherung auf ein anderes Gerät ist deshalb nicht möglich
(siehe [betrieb.md](betrieb.md#sicherung)).

**Ersatzschlüssel ohne Pi 5:** Fehlt der OTP-Schlüssel (älterer Pi, Testrechner), erzeugt die Box
eine zufällige Schlüsseldatei `/var/lib/auszugsdruck/secret.key` (0600). Dann schützt die
Verschlüsselung **nicht** gegen Diebstahl der Karte, weil Schlüssel und Daten zusammen auf der
Karte liegen. Hat die Box schon Zugangsdaten mit dieser Datei gespeichert, schreibt
`firstboot.sh` keinen OTP-Schlüssel mehr nach, damit die Daten lesbar bleiben.

Die Konfiguration `/etc/auszugsdruck/config.yaml` enthält keine Geheimnisse. Das Admin-Passwort
steht dort nur als scrypt-Hash (eine Einwegumrechnung; das Passwort lässt sich daraus nicht
zurückgewinnen).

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

Der Assistent selbst darf `sudo` aufrufen. Deshalb hat er weniger systemd-Schutz als Abruf und
Druck.

### Firewall (nftables)

- Eingehend nur: Port 80 (Weboberfläche) und Port 22 (SSH, nur wenn eingeschaltet), jeweils
  nur aus privaten Netzen (10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, Link-Local, IPv6 ULA).
- Dazu mDNS (für `auszugsbox.local`) und im Setup-WLAN DHCP und DNS.
- Weiterleiten ist verboten: Die Box verbindet das Setup-WLAN nicht mit dem Internet.
- Ausgehend ist alles erlaubt (Bank, Drucker, Zeitserver).

### Weboberfläche

- Schutz gegen CSRF (fremde Webseiten können keine Formulare an die Box schicken).
- Schutz gegen DNS-Rebinding: Im Heimnetz antwortet die Box nur auf `auszugsbox.local`,
  `auszugsbox` oder eine IP-Adresse.
- Strenge Content-Security-Policy, Cookies nur für die Box (`SameSite=Strict`, `HttpOnly`).
- Admin-Anmeldung: 5 Fehlversuche je Adresse → 5 Minuten Sperre; höchstens 50 Fehlversuche
  pro Stunde insgesamt.
- PIN und WLAN-Passwort liegen während der Einrichtung nur im Arbeitsspeicher und werden nach
  15 Minuten Untätigkeit verworfen.
- Einen schon eingerichteten Assistenten öffnet nur, wer das Admin-Passwort kennt oder die
  Reset-Taste beim Einschalten drückt (körperlich anwesend ist).

### Keine Cloud, keine Fernwartung

Die Box sendet keine Telemetrie und hat keinen Fernzugang. Raspberry Pi Connect wird beim Bau
entfernt. SSH ist aus. Der vom Bau angelegte Benutzer `auszugsbox` hat ein gesperrtes Passwort.
Updates gibt es nur über ein neues Abbild oder `scripts/update.sh` (lokal).

### Protokolle

Ein Filter in `common/logsafe.py` schwärzt in jeder Protokollzeile alles nach den Wörtern
„pin“, „tan“ oder „passw…“. PIN und TAN werden auch nie in Fehlerseiten zurückgegeben.
Ein Test (`tests/test_logsafe.py`) prüft das.

## Bekannte Grenzen

- **Offenes Setup-WLAN:** „Auszugsbox-Setup“ hat kein Passwort. Wer in der Nähe ist, kann sich
  während der Einrichtung verbinden und das Heim-WLAN-Passwort mitlesen. Bankdaten gehen nie
  über dieses WLAN. Abhilfe: Schritt 1 kurz halten oder LAN-Kabel benutzen.
- **Kein HTTPS im Heimnetz:** Die Verbindung zwischen Handy und Box ist unverschlüsselt. Wer das
  Heimnetz mitlesen kann, sieht PIN und Admin-Passwort bei der Eingabe. Im eigenen WLAN mit
  WPA2/WPA3 ist das Risiko gering.
- **Erste Einrichtung ohne Passwort:** Bis das Admin-Passwort gesetzt ist, kann jeder im Heimnetz
  den Assistenten öffnen.
- **Wer die Box hat, hat die Daten:** Wer das ganze Gerät (Pi mit Karte) mitnimmt, kann es
  starten. Die Box entschlüsselt die Zugangsdaten dann selbst. Ohne TAN kann damit aber niemand
  überweisen, und die Box hat ohnehin keine Zahlungsfunktion.
- **Systempartition unverschlüsselt:** siehe nächster Abschnitt.
- **Ersatzschlüssel:** Ohne Pi 5 (siehe oben) schützt die Verschlüsselung nicht gegen
  Kartendiebstahl.

## Folgeaufgabe: Verschlüsselung der Systempartition

Bisher ist nur `secrets.bin` verschlüsselt. Konfiguration, Statusdateien und **die gedruckten
Auszüge in `gedruckt/`** liegen unverschlüsselt auf der Karte. Wer die Karte ausliest, sieht
also Bankname, IBAN und die PDF-Auszüge, aber nicht die PIN.

Warum ist das noch nicht umgesetzt?

- Die Box muss nach einem Stromausfall **ohne Eingabe** wieder starten. Eine verschlüsselte
  Partition bräuchte ein Passwort beim Start, oder den Schlüssel automatisch aus dem
  OTP-Speicher in einer frühen Startphase (initramfs). Das ist auf dem Pi 5 möglich, aber
  aufwendig und schwer zu testen.
- Ein Fehler dabei macht die Box unbrauchbar. Gerade für Menschen ohne Technikwissen ist das
  schlimmer als das Risiko.
- Das pi-gen-Abbild müsste dafür beim ersten Start die Partition umbauen.

Einfachere Teilschritte für später: gedruckte Auszüge nach einiger Zeit löschen oder sie
ebenfalls mit dem Geräteschlüssel verschlüsseln. Siehe [roadmap.md](roadmap.md).
