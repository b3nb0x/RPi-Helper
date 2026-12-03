import stat

import pytest
import yaml

from common import config


def write(path, data):
    path.write_text(yaml.safe_dump(data))
    return path


def test_defaults_merged(tmp_path):
    cfg = config.load(write(tmp_path / "c.yaml", {"version": 1, "sync": {"schedule": "daily"}}))
    assert cfg["sync"]["schedule"] == "daily"
    assert cfg["reset_button"]["gpio"] == 17
    assert cfg["printer"]["driver"] == "everywhere"
    assert cfg["admin"]["ssh_enabled"] is False


def test_empty_file_gives_defaults(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("")
    assert config.load(p)["sync"]["schedule"] == "*-*-* 08:30:00"


def test_save_roundtrip_atomic_mode(tmp_path):
    p = tmp_path / "sub" / "c.yaml"
    cfg = config.load(write(tmp_path / "in.yaml", {"version": 1, "bank": {"blz": "12345678"}}))
    config.save(cfg, p)
    assert stat.S_IMODE(p.stat().st_mode) == 0o640
    assert config.load(p) == cfg
    assert [f.name for f in p.parent.iterdir()] == ["c.yaml"]


def test_default_path_uses_root(root):
    from common import paths

    config.save(config.load(write(root / "x.yaml", {"version": 1})), paths.CONFIG)
    assert config.load()["version"] == 1


@pytest.mark.parametrize(
    "data",
    [
        {"version": 2},
        {"version": 1, "bank": {"blz": "1234567"}},
        {"version": 1, "bank": {"blz": "1234567a"}},
        {"version": 1, "bank": {"blz": 12345678}},
        {"version": 1, "sync": {"schedule": ""}},
        {"version": 1, "sync": {"schedule": "a\nb"}},
        {"version": 1, "sync": {"schedule": 5}},
        {"version": 1, "reset_button": {"gpio": 28}},
        {"version": 1, "reset_button": {"gpio": -1}},
        {"version": 1, "reset_button": {"gpio": "17"}},
        {"version": 1, "reset_button": {"gpio": True}},
    ],
)
def test_invalid_rejected(tmp_path, data):
    with pytest.raises(ValueError):
        config.load(write(tmp_path / "c.yaml", data))


def test_save_validates(tmp_path):
    cfg = config.load(write(tmp_path / "in.yaml", {"version": 1}))
    cfg["reset_button"]["gpio"] = 99
    with pytest.raises(ValueError):
        config.save(cfg, tmp_path / "out.yaml")
    assert not (tmp_path / "out.yaml").exists()


def test_gpio_boundaries(tmp_path):
    for gpio in (0, 27):
        config.load(write(tmp_path / "c.yaml", {"version": 1, "reset_button": {"gpio": gpio}}))


@pytest.mark.parametrize(
    "text",
    [
        "- a\n- b\n",
        "bank: null\n",
        "sync: null\n",
        "version: true\n",
        "printer: {driver: '-x'}\n",
        "sync: {schedule: '08:30; rm -rf /'}\n",
        "sync: {schedule: \"08:30\\r\\nExecStart=/bin/sh\"}\n",
        "admin: {ssh_enabled: 'yes please'}\n",
    ],
)
def test_malformed_config_raises_valueerror(tmp_path, text):
    p = tmp_path / "c.yaml"
    p.write_text(text)
    with pytest.raises(ValueError):
        config.load(p)


def test_defaults_not_mutated_by_callers(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("version: 1\n")
    config.load(p)["reset_button"]["gpio"] = 99
    assert config.DEFAULTS["reset_button"]["gpio"] == 17


def test_load_refuses_symlink(tmp_path):
    real = tmp_path / "real.yaml"
    real.write_text("version: 1\n")
    link = tmp_path / "c.yaml"
    link.symlink_to(real)
    with pytest.raises(OSError):
        config.load(link)
