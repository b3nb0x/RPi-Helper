#!/usr/bin/env python3
"""Build assistant/data/blz.csv (blz;name;bic;fints_url) for the image. Stdlib only.

Sources (PLAN.md 3a), both fetched at build time and never committed:
  * Deutsche Bundesbank "Bankleitzahlendatei" (fixed-width TXT, ISO-8859-1): names and BICs.
    The download URL carries a per-release hash, so by default the public download page is
    read and its "blz-aktuell-txt-data.txt" link followed. A direct .txt URL also works.
  * hbci4java blz.properties (LGPL): the FinTS PIN/TAN URLs, pinned to a commit and checked
    against HBCI_SHA256 (the URLs decide where the PIN goes). To update: bump HBCI_COMMIT to
    a reviewed commit and set HBCI_SHA256 to `sha256sum blz.properties` of that commit.

  fetch-blz.py [--bundesbank URL] [--hbci URL] [--out PATH]
  env: BLZ_BUNDESBANK_URL, BLZ_HBCI_URL override the defaults.
"""
# SPDX-License-Identifier: Apache-2.0

import argparse
import csv
import hashlib
import io
import ipaddress
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

BUNDESBANK_PAGE = ("https://www.bundesbank.de/de/aufgaben/unbarer-zahlungsverkehr/serviceangebot/"
                   "bankleitzahlen/download-bankleitzahlen-602592")
HBCI_COMMIT = "9eddd2cb8554313124a6f7cd46cfdec4c55583a3"  # master on 2026-12-03
HBCI_URL = (f"https://raw.githubusercontent.com/hbci4j/hbci4java/{HBCI_COMMIT}/src/main/"
            "resources/blz.properties")
HBCI_SHA256 = "7282b742869043f36744d3cdc5afd027c8490e48ee041d84625df2c6f4c302e2"
OUT = Path(__file__).resolve().parent.parent / "assistant" / "data" / "blz.csv"
MIN_BANKS = 1000  # the real file has ~3500 head offices; fewer means a broken download
_BLZ = re.compile(r"\d{8}")


def clean_name(s):
    return " ".join(s.replace(";", " ").split())


def valid_url(url):
    """Same rules as common.config.validate_fints_url (stdlib only, so duplicated; a test
    keeps both in step), plus no ";" because it is the CSV delimiter."""
    if not url.isascii() or re.search(r"[\s;\x00-\x1f\x7f?#]", url):
        return False
    try:
        u = urllib.parse.urlsplit(url)
        host, port = u.hostname, u.port
    except ValueError:
        return False
    if u.scheme != "https" or not host or "@" in u.netloc or port not in (None, 443):
        return False
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        pass
    return not (host == "localhost" or host.endswith((".local", ".localhost"))
                or "." not in host.strip("."))


def parse_bundesbank(text):
    """Fixed-width records: BLZ 1-8, Merkmal 9, Bezeichnung 10-67, ..., BIC 140-150.

    Only Merkmal=1 (the bank itself, one per BLZ; 2 = branch). Returns {blz: (name, bic)}.
    """
    banks = {}
    for line in text.splitlines():
        blz = line[0:8]
        if len(line) < 150 or line[8] != "1" or not _BLZ.fullmatch(blz):
            continue
        banks[blz] = (clean_name(line[9:67]), line[139:150].strip())
    return banks


def parse_hbci(text):
    """blz.properties: BLZ=Name|Ort|BIC|Prüfmethode|RDH-Host|PIN/TAN-URL|HBCI-Ver|PIN/TAN-Ver|...

    Returns {blz: (bic, fints_url)}; the URL is "" unless it is a clean https URL.
    """
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line[0] in "#!" or "=" not in line:
            continue
        blz, _, value = line.partition("=")
        blz = blz.strip()
        if not _BLZ.fullmatch(blz):
            continue
        f = value.split("|")
        bic = f[2].strip() if len(f) > 2 else ""
        url = f[5].strip() if len(f) > 5 else ""
        out[blz] = (bic, url if valid_url(url) else "")
    return out


def merge(bundesbank, hbci):
    """Rows for every Bundesbank bank; BIC falls back to hbci4java, URL only from there."""
    rows = []
    for blz in sorted(bundesbank):
        name, bic = bundesbank[blz]
        hbci_bic, url = hbci.get(blz, ("", ""))
        bic = bic or hbci_bic
        rows.append({"blz": blz, "name": name,
                     "bic": bic if re.fullmatch(r"[A-Z0-9]{8}([A-Z0-9]{3})?", bic) else "",
                     "fints_url": url})
    return rows


def to_csv(rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, ["blz", "name", "bic", "fints_url"], delimiter=";",
                       lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def find_txt_link(html, base):
    m = re.search(r'href="([^"]*blz-aktuell-txt-data\.txt)"', html)
    if not m:
        raise SystemExit("fetch-blz: no blz-aktuell-txt-data.txt link on " + base)
    return urllib.parse.urljoin(base, m.group(1))


def fetch(url, encoding, sha256=None):
    if not url.startswith("https://"):
        raise SystemExit("fetch-blz: only https URLs: " + url)
    req = urllib.request.Request(url, headers={"User-Agent": "auszugsdruck-build"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
    if sha256 and hashlib.sha256(data).hexdigest() != sha256:
        raise SystemExit("fetch-blz: sha256 mismatch for " + url)
    return data.decode(encoding)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--bundesbank", default=os.environ.get("BLZ_BUNDESBANK_URL", BUNDESBANK_PAGE))
    ap.add_argument("--hbci", default=os.environ.get("BLZ_HBCI_URL", HBCI_URL))
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args(argv)

    url = a.bundesbank
    if not url.endswith(".txt"):
        url = find_txt_link(fetch(url, "utf-8"), url)
    banks = parse_bundesbank(fetch(url, "iso-8859-1"))
    if len(banks) < MIN_BANKS:
        raise SystemExit(f"fetch-blz: only {len(banks)} banks in {url}, refusing")
    # the pinned default is hash-checked; an explicit --hbci (local mirror) is the caller's call
    hbci = fetch(a.hbci, "utf-8", HBCI_SHA256 if a.hbci == HBCI_URL else None)
    rows = merge(banks, parse_hbci(hbci))

    a.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = a.out.with_suffix(".tmp")
    tmp.write_text(to_csv(rows), encoding="utf-8")
    tmp.replace(a.out)
    n_url = sum(1 for r in rows if r["fints_url"])
    print(f"fetch-blz: {len(rows)} banks, {n_url} with FinTS URL -> {a.out}")


if __name__ == "__main__":
    sys.exit(main())
