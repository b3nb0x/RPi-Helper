#!/usr/bin/env python3
"""Render the Readme screenshots (docs/img/*.png) from the demo mode.

    pip install flask waitress playwright && playwright install chromium
    python3 build/screenshots.py
"""
# SPDX-License-Identifier: Apache-2.0
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
SHOTS = {"idle": "platten.png", "raid": "raid.png", "running": "rettung.png",
         "done": "fertig.png"}


def serve(state: str, port: int) -> subprocess.Popen:
    env = {**os.environ, "DISKRESCUE_DEMO": state, "DISKRESCUE_PORT": str(port)}
    proc = subprocess.Popen([sys.executable, "-m", "rescue"], cwd=ROOT, env=env)
    for _ in range(50):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1)
            return proc
        except OSError:
            time.sleep(0.1)
    proc.kill()
    raise SystemExit(f"demo server for {state} did not start")


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width": 760, "height": 900}, device_scale_factor=1)
    for i, (state, name) in enumerate(SHOTS.items()):
        proc = serve(state, 8700 + i)
        try:
            page.goto(f"http://127.0.0.1:{8700 + i}/")
            page.screenshot(path=str(ROOT / "docs" / "img" / name), full_page=True)
        finally:
            proc.terminate()
            proc.wait()
    browser.close()
print("ok:", ", ".join(SHOTS.values()))
