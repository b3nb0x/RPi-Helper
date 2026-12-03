# Erweiterung: Status-Lampe (LED)

> **Status: vorbereitet, nicht aktiviert.** Das Beispielskript liegt bei, wird aber nicht
> automatisch gestartet. Es gibt keine systemd-Unit dafür im Abbild.

## Was die Lampe zeigen soll

Eine grüne LED (Leuchtdiode, eine kleine Lampe) an der Box zeigt den Zustand auf einen Blick:

- **leuchtet dauerhaft:** Alles gut.
- **blinkt (halbe Sekunde an, halbe Sekunde aus):** Etwas stimmt nicht, oder die Einrichtung ist
  nötig. Was genau, steht auf der Statusseite `http://auszugsbox.local`.

Das Skript `scripts/led-status.py` fragt dazu jede halbe Sekunde den Gesamtzustand ab
(`common.status.overall()`, derselbe Wert wie auf der Statusseite).

## Anschließen

Sie brauchen eine LED und einen Widerstand mit **330 Ω** (Ohm). Der Widerstand begrenzt den
Strom, damit LED und Pi nicht kaputtgehen.

```
GPIO 27 (Pin 13) ──[ 330 Ω ]──►|── GND (Pin 14)
                             LED
                    langes Bein (+) zum Widerstand,
                    kurzes Bein (−) an GND
```

- Das Skript nutzt **GPIO 27** (BCM-Nummer, Pin 13 der Stiftleiste). Ein anderer Pin geht auch;
  dann `LED_GPIO` im Skript ändern.
- GPIO 17 ist schon für die Reset-Taste vergeben.
- Schalten Sie den Pi vor dem Anschließen aus.

## Von Hand ausprobieren

Mit SSH auf der Box (siehe [betrieb.md](betrieb.md)):

```bash
cd /opt/auszugsdruck/app
sudo -u auszugsdruck /opt/auszugsdruck/venv/bin/python scripts/led-status.py
```

Mit Strg+C beenden. Der Benutzer `auszugsdruck` darf die GPIO-Pins nur nutzen, wenn er in der
Gruppe `gpio` ist (`sudo usermod -aG gpio auszugsdruck`). Sonst das Skript zum Testen mit `sudo`
starten.

**Hinweis:** Das Skript öffnet fest `/dev/gpiochip0`. Je nach Kernel liegt die Stiftleiste des
Pi 5 auf `gpiochip0` oder `gpiochip4`. Leuchtet nichts, `gpioinfo` aufrufen und die Zeile `GPIO27`
suchen. Die Reset-Taste (`scripts/reset-button.py`) sucht den richtigen Chip schon selbst; so
sollte man es beim Aktivieren auch für die LED machen.

## Später dauerhaft einschalten

Eine Unit-Datei anlegen, zum Beispiel `/etc/systemd/system/auszugsdruck-led.service`:

```ini
[Unit]
Description=Auszugsdruck: Status-LED
After=auszugsdruck-firstboot.service

[Service]
User=auszugsdruck
Group=auszugsdruck
SupplementaryGroups=gpio
WorkingDirectory=/opt/auszugsdruck/app
ExecStart=/opt/auszugsdruck/venv/bin/python scripts/led-status.py
Restart=on-failure
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes

[Install]
WantedBy=multi-user.target
```

Dann:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now auszugsdruck-led.service
```

Wer das fest ins Abbild übernehmen will, legt die Unit unter `scripts/systemd/` ab und aktiviert
sie in `scripts/install.sh`.
