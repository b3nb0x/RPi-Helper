#!/bin/bash
# Diskrescue: Prüfliste für den ersten Test auf einem echten Raspberry Pi, zum Abhaken.
# Läuft am Linux-PC des Testers (die Box hat kein Login). Details: docs/pi-test.md
#   bash pi-test.sh [ergebnis.md]   Abbruch mit Strg+C; ein neuer Start macht weiter.
# SPDX-License-Identifier: Apache-2.0
# shellcheck disable=SC1111 # German quotes „…“ in the texts are meant literally
set -euo pipefail

OUT=${1:-pi-test-ergebnis.md}
TESTS=(
	"Start, Webseite|Pi mit Netzwerkkabel am Router starten, http://diskrescue.local öffnen|Seite kommt nach 1–2 Minuten"
	"Laptop direkt am Pi|Kabel Laptop ↔ Pi, kein Router, Seite öffnen|Seite kommt (169.254.x.x), evtl. erst nach 1 Minute"
	"NAS-Platten beim Start|RAID-Sticks anstecken, DANN Pi starten|Karten zeigen „Teil eines RAID-Verbunds“"
	"Ein Stick (NTFS)|Stick defekt, Zielplatte Ziel, formatieren, Rettung starten|„Fertig“, Dateien im Ordner Dateien"
	"RAID1 / RAID5|„Alle als defekt markieren“, Rettung starten|Ordner Verbund-…/Dateien mit den Dateien"
	"RAID mit fehlender Platte|Einen RAID5-Stick weglassen|„Im RAID-Verbund fehlt eine Platte. Er wurde trotzdem zusammengesetzt.“"
	"Mac-Stick|HFS+- oder APFS-Stick retten|Dateien im Ordner Dateien"
	"Gelöschte Datei|Auf dem NTFS-Stick vorher eine Datei löschen; „Gelöschte Dateien mit Namen suchen“|Datei in Gelöscht"
	"Stick abziehen|Während der Kopie abziehen, wieder anstecken, „Weitermachen“|Kopie geht weiter, wo sie aufgehört hat"
	"Platte mit Lesefehlern|Alte defekte Platte retten, Wiederholungen „Einmal“|Fortschritt läuft, „Nicht lesbar“ zeigt defekte Bereiche"
	"SMART|Jede Platte an jedem USB-Adapter anstecken|Zustand/Temperatur oder „Keine Angabe“ (Adapter notieren)"
	"Stromversorgung|Schwaches Netzteil oder Platte ohne eigenes Netzteil|Warnung „Zu wenig Strom! …“"
	"Quellen unverändert|Sticks zurück an den PC: sudo sha256sum -c vorher.txt|Alle OK (wichtigster Test)"
	"Schutz|Schon geretteten Stick als Ziel wählen|„… schon einmal als defekt gewählt …“, kein Formatieren"
)

if [[ ! -f $OUT ]]; then
	{
		echo "# Diskrescue Pi-Test, $(date '+%d.%m.%Y')"
		echo
		echo "| # | Test | Ergebnis | Bemerkung |"
		echo "|---|------|----------|-----------|"
	} >"$OUT"
fi
if ! grep -qF "Pi-Modell:" "$OUT"; then
	read -rp "Pi-Modell (z. B. Pi 4 2GB): " model
	sed -i "2a Pi-Modell: ${model:-?}\n" "$OUT" # blank line: GitHub needs it before a table
fi

for i in "${!TESTS[@]}"; do
	n=$((i + 1))
	if grep -q "^| $n |" "$OUT"; then continue; fi # schon erledigt
	IFS='|' read -r name how want <<<"${TESTS[$i]}"
	printf '\n[%d/%d] %s\n  So:       %s\n  Erwartet: %s\n' "$n" "${#TESTS[@]}" "$name" "$how" "$want"
	while read -rp "  Ergebnis? [j]a ok / [n]ein Fehler / [s] übersprungen: " a; do
		case $a in j | J) res="✅ ok" ;; n | N) res="❌ Fehler" ;; s | S) res="⏭ übersprungen" ;; *) continue ;; esac
		break
	done
	read -rp "  Bemerkung (Enter = keine): " note
	echo "| $n | $name | $res | ${note//|//} |" >>"$OUT"
done

ok=$(grep -c '✅' "$OUT" || true) bad=$(grep -c '❌' "$OUT" || true)
printf '\nFertig: %d ok, %d Fehler. Ergebnis in %s\n' "$ok" "$bad" "$OUT"
