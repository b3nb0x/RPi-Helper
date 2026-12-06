"""python -m assistant: serve the assistant on port 80 (waitress) and, once a Let's Encrypt
certificate is installed (common/tls.py), also on port 443 with TLS (cheroot)."""

import logging
import os
import ssl
import threading

from waitress import serve

from assistant.app import HTTPS_UP, create_app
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
    # key and chain in one file, replaced atomically by the root helper: never a mismatched pair
    adapter = BuiltinSSLAdapter(str(tls.live() / "pair.pem"), None)  # raises if key != cert
    adapter.context.minimum_version = ssl.TLSVersion.TLSv1_2
    srv.ssl_adapter = adapter
    return srv


if __name__ == "__main__":
    setup_logging("assistant")
    app = create_app()
    try:
        srv = https_server(app, int(os.environ.get("AUSZUGSDRUCK_TLS_PORT", "443")))
        if srv:
            srv.prepare()  # bind the port here, so a failure is known before redirecting
    except Exception as e:  # noqa: BLE001 - broken certificate, port taken: HTTP keeps working
        log.error("HTTPS not started: %s", type(e).__name__)
        tls.mark_down(type(e).__name__)
        srv = None
    if srv:
        tls.mark_down(None)
        HTTPS_UP.set()  # only now: redirect to https and refuse forms over http
        threading.Thread(target=srv.serve, name="https", daemon=True).start()
    serve(app, host="0.0.0.0", port=int(os.environ.get("AUSZUGSDRUCK_PORT", "80")), threads=8)
