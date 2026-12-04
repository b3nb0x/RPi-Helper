"""Pure helpers: turn lsblk/smartctl JSON into what the web page shows. No I/O here."""
# SPDX-License-Identifier: Apache-2.0

# Filesystems the box can write the rescue folder to. vfat is missing on purpose:
# it cannot hold the disk image (files > 4 GiB).
TARGET_FS = ("exfat", "ntfs", "ext4")
BOOT_MOUNTS = ("/", "/boot/firmware", "/boot")
GIB = 1024**3


def pick_ids(links: dict[str, str]) -> dict[str, str]:
    """{by-id name: kernel name} → {kernel name: one stable by-id name}.

    wwn-* and partition links are skipped; bus names (usb-, ata-, nvme-) win."""
    out: dict[str, str] = {}
    for name in sorted(links):
        if name.startswith("wwn-") or "-part" in name:
            continue
        out.setdefault(links[name], name)
    return out


def _parts(dev: dict) -> list[dict]:
    return [
        {
            "name": c.get("name", ""),
            "fstype": c.get("fstype") or "",
            "label": c.get("label") or "",
            "size": int(c.get("size") or 0),
            "mountpoint": c.get("mountpoint") or "",
        }
        for c in dev.get("children") or []
        if c.get("type") == "part"
    ]


def parse_lsblk(data: dict, ids: dict[str, str]) -> list[dict]:
    """Disks from `lsblk -J -b -o NAME,TYPE,SIZE,MODEL,SERIAL,TRAN,FSTYPE,LABEL,MOUNTPOINT`."""
    disks = []
    for dev in data.get("blockdevices") or []:
        if dev.get("type") != "disk" or int(dev.get("size") or 0) == 0:
            continue
        parts = _parts(dev)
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


def check_pair(src: dict | None, dst: dict | None) -> list[str]:
    """Why these two disks cannot be used together (German, for the page). Empty = fine."""
    errors = []
    if not src or not dst:
        return ["Bitte eine defekte Platte und eine Zielplatte auswählen."]
    if src["boot"] or dst["boot"]:
        errors.append("Die Speicherkarte der Box kann nicht gewählt werden.")
    if src["name"] == dst["name"]:
        errors.append("Defekte Platte und Zielplatte müssen verschiedene Platten sein.")
    if not src["id"] or not dst["id"]:
        errors.append("Eine Platte hat keine eindeutige Kennung. Bitte anders anschließen.")
    part = target_partition(dst)
    if part is None:
        errors.append("Die Zielplatte muss zuerst formatiert werden (siehe unten).")
    elif part["size"] < src["size"] + GIB:
        errors.append("Die Zielplatte ist zu klein. Sie muss größer sein als die defekte Platte.")
    return errors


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
