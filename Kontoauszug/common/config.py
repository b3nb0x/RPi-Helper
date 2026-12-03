import copy
import ipaddress
import os
import re
import stat
from urllib.parse import urlsplit

import yaml

from common import atomic, paths

DEFAULTS = {
    "version": 1,
    "sync": {"schedule": "*-*-* 08:30:00"},
    "printer": {"driver": "everywhere"},
    "reset_button": {"gpio": 17},
    "admin": {"ssh_enabled": False},
}


def _merge(base, over):
    out = copy.deepcopy(base)  # callers mutate the result; DEFAULTS must stay untouched
    for k, v in over.items():
        out[k] = _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


_SCHEDULE = re.compile(r"^[\w *:,/.~-]+$")
_DRIVER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")


def validate_fints_url(url):
    """The PIN is sent to this URL: accept only a plain https URL of a public host name."""
    if not isinstance(url, str) or not url.isascii() or re.search(r"[\s\x00-\x1f\x7f]", url):
        raise ValueError("fints_url is invalid")
    try:
        u = urlsplit(url)
        host, port = u.hostname, u.port
    except ValueError:
        raise ValueError("fints_url is invalid") from None
    if u.scheme != "https" or not host or "@" in u.netloc or u.query or u.fragment \
            or "?" in url or "#" in url or port not in (None, 443):
        raise ValueError("fints_url must be a plain https URL")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("fints_url must not be an IP address")
    if host == "localhost" or host.endswith((".local", ".localhost")) or "." not in host.strip("."):
        raise ValueError("fints_url must be a public host name")


def _validate(cfg):
    if not isinstance(cfg, dict):
        raise ValueError("config must be a mapping")
    for section in ("bank", *[k for k, v in DEFAULTS.items() if isinstance(v, dict)]):
        if not isinstance(cfg.get(section, {}), dict):
            raise ValueError(f"{section} must be a mapping")
    if type(cfg["version"]) is not int or cfg["version"] != 1:
        raise ValueError(f"unsupported config version: {cfg['version']!r}")
    blz = cfg.get("bank", {}).get("blz")
    if blz is not None and not (isinstance(blz, str) and blz.isascii() and blz.isdigit()
                                and len(blz) == 8):
        raise ValueError("bank.blz must be 8 digits")
    if cfg.get("bank", {}).get("fints_url") is not None:
        validate_fints_url(cfg["bank"]["fints_url"])
    schedule = cfg["sync"]["schedule"]
    # ends up in a systemd unit: allow only OnCalendar characters
    if not isinstance(schedule, str) or not _SCHEDULE.fullmatch(schedule) or not schedule.strip():
        raise ValueError("sync.schedule must be a systemd OnCalendar expression")
    driver = cfg["printer"]["driver"]
    if not isinstance(driver, str) or not _DRIVER.match(driver):
        raise ValueError("printer.driver is invalid")
    if type(cfg["admin"]["ssh_enabled"]) is not bool:
        raise ValueError("admin.ssh_enabled must be true or false")
    gpio = cfg["reset_button"]["gpio"]
    if type(gpio) is not int or not 0 <= gpio <= 27:
        raise ValueError("reset_button.gpio must be an int 0..27")


def load(path=None):
    # The root helper reads this file from a group-writable dir: never follow a planted symlink.
    fd = os.open(path or paths.CONFIG, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd) as f:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("config is not a regular file")
        try:
            raw = yaml.safe_load(f) or {}
        except yaml.YAMLError:
            raise ValueError("config is not valid YAML") from None
    if not isinstance(raw, dict):
        raise ValueError("config must be a mapping")
    for k, v in raw.items():
        if isinstance(DEFAULTS.get(k), dict) and not isinstance(v, dict):
            raise ValueError(f"{k} must be a mapping")
    cfg = _merge(DEFAULTS, raw)
    _validate(cfg)
    return cfg


def save(cfg, path=None):
    _validate(cfg)
    atomic.write(path or paths.CONFIG, yaml.safe_dump(cfg, allow_unicode=True).encode(), 0o640)
