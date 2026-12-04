"""Filesystem locations. AUSZUGSDRUCK_ROOT prefixes all of them (tests); read at access time."""

import os
from pathlib import Path


def __getattr__(name):
    root = os.environ.get("AUSZUGSDRUCK_ROOT", "")
    state = Path(root + "/var/lib/auszugsdruck")
    table = {
        "CONFIG": Path(root + "/etc/auszugsdruck/config.yaml"),
        "STATE_DIR": state,
        "QUEUE": state / "queue",
        "PRINTED": state / "gedruckt",
        "STATUS_DIR": state / "status",
        "STATE_DB": state / "state.db",
        "SECRETS": state / "secrets.bin",
        "TPM_CRED": Path(root + "/var/lib/auszugsdruck-key/device.cred"),  # root-only, TPM-sealed
        "DEVICE_KEY": Path(root + "/run/auszugsdruck/device.key"),  # written by root at boot
    }
    try:
        return table[name]
    except KeyError:
        raise AttributeError(name) from None
