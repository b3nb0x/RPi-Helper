"""Which images of a Linux RAID (md) member set to assemble.

Run by scripts/job as root:
    python3 -I mdscan.py <level> <raid disks> <device>=<mapfile>=<member uuid> ...
level, raid disks and member uuid come from `mdadm --examine --export` (MD_LEVEL,
MD_DEVICES, MD_DEV_UUID). The same disk imaged twice (under two by-id names) shares the
member uuid: only the better image is used.
Prints the devices to assemble, one per line. Exit 2 and a German reason on stderr when
too few members are there.

Holes in a ddrescue image (bad, or not tried yet) read back as zeros, and md cannot know
they are wrong: with parity they silently corrupt data. So members with missing bytes are
left out, worst first, as long as the redundancy covers them; md rebuilds their part.
"""
# SPDX-License-Identifier: Apache-2.0
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I drops it
import mapfile  # noqa: E402

# members a level can lose; raid10 counted as 1 (safe for the usual near=2 layout)
REDUNDANCY = {"raid1": None, "raid4": 1, "raid5": 1, "raid6": 2, "raid10": 1}


def dedupe(members: list[tuple[str, int, str]]) -> dict[str, int]:
    """[(device, missing bytes, member uuid)] → {device: missing}, one device per member."""
    best: dict[str, tuple[str, int]] = {}
    for dev, missing, uuid in sorted(members, key=lambda m: (m[1], m[0])):
        best.setdefault(uuid or dev, (dev, missing))
    return dict(best.values())


def choose(level: str, disks: int, members: dict[str, int]) -> list[str]:
    """members: {device: missing bytes}. Raises ValueError if the set is not usable."""
    spare = disks - 1 if level == "raid1" else REDUNDANCY.get(level, 0)
    need = disks - spare
    if len(members) < need:
        raise ValueError(f"Für den RAID-Verbund fehlen Platten: {len(members)} von {disks} "
                         f"kopiert, mindestens {need} nötig.")
    keep = dict(members)
    for dev, bad in sorted(members.items(), key=lambda kv: -kv[1]):
        if bad == 0 or len(keep) <= need:
            break
        del keep[dev]
    return sorted(keep)


def missing_bytes(path: str) -> int:
    """Everything not rescued: bad sectors and areas ddrescue has not (successfully) read."""
    try:
        with open(path) as f:
            m = mapfile.parse(f.read())
    except OSError:
        return 0  # image without mapfile (copied by hand): treat as complete
    return m["size"] - m["rescued"]


if __name__ == "__main__":
    level, disks, *pairs = sys.argv[1:]
    parts = [(p.split("=", 2) + [""])[:3] for p in pairs]
    members = dedupe([(dev, missing_bytes(mapf), uuid) for dev, mapf, uuid in parts])
    try:
        print("\n".join(choose(level, int(disks), members)))
    except ValueError as e:
        print(e, file=sys.stderr)
        sys.exit(2)
