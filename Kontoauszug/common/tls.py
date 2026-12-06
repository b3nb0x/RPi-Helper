"""HTTPS for the web UI with a Let's Encrypt certificate (DNS-01 via lego).

The box only lives in the home network, so the certificate is obtained by DNS: the owner
registers a name (free at deSEC or DuckDNS, or an own domain), the box proves ownership
through the DNS provider's API and points the name at its LAN address.

This module only *reads* (assistant, status). Writing is done by the root helper
(scripts/tls_root.py): /etc/auszugsdruck-tls/privat (root only: API token, lego account)
and /etc/auszugsdruck-tls/live (pair.pem = key + chain for nginx, cert.pem, state.json).
TLS itself is done by nginx (scripts/nginx/); the assistant only listens on 127.0.0.1.
That directory is not inside /etc/auszugsdruck, which the service user can write.
"""

import json
import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from cryptography import x509

from common import paths

# key: (label, lego DNS provider, environment variable for the token, sets the A record)
PROVIDERS = {
    "desec": ("deSEC (kostenlos, Namen wie meier.dedyn.io)", "desec", "DESEC_TOKEN", True),
    "duckdns": ("DuckDNS (kostenlos, Namen wie meier.duckdns.org)", "duckdns", "DUCKDNS_TOKEN",
                True),
    "cloudflare": ("Cloudflare (eigene Domain)", "cloudflare", "CLOUDFLARE_DNS_API_TOKEN", False),
    "hetzner": ("Hetzner DNS (eigene Domain)", "hetzner", "HETZNER_API_KEY", False),
    "ionos": ("IONOS (eigene Domain)", "ionos", "IONOS_API_KEY", False),
}
DOMAIN_RE = re.compile(r"(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
TOKEN_RE = re.compile(r"[A-Za-z0-9._~+/=:-]{8,300}")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]{1,64}@(?:[A-Za-z0-9-]{1,63}\.){1,8}[A-Za-z]{2,63}")
RENEW_DAYS = 30   # lego renews when fewer days are left
WARN_DAYS = 14    # status page warns below this
STALE_DAYS = 3    # the daily renewal timer has not run for this long: warn


def base():
    return Path(os.environ.get("AUSZUGSDRUCK_ROOT", "") + "/etc/auszugsdruck-tls")


def live():
    return base() / "live"


def verified_path():
    """Written by the assistant once a browser reached it via https://<domain>."""
    return paths.STATE_DIR / "tls-verified"


def valid_domain(d):
    return isinstance(d, str) and bool(DOMAIN_RE.fullmatch(d))


def status(now=None):
    """{domain, provider, active, verified, not_after, days_left, last_error, checked}.
    active: certificate and key (live/pair.pem) present, for the configured name, not expired.
    domain set but not active: HTTPS was set up and is broken (expired, wrong name)."""
    st = {"domain": "", "provider": "", "active": False, "verified": False, "not_after": None,
          "days_left": None, "last_error": "", "checked": None, "eingerichtet": False}
    try:
        data = json.loads((live() / "state.json").read_text())
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict) or not valid_domain(data.get("domain")):
        return st
    st["domain"] = data["domain"]
    st["provider"] = data.get("provider") if data.get("provider") in PROVIDERS else ""
    st["last_error"] = str(data.get("last_error") or "")[:300]
    st["eingerichtet"] = data.get("eingerichtet", True) is True
    try:
        st["checked"] = datetime.fromisoformat(data["checked"])
    except (KeyError, TypeError, ValueError):
        pass
    try:
        cert = x509.load_pem_x509_certificate((live() / "cert.pem").read_bytes())
        names = cert.extensions.get_extension_for_class(
            x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
        not_after = cert.not_valid_after_utc
    except (OSError, ValueError, x509.ExtensionNotFound):
        return st
    now = now or datetime.now(UTC)
    st["not_after"], st["days_left"] = not_after, (not_after - now).days
    st["active"] = (st["domain"] in names and (live() / "pair.pem").is_file() and not_after > now)
    if st["active"]:
        try:
            st["verified"] = verified_path().read_text().strip() == st["domain"]
        except OSError:
            pass
    return st


def mark_verified(domain):
    p = verified_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".tls-verified")  # parallel requests
    try:
        with os.fdopen(fd, "w") as f:
            f.write(domain + "\n")
        os.replace(tmp, p)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def clear_verified():
    verified_path().unlink(missing_ok=True)


def https_listening():
    """Something listens on 127.0.0.1:443: nginx with the 443 block (scripts/tls_root.py)."""
    import socket
    port = int(os.environ.get("AUSZUGSDRUCK_TLS_PORT", "443"))
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except ConnectionRefusedError:
        return False
    except OSError:  # timeout, nginx busy (e.g. flooded from the LAN): keep HTTPS-only
        return True


def down_path():
    """Written by the root helper when nginx refused the certificate (no 443 then)."""
    return live() / "down"


def down_reason():
    try:
        return down_path().read_text().strip()
    except OSError:
        return ""
