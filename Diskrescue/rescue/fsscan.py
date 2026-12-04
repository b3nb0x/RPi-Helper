"""Find filesystems in a disk image whose partition table is gone, also via backup copies.

Run by scripts/job as root: `python3 -I fsscan.py abbild.img`. Prints one line per
candidate volume: "<start byte> <size byte> <fstype> <hint>". Standalone (no imports).

hint:
  -            the volume's own header was found: mount it as it is
  sb=<k>:<bs>  ext: primary superblock gone, backup at <k> KiB (mount -o sb=<k>), block size
  backup=<n>   NTFS: only the backup boot sector (<n> bytes into the volume) survived
  alt=<n>      HFS+: only the alternate volume header (<n> bytes into the volume) survived
A lone NTFS/HFS+ header is ambiguous (first copy or backup?): it is printed twice, first
as "-", right after as backup=/alt=. scripts/job skips the second line when the first one
mounted.
shortcut: FAT32/exFAT/APFS are only found by their first header (their backups lie inside
the volume and would give a wrong start); upgrade if users bring such disks.
"""
# SPDX-License-Identifier: Apache-2.0
import struct
import sys

CHUNK = 4 * 1024 * 1024
TAIL = 2048  # longest structure parsed: it may straddle two chunks
NTFS = b"\xebR\x90NTFS    "


def _u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def _u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def _u64(b, o):
    return struct.unpack_from("<Q", b, o)[0]


def _boot(s, bps_at=0x0B):
    return len(s) >= 512 and s[510:512] == b"\x55\xaa" and _u16(s, bps_at) in (
        512, 1024, 2048, 4096)


def ntfs(s):
    """Volume size in bytes from an NTFS boot sector, else None."""
    if not s.startswith(NTFS) or not _boot(s):
        return None
    return _u64(s, 0x28) * _u16(s, 0x0B) or None


def fat32(s):
    if s[0x52:0x5A] != b"FAT32   " or not _boot(s):
        return None
    return _u32(s, 0x20) * _u16(s, 0x0B) or None


def exfat(s):
    if len(s) < 512 or s[3:11] != b"EXFAT   " or s[510:512] != b"\x55\xaa":
        return None
    shift, length = s[0x6C], _u64(s, 0x48)
    return length << shift if 9 <= shift <= 12 and length else None


def ext(sb):
    """(volume size, block size, offset of this superblock in the volume, group) or None."""
    if len(sb) < 0x160 or sb[0x38:0x3A] != b"\x53\xef":
        return None
    log = _u32(sb, 0x18)
    if log > 6:
        return None
    bs = 1024 << log
    blocks = _u32(sb, 0x04)
    if _u32(sb, 0x60) & 0x80:  # 64bit feature: high half of the block count
        blocks |= _u32(sb, 0x150) << 32
    bpg, first, group = _u32(sb, 0x20), _u32(sb, 0x14), _u16(sb, 0x5A)
    if not blocks or not 0 < bpg <= 8 * bs or first != (1 if bs == 1024 else 0):
        return None
    if group * bpg >= blocks or _u32(sb, 0x4C) > 1:  # past the end, unknown revision
        return None
    offset = 1024 if group == 0 else (group * bpg + first) * bs
    return blocks * bs, bs, offset, group


def hfs(h):
    """Volume size from an HFS+/HFSX volume header (big endian), else None."""
    if len(h) < 512 or h[:4] not in (b"H+\x00\x04", b"HX\x00\x05"):
        return None
    bs, total = struct.unpack_from(">II", h, 0x28)
    return bs * total if bs >= 512 and bs & (bs - 1) == 0 and total else None


def apfs(block):
    if len(block) < 48 or block[32:36] != b"NXSB":
        return None
    bs, count = _u32(block, 36), _u64(block, 40)
    return bs * count if 4096 <= bs <= 65536 and bs & (bs - 1) == 0 and count else None


# pattern → (offset of the pattern inside its structure, kind, parser)
PATTERNS = {
    NTFS: (0, "ntfs", ntfs),
    b"FAT32   ": (0x52, "vfat", fat32),
    b"EXFAT   ": (3, "exfat", exfat),
    b"\x53\xef": (0x38, "ext4", ext),
    b"H+\x00\x04": (0, "hfsplus", hfs),
    b"HX\x00\x05": (0, "hfsplus", hfs),
    b"NXSB": (32, "apfs", apfs),
}


def headers(f):
    """{kind: {byte position of the structure: parsed value}}, reading the file once."""
    found = {kind: {} for _, kind, _ in PATTERNS.values()}
    pos, tail = 0, b""
    while True:
        data = f.read(CHUNK)
        if not data:
            break
        buf = tail + data
        base = pos - len(tail)
        for pat, (off, kind, parse) in PATTERNS.items():
            i = buf.find(pat)
            while i != -1:
                at = i - off
                # cut off at the chunk end: the parser returns None, the next round
                # finds it again in the tail (parsers read at most 512 bytes)
                if at >= 0 and (base + at) % 512 == 0:
                    v = parse(buf[at : at + TAIL])
                    if v:
                        found[kind][base + at] = v
                i = buf.find(pat, i + 1)
        pos += len(data)
        tail = buf[-TAIL:]
    return found


def scan(f):
    """Candidate volumes as (start, size, fstype, hint), in the order the job should try."""
    found = headers(f)
    out = []

    nt = found["ntfs"]  # the backup boot sector sits at start + size
    for at, size in sorted(nt.items()):
        if nt.get(at - size) == size:
            continue
        out.append((at, size, "ntfs", "-"))
        if nt.get(at + size) != size and at >= size:
            out.append((at - size, size + 512, "ntfs", f"backup={size}"))

    hf = found["hfsplus"]  # header at start + 1024, alternate at start + size - 1024
    for at, size in sorted(hf.items()):
        if hf.get(at - size + 2048) == size:
            continue
        out.append((at - 1024, size, "hfsplus", "-"))
        if hf.get(at + size - 2048) != size and at + 1024 >= size:
            out.append((at + 1024 - size, size, "hfsplus", f"alt={size - 1024}"))

    vols = {}  # every ext superblock copy points at the same start: keep the lowest group
    for at, (size, bs, offset, group) in found["ext4"].items():
        start = at - offset
        if start >= 0 and (start not in vols or group < vols[start][3]):
            vols[start] = (size, bs, offset, group)
    for start, (size, bs, offset, group) in sorted(vols.items()):
        out.append((start, size, "ext4", "-" if group == 0 else f"sb={offset // 1024}:{bs}"))

    for kind in ("exfat", "vfat", "apfs"):
        taken = []
        for at, size in sorted(found[kind].items()):
            if any(s <= at < s + sz for s, sz in taken):
                continue  # backup boot region or checkpoint copy inside a known volume
            taken.append((at, size))
            out.append((at, size, kind, "-"))
    return out


if __name__ == "__main__":
    with open(sys.argv[1], "rb") as img:
        for start, size, kind, hint in scan(img):
            print(start, size, kind, hint)
