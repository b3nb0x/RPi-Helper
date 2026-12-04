# Installation ohne Raspberry Pi (Debian 13)

Diese Anleitung bringt die Auszugsdruck-Box auf einen eigenen Rechner mit Debian 13: eine
virtuelle Maschine (VM), einen PC oder einen anderen Einplatinenrechner mit Debian oder Armbian.

**Für wen?** Für Fachleute, die Linux-Server betreuen. Für alle anderen bleibt das fertige
[Abbild für den Raspberry Pi](../Readme.md#installation) der richtige Weg.

## Voraussetzungen

- **Debian 13 „trixie“**, 64 Bit: amd64 (PC, VM) oder arm64. Andere Architekturen gehen nicht:
  `requirements.lock` enthält lxml nur für diese beiden.
- **Ein eigener Rechner oder eine eigene VM nur für die Box.** `install.sh` greift tief ins
  System ein:
  - ersetzt `/etc/nftables.conf` durch die Firewall der Box (sie löscht alle anderen Regeln),
  - installiert NetworkManager, CUPS, avahi und unattended-upgrades,
  - legt den Dienstbenutzer `auszugsdruck` an,
  - **schaltet SSH ab** (siehe [Schritt 3](#schritt-3-neu-starten)).
  Laufen firewalld, ufw, Docker oder libvirt oder hat `/etc/nftables.conf` eigene Regeln, bricht
  `install.sh` ab (überstimmen nur mit `--force`).
- **Netzwerkdrucker im selben Heimnetz.** Die Box findet ihn per mDNS. Eine VM braucht deshalb
  eine Netzwerkbrücke (Bridge) ins Heimnetz, kein NAT.
- **TPM 2.0 empfohlen.** Damit schützt die Box die Zugangsdaten (siehe
  [Schlüsselschutz](#schlüsselschutz)). In Proxmox, VirtualBox oder virt-manager fügen Sie der VM
  dafür ein virtuelles TPM (vTPM, Version 2.0) hinzu, **bevor** Sie die Box zum ersten Mal
  starten.
- **Kein Raspberry Pi 4 oder 5.** Auf diesen Geräten erwartet die Box den OTP-Schlüssel, den es
  nur mit Raspberry Pi OS gibt. Mit reinem Debian speichert sie dort keine Zugangsdaten
  („Geräteschlüssel nicht lesbar“). Nehmen Sie für einen Pi das Abbild.
- Zugang zur Konsole des Rechners (Bildschirm oder VM-Konsole), weil SSH danach aus ist.

## Schritt 1: Quellcode holen

```bash
sudo apt install git
sudo git clone https://github.com/b3nb0x/RPi-Helper /opt/RPi-Helper
# optional eine feste Version statt des neuesten Stands:
sudo git -C /opt/RPi-Helper checkout kontoauszug-vX.Y.Z
```

Klonen Sie als root an einen Ort, an dem nur root schreiben darf (wie `/opt`). Sonst lehnt
`update.sh` den Ordner später ab.

**Bankverzeichnis laden.** Das Verzeichnis der Bankleitzahlen ist nicht im Repo. Ohne diese
Datei meldet der Assistent bei der Bank „Das Bankverzeichnis fehlt auf der Box“. Laden Sie es
einmal vor der Installation (braucht Internet, nur Python-Standardbibliothek):

```bash
sudo python3 /opt/RPi-Helper/Kontoauszug/build/fetch-blz.py
```

Die Datei landet in `assistant/data/blz.csv` und wird von `install.sh` mitkopiert.

## Schritt 2: Installieren

```bash
sudo /opt/RPi-Helper/Kontoauszug/scripts/install.sh [--hostname] [--force]
```

| Option | Wirkung |
|---|---|
| `--hostname` | Benennt den Rechner in `auszugsbox` um, wie beim Pi. Ohne diese Option behält er seinen Namen und ist unter `http://<rechnername>.local` erreichbar. |
| `--force` | Ersetzt eine eigene `/etc/nftables.conf`. Ohne diese Option bricht `install.sh` ab, wenn die Datei eigene Regeln enthält. Debians unveränderte Standarddatei ersetzt es auch ohne `--force`. Sichern Sie Ihre Regeln vorher. |

Was sonst noch passiert:

- **NetworkManager nur für WLAN.** War NetworkManager noch nicht installiert, verwaltet er nur
  WLAN-Geräte (`/etc/NetworkManager/conf.d/90-auszugsdruck-wifi-only.conf`). Ihre bisherige
  Kabelverbindung (ifupdown oder systemd-networkd) bleibt, wie sie ist. Das Kabelprofil
  `kabel` des Pi legt `install.sh` hier nicht an. Verwaltet NetworkManager das Kabel nicht, zeigt
  die Sicherheitsanzeige bei „Verbindung jetzt“ nur ein WLAN oder „Unbekannt“.
- **TPM-Bibliotheken.** Die tss2-Bibliotheken, die `systemd-creds` für das TPM braucht,
  installiert `install.sh` mit, wenn Debian sie anbietet.
- Am Ende nennt `install.sh` die Adresse des Assistenten und die IP-Adressen. Hat der Rechner
  kein WLAN-Gerät, das NetworkManager verwaltet, kommt ein Hinweis: Die Einrichtung geht dann
  über das Kabelnetz.

## Schritt 3: Neu starten

```bash
sudo reboot
```

Erst beim Start legt `firstboot.sh` den Geräteschlüssel an und der Assistent startet.

**SSH ist danach aus.** `install.sh` schaltet `ssh.service` auf einer frischen Box ab. Nach der
Einrichtung können Sie SSH im Bereich „Für Vertrauenspersonen“ wieder einschalten
([betrieb.md](betrieb.md#der-bereich-für-vertrauenspersonen)). Die Firewall lässt Port 22 und 80
nur aus privaten Netzen zu.

## Schritt 4: Einrichten

Öffnen Sie im Browser `http://<rechnername>.local` (mit `--hostname`:
`http://auszugsbox.local`) oder `http://<IP-Adresse>`.

Ohne WLAN-Gerät gibt es kein Setup-WLAN. Der Assistent beginnt trotzdem mit **Schritt 1:
WLAN** (als Ersatz für das Kabel). Ohne WLAN-Gerät tippen Sie dort auf „Ich habe kein WLAN“ und
beantworten die Frage nach dem Computer. Die Sicherheitsanzeige zeigt danach „Kein
WLAN-Rückfall“ (Wort: mittel). Der Ablauf ist danach derselbe wie beim Pi, siehe
[einrichtung.md](einrichtung.md#schritt-2-bank).

## Produkt-ID für FinTS

Eine Installation aus dem Quellcode hat **keine** FinTS-Produkt-ID. Ohne sie meldet der Assistent
„Der Box fehlt eine Einstellung“ und die Statusseite „Produkt-ID fehlt“.

Jeder, der die Box selbst betreibt, braucht eine eigene Registrierung bei der Deutschen
Kreditwirtschaft (kostenlos, auf hbci-zka.de). Die Produkt-ID aus dem offiziellen Abbild ist für
dieses Abbild registriert, nicht für Ihre Installation.

Tragen Sie die ID **vor der Einrichtung** ein (die Datei gehört root, der Dienstbenutzer kann sie
nicht ändern):

```bash
echo 'AUSZUGSDRUCK_PRODUCT_ID=IhreProduktID' | sudo tee /etc/default/auszugsdruck
sudo systemctl restart auszugsdruck-assistant
```

## Schlüsselschutz

Die Zugangsdaten liegen verschlüsselt in `/var/lib/auszugsdruck/secrets.bin`. Woher der
Schlüssel kommt, entscheidet `firstboot.sh` beim ersten Start:

| Rechner | Schlüssel | Was das bedeutet |
|---|---|---|
| Mit TPM 2.0 | Zufälliger Schlüssel, mit `systemd-creds` an das TPM gebunden, in `/var/lib/auszugsdruck-key/device.cred` | Die Festplatte oder das VM-Abbild allein ist wertlos. **Nicht** geschützt: Wer den ganzen Rechner hat oder ihn mit einem anderen System startet (z. B. USB-Stick), kann den Schlüssel entsperren – gebunden ist nur an den Secure-Boot-Zustand (PCR 7). Wird das TPM gelöscht, die Platte umgesteckt oder ändern sich Secure Boot, BIOS oder die Secure-Boot-Sperrliste (dbx), kann die Box ihre Zugangsdaten nicht mehr lesen. |
| Ohne TPM | Schlüsseldatei `/var/lib/auszugsdruck/secret.key` auf der Platte | Wer die Platte hat, kann die Zugangsdaten entschlüsseln. Die Statusseite zeigt einen Hinweis. |
| VM (mit oder ohne vTPM) | wie oben | Wer den Host oder Hypervisor verwaltet, kann alles lesen. Der Zustand des vTPM liegt auf dem Host: Wer die VM samt vTPM kopiert, hat auch den Schlüssel. |

**Schlüssel verloren** (Statusseite meldet „Geräteschlüssel nicht lesbar“): als root
`rm /var/lib/auszugsdruck-key/device.cred /var/lib/auszugsdruck/secrets.bin`, neu starten
und den Assistenten über das Admin-Menü erneut durchlaufen.

Fügen Sie das TPM hinzu, bevor die Box Zugangsdaten speichert. Gibt es schon `secrets.bin`,
nutzt die Box ein später hinzugefügtes TPM nicht (sonst würden die alten Daten unlesbar). Mehr in
[sicherheit.md](sicherheit.md#verschlüsselte-zugangsdaten).

## Grenzen

- **Keine Reset-Taste.** PCs und VMs haben keine GPIO-Stifte. Bank oder Drucker ändern Sie über
  „Assistent neu starten“ im Bereich „Für Vertrauenspersonen“ (Anmeldung mit dem Admin-Passwort).
  Das WLAN ändern Sie dort mit „WLAN ändern“. Für ein vergessenes Admin-Passwort gibt es ohne
  Taste keinen vorgesehenen Weg.
- **Setup-WLAN nur mit WLAN-Karte, die NetworkManager verwaltet.** Ohne eine solche Karte läuft
  die Einrichtung immer im Kabelnetz. Mit WLAN-Karte startet das Setup-WLAN „Auszugsbox-Setup“,
  wenn die Box beim ersten Start keine Internetverbindung findet. Eine eingerichtete Box öffnet
  es nie von selbst, auch nicht ohne Netz (eine Reset-Taste gibt es hier nicht).
- **USB-Drucker in einer VM** müssen Sie per USB-Durchreichung (Passthrough) an die VM geben.
  Wie beim Pi gehen per USB nur HP-Drucker, die HPLIP kennt.
- **Getestet** wird in der CI nur die Installation selbst (Debian-13-Container auf amd64 und
  arm64: `install.sh`, Import der App, Prüfung der systemd-Units, zweiter Lauf als Update).
  Start, TPM und Einrichtung prüft die CI nicht.

## Updates

**Debian-Sicherheitsupdates** spielt `unattended-upgrades` täglich ein, ohne automatischen
Neustart.

**Programm der Box:** neuen Stand holen und mit `update.sh` einspielen. Einstellungen und
Zugangsdaten bleiben erhalten.

```bash
sudo git -C /opt/RPi-Helper pull          # oder: checkout kontoauszug-vX.Y.Z
sudo /opt/auszugsdruck/app/scripts/update.sh /opt/RPi-Helper/Kontoauszug
sudo /opt/auszugsdruck/app/scripts/update.sh --rollback   # zurück zur vorigen Version
```

Der Ordner muss root gehören und darf für niemanden sonst beschreibbar sein, auch die
übergeordneten Ordner nicht. Das vorhandene Bankverzeichnis bleibt erhalten. Für ein neues
Bankverzeichnis führen Sie vorher wieder `fetch-blz.py` aus. Mehr in
[betrieb.md](betrieb.md#update).
