"""Pure helpers: turn lsblk/smartctl JSON into what the web page shows. No I/O here."""
# SPDX-License-Identifier: Apache-2.0
import re

# Filesystems the box can write the rescue folder to. vfat is missing on purpose:
# it cannot hold the disk image (files > 4 GiB).
TARGET_FS = ("exfat", "ntfs", "ext4")
BOOT_MOUNTS = ("/", "/boot/firmware", "/boot")
GIB = 1024**3
MAX_SOURCES = 8  # same limit as scripts/helper
RAID_FS = ("linux_raid_member", "isw_raid_member", "ddf_raid_member")


def pick_ids(links: dict[str, str]) -> dict[str, str]:
    """{by-id name: kernel name} → {kernel name: one stable by-id name}.

    wwn-* and partition links are skipped; bus names (usb-, ata-, nvme-) win."""
    out: dict[str, str] = {}
    for name in sorted(links):
        if name.startswith("wwn-") or re.search(r"-part\d+$", name):
            continue
        out.setdefault(links[name], name)
    return out


def _parts(dev: dict) -> list[dict]:
    return [
        {
            "name": c.get("name", ""),
            "fstype": c.get("fstype") or "",
            "label": c.get("label") or "",
            "uuid": c.get("uuid") or "",
            "size": int(c.get("size") or 0),
            "mountpoint": c.get("mountpoint") or "",
        }
        for c in dev.get("children") or []
        if c.get("type") == "part"
    ]


def parse_lsblk(data: dict, ids: dict[str, str]) -> list[dict]:
    """Disks from `lsblk -J -b -o NAME,TYPE,SIZE,MODEL,SERIAL,TRAN,FSTYPE,LABEL,UUID,MOUNTPOINT`.

    lsblk reads the udev database: nothing here touches the disks themselves."""
    disks = []
    for dev in data.get("blockdevices") or []:
        if dev.get("type") != "disk" or int(dev.get("size") or 0) == 0:
            continue
        parts = _parts(dev)
        whole = {"fstype": dev.get("fstype") or "", "label": dev.get("label") or "",
                 "uuid": dev.get("uuid") or "", "size": int(dev.get("size") or 0)}
        members = [p for p in [whole, *parts] if p["fstype"] in RAID_FS]
        boot = dev.get("mountpoint") in BOOT_MOUNTS or any(
            p["mountpoint"] in BOOT_MOUNTS for p in parts
        )
        disks.append(
            {
                "name": dev["name"],
                "id": ids.get(dev["name"], ""),
                "model": (dev.get("model") or "Unbekannte Platte").strip(),
                "serial": (dev.get("serial") or "").strip(),
                "tran": dev.get("tran") or "",
                "size": int(dev["size"]),
                "parts": parts,
                "boot": boot,
                # RAID member: {array uuid: name}; the biggest partition holds the data array
                "raid": {p["uuid"]: p["label"] for p in sorted(members, key=lambda p: p["size"])},
                "raid_kind": members[0]["fstype"] if members else "",
            }
        )
    return disks


def target_partition(disk: dict) -> dict | None:
    """The largest partition the rescue folder can go to, or None (→ offer formatting)."""
    ok = [p for p in disk["parts"] if p["fstype"] in TARGET_FS]
    return max(ok, key=lambda p: p["size"]) if ok else None


def _raw(table: list, attr_id: int) -> int:
    for row in table:
        if row.get("id") == attr_id:
            return int((row.get("raw") or {}).get("value") or 0)
    return 0


def smart_summary(data: dict | None) -> dict:
    """Traffic light from `smartctl -j -a`: ok | warn | bad | unknown, plus a few counters."""
    if not data or "smart_status" not in data:
        return {"status": "unknown", "temp": None, "hours": None, "problems": 0}
    table = (data.get("ata_smart_attributes") or {}).get("table") or []
    nvme = data.get("nvme_smart_health_information_log") or {}
    # 5 reallocated, 197 pending, 198 uncorrectable sectors; NVMe: media errors
    problems = _raw(table, 5) + _raw(table, 197) + _raw(table, 198) + int(
        nvme.get("media_errors") or 0
    )
    if not data["smart_status"].get("passed", False):
        status = "bad"
    elif problems or nvme.get("critical_warning"):
        status = "warn"
    else:
        status = "ok"
    return {
        "status": status,
        "temp": (data.get("temperature") or {}).get("current"),
        "hours": (data.get("power_on_time") or {}).get("hours"),
        "problems": problems,
    }


def raid_groups(disks: list[dict]) -> list[dict]:
    """Attached disks that belong to one RAID (they share an array uuid).

    [{"name": "DiskStation:2", "ids": [by-id names], "kind": "linux_raid_member"}]"""
    groups: list[dict] = []
    for d in disks:
        if not d.get("raid") or d["boot"]:
            continue
        hit = next((g for g in groups if g["uuids"] & d["raid"].keys()), None)
        if hit is None:
            hit = {"uuids": set(), "ids": [], "name": "", "kind": d["raid_kind"]}
            groups.append(hit)
        hit["uuids"] |= d["raid"].keys()
        hit["ids"].append(d["id"])
        hit["name"] = list(d["raid"].values())[-1] or hit["name"]
    return [{"name": g["name"] or "ohne Namen", "ids": g["ids"], "kind": g["kind"]}
            for g in groups]


def check_sources(srcs: list[dict | None], dst: dict | None,
                  former: frozenset[str] = frozenset()) -> list[str]:
    """Why these disks cannot be used together (German, for the page). Empty = fine.
    former: by-id names of disks once chosen as defective (the helper's list)."""
    if not srcs or not dst:
        return ["Bitte mindestens eine defekte Platte und eine Zielplatte auswählen."]
    if dst["id"] in former:  # the helper refuses it anyway: say so before "formatieren"
        return ["Diese Platte war schon einmal als defekt gewählt. Zum Schutz wird sie nie als "
                "Ziel benutzt und nie formatiert. Bitte eine andere Zielplatte nehmen."]
    if any(s is None for s in srcs):
        return ["Eine gewählte defekte Platte ist nicht angeschlossen. Bitte neu auswählen."]
    errors = []
    if len(srcs) > MAX_SOURCES:
        errors.append(f"Höchstens {MAX_SOURCES} defekte Platten auf einmal.")
    if dst["boot"] or any(s["boot"] for s in srcs):
        errors.append("Die Speicherkarte der Box kann nicht gewählt werden.")
    if any(s["name"] == dst["name"] for s in srcs):
        errors.append("Defekte Platte und Zielplatte müssen verschiedene Platten sein.")
    if not dst["id"] or not all(s["id"] for s in srcs):
        errors.append("Eine Platte hat keine eindeutige Kennung. Bitte anders anschließen.")
    part = target_partition(dst)
    if part is None:
        errors.append("Die Zielplatte muss zuerst formatiert werden (siehe unten).")
    elif part["size"] < sum(s["size"] for s in srcs) + GIB * len(srcs):
        errors.append("Die Zielplatte ist zu klein. Sie muss größer sein als alle defekten "
                      "Platten zusammen.")
    return errors


def raid_hints(srcs: list[dict], disks: list[dict]) -> list[str]:
    """Not an error, but worth saying: part of a RAID chosen, the rest not."""
    chosen = {s["id"] for s in srcs if s}
    hints = []
    for g in raid_groups(disks):
        if g["kind"] != "linux_raid_member":
            hints.append(f"„{g['name']}“ ist ein Onboard-RAID (Intel/DDF). Die Box kopiert die "
                         "Platten, setzt den Verbund aber nicht zusammen.")
        missing = [i for i in g["ids"] if i not in chosen]
        if chosen & set(g["ids"]) and missing:
            hints.append(f"Zum RAID-Verbund „{g['name']}“ gehören noch {len(missing)} weitere "
                         "angeschlossene Platte(n). Sie sollten auch als defekt gewählt werden.")
    return hints


def throttled_warning(text: str) -> str:
    """`vcgencmd get_throttled` → German warning, or "" (bit 0 now, bit 16 since boot)."""
    try:
        value = int(text.strip().split("=", 1)[1], 16)
    except (IndexError, ValueError):
        return ""
    if value & 0x1:
        return ("Zu wenig Strom! Bitte ein stärkeres Netzteil oder einen USB-Hub mit "
                "Netzteil nutzen.")
    if value & 0x10000:
        return "Seit dem Einschalten gab es zu wenig Strom. Lesefehler können daher kommen."
    return ""
