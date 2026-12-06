# Abnahmetest auf einem echten Raspberry Pi

Diese Liste ist für den ersten echten Durchlauf. Haken Sie jeden Punkt ab. Klappt etwas nicht,
notieren Sie die Meldung und den Zeitpunkt.

**Wichtig: Nehmen Sie ein eigenes Testgerät.** Auf Pi 4 und Pi 5 schreibt der erste Start den
OTP-Schlüssel fest in den Chip. Das lässt sich nicht rückgängig machen. Ein Pi 3B+ ist als
erstes Testgerät ideal: Er hat keinen OTP-Speicher, es wird nichts eingebrannt (die
Schlüsselprüfungen unten gelten dort nicht, die Box arbeitet mit Schlüsseldatei und Warnung).

**Konsole:** HDMI und Tastatur helfen nicht, das Passwort des Benutzers `auszugsbox` ist
gesperrt. Legen Sie vor dem ersten Start auf der Testkarte einen SSH-Schlüssel ab
(`/home/auszugsbox/.ssh/authorized_keys`, Ordner 0700, Datei 0600, Besitzer `auszugsbox`).
SSH schalten Sie erst nach der Einrichtung im Bereich „Für Vertrauenspersonen“ ein (Schritt 11).
Die Prüfungen „auf der Konsole“ aus Schritt 4 machen Sie deshalb nach Schritt 11.

Sie brauchen: Test-Pi mit Netzteil, microSD-Karte, iPhone und Android-Handy, LAN-Kabel,
Drucker, echten Onlinebanking-Zugang mit chipTAN (Flackergrafik) oder pushTAN, einen Taster an
GPIO 17, eine Uhr.

## Die Schritte

1. [ ] **Abbild mit Produkt-ID bauen.** Secret `FINTS_PRODUCT_ID` gesetzt, Tag-Bau grün.
   Release prüfen: `gh attestation verify <zip> -R b3nb0x/RPi-Helper`, dann entpacken und
   `sha256sum -c SHA256SUMS`.
2. [ ] **Karte beschreiben ohne Anpassungen.** Raspberry Pi Imager: eigenes Image, bei
   „Einstellungen anpassen?“ **Nein** (kein WLAN, kein Benutzer, kein SSH).
3. [ ] **Zeit bis zum Hotspot messen.** Ohne LAN-Kabel einschalten. Nach wie vielen Minuten
   erscheint „Auszugsbox-Setup“? (Erwartung: etwa 2 Minuten.)
4. [ ] **Auf der Konsole prüfen** (nach Schritt 11, siehe oben):
   - `systemctl status auszugsdruck-firstboot auszugsdruck-assistant` → beide ohne Fehler
   - `sudo nft list ruleset` → eingehend nur 80/443/22 aus privaten Netzen, mDNS
   - `sudo nft list chain inet filter hotspot` → Kette ist **leer** (DHCP/DNS nur während des
     Setup-WLANs offen)
   - `ls -l /run/auszugsdruck/device.key` → vorhanden, `-rw-r----- root auszugsdruck`
   - `ls /var/lib/auszugsdruck/secret.key` → **existiert nicht** (sonst nutzt die Box den
     Ersatzschlüssel)
5. [ ] **Captive Portal.** iPhone und Android mit „Auszugsbox-Setup“ verbinden: Öffnet sich
   die Seite von selbst? Wenn nicht: `http://10.42.0.1` geht?
6. [ ] **WLAN.** Erst ein falsches Passwort → Fehlermeldung, Box bleibt erreichbar. Dann das
   richtige → „Verbunden!“ mit Adresse. Umschalten, Handy zurück ins Heim-WLAN,
   `http://auszugsbox.local` öffnet Schritt 2.
7. [ ] **LAN-Kabel-Weg.** Karte neu beschreiben, mit LAN-Kabel einschalten: Es erscheint
   **kein** Hotspot, `http://auszugsbox.local` beginnt bei „WLAN für den Notfall“. Heim-WLAN
   eintragen → „Verbunden!“, das Handy bleibt verbunden → „WLAN speichern und weiter“ → Bank.
   Einrichtung fertig machen (Schritte 8–11), dann **Kabel ziehen**: Nach kurzer Zeit ist
   die Statusseite über WLAN erreichbar, `sudo systemctl start auszugsdruck-sync.service` klappt.
8. [ ] **Einmal falsche PIN.** Meldung „Anmeldename oder PIN falsch“, die Box versucht es nicht
   selbst noch einmal. Später, falls die gespeicherte PIN falsch wird (zum Beispiel PIN bei der
   Bank geändert): Abruf starten → Status „Zugangsdaten prüfen“, Datei
   `/var/lib/auszugsdruck/auth_failed` existiert, ein zweiter Abruf fragt die Bank nicht.
9. [ ] **Echte TAN.** chipTAN mit Flackergrafik oder pushTAN klappt. Danach
   `journalctl -u auszugsdruck-assistant -u auszugsdruck-sync` durchsuchen: keine PIN, keine TAN.
10. [ ] **Drucker.** Die Box findet den Drucker, die Testseite kommt. `lpstat -v` zeigt die
    Warteschlange `auszugsbox`.
11. [ ] **Erster Abruf.** Je Konto höchstens 2 Auszüge gedruckt.
    `systemctl list-timers 'auszugsdruck*'` zeigt Abruf- und Druck-Timer.
    SSH ist aus (`ssh auszugsbox@auszugsbox.local` wird abgelehnt). Jetzt SSH im Admin-Bereich
    einschalten und Schritt 4 nachholen.
12. [ ] **Neustart.** Box neu starten, dann `sudo systemctl start auszugsdruck-sync.service`:
    Abruf klappt **ohne** TAN.
13. [ ] **Drucker aus.** Neuen Auszug in die Warteschlange legen (siehe
    [betrieb.md](betrieb.md#wo-liegen-die-dateien)) → Status „Kein Drucker gefunden“.
    Drucker an → Auszug kommt innerhalb von 15 Minuten.
14. [ ] **Router aus.** Status „WLAN fehlt“ bzw. „Bank nicht erreichbar“. Box neu starten,
    während der Router aus ist: Es erscheint **kein** „Auszugsbox-Setup“. Router an → wieder
    „Alles gut“ nach dem nächsten Abruf.
15. [ ] **Reset-Taste und Stromausfall.**
    - Taster beim Einstecken halten: Hotspot und Assistent öffnen sich ohne Passwort.
    - Strom während Abruf und während Druck ziehen: Danach keine halben PDFs in `queue/` oder
      `gedruckt/`. Ein beim Druck unterbrochener Auszug wird **noch einmal** gedruckt (lieber
      doppelt als verloren), kein anderer Auszug doppelt.
    - Zweiter Browser während der offenen Einrichtung: „Einrichtung läuft schon“.
16. [ ] **Hotspot-Weg, dann Kabel.** Box über das Setup-WLAN einrichten (Schritte 5–6), danach
    ein LAN-Kabel einstecken: `nmcli -t -f NAME,DEVICE connection show --active` zeigt `kabel`,
    `ip route` nimmt die Standardroute über das Kabel (metric 100). Kabel ziehen → weiter über
    WLAN.
17. [ ] **„Ich habe kein WLAN“.** Mit LAN-Kabel neu einrichten, in Schritt 1 „Ich habe kein
    WLAN“ tippen. „Ja“ → Seite „Merken Sie sich die Adresse“ mit Adresse, weiter zur Bank.
    „Nein“ (zweiter Durchlauf) → gleich weiter zur Bank. Danach: Statusseite „Sicherheit:
    mittel“, Admin-Bereich „Kein WLAN-Rückfall“. „WLAN ändern“ im Admin-Bereich trägt ein WLAN
    nach, ohne Reset-Taste.
18. [ ] **Sicherheitsanzeige.** Nach der Einrichtung mit WPA2-WLAN, starkem Passwort, SSH aus
    und `ipps`-Drucker: Statusseite „Sicherheit: gut“. SSH einschalten → „mittel“ (Admin-Bereich:
    „Fernzugang (SSH): Eingeschaltet“), wieder aus → „gut“. Ein Netzwerkdrucker ohne `ipps`
    → „mittel“. „Geräte im Netz“ zeigt eine plausible Zahl.
