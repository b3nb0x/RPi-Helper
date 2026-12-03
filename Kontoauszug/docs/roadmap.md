# Wie es weitergeht

Diese Punkte sind geplant, aber noch nicht umgesetzt.

- **LED-Anzeige:** Status-Lampe fest einbauen. Vorbereitet in
  [led-erweiterung.md](led-erweiterung.md).
- **Verschlüsselung der Systempartition:** Auch Konfiguration und gedruckte Auszüge auf der
  Karte schützen. Gründe für das Warten in [sicherheit.md](sicherheit.md#folgeaufgabe-verschlüsselung-der-systempartition).
- **Screenshots:** Bilder der sechs Einrichtungsschritte für das Readme (dort steht bisher
  „Bild folgt“).
- **Geschütztes Setup-WLAN:** „Auszugsbox-Setup“ mit WPA2 verschlüsseln. Das Passwort oder ein
  Kopplungscode (Pairing-Code) steht als Aufkleber auf dem Gerät.
- **Test auf echter Hardware:** Zuerst der [Abnahmetest](abnahmetest.md) auf einem Pi 5, dann
  mehrere Banken (Sparkasse, Volksbank, Direktbanken) und verschiedene TAN-Verfahren.
- **Zwei Dienstbenutzer:** Weboberfläche und Zugangsdaten trennen, damit ein Fehler in der
  Weboberfläche die PIN nicht entschlüsseln kann.
- **Mehrere Banken:** Auszüge von mehr als einer Bank abrufen.
- **Auswahl des TAN-Mediums:** Wer mehrere TAN-Geräte oder Apps hat, wählt im Assistenten aus,
  welches gilt (`tan_medium` in der Konfiguration; bisher gibt es dafür kein Eingabefeld).
