"""python -m assistant: serve the assistant on port 80 (waitress) and, once a Let's Encrypt
certificate is installed (common/tls.py), also on port 443 with TLS (cheroot)."""

import logging
import os
import ssl
import threading

from waitress import serve

from assistant.app import create_app
from common import tls
from common.logsafe import setup_logging

log = logging.getLogger("assistant")


def https_server(app, port):
    """cheroot WSGI server with the box's certificate; None without an active certificate."""
    if not tls.status()["active"]:
        return None
    from cheroot import wsgi
    from cheroot.ssl.builtin import BuiltinSSLAdapter
    srv = wsgi.Server(("0.0.0.0", port), app, numthreads=8, server_name="auszugsbox")
    adapter = BuiltinSSLAdapter(str(tls.live() / "cert.pem"), str(tls.live() / "key.pem"))
    adapter.context.minimum_version = ssl.TLSVersion.TLSv1_2
    srv.ssl_adapter = adapter
    return srv


if __name__ == "__main__":
    setup_logging("assistant")
    app = create_app()
    try:
        srv = https_server(app, int(os.environ.get("AUSZUGSDRUCK_TLS_PORT", "443")))
    except (OSError, ssl.SSLError, ImportError) as e:  # broken certificate: HTTP keeps working
        log.error("HTTPS not started: %s", type(e).__name__)
        srv = None
    if srv:
        threading.Thread(target=srv.safe_start, name="https", daemon=True).start()
    serve(app, host="0.0.0.0", port=int(os.environ.get("AUSZUGSDRUCK_PORT", "80")), threads=8)
