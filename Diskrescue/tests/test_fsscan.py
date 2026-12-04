# SPDX-License-Identifier: Apache-2.0
import io
import re
import shutil
import struct
import subprocess

import pytest

from rescue import fsscan

MIB = 1024 * 1024


def ntfs_boot(total_sectors, bps=512):
    s = bytearray(512)
    s[0:11] = fsscan.NTFS
    struct.pack_into("<H", s, 0x0B, bps)
    struct.pack_into("<Q", s, 0x28, total_sectors)
    s[510:512] = b"\x55\xaa"
    return bytes(s)


def hfs_header(block_size, blocks):
    h = bytearray(512)
    h[0:4] = b"H+\x00\x04"
    struct.pack_into(">II", h, 0x28, block_size, blocks)
    return bytes(h)


def put(buf, at, data):
    buf[at : at + len(data)] = data


def scan(buf):
    return fsscan.scan(io.BytesIO(bytes(buf)))


def test_ntfs_volume_and_backup_dropped():
    buf = bytearray(6 * MIB)  # partition table wiped, NTFS at the usual 1 MiB offset
    put(buf, MIB, ntfs_boot(4000))
    put(buf, MIB + 4000 * 512, ntfs_boot(4000))  # NTFS keeps a copy at the end
    assert scan(buf) == [(MIB, 4000 * 512, "ntfs", "-")]


def test_ntfs_only_backup_left():
    """First sector destroyed: try it as a volume start first, then as the backup."""
    buf = bytearray(6 * MIB)
    put(buf, MIB + 4000 * 512, ntfs_boot(4000))
    assert scan(buf) == [(MIB + 4000 * 512, 4000 * 512, "ntfs", "-"),
                         (MIB, 4000 * 512 + 512, "ntfs", "backup=2048000")]


def test_hfs_header_alternate_and_alone():
    buf = bytearray(8 * MIB)
    size = 4096 * 256  # 1 MiB volume at 1 MiB
    put(buf, MIB + 1024, hfs_header(4096, 256))
    put(buf, MIB + size - 1024, hfs_header(4096, 256))
    assert scan(buf) == [(MIB, size, "hfsplus", "-")]
    buf2 = bytearray(8 * MIB)  # only the alternate header survived
    put(buf2, 4 * MIB + size - 1024, hfs_header(4096, 256))
    assert scan(buf2)[-1] == (4 * MIB, size, "hfsplus", f"alt={size - 1024}")


def test_apfs_checkpoint_copies_are_not_volumes():
    buf = bytearray(4 * MIB)
    blk = bytearray(4096)
    blk[32:36] = b"NXSB"
    struct.pack_into("<IQ", blk, 36, 4096, 512)
    put(buf, MIB, blk)
    put(buf, MIB + 4096, blk)  # checkpoint superblock inside the container
    assert scan(buf) == [(MIB, 2 * MIB, "apfs", "-")]


def test_chunk_boundary_and_rejects(monkeypatch):
    monkeypatch.setattr(fsscan, "CHUNK", 4096 + 7)  # headers straddle chunks
    buf = bytearray(400 * 512)
    put(buf, 512, ntfs_boot(100))
    put(buf, 300 * 512, ntfs_boot(50))
    put(buf, 100 * 512 + 100, ntfs_boot(10))  # not on a sector boundary
    bad = bytearray(ntfs_boot(10))
    struct.pack_into("<H", bad, 0x0B, 700)
    put(buf, 250 * 512, bad)
    found = [v for v in scan(buf) if v[3] == "-"]
    assert found == [(512, 100 * 512, "ntfs", "-"), (300 * 512, 50 * 512, "ntfs", "-")]


def run(*cmd):
    subprocess.run(cmd, check=True, capture_output=True)


@pytest.mark.skipif(not shutil.which("mkfs.ext4"), reason="e2fsprogs missing")
def test_real_ext4_found_by_backup_superblock(tmp_path):
    img = tmp_path / "abbild.img"
    run("truncate", "-s", "200M", str(img))
    run("mkfs.ext4", "-q", "-F", "-b", "4096", "-E", f"offset={MIB}", str(img), "150M")
    with img.open("rb") as f:
        assert fsscan.scan(f) == [(MIB, 150 * MIB, "ext4", "-")]
    with img.open("r+b") as f:  # wipe partition table and primary superblock
        f.write(bytes(MIB + 4096))
    with img.open("rb") as f:
        start, size, kind, hint = fsscan.scan(f)[0]
    assert (start, size, kind) == (MIB, 150 * MIB, "ext4")
    sb_kib, bs = map(int, hint.removeprefix("sb=").split(":"))
    # the backup e2fsprogs itself lists (dumpe2fs counts in blocks of bs)
    probe = tmp_path / "probe.img"
    run("truncate", "-s", "150M", str(probe))
    run("mkfs.ext4", "-q", "-F", "-b", "4096", str(probe))
    listed = subprocess.run(["dumpe2fs", str(probe)], capture_output=True, text=True).stdout
    first_backup = int(re.search(r"Backup superblock at (\d+)", listed)[1])
    assert bs == 4096 and sb_kib == first_backup * bs // 1024


@pytest.mark.skipif(not shutil.which("mkntfs"), reason="ntfs-3g missing")
def test_real_ntfs(tmp_path):
    img = tmp_path / "abbild.img"
    run("truncate", "-s", "64M", str(img))
    run("mkntfs", "-q", "-F", "-Q", str(img))
    with img.open("rb") as f:
        found = fsscan.scan(f)
    assert found[0][0] == 0 and found[0][2] == "ntfs" and found[0][3] == "-"
