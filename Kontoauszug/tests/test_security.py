"""assistant/security.py: ratings at entry time and read-only live facts."""

import pytest

from assistant import security


@pytest.fixture(autouse=True)
def wifi_card(monkeypatch):
    """Ratings must not depend on whether the test machine has a Wi-Fi card."""
    monkeypatch.setattr(security, "has_wifi_device", lambda: True)


@pytest.mark.parametrize("sec,expected", [
    ("WPA3", "wpa3"), ("WPA2 WPA3", "wpa2"), ("WPA2", "wpa2"), ("WPA1 WPA2", "wpa2"),
    ("WPA1", "alt"), ("WEP", "alt"), ("", "offen"), ("--", "offen"), (None, "wpa2")])
def test_wifi_type(sec, expected):
    assert security.wifi_type(sec) == expected


@pytest.mark.parametrize("psk,expected", [
    ("a" * 20, "gut"), ("abcdEFGH12!x", "gut"), ("abcdefgh1234", "mittel"),
    ("abcdefgh", "mittel"), ("abc12", "schwach"), ("", "schwach"), ("f" * 64, "gut"),
    ("a" * 19, "mittel"), ("Abcdefgh12!", "mittel")])
def test_psk_strength(psk, expected):
    assert security.psk_strength(psk) == expected


def facts(monkeypatch, nmcli="ethernet:connected\nwifi:disconnected", fw="active\n",
          neigh="10.0.0.2 dev eth0 lladdr aa REACHABLE\n10.0.0.3 dev eth0 lladdr bb STALE\n"
                "10.0.0.4 dev eth0  FAILED\n"):
    out = {"nmcli": nmcli, "systemctl": fw, "ip": neigh}
    monkeypatch.setattr(security, "_run", lambda *a: out[a[0]])


CFG = {"admin": {"ssh_enabled": False}, "printer": {"uri": "ipps://p/ipp/print"},
       "network": {"wifi": "ok", "wifi_type": "wpa2", "wifi_psk": "gut"}}


def levels(items):
    return {i["key"]: i["level"] for i in items}


def test_all_good_is_gut(monkeypatch):
    facts(monkeypatch)
    items = security.collect(CFG, hotspot=False)
    assert security.overall(items) == "gut"
    lv = levels(items)
    assert lv["web"] == "note" and lv["bank"] == "ok" and lv["devices"] == "info"
    assert [i for i in items if i["key"] == "devices"][0]["text"].startswith("2 ")
    assert [i for i in items if i["key"] == "connection"][0]["text"] == "Per Kabel"


def test_firewall_off_is_schwach(monkeypatch):
    facts(monkeypatch, fw="inactive\n")
    assert security.overall(security.collect(CFG, hotspot=False)) == "schwach"


def test_commands_failing_count_as_not_ok(monkeypatch):
    monkeypatch.setattr(security, "_run", lambda *a: None)
    items = security.collect(CFG, hotspot=False)
    assert levels(items)["firewall"] == "bad"
    assert levels(items)["connection"] == "info" and levels(items)["devices"] == "info"


@pytest.mark.parametrize("change,key,level,overall", [
    ({"admin": {"ssh_enabled": True}}, "ssh", "warn", "mittel"),
    ({"printer": {"uri": "ipp://p"}}, "printer", "warn", "mittel"),
    ({"printer": {"uri": "hp:/usb/X?serial=1"}}, "printer", "ok", "gut"),
    ({"network": {"wifi": "none"}}, "wifi", "warn", "mittel"),
    ({"network": {"wifi": "ok", "wifi_type": "wpa3", "wifi_psk": "mittel"}},
     "wifi_psk", "warn", "mittel"),
    ({"network": {"wifi": "ok", "wifi_type": "wpa2", "wifi_psk": "schwach"}},
     "wifi_psk", "bad", "schwach"),
    ({"network": {"wifi": "ok", "wifi_type": "offen", "wifi_psk": "gut"}},
     "wifi_type", "bad", "schwach"),
    ({"network": {"wifi": "ok", "wifi_type": "wpa3", "wifi_psk": "gut"}},
     "wifi_type", "ok", "gut"),
])
def test_config_facts(monkeypatch, change, key, level, overall):
    facts(monkeypatch)
    items = security.collect({**CFG, **change}, hotspot=False)
    assert levels(items)[key] == level and security.overall(items) == overall


def test_hotspot_is_a_warning(monkeypatch):
    facts(monkeypatch)
    items = security.collect(CFG, hotspot=True)
    assert levels(items)["hotspot"] == "warn" and security.overall(items) == "mittel"


def test_connection_type_wlan(monkeypatch):
    facts(monkeypatch, nmcli="wifi:connected\nethernet:unavailable")
    items = security.collect(CFG, hotspot=False)
    assert [i for i in items if i["key"] == "connection"][0]["text"] == "Per WLAN"


def test_every_item_has_plain_text(monkeypatch):
    facts(monkeypatch, fw="inactive\n")
    for i in security.collect({**CFG, "network": {"wifi": "none"}}, hotspot=True):
        assert i["label"] and i["text"] and i["level"] in ("ok", "warn", "bad", "info", "note")
        if i["level"] in ("warn", "bad"):
            assert i["todo"]


def test_not_full_skips_live_facts(monkeypatch):
    calls = []
    monkeypatch.setattr(security, "_run", lambda *a: calls.append(a[0]) or "active\n")
    items = security.collect(CFG, hotspot=False, full=False)
    assert calls == ["systemctl"]
    assert not {"connection", "devices"} & set(levels(items))
    assert security.overall(items) == "gut"


def test_has_wifi_device(tmp_path, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(security, "SYS_NET", tmp_path)
    (tmp_path / "eth0").mkdir()
    assert not security.has_wifi_device()
    (tmp_path / "wlp2s0" / "wireless").mkdir(parents=True)
    assert security.has_wifi_device()


def test_no_wifi_device_is_info_not_warning(monkeypatch):
    monkeypatch.setattr(security, "has_wifi_device", lambda: False)
    assert [i["level"] for i in security._wifi_items({})] == ["info"]
