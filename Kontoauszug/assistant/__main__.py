"""python -m assistant: serve the assistant with waitress.

Normally behind nginx (scripts/nginx/): the assistant listens on 127.0.0.1:8080 only, nginx
terminates TLS on 443 with the Let's Encrypt certificate (common/tls.py) and serves port 80.
Only nginx on the same host may set X-Forwarded-For/-Proto (trusted_proxy=127.0.0.1): the
assistant needs the client's address (setup WLAN, throttling) and whether it came via HTTPS.
Without nginx (an old box updated without apt), install.sh sets AUSZUGSDRUCK_BIND=0.0.0.0
and AUSZUGSDRUCK_PORT=80 in a unit drop-in; then there is no HTTPS.
"""

import os

from waitress import serve

from assistant.app import create_app
from common.logsafe import setup_logging


def serve_options():
    return {
        "host": os.environ.get("AUSZUGSDRUCK_BIND", "127.0.0.1"),
        "port": int(os.environ.get("AUSZUGSDRUCK_PORT", "8080")),
        "threads": 8,
        "trusted_proxy": "127.0.0.1",
        "trusted_proxy_count": 1,
        "trusted_proxy_headers": {"x-forwarded-for", "x-forwarded-proto"},
        "clear_untrusted_proxy_headers": True,
    }


if __name__ == "__main__":
    setup_logging("assistant")
    serve(create_app(), **serve_options())
