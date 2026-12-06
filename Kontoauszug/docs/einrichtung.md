# Einrichtung der Auszugsdruck-Box

Diese Anleitung ist für Sie und Ihre Vertrauensperson. Eine Vertrauensperson ist ein Mensch,
dem Sie bei Bankdingen vertrauen. Lesen Sie die Anleitung am besten gemeinsam.

Die Einrichtung dauert etwa 20 Minuten. Machen Sie sie in einem Zug.

## Welches Gerät?

| Gerät | Eignung |
|---|---|
| Raspberry Pi 5 (auch 500, CM5) | Empfohlen. Voller Schutz der Zugangsdaten. |
| Raspberry Pi 4 (auch 400, CM4) | Gut geeignet. Voller Schutz der Zugangsdaten. |
| Raspberry Pi 3B+ | Läuft, aber mit schwächerem Schutz: Der Chip hat keinen OTP-Schlüsselspeicher, die Box legt den Schlüssel als Datei auf die Karte. Die Karte allein ist dann **nicht** wertlos, siehe [sicherheit.md](sicherheit.md#ersatzschlüssel-nur-auf-geräten-ohne-otp-schlüssel). Als Testgerät ideal, weil nichts unwiderruflich in den Chip geschrieben wird. |
| Raspberry Pi Zero 2 W | Ungetestet, nur 512 MB Arbeitsspeicher, das wird eng. Gleicher schwächerer Schutz wie beim Pi 3B+. |
| Raspberry Pi Zero W, Zero, Pi 1, Pi 2 | **Nicht unterstützt.** Der Prozessor ist ARMv6 oder 32 Bit; das Abbild ist 64 Bit. |
| Anderer Rechner oder VM mit Debian 13 | Nur für Fachleute, ohne Abbild: siehe [installation-debian.md](installation-debian.md). |

Auf Pi 4 und Pi 5 schreibt der erste Start einen Schlüssel unwiderruflich in den Chip
(OTP). Nehmen Sie für Versuche ein eigenes Gerät.

## Bevor Sie anfangen

Legen Sie bereit:

- die Box mit beschriebener Speicherkarte (siehe [Installation](../Readme.md#installation))
- Ihr Handy
- den Namen und das Passwort Ihres Heim-WLANs (steht oft auf der Rückseite des Routers;
  der Router ist das Gerät, das Ihr Internet bereitstellt)
- Ihre IBAN oder Bankleitzahl (steht auf der Bankkarte oder einem Kontoauszug)
- Anmeldename und PIN für das Onlinebanking
- Ihr TAN-Gerät oder Ihr Handy mit der App Ihrer Bank
- Papier im Drucker; der Drucker ist eingeschaltet

Stecken Sie dann das Netzteil in die Box. Warten Sie etwa zwei Minuten.

**Mit LAN-Kabel:** Ist die Box beim Einschalten mit einem Netzwerkkabel am Router angeschlossen
und im Internet, öffnet sie kein eigenes WLAN. Öffnen Sie auf dem Handy (im Heim-WLAN) gleich
`http://auszugsbox.local`. Der Assistent beginnt trotzdem mit Schritt 1 „WLAN“: Tragen Sie Ihr
Heim-WLAN als Ersatz ein, falls das Kabel einmal fehlt. Das Handy bleibt dabei verbunden, das
Kabel bleibt gesteckt. Haben Sie kein WLAN, tippen Sie auf „Ich habe kein WLAN“. Die Box fragt
dann, ob im Haushalt ein Computer per Kabel am Router hängt. Mit „Ja“ richten Sie die Box und
später die Statusseite nur an diesem Computer ein (die Box zeigt die Adresse). Mit „Nein“ druckt
die Box nach der Einrichtung von allein; die Statusseite erreichen Sie dann nur noch mit der
Reset-Taste oder mit einem Laptop. In beiden Fällen muss das Kabel immer stecken bleiben, und der
Bereich für Vertrauenspersonen zeigt „Kein WLAN-Rückfall“ (Statusseite: „Sicherheit: mittel“).

## Schritt 1: WLAN

1. Öffnen Sie auf dem Handy die WLAN-Einstellungen.
2. Wählen Sie das WLAN **„Auszugsbox-Setup“**. Es hat kein Passwort.
3. Meist öffnet sich die Einrichtungsseite von selbst. Wenn nicht: Öffnen Sie den Browser
   und geben Sie `http://10.42.0.1` ein.
4. Wählen Sie Ihr Heim-WLAN aus der Liste. Fehlt es, tippen Sie auf „Nochmal suchen“ oder
   wählen Sie „Anderes WLAN“ und geben den Namen selbst ein.
5. Geben Sie das WLAN-Passwort ein und tippen Sie auf „Verbinden“. Ihr WLAN muss ein Passwort
   haben (WPA2); offene WLANs gehen nicht.
6. Die Box prüft jetzt die Verbindung. Ihr Handy verliert dabei kurz die Verbindung zur Box.
   Das ist normal. Die Seite lädt von selbst neu.
7. Sie sehen „Verbunden!“ und eine Adresse, zum Beispiel `http://192.168.178.42`.
   **Schreiben Sie diese Adresse auf.**
8. Tippen Sie auf „Jetzt umschalten“. Das WLAN „Auszugsbox-Setup“ verschwindet.
9. Verbinden Sie Ihr Handy wieder mit Ihrem Heim-WLAN.
10. Öffnen Sie im Browser **http://auszugsbox.local** (oder die aufgeschriebene Adresse).

Das WLAN „Auszugsbox-Setup“ ist offen. Ihr WLAN-Passwort geht darin unverschlüsselt durch die
Luft. Machen Sie diesen Schritt deshalb zügig.

### Wenn es in Schritt 1 nicht klappt

- **„Auszugsbox-Setup“ erscheint nicht:** Warten Sie noch zwei Minuten. Suchen Sie auf dem Handy
  erneut nach WLANs. Hilft das nicht: Netzteil ziehen, 10 Sekunden warten, wieder einstecken.
  Steckt ein LAN-Kabel? Dann öffnet die Box kein eigenes WLAN; öffnen Sie im Heim-WLAN
  `http://auszugsbox.local` (siehe „Mit LAN-Kabel“ oben).
  War die Box schon einmal eingerichtet? Dann siehe [Reset-Taste](#reset-taste-wenn-gar-nichts-mehr-geht).
- **Die Seite öffnet sich nicht von selbst:** Geben Sie im Browser `http://10.42.0.1` ein.
  Achten Sie auf `http://` (ohne „s“). Manche Handys fragen „Ohne Internet verbunden bleiben?“:
  Tippen Sie auf „Ja“ bzw. „Verbunden bleiben“. Schalten Sie mobile Daten kurz aus.
- **Mein WLAN fehlt in der Liste:** Die Liste stammt vom Einschalten der Box. Tippen Sie auf
  „Nochmal suchen“ oder geben Sie den Namen unter „Anderes WLAN“ selbst ein. Achten Sie auf
  Groß- und Kleinschreibung. Steht die Box weit weg vom Router, stellen Sie sie näher.
- **„Das hat nicht geklappt. Ist das Passwort richtig?“:** Prüfen Sie das Passwort Zeichen für
  Zeichen. Groß- und Kleinschreibung zählt. Ein WLAN-Passwort hat 8 bis 63 Zeichen.
  Router, die nur WPA3 können, gehen nicht. Stellen Sie im Router „WPA2/WPA3“ ein.
- **`http://auszugsbox.local` geht nicht:** Manche Handys (vor allem ältere Android-Geräte)
  kennen solche `.local`-Namen nicht. Nehmen Sie die aufgeschriebene Adresse mit Zahlen.
  Haben Sie sie nicht mehr: Öffnen Sie die Übersicht Ihres Routers (bei einer FRITZ!Box
  `http://fritz.box`) und suchen Sie bei den Geräten im Heimnetz nach **auszugsbox**.
  Dort steht die Adresse.
- **Die Box ist nach dem Umschalten nicht im Heimnetz:** Dann öffnet sie nach einem Neustart
  wieder „Auszugsbox-Setup“. Fangen Sie bei Schritt 1 neu an.

## Schritt 2: Bank

1. Geben Sie Ihre IBAN (beginnt mit DE, 22 Zeichen) oder Ihre Bankleitzahl (8 Ziffern) ein.
2. Die Box zeigt den Namen Ihrer Bank. Stimmt er, tippen Sie auf „Ja, das ist meine Bank“.

### Wenn es in Schritt 2 nicht klappt

- **„Diese IBAN stimmt nicht“:** Prüfen Sie jede Ziffer. Sie können auch nur die Bankleitzahl
  eingeben. Sie steht in der IBAN an Stelle 5 bis 12.
- **„Diese Bankleitzahl kennen wir nicht“:** Prüfen Sie die Eingabe.
- **„Ihre Bank erlaubt keinen automatischen Abruf von Kontoauszügen“:** Für Ihre Bank ist keine
  FinTS-Adresse bekannt. Die Box kann dann leider nicht helfen.
- **„Das Bankverzeichnis fehlt auf der Box“:** Das Abbild ist fehlerhaft gebaut. Laden Sie ein
  offizielles Abbild aus den GitHub Releases.

## Schritt 3: Zugang

1. Geben Sie Ihren **Anmeldenamen** (auch „Legitimations-ID“ oder „Anmeldename“) ein.
   Das ist derselbe Name wie beim Onlinebanking im Browser.
2. Geben Sie Ihre **PIN** für das Onlinebanking ein.
3. Nur wenn Ihre Bank Ihnen eine **Kunden-ID** gegeben hat: Tippen Sie auf „Meine Bank hat mir
   auch eine Kunden-ID gegeben“ und tragen Sie sie ein.

Die Daten werden verschlüsselt nur auf dieser Box gespeichert.

**Vorsicht bei der PIN:** Banken sperren den Zugang nach mehreren falschen PINs.
Lautet die Meldung „Anmeldename oder PIN falsch“, prüfen Sie die Eingabe genau, bevor Sie es
erneut versuchen.

## Schritt 4: TAN-Freischaltung

Die Bank möchte einmal bestätigen, dass Sie es sind. Dafür brauchen Sie eine **TAN**.
Eine TAN ist eine Zahl, die nur einmal gilt.

Dieser Schritt ist am schwierigsten. Holen Sie gern Ihre Vertrauensperson dazu.
Auf der Seite gibt es den Link „Mehr Erklärungen anzeigen“.

1. Die Box fragt die Bank, welche TAN-Verfahren Sie nutzen können. Wählen Sie das Verfahren,
   das Sie auch sonst beim Onlinebanking nutzen. chipTAN ist vorausgewählt, wenn es angeboten wird.
2. Tippen Sie auf „Freigabe starten“.
   Hat Ihre Bank mehrere TAN-Medien (Geräte oder Apps) für Sie eingerichtet, fragt die Box
   danach: „Welches TAN-Medium?“ Wählen Sie das Gerät, das Sie benutzen, und tippen Sie noch
   einmal auf „Freigabe starten“. Ist nur eines eingerichtet, nimmt die Box es selbst.
3. Je nach Verfahren geht es so weiter:

**chipTAN (TAN-Generator mit Bankkarte)**

- *Mit der blinkenden Grafik:* Bankkarte in den TAN-Generator stecken. Taste „F“ (oder „Scan“)
  drücken. TAN-Generator an die Grafik halten, die Pfeile auf Gerät und Bildschirm übereinander.
- *Von Hand:* Bankkarte einstecken, Taste „TAN“ drücken, den angezeigten **Startcode** eintippen,
  „OK“ drücken und den Anweisungen auf dem Gerät folgen.
- Geben Sie die angezeigte TAN ein und tippen Sie auf „TAN senden“.

**photoTAN / chipTAN-QR**

- Scannen Sie das Bild mit Ihrem TAN-Gerät oder der TAN-App.
- Geben Sie die TAN ein und tippen Sie auf „TAN senden“.

**pushTAN / Freigabe in der App**

- Öffnen Sie die App Ihrer Bank (zum Beispiel „S-pushTAN“). Bestätigen Sie dort den Auftrag.
- Tippen Sie dann auf der Box-Seite auf „Ich habe bestätigt“.

**Andere Verfahren (zum Beispiel SMS):** Die Seite zeigt die Nachricht Ihrer Bank und ein Feld
für die TAN.

### Wenn es in Schritt 4 nicht klappt

- **Die blinkende Grafik wird nicht erkannt:**
  - Bildschirmhelligkeit ganz hoch stellen.
  - Mit „Größer“ / „Kleiner“ die Grafik so einstellen, dass sie genau zwischen die Markierungen
    am TAN-Generator passt.
  - Mit „Langsamer“ die Geschwindigkeit senken.
  - Das Gerät ruhig und gerade halten, nicht schräg. Kein Licht spiegelt sich auf dem Bildschirm.
  - Klappt es gar nicht: Nehmen Sie den Weg „von Hand“ mit dem Startcode.
- **Das Bild (QR-Code) wird nicht erkannt:** Bildschirm heller stellen, Handy näher oder weiter
  weg halten, Spiegelungen vermeiden.
- **„Noch nicht bestätigt“ bei pushTAN:** Bestätigen Sie den Auftrag in der App und tippen Sie
  danach erneut auf „Ich habe bestätigt“.
- **„Die Freigabe hat zu lange gedauert“:** Nach 15 Minuten verfällt die Anfrage. Fangen Sie den
  Schritt neu an.
- **„Bitte kurz warten“ / „Die Box ist gerade beschäftigt“:** Die Box spricht gerade schon mit der
  Bank. Warten Sie eine Minute.
- **„Die Verbindung zur Bank hat nicht geklappt“:** Versuchen Sie es später noch einmal.
- **„Das geht leider nicht. Ihre Bank bietet keine elektronischen Kontoauszüge an“:** Ihre Bank
  gibt Auszüge nicht über FinTS heraus. Die Box kann dann leider nicht helfen.
- **„Der Box fehlt eine Einstellung“:** Das Abbild wurde ohne FinTS-Produkt-ID
  gebaut. Siehe [Einschränkungen](../Readme.md#einschränkungen).

## Schritt 5: Drucker und Testseite

1. Die Box sucht Drucker im Netz und am USB-Kabel. Das dauert ein paar Sekunden.
2. Wählen Sie Ihren Drucker und tippen Sie auf „Testseite drucken“.
3. Kommt eine Seite mit „Testseite der Auszugsdruck-Box“ heraus? Tippen Sie auf
   „Ja, die Seite ist da“.

### Wenn es in Schritt 5 nicht klappt

- **„Kein Drucker gefunden“:**
  - Ist der Drucker eingeschaltet und aufgewacht? Drücken Sie eine Taste am Drucker.
  - Ist der Drucker im selben Heim-WLAN wie die Box? (Beim Drucker im Menü unter WLAN oder
    Netzwerk nachsehen.)
  - Ein USB-Drucker muss ein HP-Drucker sein und mit dem Kabel an der Box hängen.
  - Tippen Sie auf „Nochmal suchen“ (frühestens nach 10 Sekunden).
- **„Der Drucker konnte nicht eingerichtet werden“:** Drucker einschalten, kurz warten,
  nochmal versuchen oder einen anderen Eintrag wählen. Derselbe Drucker kann mehrmals in der
  Liste stehen; probieren Sie dann den anderen Eintrag.
- **Keine Seite gekommen:** Tippen Sie auf „Nein“. Prüfen Sie Papier, Tinte und ob der Drucker
  eine Fehlermeldung zeigt. Drucken Sie nochmal.

## Schritt 6: Passwort und erster Abruf

1. Legen Sie ein **Passwort für die Vertrauensperson** fest (mindestens 10 Zeichen).
   Geben Sie es zweimal ein. Schreiben Sie es auf und bewahren Sie es gut auf.
   Damit kann die Vertrauensperson später Einstellungen ändern.
2. Tippen Sie auf „Einrichtung abschließen“. Die Box speichert alles und holt zum ersten Mal
   Ihre Kontoauszüge ab. Das kann ein paar Minuten dauern. Die Seite lädt von selbst neu.
3. Sie sehen „Alles eingerichtet“. Neue Auszüge werden jetzt gedruckt.
   Beim ersten Mal druckt die Box je Konto nur die **2 neuesten** Auszüge. Ältere Auszüge, die
   die Bank noch bereithält, überspringt sie (sie werden auch später nicht gedruckt).

### Wenn es in Schritt 6 nicht klappt

- **„Der erste Abruf hat nicht geklappt“:** Die Bank war nicht erreichbar. Tippen Sie auf
  „Nochmal versuchen“ oder auf „Trotzdem abschließen“. Dann versucht es die Box beim nächsten
  täglichen Abruf von selbst.
- **„Die Bank möchte eine TAN“:** Geben Sie Ihre PIN noch einmal ein. Danach fragt die Bank nach
  einer TAN. Machen Sie dann weiter wie in Schritt 4.

## Reset-Taste: wenn gar nichts mehr geht

Wenn ein Taster an der Box angeschlossen ist (an GPIO 17 und Masse), können Sie die Einrichtung
neu starten. Das hilft zum Beispiel, wenn sich das WLAN geändert hat oder das Passwort für die
Vertrauensperson vergessen ist. Ein neues WLAN können Sie auch ohne Reset-Taste ändern: Im Bereich für
Vertrauenspersonen gibt es „WLAN ändern“ (im Heimnetz, mit Passwort). „Assistent neu starten“
beginnt erst bei der Bank.

1. Ziehen Sie das Netzteil.
2. Halten Sie den Taster gedrückt.
3. Stecken Sie das Netzteil wieder ein. **Halten Sie den Taster weiter gedrückt, bis etwa
   30 Sekunden nach dem Einschalten.** Die Box prüft den Taster früh beim Start, nur etwa
   10 Sekunden lang; er muss dabei 5 Sekunden am Stück gedrückt sein.
4. Lassen Sie los. Die Box öffnet wieder das WLAN „Auszugsbox-Setup“ (auch wenn ein LAN-Kabel
   steckt). Machen Sie weiter mit Schritt 1.

Ein Passwort brauchen Sie dabei nicht: Wer die Taste drückt, steht ja vor der Box. Das gilt
höchstens 24 Stunden. Ist die Einrichtung bis dahin nicht fertig, beginnen Sie mit der
Reset-Taste von vorn.

Die offene Einrichtung gehört dem ersten Browser, der sie im Heimnetz aufruft (bei der
Ersteinrichtung genauso). Andere Geräte sehen „Einrichtung läuft schon“. Bleibt der erste
Browser 30 Minuten untätig, oder drücken Sie die Reset-Taste erneut, kann ein anderes Gerät
übernehmen.
Ihre bisherigen Bankdaten bleiben gespeichert, bis Sie den Assistenten ganz durchlaufen haben.

Den Taster schließen Sie so an: ein Draht an den Stift **GPIO 17** (Pin 11 der Stiftleiste),
der andere an einen **Masse-Stift (GND)**, zum Beispiel Pin 9. Ein Widerstand ist nicht nötig.
