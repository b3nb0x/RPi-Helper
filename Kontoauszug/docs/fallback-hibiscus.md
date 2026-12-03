# Ausweg für schwierige Banken: Hibiscus Server

> **Status: nicht umgesetzt.** Diese Seite beschreibt nur, wie man es machen könnte.
> Es gibt dafür keinen Code im Repo.

## Wann wäre das nötig?

Die Box spricht über die Bibliothek python-fints mit der Bank. Manche Banken weichen vom
FinTS-Standard ab oder nutzen Verfahren, die python-fints nicht kann. Dann klappt die Anmeldung
oder der Abruf der Auszüge nicht, obwohl die Bank FinTS anbietet.

Für solche Fälle gibt es eine ältere, sehr verbreitete Alternative: **HBCI4Java**. Darauf baut
**Hibiscus** auf, ein freies Onlinebanking-Programm. Den Teil ohne Bedienoberfläche nennt man
**Hibiscus Server** (auch „Payment Server“). Er läuft dauerhaft im Hintergrund und lässt sich von
anderen Programmen ansteuern.

## Was dagegen spricht

- **Java:** Hibiscus Server braucht eine Java-Laufzeit. Das kostet auf dem Pi Speicher und
  Startzeit und vergrößert das Abbild deutlich.
- **Lizenz:** Hibiscus steht unter der GPL. Die Box steht unter Apache-2.0. Ein getrennt
  installiertes Programm, das nur über eine Schnittstelle angesprochen wird, ist meist
  unproblematisch. Fest einbauen sollte man es nicht. Das wäre vorher genau zu prüfen.
- **Zahlungsfunktionen:** Hibiscus Server kann auch überweisen. Die Regel „nur lesend“ ließe sich
  dann nicht mehr allein durch einen Test im eigenen Code sicherstellen.
- **Zweiter Satz Zugangsdaten:** Hibiscus verwaltet PIN und Bank-Sitzung in einem eigenen,
  passwortgeschützten Speicher (Wallet). Das passt nicht zum Geräteschlüssel der Box
  (siehe [sicherheit.md](sicherheit.md)).

## Wie man es bauen könnte (Skizze)

Die Box ist so gebaut, dass nur der Ordner `sync/` mit der Bank spricht. Alles danach arbeitet
nur mit PDF-Dateien in der Warteschlange `/var/lib/auszugsdruck/queue/`. Ein Ersatz für `sync/`
muss also nur dasselbe tun:

1. **Hibiscus Server installieren** als eigenen systemd-Dienst, nur auf `localhost` erreichbar.
   Konto, PIN und TAN-Verfahren dort einmal einrichten (die TAN-Freischaltung macht dann
   Hibiscus, nicht der Assistent der Box).
2. **Neues Modul `sync_hibiscus/run.py`** mit derselben Aufgabe wie `sync/run.py`:
   - Hibiscus über seine Schnittstelle (XML-RPC) bitten, die Konten zu synchronisieren und
     elektronische Kontoauszüge abzurufen.
   - Neue Auszüge als PDF holen.
   - Jeden Auszug wie bisher über `store.statement_id(iban, jahr, nummer)` prüfen, damit nichts
     doppelt gedruckt wird.
   - Die PDF mit `common.atomic.write` nach `queue/` schreiben. Der vorhandene Druckteil
     (`auszugsdruck-print.path` → `printer.run`) druckt sie dann ohne Änderung.
   - Den Status wie bisher mit `common.status.write("sync", …)` melden, zum Beispiel
     `tan_required`, wenn Hibiscus eine TAN braucht.
3. **`auszugsdruck-sync.service`** auf das neue Modul umstellen (`ExecStart=… -m sync_hibiscus.run`).
4. **Nur lesend absichern:** dem Benutzer `auszugsdruck` nur Lesezugriff auf Hibiscus geben, soweit
   Hibiscus das erlaubt, und `tests/test_readonly.py` auf das neue Modul ausdehnen.

Druck, Statusseite, Admin-Bereich und Zeitplan bleiben unverändert.
