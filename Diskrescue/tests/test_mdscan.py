# SPDX-License-Identifier: Apache-2.0
import subprocess
import sys

import pytest

from rescue import mdscan


def test_full_raid5_kept():
    assert mdscan.choose("raid5", 3, {"a": 0, "b": 0, "c": 0}) == ["a", "b", "c"]


def test_member_with_holes_left_out_while_parity_covers_it():
    assert mdscan.choose("raid5", 3, {"a": 0, "b": 4096, "c": 0}) == ["a", "c"]
    # two damaged members: only the worst one can go
    assert mdscan.choose("raid5", 3, {"a": 512, "b": 4096, "c": 0}) == ["a", "c"]
    assert mdscan.choose("raid6", 4, {"a": 1, "b": 2, "c": 0, "d": 0}) == ["c", "d"]


def test_degraded_and_too_few():
    assert mdscan.choose("raid5", 3, {"a": 0, "b": 0}) == ["a", "b"]  # one disk missing
    with pytest.raises(ValueError, match="1 von 3"):
        mdscan.choose("raid5", 3, {"a": 0})
    with pytest.raises(ValueError):
        mdscan.choose("raid0", 2, {"a": 0})  # striping without parity: every disk needed


def test_raid1_keeps_the_best_copy():
    assert mdscan.choose("raid1", 2, {"a": 0}) == ["a"]
    assert mdscan.choose("raid1", 2, {"a": 900, "b": 100}) == ["b"]


def test_same_disk_imaged_twice_counts_once():
    got = mdscan.dedupe([("a1", 50, "u1"), ("a2", 10, "u1"), ("b", 0, "u2")])
    assert got == {"a2": 10, "b": 0}


def test_cli_reads_mapfiles(tmp_path):
    good, bad = tmp_path / "a.map", tmp_path / "b.map"
    good.write_text("0x0 +\n0x0 0x1000 +\n")
    # after the fast pass: "*" not trimmed yet, also zeros in the image (review finding)
    bad.write_text("0x0 *\n0x0 0x800 +\n0x800 0x800 *\n")
    script = mdscan.__file__
    r = subprocess.run([sys.executable, "-I", script, "raid5", "3", f"/dev/x={good}",
                        f"/dev/y={bad}", f"/dev/z={tmp_path / 'none.map'}"],
                       capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.split() == ["/dev/x", "/dev/z"]
    r = subprocess.run([sys.executable, "-I", script, "raid5", "3", f"/dev/x={good}"],
                       capture_output=True, text=True)
    assert r.returncode == 2 and "fehlen" in r.stderr


def test_member_still_rebuilding_is_never_used(tmp_path):
    """VM test: a NAS that died while rebuilding onto a disk ("Recovery Offset")."""
    good = tmp_path / "a.map"
    good.write_text("0x0 +\n0x0 0x1000 +\n")
    script = mdscan.__file__
    r = subprocess.run([sys.executable, "-I", script, "raid5", "3", f"/dev/x={good}=u1=0",
                        f"/dev/y={good}=u2=0", f"/dev/z={good}=u3=1"],
                       capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.split() == ["/dev/x", "/dev/y"]
    r = subprocess.run([sys.executable, "-I", script, "raid5", "3", f"/dev/x={good}=u1=0",
                        f"/dev/z={good}=u3=1"], capture_output=True, text=True)
    assert r.returncode == 2 and "1 weitere Platte wurde" in r.stderr
    # the same disk imaged twice, one copy flagged: the complete copy is used
    r = subprocess.run([sys.executable, "-I", script, "raid5", "3", f"/dev/x={good}=u1=0",
                        f"/dev/z1={good}=u3=1", f"/dev/z2={good}=u3=0"],
                       capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.split() == ["/dev/x", "/dev/z2"]


def test_unreadable_mapfile_is_not_complete(tmp_path):
    """Audit finding: only a missing mapfile means "copied by hand, complete"; any other
    error (permissions, I/O on the target) must not make an image look perfect."""
    assert mdscan.missing_bytes(str(tmp_path / "nope.map")) == 0
    d = tmp_path / "dir.map"
    d.mkdir()                                   # IsADirectoryError: an OSError, not missing
    assert mdscan.missing_bytes(str(d)) > 10**15
