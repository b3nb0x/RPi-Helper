# SPDX-License-Identifier: Apache-2.0
from rescue import mapfile

SAMPLE = """# Mapfile. Created by GNU ddrescue version 1.28
# Command line: ddrescue -d -n /dev/sda disk.img disk.map
# current_pos  current_status  current_pass
0x00030000     ?               1
#      pos        size  status
0x00000000  0x00010000  +
0x00010000  0x00010000  -
0x00020000  0x00010000  *
0x00030000  0x00010000  ?
"""


def test_totals():
    r = mapfile.parse(SAMPLE)
    assert r["size"] == 0x40000
    assert r["rescued"] == 0x10000
    assert r["bad"] == 0x10000
    assert r["todo"] == 0x20000
    assert r["percent"] == 25.0
    assert r["phase"] == "Kopiert"


def test_empty_and_garbage():
    assert mapfile.parse("")["percent"] == 0.0
    r = mapfile.parse("0 F\n0 zz +\nfoo\n0 0x10 +\n")
    assert r["rescued"] == 0x10 and r["phase"] == "Fertig"
