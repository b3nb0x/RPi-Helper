"""Find NTFS volumes in a disk image whose partition table is gone.

Run by scripts/job as root: `python3 -I ntfsscan.py abbild.img`. Prints one line
"<start byte> <size byte>" per volume. Standalone on purpose (no package imports).

An NTFS boot sector starts with "\\xebR\\x90NTFS    " and ends with 55 AA; bytes/sector
sit at 0x0B, total sectors at 0x28. The backup copy sits at start + total sectors, so a
match that lies exactly one volume behind another match is that volume's backup.
shortcut: a volume whose first boot sector is destroyed is not repaired (only its backup
survives, it is reported and the mount fails); photorec then takes over.
"""
# SPDX-License-Identifier: Apache-2.0
import struct
import sys

MAGIC = b"\xebR\x90NTFS    "
CHUNK = 4 * 1024 * 1024


def boot_sector(sector: bytes) -> tuple[int, int] | None:
    """(bytes per sector, volume size in bytes) for a valid NTFS boot sector, else None."""
    if len(sector) < 512 or not sector.startswith(MAGIC) or sector[510:512] != b"\x55\xaa":
        return None
    bps = struct.unpack_from("<H", sector, 0x0B)[0]
    total = struct.unpack_from("<Q", sector, 0x28)[0]
    if bps not in (512, 1024, 2048, 4096) or total == 0:
        return None
    return bps, total * bps


def scan(f) -> list[tuple[int, int]]:
    """All (start, size) of volumes, backups dropped. Reads the file once, in chunks."""
    found: dict[int, int] = {}
    pos = 0
    tail = b""
    while True:
        data = f.read(CHUNK)
        if not data:
            break
        buf = tail + data
        base = pos - len(tail)
        i = buf.find(MAGIC)
        while i != -1:
            if (base + i) % 512 == 0:
                hit = boot_sector(buf[i : i + 512])
                if hit:
                    found[base + i] = hit[1]
            i = buf.find(MAGIC, i + 1)
        pos += len(data)
        tail = buf[-511:]  # a boot sector may straddle two chunks
    starts = set(found)
    return [(s, size) for s, size in sorted(found.items()) if s - size not in starts]


if __name__ == "__main__":
    with open(sys.argv[1], "rb") as img:
        for start, size in scan(img):
            print(start, size)
