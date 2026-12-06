# Betrieb der Auszugsdruck-Box

Diese Anleitung ist für die Vertrauensperson, die sich um die Box kümmert.
Die Einrichtung steht in [einrichtung.md](einrichtung.md).

## So arbeitet die Box

1. Jeden Tag um 8:30 Uhr (zufällig bis zu 5 Minuten später) startet ein Zeitplaner
   (systemd-Timer `auszugsdruck-sync.timer`) den Abruf. War die Box zu dieser Zeit aus,
   holt sie den Abruf nach dem Einschalten nach.
2. Der Abruf (`auszugsdruck-sync.service`) fragt die Bank nach neuen Kontoauszügen.
   Neue Auszüge legt er als PDF in die Warteschlange.
3. Sobald dort etwas Neues liegt, startet der Druck (`auszugsdruck-print.service`).
   Gedruckte Auszüge wandern ins Archiv und werden dort nach 90 Tagen gelöscht.
4. Ist der Drucker aus, bleibt der Auszug in der Warteschlange. Die Box versucht es alle
   15 Minuten wieder (`auszugsdruck-print-retry.timer`), auch nach einem Neustart.

Die Box merkt sich jeden abgerufenen Auszug. Jeder Auszug wird deshalb nur einmal gedruckt.
Beim allerersten Abruf druckt sie je Konto nur die 2 neuesten Auszüge; ältere überspringt sie.

## Die Statusseite

Öffnen Sie im Heimnetz **http://auszugsbox.local** (oder die Adresse der Box mit Zahlen).
Sie sehen:

- die wichtigste Meldung (Tabelle der Meldungen im [Readme](../Readme.md#im-alltag)),
- wann die Box zuletzt bei der Bank war,
- wann sie zuletzt gedruckt hat,
- wie viele Auszüge auf den Druck warten,
- „Sicherheit: gut“, „mittel“ oder „schwach“. Die Einzelheiten stehen im Bereich „Für
  Vertrauenspersonen“ (siehe [sicherheit.md](sicherheit.md#sicherheitsanzeige)).

Sind mehrere Dinge gestört, zeigt die Box das Wichtigste zuerst, in dieser Reihenfolge:
Einrichtung nötig, WLAN fehlt, Bank nicht erreichbar, Neue TAN nötig, Kein Drucker gefunden.

## Kabel und WLAN

- **Kabel jederzeit:** Ein LAN-Kabel zum Router können Sie auch später einstecken. Die Box nimmt
  dann das Kabel und behält das WLAN als Ersatz. Ziehen Sie das Kabel, arbeitet sie über das
  WLAN weiter (auf dem Pi über das Profil `kabel`, das `install.sh` anlegt).
- **Netz weg:** Eine eingerichtete Box öffnet **kein** Setup-WLAN, wenn das Netz fehlt. Die
  Statusseite (falls erreichbar) zeigt „WLAN fehlt“. Prüfen Sie Router und Kabel.
- **Neues WLAN:** Ist die Box noch erreichbar (zum Beispiel per Kabel), nehmen Sie „WLAN ändern“
  im Bereich für Vertrauenspersonen. Ist sie gar nicht erreichbar, hilft nur die
  [Reset-Taste](einrichtung.md#reset-taste-wenn-gar-nichts-mehr-geht).

## Der Bereich „Für Vertrauenspersonen“

Auf der Statusseite unten: „Für Vertrauenspersonen“. Dort melden Sie sich mit dem Passwort aus
Schritt 6 der Einrichtung an. Nach 5 falschen Versuchen ist die Anmeldung 5 Minuten gesperrt.
Nach 15 Minuten ohne Klick (spätestens nach 2 Stunden) werden Sie abgemeldet.

Oben steht die **Sicherheitsanzeige** mit allen Punkten und, wo nötig, „Was tun?“.

| Schaltfläche | Wann? | Was passiert? |
|---|---|---|
| **Neue TAN-Freischaltung** | Meldung „Neue TAN nötig“ (etwa alle 90 bis 180 Tage) | Nur der TAN-Schritt der Einrichtung. Danach holt die Box sofort die Auszüge ab. |
| **Zugangsdaten neu eingeben** | Meldung „Zugangsdaten prüfen“, oder PIN/Anmeldename haben sich geändert | Anmeldename, PIN und danach TAN neu. Bei falscher PIN bleiben die alten Daten erhalten. |
| **WLAN ändern** | Neuer Router, neues WLAN-Passwort, oder „Kein WLAN-Rückfall“ | Nur der WLAN-Schritt, hier im Heimnetz, ohne Reset-Taste. Die Box prüft das WLAN und speichert es; ein Kabel hat weiter Vorrang. |
| **Assistent neu starten** | Neuer Drucker, andere Bank | Der Assistent läuft im Heimnetz (kein eigenes WLAN) und beginnt bei der Bank. Er fragt wieder nach dem Passwort. Die alten Daten gelten weiter, bis er fertig ist. Nach 2 Stunden ohne Abschluss verfällt er. Ist die Box nicht im Netz, geht das nur mit der [Reset-Taste](einrichtung.md#reset-taste-wenn-gar-nichts-mehr-geht). |
| **SSH einschalten / ausschalten** | Nur für Fachleute, zur Fehlersuche | Schaltet den Fernzugang SSH (Port 22, nur aus dem Heimnetz) an oder aus. Standard: aus. |
| **Box neu starten** | Wenn etwas hängt | Neustart, dauert etwa zwei Minuten. |
| **Abmelden** | Am Ende | Beendet die Anmeldung. |
| **Zertifikat holen** (Abschnitt HTTPS) | Einmalig, damit niemand im Heimnetz PIN und Passwort mitlesen kann | Siehe [HTTPS einrichten](#https-einrichten). |
| **HTTPS ausschalten** | Name oder Anbieter aufgegeben | Zurück zu http://auszugsbox.local (unverschlüsselt). |

Passwort vergessen? Dann hilft nur die [Reset-Taste](einrichtung.md#reset-taste-wenn-gar-nichts-mehr-geht)
und eine neue Einrichtung.

**Hinweis zu SSH:** Das Abbild hat einen Benutzer `auszugsbox`, dessen Passwort gesperrt ist.
Hinterlegen Sie deshalb **zuerst** einen SSH-Schlüssel für einen Benutzer (zum Beispiel über
die Speicherkarte an einem anderen Computer) und schalten Sie erst dann SSH ein. Eine Datei
`ssh` auf der Boot-Partition bewirkt nichts (`sshswitch` ist gesperrt). Schalten Sie SSH
nach der Fehlersuche wieder aus.

## HTTPS einrichten

Ohne HTTPS geht die Verbindung zwischen Handy und Box unverschlüsselt durchs Heimnetz. Mit HTTPS
holt die Box ein kostenloses Zertifikat von **Let's Encrypt**. Aus dem Internet bleibt sie
trotzdem unerreichbar: Den Nachweis führt sie über den DNS-Anbieter (DNS-01), nicht über eine
Portfreigabe.

Sie brauchen:

1. **Einen Namen im Internet** für die Box, zum Beispiel kostenlos bei
   [deSEC](https://desec.io) (`meier.dedyn.io`) oder [DuckDNS](https://www.duckdns.org)
   (`meier.duckdns.org`), oder eine eigene Domain bei Cloudflare, Hetzner oder IONOS.
2. **Den Zugangsschlüssel (Token)** dieses Anbieters: bei deSEC unter „Token Management“, bei
   DuckDNS oben auf der Seite, bei Cloudflare ein API-Token mit dem Recht „Zone.DNS bearbeiten“.
3. **Eine E-Mail-Adresse.** Let's Encrypt verlangt sie.

Ablauf:

1. Im Bereich „Für Vertrauenspersonen“ unten unter „Verschlüsselte Verbindung (HTTPS)“ Name,
   Anbieter, Token und E-Mail eintragen und „Zertifikat holen“ drücken. Das dauert bis zu fünf
   Minuten.
2. Bei deSEC und DuckDNS trägt die Box ihre Heimnetz-Adresse selbst beim Anbieter ein und hält
   sie aktuell. Bei einer eigenen Domain legen Sie einen A-Eintrag auf die Adresse der Box an.
3. Danach einmal **https://&lt;Ihr Name&gt;** öffnen. Ab diesem ersten Aufruf leitet
   http://auszugsbox.local dorthin um. Passwort und PIN nimmt die Box dann nur noch verschlüsselt
   an.

**Klappt der Link nicht?** Viele Router blockieren Namen, die auf eine Adresse im Heimnetz zeigen
(„DNS-Rebind-Schutz“). Bei der FRITZ!Box: Heimnetz → Netzwerk → Netzwerkeinstellungen →
DNS-Rebind-Schutz, dort den Namen eintragen.

**Erneuerung:** Täglich prüft die Box das Zertifikat (`auszugsdruck-tls.timer`) und erneuert es
30 Tage vor Ablauf. Klappt das nicht, zeigt die Sicherheitsanzeige ab 14 Tagen vor Ablauf eine
Warnung mit dem Grund.

**Technik:** Die verschlüsselte Verbindung macht nginx (Port 80 und 443), der Assistent
dahinter ist nur auf der Box selbst erreichbar. Ein neues Zertifikat lädt nginx ohne Neustart.
Nimmt nginx ein Zertifikat nicht an, läuft die Box ohne 443 weiter (Sicherheitsanzeige rot).
Ältere Boxen, die per `update.sh` ohne Paketinstallation aktualisiert wurden, haben noch kein
nginx: Dort bedient der Assistent Port 80 selbst und HTTPS fehlt. Nachholen mit
`sudo apt install nginx` und erneutem `update.sh`. Startet nginx nach einem Update nicht,
übernimmt der Assistent Port 80 wieder selbst (Meldung von `update.sh`). Ein
`update.sh --rollback` auf eine Version vor der Umstellung auf nginx wird abgelehnt.

**Ohne HTTPS weiter erreichbar:** das Einrichtungs-WLAN (dort gibt es kein Internet) und die
Einrichtung nach der [Reset-Taste](einrichtung.md#reset-taste-wenn-gar-nichts-mehr-geht) (wer sie
drückt, steht vor der Box). Damit kommen Sie auch bei einem kaputten Zertifikat wieder hinein.

Der Token liegt nur auf der Box (`/etc/auszugsdruck-tls/privat`, nur root). Er erlaubt Änderungen
an den DNS-Einträgen dieses Namens. Legen Sie bei Anbietern mit mehreren Domains einen Token nur
für diesen Namen an.

**Token austauschen (empfohlen):** Bei der ersten Einrichtung geht der Token noch
unverschlüsselt durchs Heimnetz. Melden Sie sich danach über https://&lt;Ihr Name&gt;/admin an,
legen Sie beim Anbieter einen neuen Token an, drücken Sie mit ihm erneut „Zertifikat holen“ und
löschen Sie den alten. Scheitert ein neuer Versuch, bleibt das bisherige Zertifikat in Betrieb.

**Klappt gar nichts mehr?** Startet HTTPS nicht oder ist das Zertifikat abgelaufen, nimmt die
Box wieder unverschlüsselte Verbindungen an (Sicherheitsanzeige rot). Unter
http://auszugsbox.local zeigt sie sonst eine Seite mit der sicheren Adresse; ohne funktionierenden
Namen geht https://&lt;Adresse der Box&gt; mit Zertifikatswarnung, oder die Reset-Taste.

## Wo liegen die Dateien?

| Pfad | Inhalt |
|---|---|
| `/etc/auszugsdruck/config.yaml` | Einstellungen (Bank, Drucker, Zeitplan, Passwort-Hash, Bewertung des WLANs). Keine PIN, kein WLAN-Passwort. |
| `/etc/default/auszugsdruck` | FinTS-Produkt-ID, vom Bau des Abbilds (gehört root) |
| `/run/auszugsdruck/device.key` | Geräteschlüssel, bei jedem Start aus dem OTP-Speicher abgeleitet; nur im Arbeitsspeicher |
| `/var/lib/auszugsdruck/secrets.bin` | Anmeldename, PIN und Bank-Sitzungsdaten, verschlüsselt |
| `/var/lib/auszugsdruck/queue/` | Auszüge, die auf den Druck warten |
| `/var/lib/auszugsdruck/druckt/` | Auszug, der gerade gedruckt wird (nach Absturz/Stromausfall: zurück in die Warteschlange, wird erneut gedruckt) |
| `/var/lib/auszugsdruck/setup-claim` | Merker: welcher Browser die offene Einrichtung hält (verfällt nach 30 min ohne Aktivität) |
| `/var/lib/auszugsdruck/gedruckt/JJJJ-MM/` | gedruckte Auszüge, nach Monat; nach 90 Tagen gelöscht |
| `/var/lib/auszugsdruck/defekt/` | Dateien, die kein gültiges PDF waren (werden nicht gedruckt) |
| `/var/lib/auszugsdruck/status/` | Statusdateien `network.json`, `sync.json`, `printer.json` |
| `/var/lib/auszugsdruck/network.json` | nur während der Einrichtung: Bewertung des im Setup-WLAN eingetragenen WLANs; wird am Ende gelöscht |
| `/var/lib/auszugsdruck/state.db` | Liste der schon abgerufenen Auszüge |
| `/var/lib/auszugsdruck/auth_failed` | Merker: Bank hat die Anmeldung abgelehnt; kein weiterer Abruf, bis die TAN-Freischaltung im Assistenten klappt |
| `/var/lib/auszugsdruck/setup-mode` | Merker: Einrichtung läuft (`admin`/`wizard`: verfällt nach 2 Stunden, `button`: nach 24 Stunden) |
| `/opt/auszugsdruck/app/` | das Programm; `app.old` = vorherige Version |

Einen Auszug noch einmal drucken: Kopieren Sie die PDF-Datei als Benutzer `auszugsdruck`
zurück in die Warteschlange (sonst darf der Druckdienst sie nicht lesen). Der Druck startet
von selbst.

```bash
sudo -u auszugsdruck cp /var/lib/auszugsdruck/gedruckt/2026-12/DATEI.pdf /var/lib/auszugsdruck/queue/
```

## Protokolle ansehen

Die Protokolle (Logs) liegen im Systemjournal. Mit SSH auf der Box:

```bash
journalctl -u auszugsdruck-sync        # Abruf bei der Bank
journalctl -u auszugsdruck-print       # Drucken
journalctl -u auszugsdruck-assistant   # Assistent und Statusseite
journalctl -u auszugsdruck-firstboot   # Start-Prüfung (Hotspot, Reset-Taste)
systemctl list-timers 'auszugsdruck*'  # wann der nächste Abruf ist
```

PIN, TAN und Passwörter stehen nie in den Protokollen.

Einen Abruf sofort starten: `sudo systemctl start auszugsdruck-sync.service`

## Uhrzeit des Abrufs ändern

Die Uhrzeit steht in `/etc/auszugsdruck/config.yaml` unter `sync: schedule:` im Format von
systemd (`OnCalendar`), zum Beispiel `"*-*-* 07:00:00"`. Eine Einstellung auf der Statusseite
gibt es dafür nicht. Mit SSH:

```bash
sudo nano /etc/auszugsdruck/config.yaml
sudo /usr/local/lib/auszugsdruck/helper apply
```

`apply` prüft die Angabe und setzt den Zeitplan.

## Update

Sicherheits-Updates von Debian spielt die Box selbst ein (`unattended-upgrades`, nur
Sicherheits-Updates, kein automatischer Neustart). Kernel und Firmware von Raspberry Pi
werden **nicht** automatisch aktualisiert. Für das Programm der Box gibt es zwei Wege; es lädt
sich nie selbst aus dem Internet.

1. **Neues Abbild** (einfach): Neue Version aus den GitHub Releases auf eine Speicherkarte
   schreiben und die Box neu einrichten. Alle Einstellungen gehen dabei verloren.
2. **`scripts/update.sh`** (für Fachleute, mit SSH): Ein Archiv oder einen Ordner mit der neuen
   Programmversion auf die Box kopieren, dann:

   ```bash
   sudo /opt/auszugsdruck/app/scripts/update.sh /pfad/zu/app.tar.gz
   sudo /opt/auszugsdruck/app/scripts/update.sh --rollback   # zurück zur vorigen Version
   ```

   Neben dem Archiv muss die Prüfsumme `app.tar.gz.sha256` liegen (erzeugt mit
   `sha256sum app.tar.gz >app.tar.gz.sha256`). Ein Ordner muss root gehören, darf für niemanden
   sonst beschreibbar sein (auch die übergeordneten Ordner nicht) und keine symbolischen Links
   enthalten. `update.sh` lädt danach auch die Firewall neu.
   Einstellungen und Zugangsdaten bleiben erhalten. `--rollback` stellt das Programm wieder
   her, aber nicht eine ältere Version von python-fints.

## Sicherung

Eine Sicherung der Zugangsdaten auf einen anderen Raspberry Pi geht absichtlich nicht.
Sie sind mit einem Schlüssel verschlüsselt, der fest in genau diesem Raspberry Pi steckt (Pi 4 oder 5; auf einem Pi 3B+ liegt er als Datei auf der Karte).
**Neuer Raspberry Pi = neue Einrichtung.** Auch eine kopierte Speicherkarte nützt in einem
anderen Gerät nichts.

Sichern lohnt sich nur für die gedruckten Auszüge (`/var/lib/auszugsdruck/gedruckt/`),
falls Sie die PDF-Dateien aufheben möchten. Tun Sie das innerhalb von 90 Tagen; danach löscht
die Box sie.
