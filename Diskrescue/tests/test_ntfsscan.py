# SPDX-License-Identifier: Apache-2.0
import io
import struct

from rescue import ntfsscan


def boot(total_sectors, bps=512):
    s = bytearray(512)
    s[0:11] = ntfsscan.MAGIC
    struct.pack_into("<H", s, 0x0B, bps)
    struct.pack_into("<Q", s, 0x28, total_sectors)
    s[510:512] = b"\x55\xaa"
    return bytes(s)


def image(volumes, size):
    buf = bytearray(size)
    for start, total in volumes:
        buf[start : start + 512] = boot(total)
        backup = start + total * 512
        buf[backup : backup + 512] = boot(total)  # NTFS keeps a copy at the end
    return io.BytesIO(bytes(buf))


def test_finds_volume_and_drops_backup():
    # partition table wiped, NTFS volume at the usual 1 MiB offset
    img = image([(2048 * 512, 4000)], 6 * 1024 * 1024)
    assert ntfsscan.scan(img) == [(2048 * 512, 4000 * 512)]


def test_two_volumes_and_chunk_boundary(monkeypatch):
    monkeypatch.setattr(ntfsscan, "CHUNK", 4096 + 7)  # boot sectors straddle chunks
    img = image([(512, 100), (300 * 512, 50)], 400 * 512)
    assert ntfsscan.scan(img) == [(512, 100 * 512), (300 * 512, 50 * 512)]


def test_rejects_unaligned_and_invalid():
    buf = bytearray(8192)
    buf[100:612] = boot(10)  # not on a sector boundary
    buf[1024:1536] = boot(0)  # zero size
    bad = bytearray(boot(10))
    struct.pack_into("<H", bad, 0x0B, 700)
    buf[2048:2560] = bad
    assert ntfsscan.scan(io.BytesIO(bytes(buf))) == []
