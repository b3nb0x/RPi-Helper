"""python -m assistant: serve the assistant on port 80 (waitress)."""

import os

from waitress import serve

from assistant.app import create_app
from common.logsafe import setup_logging

if __name__ == "__main__":
    setup_logging("assistant")
    serve(create_app(), host="0.0.0.0", port=int(os.environ.get("AUSZUGSDRUCK_PORT", "80")),
          threads=8)
