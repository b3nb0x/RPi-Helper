"""Audit follow-ups: a rescue that lost something must not end as a plain "Fertig"."""
# SPDX-License-Identifier: Apache-2.0
import test_job
from test_job import FAKES, job  # noqa: F401  (fixture)

PARTIAL_RSYNC = r'mkdir -p "${@: -1}"; touch "${@: -1}/brief.txt"; exit 23'


def fake(tmp_path, name, body):
    """Replace one fake tool after the job fixture has written them all."""
    f = tmp_path / "bin" / name
    f.write_text(f'#!/bin/bash\necho "{name} $*" >>"{tmp_path / "calls.log"}"\n{body}\n')
    f.chmod(0o755)


def plain(tmp_path):
    fake(tmp_path, "mdadm", "true")   # one plain disk, no RAID metadata


def test_rsync_partial_read_is_reported(job, tmp_path):  # noqa: F811
    plain(tmp_path)
    fake(tmp_path, "rsync", PARTIAL_RSYNC)
    r, state, _, _ = job("auto", "1", "usb-A", FAKE_FS="ext4")
    assert r.returncode == 0, r.stderr
    assert state["phase"] == "done"
    assert "nicht gelesen" in state["message"]


def test_volume_that_cannot_be_opened_is_reported(job, tmp_path):  # noqa: F811
    plain(tmp_path)
    fake(tmp_path, "mount", "exit 32")
    fake(tmp_path, "e2fsck", "exit 8")
    r, state, _, _ = job("auto", "1", "usb-A", FAKE_FS="ext4")
    assert r.returncode == 0, r.stderr
    assert "ließ sich nicht öffnen" in state["message"]


def test_ddrescue_message_is_not_overwritten(job, tmp_path):  # noqa: F811
    plain(tmp_path)
    fake(tmp_path, "rsync", PARTIAL_RSYNC)
    fake(tmp_path, "ddrescue", FAKES["ddrescue"] + "\nexit 1")
    r, state, _, _ = job("auto", "1", "usb-A", FAKE_FS="ext4")
    assert "nicht vollständig gelesen" in state["message"]
    assert "Dateien von" in state["message"]


def test_fsscan_crash_is_reported(job, tmp_path):  # noqa: F811
    plain(tmp_path)
    fake(tmp_path, "mount", "exit 32")    # nothing mountable -> find_lost runs fsscan
    fake(tmp_path, "e2fsck", "exit 8")
    app = tmp_path / "app"
    (app / "rescue").mkdir(parents=True)
    for f in ("mdscan.py", "mapfile.py", "__init__.py"):
        (app / "rescue" / f).write_text((test_job.APP / "rescue" / f).read_text())
    (app / "rescue" / "fsscan.py").write_text("raise SystemExit(3)\n")
    r, state, _, _ = job("auto", "1", "usb-A", FAKE_FS="ext4", DISKRESCUE_APP=str(app))
    assert r.returncode == 0, r.stderr
    assert "Suche nach verlorenen Partitionen" in state["message"]
