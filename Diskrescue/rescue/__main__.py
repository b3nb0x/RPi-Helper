# SPDX-License-Identifier: Apache-2.0
import os

from waitress import serve

from .app import app

serve(app, host="0.0.0.0", port=int(os.environ.get("DISKRESCUE_PORT", "80")), threads=4)
