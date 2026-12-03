"""build/fetch-blz.py: parsers, merge and validation on small inline samples (no network)."""

import csv
import hashlib
import importlib.util
import io
import re
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "fetch_blz", Path(__file__).resolve().parent.parent / "build" / "fetch-blz.py")
fb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fb)


def bb_line(blz, merkmal, name, bic, pan=""):
    """One 168-char record of the Bundesbank fixed-width file."""
    line = (blz + merkmal + name.ljust(58) + "10591" + "Berlin".ljust(35)
            + name[:27].ljust(27) + pan.ljust(5) + bic.ljust(11) + "09" + "000001" + "U0"
            + "00000000")
    assert len(line) == 168
    return line


BB = "\r\n".join([
    bb_line("10000000", "1", "Bundesbank", "MARKDEF1100", "20100"),
    bb_line("10000000", "2", "Bundesbank Filiale", "MARKDEF1100"),
    bb_line("12030000", "1", "Deutsche; Kreditbank   Berlin", ""),
    bb_line("1234567X", "1", "Kaputt", "XXXXDEFFXXX"),
    "zu kurz",
]) + "\r\n"

HBCI = """\
# Kommentar
12030000=Deutsche Kreditbank Berlin|Berlin|BYLADEM1001|00|i111.by.s-hbci.de|https://fints.dkb.de/fints|220|300|
10000000=Bundesbank|Berlin|MARKDEF1100|09|||||
20000000=Nur http|Hamburg|ABCDDEFFXXX|00||http://unsicher.example/fints|300|300|
30000000=Leerzeichen|Köln|ABCDDEFFXXX|00||https://a b.example/|300|300|
40000000=Semikolon|Köln|ABCDDEFFXXX|00||https://a.example/x;y|300|300|
50000000=Kurz
kaputt=a|b|c|d|e|https://x.example/|
"""


def test_parse_bundesbank_keeps_only_merkmal_1_and_valid_blz():
    banks = fb.parse_bundesbank(BB)
    assert banks == {
        "10000000": ("Bundesbank", "MARKDEF1100"),
        "12030000": ("Deutsche Kreditbank Berlin", ""),  # ';' and extra spaces gone
    }


def test_parse_hbci_urls_must_be_clean_https():
    h = fb.parse_hbci(HBCI)
    assert h["12030000"] == ("BYLADEM1001", "https://fints.dkb.de/fints")
    assert h["10000000"] == ("MARKDEF1100", "")
    for blz in ("20000000", "30000000", "40000000"):
        assert h[blz][1] == "", blz
    assert h["50000000"] == ("", "")
    assert "kaputt" not in h


URL_OK = ["https://fints.example/x", "https://banking-bw4.s-fints-pt-bw.de/fints30",
          "https://fints.example:443/x", "https://Fints.Example.DE/"]
URL_BAD = ["http://x.example", "https://", "https://a b", "ftp://x", "https://x.example/\n",
           "https://user:pw@x.example/", "https://@x.example/", "https://192.168.1.1/",
           "https://[::1]/", "https://localhost/", "https://box.local/", "https://intranet/",
           "https://x.example:8443/", "https://x.example:abc/", "https://x.example/?a=1",
           "https://x.example/#f", "https://x.example/\x7f", "https://exämple.de/",
           "https://x.example\t/"]


def test_valid_url():
    for good in URL_OK:
        assert fb.valid_url(good), good
    for bad in [*URL_BAD, "https://a;b.example/"]:
        assert not fb.valid_url(bad), bad


def test_valid_url_matches_app_rules():
    """fetch-blz duplicates common.config.validate_fints_url (it must stay stdlib-only)."""
    from common import config
    if not hasattr(config, "validate_fints_url"):
        pytest.skip("common.config.validate_fints_url not there yet")
    for url in URL_OK + URL_BAD:
        try:
            config.validate_fints_url(url)
            app_ok = True
        except ValueError:
            app_ok = False
        assert fb.valid_url(url) == app_ok, url


def test_hbci_source_is_pinned_and_hash_checked(monkeypatch):
    assert fb.HBCI_COMMIT in fb.HBCI_URL and re.fullmatch(r"[0-9a-f]{40}", fb.HBCI_COMMIT)
    assert re.fullmatch(r"[0-9a-f]{64}", fb.HBCI_SHA256)

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(fb.urllib.request, "urlopen", lambda *a, **k: Resp(b"tampered"))
    with pytest.raises(SystemExit, match="sha256"):
        fb.fetch(fb.HBCI_URL, "utf-8", fb.HBCI_SHA256)
    good = hashlib.sha256(b"tampered").hexdigest()
    assert fb.fetch(fb.HBCI_URL, "utf-8", good) == "tampered"


def test_merge_and_csv_roundtrip_matches_assistant_format():
    rows = fb.merge(fb.parse_bundesbank(BB), fb.parse_hbci(HBCI))
    text = fb.to_csv(rows)
    assert text.splitlines()[0] == "blz;name;bic;fints_url"
    got = list(csv.DictReader(io.StringIO(text), delimiter=";"))
    assert got == [
        {"blz": "10000000", "name": "Bundesbank", "bic": "MARKDEF1100", "fints_url": ""},
        # BIC missing at the Bundesbank -> taken from hbci4java
        {"blz": "12030000", "name": "Deutsche Kreditbank Berlin", "bic": "BYLADEM1001",
         "fints_url": "https://fints.dkb.de/fints"},
    ]


def test_merge_drops_malformed_bic_and_hbci_only_banks():
    rows = fb.merge({"10000000": ("Bank", "bad bic")}, {"99999999": ("X", "https://x.example")})
    assert rows == [{"blz": "10000000", "name": "Bank", "bic": "", "fints_url": ""}]


def test_assistant_resolves_generated_csv(tmp_path, monkeypatch):
    from assistant import blz
    p = tmp_path / "blz.csv"
    p.write_text(fb.to_csv(fb.merge(fb.parse_bundesbank(BB), fb.parse_hbci(HBCI))),
                 encoding="utf-8")
    monkeypatch.setenv("AUSZUGSDRUCK_BLZ_CSV", str(p))
    assert blz.resolve("12030000")["fints_url"] == "https://fints.dkb.de/fints"


def test_find_txt_link():
    html = '<a href="/x.pdf">x</a><a href="/resource/blob/1/abc/blz-aktuell-txt-data.txt">t</a>'
    assert (fb.find_txt_link(html, "https://www.bundesbank.de/de/page")
            == "https://www.bundesbank.de/resource/blob/1/abc/blz-aktuell-txt-data.txt")
