"""Read a GNU ddrescue mapfile: how much of the disk is rescued, bad or still to do.

Format (ddrescue manual, "Mapfile structure"): comment lines start with "#", the first
data line is "current_pos current_status [current_pass]", then one line per block:
"pos size status" with hex or decimal numbers.
Status: "+" rescued, "-" bad sector, "/" not scraped, "*" not trimmed, "?" not tried.
"""
# SPDX-License-Identifier: Apache-2.0

PHASES = {
    "?": "Kopiert",
    "*": "Schwierige Stellen eingrenzen",
    "/": "Schwierige Stellen auslesen",
    "-": "Letzte Versuche",
    "F": "Fertig",
    "G": "Fertig",
    "+": "Fertig",
}


def parse(text: str) -> dict:
    """Byte totals per status plus the current phase. Unknown lines are skipped."""
    totals = {"rescued": 0, "bad": 0, "todo": 0, "size": 0}
    status_line = None
    for line in text.splitlines():
        parts = line.split()
        if not parts or parts[0].startswith("#"):
            continue
        if status_line is None:
            status_line = parts
            continue
        if len(parts) < 3:
            continue
        try:
            size = int(parts[1], 0)
        except ValueError:
            continue
        totals["size"] += size
        if parts[2] == "+":
            totals["rescued"] += size
        elif parts[2] == "-":
            totals["bad"] += size
        else:
            totals["todo"] += size
    phase = PHASES.get(status_line[1], "") if status_line and len(status_line) > 1 else ""
    totals["phase"] = phase
    size = totals["size"]
    totals["percent"] = round(100 * totals["rescued"] / size, 1) if size else 0.0
    return totals
