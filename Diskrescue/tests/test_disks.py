# SPDX-License-Identifier: Apache-2.0
import json
from pathlib import Path

import pytest

from rescue import disks

FIX = Path(__file__).parent / "fixtures"
IDS = {"sda": "usb-WD-0:0", "sdb": "usb-SG-0:0"}


def load(name):
    return json.loads((FIX / name).read_text())


def all_disks():
    return {d["name"]: d for d in disks.parse_lsblk(load("lsblk.json"), IDS)}


def test_pick_ids_skips_wwn_and_partitions():
    links = {"wwn-0x5000": "sda", "usb-WD-0:0": "sda", "usb-WD-0:0-part1": "sda1",
             "ata-ST2000": "sdb"}
    assert disks.pick_ids(links) == {"sdb": "ata-ST2000", "sda": "usb-WD-0:0"}


def test_parse_marks_boot_card():
    d = all_disks()
    assert d["mmcblk0"]["boot"] and not d["sda"]["boot"] and not d["sdb"]["boot"]
    assert d["sda"]["parts"] == [] and d["sdb"]["parts"][0]["fstype"] == "exfat"
    assert d["sdb"]["id"] == "usb-SG-0:0" and d["mmcblk0"]["id"] == ""


def test_target_partition():
    d = all_disks()
    assert disks.target_partition(d["sdb"])["name"] == "sdb1"
    assert disks.target_partition(d["sda"]) is None
    d["sdb"]["parts"][0]["fstype"] = "vfat"  # 4 GiB file limit: not usable
    assert disks.target_partition(d["sdb"]) is None


def test_check_sources():
    d = all_disks()
    assert disks.check_sources([d["sda"]], d["sdb"]) == []
    assert disks.check_sources([], d["sdb"])
    assert any("nicht angeschlossen" in e for e in disks.check_sources([None], d["sdb"]))
    assert any("verschiedene" in e for e in disks.check_sources([d["sdb"]], d["sdb"]))
    assert any("Speicherkarte" in e for e in disks.check_sources([d["mmcblk0"]], d["sdb"]))
    assert any("formatiert" in e for e in disks.check_sources([d["sdb"]], d["sda"]))
    # a former defective disk as target: said at once, not only when formatting (VM test)
    err = disks.check_sources([d["sda"]], d["sdb"], frozenset({d["sdb"]["id"]}))
    assert len(err) == 1 and "schon einmal als defekt" in err[0]
    # the target must hold all images: 2 x 1 TB do not fit next to... a 2 TB disk
    big = d["sda"] | {"name": "sdx", "size": 1500 * 10**9}
    assert any("alle defekten" in e for e in disks.check_sources([d["sda"], big], d["sdb"]))
    assert any("Höchstens" in e for e in disks.check_sources([d["sda"]] * 9, d["sdb"]))


def raid_disks():
    ids = {"sdb": "usb-T", "sdc": "ata-1", "sdd": "ata-2", "sde": "ata-3"}
    return {x["name"]: x for x in disks.parse_lsblk(load("lsblk-raid.json"), ids)}


def test_raid_groups_from_lsblk():
    d = raid_disks()
    assert d["sdc"]["raid"]["5e3a1f92:7c4b0d18:a2e6f135:90b8c4d7"] == "DiskStation:2"
    assert d["sdb"]["raid"] == {}
    groups = disks.raid_groups(list(d.values()))
    assert groups == [{"name": "DiskStation:2", "ids": ["ata-1", "ata-2", "ata-3"],
                       "kind": "linux_raid_member"}]


def test_raid_hint_when_part_of_a_group_is_chosen():
    d = raid_disks()
    hints = disks.raid_hints([d["sdc"]], list(d.values()))
    assert len(hints) == 1 and "2 weitere" in hints[0]
    assert disks.raid_hints([d["sdc"], d["sdd"], d["sde"]], list(d.values())) == []
    assert disks.check_sources([d["sdc"], d["sdd"], d["sde"]], d["sdb"]) == []  # 12 < 16 TB


def test_smart_summary():
    assert disks.smart_summary(load("smart-ok.json"))["status"] == "ok"
    warn = disks.smart_summary(load("smart-warn.json"))
    assert warn == {"status": "warn", "temp": 41, "hours": 23187, "problems": 35}
    assert disks.smart_summary(load("smart-bad.json"))["status"] == "bad"
    assert disks.smart_summary(load("smart-nvme.json"))["status"] == "warn"
    assert disks.smart_summary(None)["status"] == "unknown"
    assert disks.smart_summary({"device": {}})["status"] == "unknown"  # bridge without SMART


def test_throttled_warning():
    assert disks.throttled_warning("throttled=0x0\n") == ""
    assert "Zu wenig Strom" in disks.throttled_warning("throttled=0x50005")
    assert "Seit dem Einschalten" in disks.throttled_warning("throttled=0x50000")
    assert disks.throttled_warning("garbage") == ""


def test_helper_error_shows_the_helpers_own_line(monkeypatch):
    """VM test: a bash warning on the first stderr line hid the helper's reason."""
    import subprocess

    from rescue import system
    err = ("shell-init: error retrieving current directory\n"
           "helper: Diese Platte wird nie formatiert.\n")
    monkeypatch.setattr(system, "DEMO", False)
    monkeypatch.setattr(subprocess, "run",
                        lambda *a, **k: subprocess.CompletedProcess(a, 64, "", err))
    with pytest.raises(system.HelperError, match="^Diese Platte wird nie formatiert"):
        system.helper("format", "x")
