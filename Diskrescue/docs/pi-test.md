# Prüfliste: Diskrescue auf einem echten Raspberry Pi testen

In einer VM ist v0.2.1 durchgetestet (siehe Readme, „Bekannte Grenzen“). Was nur auf einem
echten Pi geht, steht hier. Die Box hat absichtlich kein Login: Alles wird über die
Webseite geprüft, Prüfsummen am eigenen Linux-PC.

Zum Abhaken im Terminal (am Linux-PC):

```sh
bash pi-test.sh            # fragt Test für Test: ok / Fehler / übersprungen, mit Bemerkung
```

Das Ergebnis landet in `pi-test-ergebnis.md`. Nach einem Abbruch macht ein neuer Start
beim nächsten offenen Test weiter.

## Was Sie brauchen

- Raspberry Pi 4 oder 5 (2 GB reichen), Netzteil, microSD-Karte mit dem Diskrescue-Image
- einen Linux-PC (oder Live-USB) für Testdaten und Prüfsummen
- Testplatten **ohne wichtige Daten**: 2–3 alte USB-Sticks oder Platten, eine Zielplatte,
  die größer ist als alle Testplatten zusammen
- wenn vorhanden: eine alte Platte mit Lesefehlern, Platten aus einem alten Synology-NAS,
  ein Mac-Stick (HFS+ oder APFS), verschiedene USB-SATA-Adapter

## Vorbereiten (am Linux-PC)

Für jeden Test-Stick `sdX` (mit `lsblk` nachsehen, **genau prüfen**):

```sh
# RAID1 aus zwei Sticks, mit Dateien (sdX, sdY = die Sticks)
sudo mdadm --create /dev/md0 --level=1 --raid-devices=2 /dev/sdX /dev/sdY
sudo mdadm --wait /dev/md0; sudo mkfs.ext4 /dev/md0
sudo mount /dev/md0 /mnt && sudo cp -r ~/Bilder/Beispiel /mnt && sudo umount /mnt
sudo mdadm --stop /dev/md0
# Prüfsummen VOR der Rettung notieren
sudo sha256sum /dev/sdX /dev/sdY | tee vorher.txt
```

Für RAID5 drei Sticks und `--level=5 --raid-devices=3`. Einen NTFS-Stick (mit `mkntfs`
oder unter Windows formatiert) mit ein paar Dateien vorbereiten.

## Die Tests

| # | Test | So geht's | Erwartet |
|---|------|-----------|----------|
| 1 | Start, Webseite | Pi mit Netzwerkkabel am Router starten, `http://diskrescue.local` öffnen | Seite kommt nach 1–2 Minuten |
| 2 | Laptop direkt am Pi | Netzwerkkabel Laptop ↔ Pi, kein Router; Seite öffnen | Seite kommt (Adresse 169.254.x.x), evtl. erst nach 1 Minute |
| 3 | NAS-Platten beim Start | RAID-Sticks anstecken, **dann** Pi starten | Karten zeigen „Teil eines RAID-Verbunds“; Rettung (Test 5) klappt |
| 4 | Ein Stick (NTFS) | Stick als defekt, Zielplatte als Ziel, formatieren, Rettung starten | „Fertig“, Dateien im Ordner `Dateien` |
| 5 | RAID1 / RAID5 | „Alle als defekt markieren“, Rettung starten | Ordner `Verbund-…/Dateien` mit den Dateien |
| 6 | RAID mit fehlender Platte | Einen RAID5-Stick weglassen | „Im RAID-Verbund fehlt eine Platte. Er wurde trotzdem zusammengesetzt.“ |
| 7 | Mac-Stick | HFS+- oder APFS-Stick retten | Dateien im Ordner `Dateien` |
| 8 | Gelöschte Datei | Auf dem NTFS-Stick vorher eine Datei löschen; nach Test 4 „Gelöschte Dateien mit Namen suchen“ | Datei in `Gelöscht` |
| 9 | Stick abziehen | Während der Kopie den Stick abziehen, wieder anstecken, „Weitermachen“ | Kopie geht weiter, wo sie aufgehört hat |
| 10 | Platte mit Lesefehlern | Alte defekte Platte retten, Wiederholungen „Einmal“ | Fortschritt läuft weiter, „Nicht lesbar“ zeigt die defekten Bereiche |
| 11 | SMART | Jede Platte an jedem USB-Adapter anstecken | Notieren: Zustand/Temperatur angezeigt oder „Keine Angabe“ |
| 12 | Stromversorgung | Schwaches Netzteil oder Platte ohne eigenes Netzteil | Warnung „Zu wenig Strom! …“ auf der Seite |
| 13 | Quellen unverändert | Nach allen Tests die Sticks wieder an den PC: `sudo sha256sum -c vorher.txt` | Alle **OK** |
| 14 | Schutz | Einen schon geretteten Stick als Ziel wählen | „Diese Platte war schon einmal als defekt gewählt …“, kein Formatieren angeboten |

Test 13 ist der wichtigste: Er zeigt, dass die Box auf echter Hardware nie auf eine
defekte Platte schreibt.

## Wenn etwas nicht klappt

- Meldung auf der Seite abschreiben (oder Screenshot) und in welchem Schritt es war.
- Systemprotokoll ohne Login: SD-Karte nach dem Ausschalten am Linux-PC einstecken und
  ```sh
  sudo journalctl --directory=/media/$USER/rootfs/var/log/journal -u diskrescue -u 'diskrescue-job*'
  ```
  (falls der Ordner `var/log/journal` fehlt, wird das Protokoll nicht auf der Karte
  gespeichert; dann hilft nur die Meldung auf der Seite).
- Häufige Ursache für „Der RAID-Verbund konnte nicht zusammengesetzt werden“ auf dem Pi:
  ein fehlendes Kernelmodul (`raid456`, `dm-snapshot`). Bitte mit dem Protokoll melden.

## Ergebnis festhalten

| # | OK? | Pi-Modell | Bemerkung (Adapter, Meldung) |
|---|-----|-----------|------------------------------|
| 1 | | | |
| … | | | |
