# SPDX-License-Identifier: Apache-2.0
import json
from pathlib import Path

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


def test_check_pair():
    d = all_disks()
    assert disks.check_pair(d["sda"], d["sdb"]) == []
    assert disks.check_pair(None, d["sdb"])
    assert any("verschiedene" in e for e in disks.check_pair(d["sdb"], d["sdb"]))
    assert any("Speicherkarte" in e for e in disks.check_pair(d["mmcblk0"], d["sdb"]))
    assert any("zu klein" in e for e in disks.check_pair(d["sdb"], d["sdb"] | {"name": "x"}))
    assert any("formatiert" in e for e in disks.check_pair(d["sdb"], d["sda"]))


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
