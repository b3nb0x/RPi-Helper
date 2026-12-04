# Diskrescue – Daten von kaputten Festplatten retten

![Die defekte Platte und die Zielplatte hängen am Raspberry Pi; bedient wird er im Browser](docs/img/diskrescue.svg)

## Was macht die Box?

Diskrescue ist ein kleiner Computer (ein Raspberry Pi). Er holt Ihre Fotos, Dokumente und
anderen Dateien von einer Festplatte, die Ihr Computer nicht mehr lesen kann. Die Daten legt er
auf eine zweite, gesunde Festplatte. Diese Platte heißt hier **Zielplatte**.

Sie bedienen die Box im Browser, mit dem Handy oder dem Laptop. Sie müssen keine Befehle
eintippen und nichts installieren.

**Das Wichtigste zuerst:** Die Box **schreibt nie** auf die defekte Platte. Sie liest sie nur.
Sie können nichts kaputtmachen, was nicht schon kaputt ist.

## Wann hilft die Box?

| Was passiert ist | Hilft die Box? |
|---|---|
| Windows sagt „Sie müssen den Datenträger formatieren“ oder zeigt die Platte als **RAW** | Ja |
| Die Platte erscheint in der Datenträgerverwaltung als „Nicht zugeordnet“ (Partition gelöscht) | Ja |
| Das Inhaltsverzeichnis der Platte (bei NTFS die **MFT**) ist kaputt | Ja, die Dateien kommen aber evtl. ohne Namen zurück |
| Die Platte ist sehr langsam, hängt oder meldet Lesefehler | Ja, genau dafür ist sie gebaut |
| Versehentlich formatiert | Meistens, aber ohne Ordner und Namen |
| Die Platte **klackert, piept oder dreht nicht an** | **Nein.** Bitte sofort ausschalten und zu einem Datenrettungslabor bringen. Jeder weitere Versuch kann die Daten zerstören. |
| RAID oder Apple-Platten (APFS) | Nein (nicht in dieser Version) |

## Bevor Sie anfangen – bitte nicht tun

- Lassen Sie Windows die defekte Platte **nicht formatieren** und **nicht reparieren**.
- Starten Sie **kein** `chkdsk` und keine anderen Reparaturprogramme.
- Kopieren Sie **nichts** auf die defekte Platte.

Jeder Schreibversuch kann die Daten überschreiben, die noch zu retten sind.

## Was Sie brauchen

- einen **Raspberry Pi 4 oder 5** und das **passende Original-Netzteil**
- eine **microSD-Karte** mit mindestens 16 GB
- ein **Netzwerkkabel** (LAN-Kabel) vom Raspberry Pi zu Ihrem Router
- eine **Zielplatte**, am besten **doppelt so groß** wie die defekte Platte
  (mindestens aber größer). Beispiel: Die defekte Platte hat 1 TB, dann nehmen Sie eine
  Zielplatte mit 2 TB oder mehr. Warum? Die Box legt zuerst eine komplette Kopie der defekten
  Platte an und kopiert danach die Dateien daraus noch einmal heraus.
- Strom für die Platten:
  - **3,5-Zoll-Platten** (große Platten) brauchen immer ein **eigenes Netzteil**.
  - **2,5-Zoll-Platten** (Notebook-Platten) bekommen am Raspberry Pi oft zu wenig Strom.
    Nehmen Sie einen **USB-Hub mit eigenem Netzteil**. Zu wenig Strom sieht aus wie eine
    kaputte Platte und macht die Rettung schlechter.
- für ausgebaute Platten: einen **USB-SATA-Adapter** (ein Kabel, mit dem man eine
  Festplatte per USB anschließt)
- ein Handy, Tablet oder Laptop im selben Netzwerk
- einen Computer, um die Speicherkarte einmal zu beschreiben

## Installation

1. Laden Sie das neueste Abbild aus den
   [GitHub Releases](https://github.com/b3nb0x/RPi-Helper/releases) herunter. Die Datei heißt
   `diskrescue-diskrescue-v….zip`. Entpacken Sie sie.
   Ein Abbild (englisch „Image“) ist der komplette Inhalt der Speicherkarte in einer Datei.
2. Öffnen Sie den [Raspberry Pi Imager](https://www.raspberrypi.com/software/) am Computer.
   - Gerät: **Raspberry Pi 4** oder **Raspberry Pi 5**
   - Betriebssystem: **Eigenes Image verwenden** („Use custom“) → die Datei `….img.xz`
   - Speicher: Ihre microSD-Karte
   - Wenn der Imager fragt, ob Sie Einstellungen anpassen möchten: **Nein**.
3. Stecken Sie die Karte in den Raspberry Pi. Stecken Sie das Netzwerkkabel ein.
   Schließen Sie zuletzt das Netzteil an. Nach etwa zwei Minuten ist die Box bereit.

Starten Sie die Box **immer von der SD-Karte**, nicht von einer USB-Platte.

## Bedienung in 5 Schritten

### 1. Seite öffnen

Öffnen Sie im Browser **http://diskrescue.local**.

Klappt das nicht (bei manchen Android-Handys)? Dann schauen Sie in Ihrem Router nach, welche
Adresse das Gerät **diskrescue** hat (z. B. `192.168.178.42`), und tippen Sie diese Adresse ein.
Bei der FRITZ!Box steht das unter *Heimnetz → Netzwerk*.

### 2. Platten anschließen

Schließen Sie die **defekte Platte** und die **Zielplatte** per USB an. Klicken Sie auf
**Neu laden**. Jede Platte erscheint als eigene Karte:

![Startseite: Speicherkarte der Box, die defekte Platte rot markiert, die Zielplatte grün](docs/img/platten.png)

Auf jeder Karte steht:

| Angabe | Bedeutung |
|---|---|
| Name und Größe | So steht es meist auch auf dem Aufkleber der Platte |
| **Zustand** | Was die Platte selbst über sich meldet (SMART, siehe unten) |
| Partitionen | Die Bereiche auf der Platte. „Keine Partitionen erkannt“ ist bei einer defekten Platte normal |
| USB · Seriennummer · /dev/sda | Wie die Platte angeschlossen ist. Damit unterscheiden Sie zwei gleiche Platten |

**Zustand (SMART)**

| Anzeige | Bedeutung |
|---|---|
| 🟢 Gesund | Die Platte meldet keine Fehler |
| 🟡 Hat Fehler (… defekte Bereiche) | Die Platte hat defekte Stellen. Typisch für die defekte Platte. Für die Zielplatte **nicht** geeignet |
| 🔴 Stark beschädigt | Die Platte meldet selbst, dass sie bald ausfällt. Retten Sie so bald wie möglich |
| ⚪ Keine Angabe | Der USB-Adapter gibt keine Auskunft. Das ist kein Fehler |

Die Box fragt den Zustand nur selten ab. Eine sterbende Platte soll nicht unnötig arbeiten.

### 3. Auswählen: defekt und Ziel

- Bei der kaputten Platte klicken Sie auf **defekt**. Die Karte wird rot.
- Bei der gesunden, großen Platte klicken Sie auf **Ziel**. Die Karte wird grün.
- Unter **Wie oft schwierige Stellen erneut lesen?** lassen Sie **Einmal (empfohlen)**.
- Klicken Sie auf **Auswahl speichern**.

Unter **2. Rettung starten** prüft die Box Ihre Auswahl. Wenn etwas nicht passt, steht dort in
Rot, was zu tun ist, zum Beispiel „Die Zielplatte ist zu klein“.

**Neue Zielplatte?** Ist die Zielplatte leer oder für die Box nicht beschreibbar, erscheint
der Kasten **Zielplatte vorbereiten**. Tippen Sie `FORMATIEREN` ein und klicken Sie auf den
roten Knopf. **Alles auf der Zielplatte wird dabei gelöscht.** Danach können Windows und Mac
die Platte lesen (Dateisystem exFAT). Für die defekte Platte erscheint dieser Knopf nie.

### 4. Rettung starten

Klicken Sie auf **Rettung starten**. Oben sehen Sie jetzt, wie weit die Box ist:

![Rettung läuft: Schritt 1 von 3, Fortschrittsbalken bei 41 Prozent](docs/img/rettung.png)

- **Gerettet:** So viel der Platte ist schon kopiert.
- **Nicht lesbar:** Diese Stellen konnte die Box (noch) nicht lesen.
- **Anhalten:** hält die Rettung an. Mit **Weitermachen** geht es genau dort weiter.

Das dauert lange: Eine gesunde 1-TB-Platte braucht etwa 3 Stunden. Eine beschädigte Platte
kann **mehrere Tage** brauchen. Sie können die Seite schließen; die Box arbeitet weiter.
Steht dort „Unterbrochen“, klicken Sie auf **Weitermachen**. War der Strom weg, zeigt die
Box nach dem Einschalten wieder die Startseite: Klicken Sie einfach erneut auf
**Rettung starten**. Die Box macht dort weiter, wo sie aufgehört hat.

### 5. Fertig – Daten abholen

![Fertig: 48213 Dateien gerettet, Knopf „Zusätzlich gelöschte Dateien suchen“](docs/img/fertig.png)

1. Klicken Sie auf **Platten sicher entfernen**. Erst dann die Platten abziehen.
2. Schließen Sie die Zielplatte an Ihren Computer an. Im Ordner `Diskrescue` liegen:

```
Diskrescue/
└── usb-WD_Elements_2621_575834-0:0/    ← ein Ordner pro defekter Platte
    ├── Dateien/                         ← Ihre Dateien mit Ordnern und Namen
    │   └── Partition-1/
    ├── Gefunden/                        ← einzelne Dateien ohne Namen (falls nötig)
    │   └── datei.1/  f0012345.jpg  f0012346.docx …
    ├── abbild.img                       ← die Kopie der defekten Platte
    └── abbild.map                       ← Notizen der Box, was schon kopiert ist
```

- Schauen Sie zuerst in **Dateien**. Dort sieht alles so aus wie früher.
- Fehlt etwas? Klicken Sie auf **Zusätzlich gelöschte Dateien suchen**. Die Box durchsucht
  dann die Kopie nach Fotos, Dokumenten, Musik usw. Diese Dateien landen in **Gefunden**,
  aber **ohne ihre alten Namen und Ordner**.
- `abbild.img` und `abbild.map` können Sie löschen, wenn Sie alles haben. Solange Sie sie
  behalten, kann ein Fachmann später noch mehr versuchen, ohne die defekte Platte erneut zu
  belasten.

**Box ausschalten:** Klicken Sie auf **Box ausschalten** und warten Sie etwa 20 Sekunden,
bis die grüne Lampe nicht mehr blinkt. Dann den Stecker ziehen.

## Was die Box im Hintergrund macht

1. **Kopie anlegen.** Das Programm [GNU ddrescue](https://www.gnu.org/software/ddrescue/)
   kopiert die defekte Platte Stück für Stück in die Datei `abbild.img`. Zuerst holt es
   alles, was leicht geht. Danach versucht es die schwierigen Stellen erneut (so oft wie unter
   *Wie oft schwierige Stellen erneut lesen?* eingestellt). In `abbild.map` merkt es sich,
   was fertig ist. Darum kann es nach einer Pause genau dort weitermachen.
   Ab jetzt arbeitet die Box **nur noch mit der Kopie**. Die defekte Platte wird geschont.
2. **Dateien suchen.** Die Box öffnet die Kopie **nur zum Lesen** und sucht die Partitionen
   (NTFS von Windows, exFAT, FAT, ext4 von Linux). Ist die Partitionstabelle gelöscht, sucht
   sie in der Kopie nach dem Anfang eines NTFS-Laufwerks (dem „Bootsektor“) und öffnet es dort.
   Das kann bei großen Platten einige Stunden dauern.
3. **Dateien retten.** Wurde ein Laufwerk gefunden, kopiert die Box alle Dateien mit Ordnern
   und Namen nach `Dateien`. Wurde nichts gefunden, sucht
   [PhotoRec](https://www.cgsecurity.org/wiki/PhotoRec) einzelne Dateien an ihrem typischen
   Inhalt (z. B. „so fängt ein JPEG-Foto an“) und legt sie in `Gefunden` ab.

**Schutz der defekten Platte:**

- Jede angeschlossene Platte ist sofort **schreibgeschützt**. Nur die gewählte Zielplatte wird
  beim Start beschreibbar gemacht.
- Die defekte Platte wird nie eingehängt (also nie wie ein Laufwerk geöffnet).
- Programme, die Platten automatisch öffnen oder „reparieren“, sind auf der Box nicht installiert.
- Die SD-Karte der Box kann man nicht auswählen. Defekt und Ziel müssen verschiedene Platten sein.
- Platten werden über ihre Seriennummer erkannt, nicht über die Reihenfolge beim Einstecken.

## Netzwerk und Sicherheit

- Die Seite ist nur im **eigenen Netzwerk** erreichbar (Heimnetz oder ein Laptop direkt am
  Kabel), nicht aus dem Internet. Es gibt keinen Fernzugang und kein SSH.
- Es gibt **keine Anmeldung**. Jeder im Heimnetz kann die Seite öffnen. Die Box zeigt aber
  keine Dateien an und bietet keine Downloads an. Das Schlimmste, was ein Fremder im Netz tun
  könnte, ist die **Zielplatte** zu formatieren. Die defekte Platte bleibt immer geschützt.
  Nutzen Sie die Box darum nur in einem Netz, dem Sie vertrauen.
- Die Box installiert Sicherheitsupdates von selbst, solange sie Internet hat.

## Probleme und Lösungen

| Problem | Lösung |
|---|---|
| `diskrescue.local` öffnet sich nicht | Die Adresse im Router nachsehen (siehe Schritt 1). Prüfen, ob das Netzwerkkabel steckt. |
| Eine Platte erscheint nicht | Auf **Neu laden** klicken. Anderes USB-Kabel oder anderen Anschluss probieren. Bei 2,5-Zoll-Platten einen USB-Hub mit Netzteil nehmen. |
| Gelbe Meldung „Zu wenig Strom!“ | Original-Netzteil nehmen. Platten über einen USB-Hub mit eigenem Netzteil anschließen. |
| „Die Zielplatte ist zu klein“ | Eine größere Zielplatte nehmen (größer als die defekte Platte). |
| „Die Zielplatte muss zuerst formatiert werden“ | Kasten **Zielplatte vorbereiten** benutzen. Achtung: löscht die Zielplatte. |
| „Zu wenig freier Platz auf der Zielplatte“ | Auf der Zielplatte Platz schaffen oder sie vorbereiten (formatieren). |
| „Die Zielplatte ist voll“ (nach Schritt 1) | Die Kopie ist fertig, aber für die Dateien reicht der Platz nicht. Eine größere Zielplatte nehmen. |
| „Eine Platte hat keine eindeutige Kennung“ | Manche billigen USB-Adapter melden keine Seriennummer. Einen anderen Adapter nehmen. |
| Die Rettung bleibt lange bei derselben Zahl stehen | Normal bei stark beschädigten Stellen. Geduld. Wird es gar nicht besser: **Anhalten**, Einstellung auf „Gar nicht“ stellen, **Weitermachen**. |
| Nach der Rettung fehlen Dateien | **Zusätzlich gelöschte Dateien suchen** klicken, dann im Ordner `Gefunden` schauen. |
| Die Platte klackert | Sofort **Anhalten** und **Box ausschalten**. Platte zu einem Datenrettungslabor bringen. |

## Für Entwickler

### Aufbau

| Pfad | Inhalt |
|---|---|
| `rescue/app.py` | Flask-Weboberfläche (Port 80, waitress): Platten, Auswahl, Start/Stopp, `/status` als JSON |
| `rescue/disks.py` | reine Funktionen: lsblk- und smartctl-JSON auswerten, Auswahl prüfen |
| `rescue/system.py` | alles mit Systemzugriff (lsblk, `/dev/disk/by-id`, Helper, Auftragsstatus); `DISKRESCUE_DEMO` für Testdaten |
| `rescue/mapfile.py` | Fortschritt aus der ddrescue-Mapdatei |
| `rescue/ntfsscan.py` | sucht NTFS-Bootsektoren in einem Abbild ohne Partitionstabelle |
| `scripts/helper` | Root-Helper (einziger sudo-Eintrag): `smart`, `format`, `start`, `stop`, `eject`, `poweroff`; prüft jedes Argument |
| `scripts/job` | die Rettung (ddrescue → Abbild öffnen → rsync / photorec), läuft als `systemd-run`-Unit `diskrescue-job` |
| `scripts/60-diskrescue-ro.rules` | udev: jede neue Platte ist sofort schreibgeschützt |
| `scripts/install.sh` | installiert alles auf Raspberry Pi OS Lite (auch ohne Image) |
| `build/` | pi-gen-Stage, Konfiguration, `screenshots.py` |
| `tests/` | pytest; der Helper wird mit gefälschten Systemprogrammen getestet |

Die Weboberfläche läuft als Benutzer `diskrescue` ohne Root-Rechte. Alles mit Root-Rechten
geht über `scripts/helper`, der Platten nur als `/dev/disk/by-id/…` annimmt und die
Speicherkarte, gleiche Platten, laufende Aufträge und zu wenig Platz ablehnt.

### Tests und Screenshots

```bash
cd Diskrescue
pip install -e . pytest ruff pyyaml
ruff check . && pytest -q

# Weboberfläche mit Testdaten ansehen (idle | running | done), ohne Root, ohne Platten:
DISKRESCUE_DEMO=running DISKRESCUE_PORT=8080 python3 -m rescue

# Bilder in docs/img neu erzeugen:
pip install playwright && playwright install chromium
python3 build/screenshots.py
```

### Image bauen

- **Release:** einen Tag `diskrescue-vX.Y.Z` pushen. Der Workflow
  `.github/workflows/diskrescue-release.yml` baut das Image mit pi-gen auf einem
  arm64-Runner (45–90 Minuten) und hängt es mit `SHA256SUMS` und Herkunftsnachweis an ein
  GitHub Release. Prüfen: `gh attestation verify <zip> -R b3nb0x/RPi-Helper`.
- **Lokal:** siehe Kommentar in `build/config`.
- **Auf einem vorhandenen Raspberry Pi OS Lite:** `sudo Diskrescue/scripts/install.sh`.

### Bekannte Grenzen (v0.1)

- Noch **nicht auf echter Hardware getestet**: der photorec-Aufruf ohne Terminal (`/cmd`),
  der NetworkManager-Fallback auf 169.254.x.x bei direkt angeschlossenem Laptop,
  SMART hinter verschiedenen USB-Adaptern.
- Ist der **erste** NTFS-Bootsektor zerstört und nur die Kopie am Ende erhalten, öffnet die
  Box das Laufwerk nicht, sondern nutzt PhotoRec (Dateien ohne Namen).
- Keine Restzeit-Anzeige, kein RAID, kein APFS/HFS+, keine BitLocker-Laufwerke.
- PhotoRec beginnt nach einer Unterbrechung von vorn.
- Die Box muss **von der SD-Karte** starten: Jede USB- und NVMe-Platte wird beim Einstecken
  schreibgeschützt, ein Start von USB/NVMe funktioniert deshalb nicht.
- „Zusätzlich gelöschte Dateien suchen“ braucht die defekte Platte weiterhin angeschlossen,
  obwohl nur die Kopie gelesen wird.

## Lizenz

Apache-2.0, siehe [LICENSE](../LICENSE).
