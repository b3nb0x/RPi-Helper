# Auszugsdruck-Box

![Eine ältere Frau richtet die Auszugsdruck-Box mit dem Handy ein; der Drucker druckt den Kontoauszug](docs/img/auszugsbox.svg)

## Was macht die Box?

Die Auszugsdruck-Box ist ein kleiner Computer (ein Raspberry Pi). Er holt jeden Tag Ihre
Kontoauszüge bei Ihrer Bank ab. Neue Auszüge druckt er sofort auf Ihrem Drucker aus.
Sie müssen dafür nicht zur Bank gehen und nichts am Computer machen.

Die Box holt nur die echten Kontoauszüge als PDF-Datei (eine Datei, die wie ein Blatt Papier
aussieht). Sie kann kein Geld überweisen.

## Für wen ist die Box?

- Für Menschen, die ihre Kontoauszüge lieber auf Papier lesen.
- Für Menschen, die nicht mehr gern zum Kontoauszugsdrucker in der Bank gehen.
- Für Angehörige oder andere **Vertrauenspersonen**, die die Box einmal einrichten.
  Eine Vertrauensperson ist ein Mensch, dem Sie bei Bankdingen vertrauen.

## Was Sie brauchen

- einen **Raspberry Pi 5** (der kleine Computer)
- das passende **Netzteil** für den Raspberry Pi 5
- eine **microSD-Karte** mit mindestens 16 GB (eine kleine Speicherkarte)
- einen **Drucker**: einen Netzwerkdrucker (im selben WLAN) oder einen HP-Drucker mit USB-Kabel
- einen **Onlinebanking-Zugang**, der **FinTS/HBCI mit PIN/TAN** kann.
  FinTS (früher HBCI) ist eine Sprache, mit der Programme mit der Bank sprechen.
  Fragen Sie Ihre Bank, wenn Sie unsicher sind.
- ein **Handy** mit WLAN zum Einrichten
- *optional:* ein **LAN-Kabel** (Netzwerkkabel) zum Router
- einen Computer, um die Speicherkarte einmal zu beschreiben
- *optional:* einen Taster an GPIO 17 (ein Knopf an einem Anschluss-Stift des Raspberry Pi,
  siehe [Reset-Taste](docs/einrichtung.md#reset-taste-wenn-gar-nichts-mehr-geht))

## Installation

1. Laden Sie das neueste Abbild aus den
   [GitHub Releases](https://github.com/b3nb0x/RPi-Helper/releases) herunter.
   Ein Abbild (englisch „Image“) ist der komplette Inhalt der Speicherkarte in einer Datei.
   Die Datei heißt `auszugsdruck-box-kontoauszug-v….zip`. Entpacken Sie sie.
   Darin liegen die Datei `….img.xz` und eine Prüfsumme (`SHA256SUMS`).
   Nehmen Sie **nicht v0.1.0**: Diese Version ist ohne Produkt-ID erschienen, als
   Vorabversion (pre-release) markiert und nicht nutzbar. Wie Fachleute die Datei prüfen,
   steht unter [Für Entwickler](#für-entwickler).
2. Öffnen Sie den [Raspberry Pi Imager](https://www.raspberrypi.com/software/) auf Ihrem Computer.
   - Gerät: **Raspberry Pi 5**
   - Betriebssystem: **Eigenes Image verwenden** („Use custom“) → die Datei `….img.xz` wählen
   - Speicher: Ihre microSD-Karte
   - Wenn der Imager fragt, ob Sie Einstellungen anpassen möchten: **Nein**.
     Machen Sie **keine** Anpassungen (kein WLAN, kein Benutzer, kein SSH).
     Die Box richtet sich selbst ein.
3. Stecken Sie die Karte in den Raspberry Pi. Schließen Sie das Netzteil an.
   Nach etwa zwei Minuten ist die Box bereit.

## Ohne Raspberry Pi installieren

Fachleute können die Box auch auf einem eigenen Rechner mit Debian 13 installieren: virtuelle
Maschine, PC oder anderer Einplatinenrechner (amd64 oder arm64). Dafür gibt es kein Abbild,
sondern `scripts/install.sh`. Die Installation braucht eine eigene FinTS-Produkt-ID. Anleitung:
[docs/installation-debian.md](docs/installation-debian.md).

## Einrichtung in 6 Schritten

Die Einrichtung machen Sie mit dem Handy. Eine ausführliche Anleitung mit Hilfe bei Problemen
steht in [docs/einrichtung.md](docs/einrichtung.md).

Es gibt zwei Wege. Beide sind einfach:

- **Ohne Kabel:** Die Box öffnet ein eigenes WLAN „Auszugsbox-Setup“. Darüber tragen Sie Ihr
  Heim-WLAN ein.
- **Mit LAN-Kabel:** Steckt beim ersten Einschalten ein Netzwerkkabel zum Router, öffnet die
  Box kein eigenes WLAN. Öffnen Sie im Heim-WLAN gleich **http://auszugsbox.local**. Das offene
  Setup-WLAN entfällt.

Ein Kabel können Sie auch später jederzeit einstecken. Steckt es, nimmt die Box das Kabel; fehlt
es, nimmt sie das WLAN.

### Schritt 1: WLAN

<img src="docs/img/schritt-1.png" alt="Schritt 1: WLAN" width="300">

Die Box braucht in beiden Wegen Ihr Heim-WLAN. Wählen Sie es aus und geben Sie das
WLAN-Passwort ein. Die Box prüft die Verbindung.

- **Ohne Kabel:** Verbinden Sie Ihr Handy zuerst mit dem WLAN **„Auszugsbox-Setup“**. Die
  Einrichtungsseite öffnet sich von selbst. Nach der Prüfung verbinden Sie Ihr Handy wieder mit
  Ihrem Heim-WLAN und öffnen **http://auszugsbox.local**.
- **Mit LAN-Kabel:** Das WLAN ist der Ersatz, falls das Kabel einmal fehlt. Ihr Handy bleibt
  verbunden. Haben Sie gar kein WLAN, tippen Sie auf „Ich habe kein WLAN“. Dann muss das Kabel
  immer stecken bleiben (mehr in [docs/einrichtung.md](docs/einrichtung.md)).

Ihr WLAN braucht ein Passwort (WPA2). Offene WLANs und Router, die nur WPA3 können, gehen nicht.

### Schritt 2: Bank

<img src="docs/img/schritt-2.png" alt="Schritt 2: Bank" width="300">

Geben Sie Ihre IBAN oder Ihre Bankleitzahl (BLZ) ein. Die Box zeigt den Namen Ihrer Bank.
Bestätigen Sie ihn.

### Schritt 3: Zugang

<img src="docs/img/schritt-3.png" alt="Schritt 3: Zugang" width="300">

Geben Sie Ihren Anmeldenamen für das Onlinebanking und Ihre PIN ein.
Manche Banken geben zusätzlich eine Kunden-ID; nur dann tragen Sie diese auch ein.

### Schritt 4: TAN-Freischaltung

<img src="docs/img/schritt-4.png" alt="Schritt 4: TAN-Freischaltung" width="300">

Die Bank möchte einmal bestätigen, dass Sie es sind. Dafür brauchen Sie eine TAN
(eine Zahl, die nur einmal gilt). Die Box kann:

- **chipTAN** mit blinkender Grafik oder von Hand (mit Startcode),
- **photoTAN / chipTAN-QR** (ein Bild zum Scannen),
- **pushTAN** (Bestätigen in der App der Bank).

Dieser Schritt ist am schwierigsten. Holen Sie gern eine Vertrauensperson dazu.

### Schritt 5: Drucker und Testseite

<img src="docs/img/schritt-5.png" alt="Schritt 5: Drucker und Testseite" width="300">

Die Box sucht Ihren Drucker. Wählen Sie ihn aus. Die Box druckt eine Testseite.
Bestätigen Sie, dass die Seite herausgekommen ist.

### Schritt 6: Passwort und erster Abruf

<img src="docs/img/schritt-6.png" alt="Schritt 6: Fertig eingerichtet" width="300">

Legen Sie ein Passwort für die Vertrauensperson fest (mindestens 10 Zeichen). Schreiben Sie es auf.
Dann holt die Box zum ersten Mal Ihre Kontoauszüge ab. Beim ersten Mal druckt sie je Konto nur
die **2 neuesten** Auszüge; ältere überspringt sie.

## Im Alltag

Die Box holt Ihre Auszüge **jeden Tag um 8:30 Uhr** ab (bis zu 5 Minuten später).
War die Box um diese Zeit aus, holt sie den Abruf nach dem Einschalten nach.
Die Uhrzeit lässt sich ändern, siehe [docs/betrieb.md](docs/betrieb.md#uhrzeit-des-abrufs-ändern).

Wie es der Box geht, sehen Sie im Heimnetz unter **http://auszugsbox.local**.
Dort steht eine dieser Meldungen:

| Meldung | Was bedeutet das? | Was tun? |
|---|---|---|
| Alles gut | Alles funktioniert. | Nichts. |
| Einrichtung nötig | Die Box ist noch nicht fertig eingerichtet. | Einrichtung durchführen. |
| Zugangsdaten prüfen – bitte Vertrauensperson fragen | Die Bank hat Anmeldename oder PIN abgelehnt. Die Box versucht es nicht noch einmal, damit Ihr Zugang nicht gesperrt wird. | Vertrauensperson: „Zugangsdaten neu eingeben“. |
| WLAN fehlt | Die Box hat keine Verbindung zum Netz. | Router und Kabel prüfen, Box neu starten. Hat sich das WLAN geändert: Vertrauensperson fragen. |
| Bank nicht erreichbar | Die Bank hat nicht geantwortet. | Meist von selbst gut. Hält es mehrere Tage an: Vertrauensperson fragen. |
| Produkt-ID fehlt | Der Box fehlt eine Einstellung für Onlinebanking (siehe [Einschränkungen](#einschränkungen)). | Vertrauensperson fragen. |
| Ihre Bank bietet keine elektronischen Kontoauszüge an | Ihre Bank gibt Auszüge nicht über FinTS heraus. | Die Box kann hier leider nicht helfen. |
| Neue TAN nötig – bitte Vertrauensperson fragen | Die Bank möchte wieder eine TAN (etwa alle 90 bis 180 Tage). | Vertrauensperson: „Neue TAN-Freischaltung“. |
| Ihre Bank verlangt für jeden Kontoauszug eine TAN … | Automatischer Abruf geht bei Ihrer Bank so nicht. | Die Box kann hier leider nicht helfen. |
| Kein Drucker gefunden | Der Drucker ist aus, hat keinen Strom oder ist nicht im Netz. Der Auszug wartet. | Drucker einschalten. Die Box versucht es alle 15 Minuten wieder. |

Darunter steht **„Sicherheit: gut“**, **„mittel“** oder **„schwach“**. Was dahinter steckt und
was zu tun ist, sieht die Vertrauensperson im Bereich „Für Vertrauenspersonen“.

Mehr für Vertrauenspersonen: [docs/betrieb.md](docs/betrieb.md).

## Sicherheit in Kürze

Ausführlich in [docs/sicherheit.md](docs/sicherheit.md).

- **Nur lesend:** Die Box ruft nur Kontenliste und Kontoauszüge ab. Sie enthält keine
  Funktion zum Überweisen. Ein automatischer Test prüft das bei jeder Änderung am Programm.
- **Zugangsdaten verschlüsselt und an das Gerät gebunden:** Der Schlüssel stammt aus dem
  Raspberry Pi 5 (aus dem OTP-Speicher, einem Speicher, der sich nur einmal beschreiben lässt).
  Wer nur die Speicherkarte hat, kann PIN und Anmeldenamen nicht lesen. Gedruckte Auszüge
  (90 Tage lang), IBAN, Bankname und das WLAN-Passwort liegen aber unverschlüsselt auf der Karte.
  Wer die **ganze Box** mitnimmt, hat auch die Zugangsdaten. Grenzen: [sicherheit.md](docs/sicherheit.md).
- **Sicherheitsanzeige:** Die Statusseite zeigt ein Wort (gut, mittel, schwach). Der Bereich für
  Vertrauenspersonen zeigt die Einzelheiten, zum Beispiel WLAN-Verschlüsselung, Stärke des
  WLAN-Passworts, Firewall und SSH. Die Box sucht dafür nicht aktiv im Netz.
- **Keine Cloud, keine Fernwartung:** Die Box spricht nur mit Ihrer Bank, Ihrem Drucker, einem
  Zeitserver und den Sicherheits-Updates von Debian.
- **SSH aus:** SSH (ein Fernzugang für Fachleute) ist ausgeschaltet.
- **Nur aus dem Heimnetz erreichbar:** Die Box nimmt nur Verbindungen zur Einrichtungs- und
  Statusseite an (und SSH, falls eingeschaltet), und nur aus privaten Netzen. Die Anschlüsse für
  das Setup-WLAN sind nur offen, solange es läuft.
- **Verschlüsselt drucken:** Kann der Drucker verschlüsselt drucken (ipps), nimmt die Box das.
- **Unverschlüsselt im Heimnetz (HTTP):** Jedes Gerät im Heimnetz, auch smarte Steckdosen oder
  Kameras, könnte PIN und Passwort beim Eintippen mitlesen. Betreiben Sie die Box nur in einem
  Heimnetz, dem Sie vertrauen.
- **PIN und TAN nie im Protokoll:** Sie werden nirgends mitgeschrieben.

## Einschränkungen

- **Nicht jede Bank geht.** Die Bank muss FinTS mit PIN/TAN anbieten **und** elektronische
  Kontoauszüge über FinTS herausgeben (Fachwort: HKEKA). Sonst meldet die Box das freundlich.
- **Banken, die für jeden Auszug eine TAN verlangen**, gehen nicht automatisch.
- **Alle 90 bis 180 Tage** möchte die Bank eine neue TAN-Freischaltung. Das schreibt das
  Gesetz (PSD2, eine EU-Regel für Zahlungsdienste) vor. Die Box meldet das.
- **FinTS-Produktregistrierung nötig.** Jedes Programm, das FinTS nutzt, braucht eine
  Produkt-ID. Diese gibt es kostenlos bei der Deutschen Kreditwirtschaft (Registrierung auf
  hbci-zka.de). Wer das Abbild selbst baut, muss sich selbst registrieren. Ohne Produkt-ID meldet
  die Box beim Einrichten „Der Box fehlt eine Einstellung. Bitte Vertrauensperson fragen.“ und im Betrieb
  „Produkt-ID fehlt“. Die Produkt-ID ist kein Geheimnis: Jeder kann sie aus dem öffentlichen
  Abbild lesen.
- **Offenes Setup-WLAN.** Das WLAN „Auszugsbox-Setup“ hat kein Passwort. Ihr Heim-WLAN-Passwort
  wird darin unverschlüsselt übertragen. Halten Sie Schritt 1 kurz oder nehmen Sie ein LAN-Kabel.
  Bankdaten gehen nie über dieses WLAN. Die Box öffnet es nur bei der ersten Einrichtung
  ohne Kabel oder nach der Reset-Taste, nie von selbst, wenn später das Netz fehlt.
- **Erste Einrichtung ohne Passwort.** Bis Schritt 6 fertig ist, kann jeder im Heimnetz die
  Einrichtung öffnen. Wer zuerst kommt, richtet ein. Machen Sie die Einrichtung in einem Zug.
- **Drucker per Name gemerkt.** Die Box merkt sich den Drucker unter seinem Netzwerknamen
  (mDNS), damit er auch nach einer neuen IP-Adresse gefunden wird. Ein Gerät im Heimnetz könnte
  sich deshalb als Ihr Drucker ausgeben.
- **Ein Dienstbenutzer für alles.** Weboberfläche und Zugangsdaten laufen unter demselben
  Benutzer. Ein Fehler in der Weboberfläche könnte die PIN entschlüsseln. Eine Trennung ist geplant.
- **USB-Drucker:** nur HP-Drucker, die der HP-Treiber (HPLIP) kennt. Andere Drucker müssen
  im Netzwerk sein.
- **Nicht offiziell von Banken unterstützt.** Die Box nutzt die offene FinTS-Schnittstelle.
  Banken können ihr Angebot ändern.

## Für Entwickler

Alle Dateien liegen im Ordner `Kontoauszug/` des Repos `b3nb0x/RPi-Helper`.

```
common/      Konfiguration, Statusdateien, verschlüsselte Geheimnisse, Pfade, Log-Filter
sync/        Abruf bei der Bank (python-fints), python -m sync.run
printer/     Druckersuche und Druck-Warteschlange, python -m printer.run
assistant/   Flask-Assistent und Statusseite (Port 80), python -m assistant
scripts/     firstboot.sh, Root-Helfer, Hotspot, Reset-Taste, install.sh, update.sh,
             nftables, sudoers, systemd-Units, led-status.py (Beispiel)
build/       pi-gen-Stage, Build-Konfiguration, fetch-blz.py (BLZ-Verzeichnis)
tests/       pytest
docs/        Bauplan (PLAN.md) und Dokumentation
```

Tests ausführen (Python ≥ 3.11):

```bash
cd Kontoauszug
pip install -e . pytest ruff
ruff check .
pytest -q
```

**Abbild bauen:** Ein Git-Tag `kontoauszug-v*` (zum Beispiel `kontoauszug-v0.2.0`) startet den
Workflow `.github/workflows/kontoauszug-release.yml`. Er testet, baut das Abbild mit pi-gen
(ca. 45–90 Minuten) und hängt `auszugsdruck-box-<tag>.zip` (Abbild `.img.xz` + `SHA256SUMS`)
und zusätzlich `SHA256SUMS` als eigene Datei an ein GitHub Release. Die FinTS-Produkt-ID kommt
aus dem GitHub-Secret `FINTS_PRODUCT_ID` und landet im Abbild in `/etc/default/auszugsdruck`
(gehört root). Ohne dieses Secret bricht ein Tag-Bau ab. Ein manueller Start
(`workflow_dispatch`) baut das Abbild nur als Workflow-Artefakt, auch ohne Produkt-ID.
Lokaler Bau: siehe Kopf von `build/config`.

**Abbild prüfen:** Jedes Release hat einen Herkunftsnachweis von GitHub (build provenance
attestation) für die ZIP-Datei:

```bash
gh attestation verify auszugsdruck-box-kontoauszug-vX.Y.Z.zip -R b3nb0x/RPi-Helper
unzip auszugsdruck-box-kontoauszug-vX.Y.Z.zip
sha256sum -c SHA256SUMS
```

**Lieferkette:** Die Bankliste von HBCI4Java ist auf einen Commit und eine SHA-256-Prüfsumme
festgelegt. Python-Pakete kommen aus Debian oder mit Hash aus `requirements.lock`.
Die GitHub Actions sind auf Commits festgelegt (pi-gen selbst auf den Zweig `arm64`).

**Abnahmetest auf echter Hardware:** [docs/abnahmetest.md](docs/abnahmetest.md).

**Lizenz:** Apache-2.0, siehe [LICENSE](../LICENSE) im Wurzelverzeichnis des Repos.
python-fints steht unter LGPL-3.0 und wird nur als Abhängigkeit installiert, nicht mitgeliefert.
Die Bankliste von HBCI4Java (`blz.properties`, LGPL) und die Bankleitzahlendatei der
Bundesbank werden beim Bau geladen (`build/fetch-blz.py`) und sind nicht Teil des Repos.

## Wie es weitergeht

Geplante Verbesserungen: [docs/roadmap.md](docs/roadmap.md).
