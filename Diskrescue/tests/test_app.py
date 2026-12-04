# SPDX-License-Identifier: Apache-2.0
import json
from pathlib import Path

import pytest

from rescue import app as webapp
from rescue import disks, system

FIX = Path(__file__).parent / "fixtures"
IDS = {"sda": "usb-WD-0:0", "sdb": "usb-SG-0:0"}


@pytest.fixture
def box(monkeypatch):
    """Fixture disks; helper calls recorded instead of run."""
    calls = []
    data = json.loads((FIX / "lsblk.json").read_text())
    monkeypatch.setattr(system, "list_disks", lambda: disks.parse_lsblk(data, IDS))
    monkeypatch.setattr(system, "smart", lambda d: disks.smart_summary(None))
    monkeypatch.setattr(system, "job_active", lambda: False)
    monkeypatch.setattr(system, "power_warning", lambda: "")

    def helper(*args, timeout=120):
        calls.append(args)
        return ""

    monkeypatch.setattr(system, "helper", helper)
    webapp.app.config["TESTING"] = True
    client = webapp.app.test_client()
    client.environ_base["HTTP_ORIGIN"] = "http://localhost"  # what a browser sends
    return client, calls


def test_index_lists_disks(box):
    client, _ = box
    html = client.get("/").get_data(as_text=True)
    assert "WD Elements 2621" in html and "Seagate Expansion" in html
    assert "Speicherkarte der Box" in html
    assert 'value="mmcblk0"' not in html  # boot card has no radio buttons


def test_choose_and_start(box):
    client, calls = box
    client.post("/auswahl", data={"src": "usb-WD-0:0", "dst": "usb-SG-0:0", "retries": "3"})
    assert system.load_choice() == {"src": ["usb-WD-0:0"], "dst": "usb-SG-0:0", "retries": "3"}
    client.post("/start", data={"mode": "auto"})
    client.post("/start", data={"mode": "deleted"})
    assert calls == [("start", m, "/dev/disk/by-id/usb-SG-0:0", "3", "/dev/disk/by-id/usb-WD-0:0")
                     for m in ("auto", "deleted")]
    assert client.post("/start", data={"mode": "rm"}).status_code == 400


def test_choose_rejects_same_disk_and_boot_card(box):
    client, calls = box
    for src, dst in (("usb-WD-0:0", "usb-WD-0:0"), ("", "usb-SG-0:0"), ("sda", "sdb")):
        client.post("/auswahl", data={"src": src, "dst": dst})
        assert system.load_choice() == {}
    client.post("/start", data={"mode": "auto"})
    assert calls == []


def test_start_refused_when_target_unusable(box):
    client, calls = box
    # sda: no filesystem
    system.save_choice({"src": ["usb-SG-0:0"], "dst": "usb-WD-0:0", "retries": "1"})
    r = client.post("/start", data={"mode": "auto"}, follow_redirects=True)
    assert "formatiert" in r.get_data(as_text=True) and calls == []


def test_format_needs_word_and_matching_size(box):
    client, calls = box
    system.save_choice({"src": ["usb-SG-0:0"], "dst": "usb-WD-0:0", "retries": "1"})
    size = "1000204886016"
    client.post("/formatieren", data={"confirm": "ja", "size": size})
    client.post("/formatieren", data={"confirm": "FORMATIEREN", "size": "123"})
    assert calls == []
    client.post("/formatieren", data={"confirm": "formatieren", "size": size})
    assert calls == [("format", "/dev/disk/by-id/usb-WD-0:0", size)]


def test_choice_follows_disk_after_replug(box, monkeypatch):
    """Review finding: sdX swapped after a reboot must not move the roles to other disks."""
    client, calls = box
    system.save_choice({"src": "usb-WD-0:0", "dst": "usb-SG-0:0", "retries": "1"})  # v0.1 file
    data = json.loads((FIX / "lsblk.json").read_text())
    swapped = {"sda": "usb-SG-0:0", "sdb": "usb-WD-0:0"}  # names swapped, disks kept
    monkeypatch.setattr(system, "list_disks", lambda: disks.parse_lsblk(data, swapped))
    client.post("/formatieren", data={"confirm": "FORMATIEREN", "size": "1000204886016"})
    # format only ever reaches the chosen target, never the defective WD disk (now sdb)
    assert calls == [("format", "/dev/disk/by-id/usb-SG-0:0", "1000204886016")]
    assert not any("usb-WD" in a for c in calls if c[0] == "format" for a in c)


def test_foreign_origin_and_host_refused(box):
    client, calls = box
    r = client.post("/stop", headers={"Origin": "http://evil.example"})
    assert r.status_code == 403 and calls == []
    client.environ_base.pop("HTTP_ORIGIN")
    assert client.post("/stop").status_code == 403 and calls == []  # no Origin, no Referer
    r = client.post("/stop", headers={"Referer": "http://localhost/"})
    assert r.status_code == 302
    assert client.get("/", headers={"Host": "[fe80::1]"}).status_code == 200
    assert client.get("/", headers={"Host": "evil.example"}).status_code == 400
    assert client.get("/", headers={"Host": "192.168.1.20"}).status_code == 200
    assert client.get("/", headers={"Host": "diskrescue.local"}).status_code == 200


def test_interrupted_job_detected(box, isolated):
    (isolated / "state.json").write_text(json.dumps({"phase": "imaging", "out": "/nix"}))
    assert system.job_state()["phase"] == "interrupted"


def test_raid_group_marked_with_one_button(monkeypatch):
    data = json.loads((FIX / "lsblk-raid.json").read_text())
    ids = {"sdb": "usb-T", "sdc": "ata-1", "sdd": "ata-2", "sde": "ata-3"}
    monkeypatch.setattr(system, "list_disks", lambda: disks.parse_lsblk(data, ids))
    monkeypatch.setattr(system, "smart", lambda d: disks.smart_summary(None))
    monkeypatch.setattr(system, "job_active", lambda: False)
    monkeypatch.setattr(system, "power_warning", lambda: "")
    client = webapp.app.test_client()
    client.environ_base["HTTP_ORIGIN"] = "http://localhost"
    html = client.get("/").get_data(as_text=True)
    assert "RAID-Verbund <b>„DiskStation:2“</b>" in html and 'value="ata-1 ata-2 ata-3"' in html
    client.post("/auswahl", data={"src": "ata-1", "raid": "ata-1 ata-2 ata-3", "dst": "usb-T"})
    assert system.load_choice()["src"] == ["ata-1", "ata-2", "ata-3"]
    assert "Alle als defekt markieren" not in client.get("/").get_data(as_text=True)


@pytest.mark.parametrize("state", ["idle", "running", "done", "raid"])
def test_demo_pages_render(monkeypatch, state):
    monkeypatch.setattr(system, "DEMO", state)
    html = webapp.app.test_client().get("/").get_data(as_text=True)
    assert "WD Elements" in html
    if state == "raid":
        assert "1 weitere" in html and "DiskStation:2" in html
    if state == "running":
        assert "Anhalten" in html and "41.2 %" in html
    if state == "done":
        assert "48213 Dateien" in html
